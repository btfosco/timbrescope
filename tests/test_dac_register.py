"""The DAC measurements registered in the program's tables [design 12.4, 12.10]: the five DAC-only
keys and the digital source of the DAC-capable ones, through the engine (acquisition, analysis, needs_tone,
peak_level), the plots, the readings, the headline, the CSV, the report and the window's list.

Runs go through HTTP on the demo (a simulated analyzer whose source is one of the demo's simulated DACs): the
analyzer's outputs must play nothing during a digital run, and a run from the analyzer's outputs stays as it was.

Everything checked here is the program's own wiring of the design [design 12.4, 12.6, 12.7, 12.8]; the one figure,
a capture read to 0.45 of its rate, is the design's [design 12.8, 2.3]."""
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("matplotlib")                    # the plots and reports need the app extras

from app import dacsource as DS                      # noqa: E402
from app import engine as E                          # noqa: E402
from app import headline as HL                       # noqa: E402
from app import plots                                # noqa: E402
from app import readings as RD                       # noqa: E402
from app import settings as ST                       # noqa: E402
from app.client import Client, ClientError           # noqa: E402
from app.controller import Controller                # noqa: E402
from app.server import AppServer                     # noqa: E402
from app.store import Store                          # noqa: E402
from conftest import run_native_dir  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
NEW = ("dac", "nmod", "oob", "lowlevel", "jtest", "impulse")
# a digital run kept short: the quick path checks, the shortest readings the settings allow
DIGITAL = {"source": "Audio device", "checks": "Rate, level and continuity", "acquisitionS": 0.3}
QUICK = {"tvf": {"pts": "1"}, "xtalk": {"pts": "1"}, "trend": {"duration": 3.0}}
WAV_LEAST = 44 + 8 * 1024                            # a WAV's header and 8 KB of samples at least


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path):
    """The compiled library, if built at all, goes to this test's own temporary folder."""
    monkeypatch.setenv("TIMBRESCOPE_NATIVE_DIR", run_native_dir())


@pytest.fixture
def app(tmp_path):
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    c = Client(api_file=tmp_path / "api.json")
    c.new_project("DAC register", dut="none")
    c.connect()
    c.set(analyzer={"settle": 0.1})
    yield c, ctl, tmp_path
    ctl.shutdown()
    srv.stop()


def _spy_outputs(ctl):
    """Count the buffers the simulated analyzer was asked to play that weren't all zeros, from now on. The class is
    watched, not the instance: a DAC run switches the capture rate first [design 7.1], which connects the analyzer
    again."""
    from qa403.fake import FakeAnalyzer
    seen = {"voiced": 0, "buffers": 0}
    real = FakeAnalyzer._stream

    def spy(self, out):
        seen["buffers"] += 1
        if out.count(0) != len(out):
            seen["voiced"] += 1
        return real(self, out)
    FakeAnalyzer._stream = spy
    return seen, lambda: setattr(FakeAnalyzer, "_stream", real)


def _checked(ctl):
    """A DAC check (a `dac` run) kept in the project for the device and format the settings name, as
    tests/test_dac_controller.py plants it: every other DAC run needs one first ([design 12.6], 409
    dac_not_checked)."""
    res = {"summary": "", "checks": [], "channels": {"L": {"gainDbVfs": 6.02}, "R": {"gainDbVfs": 6.0}},
           "dac": {"record": {"l1Dbfs": -0.5, "l2V": 1.99, "l2VByChannel": {"L": 1.99, "R": 2.0}},
                   "paths": [{"name": "rate", "word": "confirmed"}], "clock": {"ppm": -47.1, "driftPpmPerS": -0.003},
                   "sentence": "The path is exact.", "l1Dbfs": -0.5, "l2V": 1.99}}
    with ctl.lock:
        ctl.session.add_run("dac", ctl.settings, E.Raw("dac", 192000, {}), res, None)


def _run(c, m):
    c.confirm_hookup(key=c.hookup()["key"], by="the register test")
    job = c.run(m, wait=True, timeout=300)
    assert job["state"] == "done", (m, job.get("error"))
    return job["runIds"][-1]


