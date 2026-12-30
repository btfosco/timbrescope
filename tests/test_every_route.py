"""Every route of the API, called over HTTP at least once, with what it answers looked at: one long session on the
simulated analyzer that does through the Python client everything the window can do, start to finish. At the end the
routes it called are set against the server's own list: a route nobody called fails the test, so a new route comes
with a call here. (tests/test_api_audit.py runs every measurement and fetches all its data; this is every other
thing: the project, the runs on file, the curves, the recipes, the window's own asks.)"""
import re
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("matplotlib")                    # the plots and reports need the app extras (pip install -e '.[app]')

from app import dacsource as DS  # noqa: E402
from app.client import Client, ClientError  # noqa: E402
from app.controller import Controller  # noqa: E402
from app.server import ROUTES, AppServer  # noqa: E402
from app.store import Store  # noqa: E402
from conftest import char_confirm  # noqa: E402

BY = "the route walk, on the simulated analyzer"


def test_every_route_answers_over_http(tmp_path, monkeypatch, no_finder):
    ctl = Controller(Store(tmp_path / "data"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    c = Client(api_file=tmp_path / "api.json")
    called = []
    plain = c.request

    def request(method, path, *a, **k):
        called.append((method, path))
        return plain(method, path, *a, **k)
    c.request = request
    srv.dialog = lambda start, kind="folder", types=None, name=None: str(tmp_path / "chosen")     # the person's answer to a dialog
    try:
        # -- the app, the analyzer, a project --------------------------------------------------------------------------------
        assert c.index()["api"] == "v1" and c.status()["connected"] is False and c.help()["topics"]["thdn"]["title"]
        assert c.project() is None and c.state()["project"] is None
        assert c.set_prefs(openLastAtStart=True)["openLastAtStart"] is True and c.projects()["prefs"]["openLastAtStart"] is True
        c.set_prefs(openLastAtStart=False)
        proj = c.new_project("Route walk", dut="none")
        assert c.project()["name"] == "Route walk" and c.edit_project(operator="A script")["fields"]["operator"] == "A script"
        assert c.connect(demo=True)["connected"] and c.calibration() and "thd" in c.schema()["groups"]
        # what each window costs (the window's selector): the four recommended by the word, widths in Hz with a rate
        wins = c.windows(4096, rate=48000)["windows"]
        assert [w["name"] for w in wins if w["recommended"]] == ["Hann", "Blackman-Harris", "Flat top", "Equiripple"]
        assert wins[3]["name"] == "Hann" and abs(wins[3]["enbwHz"] - 1.5 * 48000 / 4096) < 1e-9
        c.set(analyzer={"settle": 0.1}, thd={"fft": 8192, "level": -6.0, "range": 6}, fr={"len": 65536, "level": -6.0, "range": 6},
              noise={"fft": 8192, "range": 0}, tvf={"pts": "1", "fft": 8192, "level": -10.0, "settle": None}, zout={"pts": "1", "fft": 8192, "load2": 4})
        assert c.settings()["thd"]["fft"] == 8192
        c.set(thd={"fft": 16384})
        assert c.undo()["settings"]["thd"]["fft"] == 8192 and c.redo()["settings"]["thd"]["fft"] == 16384
        with pytest.raises(ClientError) as e:              # (no sequence's settings to put back: tests/test_pages_after_sequence.py)
            c.put_settings_back()
        assert e.value.code == "nothing_to_put_back"
        assert c.set_defaults(["thd.fft"])["settings"]["thd"]["fft"] != 16384
        c.set(thd={"fft": 8192})
        assert c.dialog(kind="save", name="x.json")["path"].endswith("chosen")
        # -- the hookup, runs and jobs -----------------------------------------------------------------------------------------
        assert c.hookup()["confirmed"] is False
        with pytest.raises(ClientError) as e:
            c.run("thd")
        assert e.value.code == "hookup_not_confirmed"
        assert c.confirm_hookup(key=c.hookup()["key"], by=BY)["confirmed"] and c.revoke_hookup()["confirmed"] is False
        c.confirm_hookup(key=c.hookup()["key"], by=BY)
        job = c.run("thd")
        assert c.job(job["id"])["kind"] == "run" and c.wait(job["id"], 60)["state"] == "done"
        r1 = c.job(job["id"])["runIds"][0]
        c.set(thd={"win": "Flat top"})
        assert c.revert("thd", "applied")["settings"]["thd"]["win"] != "Flat top"
        rep = c.repeat("fr")
        time.sleep(0.3)
        c.cancel(rep["id"])
        assert c.wait(rep["id"], 60)["state"] in ("done", "cancelled")
        seq = c.sequence(["thd", "noise", "tvf"], wait=True)
        assert seq["state"] == "done" and len(seq["runIds"]) == 3
        pts = c.job_points(seq["id"])                              # the last sweep's points, as they were measured
        assert pts["measurement"] == "tvf" and pts["series"] == 3 and pts["count"] == len(pts["points"]) >= 2 and pts["xUnit"] == "Hz"
        r2, rn, rt = seq["runIds"]
        c.run("fr", wait=True)
        rf = c.state()["current"]["fr"]
        # -- what a page shows of the run on show ---------------------------------------------------------------------------------
        assert c.results("thd")["runId"] == r2 and c.readings("thd")["rows"] and c.spectrum("thd", 900.0, 1100.0)["spectrum"]["cols"]
        assert c.results_analysis("thd", "analysed again")["analysis"] == "analysed again"
        assert c.results_analysis("thd", "as measured")["present"]["mode"]["analysis"] == "as measured"
        assert c.plot("thd", width=500, height=300)[:4] == b"\x89PNG" and c.plot(run=r1, width=500, height=300)[:4] == b"\x89PNG"
        assert c.view(page="analyzer")["page"] == "analyzer" and c.view()["page"] == "analyzer"
        assert c.open_run(r1)["runId"] == r1 and c.view()["page"] == "thd"
        assert c.overlays("thd", [r2])["overlays"] == [r2]
        table = c.compare("thd")
        assert table["runs"] and table["rows"] and Path(c.save_compare("thd")["path"]).exists()
        c.overlays("thd", [])
        assert c.window("theme-dark", timeout=0.2)["done"] is False                 # no window here to answer
        # -- runs on file --------------------------------------------------------------------------------------------------------
        assert [r["id"] for r in c.runs()][:2] == [r1] + [x["id"] for x in c.runs()][1:2] and c.run_record(r1)["meas"] == "thd"
        assert c.run_results(r1)["results"]["summary"] and c.run_csv(r1).startswith("run," + r1) and c.run_audio(r1)[:4] == b"RIFF"
        assert Path(c.export_run_audio(r1)["path"]).exists() and c.step_preview(rt, 0)["i"] == 0
        # analysed again from its kept recording with its own settings: the stored figures, digit for digit; a setting
        # that says what was captured is refused in words
        again = c.analyse_run(r1, graph=False)
        assert again["runId"] == r1 and again["sameAsKept"] is True and "graph" not in again["results"], again.get("differences")
        with pytest.raises(ClientError) as e:
            c.analyse_run(r1, {"thd": {"level": -3.0}})
        assert e.value.status == 400 and e.value.code == "capture_setting"
        assert c.run_residual(r1)[:4] == b"RIFF" and Path(c.export_run_residual(r1)["path"]).exists()
        sx = c.run_stretch(r1, 10, 60)
        assert sx["frames"] == 2400 and sx["spectrum"]["cols"] and set(sx["levels"]) == {"L", "R"}
        tf = c.tvf_testfile(str(tmp_path / "tones.wav"))
        assert Path(tf["path"]).exists() and tf["tones"] >= 10 and tf["short"] is False
        c.set_note(r1, "a note")
        c.set_run_name(r1, "the first")
        mine = [r for r in c.runs() if r["id"] == r1][0]
        assert mine["note"] == "a note" and mine["name"] == "the first"
        assert c.set_annotations(r1, [{"view": "Spectrum", "x": 1000.0, "y": -40.0, "text": "here"}])["annotations"][0]["text"] == "here"
        png = c.export_png(run_id=r1, theme="light", stamp=True)
        assert Path(png["path"]).exists() and c.reveal(png["path"])["revealed"] and no_finder == [str(Path(png["path"]).resolve())]
        assert c.download(png["path"])[:4] == b"\x89PNG"
        c.delete_run(rn)
        assert [r["id"] for r in c.trash()] == [rn]
        c.restore_run(rn)
        c.delete_run(rn)
        c.empty_trash()
        assert rn not in [r["id"] for r in c.runs()]
        arch = str(tmp_path / "some.qa403runs.zip")
        c.export_runs([r1, r2], arch)
        assert len(c.runs_in(arch)["runs"]) == 2
        n0 = len(c.runs())
        c.import_runs(arch, [r1])
        assert len(c.runs()) == n0 + 1
        rep = c.report("both", run_ids=[r1, r2], sections={"combined": True})
        assert any(f.endswith(".pdf") for f in rep["files"]) and c.download(rep["files"][-1])
        assert c.log() and c.log(everything=True) and Path(c.diagnostics_bundle()["path"]).exists()
        # -- saved setups, templates, the setup as a file, limits -----------------------------------------------------------------
        c.save_preset("thd", "kept")
        assert c.presets()["thd"][0]["name"] == "kept" and c.presets("thd")[0]["name"] == "kept"
        c.apply_preset("thd", "kept")
        c.delete_preset("thd", "kept")
        assert c.presets("thd") == []
        setup = c.setup()
        assert setup["format"] == "qa403-setup" and "applied" in c.apply_setup(setup=setup)
        c.export_setup(str(tmp_path / "walk.qa403setup.json"))
        assert "applied" in c.apply_setup(path=str(tmp_path / "walk.qa403setup.json"))
        c.save_template("walked")
        assert [t["name"] for t in c.templates()] == ["walked"]
        c.delete_template("walked")
        c.set(limits={"thd": -60.0})
        assert c.results("thd")["verdict"]["pass"] is True
        c.set_limit_rules([{"meas": "thd", "reading": "Level", "max": -20.0}])
        kept = c.limits()["rules"][0]
        c.edit_limit_rule(dict(kept, max=-19.0), index=0, was=kept)
        c.set_limit_curve("fr", points=[[20, -3, 3], [20000, -3, 3]], name="three dB")
        lim = c.limits()
        assert lim["rules"] and lim["curves"]["fr"]["name"] == "three dB"
        c.delete_limit_curve("fr")
        c.set_limit_rules([])
        c.clear_alerts()
        # -- curves and references ------------------------------------------------------------------------------------------------
        c.set_weighting(points=[[20, -3.0], [20000, -3.0]], name="three down")
        c.set_weighting(points=None)
        c.store_fr_calibration(rf)
        assert c.fr_correction()["cal"]
        c.clear_fr_calibration()
        c.set_fr_curve(points=[[20, 1.0], [20000, 1.0]], name="one up")
        assert c.fr_correction()["curve"]["name"] == "one up"
        c.set_fr_curve(points=None)
        assert c.set_generator_reference(dbv=-6.0) is not None and c.set_generator_reference(run_id=r1) is not None
        ref = c.import_ltspice(text="Freq.\tV(out)\n1.0e+002\t(0.0e+000dB,0.0e+000°)\n1.0e+003\t(-1.0e+000dB,-1.0e+001°)\n1.0e+004\t(-3.0e+000dB,-4.5e+001°)\n", name="a filter")
        assert c.reference(ref["id"])["traces"] and c.show_reference(ref["id"], False) is not None
        c.delete_reference(ref["id"])
        c.set_speaker(points=[[20, 8.0, 0.0], [1000, 9.0, 10.0], [20000, 16.0, 40.0]], name="a box")
        assert c.speaker()["speaker"]["name"] == "a box"
        c.delete_speaker()
        c.set_parts(loads=[{"name": "big", "ohms": 8, "watts": 100}], dividers=[])
        assert c.parts()["loads"][0]["ohms"] == 8
        c.set_parts(loads=[], dividers=[])
        # -- recipes and the analyzer's baseline ----------------------------------------------------------------------------------
        assert any(r["id"] == "quick" for r in c.recipes())
        assert c.recipe("quick")["steps"]
        own = c.save_recipe({"name": "Mine", "steps": [{"meas": "noise"}]})
        own = c.save_recipe({"name": "Mine too", "steps": [{"meas": "noise"}, {"meas": "thd"}]}, own["id"])
        copy = c.copy_recipe("quick", name="Quick, mine")
        c.delete_recipe(copy["id"])
        assert c.recipe_folder() == {"folder": None, "unreadable": []} and c.recipe("quick", raw=True)["format"] == "timbrescope-recipe"
        c.save_preset("noise", "For a step", {"fft": 8192})
        assert c.load_step_preset({"meas": "noise", "settings": {}}, "For a step")["step"]["settings"] == {"noise": {"fft": 8192}}
        chk = c.check_recipe({"name": "Mine, checked", "steps": [{"meas": "noise"}]}, original="quick")
        assert chk["ok"] and chk["id"] == "mine-checked" and chk["changes"]["fromOriginal"] is not None
        out = c.export_recipe("quick", str(tmp_path / "quick-out"))                 # a recipe file of its own, to post
        assert out["path"].endswith("quick-out.json") and out["bytes"] > 0
        assert c.import_recipe(out["path"], save=False)["clash"]["builtin"] is True  # its name is a built-in one's
        got = c.import_recipe(out["path"], if_exists="rename")
        assert got["kind"] == "user" and got["from"] == "Quick check"
        c.delete_recipe(got["id"])
        kept = c.set_recipe_levels("line-solid", {"level": "0.5v"})                # the level its card keeps in the project
        assert kept["levels"] == {"level": "0.5v"} and c.recipe_levels("line-solid")["levelText"] == {"level": "0.5 V"}
        assert c.state()["recipeLevels"] == {"line-solid": {"level": "0.5v"}} and c.set_recipe_levels("line-solid", {})["levels"] == {}
        c.confirm_hookup(key=c.hookup()["key"], by=BY)
        done = c.run_recipe(own["id"], wait=True)
        assert done["state"] == "done" and c.recipe_runs()
        # (0.52.0) a step's tick, the step that uses its result turned off with it; Abort this step and Skip the rest
        # answer only for a step running
        assert c.set_recipe_steps("phono-solid", [0])["added"] == [1] and c.recipe_steps("phono-solid")["off"] == [0, 1]
        assert c.set_recipe_steps("phono-solid", [])["off"] == []
        for ask in (c.abort_step, c.skip_rest):
            with pytest.raises(ClientError) as e:
                ask(done["id"], 0)
            assert e.value.code == "not_running"
        c.delete_recipe(own["id"])
        c.confirm_hookup(key=c.hookup()["key"], by=BY)
        check = c.run_recipe("analyzer", wait=True, timeout=300)                    # Check the analyzer: passing it keeps the baseline
        assert check["state"] == "done", check.get("error")
        assert c.baseline()["baseline"] and c.state()["baseline"]
        c.forget_baseline()
        assert c.baseline()["baseline"] is None
        with pytest.raises(ClientError) as e:                                        # the relock: a real clock only
            c.measure_relock(by="the test")
        assert e.value.status == 409 and e.value.code == "demo"
        pm = c.measure_path("pad", by="the test")                                    # the path measured: a bare loopback is a 0 dB pad
        assert pm["what"] == "pad" and abs(pm["applied"]["pad"]) < 0.1 and c.settings()["path"]["pad"] == pm["applied"]["pad"]
        # -- live mode ------------------------------------------------------------------------------------------------------------
        c.confirm_hookup(key=c.hookup()["key"], by=BY)
        c.live_start("thd")
        seen = None
        for _ in range(200):
            seen = c.live_latest()
            if seen:
                break
            time.sleep(0.02)
        assert seen and c.live_peak_reset() is not None
        assert c.live_record(seconds=0.5) is not None
        c.live_record_stop()
        kept = c.live_keep()
        c.live_stop()
        assert kept["id"] in [r["id"] for r in c.runs()]
        c.live_start("thd")
        assert c.outputs_off() is not None and c.state()["live"] is None            # the one stop for everything
        got = c.capture(0.5, range=6, wait=True)                                      # the inputs recorded in one piece
        assert got["done"] and got["seconds"] == 0.5 and got["lost"] == []
        with pytest.raises(ClientError) as e:
            c.capture_stop()
        assert e.value.code == "not_recording"
        # -- the DAC: a digital source (12.6) -----------------------------------------------------------------------------------
        devs = c.audio_devices()
        assert [d["id"] for d in devs["devices"]] == ["sim-sharp-filter", "sim-slow-filter", "sim-dsd"] and devs["demo"]
        sig = c.dac_signal({"kind": "sine", "rate": 48000, "bits": 24, "level": -1.0})
        assert abs(sig["figures"]["db"]["rmsDbfs"] + 1.0) < 0.001 and sig["asSent"]["thdnDb"] < -130 and sig["digest"]
        assert c.characterisation()["figures"] is None                               # nothing kept yet for this unit
        assert c.characterise_prepare()["sheet"]["levels"]                           # the sheet, the outputs silenced first
        mode, rate = c.settings()["path"]["mode"], c.settings()["analyzer"]["rate"]
        c.set(path={"mode": "Unbalanced"})                                          # the steps cable the inputs unbalanced
        c.confirm_hookup(key=c.hookup()["key"], by=BY)
        ctl.qa.settle_s = 0.0
        ch = c.characterise(by=BY, steps=["shorted"], confirm=char_confirm(c))
        assert ch["kind"] == "characterise"
        ch = c.wait(ch["id"], 60)
        assert ch["state"] == "waiting" and ch["prompt"]["step"] == "shorted"
        c.continue_job(ch["id"], by=BY)
        assert c.wait(ch["id"], 120)["state"] == "done"
        assert "shorted" in c.characterisation()["figures"]["stepsRun"]
        from app import check384 as CK                                               # the 384 kHz check, short records
        monkeypatch.setattr(CK, "QUIET_RECORD_S", 0.35)
        monkeypatch.setattr(CK, "STREAM_S", 1.0)
        monkeypatch.setattr(CK, "RANGES", (0, 42))
        assert c.check384()["case"] == "notChecked"
        ck = c.run_check384("quiet", by=BY)
        assert ck["kind"] == "check384" and c.wait(ck["id"], 60)["state"] == "waiting"
        c.continue_job(ck["id"], by=BY)
        assert c.wait(ck["id"], 120)["state"] == "done" and c.check384()["case"] == "partMissing"
        assert c.check384_csv().startswith("part,figure")
        assert c.check384_export(str(tmp_path / "check"))["bytes"] > 0 and (tmp_path / "check.csv").exists()
        c.set(path={"mode": mode}, dac={"source": "Audio device", "device": "sim-slow-filter",
                                        "checks": "Rate, level and continuity", "acquisitionS": 0.25})
        assert c.hookup()["key"].startswith("dac|Audio device|sim-slow-filter|")
        c.confirm_hookup(key=c.hookup()["key"], by=BY)
        plans = DS.plans                                                             # the DAC check, short: one level and full scale
        monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None: [p for p in plans(meas, s, l1_dbfs=l1_dbfs)
                                                                        if meas != "dac" or p.name in ("t20", "ladder:0")])
        chk = c.dac_check(show=False, wait=True, timeout=120)
        assert chk["state"] == "done", chk.get("error")
        dac = c.dac()
        assert dac["open"] and dac["checks"] and all(x["word"] in ("confirmed", "not shown", "cannot tell", "failed") for x in dac["checks"])
        assert abs(dac["l2V"] - 2.0) < 0.02 and abs(dac["ppm"] + 47.1) < 0.5 and dac["runId"] == chk["runIds"][0]
        rel = c.dac_release()
        assert rel["released"] and rel["restored"] and not c.dac()["open"]
        dis = c.dac_dismiss("a-dac-never-attached")                                  # no record kept for it: nothing to dismiss
        assert dis["dismissed"] == [] and dis["dac"]["restorePending"] == []
        c.set(dac={"source": "Test files"})
        tf = c.dac_testfiles(str(tmp_path / "dac files"), ["noise"])
        assert (tmp_path / "dac files" / "manifest.json").is_file() and [f["number"] for f in tf["files"]] == list(range(1, len(tf["files"]) + 1))
        c.set(dac={"source": "Analyzer outputs"}, analyzer={"rate": rate})          # back as the walk had it
        assert c.settings()["analyzer"]["rate"] == rate
        # -- a job that waits for the bench (the load swap of an output impedance) ------------------------------------------------
        c.edit_project(dut="device", device="an amplifier", load=8)
        c.confirm_hookup(key=c.hookup()["key"], by=BY)
        job = c.run("zout")
        waiting = c.wait(job["id"], 60)
        assert waiting["state"] == "waiting" and waiting["prompt"]["text"]
        c.continue_job(job["id"], by=BY)
        assert c.wait(job["id"], 60)["state"] == "done"
        # -- the project as a whole -----------------------------------------------------------------------------------------------
        zipped = str(tmp_path / "walk.zip")
        c.export_project(zipped)
        copy = c.save_project_as("Route walk, a copy", include_runs=False)
        assert c.project()["name"] == "Route walk, a copy" and c.runs() == []
        assert c.delete_project("Route walk, a copy") is not None and c.project() is None
        back = c.import_project(zipped, folder=str(tmp_path / "brought in"))
        assert c.project()["name"] == "Route walk" and len(c.runs()) > 5 and back is not None
        c.close_project()
        c.open_project(proj["path"])
        assert c.project()["path"] == proj["path"]
        c.forget_recent(proj["path"])
        gone = c.new_project("To be deleted")["path"]
        c.open_project(proj["path"])
        assert c.delete_projects({gone: "To be deleted"}) == {"deleted": [gone], "failed": []}
        c.forget_recent(proj["path"])
        assert proj["path"] not in [r["path"] for r in c.projects()["recent"]]
        # -- the window's own corner, and the end ---------------------------------------------------------------------------------
        assert c.selftest()["selftest"] is None
        report = {"mode": "smoke", "ok": True, "steps": ["walk"], "done": True}                # the window's fields: any other is refused (W-19)
        assert c.selftest_report(report) == {"received": True}
        assert c.selftest()["selftest"] == report                                            # the wrapper sends every field as given
        with pytest.raises(Exception, match="not_a_self_test"):                               # (the self-test's own hook: refused here)
            c.request("POST", "/api/v1/selftest/reads", {"hold": True})
        assert c.quit_ask() == {"ask": False, "question": None, "asked": None} and c.quit_answer("keep") == {"quitting": False}
        answered = threading.Event()
        threading.Thread(target=lambda: (time.sleep(0.2), c.request("POST", "/api/v1/window", {"done": c.state()["windowAsk"]["n"], "ok": True}), answered.set()), daemon=True).start()
        assert c.window("guide", timeout=5)["done"] is True and answered.wait(5)
        assert c.window_front() == {"window": False, "front": False}                       # no window to bring forward here
        assert c.uninstall_info() == {"installed": False, "refused": {"code": "not_installed", "say": "Only the installed app can be uninstalled. This Timbrescope runs from a checkout."},
                                      "appStays": None, "projectsFolder": ctl.store.root.name}
        with pytest.raises(Exception, match="not_installed"):                                # (a checkout is never uninstalled)
            c.uninstall("Timbrescope")
        assert c.disconnect()["connected"] is False
        assert c.quit()["quitting"] is True
        # -- every route was called ---------------------------------------------------------------------------------------------------
        missed = [(m, pat) for m, pat, _, _ in ROUTES if not any(mm == m and re.fullmatch(pat, p.split("?")[0]) for mm, p in called)]
        assert missed == []
    finally:
        ctl.shutdown()
        srv.stop()
