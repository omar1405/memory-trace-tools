#!/usr/bin/env python3
"""Draw the README figures into docs/img/.

    python scripts/make_figures.py

workloads.png   the three demo workloads: address against time, stride and
                reuse-distance histograms (from the traces `memtrace demo` writes)
loop.png        block diagram of the loop test
"""
import pathlib
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from memtrace import stats, workloads  # noqa: E402
from memtrace.stats import log2_buckets  # noqa: E402

OUT = ROOT / "docs" / "img"
BLUE, ORANGE, GREEN = "#257de0", "#f47230", "#00b894"
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"


def style(ax):
    ax.grid(True, color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.tick_params(colors=INK2, labelsize=8)


def workloads_figure():
    names = {"array_sum": "Array sum", "binary_search": "Binary search", "insertion_sort": "Insertion sort"}
    fig, axs = plt.subplots(3, 3, figsize=(12.5, 9.2), gridspec_kw={"width_ratios": [1.5, 1, 1]})
    for row, (key, title) in enumerate(names.items()):
        trace = workloads.WORKLOADS[key]().trace()
        acc = list(trace.accesses())
        s = stats(trace)
        ax = axs[row][0]
        rd = [(c, a) for c, we, a, _ in acc if not we]
        wr = [(c, a) for c, we, a, _ in acc if we]
        if rd:
            ax.scatter(*zip(*rd), s=4, color=BLUE, linewidths=0, label=f"read ({len(rd):,})")
        if wr:
            ax.scatter(*zip(*wr), s=4, color=ORANGE, linewidths=0, label=f"write ({len(wr):,})")
        ax.set_title(f"{title}: address against time", loc="left", fontsize=10, color=INK)
        ax.set_xlabel("clock", color=INK2, fontsize=9)
        ax.set_ylabel("address", color=INK2, fontsize=9)
        ax.legend(fontsize=8, frameon=False, markerscale=3, loc="upper left")
        style(ax)
        for ax, hist, name, col, signed in ((axs[row][1], s.strides, "Stride (address change)", GREEN, True),
                                            (axs[row][2], s.reuse, "Reuse distance (distinct addresses)", BLUE, False)):
            buckets = log2_buckets(hist, signed=signed)
            if buckets:
                ax.bar(range(len(buckets)), [n for _, n in buckets], color=col, width=0.7)
                ax.set_xticks(range(len(buckets)))
                ax.set_xticklabels([k for k, _ in buckets], rotation=60, ha="right", fontsize=7)
            else:
                ax.text(0.5, 0.5, "no address is used twice", ha="center", va="center",
                        transform=ax.transAxes, color=INK2, fontsize=9)
                ax.set_xticks([])
            ax.set_ylabel("accesses", color=INK2, fontsize=9)
            ax.set_title(name, loc="left", fontsize=10, color=INK)
            style(ax)
            ax.grid(False, axis="x")
    fig.tight_layout()
    fig.savefig(OUT / "workloads.png", dpi=150)
    plt.close(fig)


def loop_figure():
    fig, ax = plt.subplots(figsize=(11, 3.6))
    ax.set_xlim(0, 11)
    ax.set_ylim(0, 3.6)
    ax.axis("off")

    def box(x, y, w, h, text, color):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.08",
                                    fc=color + "22", ec=color, lw=1.4))
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=9.5, color=INK)

    def arrow(x0, y0, x1, y1, text="", dy=0.14, **kw):
        ax.add_patch(FancyArrowPatch((x0, y0), (x1, y1), arrowstyle="-|>", mutation_scale=12,
                                     color=INK2, lw=1.2, **kw))
        if text:
            ax.text((x0 + x1) / 2, (y0 + y1) / 2 + dy, text, ha="center", fontsize=8, color=INK2)

    box(0.2, 2.1, 1.7, 1.0, "trace_rom\nor a stream", BLUE)
    box(2.9, 2.1, 2.0, 1.0, "mem_trace_player", BLUE)
    box(6.2, 2.1, 1.7, 1.0, "sync_ram", GREEN)
    box(6.0, 0.3, 2.1, 1.0, "mem_trace_recorder", ORANGE)
    box(9.2, 0.3, 1.6, 1.0, "recorded\ntrace", ORANGE)
    arrow(1.9, 2.6, 2.9, 2.6, "records")
    arrow(4.9, 2.8, 6.2, 2.8, "en, we, addr, wdata")
    arrow(6.2, 2.4, 4.9, 2.4, "rdata", dy=-0.24)
    arrow(5.55, 2.8, 5.55, 1.05, connectionstyle="arc3")
    arrow(5.55, 1.05, 6.0, 1.05)
    ax.text(5.45, 1.6, "tap\n(inputs only)", ha="right", va="center", fontsize=8, color=INK2)
    arrow(8.1, 0.8, 9.2, 0.8, "records")
    ax.text(3.9, 1.75, "mismatch_count,\nfirst mismatch, done", ha="center", va="top", fontsize=8, color=INK2)
    ax.text(7.05, 0.12, "overflow, dropped", ha="center", fontsize=8, color=INK2)
    fig.tight_layout()
    fig.savefig(OUT / "loop.png", dpi=150)
    plt.close(fig)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    workloads_figure()
    loop_figure()
    print(f"wrote {OUT / 'workloads.png'} and {OUT / 'loop.png'}")


if __name__ == "__main__":
    main()
