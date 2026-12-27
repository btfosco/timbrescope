"""Impulse & step response as a run: its settings, its test file and manifest, the file route (the program plays it, a
person plays it 25 s late, a player that converts it to DSD), its refusals, what the page, the report and the API give
of it, and the levels changed on a run kept. Everything here is simulated: the analyzer's outputs play nothing."""
import json
import struct
import time

import pytest

import dac.native as N
from app import dacanalyse as DA
from app import dacsource as DS
from app import dacviews as DV
from app import engine as E
from app import plots as PL
from app import present as PR
from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store
from dac import response as R
from dac import signals as S
from dac.files.manifest import Manifest
from dac.signals import response as SR
from dac.sim import SimulatedDac

import test_dac_file_player as FP

M = "impulse"
SHORT = {"window": 0.1, "length": 1.0}
LEVEL_KEYS = ("ringBefore:-60", "ringAfter:-60")


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    """Anything that may build the compiled library builds it in a temporary folder."""
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def settings(impulse=None, **dac):
    s = FP._settings(**dac)
    s[M].update(SHORT, **(impulse or {}))
    return s


def acquired(tmp_path, s, dac=None, by_hand=False, delay_s=None, starts_s=0.0):
    fake, qa = FP._settling()
    dac = dac or SimulatedDac(noise_v=3e-6, ppm=37.0)
    kw, asked = {}, []
    if by_hand:
        play = DS.demo_player(tmp_path / "files", dac, qa=qa, stop_first=True, delay_s=delay_s)
        kw["pause"] = lambda words, extra: (asked.append(extra["number"]), play(extra["number"]))
    ctx = FP._ctx(qa, s, tmp_path, **kw)
    if not by_hand:
        ctx.dac_player = player = DS.file_player(DS.dac_settings(s), qa, sim_dac=dac)
        play_at = player.play
        player.play = lambda src, **k: play_at(src, **dict(k, after_s=float(k.get("after_s") or 0.0) + starts_s))
    raw = DS.acquire(ctx, M)
    FP._silent_outputs(fake)
    return raw, asked


def reading(res, key, ch="L"):
    got = [r for p in res["dac"]["results"] for r in p["readings"] if r["key"] == key and r["channel"] == ch]
    assert len(got) == 1, key
    return got[0]


# ---- the settings ----------------------------------------------------------------------------------------------------

def test_the_settings_reach_as_far_as_the_signal_and_the_analysis_do():
    f = ST.SCHEMA[M]
    assert (f["window"].lo, f["window"].hi, f["window"].default) == (*SR.WINDOW_S, SR.WINDOW_DEFAULT_S)
    assert (f["start"].lo, f["start"].hi, f["start"].default) == (*SR.START_HZ, SR.START_DEFAULT_HZ)
    assert f["length"].hi == SR.LENGTH_S[1] and ST.IMPULSE_LENGTH_LEAST_S == SR.LENGTH_S[0] and f["length"].default == 0.0
    assert f["level"].default == SR.LEVEL_DEFAULT_DBFS == -20.0
    assert R.levels_of(f["levels"].default) == list(R.LEVELS_DEFAULT) and tuple(f["sweeps"].choices) == (1, 2, 4, 8, 16)
    assert DS._GROUP_FALLBACK[M] == {k: f[k].default for k in f if k != "view"}


@pytest.mark.parametrize("key,bad", [("window", 0.0), ("window", 16.0), ("length", 0.5), ("start", 4.0), ("level", 0.0),
                                     ("levels", "-40, 5"), ("levels", "loud"), ("sweeps", 3)])
def test_a_setting_out_of_reach_is_refused(key, bad):
    with pytest.raises(ST.SettingsError):
        ST.validate_patch(ST.defaults(), {M: {key: bad}})


def test_the_graph_s_views_are_the_ones_a_run_keeps_in_the_window_and_the_report_alike():
    js = (E.__file__.rsplit("/", 1)[0] + "/ui/js/graph.js")
    text = open(js, encoding="utf-8").read()
    want = {"Envelope": "envelope", "Envelope, linear time": "envelopeLinear", "Impulse": "impulseResponse", "Step": "stepResponse"}
    assert PL.DAC_VIEW_MAP[M] == want and tuple(want) == tuple(ST.SCHEMA[M]["view"].choices)
    assert "impulse: { Envelope: 'envelope', 'Envelope, linear time': 'envelopeLinear', Impulse: 'impulseResponse', Step: 'stepResponse' }" in text


