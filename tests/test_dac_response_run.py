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
    assert {k: got[k] for k in ("sweepS", "parts", "captureHz", "tooLong", "secondEchoS")} == {
        "sweepS": lay.sweep_s, "parts": 1, "captureHz": 192000, "tooLong": None, "secondEchoS": lay.echo_s(2)}
    assert got["mostSweeps"] == 16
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
    # (what the settings say the file lasts is what the file on disk lasts, its header with it)
    held = struct.unpack("<I", raw[(at := raw.index(b"data")) + 4:at + 8])[0] / (6.0 * rate)
    assert DS.plan_summary(M, ctl.settings)["fileS"] == pytest.approx(held, abs=1e-3)
    assert (chans, fs, bits) == (2, rate, 24) and tag in (1, 0xFFFE)
    assert Manifest.read(tmp_path / "files").by_name("irsweep").layout == d


def test_the_direction_is_in_the_plan_the_file_s_manifest_and_the_place_of_the_echo(ctl, tmp_path):
    codes = {}
    for way in ("Up", "Down"):
        ctl.patch_settings({M: {"direction": way}})
        f, = ctl.dac_testfiles(str(tmp_path / way), [M])["files"]
        assert f["layout"]["direction"] == way
        codes[way] = f["digest"]
    assert codes["Up"] != codes["Down"]


def test_the_project_s_limits_on_a_level_hold_for_the_file_s():
    assert (M, "level") in ST.PLAYED_LEVELS


# ---- the routes --------------------------------------------------------------------------------------------------------

def test_the_program_plays_the_file_and_the_run_gives_its_figures(tmp_path):
    s = settings()
    raw, _ = acquired(tmp_path, s)
    res = DA.analyse(raw, s)
    assert [k["name"] for k in res["dac"]["paths"] if k["word"] == "confirmed"] == ["continuity"]
    for ch in "LR":
        assert reading(res, "stepOvershootPct", ch)["value"] == pytest.approx(8.94, abs=0.05)
        assert reading(res, "ringKhz", ch)["value"] == pytest.approx(21.96, abs=0.05)
        t = reading(res, "ringAfter:-60", ch)
        assert t["value"] < 1.5 and any("above the floor" in n for n in t["notes"]) and any(n.startswith("perfect wire: ") for n in t["notes"])
        assert reading(res, "envelopeFloor", ch)["value"] < -90.0
    rec = res["dac"]["record"]["response"]
    assert rec["whole"] and rec["sweeps"] == 1 and rec["bandHz"]["from"] == 26.0 and rec["bandHz"]["fullTo"] <= 24000.0
    assert rec["marks"]["ppm"] == pytest.approx(37.0, abs=0.01)
    assert rec["marks"]["startPpm"] == pytest.approx(rec["marks"]["endPpm"], abs=0.5) and abs(rec["marks"]["offFrames"]) < 0.01
    assert all(0 < x["sigmaFrames"] < 0.1 and x["said"] == "whole" for x in rec["marks"]["silences"])
    assert all(v > 0 for c in rec["channels"].values() for v in c["stepTolerance"].values() if v is not None)
    assert set(PL.DAC_VIEW_MAP[M].values()) <= set(res["graph"]["views"])
    json.dumps(res)
    blocks = DV.report_section(res)
    names = [str(r[0]).strip() for b in blocks for r in b["rows"]]
    assert {"Time window", "Sweep direction", "Band of the response", "DAC clock from the marks", "Sweep timing uncertainty"} <= set(names)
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


def test_a_file_longer_than_one_recording_holds_is_refused_before_it_is_made(tmp_path, monkeypatch):
    made = []
    monkeypatch.setattr(DS, "_write_files", lambda *a, **k: made.append(a))
    with pytest.raises(DS.Refusal) as e:                 # (the stand-in analyzer records at 48 kHz)
        acquired(tmp_path, settings({"window": 15.0, "sweeps": 16, "length": 0.0}))
    assert e.value.code == "dac_file_too_long" and "up to 4 sweeps fit. " in str(e.value) and not made
    got = DS.plan_summary(M, settings({"window": 1.0, "sweeps": 16, "length": 0.0}))
    assert got["mostSweeps"] == 8 and "at 192 kHz" in got["tooLong"] and "up to 8 sweeps fit. " in got["tooLong"]
    for n, fits in ((8, True), (16, False)):
        p, = DS.plans(M, settings({"window": 1.0, "sweeps": n, "length": 0.0}))
        assert (not DS._once_too_long(p, 192000)) == fits