# ---- the tables ------------------------------------------------------------------------------------------------------

def test_the_tables_list_the_same_keys_the_dac_ones_after_the_others():
    assert set(E.ACQUIRE) == set(E.ANALYSE) == set(ST.MEASUREMENTS) == set(plots.VIEWS) == set(plots.VIEW_MAP)
    assert ST.MEASUREMENTS[-6:] == NEW == ST.DAC_ONLY and ST.MEASUREMENTS[:16][-1] == "wf"
    assert [ST.TITLES[m] for m in NEW] == ["DAC: device and path", "Noise modulation", "Out-of-band tests", "Low-level signals",
                                         "J-test & jitter", "Impulse & step response"]
    assert set(NEW) <= set(ST.SEQUENCED) and set(NEW) <= set(HL.GOOD) and all(HL.GOOD[m] == "" for m in NEW)
    assert plots.VIEWS["dac"] == ("checks", "levels", "compression", "spectrum", "clock")
    assert plots.VIEWS["nmod"] == ("sigmod", "noisemod")
    assert plots.VIEWS["oob"] == ("spectrum", "images", "filter", "impulse", "peaks")
    assert plots.VIEWS["lowlevel"] == ("waveform", "staircase", "offsets", "autocorr", "spectrum")
    assert plots.VIEWS["jtest"] == ("spectrum", "sidebands", "skirt")
    assert plots.VIEWS["impulse"] == ("envelope", "envelopeLinear", "impulseResponse", "stepResponse")
    for m in NEW:                                    # every choice of the view setting has its plot, the default first
        f = ST.SCHEMA[m]["view"]
        assert list(plots.VIEW_MAP[m]) == list(f.choices)
        s = ST.defaults()
        assert plots.default_view(m, s) == plots.VIEWS[m][0]
        for choice in f.choices:
            s[m]["view"] = choice
            assert plots.default_view(m, s) == plots.VIEW_MAP[m][choice]
    core = (ROOT / "app" / "ui" / "js" / "core.js").read_text(encoding="utf-8")
    assert "QA.MEAS = ['thd', 'fr', 'noise', 'tvf', 'tvl', 'xtalk', 'zout', 'cmrr', 'wave', 'imd', 'maxout', 'trend', 'pop', 'gen', 'imp', 'wf',\n    'dac', 'nmod', 'oob', 'lowlevel', 'jtest', 'impulse'];" in core


def test_every_run_field_of_the_dac_group_marks_a_digital_run_and_only_the_source_an_analogue_one():
    run_fields = [k for k, f in ST.SCHEMA["dac"].items() if f.kind == "run"]
    assert "seed" in run_fields and "capture" in run_fields and "acquisitionS" in run_fields
    for m in ST.DAC_CAPABLE + ST.DAC_ONLY:
        keys = ST.SHARED_RUN_KEYS[m]
        if m != "dac":                               # the dac measurement's own group is its own
            assert all(("dac", k) in keys for k in run_fields), m
        assert len(keys) == len(set(keys)), m
    for m in ST.DAC_ONLY:                            # nothing plays from the analyzer's outputs
        assert ("path", "pad") not in ST.SHARED_RUN_KEYS[m] and ("analyzer", "outRange") not in ST.SHARED_RUN_KEYS[m]
    s = ST.defaults()
    was = json.loads(json.dumps(s))
    s["dac"]["seed"] = 7
    assert ST.changes("thd", s, was)["run"] == []                       # an analogue run plays nothing the dac group sets
    s["dac"]["source"] = "Audio device"
    assert {(x["group"], x["key"]) for x in ST.changes("thd", s, was)["run"]} == {("dac", "seed"), ("dac", "source")}
    digital = json.loads(json.dumps(s))
    s["dac"]["acquisitionS"] = 2.0
    assert [(x["group"], x["key"]) for x in ST.changes("noise", s, digital)["run"]] == [("dac", "acquisitionS")]
    assert [(x["group"], x["key"]) for x in ST.changes("nmod", s, digital)["run"]] == [("dac", "acquisitionS")]
    assert [(x["group"], x["key"]) for x in ST.changes("dac", s, digital)["run"]] == [("dac", "acquisitionS")]   # once