# ---- the plan and its file ---------------------------------------------------------------------------------------------

def test_the_plan_is_one_file_of_24_bits_whatever_the_dac_page_says():
    s = settings({"sweeps": 4}, bits=16, dither="Off")
    p, = DS.plans(M, s)
    assert (p.name, p.spec.kind, p.spec.bits, p.spec.dither) == ("irsweep", "response", 24, "tpdf")
    lay = SR.layout(p.spec)
    assert len(lay.sweeps) == 4 and lay.window_s == 0.1
    got = DS.plan_summary(M, s)
    assert got == {"sweepS": lay.sweep_s, "fileS": lay.seconds, "parts": 1}
    assert DS.RESPONSE_BITS_WORDS in DS.plan_notes(M, s, [p])


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("DAC")
    c.patch_settings({"analyzer": {"settle": 0.1}, M: SHORT, "dac": {"source": "Test files", "acquisitionS": 0.3}})
    c.connect()
    yield c
    c.shutdown()


@pytest.mark.parametrize("rate", [44100, 48000, 88200, 96000])
def test_the_file_and_its_manifest_at_every_rate(ctl, tmp_path, rate):
    ctl.patch_settings({"dac": {"rate": rate}, M: {"sweeps": 2, "level": -26.0}})
    out = ctl.dac_testfiles(str(tmp_path / "files"), [M])
    f, = out["files"]
    d = f["layout"]
    assert (d["rate"], d["levelDbfs"], d["startHz"], d["sweeps"], d["windowS"]) == (rate, -26.0, 20.0, 2, 0.1)
    assert 0.9 * rate / 2 < d["stopHz"] < rate / 2 and d["sweepS"] == 1.0
    assert len(d["silences"]) == 3 and all(x["seconds"] >= 0.1 for x in d["silences"]) and len(d["sweepAt"]) == 2
    raw = (tmp_path / "files" / f["path"]).read_bytes()
    assert raw[:4] == b"RIFF" and raw[8:12] == b"WAVE"
    i = raw.index(b"fmt ")
    tag, chans, fs, _, _, bits = struct.unpack("<HHIIHH", raw[i + 8:i + 24])
    assert (chans, fs, bits) == (2, rate, 24) and tag in (1, 0xFFFE)
    assert Manifest.read(tmp_path / "files").by_name("irsweep").layout == d


def test_the_project_s_limits_on_a_level_hold_for_the_file_s():
    assert (M, "level") in ST.PLAYED_LEVELS


# ---- the routes --------------------------------------------------------------------------------------------------------

def test_the_program_plays_the_file_and_the_run_gives_its_figures(tmp_path):
    s = settings()
    raw, _ = acquired(tmp_path, s)
    res = DA.analyse(raw, s)
    assert [k["name"] for k in res["dac"]["paths"] if k["word"] == "confirmed"] == ["continuity"]
    for ch in "LR":
        assert reading(res, "stepOvershootPct", ch)["value"] == pytest.approx(9.1, abs=0.3)
        assert reading(res, "ringKhz", ch)["value"] == pytest.approx(21.1, abs=0.5)
        t = reading(res, "ringAfter:-60", ch)
        assert t["value"] < 1.5 and any("over the floor" in n for n in t["notes"]) and any("run to run" in n for n in t["notes"])
        assert reading(res, "envelopeFloor", ch)["value"] < -90.0
    rec = res["dac"]["record"]["response"]
    assert rec["whole"] and rec["sweeps"] == 1 and rec["bandHz"]["from"] == 20.0 and rec["bandHz"]["fullTo"] <= 24000.0
    assert rec["marks"]["startPpm"] == pytest.approx(rec["marks"]["endPpm"], abs=0.5) and not rec["marks"]["slip"]
    assert set(PL.DAC_VIEW_MAP[M].values()) <= set(res["graph"]["views"])
    json.dumps(res)
    blocks = DV.report_section(res)
    names = [str(r[0]).strip() for b in blocks for r in b["rows"]]
    assert {"Time window", "Band of the sweep", "DAC clock by the marks"} <= set(names)
    # (the figures are the tables' own: the record never lists its stored keys)
    assert not {"own before", "off frames", "times"} & set(names)
    assert "Impulse step" in [b["title"] for b in blocks]      # (the page and the report name it: SECTION_PLAIN)


