"""The app's DSD path for the DSD measurements [design 10.3, 9.2, 5.5]: the plans app.dacsource makes for a run in
DSD, the controller's gathering of the project's earlier DSD runs for the table across rates (S10), and runs end to
end in demo through app.dacsource.acquire and app.dacanalyse.analyse, the simulated analyzer recording a simulated
DSD-capable DAC on its own clock. The procedures themselves are tests/test_dac_dsd_meas.py. The compiled library is
built in a temporary folder; the end-to-end runs are skipped without a C compiler.

Where the expected figures come from: the level limit of +3.10 dB SA-CD (a modulation level of 20/28) [SA-CD Part 2
D.3.1], 0 dB SA-CD as a sine at half the full modulation [SA-CD Part 2 D.2], the DoP carrier rate [DoP 1.1], the
sweep from 20 Hz to the band-edge by octaves [AES17 6.2.3]; the rest is the simulated DAC's presets and the
profiles' own measured levels [design 5.5]."""
import types

import pytest

from conftest import need_native

import dac.native as N
from dac import run as RUN
from dac.files import dop as DOP
from dac.meas import dsd as D
from conftest import run_native_dir  # noqa: E402

DSD64 = 2822400
PROCEDURES = ("s1_reference", "s2_highest", "s3_thdn", "s4_dynamic_range", "s5_ultrasonic", "s6_filter",
              "s7_response", "s8_pairs", "s9_polarity", "s10_rates", "s11_lock", "s12_lowpass", "s13_whose",
              "s14_low_level", "s15_above_band")


@pytest.fixture(scope="module")
def native(tmp_path_factory):
    """The compiled modulator, built in a temporary folder; skipped without a C compiler."""
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    try:
        need_native("the compiled DSD modulator")
    except BaseException:
        mp.undo()
        raise
    yield
    N.reset()
    mp.undo()


def _settings(**dac):
    from app import settings as ST
    s = ST.defaults()
    s["dac"].update(format="DSD", source="Audio device", device="sim-dsd")
    s["dac"].update(dac)
    return s


def test_dsd_plans_and_procedures_line_up():
    from app import dacanalyse as DA
    from app import dacsource as DS
    s = _settings()
    names = [p.name for p in DS.plans("thd", s)]
    assert names == ["dsd:t0", "dsd:t20", "dsd:t60", "dsd:pol", "pcm:t0"]
    pcm = DS.plans("thd", s)[-1].spec
    assert pcm.fmt == "pcm" and pcm.rate == DOP.carrier_rate(DSD64) and pcm.bits == 24 and pcm.level == 0.0
    # S10 reads S4's dynamic range at the device check's rate: dsd:t60 is played there
    assert "dsd:t60" in [p.name for p in DS.plans("dac", s)]
    s["dac"]["source"] = "Test files"                       # a test file holds one format: no pcm:t0
    assert "pcm:t0" not in [p.name for p in DS.plans("thd", s)]
    assert DS.plan_notes("thd", s, DS.plans("thd", s)) == [DS.NO_PCM_T0_WORDS]
    s["dac"]["source"] = "Audio device"
    # S2 [design 9.2, 5.5]: up to +3.10 dB SA-CD [SA-CD Part 2 D.3.1]; above the quiet DSD64 profile's measured +2.0
    # the high-level profile plays
    tvl = {p.spec.level: p.spec.profile for p in DS.plans("tvl", s)}
    assert sorted(v for v in tvl if v > 0) == [1.0, 2.0, 3.0, pytest.approx(3.10)]
    assert tvl[1.0] == tvl[2.0] == tvl[0.0] == tvl[-80.0] == "quiet"
    assert tvl[3.0] == tvl[max(tvl)] == "high-level"
    notes = DS.plan_notes("tvl", s, DS.plans("tvl", s))
    assert any("high-level profile" in n and "quiet profile" in n for n in notes), notes
    s["dac"]["profile"] = "High level"
    assert {p.spec.profile for p in DS.plans("tvl", s) if p.spec.fmt == "dsd"} == {"high-level"}
    assert max(p.spec.level for p in DS.plans("tvl", s)) == pytest.approx(3.10)
    low = {p.name: p.spec for p in DS.plans("lowlevel", s)}
    assert low["dsd:profile2:t0"].profile == "quiet" and low["dsd:t0"].profile == "high-level"
    assert all(f"dsd:lvl:{int(db)}" in low for db in D.S14_LEVELS_DB)
    # S7 and S3 against frequency (as [design 10.1; AES17 6.2.3]): 20 Hz to the band-edge in octaves, with 1 kHz
    # ([design 9.2]: DSD figures use 1 kHz where AES17 uses 997 Hz)
    freqs = [p.spec.freq for p in DS.plans("tvf", s) if p.name.startswith("dsd:f:")]
    assert freqs[0] == 20.0 and freqs[-1] == 20000.0 and 1000.0 in freqs
    assert all(b / a <= 2.0 + 1e-9 for a, b in zip(freqs, freqs[1:]))
    s["dac"]["bandEdge"] = 40000.0                          # past the PCM family's half rate: under it
    assert 21000.0 < max(p.spec.freq for p in DS.plans("tvf", s) if p.name.startswith("dsd:f:")) < 22050.0
    used = {n for k, v in DA.PROCEDURES.items() if k.endswith("/dsd") for n in v if n.startswith("dsd.")}
    assert used == {f"dsd.{n}" for n in PROCEDURES}
    for k in ("dac", "thd", "noise", "tvf", "tvl", "imd", "oob", "lowlevel"):
        assert {"dsd.s12_lowpass", "dsd.s15_above_band"} <= set(DA.PROCEDURES[f"{k}/dsd"]), k