def test_needs_tone_and_the_level_played_for_every_digital_run():
    s = ST.defaults()
    assert E.needs_tone("thd", s) and E.peak_level("thd", s) == s["thd"]["level"]          # the analyzer's outputs: as before
    for m in ST.DAC_ONLY:                            # nothing from the analyzer, whatever the source says
        assert E.needs_tone(m, s) is False and E.peak_level(m, s) == -math.inf
    s["dac"]["source"] = "Audio device"
    for m in ST.DAC_ONLY + ST.DAC_CAPABLE:
        assert E.needs_tone(m, s) is False, m
        assert E.peak_level(m, s) == E.NOTHING_PLAYED_DBV == -math.inf
        assert not E.peak_level(m, s) > E.arm_dbv("thd", s)                                  # under any ceiling
    s["dac"]["source"] = "Test files"
    assert E.needs_tone("tvl", s) is False


def test_a_dac_analysis_setting_changed_is_applied_to_a_digital_run_on_show_of_every_page():
    s = ST.defaults()
    s["dac"]["source"] = "Audio device"
    snap = json.loads(json.dumps(s))
    s["dac"].update(bandEdge=15000.0, notchQ=1.41, gateMarginDb=12.0, gateExcessNs=200.0)
    want = {("dac", k) for k in ("bandEdge", "notchQ", "gateMarginDb", "gateExcessNs")}
    assert set(ST.DAC_ANALYSIS_KEYS) == {k for _, k in want}
    for m in ST.DAC_CAPABLE + ST.DAC_ONLY:           # what a change needs: analysing again, never a new run
        ch = ST.changes(m, s, snap)
        assert {(x["group"], x["key"]) for x in ch["applied"]} == want and ch["run"] == [], (m, ch)
    analogue = json.loads(json.dumps(snap))
    analogue["dac"]["source"] = "Analyzer outputs"
    now = json.loads(json.dumps(s))
    now["dac"]["source"] = "Analyzer outputs"
    assert ST.changes("thd", now, analogue) == {"run": [], "applied": []}     # a run from the analyzer's outputs reads none
    assert ST.dac_reads("nmod", analogue) and not ST.dac_reads("thd", analogue) and ST.dac_reads("thd", snap)


def test_the_dac_only_measurements_rate_key_is_the_capture_rate_not_the_analyzer_s():
    """A DAC-only run records at dac.capture, to which the controller switches the analyzer before it
    [design 7.1, 12.4]: analyzer.rate is not one of its run keys, dac.capture is."""
    for m in ST.DAC_ONLY:
        keys = ST.SHARED_RUN_KEYS[m] + ([("dac", k) for k, f in ST.SCHEMA["dac"].items() if f.kind == "run"] if m == "dac" else [])
        assert ("analyzer", "rate") not in keys and ("dac", "capture") in keys, m


def test_the_band_top_follows_the_capture_rate_to_172_8_khz_at_384_khz():
    """[design 12.8, 2.3]: a capture is read to 0.45 of its rate: 172.8 kHz at 384 kHz, 86.4 kHz at 192 kHz (± 0.1
    Hz)."""
    from dac import filters as F
    g = dict(ST.defaults()["noise"], band="Custom", lo=20.0, hi=200000.0)
    assert abs(E.band_of(g, 384000)[1] - 172800.0) < 0.1 and abs(E.band_of(g, 192000)[1] - 86400.0) < 0.1
    assert abs(F.highpass_top(384000) - 172800.0) < 0.1 and abs(ST.DAC_READ_SHARE * 384000 - 172800.0) < 0.1
    s = ST.defaults()
    with pytest.raises(ST.SettingsError):            # 96 kHz is over what a 192 kHz capture reads
        ST.validate_patch(s, {"dac": {"bandEdge": 96000.0}}, capture_384=True)
    ok = ST.validate_patch(s, {"dac": {"capture": 384000, "bandEdge": 96000.0}}, capture_384=True)    # behind the switch
    assert ok["dac"]["capture"] == 384000 and ok["dac"]["bandEdge"] == 96000.0
    with pytest.raises(ST.SettingsError):            # and the switch as it stands holds 384 kHz off
        ST.validate_patch(s, {"dac": {"capture": 384000}}, capture_384=False)