def test_a_player_that_starts_25_s_late_is_waited_for_and_its_wait_is_no_part_of_the_response(tmp_path):
    s = settings(player="I play them")
    raw, asked = acquired(tmp_path, s, by_hand=True, delay_s=25.0)
    res = DA.analyse(raw, s)
    assert asked == [1], "asked for once"
    assert reading(res, "ringAfter:-60")["value"] < 1.5 and res["dac"]["record"]["response"]["whole"]


def test_a_player_this_computer_starts_that_sounds_2_s_later_is_heard_without_a_play_lost_to_it(tmp_path):
    s = settings()
    raw, _ = acquired(tmp_path, s, starts_s=2.0)
    play = raw.meta["parts"][0]["meta"]["play"]
    # (one play lost, as with a player that starts at once: with no DAC check, the first play gives the input range)
    assert play["tries"] == 2 and all(m["timings"]["pilotHeldS"] > 0.9 for m in play["missed"])
    assert DA.analyse(raw, s)["dac"]["record"]["response"]["whole"]


def test_a_player_that_converts_to_dsd_leaves_the_marks_and_the_figures(tmp_path):
    s = settings(player="I play them", conversion="Resampled or converted")
    raw, _ = acquired(tmp_path, s, dac=SimulatedDac(noise_v=3e-6, ppm=-80.0, player={}), by_hand=True)
    res = DA.analyse(raw, s)
    assert res["dac"]["record"]["response"]["whole"] and reading(res, "stepOvershootPct")["value"] is not None


def test_a_file_cut_short_gives_dashes_that_say_what_was_found(tmp_path, monkeypatch):
    s = settings()
    raw, _ = acquired(tmp_path, s)
    real = R._MK.fit_marks

    def slipped(*a, **k):
        m = real(*a, **k)
        m.off_s, m.slip = 0.01, True
        return m
    monkeypatch.setattr(R._MK, "fit_marks", slipped)
    # (other levels: the response is worked out again, not taken from what the run itself read)
    s[M]["levels"] = "-60, -90"
    res = DA.analyse(raw, s)
    for k in LEVEL_KEYS + ("stepRiseUs", "envelopeFloor"):
        r = reading(res, k)
        assert r["value"] is None and "not whole" in r["reason"], k
    assert [k["word"] for k in res["dac"]["paths"] if k["name"] == "continuity"] == ["failed"]


# ---- the refusals ----------------------------------------------------------------------------------------------------

def test_it_is_refused_with_the_cause_where_no_file_is_played():
    s = settings()
    for source in ("Analyzer outputs", "Audio device"):
        s["dac"]["source"] = source
        words = DS.source_refused(M, s)
        assert words, source
    assert "File playback" in words and DS.source_refused("jtest", s) == ""
    s["dac"]["source"] = "Test files"
    assert DS.source_refused(M, s) == ""


def test_dsd_is_refused_as_for_the_other_pages_that_have_no_dsd_form(ctl):
    ctl.patch_settings({"dac": {"format": "DSD"}})
    with pytest.raises(ApiError) as e:
        ctl.dac_testfiles(None, [M])
    assert "DSD" in e.value.message


def test_a_file_longer_than_one_recording_holds_is_refused_before_anything_plays():
    s = settings({"window": 1.0, "sweeps": 16, "length": 0.0})
    p, = DS.plans(M, s)
    words = DS._once_too_long(p, 192000)
    assert "fewer sweep averages" in words and "sample rate of" not in words and "sample rate of 192 kHz" in DS._once_too_long(p, 384000)
    p, = DS.plans(M, settings({"window": 15.0, "sweeps": 1, "length": 0.0}))
    assert not DS._once_too_long(p, 192000), "the longest window's file fits at the default rate"


# ---- the run in a project: the page, the report, the API ----------------------------------------------------------------

