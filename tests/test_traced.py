import pytest

from memtrace import Record, TracedMemory, play, workloads


def test_reads_and_writes_are_logged():
    mem = TracedMemory(8, data_w=8, init=[5, 6, 7])
    assert mem[1] == 6
    mem[2] = mem[0] + 300        # wraps to 8 bits
    mem.idle(4)
    assert mem[-1] == 0
    t = mem.trace()
    assert t.addr_w == 3 and t.data_w == 8
    assert t.records == [Record(0, 0, 1, 6), Record(0, 0, 0, 5), Record(0, 1, 2, (5 + 300) & 0xFF),
                         Record(4, 0, 7, 0)]
    assert mem.contents()[:3] == [5, 6, 49]
    assert mem.initial[:3] == [5, 6, 7]


def test_cost_adds_idle_clocks():
    mem = TracedMemory(4, cost=3)
    mem[0] = 1
    mem[1] = 2
    assert [r.delta for r in mem.trace().records] == [0, 3]


def test_long_idle_becomes_gap_records():
    mem = TracedMemory(4)
    mem[0] = 1
    mem.idle(600)
    mem[1] = 2
    recs = mem.trace(8).records
    assert [(r.gap, r.delta) for r in recs] == [(0, 0), (1, 255), (1, 255), (0, 90)]


@pytest.mark.parametrize("bad", [4, -5, 1.0, slice(0, 2)])
def test_bad_index(bad):
    mem = TracedMemory(4)
    with pytest.raises((IndexError, TypeError)):
        mem[bad]


def test_sizes():
    assert TracedMemory(1).addr_w == 1
    assert TracedMemory(2).addr_w == 1
    assert TracedMemory(3).addr_w == 2
    assert TracedMemory(1024).addr_w == 10
    assert TracedMemory(1025).addr_w == 11
    with pytest.raises(ValueError):
        TracedMemory(0)
    with pytest.raises(ValueError):
        TracedMemory(20, addr_w=4)
    with pytest.raises(ValueError):
        TracedMemory(4).idle(-1)


def test_array_sum():
    mem = workloads.array_sum(n=50, seed=9)
    assert mem.contents()[50] == sum(mem.initial[:50]) & 0xFFFFFFFF
    t = mem.trace()
    assert len(t) == 51 and sum(r.we for r in t.records) == 1


def test_insertion_sort_sorts():
    mem = workloads.insertion_sort(n=40, seed=4)
    assert mem.contents() == sorted(mem.initial)


def test_binary_search_only_reads():
    mem = workloads.binary_search(n=128, lookups=20)
    t = mem.trace()
    assert all(not r.we for r in t.records if not r.gap)
    assert mem.contents() == mem.initial


@pytest.mark.parametrize("name", list(workloads.WORKLOADS))
def test_workloads_are_reproducible_and_replay_clean(name):
    a, b = workloads.WORKLOADS[name](), workloads.WORKLOADS[name]()
    assert a.trace().records == b.trace().records
    res = play(a.trace(), a.initial)
    assert res.mismatch_count == 0 and res.first_mismatch is None
    assert res.memory == a.contents()
    assert res.recorded(a.addr_w, a.data_w, 8).records == a.trace().records