def test_a_generic_result_s_own_views_are_drawn_by_name_and_a_report_with_every_view_draws_each_once(tmp_path):
    from app import report as RP

    def view(title):
        return {"title": title, "x": {"label": "Frequency", "unit": "Hz", "log": True}, "y": {"label": "Level", "unit": "dBFS"},
                "series": [{"key": "s", "label": title, "x": [100.0, 1000.0], "y": [-120.0, -1.0], "xUnit": "Hz",
                            "yUnit": "dBFS", "channel": "L"}]}

    def res(*names):
        return {"generic": "dac", "summary": "s", "checks": [], "channels": {"L": {}, "R": {}},
                "graph": {"views": {n: view(n) for n in names}}, "dac": {"paths": []}}
    s = ST.defaults()
    cases = {"thd": res("spectrum", "spectrum-near", "spectrum-log", "density", "clock"),
             "tvf": res("response", "thdn-frequency", "phase", "clock"),
             "imd": res("spectrum", "phase", "delay", "imd", "mtdist", "clock")}
    for m, r in cases.items():
        own = list(r["graph"]["views"])
        assert plots.views_of(m, r) == list(plots.VIEWS[m]) + [v for v in own if v not in plots.VIEWS[m]]
        drawn = RP._views_for(m, s, "all", r)
        assert {plots.generic_view(m, r, v) for v in drawn} == set(own), (m, drawn)
        assert len(drawn) == len(own)                # each once
        assert RP._views_for(m, s, {m: [own[-1]]}, r) == [own[-1]]                 # asked for by its own name
        for v in own:
            assert plots.render_png(m, r, s, v, width=400, height=300)[:4] == b"\x89PNG", (m, v)
    assert "thdn-frequency" in RP._views_for("tvf", s, "all", cases["tvf"])
    assert "spectrum" in RP._views_for("imd", s, "all", cases["imd"])
    with pytest.raises(ValueError):                  # a view neither the page nor the result has
        plots.render_png("tvf", cases["tvf"], s, "spectrum-near")
    assert plots.views_of("thd", {"channels": {}}) == list(plots.VIEWS["thd"])    # an analogue run: the page's own


def test_a_digital_run_s_report_settings_say_what_its_page_s_own_group_gave_it():
    from app import report as RP
    s = ST.defaults()
    s["dac"]["source"] = "Audio device"
    s["tvf"].update(pts="3", start=50.0, stop=15000.0, fft=65536)
    rec = {"settings": s, "results": {"generic": "dac"}}
    text = RP._dac_settings_text(rec, "tvf")
    L = {k: ST.SCHEMA["tvf"][k].label for k in ("start", "stop", "pts", "fft")}
    assert f"{L['start']} 50 Hz" in text and f"{L['stop']} 15 kHz" in text and f"{L['pts']} 3" in text, text
    assert L["fft"] not in text                      # the FFT size is the analogue page's, not what played
    s["trend"]["duration"] = 33.0
    assert ST.SCHEMA["trend"]["duration"].label in RP._dac_settings_text({"settings": s, "results": {"generic": "dac"}}, "trend")


