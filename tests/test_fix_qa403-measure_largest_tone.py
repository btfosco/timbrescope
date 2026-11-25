"""The leakage message takes the largest tone in the capture [design F4/F5 4], which need not be the fundamental
selected. Level & distortion, the generator's tone on a bin through Hann (it leaks nothing), and an outside line 10 dB
louder 8.5 bins above H2: through Hann that line leaks into H2's bins (about -65.6 dB in amplitude at 8.5 bins,
-67.35 dB a bin in power against the line's total), and with Every harmonic bin H2 is read there. H2 carries the
message, which names that line, not the fundamental."""
import pytest

from app import engine as E
from app import settings as ST
from qa403 import QA403
from qa403.fake import FakeAnalyzer

FS = 48000
N = 32768
K = 683                                     # the generator's 1000 Hz, rounded to the FFT
BIN = FS / N
F_LINE = (2 * K + 8.5) * BIN


def _run(line_rms):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=5, hum=[(F_LINE, line_rms)])
    q = QA403(fake, settle_s=0.0, input_wiring="balanced")
    q.connect()
    q.arm(0.0, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"thd": {"level": -20.0, "fft": N, "range": 0, "xtalk": "Off",
                                                  "thdCount": "Every harmonic bin"}})
    return E.ANALYSE["thd"](E.ACQUIRE["thd"](E.Ctx(q, s)), s)


def test_a_louder_line_beside_h2_flags_h2_and_is_named():
    r = _run(0.1 * 10 ** 0.5)                  # the tone 0.1 V, the line 10 dB over it
    for c in "LR":
        ch = r["channels"][c]
        assert ch["fundamental"] == pytest.approx(-20.0, abs=0.5)        # the fundamental stays the generator's
        lk = ch["leakLimited"]
        assert lk is not None and "H2" in lk["readings"], lk
        assert lk["toneHz"] == pytest.approx(F_LINE, abs=0.05)
        h2 = next(h for h in ch["harmonics"] if h["n"] == 2)
        assert h2["leakLimited"] is True
        assert h2["hz"] == pytest.approx(2 * K * BIN, abs=0.01)           # H2 where the fundamental puts it


def test_a_quieter_line_leaves_the_fundamental_as_the_largest():
    r = _run(1e-4)                              # 60 dB under the tone: its leakage far under the floor
    for c in "LR":
        assert r["channels"][c]["leakLimited"] is None