def test_the_controller_gathers_earlier_dsd_runs_by_rate_for_the_same_device():
    """[design 10.3] S10: the project's earlier DSD runs for the device in force, the latest figure at each rate;
    another device's runs, the same device's runs on another hookup (the simulated analyzer against the bench, another
    output), PCM measurements' runs and runs with nothing for the table are left out."""
    from app.controller import Controller
    runs = [{"id": "a", "meas": "thd"}, {"id": "b", "meas": "noise"}, {"id": "c", "meas": "thd"},
            {"id": "d", "meas": "fr"}, {"id": "e", "meas": "dac"}, {"id": "f", "meas": "thd"}]
    fig = {"a": {"5644800": {"thdn": {"L": -100.0, "R": -99.0}}},
           "b": {"5644800": {"dynamicRange": {"L": 118.0, "R": 117.0}}},
           "c": {"5644800": {"thdn": {"L": -101.0, "R": -100.5}}},
           "d": {"5644800": {"thdn": {"L": 0.0, "R": 0.0}}},
           "e": {"2822400": {"sacdV": {"L": 1.25, "R": 1.25}}},
           "f": {"5644800": {"thdn": {"L": -50.0, "R": -50.0}}}}
    dev = {"a": "sim-dsd", "b": "sim-dsd", "c": "sim-dsd", "d": "sim-dsd", "e": "another-dac", "f": "sim-dsd"}
    rig = {"f": "demo|Unbalanced"}                          # the latest run, made on another hookup: never this one's
    read = []

    def run_read(sess, rid):
        read.append(rid)
        return ("when", {"dac": {"record": {"dsdRateFigures": fig[rid]}}}, (dev[rid], "DSD64", rig.get(rid, "bench|Unbalanced")))
    stub = types.SimpleNamespace(session=types.SimpleNamespace(runs=runs), _dac_run_read=run_read,
                                 _dac_key=lambda s: (Controller._dac_device_id(s), "DSD64", "bench|Unbalanced"))
    got = Controller._dac_dsd_rates(stub, _settings())
    assert got == {"5644800": {"thdn": {"L": -101.0, "R": -100.5}, "dynamicRange": {"L": 118.0, "R": 117.0}}}
    assert "d" not in read                                   # a measurement with no DSD form is never read
    stub.session = None
    assert Controller._dac_dsd_rates(stub, _settings()) is None


def _demo(tmp_path, meas, s, **ctx_attrs):
    from app import dacanalyse as DA
    from app import dacsource as DS
    from app import engine as E
    from qa403.analyzer import QA403
    from qa403.fake import FakeAnalyzer
    fake = FakeAnalyzer(realtime=False, seed=5)
    qa = QA403(fake, sample_rate=48000, settle_s=0.02, relock_s=0.0)
    qa.connect()
    s["noise"]["mains"] = 50
    ctx = E.Ctx(qa=qa, settings=s)
    ctx.dac_state_dir = tmp_path / "state"
    for k, v in ctx_attrs.items():
        setattr(ctx, k, v)
    DA.clear_cache()
    raw = DS.acquire(ctx, meas)
    assert fake.voiced_with_source == 0                     # the analyzer's own outputs played nothing
    return raw, DA.analyse(raw, s)


