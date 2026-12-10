"""Opening a saved run, and "Analyse again now" (0.11.0's rule, docs/api.md "Opening a run"): opening never analyses a
recording on a page built on its presentation, and shows what the run stored, as measured; a digital run of another
page is shown from its record where nothing it reads has changed; an explicit "Analyse again now" always analyses the
recording, with the controller's lock free while it does, and says "analysed again" only when it did."""
from __future__ import annotations

import copy
import json
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_present_sweeps import rec  # noqa: E402


@pytest.fixture
def saved(tmp_path):
    from app import APP_VERSION
    from app.controller import Controller
    from app.store import Store
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    c.new_project("Saved runs", {"dut": "none"})
    path = Path(c.session.path)
    pj = json.loads((path / "project.json").read_text(encoding="utf-8"))
    ids = {}
    runs = [("aw_tvf", None), ("dc_tvf", None), ("dx_xtalk", None), ("dc_tvf", "dac"), ("dc_tvf", "nmod")]
    (path / "runs").mkdir(exist_ok=True)
    for i, (name, as_meas) in enumerate(runs, start=1):
        r = copy.deepcopy(rec(name))
        if as_meas:                             # a digital run of a page not built on its presentation, made by this version
            r["meas"] = as_meas
            r["settings"]["dac"] = dict(c.settings["dac"])
            r["settings"][as_meas] = dict(c.settings[as_meas])
            r["appVersion"] = APP_VERSION
        rid = f"r{i:04d}"
        r["id"] = rid
        (path / "runs" / f"{rid}.json").write_text(json.dumps(r), encoding="utf-8")
        pj["runs"].append({"id": rid, "meas": r["meas"], "created": r["created"], "summary": "", "verdict": None,
                           "appVersion": r.get("appVersion")})
        ids[as_meas or name] = rid
    pj["runCount"] = len(runs)
    (path / "project.json").write_text(json.dumps(pj), encoding="utf-8")
    c.close_project()
    c.open_project(str(path))
    yield c, ids
    c.shutdown()


def _refuse(*a, **k):
    raise AssertionError("a recording was analysed on opening")


def test_opening_through_open_run_never_analyses_a_recording(saved, monkeypatch):
    """A sweep (either source) and a digital run of a page without a presentation, each opened as a person opens it."""
    from app import engine as E
    c, ids = saved
    for m in list(E.ANALYSE):
        monkeypatch.setitem(E.ANALYSE, m, _refuse)
    monkeypatch.setattr(c.session, "raw", _refuse)
    for name, rid in ids.items():
        c.error = None
        got = c.open_run(rid)
        assert c.error is None, (name, c.error)
        assert got["runId"] == rid and got["results"] == c.session.run_record(rid)["results"], name
        if got["measurement"] in ("tvf", "tvl", "xtalk", "thd"):
            assert got["analysis"] == "as measured", name


def test_a_digital_run_opens_as_measured_whatever_changed_its_recording_never_read_on_opening(saved, monkeypatch):
    """The DAC check's page, built on its presentation since 0.14.0 (Noise modulation since 0.13.0, Noise & hum since
    0.12.0): a limit, or its band edge, changed since the run: it opens as measured, its recording never read on opening
    (the path docs/api.md lists for a digital run analysed again on opening has no page left)."""
    from app import engine as E
    c, ids = saved
    rid = ids["dac"]
    calls = []
    monkeypatch.setitem(E.ANALYSE, "dac", lambda raw, s: calls.append(1) or c.session.run_record(rid)["results"])
    monkeypatch.setitem(E.ANALYSE, "nmod", lambda raw, s: calls.append("nmod") or c.session.run_record(ids["nmod"])["results"])
    monkeypatch.setattr(c.session, "raw", lambda r: object())
    c.patch_settings({"limits": {"on": True}})
    got = c.open_run(rid)
    assert calls == [] and got["analysis"] == "as measured" and got["present"]["measurement"] == "dac"
    c.settings["dac"]["bandEdge"] = float(c.settings["dac"]["bandEdge"]) - 2000.0
    got = c.open_run(rid)
    assert calls == [] and got["analysis"] == "as measured"
    got = c.open_run(ids["nmod"])
    assert calls == [] and got["analysis"] == "as measured" and got["present"]["measurement"] == "nmod"


