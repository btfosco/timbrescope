"""The spectrum on a linear frequency axis: its columns evenly spaced in hertz, the readings untouched."""
import numpy as np

from app import engine as E
from app import plots
from app.controller import Controller
from app.store import Store


def test_columns_evenly_spaced_in_hertz():
    f = np.arange(0, 24001.0, 1.0)
    db = np.full(len(f), -120.0)
    db[1000], db[2000], db[3000] = 0.0, -60.0, -70.0
    mx, mn, _ = E.columns(f, db, 24000.0, cols=240, fmin=0.0, linear=True)
    peaks = [i for i, v in enumerate(mx) if v > -1000]
    assert peaks == [10, 20, 30]                                       # 100 Hz a column: harmonics at even spacing
    lmx, _, _ = E.columns(f, db, 24000.0, cols=240, fmin=10.0)
    lp = [i for i, v in enumerate(lmx) if v > -1000]
    assert lp[1] - lp[0] > lp[2] - lp[1]                               # on the log scale the spacing closes up


def test_the_axis_is_a_way_of_looking_and_the_run_is_worked_out_again_for_it(tmp_path):
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    c.new_project("Linear")
    c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "none"}, "thd": {"fft": 16384, "xtalk": "Off"}})
    c.connect()
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
    assert c.wait_job(c.run("thd")["id"], 60)["state"] == "done"
    r0 = c.results("thd")["results"]
    assert r0["graph"]["spectrum"]["lin"] is False
    c.patch_settings({"thd": {"fscale": "Linear"}})
    r1 = c.results("thd")["results"]
    sp = r1["graph"]["spectrum"]
    assert sp["lin"] is True and r1["channels"]["L"]["thdn"] == r0["channels"]["L"]["thdn"] and c.undo_info()["depth"] == 1   # (only the first patch was a step)
    top = int(np.argmax(sp["Lmx"]))
    assert abs((sp["fmin"] + (sp["fmax"] - sp["fmin"]) * (top + 0.5) / sp["cols"]) - 1000.0) < 2 * (sp["fmax"] - sp["fmin"]) / sp["cols"]
    z = c.spectrum_zoom("thd", 900.0, 1100.0)["spectrum"] if isinstance(c.spectrum_zoom("thd", 900.0, 1100.0), dict) and "spectrum" in c.spectrum_zoom("thd", 900.0, 1100.0) else c.spectrum_zoom("thd", 900.0, 1100.0)
    assert z.get("lin") is True and z["fmin"] == 900.0 and z["fmax"] == 1100.0
    png = plots.render_png("thd", r1, c.get_settings(), view="spectrum", width=800, height=360)
    assert png[:4] == b"\x89PNG"
    c.patch_settings({"thd": {"fscale": "Log"}})
    assert c.results("thd")["results"]["graph"]["spectrum"]["lin"] is False
