#!/usr/bin/env python3
"""Plant one bug at a time in the RTL and confirm that the quick regression fails.

    python scripts/mutation_check.py             all mutants (about 15 minutes)
    python scripts/mutation_check.py --only 3    one mutant by number

Each mutant replaces one expression in one file, runs
`scripts/run_tests.py --quick`, and restores the file. The script exits non-zero
if any mutant survives.
"""
import argparse
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]

REC, PLAY, ROM = "rtl/mem_trace_recorder.v", "rtl/mem_trace_player.v", "rtl/trace_rom.v"
MUTANTS = [
    # (file, original text, replacement, what breaks)
    (REC, "(idle_r == D_MAX - D_ONE)", "(idle_r == D_MAX)", "gap record one clock late"),
    (REC, "(rec_is_read ? mem_rdata : s_wdata[L])", "s_wdata[L]", "reads record the write-data bus"),
    (REC, "s_delta[0] <= access ? idle_r : D_MAX;", "s_delta[0] <= access ? D_ZERO : D_MAX;",
     "access delta always zero"),
    (REC, "dropped_r <= dropped_r + {{(CNT_W-1){1'b0}}, 1'b1};", "dropped_r <= dropped_r;",
     "drop counter stuck"),
    (REC, "wire drop = rec_valid_r && !fifo_ready;", "wire drop = 1'b0;", "overflow never reported"),
    (REC, "else     rec_valid_r <= s_valid[L];", "else     rec_valid_r <= s_valid[0];",
     "record valid ignores the read latency"),
    (REC, "wire [AW-1:0] rec_addr   = s_gap[L] ? {AW{1'b0}} : s_addr[L];", "wire [AW-1:0] rec_addr   = s_addr[L];",
     "gap records carry a stale address"),
    (PLAY, "(in_gap && in_delta != D_ZERO) ? in_delta - D_ONE : in_delta", "in_delta",
     "gap one clock too long"),
    (PLAY, "wire bad = c_read[RD_LATENCY] && (mem_rdata != c_exp[RD_LATENCY]);",
     "wire bad = c_read[RD_LATENCY] && (mem_rdata != c_exp[RD_LATENCY-1]);", "compare against the wrong read"),
    (PLAY, "if (bad && !any_r) begin", "if (bad) begin", "keeps the last mismatch, not the first"),
    (PLAY, "wire issue = cur_valid_r && (!timing || wait_r == D_ZERO);",
     "wire issue = cur_valid_r && (wait_r == D_ZERO);", "fast mode keeps the idle clocks"),
    (PLAY, "c_read[0] <= issue && !cur_gap_r && !cur_we_r;", "c_read[0] <= issue && !cur_we_r;",
     "gap records are checked as reads"),
    (PLAY, "if (timing && started_r && s_tready && !s_tvalid)", "if (1'b0)", "underrun never reported"),
    (ROM, "last_r   <= (ptr_r == LAST);", "last_r   <= (ptr_r == LAST - ONE);", "tlast one record early"),
]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--only", type=int, action="append", help="mutant number, from 1 (repeatable)")
    a = ap.parse_args()
    survived = total = 0
    for n, (rel, old, new, what) in enumerate(MUTANTS, 1):
        if a.only and n not in a.only:
            continue
        total += 1
        path = ROOT / rel
        text = path.read_text()
        if text.count(old) != 1:
            print(f"{n:2d} ERROR: '{old}' is not in {rel} exactly once")
            survived += 1
            continue
        path.write_text(text.replace(old, new), newline="\n")
        try:
            r = subprocess.run([sys.executable, str(ROOT / "scripts" / "run_tests.py"), "--quick"],
                               capture_output=True, text=True, timeout=1800)
            killed = r.returncode != 0
            tail = (r.stdout.strip().splitlines() or ["no output"])[-1]
        except subprocess.TimeoutExpired:
            killed, tail = True, "timeout"
        finally:
            path.write_text(text, newline="\n")
        survived += not killed
        print(f"{n:2d} {'caught  ' if killed else 'SURVIVED'} {what} ({tail})", flush=True)
    print(f"{total - survived}/{total} mutants caught")
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(main())
