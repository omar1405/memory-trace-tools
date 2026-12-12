// -----------------------------------------------------------------------------
// mem_trace_player_rom: a trace player fed from a ROM (trace_rom followed by
// mem_trace_player). A pulse on `start` replays the trace in INIT_FILE once.
// See the two modules for the parameters and the status outputs.
// -----------------------------------------------------------------------------
`default_nettype none

module mem_trace_player_rom #(
    parameter AW         = 16,
    parameter DW         = 32,
    parameter DELTA_W    = 8,
    parameter RD_LATENCY = 1,
    parameter CNT_W      = 32,
    parameter ROM_ADDR_W = 10,
    parameter N_RECORDS  = 1024,
    parameter INIT_FILE  = ""
) (
    input  wire             clk,
    input  wire             rst,
    input  wire             start,
    input  wire             timing,

    output wire             mem_en,
    output wire             mem_we,
    output wire [AW-1:0]    mem_addr,
    output wire [DW-1:0]    mem_wdata,
    input  wire [DW-1:0]    mem_rdata,

    output wire             busy,
    output wire             done,
    output wire             underrun,
    output wire [CNT_W-1:0] mismatch_count,
    output wire [AW-1:0]    first_addr,
    output wire [DW-1:0]    first_expected,
    output wire [DW-1:0]    first_actual
);

    localparam REC_W = 2 + DELTA_W + AW + DW;

    wire [REC_W-1:0] rec;
    wire             rec_last;
    wire             rec_valid;
    wire             rec_ready;

    trace_rom #(
        .REC_W     (REC_W),
        .ADDR_W    (ROM_ADDR_W),
        .N_RECORDS (N_RECORDS),
        .INIT_FILE (INIT_FILE)
    ) u_rom (
        .clk      (clk),
        .rst      (rst),
        .start    (start),
        .busy     (busy),
        .m_tdata  (rec),
        .m_tlast  (rec_last),
        .m_tvalid (rec_valid),
        .m_tready (rec_ready)
    );

    mem_trace_player #(
        .AW         (AW),
        .DW         (DW),
        .DELTA_W    (DELTA_W),
        .RD_LATENCY (RD_LATENCY),
        .CNT_W      (CNT_W)
    ) u_player (
        .clk            (clk),
        .rst            (rst),
        .timing         (timing),
        .s_tdata        (rec),
        .s_tlast        (rec_last),
        .s_tvalid       (rec_valid),
        .s_tready       (rec_ready),
        .mem_en         (mem_en),
        .mem_we         (mem_we),
        .mem_addr       (mem_addr),
        .mem_wdata      (mem_wdata),
        .mem_rdata      (mem_rdata),
        .done           (done),
        .underrun       (underrun),
        .mismatch_count (mismatch_count),
        .first_addr     (first_addr),
        .first_expected (first_expected),
        .first_actual   (first_actual)
    );

endmodule

`default_nettype wire