def test_the_engine_sends_digital_runs_to_the_dac_modules_and_others_where_they_went(monkeypatch):
    seen = []
    monkeypatch.setattr(DS, "acquire", lambda ctx, meas: seen.append(("acquire", meas)) or E.Raw(meas, 48000, {}, {"source": "dac"}))
    from app import dacanalyse as DA
    generic = {"generic": "dac", "summary": "s", "checks": [], "channels": {"L": {}, "R": {}}, "graph": {"views": {}}, "dac": {}}
    monkeypatch.setattr(DA, "analyse", lambda raw, s: seen.append(("analyse", raw.meas)) or dict(generic))
    s = ST.defaults()
    s["dac"]["source"] = "Audio device"
    for m in ST.DAC_CAPABLE + ST.DAC_ONLY:
        raw = E.ACQUIRE[m](E.Ctx(qa=None, settings=s))
        res = E.ANALYSE[m](raw, s)
        # no analogue parts checks or step notes added to it: only the count of its recordings that lost frames
        assert res == dict(generic, acquisitions={"repeated": 0, "withLosses": 0})
    assert seen == [(k, m) for m in ST.DAC_CAPABLE + ST.DAC_ONLY for k in ("acquire", "analyse")]
    # an analogue run of a DAC-capable measurement never reaches app.dacsource (its own acquisition asks the analyzer)
    seen.clear()
    with pytest.raises(Exception):                  # (it reaches for the analyzer, which this context hasn't got)
        E.ACQUIRE["thd"](E.Ctx(qa=None, settings=ST.defaults()))
    assert seen == []
    # a digital Raw is analysed as digital whatever the settings now say; the generic result is never graded
    assert E.ANALYSE["noise"](E.Raw("noise", 48000, {}, {"source": "dac"}), ST.defaults())["generic"] == "dac"
    assert E.verdict("thd", dict(generic, channels={"L": {"thdn": -100.0}}), {"thd": -80.0}) is None
    assert E.Ctx(qa=None, settings=s).sink is None


def test_a_generic_result_s_readings_headline_and_csv_are_the_dac_views_own(tmp_path):
    from app import dacviews as DV
    res = {"generic": "dac", "summary": "A summary", "checks": [], "channels": {"L": {}, "R": {}},
           "graph": {"views": {"spectrum": {"title": "Spectrum", "x": {"label": "Frequency", "unit": "Hz", "log": True},
                                            "y": {"label": "Level", "unit": "dBFS"},
                                            "series": [{"key": "s", "label": "Spectrum", "view": "spectrum", "x": [100.0, 1000.0],
                                                        "y": [-120.0, -1.0], "xUnit": "Hz", "yUnit": "dBFS", "channel": "L"}]}}},
           "dac": {"route": "Audio device", "device": {"id": "d", "name": "A test DAC"}, "format": "PCM 48 kHz 24-bit",
                   "results": [], "paths": [{"name": "rate", "word": "confirmed", "detail": "48 kHz as asked"}], "record": {}}}
    assert RD.readings_rows("thd", res, ST.defaults()["thd"]) == DV.readings_rows(res)
    assert HL.headline("thd", res) == DV.headline(res) and HL.headline("thd", res)["good"] == ""
    rec = {"id": "r0001", "created": "2026-11-23T10:00:00", "results": res, "settings": ST.defaults(), "analyzer": {}}
    p = tmp_path / "run.csv"
    RD.write_csv(p, "thd", rec)
    text = p.read_text(encoding="utf-8")
    assert text.startswith("run,r0001,Level & distortion") and "digital source,\"Audio device, A test DAC\"" in text
    assert "format,PCM 48 kHz 24-bit" in text and "readings at full precision" in text and "column centre Hz" not in text
    assert "FFT size" not in text and "window," not in text                  # the analogue page's settings are not its
    # a view of a DAC-capable page stands for the generic view of that name, else the first; a DAC-only page's view the
    # run holds nothing for is drawn as words
    assert plots.generic_view("thd", res, "spectrum") == "spectrum" and plots.generic_view("thd", res, "bands") == "spectrum"
    assert plots.generic_view("lowlevel", res, "staircase") is None
    for m, view in (("thd", "bands"), ("dac", "checks"), ("lowlevel", "staircase"), ("oob", "spectrum")):
        assert plots.render_png(m, res, ST.defaults(), view, width=400, height=300)[:4] == b"\x89PNG"
    with pytest.raises(ValueError):
        plots.render_png("dac", res, ST.defaults(), "bands")


