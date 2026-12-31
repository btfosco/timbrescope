"""The demo's second DSD-capable DAC, which takes DoP to a carrier of 1536 kHz (DSD512), and the devices of the computer's
audio layer, which are offered nothing more for it. The rates above DSD256 are in the program's list, and their loops
among the profiles, in these tests alone."""
import dataclasses
import json

import numpy as np
import pytest

from conftest import need_native, run_native_dir

from dac import thresholds as T
from dac.dsd import profiles as P
from dac.errors import NotBuilt, OpenRefused
from dac.files import dop
from dac.sim import presets
from dac.sink import device as DV
from dac.sink import fakehal as FH
from dac.sink import hal as HAL
from dac.sink import restore
from dac.sink.base import OpenRequest

TODAY = (2822400, 3072000, 5644800, 6144000, 11289600, 12288000)
DSD512 = (22579200, 24576000)
DSD1024 = (45158400, 49152000)
ID = "sim-dsd512"


@pytest.fixture
def more_rates(monkeypatch):
    monkeypatch.setattr(T, "DSD_RATES", TODAY + DSD512 + DSD1024)
    for key in P.DESIGNS_TO_MEASURE:
        monkeypatch.setitem(P.PROFILES, key, dataclasses.replace(P.to_measure(*key), highest_db_sacd=3.1, snr_db=130.0,
                                                                 max_state=1e15))


@pytest.fixture
def both(monkeypatch):
    monkeypatch.setattr(presets, "DEMO_DACS", presets.DEMO_DACS + (presets.DSD512_DAC,))


@pytest.fixture
def native(monkeypatch):
    monkeypatch.setenv("TIMBRESCOPE_NATIVE_DIR", run_native_dir())
    from dac import native as NA
    NA.reset()
    need_native("the compiled modulator loop")
    yield
    NA.reset()


def test_the_second_dac_joins_the_demo_with_the_rates_it_is_for():
    ids = [d.id for d, _ in presets.DEMO_DACS]
    assert ids[:3] == ["sim-sharp-filter", "sim-slow-filter", "sim-dsd"]
    assert (ID in ids) == (DSD512[0] in T.DSD_RATES)
    (dev1, make1), (dev2, make2) = presets.DEMO_DACS[2], presets.DSD512_DAC
    assert max(dev1.rates) == 384000 and max(dev2.rates) == 1536000 == dop.carrier_rate(DSD512[1])
    a, b = make1(), make2()
    assert (a.name, b.name) == (dev1.name, dev2.name) and dev2.dop and b.dsd["accepts"]
    assert a.ppm != b.ppm and a.full_scale_v != b.full_scale_v and dev1.id != dev2.id and a.name != b.name


def test_it_opens_every_dop_rate_to_dsd512_and_dsd1024_is_refused(tmp_path, more_rates, both):
    sink = presets.demo_sink(tmp_path, guard=False)
    for rate in TODAY + DSD512:
        with sink.open(OpenRequest(ID, rate, 1, carrier="dop")) as st:
            assert st.readback().rate == rate // 16
        if rate > 6144000:                                       # the first DAC shows a DSD rate out of its reach
            with pytest.raises(OpenRefused):
                sink.open(OpenRequest("sim-dsd", rate, 1, carrier="dop"))
    for rate in DSD1024:
        with pytest.raises(OpenRefused) as e:
            sink.open(OpenRequest(ID, rate, 1, carrier="dop"))
        assert "DSD1024" in str(e.value.words) and "DoP" in str(e.value.words)


