"""Noise & hum's leakage message under the other nominal's mains [design F4/F5 4; design 0 rule 2]: where the
mains reads 50 Hz on a project left at 60 (or the reverse), the hum and the hiss are withheld and the density is
read again with the other's lines left out. The message was made before that, so it still named the withheld hiss
and judged the density on the bins it was no longer read from. It is made from the readings that stand, on the bins
they were read from."""
import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from qa403 import QA403
from qa403 import measure as M
from qa403.fake import FakeAnalyzer

FAMILY = [(50.0, 1e-4), (100.0, 3e-5), (150.0, 5e-5)]


def _qa(**kw):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **kw)
    q = QA403(fake, settle_s=0.0, input_wiring="balanced")
    q.connect()
    return q


@pytest.mark.parametrize("win,key,hz,volts", [("Hamming", "hamming", 22000.37, 0.3), ("Kaiser 7", "kaiser7", 21000.37, 0.3)])
def test_the_message_follows_the_readings_left_under_the_other_mains(win, key, hz, volts):
    s = ST.validate_patch(ST.defaults(), {"noise": {"fft": 32768, "avg": 1, "mains": 60, "win": win, "range": 0}})
    raw = E.ACQUIRE["noise"](E.Ctx(_qa(seed=4, hum=FAMILY + [(hz, volts)]), s))
    r = E.ANALYSE["noise"](raw, s)
    for c in "LR":
        ch = r["channels"][c]
        assert ch["humOther"] == pytest.approx(50.0, abs=0.05) and ch["hiss"] is None
        lk = ch["leakLimited"]
        assert lk is not None and lk["toneHz"] == pytest.approx(hz, abs=0.05)
        assert "hiss" not in lk["readings"]                             # no reading, no message on it
        # each density point against the bins it was read from: the other's lines left out
        sp = M.spectrum(raw.arrays[c][0].astype(float), 48000, key)
        bins = E.density_bins(sp, r["mainsUsed"][c], other=ch["humOther"])
        kt = int(round(lk["toneHz"] / sp.bin_hz))
        lobe = M._LOBE[key]
        p_t = float(sp.pwr[kt - lobe:kt + lobe + 1].sum())
        reads = {"density:" + k: (np.flatnonzero(m), E.floor_per_bin(sp, np.flatnonzero(m)))
                 for k, m in bins.items() if ch["density"]["at"].get(k) is not None}
        want = E.leak_limited(sp, lk["toneHz"], p_t, reads, E.tone_phase(raw.arrays[c][0], lk["toneHz"], 48000))
        got = {k: v for k, v in lk["each"].items() if k.startswith("density:")}
        assert set(got) == set(want)
        for k in want:
            assert got[k]["floorDbc"] == pytest.approx(want[k]["floorDbc"], abs=0.11)
            assert got[k]["leakDbc"] == pytest.approx(want[k]["leakDbc"], abs=0.11)
