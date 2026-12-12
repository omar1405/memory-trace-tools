# Memory trace tools

[![ci](https://github.com/omar1405/memory-trace-tools/actions/workflows/ci.yml/badge.svg)](https://github.com/omar1405/memory-trace-tools/actions/workflows/ci.yml) ![Verilog-2005](https://img.shields.io/badge/Verilog-2005-blue) ![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue) ![License: MIT](https://img.shields.io/badge/license-MIT-green)

Record what a design does to a memory, keep it in a file, look at the access pattern, and replay it on any memory that has the same port. The repository holds a trace format, a recorder and a player in plain Verilog, and a Python package that writes, converts, checks and plots traces.

![Loop test: player, RAM and recorder](docs/img/loop.png)

## Features

- **One trace format in three forms.** A compact binary file, a text file you can read and edit, and a `$readmemh` file whose lines are the words on the RTL record stream.
- **A recorder that only listens.** It taps a synchronous RAM port and never slows it. When its FIFO is full it drops records, counts them and sets a sticky flag.
- **A player that checks.** It replays a trace with the recorded timing or at one access per clock, compares every read with the trace, and keeps the first mismatch.
- **Traces without a simulator.** `TracedMemory` is a Python list that logs every element read and write, so an algorithm written in Python produces a trace that the RTL player accepts.
- **Access-pattern statistics.** Read and write mix, footprint, stride histogram, reuse-distance histogram and activity over time.
- **Checked as a loop.** A player drives a RAM while a recorder taps it. The recorded trace must equal the model's, record for record, timing included.

## Trace format

A trace is a list of records. An access record means: after `delta` idle clocks, read or write `data` at `addr`. A gap record means: `delta` idle clocks passed with no access. Gap records keep the `delta` field narrow while still allowing long pauses.

| Field | Width | Meaning |
|---|---|---|
| `gap` | 1 | 1 for a gap record |
| `we` | 1 | 1 for a write, 0 for a read |
| `delta` | `DELTA_W` | idle clocks before this access, or the length of the gap |
| `addr` | `AW` | address |
| `data` | `DW` | data written, or data the read returned |

On the RTL record stream a record is one word, `{gap, we, delta, addr, data}`. The recorder emits a gap record each time the idle count reaches 2^`DELTA_W` − 1, so every access record has a smaller `delta`. The player accepts any mix of gap sizes.

Three accesses and a gap in the text form:

```text
memtrace 1 addr_w=16 data_w=32 delta_w=8
R +0 0x0010 0x0000002a
W +3 0x0011 0x000000ff
G +255
R +40 0x0010 0x0000002a
```

The binary form has a 16-byte header (the magic bytes `MTRC`, version, the three widths and the record count) followed by fixed-size little-endian records. The byte layout is documented at the top of [`memtrace/format.py`](memtrace/format.py).

## Modules

| Module | Purpose |
|---|---|
| [`mem_trace_recorder`](rtl/mem_trace_recorder.v) | Taps `en`, `we`, `addr`, `wdata` and `rdata` of a RAM port with a read latency of 1 or 2 clocks and writes records to an AXI4-Stream through a FIFO. |
| [`mem_trace_player`](rtl/mem_trace_player.v) | Takes records from an AXI4-Stream, drives a RAM port and checks the read data. |
| [`mem_trace_player_rom`](rtl/mem_trace_player_rom.v) | The player with its trace in a ROM. A pulse on `start` replays it. |
| [`trace_rom`](rtl/trace_rom.v) | A block-RAM ROM loaded from a `$readmemh` trace, played once on a stream. |
| [`sync_ram`](rtl/sync_ram.v) | The single-port RAM that the tests replay on. |
| [`axis_fifo`](rtl/axis_fifo.v) and its three helpers | The record FIFO inside the recorder. |

### Recording

Connect the recorder's `mem_*` inputs to the port you want to watch and hold `enable` high. The trace starts at the first access after `enable` rises. Read `overflow` and `dropped` at the end: when `overflow` is 0 the trace is complete.

```verilog
mem_trace_recorder #(
    .AW(16), .DW(32), .RD_LATENCY(1), .FIFO_DEPTH(512), .FIFO_OUT_REG(1)
) u_rec (
    .clk(clk), .rst(rst), .enable(1'b1),
    .mem_en(ram_en), .mem_we(ram_we), .mem_addr(ram_addr),
    .mem_wdata(ram_wdata), .mem_rdata(ram_rdata),
    .m_tdata(rec), .m_tvalid(rec_valid), .m_tready(rec_ready),
    .overflow(overflow), .dropped(dropped)
);
```

### Replaying

Feed the player records and connect its `mem_*` port to a RAM. The record that arrives with `s_tlast` ends the run, and `done` rises once its read data has been checked.

- With `timing = 1` the player keeps the recorded idle clocks. The next record must be waiting when the player asks for it. If it is not, the sticky `underrun` flag reports that the timing was not kept.
- With `timing = 0` the player issues one access per clock and ignores the `delta` fields.

`mismatch_count` counts the reads whose data differs from the trace. `first_addr`, `first_expected` and `first_actual` hold the first one.

## Python package

```python
from memtrace import TracedMemory, save, stats

mem = TracedMemory(64, data_w=16, init=range(64))
for i in range(1, 64):          # prefix sum in place
    mem[i] = mem[i] + mem[i - 1]

trace = mem.trace()             # 126 reads and 63 writes
save(trace, "prefix.mtr")       # .mtr binary, .txt text, .hex $readmemh
print(stats(trace).write_fraction)
```

The command line covers the file work:

```sh
python -m memtrace demo --out build/demo              # three demo traces in all three forms
python -m memtrace stats build/demo/insertion_sort.mtr
python -m memtrace convert build/demo/insertion_sort.mtr sort.txt
python -m memtrace validate sort.txt --canonical
python -m memtrace plot build/demo/binary_search.mtr search.png
```

`stats` prints, for the insertion sort of 96 values:

```text
records            4959 (4959 accesses, 0 gap records)
reads / writes     2525 / 2434 (49.1 % writes)
clocks             4959 (1.000 accesses per clock)
footprint          96 addresses (96 read, 96 written), 0x0 to 0x5f
sequential         49.1 % of accesses follow the previous address
first touches      96
stride             [-3 to -2] 2335, [-1] 99, [1] 2434, [2 to 3] 6, [4 to 7] 9, [8 to 15] 17, [16 to 31] 29, [32 to 63] 24, [64 to 127] 5
reuse distance     [1] 103, [2 to 3] 2351, [4 to 7] 53, [8 to 15] 194, [16 to 31] 696, [32 to 63] 1030, [64 to 127] 436
per 256 clocks     min 95, max 256, mean 247.9
```

The **stride** is the address of an access minus the address of the one before it. The **reuse distance** of an access is the number of distinct other addresses touched since the same address was last used, which is the quantity that decides whether a cache of a given size would still hold it. The statistics use addresses, directions and timing only.

### Demo workloads

Three small algorithms run on a `TracedMemory` with fixed seeds. They show three different patterns: a sequential sweep, large strides that shrink, and reads and writes that stay close together.

![Address against time, stride and reuse distance of the three demo workloads](docs/img/workloads.png)

## PPA

<!-- PPA-TABLE:BEGIN -->
| Config | Parameters | LUT | FF | BRAM | DSP | Fmax (MHz) | Dynamic power (mW) |
|---|---|--:|--:|--:|--:|--:|--:|
| `rec_a16_d32_f16` | AW=16, DW=32, FIFO_DEPTH=16 | 89 (34 as RAM) | 235 | 0 | 0 | 759 | 12 |
| `rec_a16_d32_f512` | AW=16, DW=32, FIFO_DEPTH=512, FIFO_OUT_REG=1 | 73 | 193 | 1 | 0 | 637 | 14 |
| `rec_a32_d64_f16` | AW=32, DW=64, FIFO_DEPTH=16 | 135 (64 as RAM) | 379 | 0 | 0 | 672 | 20 |
| `rec_a32_d64_f512` | AW=32, DW=64, FIFO_DEPTH=512, FIFO_OUT_REG=1 | 89 | 289 | 1.5 | 0 | 507 | 22 |
| `rec_a32_d64_f512_l2` | AW=32, DW=64, RD_LATENCY=2, FIFO_DEPTH=512, FIFO_OUT_REG=1 | 89 | 396 | 1.5 | 0 | 637 | 24 |
| `play_a16_d32` | AW=16, DW=32 | 50 | 327 | 0 | 0 | 628 | 8 |
| `play_a32_d64` | AW=32, DW=64 | 61 | 599 | 0 | 0 | 608 | 13 |
| `play_rom_a16_d32` | AW=16, DW=32, ROM_ADDR_W=10, N_RECORDS=1024 | 63 | 299 | 2 | 0 | 527 | 9 |

- **Vivado**: Vivado 2025.2, part `xczu7ev-ffvc1156-2-e` (ZCU104), out-of-context, placed and routed. Fmax is the lowest of three limits: the worst logic path, 1 / (clock period − WNS); the minimum clock period of the cells used, from the pulse-width checks of the timing report (637 MHz for a RAMB36, 600 MHz for an UltraRAM); and the 775 MHz limit of the clock buffer (DS925, speed grade -2), which an out-of-context run does not contain. BRAM counts RAMB36 tiles (a RAMB18 is 0.5); UltraRAM blocks are listed beside it.
- **Dynamic power** is Vivado's vectorless estimate at the constrained clock, so compare it between configurations, not against measurements.
- n/a means the run is missing or failed. Raw tool reports are not committed; the parsed CSV files are in [`ppa/results/`](ppa/results/).
<!-- PPA-TABLE:END -->

![LUTs, flip-flops and Fmax per configuration](docs/img/ppa.png)

All eight configurations meet their timing constraint. The recorder with a 16-entry FIFO keeps its records in LUT RAM and reaches 672 to 759 MHz. With a 512-entry FIFO the records move to block RAM, and the block RAM's own minimum clock period then sets the 637 MHz limit. The 64-bit recorder with a read latency of 1 is slower (507 MHz) because the read data goes from the tapped port into the record word and the FIFO in the same clock; a read latency of 2 adds the register that removes that path. The player is a counter, a compare and a few registers, so it runs above 600 MHz. The ROM player holds its 1,024 records of 58 bits in two block RAM tiles.

## Verification

- **Loop regression:** 193 cases, 102,243 records. A player replays a trace on `sync_ram` while a recorder taps the port, and the recorded trace is compared with the Python model record for record. The cases cover the three demo workloads, eight width combinations from 1-bit data to 64-bit data, `DELTA_W` from 2 to 9, read latency 1 and 2, both timing modes, ROM and stream feeding, back-to-back accesses, long pauses that need several gap records, and a record sink that stalls at random.
- **Mismatch cases:** traces with wrong read data and RAM images with one flipped bit. The count and the first mismatch must equal the model's.
- **Overflow cases:** a FIFO of 2 to 64 records with a closed or slow sink. The records that survive must be a subsequence of the model's, and survivors plus `dropped` must equal the number produced.
- **Underrun cases:** a source that stalls in timing mode must set `underrun`. The same source without timing must still replay every access in order.
- **Python:** 125 pytest cases on the three file forms, malformed files, the traced memory, the player model, the statistics (reuse distance against a brute-force count) and the command line.
- **Lint:** Verilator `-Wall` on 35 parameter sets.

Not tested: the modules have been simulated and synthesized, not run on a board. The recorder supports one port; a dual-port RAM needs one recorder per port, and the two traces are not merged.

## Running it

You need Python 3.10 or later with `pytest` and `matplotlib`, Icarus Verilog and Verilator. `make synth` also needs Yosys.

```sh
make quick      # unit tests and 72 loop cases, about one minute
make test       # unit tests and all 193 loop cases, about three minutes
make lint
make synth
make mutants    # plant bugs in the RTL, confirm the regression fails
make figures
```

On Windows, add `PY=python`.

## Repository layout

```text
rtl/        recorder, player, trace ROM, RAM and the record FIFO
tb/         loop testbench
memtrace/   Python package: format, traced memory, workloads, model, statistics, plots
tests/      pytest cases for the package
scripts/    loop regression, lint, synthesis check, mutation check, figures, PPA report
ppa/        PPA configurations, tool scripts and parsed results
docs/img/   figures
```

## References

- R. L. Mattson, J. Gecsei, D. R. Slutz and I. L. Traiger, "Evaluation techniques for storage hierarchies," *IBM Systems Journal*, vol. 9, no. 2, 1970. The reuse (stack) distance.
- B. T. Bennett and V. J. Kruskal, "LRU stack processing," *IBM Journal of Research and Development*, vol. 19, no. 4, 1975. Computing it with a tree, as `memtrace/stats.py` does.

## License

MIT. See [LICENSE](LICENSE).
