`timescale 1ns/1ps

module tb_multiplier (
    input logic clk,
    input logic rst_n,
    input logic [15:0] op1,
    input logic [15:0] op2,
    input logic fmt,
    output wire [15:0] result
);
    fu_if fu();
    assign fu.req_valid = 1'b1;
    assign fu.req_op1 = op1;
    assign fu.req_op2 = op2;
    assign fu.req_opcode = '0;
    assign fu.req_fmt = tinytracer_pkg::fmt_t'(fmt);
    assign result = fu.resp_result;

    multiplier dut (.clk(clk), .rst_n(rst_n), .fu(fu));
endmodule