def test_analyse_again_now_always_analyses_with_the_lock_free_and_says_so_only_when_it_did(saved, monkeypatch):
    from app import engine as E
    c, ids = saved
    rid = ids["dc_tvf"]
    c.open_run(rid)
    stored = c.session.run_record(rid)["results"]
    seen = {}

    def analyse(raw, s):
        got = c.lock.acquire(blocking=False)         # the lock is free while the recording is analysed
        if got:
            c.lock.release()
        # (the window's way, ?wait=0: a script's GET /results waits for the analysis since the saved-runs build)
        other = threading.Thread(target=lambda: seen.setdefault("state", c.results("tvf", wait=False)["runId"]))
        other.start()
        other.join(5)
        seen["free"], seen["calls"] = got, seen.get("calls", 0) + 1
        out = copy.deepcopy(stored)
        out["summary"] = "worked out again"
        return out
    monkeypatch.setitem(E.ANALYSE, "tvf", analyse)
    monkeypatch.setattr(c.session, "raw", lambda r: object())
    got = c.set_analysis("tvf", "analysed again")
    assert seen.get("calls") == 1 and seen["free"] and seen.get("state") == rid       # analysed, settings unchanged, unblocked
    assert got["analysis"] == "analysed again" and got["results"]["summary"] == "worked out again"
    # it fails: the last good analysis stays, said as that, and why it failed is said with it (since the saved-runs build;
    # before, the run went back to as measured and the error line said it), never the stored results called analysed again
    monkeypatch.setitem(E.ANALYSE, "tvf", lambda raw, s: (_ for _ in ()).throw(ValueError("no tone")))
    got = c.set_analysis("tvf", "analysed again")
    assert got["analysis"] == "analysed again" and got["results"]["summary"] == "worked out again" and "no tone" in got["readFailed"]


def test_a_changed_response_correction_moves_nothing_on_a_digital_sweep(saved, monkeypatch):
    from app import engine as E
    c, ids = saved
    c.open_run(ids["dc_tvf"])
    monkeypatch.setitem(E.ANALYSE, "tvf", _refuse)
    with c.lock:
        c._work_out_again("tvf", "frCorrection")
    assert c.results("tvf")["analysis"] == "as measured"


# -- item 10: the report and a picture of a DAC sweep ------------------------------------------------------------------

def test_the_report_makes_no_tone_drawing_for_a_sweep_and_never_its_presentation_for_it(monkeypatch):
    from app import present as PR
    from app import report as RP
    r = rec("dc_tvf")
    r["id"] = "r0002"
    monkeypatch.setattr(PR, "present", lambda *a, **k: (_ for _ in ()).throw(AssertionError("a presentation made for nothing")))
    assert RP._tones_of(None, r, "as measured", None, {"view": "spectrum"}) is None


def test_a_picture_of_a_dac_sweep_draws_the_level_and_channels_on_show_named_in_its_file(saved):
    from app.controller import ApiError
    c, ids = saved
    rid = ids["dc_tvf"]
    levels = [x["id"] for x in c.open_run(rid)["present"]["stimuli"]]
    assert len(levels) >= 2
    a = c.export_png(rid, None, "thdn-frequency", stimulus=levels[0], channels="L")
    b = c.export_png(rid, None, "thdn-frequency", stimulus=levels[1], channels="L")
    assert a["path"] != b["path"] and "_L_" in Path(a["path"]).name and "dBFS" in Path(a["path"]).name, (a["path"], b["path"])
    with pytest.raises(ApiError):
        c.export_png(rid, None, "thdn-frequency", stimulus="not a level")
    with pytest.raises(ApiError):                     # an analogue sweep has no level to choose
        c.export_png(ids["aw_tvf"], None, None, stimulus="0")


def test_a_dac_sweep_view_drawn_at_one_level_holds_that_level_s_series_alone():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from app import dacviews as DV
    from app import present as PR
    r = copy.deepcopy(rec("dc_tvf"))
    lv = [x["id"] for x in PR.present("tvf", {"results": r["results"]})["stimuli"]]
    for s in r["results"]["graph"]["views"]["thdn-frequency"]["series"]:      # (the fixture keeps its series empty)
        s.update(x=[100.0, 1000.0], y=[-100.0, -101.0])
    fig, ax = plt.subplots()
    try:
        DV.draw(ax, r["results"], "thdn-frequency")
        every = len([x for x in ax.get_lines() if not x.get_label().startswith("_")])
        ax.clear()
        DV.draw(ax, r["results"], "thdn-frequency", level=lv[0])
        one = len([x for x in ax.get_lines() if not x.get_label().startswith("_")])
    finally:
        plt.close(fig)
    assert 0 < one < every, (one, every)
