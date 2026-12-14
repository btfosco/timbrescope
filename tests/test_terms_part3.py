"""Part 3 of the names (docs/terminology.md, decided by the owner on 13 December 2026): the few things the names needed
the program to do differently. The DAC's filter, mode and firmware are three fields with an earlier project's one
field shown under them as typed and nothing stored rewritten; Computer earthing has a fourth choice and shows a stored
"Earthed" by its name; the two Off / Measure switches read Off and On; a page's own limit is named for what it judges,
the noise limit "SNR limit" where its metric is the SNR, a floor, and the level sweep's says its span under it."""
from __future__ import annotations

import html
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import settings as ST  # noqa: E402
from app import terms as TM  # noqa: E402
from test_window_js import app, run  # noqa: E402,F401  (the window's scripts over a simulated analyzer)


def test_the_three_fields_are_settings_of_their_own_and_the_one_field_is_still_taken():
    d = ST.SCHEMA["dac"]
    assert [d[k].label for k in ("shownFilter", "shownMode", "shownFirmware")] == ["DUT filter", "DUT mode", "DUT firmware"]
    assert all(d[k].type == "text" and d[k].kind == "label" and d[k].default == "" for k in ("shownFilter", "shownMode", "shownFirmware"))
    assert "shows" in d                                                    # (read from files and the API as before)
    s = ST.validate_patch(ST.defaults(), {"dac": {"shows": "Sharp filter, firmware 1.2", "shownMode": "NOS"}})
    assert s["dac"]["shows"] == "Sharp filter, firmware 1.2" and s["dac"]["shownMode"] == "NOS"


def test_computer_earthing_has_the_new_choice_and_shows_a_stored_earthed_by_its_name():
    f = ST.SCHEMA["dac"]["computer"]
    assert f.label == "Computer earthing" and f.choices == ("Earthed", "Mains, no earth pin", "On battery", "Not stated")
    assert ST.validate_patch(ST.defaults(), {"dac": {"computer": "Mains, no earth pin"}})["dac"]["computer"] == "Mains, no earth pin"
    assert ST.validate_patch(ST.defaults(), {"dac": {"computer": "Earthed"}})["dac"]["computer"] == "Earthed"   # (stored as before)
    assert [TM.choice_label("dac", "computer", v) for v in f.choices] == ["Mains, earth pin", "Mains, no earth pin", "On battery", "Not stated"]
    assert TM.hint("dac", "computer") == "The computer’s own supply. Connected equipment may still earth it."


def test_the_two_measurement_switches_store_measure_and_read_on():
    for g, k, name in (("noise", "settleTime", "Analyzer input settling measurement"), ("thd", "release", "Analyzer attenuator release measurement")):
        f = ST.SCHEMA[g][k]
        assert f.label == name and f.choices == ("Off", "Measure")
        assert [TM.choice_label(g, k, v) for v in f.choices] == ["Off", "On"]


def test_an_earlier_project_s_one_field_shows_under_the_three_as_typed_and_is_not_rewritten(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Test files", "shows": "Sharp filter, firmware 1.2"})
    h = html.unescape(run(tmp, c, ctl, "return QA.panels('dac');"))
    i = h.index("<b>DUT display</b>")
    panel = h[i:i + 8000]
    for name in ("DUT sample rate", "DUT audio format", "DUT filter", "DUT mode", "DUT firmware"):
        assert f"<span>{name}</span>" in panel, name
    assert "Typed before as one field: “Sharp filter, firmware 1.2”." in panel
    assert 'data-set="dac.shows"' not in h                              # (no row of its own: the line under the three)
    assert ctl.get_settings()["dac"]["shows"] == "Sharp filter, firmware 1.2"   # (opening it rewrote nothing)
    # once anything is typed in the three, the line goes: the three are what the DAC shows
    c.set(dac={"shownFirmware": "1.3"})
    h = html.unescape(run(tmp, c, ctl, "return QA.panels('dac');"))
    assert "Typed before as one field" not in h and ctl.get_settings()["dac"]["shows"] == "Sharp filter, firmware 1.2"


def test_the_dac_page_with_no_run_lists_the_three_and_names_the_earthing_and_the_one_field_as_typed(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Test files", "shows": "Slow filter", "computer": "Earthed"})
    h = html.unescape(run(tmp, c, ctl, "QA.setTerms(" + json.dumps(TM.load()) + "); return QA.present.dacSetNow();"))   # (the list, as the window loads it)
    for name in ("DUT filter", "DUT mode", "DUT firmware", "DUT filter, mode and firmware", "Computer earthing", "DUT power supply"):
        assert f">{name}</th>" in h, name
    assert "Mains, earth pin" in h and "Earthed" not in h and "Slow filter" in h


@pytest.mark.parametrize("grade,label,line", [("Level", "Noise limit", None), ("S/N against the reference", "SNR limit", "SNR re +6.0 dBV: at least this.")])
def test_the_noise_limit_is_named_for_its_metric_and_a_floor_says_so(app, grade, label, line):
    c, ctl, tmp = app
    c.set(noise={"grade": grade, "snrRef": 6.0}, limits={"on": True})
    h = html.unescape(run(tmp, c, ctl, "QA.S.server.view.page = 'noise'; return QA.pages.moreLimits('noise');"))
    assert f'<span class="muted">{label}</span>' in h, h[:600]
    assert (line in h) if line else "own-limit-span" not in h
    assert TM.choice_label("noise", "grade", grade) == ("Noise level" if grade == "Level" else "SNR")
    assert "at most" not in h.split("Limits on other readings")[0]      # (no "at most" beside a floor, nor in a limit's name)


def test_each_page_s_own_limit_is_named_as_the_owner_decided():
    names = {k: ST.SCHEMA["limits"][k].label for k in ("thd", "tvf", "tvl", "fr", "noise", "wave", "imd", "xtalk", "pop", "wf")}
    assert names == {"thd": "THD+N limit", "tvf": "Frequency sweep THD+N limit", "tvl": "Level sweep THD+N limit", "fr": "Response tolerance (±)",
                     "noise": "Noise limit", "wave": "Overshoot limit", "imd": "IMD limit", "xtalk": "Crosstalk limit",
                     "pop": "Transient peak limit", "wf": "Wow & flutter limit"}
    assert ST.SCHEMA["maxout"]["freq"].label == "Generator frequency"     # (the key the input's row missed)
    assert json.dumps(names, ensure_ascii=False).count("at most") == 0
