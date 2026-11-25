"""The leakage message names only readings that stand [design F4/F5 4]. An input the generator didn't play into
has no THD+N or harmonics (they read noise and crosstalk over a tone it never had), and a signal with no tone (a
file, a noise) none of THD+N, the harmonics or the density: the message made before those were withheld still named
them. The density of an input not played stays a reading, and its message with it."""
import struct

import numpy as np

from app import engine as E
from app import gen as G
from app import settings as ST
from qa403 import QA403
from qa403.fake import FakeAnalyzer


def _qa(**kw):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **kw)
    q = QA403(fake, settle_s=0.0, input_wiring="balanced")
    q.connect()
    q.arm(0.0, output="balanced")
    return q


def test_an_input_not_played_keeps_the_message_on_its_density_only():
    s = ST.validate_patch(ST.defaults(), {"thd": {"level": -6.0, "fft": 16384, "range": 0, "win": "Hamming"}})
    s = ST.validate_patch(s, {"path": {"chan": "Left"}})
    # a line between bins beside the 10 kHz density point, in both inputs
    raw = E.ACQUIRE["thd"](E.Ctx(_qa(hum=[(10000.37, 0.05)]), s))
    r = E.ANALYSE["thd"](raw, s)
    R = r["channels"]["R"]
    assert R["thdn"] is None and R["harmonics"] == [] and R["density"]["at"]["10000"] is not None
    lk = R["leakLimited"]
    assert lk is not None
    assert "thdn" not in lk["readings"] and not any(k.startswith("H") for k in lk["readings"])
    assert "density:10000" in lk["readings"] and set(lk["each"]) == set(lk["readings"])
    assert "THD+N" not in lk["text"]


def _mono_wav(path, x, fs=48000):
    d = (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()
    path.write_bytes(b"RIFF" + struct.pack("<I", 36 + len(d)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, fs, fs * 2, 2, 16)
                     + b"data" + struct.pack("<I", len(d)) + d)
    return str(path)


def test_a_file_played_carries_no_message_on_readings_it_has_not(tmp_path):
    # a 440 Hz tone in the file, typed as the fundamental, and a louder line between bins at the inputs: through
    # Hamming its leak reaches THD+N's bins and the 10 kHz density's before the generator withholds those readings
    path = _mono_wav(tmp_path / "t.wav", 0.5 * np.sin(2 * np.pi * 440 * np.arange(4800) / 48000))
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, hum=[(10000.37, 0.5)])
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"gen": {"duration": 1.0, "fft": 8192, "level": -10.0, "signal": "File",
                                                  "file": path, "win": "Hamming", "fund": "Typed", "fundHz": 440.0}})
    raw = G.acquire(E.Ctx(qa, s))
    before = E.ANALYSE["thd"](raw, G.as_thd(s))
    assert all("thdn" in (before["channels"][c]["leakLimited"] or {}).get("readings", []) for c in "LR")
    r = G.analyse(raw, s)
    assert r["toneless"]
    for c in "LR":
        ch = r["channels"][c]
        assert ch["thdn"] is None and ch["density"] is None and ch["harmonics"] == []
        assert ch.get("leakLimited") is None