def test_a_report_row_taller_than_a_page_goes_on_over_the_next_page():
    """A digital run's record entry can wrap to more lines than a page holds: the report's table draws it as far as it
    fits and goes on, marked "(continued)", on the next page, the table's head drawn again there; it never stops the
    report, and every word of it is drawn once."""
    import matplotlib.pyplot as plt
    from app import report as RP
    saved = []

    class Book:
        dry, pages = False, 0

        def save(self, fig):
            saved.append([t.get_text() for t in fig.texts])
            plt.close(fig)
    fl = RP._Flow(Book(), "A run")
    fl.page("A run")
    tall = ["A record entry", "word " * 2000, ""]
    fl.table({"title": "", "head": ["Reading", "L", "R"], "rows": [["Before", "1 dB", "2 dB"], tall, ["After", "3 dB", "4 dB"]],
              "numeric": [], "top": [], "before": [], "after": []})
    fl.save()
    texts = [t for p in saved for t in p]
    assert 2 <= len(saved) < 20 and "Before" in texts and "After" in texts
    assert any(t.startswith("(continued)") for t in texts)
    assert sum(t.count("word") for t in texts) == 2000
    assert all("Reading" in p for p in saved)                     # the head over the table on every page it is on


# ---- runs over HTTP on the demo --------------------------------------------------------------------------------------

@pytest.mark.parametrize("m", ST.DAC_CAPABLE)
def test_a_dac_capable_measurement_runs_from_an_audio_device_and_gives_all_its_data(app, m, monkeypatch):
    c, ctl, tmp = app
    if m == "tvl":                                   # a level sweep at two levels (and two of the linearity steps)
        monkeypatch.setattr(DS, "TVL_LEVELS", (0.0, -10.0))
        monkeypatch.setattr(DS, "LIN_DOWN_TO_DB", {16: -10.0, 24: -10.0})
    c.set(dac=DIGITAL, **({m: QUICK[m]} if m in QUICK else {}))
    _checked(ctl)
    assert E.needs_tone(m, c.settings()) is False
    seen, unspy = _spy_outputs(ctl)
    try:
        rid = _run(c, m)
    finally:
        unspy()
    assert seen["buffers"] > 0 and seen["voiced"] == 0           # recorded, and the analyzer's outputs played nothing
    res = c.results(m)
    r = res["results"]
    assert r["generic"] == "dac" and r["summary"] and isinstance(r["checks"], list) and res.get("verdict") is None
    assert r["dac"]["route"] == "Audio device" and r["dac"]["results"]
    rows = c.readings(m)["rows"]
    assert rows and all(len(x) == 3 for x in rows)
    from app import dacviews as DV
    from app import report as RP
    own = DV.views(r)
    assert set(own) <= set(plots.views_of(m, r))
    for view in plots.views_of(m, r):                # the page's views and every one of the result's own, by name
        assert c.plot(m, view=view, width=500, height=300)[:4] == b"\x89PNG", view
    drawn = RP._views_for(m, c.settings(), "all", r)   # a report with every view draws each of the result's own once
    assert {plots.generic_view(m, r, v) for v in drawn} >= set(own), (m, drawn, own)
    if m == "thd":                                   # a zoomed spectrum: one tone's, drawn from the raw capture, no reading moved
        before = c.results(m)["results"]
        z = c.spectrum(m, 100.0, 2000.0)
        assert z["stimulus"] and z["spectrum"]["unit"] == "dBFS" and z["spectrum"]["fmax"] == 2000.0
        assert c.results(m)["results"] == before
        with pytest.raises(ClientError) as e:         # a tone it didn't play: refused in words of its own
            c.spectrum(m, 100.0, 2000.0, stimulus="t7")
        assert e.value.status == 400 and "no tone" in str(e.value)
    if m == "tvf":                                   # a step preview: the run is a DAC's, not "not a stepped sweep"
        with pytest.raises(ClientError) as e:
            c.step_preview(rid, 0)
        assert e.value.status == 400 and "DAC" in str(e.value) and "isn't a stepped sweep" not in str(e.value)
    csv = c.run_csv(rid)
    assert csv.startswith("run," + rid) and "readings at full precision" in csv and "column centre Hz" not in csv
    if m == "trend":                                 # the controller keeps readings over time as readings, not a recording
        with pytest.raises(ClientError) as e:
            c.run_audio(rid)
        assert e.value.status == 409
    else:
        assert len(c.run_audio(rid)) > WAV_LEAST
    rep = c.report("both", run_ids=[rid], sections={"contents": True}, views="all")
    assert c.download(rep["files"][-1])[:4] == b"%PDF"
    head = HL.headline(m, r)
    assert head is not None and head["text"] and head["good"] == ""


