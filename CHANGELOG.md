# Changelog

## 1.0.0 (2026-12-12)

- Trace format with binary, text and `$readmemh` forms, and converters between them.
- `mem_trace_recorder`: passive tap on a synchronous memory port, with a record FIFO, an overflow flag and a drop count.
- `mem_trace_player`: replay with recorded timing or at full speed, read checking, first-mismatch capture.
- `trace_rom` and a ROM-fed player.
- `memtrace` Python package: traced memory, three demo workloads, a player model, access-pattern statistics and plots.
- Loop regression against the model, unit tests, lint, synthesis check, mutation check, PPA flow.
