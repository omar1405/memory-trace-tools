from memtrace import Record, Trace, play, recorded_trace


def T(records, delta_w=4):
    return Trace(4, 8, delta_w, records)


def test_timing_is_kept():
    t = T([Record(0, 1, 1, 10), Record(3, 0, 1, 10), Record(15, gap=1), Record(2, 0, 2, 0)])
    res = play(t, [0] * 16)
    assert [a[0] for a in res.accesses] == [0, 4, 22]
    assert res.mismatch_count == 0
    assert recorded_trace(t, [0] * 16).records == t.records


def test_fast_mode_drops_the_idle_clocks():
    t = T([Record(0, 1, 1, 10), Record(3, 0, 1, 10), Record(15, gap=1), Record(2, 0, 2, 0)])
    res = play(t, [0] * 16, timing=False)
    assert [a[0] for a in res.accesses] == [0, 1, 3]       # the gap record takes one clock
    assert [r.delta for r in recorded_trace(t, [0] * 16, timing=False).records] == [0, 0, 1]


def test_small_gaps_are_merged_into_the_recorder_form():
    t = T([Record(0, 1, 1, 1), Record(7, gap=1), Record(7, gap=1), Record(5, 1, 2, 2)])
    got = recorded_trace(t, [0] * 16).records
    assert got == [Record(0, 1, 1, 1), Record(15, gap=1), Record(4, 1, 2, 2)]


def test_trailing_idle():
    t = T([Record(0, 1, 1, 1), Record(15, gap=1), Record(14, gap=1)])
    assert recorded_trace(t, [0] * 16).records == [Record(0, 1, 1, 1), Record(15, gap=1)]
    t = T([Record(0, 1, 1, 1), Record(14, gap=1)])
    assert recorded_trace(t, [0] * 16).records == [Record(0, 1, 1, 1)]


def test_mismatches_are_counted_and_the_first_is_kept():
    mem = [0] * 16
    mem[3], mem[4] = 7, 9
    t = T([Record(0, 0, 3, 7), Record(0, 0, 4, 8), Record(0, 1, 3, 1), Record(0, 0, 3, 7), Record(0, 0, 3, 1)])
    res = play(t, mem)
    assert res.mismatch_count == 2
    assert res.first_mismatch == (4, 8, 9)
    # the recorder sees what the memory returned, not what the trace expected
    assert [r.data for r in res.recorded(4, 8, 4).records] == [7, 9, 1, 1, 1]
    assert res.memory[3] == 1


def test_memory_is_not_modified():
    mem = [0] * 16
    play(T([Record(0, 1, 0, 5)]), mem)
    assert mem == [0] * 16


def test_empty():
    res = play(T([]), [0] * 16)
    assert res.accesses == [] and res.recorded(4, 8, 4).records == []
