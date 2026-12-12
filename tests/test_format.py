import random

import pytest

from memtrace import (Record, Trace, TraceError, canonical, from_cycles, load, read_binary, read_memh,
                      read_text, save, write_binary, write_memh, write_text)
from memtrace.format import pack, unpack

SHAPES = [(1, 1, 2), (4, 1, 2), (7, 16, 8), (10, 32, 8), (12, 64, 6), (64, 255, 32), (9, 13, 3), (33, 65, 17)]


def rand_trace(seed, addr_w, data_w, delta_w, n=200):
    rng = random.Random(seed)
    t = Trace(addr_w, data_w, delta_w)
    for _ in range(n):
        if rng.random() < 0.2:
            t.records.append(Record(rng.randint(1, t.max_delta), gap=1))
        else:
            t.records.append(Record(rng.randint(0, t.max_delta), rng.getrandbits(1),
                                    rng.getrandbits(addr_w), rng.getrandbits(data_w)))
    return t


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("form", ["mtr", "txt", "hex"])
def test_round_trip(tmp_path, shape, form):
    t = rand_trace(str(shape), *shape)
    path = tmp_path / f"t.{form}"
    save(t, path)
    back = load(path, shape[0], shape[1], shape[2])
    assert (back.addr_w, back.data_w, back.delta_w) == shape
    assert back.records == t.records


@pytest.mark.parametrize("shape", SHAPES)
def test_conversions_agree(tmp_path, shape):
    t = rand_trace("c" + str(shape), *shape)
    write_binary(t, tmp_path / "a.mtr")
    write_text(read_binary(tmp_path / "a.mtr"), tmp_path / "b.txt")
    write_memh(read_text(tmp_path / "b.txt"), tmp_path / "c.hex")
    assert read_memh(tmp_path / "c.hex", *shape).records == t.records


def test_empty_trace(tmp_path):
    t = Trace(8, 8, 4)
    for form in ("mtr", "txt"):
        save(t, tmp_path / f"e.{form}")
        assert load(tmp_path / f"e.{form}").records == []


def test_binary_layout(tmp_path):
    t = Trace(16, 32, 8, [Record(3, 1, 0x1234, 0xDEADBEEF), Record(255, gap=1)])
    write_binary(t, tmp_path / "t.mtr")
    raw = (tmp_path / "t.mtr").read_bytes()
    assert raw[:4] == b"MTRC"
    assert raw[4:6] == b"\x01\x00"
    assert tuple(raw[6:9]) == (16, 32, 8)
    assert raw[9:12] == b"\x00\x00\x00"
    assert int.from_bytes(raw[12:16], "little") == 2
    assert raw[16:24] == bytes([3, 1, 0x34, 0x12, 0xEF, 0xBE, 0xAD, 0xDE])
    assert raw[24:32] == bytes([255, 2, 0, 0, 0, 0, 0, 0])
    assert len(raw) == 32


def test_text_layout(tmp_path):
    t = Trace(16, 32, 8, [Record(0, 0, 0x10, 0x2A), Record(3, 1, 0x11, 0xFF), Record(255, gap=1)])
    write_text(t, tmp_path / "t.txt")
    assert (tmp_path / "t.txt").read_text().splitlines() == [
        "memtrace 1 addr_w=16 data_w=32 delta_w=8",
        "R +0 0x0010 0x0000002a",
        "W +3 0x0011 0x000000ff",
        "G +255",
    ]


def test_text_comments_and_blank_lines(tmp_path):
    (tmp_path / "t.txt").write_text("# a trace\n\nmemtrace 1 addr_w=4 data_w=8 delta_w=4\nR +1 0x3 0x7f  # first\n\nG +15\n")
    t = read_text(tmp_path / "t.txt")
    assert t.records == [Record(1, 0, 3, 0x7F), Record(15, gap=1)]


def test_memh_word_layout():
    t = Trace(4, 8, 3)
    r = Record(5, 1, 0xA, 0x3C)
    assert pack(t, r) == (0b01 << 15) | (5 << 12) | (0xA << 8) | 0x3C
    assert unpack(t, pack(t, r)) == r
    g = Record(7, gap=1)
    assert pack(t, g) == (0b10 << 15) | (7 << 12)
    assert unpack(t, pack(t, g)) == g


