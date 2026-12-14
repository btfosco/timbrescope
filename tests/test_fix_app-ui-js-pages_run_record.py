"""The DAC page's "The DAC, as this run played it", from a run on show: the route, the maker's full-scale figure, the
warm-up, the device held and read back and what was said of the DAC as the run recorded them, in the run's column,
never the settings changed since (they are the column beside, "Set now"); one the run did not record reads as not
known [design 11.1, 7.4]. (Since 0.14.0 drawn from the run's presentation, app/present_check.py.)"""
import html
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dac_window import DEVICE, _page, _plant, app     # noqa: E402,F401  (app: the fixture)


def _played(c, ctl, tmp, res, state=None):
    """The rows of "The DAC, as this run played it": {name: (as the run played it, set now)}; and the presentation."""
    ans, p = _page(c, ctl, tmp, res, state=state)
    assert ans["errors"] == []
    box = ans["html"][ans["html"].index('class="detail cs-played"'):]
    rows = {}
    for name, run, now in re.findall(r'<tr><th scope="row" class="what">(.*?)</th><td class="w">(.*?)</td><td class="w">(.*?)</td></tr>', box):
        rows[html.unescape(name)] = (html.unescape(re.sub(r"<[^>]+>", "", run)), html.unescape(re.sub(r"<[^>]+>", "", now)))
    return rows, p


def _maker(p):
    return dict(next(f for f in p["figures"] if f["id"] == "#fullScale")["detail"])["The maker gives"]


def test_the_rows_read_the_route_full_scale_and_warm_up_the_run_recorded(app):
    c, ctl, tmp = app
    res = _plant(c, ctl)
    res["dac"]["route"] = "Test files"
    res["dac"]["record"].update(route="Test files", warmUp={"statedMin": 15.0, "timed": False})
    res["dac"]["record"]["answers"]["fullScaleV"] = 2.0
    # the settings changed since: another route, another maker's figure, no warm-up stated
    c.set(dac={"source": "Audio device", "device": DEVICE, "fullScaleV": 4.0, "warmupMin": 0})
    kv, p = _played(c, ctl, tmp, res)
    assert kv["Signal source"] == ("File playback", "Audio device")
    assert kv["Warm-up time"] == ("15 min, as stated, not timed", "— (not stated)")
    assert kv["Rated full-scale output"] == ("2 V", "4 V") and _maker(p) == "2 V"
    # a run that recorded none of the three: each unknown, never the settings in force
    for k in ("route", "warmUp"):
        res["dac"]["record"].pop(k)
    res["dac"].pop("route")
    res["dac"]["record"]["answers"].pop("fullScaleV")
    kv, p = _played(c, ctl, tmp, res)
    assert kv["Signal source"][0] == "— (not recorded with the run)"
    assert kv["Warm-up time"][0] == "— (not recorded with the run)"
    assert kv["Rated full-scale output"][0] == "— (not recorded with the run)" and _maker(p) == "not recorded with the run"


# a device held now, on another format and not for this program alone: none of it the run's
LIVE_HELD = {"open": True, "heldSince": "2026-11-24T10:11:12", "soleUse": False,
             "readback": {"rate": 96000, "physical": "PCM 96k", "width": 16, "soleUse": False}}


def _live(ctl):
    st = ctl.state()
    st["dac"] = dict(st.get("dac") or {}, **LIVE_HELD)
    return st


def test_held_and_read_back_are_the_runs_own_never_the_device_held_now(app):
    c, ctl, tmp = app
    res = _plant(c, ctl)
    res["dac"]["record"]["readback"] = {"rate": 48000, "physical": "PCM 48k", "width": 24, "soleUse": True}
    kv, _ = _played(c, ctl, tmp, res, _live(ctl))
    assert kv["Playback device"][0] == "Open while it played, for this program alone"
    run = kv["Format the device reported"][0]
    assert "48 kHz" in run and "24 bits" in run and "96" not in run
    assert "96 kHz" in kv["Format the device reported"][1]                    # (the device held now: the column beside)
    # a run that recorded no read-back: not known, never the device held now
    res["dac"]["record"].pop("readback")
    kv, _ = _played(c, ctl, tmp, res, _live(ctl))
    assert kv["Playback device"][0] == "— (not recorded with the run)"
    assert kv["Format the device reported"][0] == "— (not recorded with the run)"
    # a run on the test files route held no device and read none back
    res["dac"]["route"] = "Test files"
    res["dac"]["record"]["route"] = "Test files"
    kv, _ = _played(c, ctl, tmp, res, _live(ctl))
    assert kv["Playback device"][0] == "No readback on this route"
    assert kv["Format the device reported"][0] == "— (not known on this route)"


def test_a_run_without_its_answers_settings_or_power_never_shows_the_settings_in_force(app):
    c, ctl, tmp = app
    res = _plant(c, ctl)
    for k in ("answers", "dacSettings", "power"):
        res["dac"]["record"].pop(k)
    # the settings in force now: none of them the run's
    c.set(dac={"source": "Audio device", "device": DEVICE, "fullScaleV": 4.0, "shownRate": "96 kHz", "shownFormat": "PCM",
               "volume": "-3 dB", "shows": "Slow filter", "output": "Balanced", "control": "At maximum",
               "supply": "A bench supply", "mainsV": 120.0, "computer": "Earthed"})
    kv, p = _played(c, ctl, tmp, res)
    names = ("DUT sample rate", "DUT audio format", "DUT volume setting", "Rated full-scale output",
             "DUT filter, mode and firmware", "DUT output configuration", "DUT volume control", "DUT power supply", "Mains voltage", "Computer earthing")
    for name in names:
        assert kv[name][0] == "— (not recorded with the run)", name
    runs = " ".join(kv[n][0] for n in names)
    for live in ("96 kHz", "4 V", "-3 dB", "Slow filter", "Balanced", "At maximum", "A bench supply", "120 V", "Earthed"):
        assert live not in runs, live
    assert kv["DUT power supply"][1] == "A bench supply"                         # (what is set now: beside, said so)
    assert _maker(p) == "not recorded with the run"
    # a record that kept the answers flat (as app.dacviews also reads them): those, still never the settings in force
    res["dac"]["record"].update(fullScaleV=2.0, supply="Its own mains supply")
    kv, _ = _played(c, ctl, tmp, res)
    assert kv["Rated full-scale output"][0] == "2 V"
    assert kv["DUT power supply"][0] == "Its own mains supply"


def test_a_run_without_its_device_says_so_never_the_route_set_now(app):
    c, ctl, tmp = app
    res = _plant(c, ctl)
    res["dac"]["device"] = None
    res["dac"]["record"].pop("device", None)
    c.set(dac={"source": "Audio device", "device": ""})
    kv, _ = _played(c, ctl, tmp, res)
    assert kv["Device"][0] == "— (not recorded with the run)"
    # the record's own device where the result's has none
    res["dac"]["record"]["device"] = {"id": DEVICE, "name": "Sharp-filter DAC", "transport": "usb"}
    kv, _ = _played(c, ctl, tmp, res)
    assert kv["Device"][0] == "Sharp-filter DAC"
