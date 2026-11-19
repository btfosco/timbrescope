"""A sweep's points while its job runs: each step handed on as it is measured (qa403.sweep on_step, engine.Ctx.point),
kept with the job, counted in its progress and read over the API a part at a time. The window draws them in place of
the last run until the result arrives; a script can do the same."""
import time

import pytest

from app import engine as E
from app import settings as ST
from app.client import Client
from app.controller import ApiError, Controller
from app.server import AppServer
from app.store import Store
from qa403 import sweep as SW
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer

QUICK = {"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "level": -6.0, "range": 6}, "noise": {"fft": 8192, "range": 0},
         "tvf": {"pts": "1", "fft": 8192, "level": -10.0, "settle": None}, "tvl": {"from": -30, "to": -10, "step": 5, "fft": 8192},
         "xtalk": {"pts": "1", "fft": 8192}, "trend": {"duration": 3}, "maxout": {"fft": 8192}}


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    c.new_project("Points")
    c.patch_settings(QUICK)
    c.connect()
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
    yield c
    c.shutdown()


def watch(c, job):
    """See a job through, noting the counts its progress showed on the way: (the job at its end, the counts seen)."""
    seen = []
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        j = c.job_info(job["id"])
        seen.append((j["progress"]["series"], j["progress"]["points"]))
        if j["state"] not in ("running", "waiting"):
            return j, seen
        time.sleep(0.005)
    raise AssertionError("the job never ended")


def test_the_driver_hands_on_each_step_as_it_is_measured():
    qa = QA403(FakeAnalyzer())
    qa.connect()
    qa.arm(0.0)
    got = []
    res = SW.frequency_sweep(qa, [100.0, 1000.0, 10000.0], -10.0, n=8192, channels="LR", on_step=lambda st: got.append((st.freq_hz, len(got))))
    qa.close()
    assert [g[1] for g in got] == [0, 1, 2] and [g[0] for g in got] == [st.freq_hz for st in res.steps]


def test_a_sweeps_points_grow_while_it_runs_and_agree_with_its_result(ctl):
    j, seen = watch(ctl, ctl.run("tvf"))
    assert j["state"] == "done"
    counts = [n for _, n in seen]
    assert counts == sorted(counts) and len(set(counts)) >= 3, counts          # it grew while the job ran, never shrank
    p = ctl.job_points(j["id"])
    steps = ctl.results("tvf")["results"]["steps"]
    assert p["measurement"] == "tvf" and p["xUnit"] == "Hz" and p["count"] == len(p["points"]) == len(steps) == j["progress"]["points"]
    assert set(p["readings"]) == set(E.POINT_READINGS) and p["readings"]["thdn"] == {"label": "THD+N", "unit": "dB"}
    for pt, st in zip(p["points"], steps):
        assert pt["trace"] == "" and abs(pt["x"] - st["f"]) < 1e-3
        for c in "LR":
            assert list(pt[c]) == ["thdn", "thd", "gain", "phase", "level"]                # the sweep's own reading first
            assert abs(pt[c]["gain"] - st[c]["gain"]) < 0.01
            # a step too few FFT bins up reads THD+N as a dash (20 Hz on 8k), in the points as in the result
            assert (pt[c]["thdn"] is None) == (st[c]["thdn"] is None) and (st[c]["thdn"] is None or abs(pt[c]["thdn"] - st[c]["thdn"]) < 1.0)
    # a part at a time: what is new since the count held; the wrong series starts again from nothing
    rest = ctl.job_points(j["id"], after=4, series=p["series"])
    assert rest["after"] == 4 and rest["points"] == p["points"][4:]
    assert ctl.job_points(j["id"], after=4, series=p["series"] + 1)["after"] == 0
    assert ctl.job_points(j["id"], after=10 ** 6)["points"] == []
    with pytest.raises(ApiError) as e:
        ctl.job_points("j9999")
    assert e.value.code == "no_such_job"


def test_every_measurement_made_of_steps_feeds_its_points(ctl):
    ctl.patch_settings({"fr": {"method": "Stepped"}, "imd": {"mode": "Sweep"}})
    want = {"tvl": ("dBV", "thdn", [""]), "fr": ("Hz", "gain", [""]), "xtalk": ("Hz", "xtalk", ["L→R", "R→L"]), "imd": ("dBV", "imd", [""]),
            "maxout": ("dBV", "thdn", ["1000 Hz"]), "trend": ("s", "level", [""])}
    for m, (unit, first, traces) in want.items():
        j, seen = watch(ctl, ctl.run(m))
        assert j["state"] == "done", (m, j["error"])
        p = ctl.job_points(j["id"])
        assert p["measurement"] == m and p["xUnit"] == unit and p["count"] >= 2 and len({n for _, n in seen}) >= 2, (m, p["count"], seen[-1])
        assert sorted({pt["trace"] for pt in p["points"]}) == sorted(traces), m
        chan = next(c for c in "LR" if c in p["points"][0])
        assert list(p["points"][0][chan])[0] == first and set(p["points"][0][chan]) <= set(E.POINT_READINGS), m
    # the log sweep is one recording: nothing to show until it is over
    ctl.patch_settings({"fr": {"method": "Chirp"}})
    j, _ = watch(ctl, ctl.run("fr"))
    assert ctl.job_points(j["id"])["count"] == 0 and j["progress"]["points"] == 0


def test_each_measurement_pass_and_nested_value_is_a_curve_of_its_own(ctl):
    j, seen = watch(ctl, ctl.run_sequence(["tvf", "tvl"]))
    assert j["state"] == "done"
    series = sorted({s for s, _ in seen})
    assert series[-1] == 2 and ctl.job_points(j["id"])["measurement"] == "tvl"               # the points are the last curve's
    by = {s: max(n for s2, n in seen if s2 == s) for s in series}
    assert by[2] == len(ctl.results("tvl")["results"]["steps"])
    ctl.patch_settings({"tvf": {"nest": "-20, -10"}})                                           # the same sweep at two levels
    j, seen = watch(ctl, ctl.run("tvf"))
    assert j["state"] == "done" and len(j["runIds"]) == 2 and sorted({s for s, _ in seen})[-1] == 2
    ctl.patch_settings({"tvf": {"nest": ""}})
    rep = ctl.repeat("tvf")
    deadline = time.monotonic() + 60
    while ctl.job_info(rep["id"])["cycle"] < 2 and time.monotonic() < deadline:
        time.sleep(0.01)
    ctl.cancel_job(rep["id"])
    assert ctl.wait_job(rep["id"], 30)["progress"]["series"] >= 3                              # a curve a pass


def test_the_points_over_http(tmp_path):
    ctl = Controller(Store(tmp_path / "data"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    c = Client(api_file=tmp_path / "api.json")
    try:
        c.connect()
        c.new_project("Over HTTP")
        c.set(**QUICK)
        c.confirm_hookup(key=c.hookup()["key"], by="the test")
        job = c.run("tvf")
        got, series = [], None
        while True:
            st = c.job(job["id"])
            r = c.job_points(job["id"], after=len(got), series=series)
            got, series = got[:r["after"]] + r["points"], r["series"]
            if st["state"] != "running":
                break
        r = c.job_points(job["id"], after=len(got), series=series)
        got = got[:r["after"]] + r["points"]
        assert st["state"] == "done" and len(got) == r["count"] == len(c.results("tvf")["results"]["steps"])
        assert [p["x"] for p in got] == sorted(p["x"] for p in got)
    finally:
        srv.stop()
        ctl.shutdown()