def _wait(c, job, timeout=120.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(job["id"])
        if j["state"] in ("done", "failed", "cancelled"):
            return j
        time.sleep(0.02)
    raise AssertionError("the run did not end")


@pytest.fixture
def ran(ctl):
    res = {"summary": "", "checks": [], "channels": {"L": {}, "R": {}},
           "dac": {"record": {"l1Dbfs": -0.5, "l2V": 1.99, "l2VByChannel": {"L": 1.99, "R": 2.0}},
                   "paths": [{"name": "rate", "word": "confirmed"}], "clock": {"ppm": -47.1, "driftPpmPerS": -0.003},
                   "sentence": "", "l1Dbfs": -0.5, "l2V": 1.99}}
    ctl.session.add_run("dac", ctl.settings, E.Raw("dac", 192000, {}), res, None)
    with pytest.raises(ApiError):
        ctl.run(M)                                    # nothing plays before the hookup is confirmed
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    j = _wait(ctl, ctl.run(M))
    assert j["state"] == "done", j
    return ctl


def test_a_run_through_the_app_is_saved_shown_and_analysed_again(ran, tmp_path):
    c = ran
    assert c.qa.transport.voiced_with_source == 0
    rid = c.current[M]
    p = c.results(M)["present"]
    assert {f["topic"] for f in p["figures"]} == {"card_ir_step", "card_ir_times", "card_ir_floor"}
    cards = [f for f in p["figures"] if f["card"]]
    assert [f["id"] for f in cards] == ["stepOvershootPct", "stepRiseUs", *LEVEL_KEYS]
    assert [v["name"] for v in p["views"]][:4] == ["Envelope", "Envelope, linear time", "Impulse response", "Step response"]
    ring = next(t for t in p["tables"] if t["id"] == "ringing")
    assert [r[0] for r in ring["rows"]] == ["−40 dB", "−60 dB", "−80 dB", "−100 dB"]
    assert all(f["table"] == "ringing" and f["rows"] == [1] for f in cards[2:])
    # the levels changed on the run shown: read again from its recording, nothing measured
    c.patch_settings({M: {"levels": "-50, -70"}})
    c.set_analysis(M, "analysed again")
    got = c.run_results(rid, analysis="now")
    keys = {r["key"] for q in (got.get("results") or got)["dac"]["results"] for r in q["readings"]}
    assert {"ringBefore:-50", "ringAfter:-70"} <= keys and not {"ringBefore:-60"} & keys
    # the pictures, the table and the report
    for view in PL.DAC_VIEW_MAP[M].values():
        assert c.export_png(rid, None, view)
    assert "Ringing" in c.run_csv(rid)


# ---- the envelope's axis -------------------------------------------------------------------------------------------------

def test_the_report_s_picture_keeps_both_sides_of_the_peak(tmp_path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    s = settings()
    raw, _ = acquired(tmp_path, s)
    res = DA.analyse(raw, s)
    assert res["graph"]["views"]["envelope"]["x"]["mirror"] == DA._MIRROR["envelope"]
    assert [k["id"] for k in res["graph"]["views"]["envelope"]["marks"]][:1] == ["envelopeFloor"]
    fig, ax = plt.subplots()
    try:
        DV.draw(ax, res, "envelope")
        assert ax.get_xscale() == "symlog" and ax.get_xlim() == pytest.approx((-100.0, 100.0), rel=0.05)
        at = [t for t in ax.get_xticks()]
        assert at == sorted(at) and -10.0 in at and 10.0 in at and 0.0 in at
    finally:
        plt.close(fig)


def test_every_level_has_its_row_and_an_echo_in_the_window_its_own(tmp_path):
    s = settings({"window": 1.0, "length": 4.0})
    raw, _ = acquired(tmp_path, s, dac=SimulatedDac(noise_v=3e-6, a2=3e-3))
    res = DA.analyse(raw, s)
    e = res["dac"]["record"]["response"]["channels"]["L"]["echoes"][0]
    assert e["order"] == 2 and e["inWindow"]
    marks = {k["id"]: k for k in res["graph"]["views"]["envelope"]["marks"]}
    assert marks["H2"]["x"] == pytest.approx(-e["atMs"]) and "not ringing" in marks["H2"]["note"]
    p = PR.present(M, {"results": res, "settings": s, "measurement": M})
    echo = next(t for t in p["tables"] if t["id"] == "echoes")
    assert echo["rows"][0][0] == "H2" and "left out of the ringing times" in echo["rows"][0][-1]