def test_the_words_of_a_file_too_long_for_one_recording():
    s = settings({"window": 1.0, "sweeps": 16, "length": 0.0})
    p, = DS.plans(M, s)
    words = DS._once_too_long(p, 192000)
    assert words.endswith(" Choose fewer sweep averages, a shorter time window or a shorter sweep.") and "sample rate of" not in words
    assert DS._once_too_long(p, 384000).endswith(", a shorter sweep or an analyzer sample rate of 192 kHz.")
    p, = DS.plans(M, settings({"window": 15.0, "sweeps": 1, "length": 0.0}))
    assert not DS._once_too_long(p, 192000), "the longest window's file fits at the default rate"
    words = DS._once_too_long(p, 384000)
    assert "sweep averages" not in words and "Choose a shorter time window, a shorter sweep or" in words and "fit" not in words, "with not one sweep fitting, fewer is no way out"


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


@pytest.mark.parametrize("way,side,other", [("Up", "before", "after"), ("Down", "after", "before")])
def test_an_echo_in_the_window_is_marked_on_its_side_and_no_time_rests_on_it(tmp_path, way, side, other):
    s = settings({"window": 1.0, "length": 4.0, "direction": way, "levels": "-60, -80, -90"})
    raw, _ = acquired(tmp_path, s, dac=SimulatedDac(noise_v=3e-7, a2=3e-2))
    res = DA.analyse(raw, s)
    rec = res["dac"]["record"]["response"]
    L = rec["channels"]["L"]
    e = L["echoes"][0]
    assert rec["direction"] == way and e["order"] == 2 and e["inWindow"] and e["side"] == side
    assert e["atMs"] == pytest.approx(rec["secondEchoMs"], abs=0.2)
    under = [t for t in L["times"] if t["levelDb"] < e["levelDb"]]
    assert under, e
    for t in under:
        assert t[side + "Ms"] is None and t[side + "Code"] == "distortion" and t[side + "Order"] == 2
        # (the simulated DAC is a wire within the band)
        assert t[other + "Code"] == "analysisLimited" and 0 < t[other + "AtMostMs"] < 2.0 and t[other + "Order"] is None
    sign = 1 if side == "after" else -1
    marks = {k["id"]: k for k in res["graph"]["views"]["envelope"]["marks"]}
    assert marks["H2"]["x"] == pytest.approx(sign * e["atMs"]) and "cannot tell" in marks["H2"]["note"]
    at = next(x for x in res["graph"]["views"]["envelope"]["series"] if x["key"] == "envelopeEcho2:L")["x"]
    assert at == pytest.approx(sorted((sign * e["fromMs"], sign * e["toMs"])))
    p = PR.present(M, {"results": res, "settings": s, "measurement": M})
    ring, echo = (next(t for t in p["tables"] if t["id"] == k) for k in ("ringing", "echoes"))
    assert echo["rows"][0][0] == "H2" and side in echo["head"][1].lower()
    row = next(r for r in ring["rows"] if r[0] == "−90 dB")
    said = {w for f in p["figures"] if f["id"].startswith("ring" + side.capitalize()) for w in [c["why"] for c in f["per"].values()]}
    assert said == {"would end at the echo of harmonic 2"}, "its reason, not a bare \"not given\""
    assert "— (H2 echo)" in row and "one sweep cannot tell the two apart" in ring["note"]


def test_an_echo_that_only_reaches_into_the_window_is_marked_at_the_window_s_end():
    e = {"order": 2, "side": "before", "atMs": 1005.0, "levelDb": -70.0, "inWindow": True, "fromMs": 990.0, "toMs": 1020.0}
    rec = {"windowMs": 1000.0, "channels": {"L": {"floorDb": -100.0, "echoes": [e]}}}
    marks = {k["id"]: k for k in DA._response_marks(rec)}
    assert marks["H2"]["x"] == -1000.0


def test_a_level_that_is_no_whole_number_is_named_as_it_was_asked(tmp_path):
    s = settings({"levels": "-62.5, -62"})
    raw, _ = acquired(tmp_path, s)
    p = PR.present(M, {"results": DA.analyse(raw, s), "settings": s, "measurement": M})
    ring = next(t for t in p["tables"] if t["id"] == "ringing")
    assert [r[0] for r in ring["rows"]] == ["−62 dB", "−62.5 dB"]
    got = [f for f in p["figures"] if f["id"].startswith("ring") and f["id"] != "ringKhz"]
    assert got and all(f["name"].endswith("to −62 dB") and f["rows"] == [0] for f in got)
    # what the response covers, and whose filter is in it, stand with the times
    # (recorded at 48 kHz here, so the band ends where such a recording does)
    assert "26 Hz to 19.2 kHz" in ring["note"] and "includes the analyzer's own input filter" in ring["note"]


@pytest.mark.parametrize("value,text", [(9.0, "9.00 %"), (9.01, "9.01 %"), (8.996, "9.00 %"), (0.0, "0 %")])
def test_a_figure_is_written_with_its_zeros_so_two_runs_are_written_alike(value, text):
    r = {"key": "stepOvershootPct", "label": "Overshoot", "value": value, "unit": "%", "channel": "L"}
    assert PR._dac_cell(r, None, False)["text"] == text
    assert DV.cell(r) == text
