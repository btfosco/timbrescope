"""The mains lines' skirt mask (engine._line_skirts) evaluates the window's leakage over every bin twice for each line
that stands over the floor: at a million points, nineteen lines are some twenty million interpolated offsets a
channel. A re-analysis of the same capture (a setting changed that leaves the spectrum as it was) built them all again.
The mask and the skirts are now kept for a spectrum whose content is unchanged, and read back exactly."""
import numpy as np

from app import engine as E
from app import settings as ST
from qa403 import QA403
from qa403 import measure as M
from qa403.fake import FakeAnalyzer

HUM = [(60.0, 3e-4), (120.0, 1e-4), (180.0, 1e-4), (300.0, 5e-5), (420.0, 3e-5)]


def _qa():
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=4, hum=HUM)
    q = QA403(fake, settle_s=0.0, input_wiring="balanced")
    q.connect()
    return q


def _counting(monkeypatch):
    seen = [0]
    real = M.leak_ratio

    def counted(name, n, off):
        seen[0] += int(np.size(off))
        return real(name, n, off)

    monkeypatch.setattr(M, "leak_ratio", counted)
    return seen


def test_the_same_spectrum_s_skirts_are_read_back_not_worked_out_again(monkeypatch):
    s = ST.validate_patch(ST.defaults(), {"noise": {"fft": 65536, "avg": 1, "mains": 60, "win": "Hann"}})
    raw = E.ACQUIRE["noise"](E.Ctx(_qa(), s))
    x = raw.arrays["L"][0].astype(float)
    sp = M.spectrum(x, 48000, "hann")
    sk1 = []
    m1 = E._line_skirts(sp, 60.0, None, E.HUM_TOP_HZ, sk1)
    assert sk1 and m1.any()
    seen = _counting(monkeypatch)
    sk2 = []
    m2 = E._line_skirts(M.spectrum(x, 48000, "hann"), 60.0, None, E.HUM_TOP_HZ, sk2)   # a new object, the same content
    assert seen[0] == 0, seen[0]
    assert np.array_equal(m1, m2) and len(sk2) == 1 and np.array_equal(sk1[0], sk2[0])
    # what a caller does to what it is given never reaches the next caller
    m2[:] = False
    sk2[0][:] = 0.0
    sk3 = []
    assert np.array_equal(E._line_skirts(sp, 60.0, None, E.HUM_TOP_HZ, sk3), m1) and np.array_equal(sk3[0], sk1[0])
    # a different spectrum is worked out afresh
    E._line_skirts(M.spectrum(x * 1.5, 48000, "hann"), 60.0, None, E.HUM_TOP_HZ, [])
    assert seen[0] > 0


def test_a_warm_re_analysis_reads_the_skirts_back_and_gives_the_same_hiss(monkeypatch):
    s = ST.validate_patch(ST.defaults(), {"noise": {"fft": 65536, "avg": 2, "mains": 60, "win": "Hann"}})
    raw = E.ACQUIRE["noise"](E.Ctx(_qa(), s))
    before = E.ANALYSE["noise"](raw, s)
    inside, seen = [False], [0]
    real_lr, real_ls = M.leak_ratio, E._line_skirts

    def lr(name, n, off):
        if inside[0]:
            seen[0] += int(np.size(off))
        return real_lr(name, n, off)

    def ls(*a, **k):
        inside[0] = True
        try:
            return real_ls(*a, **k)
        finally:
            inside[0] = False

    monkeypatch.setattr(M, "leak_ratio", lr)
    monkeypatch.setattr(E, "_line_skirts", ls)
    after = E.ANALYSE["noise"](raw, s)
    assert seen[0] == 0, seen[0]
    for c in "LR":
        a, b = before["channels"][c], after["channels"][c]
        assert a["hiss"] is not None and b["hiss"] == a["hiss"]
        assert b["density"] == a["density"] and b["humLines"] == a["humLines"]
        assert b["hissCovered"] == a["hissCovered"] and b["leakLimited"] == a["leakLimited"]
