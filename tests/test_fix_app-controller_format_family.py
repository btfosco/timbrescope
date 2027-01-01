"""[design 12.3, 12.5]: a recipe run once for each format of a list that holds PCM and DSD entries.

A DAC's hookup key holds the format family [design 12.3], so one confirmation covers the PCM rounds or the DSD rounds,
never both. The run is taken with the family the hookup confirms now; before the first round of the other family it
stops, outputs silent and nothing played in that family, and shows that family's DAC hookup checks; Continue confirms
them, and only then does the round play. Demo mode, the simulated DAC: nothing plays to the computer's audio devices."""
import time

from dac.run import Plan
from app import dacsource as DS
from app import engine as E

from tests.test_dac_recipes import _native_dir, ctl, digital  # noqa: F401  (the module's fixtures)

DSD_DAC = "sim-dsd"                                 # the simulated DAC that takes DSD over DoP


def _short(monkeypatch, played):
    plans = DS.plans

    def one_part(meas, s, l1_dbfs=None):
        d = DS.dac_settings(s)
        played.append((meas, d["format"], d.get("rate"), d.get("bits"), d.get("dsdRate")))
        ps = plans(meas, s, l1_dbfs=l1_dbfs)
        p = ps[0]
        return [Plan(p.name, p.spec, seconds=min(p.seconds, 0.25), ranges="one", pilots=False)]

    def analysed(raw, s):
        return {"summary": "DAC run", "checks": [], "channels": {"L": {}, "R": {}},
                "dac": {"record": {"l1Dbfs": -0.5, "l2V": 2.0, "l2VByChannel": {"L": 2.0, "R": 2.0}}, "paths": [],
                        "sentence": "", "l1Dbfs": -0.5, "l2V": 2.0}}
    monkeypatch.setattr(DS, "plans", one_part)
    monkeypatch.setitem(E.ANALYSE, "dac", analysed)


def test_a_check_only_recipe_over_pcm_and_dsd_asks_for_the_dsd_hookup_before_dsd_plays(ctl, monkeypatch):
    played: list = []
    _short(monkeypatch, played)
    ctl.patch_settings({"session": {"dut": "device", "device": "A DAC"}})
    digital(ctl, device=DSD_DAC, rate=44100, bits=16, acquisitionS=0.25, formats="44.1k/16, 48k/24, DSD64")
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    pcm_key = ctl.hookup_info()["key"]
    assert "|PCM|" in pcm_key
    rid = ctl.save_recipe({"name": "Check each format", "session": {"dut": "device"}, "everyFormat": True,
                           "steps": [{"meas": "dac", "name": "DAC check"}]}, None, "replace")["id"]
    jid = ctl.run_recipe(rid, show=False)["id"]               # taken: the PCM rounds' hookup is confirmed
    end = time.monotonic() + 60.0
    while True:
        j = ctl.job_info(jid)
        if j["state"] == "waiting" or j["state"] in ("done", "failed", "cancelled"):
            break
        assert time.monotonic() < end, j
        time.sleep(0.05)
    assert j["state"] == "waiting", j
    prompt = j["prompt"]
    assert prompt.get("step") == "hookup" and "DSD" in prompt["text"], prompt
    # the PCM rounds ran, and nothing played in DSD before the Continue
    assert [p[1] for p in played] == ["PCM", "PCM"], played
    with ctl.lock:
        assert ctl.hookup is not None and ctl.hookup["key"] == pcm_key
    ctl.continue_job(jid, by="test at the bench", prompt=prompt["n"])
    end = time.monotonic() + 60.0
    while ctl.job_info(jid)["state"] not in ("done", "failed", "cancelled"):
        j = ctl.job_info(jid)
        assert j["state"] != "waiting", j
        assert time.monotonic() < end, j
        time.sleep(0.05)
    j = ctl.job_info(jid)
    assert j["state"] == "done", j
    assert [p[1] for p in played] == ["PCM", "PCM", "DSD"], played
    rows = [r for r in j["results"] if r.get("runId")]
    assert len(rows) == 3 and not [r for r in j["results"] if r.get("error")], j["results"]
    # the DSD round played on the DSD hookup, confirmed by that Continue (a run that stopped for the bench gives up its
    # hookup at its end, as every such run does)
    said = [e.get("text") or "" for e in ctl.log(everything=True) if e.get("kind") == "hookup"]
    assert any("DAC hookup in DSD" in t and "confirmed by Continue" in t for t in said), said


