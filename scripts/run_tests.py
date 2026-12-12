#!/usr/bin/env python3
"""Loop regression: player -> RAM -> recorder, checked against the Python model.

    python scripts/run_tests.py            full run
    python scripts/run_tests.py --quick    short subset
    python scripts/run_tests.py --only NAME_SUBSTRING

For each case the script writes a trace and a RAM image, runs tb/tb_loop.v with
Icarus Verilog, and compares
  * the records the recorder produced with the model's (exactly, timing included),
  * the player's mismatch count and first mismatch with the model's,
  * the overflow flag and the drop count with what the case expects.
"""
from __future__ import annotations

import argparse
import pathlib
import random
import re
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from memtrace import Record, Trace, TraceError, play, read_memh, workloads, write_memh  # noqa: E402

BUILD = ROOT / "build" / "sim"
RTL = sorted((ROOT / "rtl").glob("*.v"))
ROM_ADDR_W = 13


# ---- traces ------------------------------------------------------------------------
def random_trace(rng, addr_w, data_w, delta_w, n, span, idle, canonical=True):
    """n accesses over `span` addresses. `idle` picks the idle clocks before each."""
    t = Trace(addr_w, data_w, delta_w)
    top = t.max_delta
    for _ in range(n):
        gap = idle(rng)
        if canonical:
            t.records.extend([Record(top, gap=1)] * (gap // top))
            gap %= top
        else:
            # arbitrary split into gap records of any size
            while gap > 0 and rng.random() < 0.5:
                g = rng.randint(1, min(gap, top))
                t.records.append(Record(g, gap=1))
                gap -= g
            if gap > top:
                t.records.extend([Record(top, gap=1)] * (gap // top))
                gap %= top
        t.records.append(Record(gap, rng.random() < 0.4, rng.randrange(span), rng.getrandbits(data_w)))
    if not canonical and rng.random() < 0.5:
        t.records.append(Record(rng.randint(1, top), gap=1))      # a gap as the last record
    t.validate()
    return t


def fix_reads(trace, memory):
    """Set the data of every read to what the memory returns, so the replay has
    no mismatches."""
    mem, out = list(memory), []
    for r in trace.records:
        if not r.gap and r.we:
            mem[r.addr] = r.data
        elif not r.gap:
            r = Record(r.delta, 0, r.addr, mem[r.addr])
        out.append(r)
    return Trace(trace.addr_w, trace.data_w, trace.delta_w, out)


IDLE = {
    "b2b": lambda rng: 0,
    "short": lambda rng: rng.choice([0, 0, 0, 1, 2, 5]),
    "mixed": lambda rng: rng.choice([0, 0, 1, 3, 14, 15, 16, 17, 40]),
    "long": lambda rng: rng.choice([0, 1, 254, 255, 256, 257, 510, 511, 700]),
}


class Case:
    def __init__(self, name, trace, memory, **kw):
        self.name, self.trace, self.memory = name, trace, memory
        self.rd_latency = kw.get("rd_latency", 1)
        self.timing = kw.get("timing", 1)
        self.use_rom = kw.get("use_rom", 1)
        self.fifo_depth = kw.get("fifo_depth", 1 << ROM_ADDR_W)
        self.fifo_out_reg = kw.get("fifo_out_reg", 0)
        self.sink_stall = kw.get("sink_stall", 0)
        self.src_stall = kw.get("src_stall", 0)
        self.hold = kw.get("hold", 0)
        self.flip = kw.get("flip")              # (addr, bit) or None
        self.seed = kw.get("seed", 1)
        # how the recorded stream is judged
        #   exact      equal to the model, record for record
        #   order      same accesses in the same order (timing not compared)
        #   lossy      a subsequence of the model's records; missing ones were counted
        self.judge = kw.get("judge", "exact")
        self.expect_underrun = kw.get("expect_underrun", 0)

    def params(self):
        t = self.trace
        return {"AW": t.addr_w, "DW": t.data_w, "DELTA_W": t.delta_w, "RD_LATENCY": self.rd_latency,
                "FIFO_DEPTH": self.fifo_depth, "FIFO_OUT_REG": self.fifo_out_reg,
                "ROM_ADDR_W": ROM_ADDR_W, "N_RECORDS": len(t.records), "USE_ROM": self.use_rom}


def cases(quick: bool):
    out = []
    rng = random.Random(2024)

    def image(addr_w, data_w, fill=True):
        return [rng.getrandbits(data_w) if fill else 0 for _ in range(1 << addr_w)]

    # 1. the three demo workloads, every mode
    for name, fn in workloads.WORKLOADS.items():
        mem = fn()
        trace = mem.trace(8)
        img = mem.initial + [0] * ((1 << trace.addr_w) - len(mem.initial))
        for lat in (1, 2):
            for timing in (1, 0):
                for rom in (1, 0):
                    out.append(Case(f"{name}_lat{lat}_t{timing}_{'rom' if rom else 'stream'}", trace, img,
                                    rd_latency=lat, timing=timing, use_rom=rom))
        out.append(Case(f"{name}_sinkstall", trace, img, sink_stall=128, seed=3))
        out.append(Case(f"{name}_outreg", trace, img, fifo_out_reg=1, rd_latency=2, sink_stall=40))

    # 2. random traces over widths, idle patterns, latency, timing and feeding
    shapes = [(10, 32, 8), (7, 16, 8), (4, 1, 2), (12, 64, 6), (6, 8, 4), (16, 32, 8), (9, 13, 3), (5, 40, 9)]
    n_seeds = 1 if quick else 4
    for aw, dw, dlw in shapes:
        for idle_name, idle in IDLE.items():
            if idle_name == "long" and dlw > 8:
                continue
            for seed in range(n_seeds):
                r = random.Random(f"{aw}-{dw}-{dlw}-{idle_name}-{seed}")
                n = r.choice([1, 2, 37, 200, 600]) if seed else 300
                if idle_name == "long":
                    n = min(n, 120)
                img = image(aw, dw)
                span = min(1 << aw, r.choice([4, 64, 1 << aw]))
                canonical = r.random() < 0.5
                trace = fix_reads(random_trace(r, aw, dw, dlw, n, span, idle, canonical), img)
                if len(trace.records) > (1 << ROM_ADDR_W):
                    continue
                lat, timing, rom = r.choice([1, 2]), r.choice([0, 1]), r.choice([0, 1])
                out.append(Case(f"rand_a{aw}_d{dw}_dl{dlw}_{idle_name}_s{seed}", trace, img,
                                rd_latency=lat, timing=timing, use_rom=rom,
                                sink_stall=r.choice([0, 0, 60, 200]), fifo_out_reg=r.choice([0, 1]),
                                seed=seed + 1))

    # 3. a source that stalls. Without timing the order must survive; with timing
    #    the player must report the underrun.
    for seed in range(2 if quick else 6):
        r = random.Random(f"stall-{seed}")
        aw, dw, dlw = r.choice(shapes[:4])
        img = image(aw, dw)
        trace = fix_reads(random_trace(r, aw, dw, dlw, 300, 1 << aw, IDLE["short"]), img)
        out.append(Case(f"srcstall_order_s{seed}", trace, img, use_rom=0, timing=0,
                        src_stall=r.choice([40, 128, 220]), rd_latency=r.choice([1, 2]),
                        sink_stall=r.choice([0, 100]), judge="order", seed=seed + 1))
        out.append(Case(f"srcstall_underrun_s{seed}", trace, img, use_rom=0, timing=1,
                        src_stall=128, rd_latency=r.choice([1, 2]), judge="order",
                        expect_underrun=1, seed=seed + 1))

    # 4. read mismatches: wrong data in the trace, and one flipped bit in the RAM
    for seed in range(2 if quick else 8):
        r = random.Random(f"mis-{seed}")
        aw, dw, dlw = r.choice(shapes[:4])
        img = image(aw, dw)
        good = fix_reads(random_trace(r, aw, dw, dlw, 250, min(1 << aw, 32), IDLE["short"]), img)
        recs = list(good.records)
        reads = [i for i, x in enumerate(recs) if not x.gap and not x.we]
        for i in r.sample(reads, min(len(reads), r.choice([1, 3, 20]))):
            x = recs[i]
            recs[i] = Record(x.delta, 0, x.addr, x.data ^ (1 << r.randrange(dw)))
        bad = Trace(aw, dw, dlw, recs)
        out.append(Case(f"mismatch_trace_s{seed}", bad, img, rd_latency=r.choice([1, 2]),
                        timing=r.choice([0, 1]), use_rom=r.choice([0, 1]), seed=seed + 1))
        # flip a bit of a word that is read before it is written
        written, target = set(), None
        for x in good.records:
            if x.gap:
                continue
            if x.we:
                written.add(x.addr)
            elif x.addr not in written:
                target = x.addr
                break
        if target is not None:
            out.append(Case(f"mismatch_bitflip_s{seed}", good, img, rd_latency=r.choice([1, 2]),
                            timing=r.choice([0, 1]), use_rom=r.choice([0, 1]),
                            flip=(target, r.randrange(dw)), seed=seed + 1))

    # 5. overflow: a small FIFO and a sink that is closed or slow
    for seed in range(2 if quick else 6):
        r = random.Random(f"ovf-{seed}")
        aw, dw, dlw = r.choice(shapes[:4])
        img = image(aw, dw)
        trace = fix_reads(random_trace(r, aw, dw, dlw, 400, 1 << aw, IDLE["short"]), img)
        depth = r.choice([2, 4, 16, 64])
        out.append(Case(f"overflow_hold_d{depth}_s{seed}", trace, img, fifo_depth=depth, hold=1,
                        rd_latency=r.choice([1, 2]), judge="lossy", seed=seed + 1))
        out.append(Case(f"overflow_slow_d{depth}_s{seed}", trace, img, fifo_depth=depth, sink_stall=230,
                        rd_latency=r.choice([1, 2]), fifo_out_reg=r.choice([0, 1]),
                        judge="lossy", seed=seed + 1))
    return out


# ---- running --------------------------------------------------------------------------
_compiled = {}


def compile_tb(params) -> pathlib.Path:
    key = tuple(sorted(params.items()))
    if key not in _compiled:
        out = BUILD / f"tb_{len(_compiled)}.vvp"
        cmd = ["iverilog", "-g2005", "-o", str(out)]
        for k, v in params.items():
            cmd += [f"-Ptb_loop.{k}={v}"]
        cmd += [str(ROOT / "tb" / "tb_loop.v")] + [str(f) for f in RTL]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode or r.stderr.strip():
            raise RuntimeError(f"iverilog failed:\n{r.stdout}{r.stderr}")
        _compiled[key] = out
    return _compiled[key]


def subsequence(part, whole) -> bool:
    it = iter(whole)
    return all(any(x == y for y in it) for x in part)


def run(case: Case):
    """Returns (list of problems, number of records checked)."""
    t = case.trace
    d = BUILD / case.name
    d.mkdir(parents=True, exist_ok=True)
    write_memh(t, d / "trace.hex")
    digits = (t.data_w + 3) // 4
    (d / "init.hex").write_text("".join(f"{v:0{digits}x}\n" for v in case.memory))
    vvp = compile_tb(case.params())
    args = ["vvp", "-n", str(vvp), f"+trace={(d / 'trace.hex').as_posix()}", f"+init={(d / 'init.hex').as_posix()}",
            f"+out={(d / 'out.hex').as_posix()}", f"+timing={case.timing}", f"+sink_stall={case.sink_stall}",
            f"+src_stall={case.src_stall}", f"+hold={case.hold}", f"+seed={case.seed}"]
    memory = list(case.memory)
    if case.flip:
        args += [f"+flip_addr={case.flip[0]}", f"+flip_bit={case.flip[1]}"]
        memory[case.flip[0]] ^= 1 << case.flip[1]
    r = subprocess.run(args, capture_output=True, text=True)
    m = re.search(r"^RESULT (.*)$", r.stdout, re.M)
    if not m:
        return [f"no RESULT line: {r.stdout.strip()[-300:]} {r.stderr.strip()[-300:]}"], 0
    res = dict(kv.split("=") for kv in m.group(1).split())

    model = play(t, memory, timing=bool(case.timing))
    want = model.recorded(t.addr_w, t.data_w, t.delta_w).records
    try:
        got = read_memh(d / "out.hex", t.addr_w, t.data_w, t.delta_w).records
    except TraceError as e:
        return [f"the recorded trace is not valid: {e}"], len(want)
    bad = []
    if res["done"] != "1":
        bad.append("done is not 1")
    if int(res["proto"]):
        bad.append(f"{res['proto']} record-stream protocol errors (valid or data changed while stalled)")
    if int(res["mismatches"]) != model.mismatch_count:
        bad.append(f"mismatch_count {res['mismatches']}, model {model.mismatch_count}")
    elif model.first_mismatch:
        first = tuple(int(res[k], 16) for k in ("first_addr", "first_exp", "first_act"))
        if first != model.first_mismatch:
            bad.append(f"first mismatch {first}, model {model.first_mismatch}")
    if int(res["underrun"]) != case.expect_underrun:
        bad.append(f"underrun {res['underrun']}, expected {case.expect_underrun}")
    if int(res["records"]) != len(got):
        bad.append("record count and file length differ")

    if case.judge == "exact":
        if int(res["overflow"]) or int(res["dropped"]):
            bad.append(f"unexpected overflow ({res['dropped']} dropped)")
        if got != want:
            i = next((i for i, (a, b) in enumerate(zip(got, want)) if a != b), min(len(got), len(want)))
            bad.append(f"recorded trace differs at record {i} of {len(want)} (got {len(got)}): "
                       f"{got[i] if i < len(got) else None} != {want[i] if i < len(want) else None}")
    elif case.judge == "order":
        if int(res["overflow"]) or int(res["dropped"]):
            bad.append(f"unexpected overflow ({res['dropped']} dropped)")
        a = [(x.we, x.addr, x.data) for x in got if not x.gap]
        b = [(x.we, x.addr, x.data) for x in want if not x.gap]
        if a != b:
            bad.append("recorded accesses differ from the model")
    else:   # lossy
        dropped = int(res["dropped"])
        if dropped == 0 or res["overflow"] != "1":
            bad.append("the case did not overflow")
        if (res["overflow"] == "1") != (dropped > 0):
            bad.append("overflow flag and drop count disagree")
        if len(got) + dropped != len(want):
            bad.append(f"{len(got)} records + {dropped} dropped != {len(want)} produced")
        if not subsequence(got, want):
            bad.append("the surviving records are not a subsequence of the model's")
        if case.hold and got != want[:len(got)]:
            bad.append("with the sink closed the surviving records must be the first ones")
        if len(got) < case.fifo_depth:
            bad.append(f"only {len(got)} records survived with a FIFO of {case.fifo_depth}")
    return bad, len(want)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()
    BUILD.mkdir(parents=True, exist_ok=True)
    todo = [c for c in cases(a.quick) if a.only in c.name]
    t0, failed, records = time.time(), 0, 0
    for c in todo:
        bad, n = run(c)
        records += n
        if bad:
            failed += 1
            print(f"FAIL {c.name}: " + "; ".join(bad))
        elif a.verbose:
            print(f"ok   {c.name} ({n} records)")
    print(f"{len(todo) - failed}/{len(todo)} cases passed, {records} records checked, "
          f"{len(_compiled)} testbench builds, {time.time() - t0:.0f} s")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