def test_a_dsd_thd_run_end_to_end_in_demo(native, tmp_path, monkeypatch):
    """thd with dac.format DSD, the simulated DSD-capable DAC (DoP, DSD at -6 dB) attached to the simulated analyzer;
    quick settings (a 0.25 s reading, 48 kHz capture, a shorter wait for the stream's lead)."""
    from app import dacanalyse as DA
    monkeypatch.setattr(RUN, "DSD_WAIT_S", 1.0)
    s = _settings(acquisitionS=0.25)
    raw, res = _demo(tmp_path, "thd", s)
    assert [p["name"] for p in raw.meta["parts"]] == ["dsd:t0", "dsd:t20", "dsd:t60", "dsd:pol", "pcm:t0"]
    d = res["dac"]
    assert d["procedures"] == "thd/dsd"
    assert [r["procedure"] for r in d["results"]] == DA.PROCEDURES["thd/dsd"]
    assert not [c for c in res["checks"] if "Not built yet" in c["text"] or "failed:" in c["text"].lower()]
    # the stream's own figures travel with the result: in the record [design 11.1] and beside the readings
    for n in ("dsd:t0", "dsd:t20", "dsd:t60"):
        assert d["record"]["dsd"][n]["streamFigures"]["thdnDb"] is not None, n
    s3 = next(r for r in d["results"] if r["procedure"] == "dsd.s3_thdn")
    keys = {(x["key"], x["channel"]) for x in s3["readings"] if x["value"] is not None}
    assert {("thdn", "L"), ("thdnSent", "L"), ("thdn", "R"), ("thdnSent", "R")} <= keys
    assert {("h3:-20", "L"), ("h3:-60", "R")} <= {(x["key"], x["channel"]) for x in s3["readings"]}
    assert all(x.get("named") != "AES17" for r in d["results"] for x in r["readings"])
    assert d["record"]["dsdOffsetDb"] == pytest.approx(-6.0, abs=0.1)
    from dac.sim.presets import DEMO_DACS
    fs_v = next(make() for dev, make in DEMO_DACS if dev.id == "sim-dsd").full_scale_v   # the demo DAC's own
    assert d["record"]["sacdV"] == pytest.approx(fs_v * 10 ** (-6 / 20.0), rel=0.02)
    assert res["channels"]["L"]["thdn"] is not None and d["headline"][0] == "thdn"
    # [design 10.3] S10: what this run leaves for a later run's table across rates
    figs = d["record"]["dsdRateFigures"][str(DSD64)]
    assert set(figs) >= {"sacdV", "thdn", "dynamicRange"} and figs["sacdV"]["L"] == pytest.approx(
        d["record"]["sacdV"], rel=0.02)


def test_the_dsd_device_check_end_to_end_with_an_earlier_rate(native, tmp_path, monkeypatch):
    """The dac key in DSD at a 48 kHz capture (whose reach stops short of 40 kHz): every procedure runs (S5's bands
    beyond the reach are dashes inside S10, never a failure), S10's table holds this run's rate with its dynamic range
    (dsd:t60 is played) and the earlier rate the controller gathered, and the modulator dither as set is recorded as
    not applied."""
    monkeypatch.setattr(RUN, "DSD_WAIT_S", 1.0)
    s = _settings(acquisitionS=0.25, modDither="Off")
    earlier = {"5644800": {"dynamicRange": {"L": 119.0, "R": 118.0}, "thdn": {"L": -105.0, "R": -104.0}}}
    raw, res = _demo(tmp_path, "dac", s, dac_dsd_rates=earlier)
    assert "dsd:t60" in [p["name"] for p in raw.meta["parts"]] and raw.meta["dsdRates"] == earlier
    d = res["dac"]
    assert d["procedures"] == "dac/dsd"
    bad = [c["text"] for c in res["checks"] if c["level"] == "bad"]
    assert not [t for t in bad if "failed" in t], bad
    s10 = next(r for r in d["results"] if r["procedure"] == "dsd.s10_rates")
    rd = {(x["key"], x["channel"]): x for x in s10["readings"]}
    here = rd[(f"rates:{DSD64}:dynamicRange", "L")]
    assert here["value"] is not None and here["value"] > 80.0
    assert rd[("rates:5644800:dynamicRange", "R")]["value"] == 118.0
    ultra = rd[(f"rates:{DSD64}:ultra40to100k", "L")]
    assert ultra["value"] is None and "beyond the capture's reach" in ultra["reason"]
    assert set(d["record"]["dsdRatesTable"]) == {str(DSD64), "5644800"}
    for n, e in d["record"]["dsd"].items():
        assert "not applied" in e["modDither"], (n, e["modDither"])


def test_a_dsd_run_to_a_dac_without_dop_is_refused(tmp_path):
    from app import dacsource as DS
    from app import engine as E
    from qa403.analyzer import QA403
    from qa403.fake import FakeAnalyzer
    fake = FakeAnalyzer(realtime=False, seed=5)
    qa = QA403(fake, sample_rate=48000, settle_s=0.02, relock_s=0.0)
    qa.connect()
    s = _settings(device="sim-sharp-filter")
    ctx = E.Ctx(qa=qa, settings=s)
    ctx.dac_state_dir = tmp_path / "state"
    with pytest.raises(DS.Refusal) as e:
        DS.acquire(ctx, "thd")
    assert e.value.code == "dac_format_not_offered"
    assert fake.source is None and fake.voiced_with_source == 0
