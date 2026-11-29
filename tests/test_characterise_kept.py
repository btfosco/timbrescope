"""What the characterisation keeps, fix round 1: each part kept when it is finished (not when the job ends); a part run
again over an earlier record replaces only itself, every other part keeping its own date, firmware, level and notes;
nothing missing made to look present, nothing old made to look new; "current" only with real coverage; a relock timed
alone is not a baseline; the readout's attributions (the swap's sense, a shared legacy clip point).

Demo mode only: a Controller over the simulated analyzer (unpaced), or app.characterise's functions on records made
here; nothing is played to the computer's audio devices."""
import copy
import time

import pytest

import dac.native as N
from app import baseline as BL
from app import characterise as CH
from app.controller import Controller
from app.store import Store
from dac import capture as C


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _wait(c, jid, states, timeout=120.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(jid)
        if j["state"] in states:
            return j
        time.sleep(0.01)
    raise AssertionError(f"job {jid} never reached {states}: {c.job_info(jid)}")


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    c.qa.settle_s = 0.0
    yield c
    c.shutdown()


def _confirm(c, level=0.0):
    hk = next(x for x in c.characterisation()["sheet"]["levels"] if x["dbv"] == level)["hookup"]
    return {"key": hk["key"], "checks": [True] * len(hk["checks"])}


def _full(**over):
    """A complete record as a run at +16.5 dBV made it on 1 Nov 2026, with firmware 60."""
    noise = {f"{r}|{rate}": {"L": -110.0, "R": -110.0} for r in C.RANGES_DBV for rate in CH.CHAR_RATES}
    harm = {f"{r}|2": {c: {str(h): -150.0 for h in CH.HARMONICS} for c in "LR"} for r in (0, 6, 12, 18)}
    made = "2026-11-01T10:00:00Z"
    fig = {"noiseDbv": noise, "mainsDbv": {k: {} for k in noise}, "harmonics": harm, "clipDbv": {"0": 0.55},
           "clipByInputDbv": {"0": {"L": 0.55, "R": 0.56}}, "rangeStepsDb": {"0|6": 0.01}, "rangeStepRepeatDb": {},
           "channelDiff": {"levelDb": 0.01, "phaseDeg": {"997": 0.1}}, "polarityKnown": True,
           "polarity": {"L": "non-inverting", "R": "non-inverting"}, "made": made, "ceilingDbv": 16.5,
           "aboveCeiling": [], "rate": 48000, "wiring": "unbalanced",
           "stepsRun": ["shorted", "loopback", "swap", "polarity"], "ratesRead": list(CH.CHAR_RATES), "missingRates": [],
           "notes": ["a loopback note"],
           "parts": {k: {"made": made, "firmware": 60, "ceilingDbv": 16.5 if k in ("loopback", "swap") else None,
                         "notes": ["a loopback note"] if k == "loopback" else [], "above": []}
                     for k in ("shorted", "loopback", "swap", "polarity")}}
    fig.update(over)
    return fig


# ---- K1: each part kept when it is finished -------------------------------------------------------------------------

def test_the_parts_finished_are_kept_while_the_job_still_waits(ctl):
    job = ctl.characterise(by="test", steps=["shorted", "loopback", "swap"], confirm=_confirm(ctl))
    while True:
        j = _wait(ctl, job["id"], ("waiting", "done", "failed"))
        assert j["state"] == "waiting", j
        if j["prompt"]["step"] == "swap":
            break
        ctl.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
        _wait(ctl, job["id"], ("running",))
    fig = CH.kept(ctl.store, 48000, "unbalanced", unit=ctl.qa.info.serial)      # read while it waits at the swap
    assert fig and set(fig["stepsRun"]) == {"shorted", "loopback"} and set(fig["parts"]) == {"shorted", "loopback"}
    assert all(fig["parts"][k]["made"] and fig["parts"][k]["seconds"] is not None for k in ("shorted", "loopback"))
    ctl.cancel_job(job["id"])
    _wait(ctl, job["id"], ("cancelled",))


# ---- K2: merging and standing ---------------------------------------------------------------------------------------

def test_a_part_run_again_replaces_only_itself_and_dates_the_record_by_its_oldest_part():
    old = _full()
    new = {"noiseDbv": {"0|48000": {"L": -111.0, "R": -111.0}}, "mainsDbv": {}, "rate": 48000, "wiring": "unbalanced",
           "stepsRun": ["shorted"], "made": "2026-11-28T10:00:00Z", "notes": ["a shorted note"],
           "parts": {"shorted": {"made": "2026-11-28T10:00:00Z", "firmware": 61, "ceilingDbv": None,
                                 "notes": ["a shorted note"], "above": []}}, "notRun": ["loopback", "swap"]}
    got = CH._merge(old, new)
    assert got["parts"]["loopback"]["made"] == "2026-11-01T10:00:00Z" and got["parts"]["loopback"]["firmware"] == 60
    assert got["parts"]["shorted"]["firmware"] == 61 and got["made"] == "2026-11-01T10:00:00Z"   # never newer than its oldest part
    assert got["ceilingDbv"] == 16.5 and "notRun" not in got
    assert got["notes"] == ["a shorted note", "a loopback note"]                # each part keeps its own words
    assert got["noiseDbv"]["0|48000"] == {"L": -111.0, "R": -111.0} and got["noiseDbv"]["0|96000"]["L"] == -110.0


def test_a_single_step_run_never_makes_figures_an_older_record_lacks_look_present():
    old = _full()
    for k in ("mainsDbv", "clipByInputDbv", "rangeStepRepeatDb", "parts"):
        old.pop(k)
    assert CH.standing(old, "unbalanced")["state"] == "outOfDate"
    new = {"polarityKnown": True, "polarity": {"L": "non-inverting", "R": "non-inverting"}, "rate": 48000,
           "wiring": "unbalanced", "stepsRun": ["polarity"], "made": "2026-11-28T10:00:00Z", "notes": [],
           "parts": {"polarity": {"made": "2026-11-28T10:00:00Z", "firmware": 60, "notes": [], "above": []}}}
    got = CH._merge(old, new)
    assert "mainsDbv" not in got and "clipByInputDbv" not in got and "rangeStepRepeatDb" not in got
    st = CH.standing(got, "unbalanced")
    assert st["state"] == "outOfDate" and "1 Nov 2026" in st["words"]          # still the old record's date


def test_current_needs_every_range_rate_and_channel_and_the_same_firmware():
    assert CH.standing(_full(), "unbalanced", firmware=60)["state"] == "current"
    thin = _full(noiseDbv={f"0|{r}": {"L": -110.0, "R": -110.0} for r in CH.CHAR_RATES})
    st = CH.standing(thin, "unbalanced", firmware=60)
    assert st["state"] == "outOfDate" and "ranges" in st["words"]
    one = _full()
    one["noiseDbv"]["6|96000"] = {"L": -110.0}
    assert CH.standing(one, "unbalanced", firmware=60)["state"] == "outOfDate"
    st = CH.standing(_full(), "unbalanced", firmware=61)
    assert st["state"] == "outOfDate" and "firmware" in st["words"]
    none = _full(harmonics={})
    assert CH.standing(none, "unbalanced", firmware=60)["state"] == "outOfDate"


def test_another_rates_record_keeps_its_date_and_says_its_own_rate(tmp_path):
    f = tmp_path / "baselines.json"
    fig = _full()
    CH.keep(f, 48000, "unbalanced", fig, unit="U")
    at96 = CH.kept(f, 96000, "unbalanced", unit="U")
    assert at96["rate"] == 96000 and at96["made"] == "2026-11-01T10:00:00Z"
    assert "1 Nov 2026" in CH.standing(at96, "unbalanced")["words"]


def test_a_relock_timed_alone_is_not_a_baseline(ctl):
    serial = ctl.qa.info.serial
    allb = ctl.store.baselines()
    allb.setdefault(serial, {})[BL.key(48000, "unbalanced")] = {"relockOnly": True, "serial": serial, "rate": 48000,
                                                                 "wiring": "unbalanced", "relock": {"s": 30.0}}
    ctl.store.save_baselines(allb)
    ctl._baselines = None
    got = {b["wiring"]: b for b in ctl.characterisation()["baselines"]}
    assert got["unbalanced"]["state"] == "none"
    assert next(p for p in ctl.characterisation()["sheet"]["parts"] if p["key"] == "baseline")["ticked"] in (True, False)


# ---- K3: the readout's attributions ---------------------------------------------------------------------------------

def test_the_readout_says_the_swaps_sense_and_a_legacy_clip_point_as_shared():
    ro = CH.readout(_full())
    assert ro["channelDiff"]["sense"] == "L less R"
    legacy = _full()
    legacy.pop("clipByInputDbv")
    r0 = CH.readout(legacy)["ranges"][0]
    assert r0["clipShared"] is True and r0["clip"] == {"L": 0.55, "R": 0.55}
    assert CH.readout(_full())["ranges"][0]["clipShared"] is False


def test_the_ending_with_the_polarity_skipped_and_a_baseline_kept_says_no_dac_characterisation_was_kept(ctl):
    job = ctl.characterise(by="test", steps=["polarity"], baseline="unbalanced", confirm=_confirm(ctl))
    while True:
        j = _wait(ctl, job["id"], ("waiting", "done", "failed", "cancelled"))
        if j["state"] != "waiting":
            break
        p = j["prompt"]
        ctl.continue_job(job["id"], by="test", prompt=p["n"], **({"choice": "skip"} if p.get("needs") == "choice" else {}))
        _wait(ctl, job["id"], ("running", "done", "failed", "cancelled"))
    end = j["results"][0]["ending"]
    assert "nothing was kept" not in end and "no DAC characterisation was kept" in end and "Baseline kept" in end, end
