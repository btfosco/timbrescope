"""The DAC page's cards, from a run on show: the route, the maker's full-scale figure and the warm-up as the run recorded
them, never the settings changed since; one the run did not record reads as not known [design 11.1, 7.4]."""
import html
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dac_window import BODY_DAC, DEVICE, _plant, window_js, app     # noqa: E402,F401  (app: the fixture)


def _extra(c, ctl, tmp, res):
    body = "QA.S.results.dac = { runId: 'r0009', results: " + json.dumps(res) + " };" + BODY_DAC
    ans = window_js(tmp, body, ctl.state(), c.schema())
    assert ans["errors"] == []
    return ans["extra"]


def _kv(block):
    return {html.unescape(a): html.unescape(b) for a, b in re.findall(r'<div><span class="muted2">(.*?)</span><span>(.*?)</span></div>', block)}


def test_the_cards_read_the_route_full_scale_and_warm_up_the_run_recorded(app):
    c, ctl, tmp = app
    res = _plant(c, ctl)
    res["dac"]["route"] = "Test files"
    res["dac"]["record"].update(route="Test files", warmUp={"statedMin": 15.0, "timed": False})
    res["dac"]["record"]["answers"]["fullScaleV"] = 2.0
    # the settings changed since: another route, another maker's figure, no warm-up stated
    c.set(dac={"source": "Audio device", "device": DEVICE, "fullScaleV": 4.0, "warmupMin": 0})
    ex = _extra(c, ctl, tmp, res)
    kv = _kv(ex)
    assert kv["Signal from"] == "Test files"
    assert kv["Warm-up"] == "15 min, as stated, not timed"
    foot = html.unescape(ex[ex.index('data-tile="dac_fs"'):])
    assert "The maker gives 2 V" in foot and "4 V" not in foot
    # a run that recorded none of the three: each unknown, never the settings in force
    for k in ("route", "warmUp"):
        res["dac"]["record"].pop(k)
    res["dac"].pop("route")
    res["dac"]["record"]["answers"].pop("fullScaleV")
    ex = _extra(c, ctl, tmp, res)
    kv = _kv(ex)
    assert kv["Signal from"] == "— (not recorded with the run)"
    assert kv["Warm-up"] == "— (not recorded with the run)"
    foot = html.unescape(ex[ex.index('data-tile="dac_fs"'):])
    assert "The maker’s figure: not recorded with the run" in foot and "4 V" not in foot


def _extra_live(c, ctl, tmp, res, live):
    """The page from a run on show, with the DAC block of GET /state as it stands now changed by live."""
    st = ctl.state()
    st["dac"] = dict(st.get("dac") or {}, **live)
    body = "QA.S.results.dac = { runId: 'r0009', results: " + json.dumps(res) + " };" + BODY_DAC
    ans = window_js(tmp, body, st, c.schema())
    assert ans["errors"] == []
    return ans["extra"]


# a device held now, on another format and not for this program alone: none of it the run's
LIVE_HELD = {"open": True, "heldSince": "2026-11-24T10:11:12", "soleUse": False,
             "readback": {"rate": 96000, "physical": "PCM 96k", "width": 16, "soleUse": False}}


def test_held_and_read_back_are_the_runs_own_never_the_device_held_now(app):
    c, ctl, tmp = app
    res = _plant(c, ctl)
    res["dac"]["record"]["readback"] = {"rate": 48000, "physical": "PCM 48k", "width": 24, "soleUse": True}
    kv = _kv(_extra_live(c, ctl, tmp, res, LIVE_HELD))
    assert kv["Playback device"] == "Open while it played, for this program alone"
    assert "48000 Hz" in kv["Format the device reported"] and "24 bits" in kv["Format the device reported"] and "96" not in kv["Format the device reported"]
    # a run that recorded no read-back: not known, never the device held now
    res["dac"]["record"].pop("readback")
    kv = _kv(_extra_live(c, ctl, tmp, res, LIVE_HELD))
    assert kv["Playback device"] == "— (not recorded with the run)"
    assert kv["Format the device reported"] == "— (not recorded with the run)"
    # a run on the test files route held no device and read none back
    res["dac"]["route"] = "Test files"
    res["dac"]["record"]["route"] = "Test files"
    kv = _kv(_extra_live(c, ctl, tmp, res, LIVE_HELD))
    assert kv["Playback device"] == "No readback on this route"
    assert kv["Format the device reported"] == "— (not known on this route)"


def test_a_run_without_its_answers_settings_or_power_never_shows_the_settings_in_force(app):
    c, ctl, tmp = app
    res = _plant(c, ctl)
    for k in ("answers", "dacSettings", "power"):
        res["dac"]["record"].pop(k)
    # the settings in force now: none of them the run's
    c.set(dac={"source": "Audio device", "device": DEVICE, "fullScaleV": 4.0, "shownRate": "96 kHz", "shownFormat": "PCM",
               "volume": "-3 dB", "shows": "Slow filter", "output": "Balanced", "control": "At maximum",
               "supply": "A bench supply", "mainsV": 120.0, "computer": "Earthed"})
    ex = _extra(c, ctl, tmp, res)
    kv = _kv(ex)
    for name in ("The rate its display shows", "PCM or DSD, as it shows", "Its volume setting", "The maker’s full-scale output",
                 "Filter or mode selected", "Output used", "Its volume control", "Power supply", "Mains voltage", "The computer"):
        assert kv[name] == "— (not recorded with the run)", name
    for live in ("96 kHz", "4 V", "-3 dB", "Slow filter", "Balanced", "At maximum", "A bench supply", "120 V", "Earthed"):
        assert live not in ex[ex.index("What you say of it"):], live
    foot = html.unescape(ex[ex.index('data-tile="dac_fs"'):])
    assert "The maker’s figure: not recorded with the run" in foot
    # a record that kept the answers flat (as app.dacviews also reads them): those, still never the settings in force
    res["dac"]["record"].update(fullScaleV=2.0, supply="Its own mains supply")
    kv = _kv(_extra(c, ctl, tmp, res))
    assert kv["The maker’s full-scale output"] == "2 V"
    assert kv["Power supply"] == "Its own mains supply"


def test_a_run_without_its_device_says_so_never_the_route_set_now(app):
    c, ctl, tmp = app
    res = _plant(c, ctl)
    res["dac"]["device"] = None
    res["dac"]["record"].pop("device", None)
    c.set(dac={"source": "Audio device", "device": ""})
    kv = _kv(_extra(c, ctl, tmp, res))
    assert kv["Device"] == "— (not recorded with the run)"
    # the record's own device where the result's has none
    res["dac"]["record"]["device"] = {"id": DEVICE, "name": "Sharp-filter DAC", "transport": "usb"}
    kv = _kv(_extra(c, ctl, tmp, res))
    assert kv["Device"] == "Sharp-filter DAC"
