// -----------------------------------------------------------------------------
// mem_trace_player: replay recorded accesses on a synchronous memory port and
// check the read data.
//
// Records arrive on an AXI4-Stream, one word each, in the layout that
// mem_trace_recorder produces:
//
//     { gap, we, delta[DELTA_W-1:0], addr[AW-1:0], data[DW-1:0] }
//
// The record that arrives with s_tlast is the last one; `done` goes high when
// it has been replayed and every read has been checked. A new run needs rst.
//
// Timing
//   timing = 1  the recorded timing is kept: an access record waits `delta`
//               idle clocks after the previous access, and a gap record takes
//               `delta` idle clocks (a gap with delta 0 takes one clock). For
//               this the next record must be waiting when the player asks for
//               it; if it is not, the sticky `underrun` flag is set.
//   timing = 0  as fast as possible: one access per clock. A gap record takes
//               one clock.
//   `timing` must not change during a run.
//
// Checking: every read is compared with the `data` of its record when the read
// data arrives, RD_LATENCY clocks after the access. `mismatch_count` counts the
// differences (it saturates) and the first one is kept in first_addr,
// first_expected and first_actual.
//
// Parameters
//   AW, DW        address and data width of the memory port
//   DELTA_W       width of the delta field
//   RD_LATENCY    clocks from an access to its read data, 1 or more
//   CNT_W         width of mismatch_count
//
// All outputs are registers except s_tready, which depends on registers only.
// -----------------------------------------------------------------------------
`default_nettype none

module mem_trace_player #(
    parameter AW         = 16,
    parameter DW         = 32,
    parameter DELTA_W    = 8,
    parameter RD_LATENCY = 1,
    parameter CNT_W      = 32
) (
    input  wire                       clk,
    input  wire                       rst,
    input  wire                       timing,

    // records
    input  wire [2+DELTA_W+AW+DW-1:0] s_tdata,
    input  wire                       s_tlast,
    input  wire                       s_tvalid,
    output wire                       s_tready,

    // memory port
    output wire                       mem_en,
    output wire                       mem_we,
    output wire [AW-1:0]              mem_addr,
    output wire [DW-1:0]              mem_wdata,
    input  wire [DW-1:0]              mem_rdata,

    // status
    output wire                       done,
    output wire                       underrun,
    output wire [CNT_W-1:0]           mismatch_count,
    output wire [AW-1:0]              first_addr,
    output wire [DW-1:0]              first_expected,
    output wire [DW-1:0]              first_actual
);

    localparam [DELTA_W-1:0] D_ZERO = {DELTA_W{1'b0}};
    localparam [DELTA_W-1:0] D_ONE  = {{(DELTA_W-1){1'b0}}, 1'b1};

    // fields of the incoming record
    wire               in_gap   = s_tdata[1+DELTA_W+AW+DW];
    wire               in_we    = s_tdata[DELTA_W+AW+DW];
    wire [DELTA_W-1:0] in_delta = s_tdata[AW+DW +: DELTA_W];
    wire [AW-1:0]      in_addr  = s_tdata[DW +: AW];
    wire [DW-1:0]      in_data  = s_tdata[0 +: DW];

    // ---- the record being replayed ---------------------------------------------
    reg               cur_valid_r;
    reg               cur_gap_r;
    reg               cur_we_r;
    reg               cur_last_r;
    reg [AW-1:0]      cur_addr_r;
    reg [DW-1:0]      cur_data_r;
    reg [DELTA_W-1:0] wait_r;        // idle clocks still to wait
    reg               started_r;     // a record has been taken
    reg               closed_r;      // the last record has been taken
    reg               underrun_r;

    wire issue = cur_valid_r && (!timing || wait_r == D_ZERO);
    wire load  = s_tvalid && s_tready;

    assign s_tready = !closed_r && (!cur_valid_r || issue);

    always @(posedge clk) begin
        if (rst) begin
            cur_valid_r <= 1'b0;
            wait_r      <= D_ZERO;
            started_r   <= 1'b0;
            closed_r    <= 1'b0;
            underrun_r  <= 1'b0;
        end else begin
            if (load) begin
                cur_valid_r <= 1'b1;
                // a gap ends on the clock in which it is "issued", so it waits one less
                wait_r      <= (in_gap && in_delta != D_ZERO) ? in_delta - D_ONE : in_delta;
                started_r   <= 1'b1;
                if (s_tlast) closed_r <= 1'b1;
            end else if (issue) begin
                cur_valid_r <= 1'b0;
            end else if (cur_valid_r) begin
                wait_r <= wait_r - D_ONE;
            end
            // the player asked for a record in the middle of a run and none was there
            if (timing && started_r && s_tready && !s_tvalid)
                underrun_r <= 1'b1;
        end
    end

    always @(posedge clk) begin
        if (load) begin
            cur_gap_r  <= in_gap;
            cur_we_r   <= in_we;
            cur_last_r <= s_tlast;
            cur_addr_r <= in_addr;
            cur_data_r <= in_data;
        end
    end

    // ---- memory port (registered) -----------------------------------------------
    reg          mem_en_r;
    reg          mem_we_r;
    reg [AW-1:0] mem_addr_r;
    reg [DW-1:0] mem_wdata_r;

    always @(posedge clk) begin
        if (rst) begin
            mem_en_r <= 1'b0;
            mem_we_r <= 1'b0;
        end else begin
            mem_en_r <= issue && !cur_gap_r;
            mem_we_r <= issue && !cur_gap_r && cur_we_r;
        end
    end

    always @(posedge clk) begin
        if (issue) begin
            mem_addr_r  <= cur_addr_r;
            mem_wdata_r <= cur_data_r;
        end
    end

    assign mem_en    = mem_en_r;
    assign mem_we    = mem_we_r;
    assign mem_addr  = mem_addr_r;
    assign mem_wdata = mem_wdata_r;

    // ---- check pipeline: stage 0 is in step with the memory port ---------------------
    // Stage k holds the read that was on the port k clocks ago, so stage
    // RD_LATENCY is in step with mem_rdata.
    reg          c_read [0:RD_LATENCY];
    reg          c_last [0:RD_LATENCY];
    reg [AW-1:0] c_addr [0:RD_LATENCY];
    reg [DW-1:0] c_exp  [0:RD_LATENCY];

    always @(posedge clk) begin
        if (rst) begin
            c_read[0] <= 1'b0;
            c_last[0] <= 1'b0;
        end else begin
            c_read[0] <= issue && !cur_gap_r && !cur_we_r;
            c_last[0] <= issue && cur_last_r;
        end
    end

    always @(posedge clk) begin
        c_addr[0] <= cur_addr_r;
        c_exp[0]  <= cur_data_r;
    end

    genvar g;
    generate
        for (g = 1; g <= RD_LATENCY; g = g + 1) begin : g_chk
            always @(posedge clk) begin
                if (rst) begin
                    c_read[g] <= 1'b0;
                    c_last[g] <= 1'b0;
                end else begin
                    c_read[g] <= c_read[g-1];
                    c_last[g] <= c_last[g-1];
                end
            end

            always @(posedge clk) begin
                c_addr[g] <= c_addr[g-1];
                c_exp[g]  <= c_exp[g-1];
            end
        end
    endgenerate

    reg             done_r;
    reg             any_r;
    reg [CNT_W-1:0] count_r;
    reg [AW-1:0]    first_addr_r;
    reg [DW-1:0]    first_exp_r;
    reg [DW-1:0]    first_act_r;

    wire bad = c_read[RD_LATENCY] && (mem_rdata != c_exp[RD_LATENCY]);

    always @(posedge clk) begin
        if (rst) begin
            done_r  <= 1'b0;
            any_r   <= 1'b0;
            count_r <= {CNT_W{1'b0}};
        end else begin
            if (c_last[RD_LATENCY]) done_r <= 1'b1;
            if (bad) begin
                any_r <= 1'b1;
                if (count_r != {CNT_W{1'b1}})
                    count_r <= count_r + {{(CNT_W-1){1'b0}}, 1'b1};
            end
        end
    end

    always @(posedge clk) begin
        if (bad && !any_r) begin
            first_addr_r <= c_addr[RD_LATENCY];
            first_exp_r  <= c_exp[RD_LATENCY];
            first_act_r  <= mem_rdata;
        end
    end

    assign done           = done_r;
    assign underrun       = underrun_r;
    assign mismatch_count = count_r;
    assign first_addr     = first_addr_r;
    assign first_expected = first_exp_r;
    assign first_actual   = first_act_r;

endmodule

`default_nettype wire
