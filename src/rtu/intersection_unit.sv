`default_nettype wire

// Stub: the Intersection Unit RTL is not in the repo yet. The ports are the
// ones the RTU controller connects (src/rtu/rtu.sv), so the design elaborates.
// Nothing is driven here. The debug ports are 1 bit wide because the RTU
// leaves them open and their real widths are not known yet; replace this port
// list with the real one when the Intersection Unit is added.
module intersection_unit (
    input  logic                                  clk,
    input  logic                                  rst_n,

    // Controller <-> Intersection Unit Signals (start, done: one-cycle pulses)
    input  logic                                  start,        // Start the search for the closest hit
    output logic                                  done,         // Search finished, the outputs below are valid
    output logic                                  hit,          // 1 = object or ground hit, 0 = sky
    output logic                                  hit_ground,   // 1 = the hit is the ground
    output logic [tinytracer_pkg::ADDR_WIDTH-1:0] hit_addr,     // SRAM address of the hit object's w0
    output logic                                  hit_flip,     // Sphere: the ray started inside
    output tinytracer_pkg::vec3_t                 hit_point,    // Hit point, POS
    output tinytracer_pkg::vec3_t                 n,            // Surface normal, DIR, faces the ray
    output logic                                  checker_bit,  // Ground: hit point x[9] ^ y[9]

    // Ray and scene, from the RTU registers
    input  tinytracer_pkg::vec3_t                 ray_origin,   // O, POS
    input  tinytracer_pkg::vec3_t                 ray_dir,      // D, DIR
    input  logic [4:0]                            bv_count,     // Number of bounding volumes, from the header

    // Intersection Unit <-> SRAM Interface (connected by the RTU while active)
    sram_rd_if.client                             sram,

    // Intersection Unit <-> EXU macro-ops (connected by the RTU while active)
    macro_if.client                               macro,

    // Debug ports, left open by the RTU
    output logic                                  state_q,
    output logic                                  state_d,
    output logic                                  sram_state_q,
    output logic                                  sram_state_d,
    output logic                                  dec_state_q,
    output logic                                  dec_state_d,
    output logic                                  calc_stage_q,
    output logic                                  calc_stage_d,
    output logic                                  dbg_obj_addr,
    output logic                                  dbg_obj_cnt
);

endmodule