def test_live_is_refused_for_a_digital_source_and_plays_nothing(app):
    c, ctl, tmp = app
    c.set(thd={"fft": 8192, "level": -6.0, "range": 6})
    seen, unspy = _spy_outputs(ctl)
    try:
        c.set(dac={"source": "Audio device"})
        for confirmed in (False, True):              # with or without a hookup confirmed: refused in words, before anything plays
            if confirmed:
                c.confirm_hookup(key=c.hookup()["key"], by="the register test")
            for m in ("thd", "noise"):
                with pytest.raises(ClientError) as e:
                    c.live_start(m)
                assert e.value.status == 409 and e.value.code == "dac_live_not_offered", (m, e.value)
                assert e.value.message == E.live_digital_words(m, c.settings()) and "Audio device" in e.value.message
                assert ctl.live is None
        assert seen["voiced"] == 0
        # live from the analyzer's outputs, then a digital source chosen: live stops, saying why
        c.set(dac={"source": "Analyzer outputs"})
        c.confirm_hookup(key=c.hookup()["key"], by="the register test")
        c.live_start("thd")
        assert ctl.live is not None
        c.set(dac={"source": "Test files"})
        assert ctl.live is None and "Continuous mode isn" in (ctl.error or "")
    finally:
        unspy()
        if ctl.live is not None:
            c.live_stop()


def test_a_dac_analysis_setting_changed_analyses_the_digital_run_on_show_again(app):
    c, ctl, tmp = app
    c.set(dac=DIGITAL, nmod={"what": "Signal modulation (6.4.4)"})
    _checked(ctl)
    _run(c, "nmod")
    band = lambda: c.results("nmod")["results"]["dac"]["record"]["analysis"]["band"]["hiHz"]   # noqa: E731
    assert band() == ST.SCHEMA["dac"]["bandEdge"].default
    c.set(dac={"bandEdge": 15000.0})
    got = c.results("nmod")
    assert band() == 15000.0                         # analysed again with it, as "applied" says
    assert [(x["group"], x["key"]) for x in got["changes"]["applied"]] == [("dac", "bandEdge")] and got["changes"]["run"] == []


def test_with_the_analyzer_s_outputs_a_thd_run_is_the_analogue_one(app):
    c, ctl, tmp = app
    c.set(thd={"fft": 8192, "level": -6.0, "range": 6})
    assert E.needs_tone("thd", c.settings()) is True
    _run(c, "thd")
    r = c.results("thd")["results"]
    assert "generic" not in r and r["channels"]["L"]["thdn"] is not None


def test_the_new_keys_are_in_the_schema_s_groups_and_measurements(app):
    c, ctl, tmp = app
    sc = c.schema()
    for m in NEW:
        assert m in sc["groups"] and "view" in sc["groups"][m] and sc["measurements"][m] == ST.TITLES[m]
    assert list(sc["measurements"]) == list(ST.MEASUREMENTS)


# ---- the window ------------------------------------------------------------------------------------------------------

@pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("osascript"),
                    reason="the window's scripts are run in JavaScriptCore through osascript (macOS)")
