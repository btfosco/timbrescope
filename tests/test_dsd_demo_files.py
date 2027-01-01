"""The demo's DSD test files are played through a simulated DAC that takes DSD: the one chosen where it does, else the
first that does. One function says which, for the player, the run's record and the key of the saved check. PCM files go
through the DAC chosen, or the first, as ever. Nothing plays to the computer's audio devices."""
import numpy as np
import pytest

from conftest import need_native

from app import dacsource as DS
from dac.sim import presets as PS
from test_dac_controller import SHARP, SLOW, confirm, ctl, digital, wait_state  # noqa: F401

DSD, DSD512 = "sim-dsd", "sim-dsd512"


@pytest.mark.parametrize("dsd,plays", ((False, {"": SHARP, "gone": SHARP, SHARP: SHARP, SLOW: SLOW, DSD: DSD, DSD512: DSD512}),
                                       (True, {"": DSD, "gone": DSD, SHARP: DSD, SLOW: DSD, DSD: DSD, DSD512: DSD512})))
def test_one_function_says_which_simulated_dac_plays_the_files(ctl, dsd, plays):  # noqa: F811
    for player in DS.PLAYERS:
        for device, want in plays.items():
            s = dict(ctl.settings, dac=dict(ctl.settings["dac"], source="Test files", player=player, device=device,
                                            format="DSD" if dsd else "PCM"))
            with ctl.lock:
                assert ctl._dac_key(s)[2].split("|")[2] == want, (player, device)
            dev, make = PS.files_dac(device, dsd)
            assert dev.id == want and (make().dsd is not None and make().dsd["accepts"]) >= dsd


@pytest.mark.parametrize("player", DS.PLAYERS)
@pytest.mark.parametrize("device", ("", SLOW))
def test_a_dsd_run_of_files_in_the_demo_is_heard_and_names_its_dac(ctl, monkeypatch, player, device):  # noqa: F811
    need_native("the compiled modulator loop")
    every = DS.plans
    monkeypatch.setattr(DS, "plans", lambda *a, **k: [p for p in every(*a, **k) if p.name == "dsd:t0"])
    digital(ctl, source="Test files", player=player, device=device, format="DSD", acquisitionS=0.25)
    confirm(ctl)
    j = wait_state(ctl, ctl.run("dac")["id"], ("done", "failed", "cancelled"), 120)
    assert j["state"] == "done", j["error"]
    rid = ctl.session.runs[-1]["id"]
    x = np.asarray(ctl.session.raw(rid).arrays["dsd:t0:L"], dtype=float)
    assert np.std(x) == pytest.approx(3.0 / 2, rel=0.05)            # 0 dB SA-CD of the 3 V DAC, at its -6 dB
    rec = ctl.session.run_record(rid)
    if player == DS.PLAYERS[0]:
        assert rec["results"]["dac"]["record"]["playback"]["playedTo"] == "DSD-capable DAC"
    with ctl.lock:
        assert ctl._dac_last()[0] == rid


def test_a_pcm_run_of_files_keeps_its_record_as_it_was(ctl, monkeypatch):  # noqa: F811
    every = DS.plans
    monkeypatch.setattr(DS, "plans", lambda *a, **k: [p for p in every(*a, **k) if p.name in ("t0", "t20")])
    digital(ctl, source="Test files", player=DS.PLAYERS[0], device=SLOW, acquisitionS=0.25)
    confirm(ctl)
    j = wait_state(ctl, ctl.run("dac")["id"], ("done", "failed", "cancelled"), 120)
    assert j["state"] == "done", j["error"]
    rid = ctl.session.runs[-1]["id"]
    assert "playedTo" not in ctl.session.raw(rid).meta
    assert "playedTo" not in ctl.session.run_record(rid)["results"]["dac"]["record"]["playback"]
