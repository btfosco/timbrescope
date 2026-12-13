"""A digital run of a DAC-capable measurement [design 12.4] plays from the dac group and is read with it
(app.dacsource, app.dacanalyse): of its own page it reads only DAC_GROUP_READS (and Noise & hum's mains frequency), and
nothing of the attenuator after the analyzer's outputs or their range. A change to a setting it doesn't read is no
change to it: no 'Applied' or 'Next run' for it, and the run on show isn't analysed again for it. A change it does read
(the dac group's band edge, a sweep's tones) is still one.

The settings checks need no device; the re-analysis check is a demo Controller over the simulated analyzer, with a
Store and config folder in the test's own temporary folder."""
import copy
import importlib

from app import settings as ST

_PAIR = importlib.import_module("tests.test_fix_qa403-analyzer_export_pair")
ctl = _PAIR.ctl                                                  # (that module's fixture)


def _digital():
    s = ST.defaults()
    s["dac"]["source"] = "Test files"
    return s


def _keys(ch):
    return {(x["group"], x["key"]) for x in ch["run"] + ch["applied"]}


def test_analogue_settings_put_no_badge_on_a_digital_run():
    snap = _digital()
    now = copy.deepcopy(snap)
    now["thd"].update(win="Blackman-Harris", harm="H5", fft=65536)
    now["path"]["pad"] = 20.0
    now["analyzer"]["outRange"] = 8
    assert ST.changes("thd", now, snap) == {"run": [], "applied": []}
    now["noise"]["win"] = "Blackman-Harris"
    assert ST.changes("noise", now, snap) == {"run": [], "applied": []}


def test_what_a_digital_run_reads_is_still_a_change():
    snap = _digital()
    now = copy.deepcopy(snap)
    now["dac"]["notchQ"] = 1.41
    now["dac"]["acquisitionS"] = 2.0
    now["tvf"]["start"] = 40.0
    now["noise"]["mains"] = 50
    assert ("dac", "notchQ") in {(x["group"], x["key"]) for x in ST.changes("thd", now, snap)["applied"]}
    assert ("dac", "acquisitionS") in {(x["group"], x["key"]) for x in ST.changes("thd", now, snap)["run"]}
    assert ("tvf", "start") in _keys(ST.changes("tvf", now, snap))
    assert ("noise", "mains") in _keys(ST.changes("noise", now, snap))


def test_an_analysis_setting_set_while_a_digital_run_shows_is_for_an_analogue_next_run():
    snap = _digital()
    now = copy.deepcopy(snap)
    now["dac"]["source"] = "Analyzer outputs"
    now["thd"]["win"] = "Blackman-Harris"
    ch = ST.changes("thd", now, snap)
    assert ("thd", "win") in {(x["group"], x["key"]) for x in ch["run"]}, ch   # never 'Applied' to the run on show
    assert ("thd", "win") not in {(x["group"], x["key"]) for x in ch["applied"]}, ch


def test_a_digital_run_on_show_is_not_analysed_again_for_an_analogue_setting(ctl, monkeypatch):
    snap = _digital()
    monkeypatch.setattr(ctl, "_snapshot", lambda m: snap)
    old = copy.deepcopy(snap)
    new = copy.deepcopy(snap)
    new["thd"]["win"] = "Blackman-Harris"
    new["thd"]["harm"] = "H5"
    assert ctl._analysis_changed("thd", old, new) is False
    new["dac"]["notchQ"] = 1.41
    assert ctl._analysis_changed("thd", old, new) is True