def test_a_recipe_over_pcm_and_dsd_is_taken_with_the_dsd_hookup_confirmed_first(ctl, monkeypatch):
    """The other order: the DSD hookup confirmed as the run starts; it asks for the PCM one before the first round."""
    played: list = []
    _short(monkeypatch, played)
    ctl.patch_settings({"session": {"dut": "device", "device": "A DAC"}})
    digital(ctl, device=DSD_DAC, format="DSD", acquisitionS=0.25, formats="44.1k/16, DSD64")
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    rid = ctl.save_recipe({"name": "Check each format", "session": {"dut": "device"}, "everyFormat": True,
                           "steps": [{"meas": "dac", "name": "DAC check"}]}, None, "replace")["id"]
    jid = ctl.run_recipe(rid, show=False)["id"]
    end = time.monotonic() + 60.0
    while ctl.job_info(jid)["state"] != "waiting":
        assert ctl.job_info(jid)["state"] not in ("done", "failed", "cancelled"), ctl.job_info(jid)
        assert time.monotonic() < end
        time.sleep(0.05)
    j = ctl.job_info(jid)
    assert j["prompt"].get("step") == "hookup" and "PCM" in j["prompt"]["text"] and played == [], (j["prompt"], played)
    ctl.cancel_job(jid)
    while ctl.job_info(jid)["state"] not in ("done", "failed", "cancelled"):
        time.sleep(0.05)
    assert played == []


def _opened(monkeypatch):
    """The formats the DAC's device is opened in, in order (each opening of the device for the session's hold)."""
    opened: list = []
    real = DS.sink_from_settings

    def spy(s, qa, state_dir, **kw):
        opened.append(DS.dac_settings(s)["format"])
        return real(s, qa, state_dir, **kw)
    monkeypatch.setattr(DS, "sink_from_settings", spy)
    return opened


def _until_waiting(ctl, jid):
    end = time.monotonic() + 60.0
    while ctl.job_info(jid)["state"] != "waiting":
        assert ctl.job_info(jid)["state"] not in ("done", "failed", "cancelled"), ctl.job_info(jid)
        assert time.monotonic() < end
        time.sleep(0.05)
    return ctl.job_info(jid)


def _ended(ctl, jid):
    end = time.monotonic() + 60.0
    while ctl.job_info(jid)["state"] not in ("done", "failed", "cancelled"):
        assert time.monotonic() < end
        time.sleep(0.05)


def test_the_device_is_not_opened_in_pcm_before_the_pcm_hookup_is_confirmed(ctl, monkeypatch):
    """DSD confirmed, PCM first in the list: the run starts on the DSD hookup it has, and nothing opens the DAC in PCM
    (its sole use taken, its volume at 0 dB in that format) before the PCM hookup is confirmed [design 12.3, 12.5]."""
    played: list = []
    _short(monkeypatch, played)
    ctl.patch_settings({"session": {"dut": "device", "device": "A DAC"}})
    digital(ctl, device=DSD_DAC, format="DSD", acquisitionS=0.25, formats="44.1k/16, DSD64")
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    opened = _opened(monkeypatch)
    rid = ctl.save_recipe({"name": "Check each format", "session": {"dut": "device"}, "everyFormat": True,
                           "steps": [{"meas": "dac", "name": "DAC check"}]}, None, "replace")["id"]
    jid = ctl.run_recipe(rid, show=False)["id"]
    j = _until_waiting(ctl, jid)
    assert j["prompt"].get("step") == "hookup" and "PCM" in j["prompt"]["text"], j["prompt"]
    assert "PCM" not in opened, opened
    with ctl.lock:
        held = ctl._dac_held
        assert held is None or held["format"].startswith("DSD"), held
    ctl.cancel_job(jid)
    _ended(ctl, jid)
    assert played == [] and "PCM" not in opened, (played, opened)


def test_the_device_is_not_opened_in_dsd_before_the_dsd_hookup_is_confirmed(ctl, monkeypatch):
    """PCM confirmed, DSD first in the list: the same the other way round."""
    played: list = []
    _short(monkeypatch, played)
    ctl.patch_settings({"session": {"dut": "device", "device": "A DAC"}})
    digital(ctl, device=DSD_DAC, rate=44100, bits=16, acquisitionS=0.25, formats="DSD64, 44.1k/16")
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    opened = _opened(monkeypatch)
    rid = ctl.save_recipe({"name": "Check each format", "session": {"dut": "device"}, "everyFormat": True,
                           "steps": [{"meas": "dac", "name": "DAC check"}]}, None, "replace")["id"]
    jid = ctl.run_recipe(rid, show=False)["id"]
    j = _until_waiting(ctl, jid)
    assert j["prompt"].get("step") == "hookup" and "DSD" in j["prompt"]["text"], j["prompt"]
    assert "DSD" not in opened, opened
    with ctl.lock:
        held = ctl._dac_held
        assert held is None or held["format"].startswith("PCM"), held
    ctl.cancel_job(jid)
    _ended(ctl, jid)
    assert played == [] and "DSD" not in opened, (played, opened)
