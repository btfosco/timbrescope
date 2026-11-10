"""Intermodulation: the three standards against a device whose second- and third-order terms are known, a clean
loopback under the floor, and a sweep in watts on an amplifier that clips."""
import csv
import math

import pytest

from app import engine as E
from app import imd as I
from app import settings as ST
from app.readings import readings_rows, write_csv
from qa403 import QA403
from qa403.fake import FakeAnalyzer


def qa_with(**kw):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **kw)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    return qa


def run(qa, **g):
    s = ST.defaults()
    s["imd"].update(dict(fft=65536), **g)
    return I.analyse(I.acquire(E.Ctx(qa, s)), s), s


def test_second_order_sidebands_match_theory():
    a2, level = 0.02, -6.0
    qa = qa_with(distortion=(a2, 0.0))
    peak = math.sqrt(2) * 10 ** (level / 20)
    r, _ = run(qa, std="SMPTE", level=level)
    a_low = peak * 0.8
    expect = math.sqrt(2) * a2 * a_low                    # two sidebands, each a2 A1 A2, against A2
    assert 10 ** (r["channels"]["L"]["imd"] / 20) == pytest.approx(expect, rel=0.01)
    assert r["channels"]["L"]["d2"] == pytest.approx(r["channels"]["L"]["imd"], abs=0.01)
    r, _ = run(qa, std="CCIF", level=level)
    assert 10 ** (r["channels"]["L"]["d2"] / 20) == pytest.approx(a2 * peak / 2, rel=0.01)   # the 1 kHz tone, against one tone


def test_third_order_and_a_clean_loopback():
    qa = qa_with(distortion=(0.0, 0.05))
    r, _ = run(qa, std="DIN", level=-6.0)
    d2 = r["channels"]["L"]["d2"]
    assert r["channels"]["L"]["d3"] > -40 and (d2 is None or d2 < -120)        # a pure cubic: no second order to speak of
    clean = qa_with()
    r, _ = run(clean, std="SMPTE", level=-6.0)
    for c in "LR":
        assert r["channels"][c]["floor"] < -110
    assert "under" in r["summary"] or all(r["channels"][c]["imd"] < -130 for c in "LR" if r["channels"][c]["imd"] is not None)


def test_a_sweep_in_watts_stops_at_its_limit(tmp_path):
    qa = qa_with(dut_gain_db=20.0, dut_clip_v=12.0)
    s = ST.defaults()
    s["session"].update(dut="device", device="Test amp", load=8.0)
    s["imd"].update(std="SMPTE", mode="Sweep", drive="Output watts", fromW=0.05, toW=10.0, step=3.0, stopAt=10, fft=32768)
    r = I.analyse(I.acquire(E.Ctx(qa, s)), s)
    L = r["channels"]["L"]
    assert r["mode"] == "Sweep" and r["stopped"] and "stop" in r["stopped"]
    imds = [st["L"]["imd"] for st in r["steps"]]
    assert imds == sorted(imds)                           # a soft clip: IMD only rises with level
    assert L["levelAt1pct"]["watts"] == pytest.approx(r["steps"][0]["L"]["watts"] * 10 ** ((-40 - imds[0]) / 10 / 2), rel=0.5)
    v = E.verdict("imd", r, {"imd": -50.0})
    assert v["metric"] == "Worst IMD" and not v["pass"]
    rows = readings_rows("imd", r)
    assert any(row[0] == "Worst IMD" for row in rows) and rows[0][0] == "Gain at the probe"
    rec = {"id": "r0001", "created": "now", "results": r, "settings": s}
    write_csv(tmp_path / "imd.csv", "imd", rec)
    head = next(row for row in csv.reader(open(tmp_path / "imd.csv", encoding="utf-8")) if row and row[0] == "step")
    assert "L IMD dB" in head and "L watts" in head
    pytest.importorskip("matplotlib")
    from app import plots
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots()
    plots.draw(ax, "imd", r, s)
    plt.close(fig)
