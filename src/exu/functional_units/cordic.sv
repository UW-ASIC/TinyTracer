`default_nettype wire

module cordic #(
    parameter int ITER=tinytracer_pkg::WLEN
) (
    input  logic        clk,
    input  logic        rst_n,

    fu_if.server        fu
);

localparam [79:0] ATAN_LUT = {
    16'h03FF,
    16'h07F5,
    16'h0FAE,
    16'h1DAC,
    16'h3244
};
localparam [19:0] SQRT_C = 20'h10000;  // 0.25

parameter   IDLE = 3'b000,
            INIT = 3'b001,
            NORMALIZE = 3'b011,
            LOOP = 3'b010,
            REVERT = 3'b110,
            POSTSCALE = 3'b100;

reg [2:0] current_state, next_state;
reg [4:0] j;
reg [4:0] iteration;
reg signed [19:0] x, y;
reg signed [19:0] x_next, y_next;
reg signed [15:0] z, z_next;
reg signed [19:0] negative_x, negative_y;
reg signed [19:0] x_shifted, y_shifted;
reg x_subtract, y_subtract;
reg z_subtract;
reg [15:0] one_shifted;
reg [15:0] z_sum;
reg repeated;
wire start;
reg [3:0] k, l, shift_base, div_amt;
reg [4:0] shift_next, shift_q;
reg div_sat;
reg [3:0] sqrt_amt;
reg shift_right_next, shift_right_q;
reg tooBig;
reg signed [19:0] ym, xp, normalized;
reg [19:0] sh_in, sh_pre, sh_out;
reg [20:0] sh_r;
reg [4:0] sh_amt;
reg sh_left;
reg signed [20:0] postscale_x;
reg signed [34:0] postscale_39x, postscale_product;
reg [15:0] postscale_result;
reg angle_shift;
reg angle_shift_q;
reg [1:0] opcode;
reg format;

assign start = fu.req_valid;

always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        current_state <= IDLE;
        x <= '0;
        y <= '0;
        z <= '0;
        shift_q <= 5'b0;
        shift_right_q <= 1'b0;
        angle_shift_q <= 1'b0;
        opcode <= 2'b0;
        format <= 1'b0;
        repeated <= 1'b0;
        j <= 5'b0;
    end else begin
        current_state <= next_state;

        x <= x_next;
        y <= y_next;
        z <= z_next;
        shift_q <= shift_next;
        shift_right_q <= shift_right_next;

        if (current_state == NORMALIZE)
            angle_shift_q <= angle_shift;

        if (current_state == IDLE && start) begin
            opcode <= fu.req_opcode[1:0];
            format <= fu.req_fmt;
            repeated <= 1'b0;
            j <= {4'b0, fu.req_opcode[1:0] == 2'b01};
        end else if (current_state == LOOP) begin
            if ((~j[1] & j[2] & ~(j[3]^j[0]))
                && opcode == 2'b01 && !repeated)  begin
                j <= j;
                repeated <= 1'b1;
            end else begin
                j <=  j+1;
                repeated <= 1'b0;
            end
        end
    end
end

always @(*) begin
    next_state = IDLE;
    case(current_state)
        IDLE:
        begin
            if (start)
                next_state = INIT;
            else
                next_state = IDLE;
        end
        INIT:
            next_state = NORMALIZE;
        NORMALIZE:
            next_state = LOOP;
        LOOP:
        begin
            if (opcode == 2'b01) begin
                if (j == ITER)
                    next_state = REVERT;
                else
                    next_state = LOOP;
            end else if (opcode == 2'b00) begin
                // div stops after the 2^-14 step: a 2^-15 step cannot change z, and it would
                // move the remainder that REVERT's floor correction checks
                if (j == ITER - 2)
                    next_state = REVERT;
                else
                    next_state = LOOP;
            end else begin
                if (j == ITER - 1)
                    next_state = REVERT;
                else
                    next_state = LOOP;
            end
        end
        REVERT:
            next_state = POSTSCALE;
        POSTSCALE:
            next_state = IDLE;
    endcase
end

always @(*) begin
    fu.req_ready = 1'b0;
    fu.resp_done = 1'b0;
    fu.resp_result = 16'b0;
    x_next = x;
    y_next = y;
    z_next = z;
    // Saturating negation
    negative_x = (x == 20'h80000) ? 20'h7FFFF : -x;
    negative_y = (y == 20'h80000) ? 20'h7FFFF : -y;
    x_subtract = 1'b0;
    y_subtract = 1'b0;
    z_subtract = 1'b0;
    shift_next = shift_q;
    shift_right_next = shift_right_q;
    k = 4'b0;
    l = 4'b0;
    angle_shift = 1'b0;
    normalized = x;
    x_shifted = '0;
    y_shifted = '0;
    postscale_x = '0;
    postscale_39x = '0;
    postscale_product = '0;
    postscale_result = 16'b0;

    iteration = j;

    xp = x[19] ? negative_x : x;
    ym = y[19] ? negative_y : y;
    for (int i = 0; i < 15; i++) begin
        if (xp[i+4])
            k = i;
        if (ym[i+4])
            l = i;
    end
    // div: both operands move left by div_amt, so the divisor's leading one lands at bit 17
    // (bit 18 if it is already there). The quotient does not change. A numerator that would
    // then pass bit 18 means |quotient| >= 2: it is replaced by the largest value and the loop saturates.
    div_amt = (k == 4'd14) ? 4'd0 : 4'd13 - k;
    div_sat = (l > k + 4'd1);

    shift_base = {3'b110, format ~^ k[0]};
    tooBig = (k > shift_base);
    sqrt_amt = tooBig ? k - shift_base : shift_base - k;

    sh_in = x;
    sh_amt = iteration;
    sh_left = 1'b0;
    if (current_state == NORMALIZE) begin
        if (opcode == 2'b00) begin
            sh_in = x[19] ? negative_y : y;  // numerator, sign moved over from the divisor
            sh_amt = {1'b0, div_amt};
            sh_left = 1'b1;
        end else begin
            sh_amt = {1'b0, sqrt_amt};
            sh_left = ~tooBig;
        end
    end else if (current_state == LOOP) begin
        // div keeps the divisor unshifted: (divisor << shift_q) >> iteration in one pass
        if (opcode == 2'b00) begin
            sh_left = (iteration <= shift_q);
            sh_amt = sh_left ? shift_q - iteration : iteration - shift_q;
        end
    end else if (current_state == REVERT) begin
        sh_amt = {1'b0, shift_q[4:1]};
        sh_left = shift_right_q;
    end
    for (int i = 0; i < 20; i++)
        sh_pre[i] = sh_left ? sh_in[19-i] : sh_in[i];
    sh_r = $signed({~sh_left & sh_in[19], sh_pre}) >>> sh_amt;
    for (int i = 0; i < 20; i++)
        sh_out[i] = sh_left ? sh_r[19-i] : sh_r[i];

    one_shifted = (16'h4000 >>> iteration);
    if (current_state == LOOP)
        z_subtract = (opcode == 2'b10) ? ~z[15] : y[19];
    z_sum = z + z_subtract + (((current_state == LOOP) ? (opcode[1] ? ((iteration < 5'd5) ? ATAN_LUT[{iteration[2:0], 4'b0} +: 16] : (one_shifted | {15'b0, &iteration[3:0]})) : one_shifted)
                                                       : (current_state == REVERT) ? {16{y[19]}}
                                                       : (z[15] ? 16'hC910 : 16'h36F0)) ^ {16{z_subtract}});

    case(current_state)
        IDLE:
            fu.req_ready = 1'b1;
        INIT:
        begin
            if (opcode == 2'b00) begin
                x_next = {fu.req_op2, 4'b0};
                y_next = {fu.req_op1, 4'b0};
                z_next = '0;
            end else if (opcode == 2'b10) begin
                x_next = {fu.req_op1, 4'b0};
                y_next = '0;
                z_next = fu.req_op2;
            end else if (opcode == 2'b11) begin
                x_next = {fu.req_op1, 4'b0};
                y_next = {fu.req_op2, 4'b0};
                z_next = '0;
            end else begin
                x_next = {fu.req_op1, 4'b0};
                y_next = {fu.req_op1, 4'b0};
                z_next = '0;
            end
        end
        NORMALIZE:
        begin
            shift_next = 5'b0;
            shift_right_next = 1'b0;
            if (opcode == 2'b00) begin
                x_next = xp;
                y_next = div_sat ? (sh_in[19] ? 20'h80000 : 20'h7FFFF) : sh_out;
                shift_next = {1'b0, div_amt};
            end else if (opcode == 2'b10) begin
                angle_shift = (z > 16'sh6F92 || z < 16'sh906E);
                if (angle_shift)
                    z_next = z_sum;
            end else if (opcode == 2'b11) begin
                x_next = $unsigned(xp) >> 2; 
                y_next = $unsigned(ym) >> 2;
            end else if (opcode == 2'b01) begin
                angle_shift = x[19] | ~(|x);
                shift_next = format ? {1'b0, sqrt_amt} : (tooBig ? 5'd7 - sqrt_amt : 5'd7 + sqrt_amt);
                shift_right_next = format & tooBig;
                normalized = sh_out;
                x_next = normalized + SQRT_C;
                y_next = normalized - SQRT_C;
            end
        end
        LOOP:
        begin
            x_shifted = sh_out;
            y_shifted = ((opcode == 2'b01) ? ym : y) >>> iteration;
            y_subtract = (opcode == 2'b10) ? z[15] : ~y[19];
            x_subtract = (opcode == 2'b01) ? 1'b1 : (opcode[0] ? y[19] : ~z[15]);
            x_next = (opcode == 2'b00)? x : (x + (y_shifted ^ {20{x_subtract}}) + x_subtract);
            y_next = y + (x_shifted ^ {20{y_subtract}}) + y_subtract;
            z_next = z_sum;
        end
        REVERT:
        begin
            if (opcode ==  2'b00) begin
                z_next = z_sum;  // remainder < 0: the loop overshot, take 1 LSB off (floor)
            end else if (opcode == 2'b10) begin
                x_next = angle_shift_q ? negative_x : x;
            end else if (opcode == 2'b01) begin
                x_next = sh_out;
            end
        end
        POSTSCALE:
        begin
            if (opcode[0] | opcode[1]) begin
                postscale_x = {opcode[1] & x[19], x};
                postscale_39x = (postscale_x <<< 5) + (postscale_x <<< 3) - postscale_x;
                postscale_product = (opcode[1] ? (postscale_39x <<< 8) : (postscale_39x <<< 9))
                                  - (opcode[1] ? postscale_39x : (postscale_39x <<< 3))
                                  + (opcode[1] ? (postscale_x <<< 2) : (postscale_x <<< 7))
                                  + $signed({17'b0, ~(opcode[0] & opcode[1]), 1'b0, opcode[0] & opcode[1], 15'b0}); //rounding
                if (opcode == 2'b11) begin
                    // mag: result x 4 (inputs were /4), never negative
                    if (|postscale_product[34:31]) begin
                        postscale_result = 16'h7FFF;
                    end else begin
                        postscale_result = postscale_product[31:16];
                    end
                end else if (~opcode[1] & (postscale_product[34] | postscale_product[33])) begin
                    postscale_result = 16'h7FFF;
                end else begin
                    postscale_result = postscale_product[33:18];
                end
                if (opcode == 2'b01 && angle_shift_q)
                    postscale_result = 16'b0;
                fu.resp_result = postscale_result;
            end else begin
                fu.resp_result = z;
            end

            fu.resp_done = 1'b1;
        end

    endcase

end

endmodule