@pytest.mark.parametrize("mutate, message", [
    (lambda b: b"XTRC" + b[4:], "magic"),
    (lambda b: b[:4] + b"\x02\x00" + b[6:], "version"),
    (lambda b: b[:-1], "bytes"),
    (lambda b: b + b"\x00", "bytes"),
    (lambda b: b[:10], "header"),
    (lambda b: b[:17] + b"\x04" + b[18:], "reserved"),
    (lambda b: b[:6] + b"\x00" + b[7:], "addr_w"),
])
def test_binary_errors(tmp_path, mutate, message):
    t = Trace(8, 8, 8, [Record(1, 1, 2, 3), Record(0, 0, 4, 5)])
    write_binary(t, tmp_path / "t.mtr")
    (tmp_path / "bad.mtr").write_bytes(mutate((tmp_path / "t.mtr").read_bytes()))
    with pytest.raises(TraceError, match=message):
        read_binary(tmp_path / "bad.mtr")


@pytest.mark.parametrize("text", [
    "",
    "memtrace 2 addr_w=4 data_w=8 delta_w=4\n",
    "memtrace 1 addr_w=4 data_w=8\n",
    "memtrace 1 addr_w=4 data_w=8 delta_w=4\nX +1 0x1 0x1\n",
    "memtrace 1 addr_w=4 data_w=8 delta_w=4\nR 1 0x1 0x1\n",
    "memtrace 1 addr_w=4 data_w=8 delta_w=4\nR +1 0x1\n",
    "memtrace 1 addr_w=4 data_w=8 delta_w=4\nR +1 0x10 0x1\n",
    "memtrace 1 addr_w=4 data_w=8 delta_w=4\nR +1 0x1 0x100\n",
    "memtrace 1 addr_w=4 data_w=8 delta_w=4\nR +16 0x1 0x1\n",
    "memtrace 1 addr_w=4 data_w=8 delta_w=4\nG +0\n",
    "R +1 0x1 0x1\n",
])
def test_text_errors(tmp_path, text):
    (tmp_path / "t.txt").write_text(text)
    with pytest.raises(TraceError):
        read_text(tmp_path / "t.txt")


def test_memh_errors(tmp_path):
    (tmp_path / "t.hex").write_text("zz\n")
    with pytest.raises(TraceError):
        read_memh(tmp_path / "t.hex", 4, 8, 4)
    (tmp_path / "t.hex").write_text("fffffff\n")
    with pytest.raises(TraceError, match="wider"):
        read_memh(tmp_path / "t.hex", 4, 8, 4)
    with pytest.raises(TraceError, match="needs"):
        load(tmp_path / "t.hex")


@pytest.mark.parametrize("record", [
    Record(-1), Record(256), Record(0, 2), Record(0, 0, 256), Record(0, 0, 0, 1 << 16),
    Record(0, gap=1), Record(3, 1, gap=1), Record(3, 0, 1, gap=1), Record(3, 0, 0, 1, gap=1),
])
def test_validate_rejects(record):
    with pytest.raises(TraceError):
        Trace(8, 16, 8, [record]).validate()


@pytest.mark.parametrize("widths", [(0, 8, 8), (65, 8, 8), (8, 0, 8), (8, 256, 8), (8, 8, 1), (8, 8, 33)])
def test_validate_widths(widths):
    with pytest.raises(TraceError):
        Trace(*widths).validate()


def test_canonical_form_check():
    Trace(8, 8, 4, [Record(15, gap=1), Record(14, 0, 1, 1)]).validate(canonical_form=True)
    with pytest.raises(TraceError):
        Trace(8, 8, 4, [Record(7, gap=1)]).validate(canonical_form=True)
    with pytest.raises(TraceError):
        Trace(8, 8, 4, [Record(15, 0, 1, 1)]).validate(canonical_form=True)


@pytest.mark.parametrize("idle, delta_w, want", [
    (0, 4, [0]), (14, 4, [14]), (15, 4, ["g", 0]), (16, 4, ["g", 1]), (44, 4, ["g", "g", 14]),
    (45, 4, ["g", "g", "g", 0]), (3, 2, ["g", 0]), (7, 2, ["g", "g", 1]),
])
def test_from_cycles_gaps(idle, delta_w, want):
    t = from_cycles([(0, 1, 1, 1), (1 + idle, 0, 2, 2)], 8, 8, delta_w)
    got = ["g" if r.gap else r.delta for r in t.records[1:]]
    assert got == want
    assert [a[0] for a in t.accesses()] == [0, 1 + idle]


def test_from_cycles_rejects_overlap():
    with pytest.raises(TraceError):
        from_cycles([(5, 0, 1, 1), (5, 0, 2, 2)], 8, 8)


@pytest.mark.parametrize("shape", SHAPES[:5])
def test_canonical_keeps_cycles(shape):
    t = rand_trace("k" + str(shape), *shape)
    c = canonical(t)
    c.validate(canonical_form=True)
    assert list(c.accesses()) == list(t.accesses())
    for other in (3, 11):
        assert list(canonical(t, other).accesses()) == list(t.accesses())
