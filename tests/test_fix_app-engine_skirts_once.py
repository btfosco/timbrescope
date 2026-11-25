"""Noise & hum builds the mains lines' lobe-and-skirt mask once a channel: the hiss, the noise density's bins and the
leakage message all read noise between the same lines (the mains multiples to 3 kHz, no tone), and the mask, a
window evaluation per line over every bin, was built three times over for them."""
from collections import Counter

from app import engine as E
from app import settings as ST
from qa403 import QA403
from qa403.fake import FakeAnalyzer


def _qa(**kw):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **kw)
    q = QA403(fake, settle_s=0.0, input_wiring="balanced")
    q.connect()
    return q


def test_one_mask_a_channel_and_the_same_readings(monkeypatch):
    s = ST.validate_patch(ST.defaults(), {"noise": {"fft": 32768, "avg": 2, "mains": 60, "win": "Hann"}})
    # resolved hum, and a tone between bins clear in the band so the leakage message reads the hiss's bins too
    raw = E.ACQUIRE["noise"](E.Ctx(_qa(seed=4, hum=[(60.0, 3e-4), (180.0, 1e-4), (1000.37, 1e-2)]), s))
    before = E.ANALYSE["noise"](raw, s)
    seen = Counter()
    real = E._line_skirts

    def counted(sp, mains, f0=None, top_hz=3000.0, skirts=None):
        seen[(id(sp), float(mains or 0.0), f0, float(top_hz))] += 1
        return real(sp, mains, f0, top_hz, skirts)

    monkeypatch.setattr(E, "_line_skirts", counted)
    after = E.ANALYSE["noise"](raw, s)
    assert seen and max(seen.values()) == 1, seen
    for c in "LR":
        a, b = before["channels"][c], after["channels"][c]
        assert a["hiss"] is not None and b["hiss"] == a["hiss"]
        assert b["density"] == a["density"]
        assert a["leakLimited"] and b["leakLimited"] == a["leakLimited"]
        assert b["hissCovered"] == a["hissCovered"] and b["humLines"] == a["humLines"]
