"""A DAC's Level & distortion run plays several tones: each is drawn from the run's raw capture for display (the
columns the analogue spectrum is drawn from, in dBFS), never changing a reading; zoomed at the tone asked for, under
the page's analysis mode; pictured, put in a CSV and in a report at the tone asked for, each tone's picture named by its
level. A run whose raw capture is gone draws what it kept, the remainder floor and fitted lines, and says so."""
import math
import re

import pytest

from app import dacdisplay as DD
from app import engine as E
from app import present as PR
from app.controller import ApiError, Controller
from app.store import Store

import dac.native as N
from conftest import run_native_dir  # noqa: E402


@pytest.fixture(scope="module")
def ctl(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("tones")
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    c = Controller(Store(tmp / "d", config_dir=tmp / "c"), demo=True, fake_realtime=False)
    c.new_project("Tones", {"dut": "none"})
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the tones test")
    c.patch_settings({"dac": {"source": "Audio device", "checks": "Rate, level and continuity", "acquisitionS": 0.25}})
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the tones test")
    for m in ("dac", "thd"):
        assert c.wait_job(c.run(m)["id"], 600)["state"] == "done"
    yield c
    c.shutdown()
    N.reset()
    mp.undo()


def _col(sp, hz):
    n = sp["cols"]
    return min(range(n), key=lambda k: abs(math.log(sp["fmin"] * (sp["fmax"] / sp["fmin"]) ** ((k + 0.5) / n) / hz)))


def test_every_tone_is_drawn_from_the_raw_capture_at_its_level_and_no_reading_moves(ctl):
    rid = ctl.current["thd"]
    stored = ctl.session.run_record(rid)["results"]
    got = ctl.results("thd")
    assert got["results"] == stored                                       # as measured: the readings as kept
    shown = got["display"]["spectrum"]
    levels = {x["id"]: x["level"]["value"] for x in PR.dac_stimuli(stored) if x["level"]}
    assert {"t0", "t1", "t60", "t90"} <= set(shown)
    for part, sp in shown.items():
        top = sp["Lmx"][_col(sp, sp["toneHz"])] / 10
        assert levels[part] - 1.5 <= top <= levels[part] + 0.1, (part, top)        # a Hann window's scallop at most
        assert sp["unit"] == "dBFS" and sp["display"] is True
    spec = next(v for v in got["present"]["views"] if v["id"] == "spectrum")
    assert spec["trace"] == "full" and spec["per"]["t1"] == "full"


def test_a_tone_is_zoomed_where_asked_and_never_analysed_again(ctl, monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("analysed again")
    monkeypatch.setitem(E.ANALYSE, "thd", refuse)
    z = ctl.spectrum_zoom("thd", 900.0, 1100.0, stimulus="t60")
    assert z["stimulus"] == "t60" and z["analysis"] == "as measured" and z["spectrum"]["fmax"] == 1100.0
    assert -61.5 <= max(z["spectrum"]["Lmx"]) / 10 <= -59.9
    assert ctl.spectrum_zoom("thd", 900.0, 1100.0)["stimulus"] == "t1"                    # the default tone
    with pytest.raises(ApiError) as e:
        ctl.spectrum_zoom("thd", 900.0, 1100.0, stimulus="t7")
    assert e.value.status == 400


def test_a_run_whose_raw_capture_is_gone_draws_what_it_kept_and_says_so(ctl, monkeypatch):
    rid = ctl.current["thd"]
    def gone(r):
        raise KeyError(r)
    monkeypatch.setattr(ctl.session, "raw", gone)
    ctl._display_cache.clear()
    ctl._reads.kept.clear()                 # (and what a zoom read before kept: since the saved-runs build, kept a while)
    got = ctl.results("thd")
    assert "display" not in got
    spec = next(v for v in got["present"]["views"] if v["id"] == "spectrum")
    assert spec["trace"] == "reduced" and spec["reduced"] == "remainder floor and fitted lines"
    with pytest.raises(ApiError) as e:
        ctl.spectrum_zoom("thd", 900.0, 1100.0, stimulus="t1")
    assert e.value.status == 409 and "remainder floor and fitted lines" in e.value.message
    st = ctl.picture_stimulus("thd", rid, got["results"], "t60")
    assert st["spectrum"] is None and st["name"] == "−60 dBFS"
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from app import plots
    fig = plt.figure()
    ax = fig.add_subplot(111)
    plots.draw(ax, "thd", got["results"], ctl.get_settings(), "spectrum", "light", None, st)
    assert "−60 dBFS" in ax.get_title(loc="left") and plots.REDUCED_NOTE in ax.get_title(loc="left")
    plt.close(fig)
    ctl._display_cache.clear()


def test_pictures_of_two_tones_have_two_names_and_an_analogue_run_has_no_tone(ctl):
    a = ctl.export_png(None, "thd", "spectrum", stimulus="t1")
    b = ctl.export_png(None, "thd", "spectrum", stimulus="t60")
    assert a["path"] != b["path"] and "-1dBFS" in a["path"] and "-60dBFS" in b["path"]
    assert ctl.export_png(None, "thd", "spectrum")["path"] == a["path"]                     # the default tone's
    with pytest.raises(ApiError) as e:
        ctl.picture_stimulus("thd", "r0001", {"channels": {}}, "t1")
    assert e.value.status == 400


def test_the_csv_adds_the_tone_on_show_and_keeps_the_whole_run(ctl):
    rid = ctl.current["thd"]
    whole = ctl.run_csv(rid, "measured")
    one = ctl.run_csv(rid, "measured", "t60")
    assert "the spectrum shown" not in whole
    assert one.startswith(whole.rstrip("\r\n")[:2000]) and "the spectrum shown,-60 dBFS,\"drawn from the raw capture" in one


def test_the_report_draws_the_default_tone_the_tone_on_screen_or_every_tone(ctl, monkeypatch):
    # what each report draws: the spectrum pages and the tone each is of (the pages around them hold text whose
    # wrapping moves with the run's figures, so the reports' lengths are not compared, but for every tone's being longer)
    import matplotlib.text as MT
    from app import report as R
    from app.report import make_report
    drawn, real = [], R._Book.save

    def save(book, fig):
        if not book.dry:
            drawn.extend(t.get_text() for t in fig.findobj(MT.Text) if t.get_text().startswith("Spectrum\n")
                         and "raw capture drawn" in t.get_text())
        return real(book, fig)
    monkeypatch.setattr(R._Book, "save", save)

    def report(**kw):
        drawn.clear()
        got = make_report(ctl, "pdf", [rid], analysis="measured", sections={"harmonics": False}, **kw)
        return got, [re.search(r"[−-]?\d+ dBFS", t.split("\n")[1]).group(0) for t in drawn]      # (the tone the head's second line names)
    rid = ctl.current["thd"]
    (one, g1), (every, ge), (shown, gs) = report(), report(tones="every"), report(tones="shown", stimulus="t60")
    assert one["tones"] == "default" and g1 == ["−1 dBFS"], g1
    assert gs == ["−60 dBFS"], gs
    assert set(g1 + gs) <= set(ge) and len(ge) > 1 and every["pages"] > one["pages"], ge
    with pytest.raises(ApiError):
        make_report(ctl, "pdf", [rid], tones="all")
    with pytest.raises(ApiError):
        make_report(ctl, "pdf", [rid], tones="shown", stimulus="t7")


def test_the_display_is_the_painter_s_own_shape():
    # the columns are app.engine.spectrum_graph's, so the window's one spectrum painter draws both sources
    import numpy as np

    class Raw:
        fs = 48000
        arrays = {"t1:L": np.sin(2 * np.pi * 1000 * np.arange(48000) / 48000), "t1:R": np.zeros(48000)}
        meta = {"parts": [{"name": "t1", "spec": {"kind": "sine", "freq": 1000.0, "level": -3.0},
                           "meta": {"fitFullScaleV": {"L": 1 / math.sqrt(2), "R": 1 / math.sqrt(2)}}}]}
    sp = DD.part_spectrum(Raw(), "t1", {"thd": {"win": "Hann", "fft": 16384}})
    assert {"fmin", "fmax", "cols", "lin", "binHz", "Lmx", "Lmn", "Lav", "Rmx", "Rmn", "Rav"} <= set(sp) and sp["cols"] == E.COLS
    assert -1.5 < max(sp["Lmx"]) / 10 <= 0.05                                 # a full-scale sine at 0 dBFS
    assert DD.part_spectrum(Raw(), "t2", {}) is None


def test_the_evidence_of_a_run_made_today_names_each_record_by_its_stimulus(ctl):
    got = ctl.results("thd")
    codes = {x["id"] for x in PR.dac_stimuli(got["results"])}
    rows = [r for k in got["present"]["checks"] for r in ((k.get("evidence") or {}).get("rows") or [])]
    assert rows                                                               # a run made today keeps its evidence
    for r in rows:
        for cell in r:
            assert not any(c in str(cell).split() for c in codes), r


def test_a_picture_and_a_report_are_drawn_from_the_selection_they_are_given(ctl):
    import csv
    import io
    from pathlib import Path
    from app.report import make_report
    rid = ctl.current["thd"]
    d = ctl.export_png(None, "thd", "density", stimulus="t60")
    assert "_density_" in d["path"] and "-60dBFS" in d["path"]
    near = ctl.export_png(None, "thd", "spectrum-near", stimulus="t1", kept=True)
    assert "_spectrum-near_" in near["path"] and "_kept" in near["path"]
    # the report and its CSV take the window's selection whole: the tone, what the run kept, the view
    sel = {"thd": {"runId": rid, "view": "spectrum", "stimulus": "t60", "kept": True, "fitted": False, "analysis": "as measured"}}
    r = make_report(ctl, "csv", [rid], analysis="now", tones="shown", selection=sel)
    text = Path(r["files"][0]).read_text(encoding="utf-8")
    rows = [x for x in csv.reader(io.StringIO(text)) if x[:1] == ["the spectrum shown"]]
    assert rows and rows[0][1] == "-60 dBFS" and "remainder floor and fitted lines" in rows[0][2]


def test_a_writer_given_a_tone_draws_no_overlay():
    import matplotlib
    matplotlib.use("Agg")
    from app import plots
    from present_claims import load
    res = load("dac_thd")["results"]
    out = []
    plots.render_png("thd", res, {"thd": {}}, view="spectrum", overlays=[("r0009", res)], overlays_out=out,
                     stimulus={"id": "t1", "name": "−1 dBFS", "spectrum": None, "kept": True})
    assert out and all(not ok and why == "not drawn on one tone of a DAC run" for _, ok, why in out)


def test_a_note_kept_at_its_place_is_drawn_in_a_picture_of_that_tone_and_an_older_one_too():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from app import plots
    from present_claims import load
    res = load("dac_thd")["results"]
    notes = [{"view": "spectrum:t60", "x": 1000.0, "y": -100.0, "text": "at this tone"},
             {"view": "spectrum:t1", "x": 1000.0, "y": -100.0, "text": "at another"},
             {"view": "Spectrum", "x": 2000.0, "y": -120.0, "text": "kept before"}]
    fig = plt.figure()
    ax = fig.add_subplot(111)
    plots.draw(ax, "thd", res, {"thd": {}}, "spectrum", "light", notes,
               {"id": "t60", "name": "−60 dBFS", "spectrum": None, "kept": True, "view": "spectrum"})
    said = [t.get_text() for t in ax.texts]
    plt.close(fig)
    assert any("at this tone" in t for t in said) and any("kept before" in t for t in said)
    assert not any("at another" in t for t in said)


def test_a_report_takes_the_screen_s_kept_choice_at_any_tone_setting_and_a_view_of_no_tone_writes_no_tone(ctl):
    import csv
    import io
    from pathlib import Path
    from app.report import make_report
    rid = ctl.current["thd"]
    sel = {"thd": {"runId": rid, "view": "spectrum", "stimulus": "t60", "kept": True, "fitted": False, "analysis": "as measured"}}
    r = make_report(ctl, "csv", [rid], analysis="now", tones="default", selection=sel)
    on = [x for x in csv.reader(io.StringIO(Path(r["files"][0]).read_text(encoding="utf-8"))) if x[:1] == ["the spectrum shown"]]
    assert on and "remainder floor and fitted lines" in on[0][2]               # kept, at the default tone
    checks = dict(sel["thd"], view="checks", stimulus=None, kept=False)
    r = make_report(ctl, "csv", [rid], analysis="now", tones="shown", selection={"thd": checks})
    text = Path(r["files"][0]).read_text(encoding="utf-8")
    assert "the spectrum shown" not in text and "the graph shown" not in text


def test_a_picture_draws_only_the_channels_the_window_shows():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from app import plots
    from app import settings as ST
    from present_claims import load
    res = load("analogue_thd")["results"]
    fig = plots.picture("thd", res, ST.defaults(), view="waveform", channels="L")
    try:
        labs = [ln.get_label() for ln in fig.axes[0].get_lines()]
        assert any(x.startswith("IN L") for x in labs) and not any(x.startswith("IN R") for x in labs)
    finally:
        plt.close(fig)
