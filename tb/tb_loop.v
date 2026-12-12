// Loop testbench: a trace player drives a RAM while a recorder taps the same
// port. The recorded records go to a file that scripts/run_tests.py compares
// with the model.
//
//   USE_ROM = 1   mem_trace_player_rom (the trace sits in trace_rom)
//   USE_ROM = 0   mem_trace_player fed by a source in this file, which can
//                 leave gaps in s_tvalid
//
// Plusargs
//   +trace=<file>      records to replay ($readmemh, N_RECORDS lines)
//   +init=<file>       initial contents of the RAM ($readmemh, 2**AW lines)
//   +out=<file>        records the recorder produced, one hex word per line
//   +timing=<0|1>      player timing mode
//   +sink_stall=<n>    chance in 1/256 that the record sink is not ready
//   +src_stall=<n>     USE_ROM = 0: chance in 1/256 that the source idles
//   +hold=<0|1>        1: the record sink stays closed until the replay is done
//   +flip_addr=<n> +flip_bit=<n>   flip one bit of one RAM word before the replay
//   +seed=<n>
//
// Prints one line that starts with RESULT (the Python side judges the numbers)
// or "FAIL timeout".
`timescale 1ns/1ps

module tb_loop;
    parameter AW           = 10;
    parameter DW           = 32;
    parameter DELTA_W      = 8;
    parameter RD_LATENCY   = 1;
    parameter FIFO_DEPTH   = 64;
    parameter FIFO_OUT_REG = 0;
    parameter ROM_ADDR_W   = 13;
    parameter N_RECORDS    = 16;
    parameter USE_ROM      = 1;

    localparam REC_W = 2 + DELTA_W + AW + DW;

    reg clk;
    reg rst;
    reg start;
    reg timing;
    reg rec_enable;        // recorder enable: dropped after the last access of the replay
    wire last_on_port;     // the last record is on the memory port in this clock

    wire          mem_en;
    wire          mem_we;
    wire [AW-1:0] mem_addr;
    wire [DW-1:0] mem_wdata;
    wire [DW-1:0] mem_rdata;

    wire          done;
    wire          underrun;
    wire [31:0]   mismatch_count;
    wire [AW-1:0] first_addr;
    wire [DW-1:0] first_expected;
    wire [DW-1:0] first_actual;

    reg [1023:0] trace_file;
    reg [1023:0] init_file;
    reg [1023:0] out_file;
    integer      seed, sink_stall, src_stall, hold, flip_addr, flip_bit;

    // ---- player ------------------------------------------------------------------
    generate
        if (USE_ROM != 0) begin : g_rom
            wire busy;

            mem_trace_player_rom #(
                .AW(AW), .DW(DW), .DELTA_W(DELTA_W), .RD_LATENCY(RD_LATENCY), .CNT_W(32),
                .ROM_ADDR_W(ROM_ADDR_W), .N_RECORDS(N_RECORDS)
            ) u_play (
                .clk(clk), .rst(rst), .start(start), .timing(timing),
                .mem_en(mem_en), .mem_we(mem_we), .mem_addr(mem_addr), .mem_wdata(mem_wdata),
                .mem_rdata(mem_rdata),
                .busy(busy), .done(done), .underrun(underrun), .mismatch_count(mismatch_count),
                .first_addr(first_addr), .first_expected(first_expected), .first_actual(first_actual)
            );

            assign last_on_port = u_play.u_player.c_last[0];

            initial begin
                #1;
                $readmemh(trace_file, u_play.u_rom.rom, 0, N_RECORDS - 1);
            end
        end else begin : g_stream
            reg  [REC_W-1:0] src_mem [0:(1 << ROM_ADDR_W) - 1];
            reg  [REC_W-1:0] s_tdata;
            reg              s_tlast;
            reg              s_tvalid;
            wire             s_tready;
            reg              taken;
            reg              running;
            integer          idx;
            integer          src_seed;

            mem_trace_player #(
                .AW(AW), .DW(DW), .DELTA_W(DELTA_W), .RD_LATENCY(RD_LATENCY), .CNT_W(32)
            ) u_play (
                .clk(clk), .rst(rst), .timing(timing),
                .s_tdata(s_tdata), .s_tlast(s_tlast), .s_tvalid(s_tvalid), .s_tready(s_tready),
                .mem_en(mem_en), .mem_we(mem_we), .mem_addr(mem_addr), .mem_wdata(mem_wdata),
                .mem_rdata(mem_rdata),
                .done(done), .underrun(underrun), .mismatch_count(mismatch_count),
                .first_addr(first_addr), .first_expected(first_expected), .first_actual(first_actual)
            );

            assign last_on_port = u_play.c_last[0];

            initial begin
                idx = 0; s_tvalid = 1'b0; s_tlast = 1'b0; s_tdata = {REC_W{1'b0}};
                taken = 1'b0; running = 1'b0;
                #1;
                src_seed = seed * 5 + 3;
                $readmemh(trace_file, src_mem, 0, N_RECORDS - 1);
            end

            always @(posedge clk) begin
                taken = s_tvalid && s_tready;
                if (start) running = 1'b1;
            end

            always @(negedge clk) begin
                if (rst) begin
                    s_tvalid <= 1'b0;
                end else if (!s_tvalid || taken) begin
                    if (running && idx < N_RECORDS && (($random(src_seed) & 255) >= src_stall)) begin
                        s_tvalid <= 1'b1;
                        s_tdata  <= src_mem[idx];
                        s_tlast  <= (idx == N_RECORDS - 1);
                        idx = idx + 1;
                    end else begin
                        s_tvalid <= 1'b0;
                    end
                end
            end
        end
    endgenerate

    // ---- memory ------------------------------------------------------------------
    sync_ram #(.AW(AW), .DW(DW), .RD_LATENCY(RD_LATENCY)) u_ram (
        .clk(clk), .en(mem_en), .we(mem_we), .addr(mem_addr), .wdata(mem_wdata), .rdata(mem_rdata)
    );

    // ---- recorder ----------------------------------------------------------------
    wire [REC_W-1:0] m_tdata;
    wire             m_tvalid;
    reg              m_tready;
    wire             overflow;
    wire [31:0]      dropped;

    mem_trace_recorder #(
        .AW(AW), .DW(DW), .DELTA_W(DELTA_W), .RD_LATENCY(RD_LATENCY),
        .FIFO_DEPTH(FIFO_DEPTH), .FIFO_OUT_REG(FIFO_OUT_REG), .CNT_W(32)
    ) u_rec (
        .clk(clk), .rst(rst), .enable(rec_enable),
        .mem_en(mem_en), .mem_we(mem_we), .mem_addr(mem_addr), .mem_wdata(mem_wdata),
        .mem_rdata(mem_rdata),
        .m_tdata(m_tdata), .m_tvalid(m_tvalid), .m_tready(m_tready),
        .overflow(overflow), .dropped(dropped)
    );

    // ---- record sink ---------------------------------------------------------------
    integer fd, n_rec, cycles, quiet, snk_seed, release_at;
    reg     open;         // hold mode: the sink has been opened
    reg     prev_valid, prev_ready;
    reg [REC_W-1:0] prev_data;
    integer proto_errors;

    always @(negedge clk) begin
        if (hold != 0 && !open) m_tready <= 1'b0;
        else                    m_tready <= (($random(snk_seed) & 255) >= sink_stall);
    end

    // Stop recording after the last access, so that the idle clocks at the end
    // of the simulation do not add gap records.
    always @(posedge clk) begin
        if (rst)               rec_enable <= 1'b1;
        else if (last_on_port) rec_enable <= 1'b0;
    end

    always @(posedge clk) begin
        if (!rst) begin
            cycles = cycles + 1;
            if (prev_valid && !prev_ready && (m_tvalid !== 1'b1 || m_tdata !== prev_data))
                proto_errors = proto_errors + 1;
            if (m_tvalid === 1'b1 && m_tready) begin
                $fdisplay(fd, "%h", m_tdata);
                n_rec = n_rec + 1;
                quiet = 0;
            end else begin
                quiet = quiet + 1;
            end
            prev_valid <= (m_tvalid === 1'b1);
            prev_ready <= m_tready;
            prev_data  <= m_tdata;
        end
    end

    initial clk = 1'b0;
    always #5 clk = ~clk;

    reg [DW-1:0] word;

    initial begin
        seed = 1; sink_stall = 0; src_stall = 0; hold = 0; flip_addr = -1; flip_bit = 0;
        timing = 1'b1;
        if (!$value$plusargs("trace=%s", trace_file) || !$value$plusargs("init=%s", init_file)
                || !$value$plusargs("out=%s", out_file)) begin
            $display("FAIL missing +trace, +init or +out");
            $finish;
        end
        if ($value$plusargs("seed=%d", seed)) begin end
        if ($value$plusargs("sink_stall=%d", sink_stall)) begin end
        if ($value$plusargs("src_stall=%d", src_stall)) begin end
        if ($value$plusargs("hold=%d", hold)) begin end
        if ($value$plusargs("flip_addr=%d", flip_addr)) begin end
        if ($value$plusargs("flip_bit=%d", flip_bit)) begin end
        if ($value$plusargs("timing=%d", timing)) begin end
        snk_seed = seed * 7 + 1;
        n_rec = 0; cycles = 0; quiet = 0; proto_errors = 0; open = 1'b0;
        prev_valid = 1'b0; prev_ready = 1'b0; m_tready = 1'b0;
        fd = $fopen(out_file, "w");
        $readmemh(init_file, u_ram.mem);
        if (flip_addr >= 0) begin
            word = u_ram.mem[flip_addr];
            word[flip_bit] = ~word[flip_bit];
            u_ram.mem[flip_addr] = word;
        end
        rst = 1'b1; start = 1'b0; rec_enable = 1'b1;
        repeat (4) @(negedge clk);
        rst = 1'b0;
        repeat (2) @(negedge clk);
        start = 1'b1;
        @(negedge clk);
        start = 1'b0;

        wait (done === 1'b1);
        repeat (20) @(negedge clk);
        open = 1'b1;
        // let the recorder drain: no record for 200 clocks
        quiet = 0;
        wait (quiet >= 200);
        @(negedge clk);
        $fclose(fd);
        $display("RESULT done=%0d mismatches=%0d underrun=%0d overflow=%0d dropped=%0d records=%0d proto=%0d first_addr=%h first_exp=%h first_act=%h",
                 done, mismatch_count, underrun, overflow, dropped, n_rec, proto_errors,
                 first_addr, first_expected, first_actual);
        $finish;
    end

    initial begin
        #200000000;
        $display("FAIL timeout");
        $finish;
    end
endmodule
