"""The analyzer's characterisation started, guided, finished and shown (the owner, 25 November): its standing per
wiring for the unit connected (never by serial), the one sheet of what to measure with its own hookup, a run that needs
no project of the person's own, the parts ordered to rewire as little as possible (shorted, loopback with the baseline,
the swap, the battery), each part kept when finished, and an ending that says what was kept with a readout.

Demo mode only: a Controller over the simulated analyzer (unpaced); nothing is played to the computer's audio devices,
and the store and config folders are the test's own."""
import json
import time

import pytest

import dac.native as N
from app import characterise as CH
from app.controller import ApiError, Controller
from app.store import Store
from dac import capture as C
from conftest import quick_settle


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _wait(c, jid, states, timeout=180.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(jid)
        if j["state"] in states:
            return j
        time.sleep(0.01)
    raise AssertionError(f"job {jid} never reached {states}: {c.job_info(jid)}")


@pytest.fixture
def ctl(tmp_path):
    """No project open: the characterisation belongs to the analyzer, not to a project."""
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    quick_settle(c)
    c.connect()
    c.qa.settle_s = 0.0
    yield c
    c.shutdown()


def _through(c, job, choose=None, stop_at=None):
    """Answer every prompt (choose: {step: choice id}); stop_at: cancel at that step's prompt. (job, steps asked)."""
    asked = []
    while True:
        j = _wait(c, job["id"], ("waiting", "done", "failed", "cancelled"))
        if j["state"] != "waiting":
            return j, asked
        p = j["prompt"]
        asked.append(p["step"])
        if p["step"] == stop_at:
            c.cancel_job(job["id"])
            return _wait(c, job["id"], ("done", "failed", "cancelled")), asked
        kw = {"choice": (choose or {}).get(p["step"], "skip")} if p.get("needs") == "choice" else {}
        c.continue_job(job["id"], by="test", prompt=p["n"], **kw)
        _wait(c, job["id"], ("running", "done", "failed", "cancelled"))


def _start(c, **kw):
    got = c.characterisation()
    hk = got["hookup"]
    return c.characterise(by="test", confirm={"key": hk["key"], "checks": [True] * len(hk["checks"])}, **kw)


def test_the_standing_per_wiring_names_the_unit_by_label_and_offers_the_sheet(ctl):
    got = ctl.characterisation()
    assert got["connected"] is True and got["unit"]["label"]
    serial = ctl.qa.info.serial if ctl.qa.info else ""
    assert not serial or serial not in json.dumps(got)
    st = {w["wiring"]: w for w in got["wirings"]}
    assert st["unbalanced"]["state"] == "none" and st["unbalanced"]["action"] == "characterise"
    # (since 0.51.0 balanced inputs are characterised too: not characterised yet, with what to do)
    assert st["balanced"]["state"] == "none" and st["balanced"]["action"] == "characterise"
    assert got["baseline"]["state"] == "none"
    sheet = {p["key"]: p for p in got["sheet"]["parts"]}
    # pre-ticked: what is missing, for each wiring (the window offers the one chosen on the card)
    assert sheet["baseline"]["ticked"] and sheet["unbalanced"]["ticked"]
    assert sheet["balanced"]["enabled"] is True and sheet["balanced"]["ticked"]
    assert sheet["balanced"]["beside"].startswith("Balanced: not characterised.")
    opts = {o["key"]: o for o in got["sheet"]["options"]}
    # the louder points follow from the level chosen on the sheet (0, +10 or +16.5 dBV), not from a project's ceiling
    assert set(opts) == {"polarity", "rate-wait", "check384"}          # (the 384 kHz check with nothing playing: 0.37.0)
    assert [x["dbv"] for x in got["sheet"]["levels"]] == [0.0, 10.0, 16.5]
    assert got["sheet"]["level"] is None and got["sheet"]["defaultLevel"] == 0.0      # none chosen for the person (0.54.0)
    assert got["hookup"]["key"].startswith("char|") and got["hookup"]["checks"]


def test_no_analyzer_connected_says_so(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    try:
        got = c.characterisation()
        assert got["connected"] is False and "No analyzer is connected" in got["words"] and got["wirings"] == []
    finally:
        c.shutdown()


def test_from_no_project_it_runs_in_order_keeps_each_part_and_ends_with_a_readout(ctl):
    assert ctl.session is None
    job = _start(ctl, steps=["shorted", "loopback", "swap", "polarity"], baseline="unbalanced")
    j, asked = _through(ctl, job)
    assert j["state"] == "done", j
    # every shorted reading first, then the loopback (the baseline in it), the swap, the battery last
    assert asked == ["shorted", "loopback", "swap", "polarity"], asked
    end = j["results"][0]
    assert end["measurement"] == "characterise"
    # (since 0.37.0: every rate in one run, a line each, "saved")
    assert end["ending"].startswith("Characterisation finished, ")
    for r in (48000, 96000, 192000):
        assert f"{r // 1000} kHz: saved for analogue measurements and for DAC measurements (unbalanced inputs)." in end["ending"]
    ro = end["readout"]
    assert ro["rates"] == [48000, 96000, 192000] and ro["noise"] and ro["ranges"]
    assert all(set(r["byRate"]) == {"48000", "96000", "192000"} for r in ro["noise"])
    assert ro["ranges"][0]["thd"]["L"] is not None
    # at the ceiling in force (0 dBV) the clip points are not played: a dash, and what a higher ceiling would add
    assert ro["channelDiff"] is not None and ro["notRead"]                       # the polarity was skipped, said
    assert ro["higherCeiling"]["needsDbv"] > 0.0                                  # what a higher ceiling would add
    got = ctl.characterisation()
    assert {w["wiring"]: w for w in got["wirings"]}["unbalanced"]["state"] in ("skipped", "current")
    assert got["readout"]["rates"] == [48000, 96000, 192000]
    assert {b["wiring"]: b for b in got["baselines"]}["unbalanced"]["state"] in ("current", "flagged")
    assert ctl.session is None                                                    # no project was made or asked for


def test_a_run_stopped_short_keeps_what_was_finished_and_says_so(ctl):
    job = _start(ctl, steps=["shorted", "loopback", "swap"])
    j, asked = _through(ctl, job, stop_at="swap")
    assert j["state"] == "cancelled" and asked == ["shorted", "loopback", "swap"]
    end = j["results"][0]
    assert end["ending"].startswith("The characterisation stopped before it finished")
    assert "saved" in end["ending"] and "not read: the swap" in end["ending"]
    fig = CH.kept(ctl.store, 48000, "unbalanced", unit=ctl.qa.info.serial if ctl.qa.info else "")
    assert fig and set(fig["stepsRun"]) == {"shorted", "loopback"}


def test_the_baseline_alone_asks_for_the_loopback_only(ctl):
    job = _start(ctl, steps=[], baseline="unbalanced")
    j, asked = _through(ctl, job)
    assert j["state"] == "done", j
    assert asked == ["baseline"]                              # its own prompt: the loopback's cabling, arming nothing
    assert {b["wiring"]: b for b in ctl.characterisation()["baselines"]}["unbalanced"]["state"] in ("current", "flagged")
    assert "for analogue measurements (unbalanced inputs)" in j["results"][0]["ending"]


def test_its_own_hookup_is_refused_when_changed_and_nothing_ticked_is_refused(ctl):
    with pytest.raises(ApiError) as e:
        ctl.characterise(by="test", steps=["shorted"], confirm={"key": "char|other", "checks": [True]})
    assert e.value.code == "hookup_changed"
    hk = ctl.characterisation()["hookup"]
    with pytest.raises(ApiError) as e:
        ctl.characterise(by="test", steps=["shorted"], confirm={"key": hk["key"], "checks": [True]})
    assert e.value.code == "hookup_incomplete"
    with pytest.raises(ApiError) as e:
        ctl.characterise(by="test", steps=[], confirm={"key": hk["key"], "checks": [True] * len(hk["checks"])})
    assert e.value.code == "nothing_ticked"
    with pytest.raises(ApiError) as e:
        ctl.characterise(by="test", steps=["shorted"], baseline="sideways",
                         confirm={"key": hk["key"], "checks": [True] * len(hk["checks"])})
    assert e.value.code == "bad_request"


def test_in_a_dac_project_its_own_hookup_lets_it_run_without_changing_the_project(ctl):
    ctl.new_project("A DAC")
    ctl.patch_settings({"dac": {"source": "Test files"}, "path": {"mode": "Balanced"}})
    before = json.dumps(ctl.get_settings()["dac"]) + json.dumps(ctl.get_settings()["path"])
    job = _start(ctl, steps=["shorted"])
    j, _ = _through(ctl, job)
    assert j["state"] == "done", j
    assert json.dumps(ctl.get_settings()["dac"]) + json.dumps(ctl.get_settings()["path"]) == before


def _far():
    return {str(n): -300.0 for n in CH.HARMONICS}


def _fig(**over):
    # every input range at every rate on both channels: "current" needs real coverage
    f = {"noiseDbv": {f"{rng}|{r}": {"L": -116.0, "R": -116.5} for rng in C.RANGES_DBV for r in CH.CHAR_RATES},
         # H2 to H20 (the last ones far under: -300 dB adds nothing to a power sum)
         "harmonics": {"0|0.5": {"L": dict(_far(), **{"2": -100.0, "3": -100.0}), "R": dict(_far(), **{"2": -110.0})},
                       "0|8": {"L": dict(_far(), **{"2": -120.0}), "R": dict(_far(), **{"2": -120.0})}},
         "clipDbv": {"0": 0.55}, "clipByInputDbv": {"0": {"L": 0.55, "R": 0.57}}, "rangeStepsDb": {"0|6": 0.01},
         "rangeStepRepeatDb": {}, "mainsDbv": {"0|48000": {}},
         # both swap phases, and each part's firmware known: what "current" needs
         "channelDiff": {"levelDb": 0.002, "phaseDeg": {"997": 0.1, "20000": 0.3}},
         "parts": {k: {"made": "2026-11-25T14:03:00Z", "firmware": 60, "ceilingDbv": 16.5, "notes": [], "above": []}
                   for k in ("shorted", "loopback", "swap")},
         "stepsRun": ["shorted", "loopback", "swap"], "made": "2026-11-25T14:03:00Z", "polarityKnown": True,
         "polarity": {"L": "non-inverting", "R": "non-inverting"}, "aboveCeiling": [], "ceilingDbv": 16.5,
         "notes": [], "wiring": "unbalanced"}
    f.update(over)
    return f


def test_the_standing_reads_out_of_date_skipped_and_current_from_the_figures_themselves():
    assert CH.standing(_fig(), "unbalanced")["state"] == "current"
    old = _fig()
    del old["clipByInputDbv"]                                         # kept by a version that read less
    st = CH.standing(old, "unbalanced")
    assert st["state"] == "outOfDate" and "before this version read" in st["words"] and st["action"] == "again"
    st = CH.standing(_fig(noiseDbv={"0|48000": {"L": -116.0, "R": -116.0}}), "unbalanced")
    assert st["state"] == "outOfDate" and "96 and 192 kHz" in st["words"]
    st = CH.standing(_fig(aboveCeiling=[{"step": "clip", "what": "+6 dBV", "toneDbv": 6.6}], ceilingDbv=0.0,
                          polarityKnown=False, rate=48000), "unbalanced")
    assert st["state"] == "skipped" and st["action"] == "view"
    assert st["short"] == "Not measured: levels above 0 dBV, and channel polarity. In Characterise, choose a louder level and tick Polarity to measure them."
    # the loopback's figures are held at the rate the record was made at; only its noise covers the others
    assert "characterised 25 Nov 2026, at 48 kHz (its noise at 48, 96 and 192 kHz)" in st["words"]


def test_the_readout_is_a_table_of_figures_per_range_and_channel():
    ro = CH.readout(_fig(aboveCeiling=[{"step": "clip", "what": "+6 dBV", "toneDbv": 6.62}], ceilingDbv=0.0))
    r0 = ro["ranges"][0]
    # THD from the harmonics read nearest the range's top (0.5 dB under), a power sum: two at -100 dB is -96.99 dB
    assert r0["thdUnderDb"] == 0.5 and r0["thd"]["L"] == pytest.approx(-96.9897, abs=1e-3)
    assert r0["thd"]["R"] == pytest.approx(-110.0) and r0["clip"] == {"L": 0.55, "R": 0.57}
    assert r0["stepDb"] == 0.01 and r0["stepTo"] == 6
    assert ro["noise"][0]["byRate"]["96000"] == {"L": -116.0, "R": -116.5}
    assert ro["higherCeiling"] == {"points": 1, "needsDbv": 6.7, "inForceDbv": 0.0, "what": ["clip"]}
    assert CH.readout(None) is None
