// -----------------------------------------------------------------------------
// trace_rom: a record store that plays its contents once on an AXI4-Stream.
//
// The memory is an inferable ROM with a registered read, loaded from a
// $readmemh file (one record per line). A pulse on `start` sends records 0 to
// N_RECORDS - 1 in order, one per clock while the consumer is ready, with
// m_tlast on the last one.
//
// Parameters
//   REC_W       record width in bits
//   ADDR_W      address width; the ROM holds 2**ADDR_W records
//   N_RECORDS   records to play, 1 to 2**ADDR_W
//   INIT_FILE   $readmemh file with the records. Empty: the ROM holds a fixed
//               pattern (for synthesis runs without a trace)
// -----------------------------------------------------------------------------
`default_nettype none

module trace_rom #(
    parameter REC_W     = 58,
    parameter ADDR_W    = 10,
    parameter N_RECORDS = 1024,
    parameter INIT_FILE = ""
) (
    input  wire             clk,
    input  wire             rst,
    input  wire             start,
    output wire             busy,

    output wire [REC_W-1:0] m_tdata,
    output wire             m_tlast,
    output wire             m_tvalid,
    input  wire             m_tready
);

    localparam integer    LAST_I = N_RECORDS - 1;
    localparam [ADDR_W:0] LAST   = LAST_I[ADDR_W:0];    // index of the last record
    localparam [ADDR_W:0] ONE  = {{ADDR_W{1'b0}}, 1'b1};
    localparam [ADDR_W:0] ZERO = {(ADDR_W+1){1'b0}};

    (* rom_style = "block" *)
    reg [REC_W-1:0] rom [0:(1 << ADDR_W) - 1];

    generate
        if (INIT_FILE != "") begin : g_init
            initial $readmemh(INIT_FILE, rom);
        end else begin : g_pattern
            // no file: a fixed pattern, so that a synthesis run without a trace
            // still builds a real ROM
            integer      i, b;
            reg [31:0]   h;
            reg [REC_W-1:0] w;

            initial begin
                for (i = 0; i < (1 << ADDR_W); i = i + 1) begin
                    h = i * 32'h9E3779B1 + 32'h7F4A7C15;
                    h = h ^ (h >> 15);
                    for (b = 0; b < REC_W; b = b + 1)
                        w[b] = h[b % 32] ^ h[(b / 32 + 7) % 32];
                    rom[i] = w;
                end
            end
        end
    endgenerate

    reg [ADDR_W:0]  ptr_r;       // next record to read
    reg             active_r;    // records are left to read
    reg             valid_r;
    reg             last_r;
    reg [REC_W-1:0] q;

    wire load = active_r && (!valid_r || m_tready);

    always @(posedge clk) begin
        if (rst) begin
            ptr_r    <= ZERO;
            active_r <= 1'b0;
            valid_r  <= 1'b0;
            last_r   <= 1'b0;
        end else begin
            if (load) begin
                ptr_r    <= ptr_r + ONE;
                valid_r  <= 1'b1;
                last_r   <= (ptr_r == LAST);
                active_r <= (ptr_r != LAST);
            end else begin
                if (m_tready) valid_r <= 1'b0;
                if (start && !active_r && !valid_r) begin
                    ptr_r    <= ZERO;
                    active_r <= 1'b1;
                end
            end
        end
    end

    always @(posedge clk) begin
        if (load)
            q <= rom[ptr_r[ADDR_W-1:0]];
    end

    assign m_tdata  = q;
    assign m_tlast  = last_r;
    assign m_tvalid = valid_r;
    assign busy     = active_r || valid_r;

endmodule

`default_nettype wire
