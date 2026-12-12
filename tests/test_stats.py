import random
from collections import Counter

import pytest

from memtrace import Record, Trace, from_cycles, stats, workloads
from memtrace.stats import log2_buckets, report, reuse_distances


def brute_reuse(addrs):
    out = []
    for i, a in enumerate(addrs):
        prev = max((j for j in range(i) if addrs[j] == a), default=None)
        out.append(None if prev is None else len(set(addrs[prev + 1:i])))
    return out


@pytest.mark.parametrize("seed", range(8))
def test_reuse_distance_matches_brute_force(seed):
    rng = random.Random(seed)
    addrs = [rng.randrange(rng.choice([2, 8, 40])) for _ in range(300)]
    assert reuse_distances(addrs) == brute_reuse(addrs)


def test_reuse_distance_examples():
    assert reuse_distances([1, 1]) == [None, 0]
    assert reuse_distances([1, 2, 1]) == [None, None, 1]
    assert reuse_distances([1, 2, 2, 2, 1]) == [None, None, 0, 0, 1]
    assert reuse_distances([1, 2, 3, 2, 1]) == [None, None, None, 1, 2]
    assert reuse_distances([]) == []


def test_counts():
    t = from_cycles([(0, 1, 10, 0), (1, 0, 11, 0), (2, 0, 10, 0), (300, 1, 12, 0), (301, 0, 10, 0)], 8, 8, 8)
    s = stats(t, window=100)
    assert (s.accesses, s.reads, s.writes, s.gaps) == (5, 3, 2, 1)
    assert s.records == 6
    assert s.cycles == 302
    assert (s.footprint, s.footprint_read, s.footprint_written) == (3, 2, 2)
    assert (s.min_addr, s.max_addr) == (10, 12)
    assert s.strides == Counter({1: 1, -1: 1, 2: 1, -2: 1})
    assert s.first_touches == 3
    assert s.reuse == Counter({1: 2})
    assert s.per_window == [3, 0, 0, 2]
    assert s.write_fraction == pytest.approx(0.4)
    assert s.sequential_fraction == pytest.approx(0.25)
    assert s.accesses_per_clock == pytest.approx(5 / 302)


def test_empty_and_single():
    s = stats(Trace(8, 8, 8))
    assert s.accesses == 0 and s.write_fraction == 0 and s.accesses_per_clock == 0 and s.per_window == []
    s = stats(Trace(8, 8, 8, [Record(0, 0, 3, 0)]))
    assert (s.accesses, s.cycles, s.footprint, s.first_touches) == (1, 1, 1, 1)
    assert s.strides == Counter() and s.per_window == [1]
    assert "records" in report(Trace(8, 8, 8))


def test_sums_are_consistent():
    for fn in workloads.WORKLOADS.values():
        t = fn().trace()
        s = stats(t)
        assert s.reads + s.writes == s.accesses
        assert sum(s.strides.values()) == s.accesses - 1
        assert sum(s.reuse.values()) + s.first_touches == s.accesses
        assert s.first_touches == s.footprint
        assert sum(s.per_window) == s.accesses
        assert max(s.reuse, default=0) < s.footprint


def test_workload_shapes():
    s = stats(workloads.array_sum().trace())
    assert s.sequential_fraction == 1.0 and not s.reuse
    s = stats(workloads.insertion_sort().trace())
    assert 0.4 < s.write_fraction < 0.6
    s = stats(workloads.binary_search().trace())
    assert s.writes == 0 and s.accesses_per_clock < 0.5


def test_statistics_do_not_depend_on_the_data():
    a = from_cycles([(i, i % 2, i % 5, 0) for i in range(50)], 8, 8)
    b = from_cycles([(i, i % 2, i % 5, (i * 37) % 256) for i in range(50)], 8, 8)
    assert stats(a) == stats(b)


def test_log2_buckets():
    assert log2_buckets(Counter({0: 1, 1: 2, 2: 3, 3: 4, 4: 5, 7: 6, 8: 7})) == [
        ("0", 1), ("1", 2), ("2 to 3", 7), ("4 to 7", 11), ("8 to 15", 7)]
    assert log2_buckets(Counter({-5: 1, -1: 2, 0: 3, 6: 4}), signed=True) == [
        ("-7 to -4", 1), ("-1", 2), ("0", 3), ("4 to 7", 4)]