def test_a_run_at_dsd512_reads_the_dac_and_its_pcm_tone_on_the_same_carrier(native, more_rates, both, tmp_path,
                                                                            monkeypatch):
    """The run's PCM full-scale tone (pcm:t0) plays on the DoP stream at the carrier rate, 1411.2 kHz here: the
    simulated DAC takes it as PCM at that rate, and 0 dB SA-CD reads its -6 dB against it. (Of the run's parts only
    these two, and one of the two DSD512 rates: a run at DSD512 takes minutes.)"""
    rate = DSD512[0]
    from app import dacanalyse as DA
    from app import dacsource as DS
    from app import engine as E
    from app import settings as ST
    from qa403.analyzer import QA403
    from qa403.fake import FakeAnalyzer
    s = ST.defaults()
    s["dac"].update(format="DSD", source="Audio device", device=ID, dsdRate=rate, acquisitionS=0.7)
    s["noise"]["mains"] = 50
    qa = QA403(FakeAnalyzer(realtime=False, seed=5), sample_rate=192000, settle_s=0.02, relock_s=0.0)
    qa.connect()
    ctx = E.Ctx(qa=qa, settings=s)
    ctx.dac_state_dir = tmp_path / "state"
    DA.clear_cache()
    every = DS.plans
    monkeypatch.setattr(DS, "plans", lambda *a, **k: [p for p in every(*a, **k) if p.name in ("pcm:t0", "dsd:t0")])
    raw = DS.acquire(ctx, "thd")
    spec = next(p["spec"] for p in raw.meta["parts"] if p["name"] == "pcm:t0")
    assert spec["rate"] == rate // 16 and spec["fmt"] == "pcm"
    assert next(p["meta"]["dsdMade"] for p in raw.meta["parts"] if p["name"] == "dsd:t0") == {"seconds": 0.7, "ranges": "two"}
    sim = presets.DSD512_DAC[1]()

    def rms(name):
        x = np.asarray(raw.arrays[f"{name}:L"], dtype=float)
        return float(np.std(x[len(x) // 4:-len(x) // 4]))
    assert rms("pcm:t0") == pytest.approx(sim.full_scale_v, rel=0.01)
    assert 20 * np.log10(rms("dsd:t0") / rms("pcm:t0")) == pytest.approx(sim.dsd["level_db"], abs=0.1)
    res = DA.analyse(raw, s)
    assert "part.unreadable" not in json.dumps(res, default=str)
    read = [(x["procedure"], r) for x in res["dac"]["results"] for r in x["readings"] if r.get("value") is not None]
    assert any(p.startswith("dsd.") for p, _ in read), [p for p, _ in read]


# --- the computer's own devices --------------------------------------------------------------------------------------

def test_a_real_device_is_offered_and_played_nothing_more(tmp_path, more_rates, both):
    """The fake audio layer lists its devices as the computer's are listed. One that says it takes every rate, singly or
    as a range, is offered DSD at no rate, and neither a run nor the sink itself opens it for DSD, whatever rates it
    lists: a DAC may well name 1411.2 kHz."""
    from app import dacsource as DS
    need_native("the audio ring")
    assert HAL.STANDARD_RATES[-1] == 768000
    assert HAL.rates_in([(8000, 6144000)]) == HAL.STANDARD_RATES
    every = HAL.rates_in([(r, r) for r in HAL.STANDARD_RATES + (1411200, 1536000, 2822400, 3072000)])
    state = tmp_path / "devices"
    uids = [f"dev-{t}" for t in ("usb", "built-in", "hdmi", "displayport")]
    layer = FH.FakeHal(state / DV.FAKE_STATE_FILE, clock="manual",
                       devices=[FH.device_state(u, u, transport=u[4:], rates=every) for u in uids])
    sink = DV.DeviceSink(layer, state, guard=False)
    devs = {d.id: d for d in sink.list_devices()}
    assert set(devs) == set(uids) and not any(d.dop for d in devs.values())
    assert not any(j["dop"] for j in DV.describe(layer))
    assert not set(devs) & {d.id for d, _ in presets.DEMO_DACS}
    for uid in uids:
        found = layer.state(uid)
        for rate in TODAY + DSD512 + DSD1024:
            with pytest.raises(DS.Refusal) as e:                 # a run is refused before the sink is asked
                DS._check_format(devs[uid], {"format": "DSD", "dsdRate": rate})
            assert e.value.code == "dac_format_not_offered"
            with pytest.raises(OpenRefused) as e:                # and so is a request that reaches the sink
                sink.open(OpenRequest(uid, rate, 1, carrier="dop"))
            assert e.value.code == "not_offered"
            with pytest.raises(NotBuilt):
                OpenRequest(uid, rate, 1, carrier="dsd-native")
            with pytest.raises(ValueError):
                sink.open(OpenRequest(uid, rate, 1, carrier="dsd-file"))
        assert layer.state(uid) == found and restore.read_records(sink.state_dir) == []
