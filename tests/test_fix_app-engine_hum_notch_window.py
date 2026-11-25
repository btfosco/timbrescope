"""The hum warning beside a tone near the mains takes the notch THD+N is really read with. Where THD+N is read through
Hann (Kaiser 5 / 7 and Bartlett always, Rectangle and Hamming for a tone between bins read by Window), that is Hann's
lobe and a bit, under every notch, not the chosen window's: Kaiser 7 at 8192 points and 48 kHz, ±10 Hz notch, a tone
at 70 Hz with 50 Hz mains: ±17.6 Hz, the hum 20.3 Hz off is not inside it, and no warning is given (it was ±23.4 Hz,
Kaiser 7's own lobe, and a warning)."""
import pytest

from app import engine as E
from app import settings as ST
from qa403 import QA403
from qa403.fake import FakeAnalyzer


@pytest.fixture
def qa():
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    q = QA403(fake, settle_s=0.0, input_wiring="balanced")
    q.connect()
    q.arm(0.0, output="balanced")
    return q


@pytest.mark.parametrize("win", ["Kaiser 7", "Hann"])
def test_the_hum_warning_takes_the_notch_thdn_is_read_with(qa, win):
    s = ST.validate_patch(ST.defaults(), {"thd": {"level": -6.0, "fft": 8192, "win": win, "range": 0, "xtalk": "Off",
                                                  "freq": 70.0, "notch": "±10 Hz (QA40x)"}, "noise": {"mains": 50}})
    raw = E.ACQUIRE["thd"](E.Ctx(qa, s))
    r = E.ANALYSE["thd"](raw, s)
    assert r["channels"]["L"]["noiseWindow"] == "Hann"
    hann = E.notch_hz(48000, 8192, "hann")
    assert hann == pytest.approx(17.578, abs=1e-3) and E.notch_hz(48000, 8192, "kaiser7") == pytest.approx(23.438, abs=1e-3)
    assert r["channels"]["L"]["notchHz"] == pytest.approx(hann, abs=1e-3)
    assert not any("sits on the mains" in c["text"] for c in r["checks"])
