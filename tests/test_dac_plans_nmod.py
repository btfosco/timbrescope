"""[AES17 6.4.5] end to end (app.dacsource.plans and acquire, app.dacanalyse, dac.meas.aes17more.noise_mod_low): a demo
run of low-level noise modulation on a 24-bit simulated DAC, with short readings, measures the idle channel noise
first and plays the 41 Hz tone on down until it is under that noise, so neither [AES17 6.4.5] departure prints (no
idle noise measured; levels that stop short of it). A file of its own: the run takes most of 20 s (eleven parts, the simulated
DAC's interpolation).

The expected parts come from the clause: the idle channel noise first [AES17 6.4.5, 6.4.2], then a 41 Hz tone from
-40 dB re the maximum input level, lowered 10 dB at a time until it is under that noise; here -40 to -130 dB."""
from pathlib import Path

import pytest

import dac.native as N
from app import dacanalyse as DA
from app import dacsource as DS
from app import engine as E
from app import settings as ST
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def test_a_demo_noise_modulation_run_reaches_under_the_idle_noise(tmp_path):
    fake = FakeAnalyzer(realtime=False, seed=5)
    qa = QA403(fake, sample_rate=48000, settle_s=0.02, relock_s=0.0)
    qa.connect()
    s = ST.defaults()
    s["dac"].update(source="Audio device", device="sim-sharp-filter", rate=48000, bits=24, acquisitionS=0.3)
    s["noise"]["mains"] = 50
    s["nmod"]["what"] = "Low-level noise modulation (6.4.5)"
    ctx = E.Ctx(qa=qa, settings=s)
    ctx.dac_state_dir = tmp_path / "state"
    raw = DS.acquire(ctx, "nmod")
    names = [r["name"] for r in raw.meta["parts"]]
    assert names == ["zero"] + [f"lowmod:{-k}" for k in range(40, 131, 10)]
    res = DA.analyse(raw, s)
    nm = next(r for r in res["dac"]["results"] if r["procedure"] == "aes17more.noise_mod_low")
    deps = {d for rd in nm["readings"] for d in rd.get("departures") or ()}
    assert nm["readings"] and not any(d.startswith("AES17 6.4.5") for d in deps), sorted(deps)
    rec = nm["record"]["noiseModLow"]
    assert rec["levelsDb"][-1] == -130.0
    for c in "LR":
        # the idle noise read from digital zero, and the tone at the lowest level under it
        assert rec[c]["idleDbv"] is not None and rec[c]["belowIdle"] is True, rec[c]
    assert fake.voiced_with_source == 0
