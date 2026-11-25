"""A saved run analysed again (run_results, what an overlay and the CSV "now" show) is graded against one set of
limits: the measurement's own and the limits on readings as they stood together when it was asked, never the one
from before a change of setup and the other from after it (the program's own way).

A demo Controller over the simulated analyzer, with a Store in the test's own temporary folder."""
from app import engine as E
from app.controller import Controller
from app.store import Store


def test_a_change_of_limits_during_analysis_does_not_mix_two_sets(tmp_path, monkeypatch):
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    try:
        c.new_project("Limits")
        c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "none"}, "thd": {"fft": 16384, "xtalk": "Off"}})
        c.connect()
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
        j = c.wait_job(c.run("thd")["id"], 120)
        assert j["state"] == "done", j
        rid = j["runIds"][-1]
        # set A: its own limit passes (THD+N at most -50 dB), its limit on Gain fails (a loopback has no 6 dB of gain)
        c.patch_settings({"limits": {"on": True, "thd": -50.0}})
        c.set_limit_rules([{"meas": "thd", "reading": "Gain", "min": 6.0}])
        assert c.run_results(rid)["verdict"]["pass"] is False
        real = E.ANALYSE["thd"]

        def analyse_then_switch(raw, s):
            out = real(raw, s)
            # set B, put in place while the run is analysed: its own limit fails, its limit on Gain passes
            c.patch_settings({"limits": {"thd": -200.0}})
            c.set_limit_rules([{"meas": "thd", "reading": "Gain", "min": -0.1, "max": 0.1}])
            return out
        monkeypatch.setitem(E.ANALYSE, "thd", analyse_then_switch)
        v = c.run_results(rid)["verdict"]
        monkeypatch.setitem(E.ANALYSE, "thd", real)
        assert v["pass"] is False                       # graded against set A whole
        assert v["more"][0]["state"] == "fail"
        assert c.run_results(rid)["verdict"]["pass"] is False      # and against set B whole after it
    finally:
        c.shutdown()
