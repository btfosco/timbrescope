"""[design 12.6] "the DAC has not been checked", naming its cause: a DAC check counts for one device at one format, made
on the analyzer in use (or in demo), on the output in use and, on the test-file route in demo, with the simulated DAC
that plays the files (the program's own key, handover decision 13). Where the project holds a check for the device and
format made otherwise, the refusal and the DAC page say what differs, never that the project holds no check.

A demo Controller over the simulated analyzer and simulated DACs; a check is put in the project as a kept `dac` run."""
import copy

from tests.test_dac_recipes import SLOW, _native_dir, checked, ctl, digital  # noqa: F401  (the module's fixtures)


def _why(c, m="thd", s=None):
    with c.lock:
        return c._dac_not_checked(m, c.settings if s is None else s)


def test_a_check_on_the_other_output_is_named_as_such(ctl):
    digital(ctl, rate=48000, bits=24, output="Unbalanced")
    checked(ctl)
    assert _why(ctl) is None
    ctl.patch_settings({"dac": {"output": "Balanced"}})
    why = _why(ctl)
    assert why is not None and "no DAC check" not in why, why
    assert "unbalanced output" in why, why
    words = ctl.dac_info()["checkedWords"]
    assert "no DAC check" not in words and "unbalanced output" in words, words


def test_a_demo_check_seen_on_the_bench_is_named_as_such(ctl):
    digital(ctl, rate=48000, bits=24)
    checked(ctl)
    bench = copy.deepcopy(ctl.settings)
    bench["analyzer"]["demo"] = False
    why = _why(ctl, s=bench)
    assert why is not None and "no DAC check" not in why, why
    assert "in demo mode" in why, why


def test_a_check_with_another_simulated_dac_playing_the_files_is_named_as_such(ctl):
    digital(ctl, source="Test files", device=SLOW, rate=48000, bits=24)
    checked(ctl)
    assert _why(ctl) is None
    ctl.patch_settings({"dac": {"device": "sim-sharp-filter"}})
    why = _why(ctl)
    assert why is not None and "no DAC check" not in why, why
    assert "another simulated DAC playing the files" in why and "Slow-filter DAC" in why, why


def test_no_check_at_all_or_one_at_another_format_still_says_there_is_none(ctl):
    digital(ctl, rate=48000, bits=24)
    assert "no DAC check" in _why(ctl)
    assert "no DAC check" in ctl.dac_info()["checkedWords"]
    checked(ctl)
    ctl.patch_settings({"dac": {"rate": 96000}})
    assert "no DAC check" in _why(ctl)
    assert "no DAC check" in ctl.dac_info()["checkedWords"]