def test_the_window_draws_every_new_page_bare_and_with_a_run_and_a_digital_thd_page(app, monkeypatch):
    from test_window_js import window_js
    c, ctl, tmp = app
    monkeypatch.setattr(DS, "THD_LEVELS", (0.0, -1.0, -20.0))                # a digital thd kept short: three levels
    c.set(dac=DIGITAL, nmod={"what": "Signal modulation (6.4.4)"})
    _run(c, "dac")                                   # the DAC check first [design 12.6]: drawn below
    _run(c, "nmod")
    got = {"nmod": c.results("nmod")}
    _run(c, "noise")
    got["noise"] = c.results("noise")
    _run(c, "thd")
    got["thd"] = c.results("thd")
    assert got["thd"]["results"]["generic"] == "dac"
    # The window takes whether a page plays from GET /state's dac.silent alone [design 12.4], so the analogue case below
    # is given the list the server would send with the analyzer's outputs as the source
    s_an = json.loads(json.dumps(c.settings()))
    s_an["dac"]["source"] = "Analyzer outputs"
    silent_an = [m for m in ST.MEASUREMENTS if not E.needs_tone(m, s_an)]
    # The stand-in page has no frames to cancel and no canvas to draw on: a canvas here takes any drawing call and
    # gives back the same, so the graph's own code runs through; a renderer's error is kept in QA.errors, not printed.
    body = ("window.cancelAnimationFrame = function () {}; console.error = function () {};"
            " window.getComputedStyle = function () { return { getPropertyValue: function () { return ''; } }; };"
            " var P = new Proxy(function () {}, { get: function (t, k) { return k === 'width' ? 0 : k === Symbol.toPrimitive ? function () { return 0; } : P; },"
            "   apply: function () { return P; }, set: function () { return true; } });"
            " var mk = __el; __el = function (id) { var e = mk(id); e.getContext = function () { return P; }; return e; };"
            " Object.keys(__els).forEach(function (id) { __els[id].getContext = function () { return P; }; });"
            " var out = {}; var pages = " + json.dumps(list(NEW) + ["thd", "noise"]) + "; var got = " + json.dumps(got) + ";"
            " pages.forEach(function (p) {"
            "   QA.S.server.view.page = p; QA.S.results = {}; if (got[p]) QA.S.results[p] = got[p];"
            "   QA.errors.length = 0; QA.render(); QA.renderNow();"
            "   out[p] = { errors: QA.errors.slice(), tiles: QA.tiles(p), line: QA.pages.runLine(p), empty: document.getElementById('plotEmpty').innerHTML,"
            "              needsTone: QA.needsTone(p) };"
            " });"
            " out._tables = { only: QA.DAC_ONLY, capable: QA.DAC_CAPABLE, digital: QA.DAC_DIGITAL };"
            " QA.S.server.settings.dac.source = 'Analyzer outputs'; QA.S.server.dac.silent = " + json.dumps(silent_an) + ";"
            " out._analogue = {}; pages.forEach(function (p) { out._analogue[p] = QA.needsTone(p); });"
            " return out;")
    ans = window_js(tmp, body, ctl.state(), c.schema())
    # the window's copies of the app's tables, and its rule for what plays from the analyzer, are the engine's
    # [design 12.4]
    tables = ans.pop("_tables")
    assert tables == {"only": list(ST.DAC_ONLY), "capable": list(ST.DAC_CAPABLE), "digital": list(ST.DAC_DIGITAL)}
    analogue = ans.pop("_analogue")
    s = c.settings()
    for p, a in ans.items():
        assert a["needsTone"] is E.needs_tone(p, s) is False, p                # a DAC run: the analyzer plays nothing
    s["dac"]["source"] = "Analyzer outputs"
    for p in ("thd", "noise"):
        assert analogue[p] is E.needs_tone(p, s), p
    assert analogue["thd"] is True and all(analogue[p] is False for p in NEW)
    for p, a in ans.items():
        assert a["errors"] == [], (p, a["errors"])
        assert a["line"], p
    assert "harmonicGroup" not in json.dumps(ans["thd"])                        # the thd page drew a DAC run without the analogue tiles
    assert not ans["nmod"]["line"].startswith("Not run yet") and ans["oob"]["line"].startswith("Not run yet")
    # a digital noise run: the window draws the result's own views [design 12.7], so the graph is not empty
    assert got["noise"]["results"]["graph"]["views"] and ans["noise"]["empty"] == ""
