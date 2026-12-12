import pytest

from memtrace import load
from memtrace.__main__ import main


def test_demo_convert_stats_validate(tmp_path, capsys):
    assert main(["demo", "--out", str(tmp_path)]) == 0
    for name in ("array_sum", "binary_search", "insertion_sort"):
        a = load(tmp_path / f"{name}.mtr")
        assert load(tmp_path / f"{name}.txt").records == a.records
        assert load(tmp_path / f"{name}.hex", a.addr_w, a.data_w).records == a.records
        assert len((tmp_path / f"{name}.init.hex").read_text().splitlines()) > 0
    capsys.readouterr()

    src = tmp_path / "insertion_sort.mtr"
    assert main(["convert", str(src), str(tmp_path / "x.txt")]) == 0
    assert main(["convert", str(tmp_path / "x.txt"), str(tmp_path / "y.hex")]) == 0
    assert main(["convert", str(tmp_path / "y.hex"), str(tmp_path / "z.mtr"), "--addr-w", "7", "--data-w", "16"]) == 0
    assert (tmp_path / "z.mtr").read_bytes() == src.read_bytes()

    assert main(["convert", str(src), str(tmp_path / "c.mtr"), "--canonical", "--out-delta-w", "3"]) == 0
    c = load(tmp_path / "c.mtr")
    assert c.delta_w == 3 and list(c.accesses()) == list(load(src).accesses())

    capsys.readouterr()
    assert main(["stats", str(src)]) == 0
    out = capsys.readouterr().out
    assert "4959 accesses" in out and "reuse distance" in out
    assert main(["validate", str(src), "--canonical"]) == 0


def test_errors_return_1(tmp_path, capsys):
    (tmp_path / "bad.mtr").write_bytes(b"nope")
    assert main(["validate", str(tmp_path / "bad.mtr")]) == 1
    assert "error" in capsys.readouterr().err
    assert main(["stats", str(tmp_path / "missing.mtr")]) == 1
    (tmp_path / "t.hex").write_text("0\n")
    assert main(["stats", str(tmp_path / "t.hex")]) == 1


def test_plot(tmp_path):
    pytest.importorskip("matplotlib")
    main(["demo", "--out", str(tmp_path)])
    assert main(["plot", str(tmp_path / "binary_search.mtr"), str(tmp_path / "p.png")]) == 0
    assert (tmp_path / "p.png").stat().st_size > 5000
