#!/usr/bin/env python3
"""Lint every block with Verilator (-Wall) over a set of parameter corners.

    python scripts/lint.py

Each block is linted with its default parameters, with corner values (minimum
sizes, non-power-of-two sizes, every mode), and with each configuration listed in
ppa/configs.txt. Exits non-zero on any warning or error.
"""
import os
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
RTL = sorted(str(p.relative_to(ROOT).as_posix()) for p in (ROOT / "rtl").glob("*.v"))

CASES = {
    "ram_sdp": [{}, {"DATA_W": 56, "ADDR_W": 9, "RDW_MODE": 2, "OUT_REG": 1}],
    "fifo_fwft_ctrl": [{}, {"OUT_REG": 1}],
    "sync_fifo_ctrl": [{}, {"ADDR_W": 1}, {"ADDR_W": 9}],
    "axis_fifo": [{}, {"DATA_W": 58, "DEPTH": 512, "OUT_REG": 1}],
    "sync_ram": [{}, {"AW": 1, "DW": 1}, {"AW": 12, "DW": 64, "RD_LATENCY": 2}],
    "trace_rom": [{}, {"REC_W": 6, "ADDR_W": 1, "N_RECORDS": 1}, {"REC_W": 138, "ADDR_W": 4, "N_RECORDS": 16},
                  {"REC_W": 58, "ADDR_W": 10, "N_RECORDS": 1000}],
    "mem_trace_recorder": [{}, {"AW": 1, "DW": 1, "DELTA_W": 2, "FIFO_DEPTH": 2, "CNT_W": 1},
                           {"AW": 32, "DW": 64, "RD_LATENCY": 2, "FIFO_DEPTH": 512, "FIFO_OUT_REG": 1},
                           {"AW": 9, "DW": 13, "DELTA_W": 3, "RD_LATENCY": 3, "FIFO_DEPTH": 4, "CNT_W": 8}],
    "mem_trace_player": [{}, {"AW": 1, "DW": 1, "DELTA_W": 2, "CNT_W": 1},
                         {"AW": 32, "DW": 64, "RD_LATENCY": 2}, {"AW": 9, "DW": 13, "DELTA_W": 3, "RD_LATENCY": 3}],
    "mem_trace_player_rom": [{}, {"AW": 4, "DW": 1, "DELTA_W": 2, "ROM_ADDR_W": 3, "N_RECORDS": 5},
                             {"RD_LATENCY": 2, "ROM_ADDR_W": 12, "N_RECORDS": 4096}],
}


def ppa_cases():
    for line in (ROOT / "ppa" / "configs.txt").read_text().splitlines():
        parts = line.split()
        if not parts or parts[0].startswith("#"):
            continue
        params = {}
        if len(parts) > 3 and parts[3] != "-":
            params = dict(kv.split("=") for kv in parts[3].split(","))
        yield parts[1], params


def find_verilator():
    """(executable, environment). On Windows the `verilator` launcher is a Perl
    script, so call the binary directly and tell it where its files are."""
    env = dict(os.environ)
    exe = shutil.which("verilator")
    if os.name == "nt":
        exe = shutil.which("verilator_bin") or exe
        if exe and "VERILATOR_ROOT" not in env:
            env["VERILATOR_ROOT"] = str(pathlib.Path(exe).resolve().parents[1] / "share" / "verilator")
    if not exe:
        sys.exit("verilator not found on PATH")
    return exe, env


def main():
    exe, env = find_verilator()
    cases = [(top, p) for top, plist in CASES.items() for p in plist]
    if (ROOT / "ppa" / "configs.txt").exists():
        cases += list(ppa_cases())
    bad = 0
    for top, params in cases:
        cmd = [exe, "--lint-only", "-Wall", "--top-module", top]
        cmd += [f"-G{k}={v}" for k, v in params.items()] + RTL
        r = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True)
        msg = "\n".join(l for l in (r.stdout + r.stderr).splitlines() if not l.startswith("- "))
        if r.returncode != 0 or msg.strip():
            bad += 1
            print(f"[FAIL] {top} {params}\n{msg}")
    print(f"lint: {len(cases) - bad}/{len(cases)} parameter sets clean ({len(CASES)} modules)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
