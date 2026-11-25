"""A procedure's summary after the clock's gate [design 8.4; design 0, rule 2]: each figure that became a dash is put as
a dash where that reading printed it, placed by the reading (its key and channel), not by any text that happens to
print the same.

- A figure printed just before a sentence's full stop is dashed (dac.meas.lowlevel's X6 summary ends so).
- A unitless figure is no place in the summary of its own: a number of the same value elsewhere (a setting, a count)
  is left alone.
- Two readings that print the same words: the one rejected is dashed and the one standing is left, in the order the
  procedure printed them, with or without the channel after each.
"""
from app import dacanalyse as DA
from dac import model as M

GATE = "— (shown as a dash by the clock's gate, 8.4)"


def _dashed(r):
    return M.dash(r.key, r.label, r.unit, "the clock is being steered", channel=r.channel)


def _after(summary, as_run, dashed_keys):
    final = [_dashed(r) if (r.key, r.channel) in dashed_keys else r for r in as_run]
    return DA._summary_dashed(summary, as_run, list(as_run), final)


def test_a_figure_before_a_full_stop_is_dashed():
    tone = M.Reading("lowtone", "Low-level tone, level", 0.25, "LSB", channel="L")
    summary = f"Low-level tone averaged in step: {tone.words()}."
    out = _after(summary, [tone], {("lowtone", "L")})
    assert tone.words() not in out, out
    assert out == f"Low-level tone averaged in step: {GATE}.", out


def test_a_unitless_figure_does_not_dash_a_number_of_the_same_value():
    periods = M.Reading("lowtoneAverages", "Periods averaged in step", 3.0, "", channel="L")
    summary = "Read over 3 seconds at 3 kHz."
    assert _after(summary, [periods], {("lowtoneAverages", "L")}) == summary


def test_the_rejected_one_of_two_readings_printed_alike_is_dashed():
    thdn = M.Reading("thdn", "THD+N", -100.0, "dB", channel="L")
    weighted = M.Reading("thdnA", "THD+N, A-weighted", -100.0, "dB", channel="L")
    # the rejected one printed first, the standing one after it
    out = _after(f"THD+N {thdn.words()}; A-weighted {weighted.words()}.", [thdn, weighted], {("thdn", "L")})
    assert out == f"THD+N {GATE}; A-weighted {weighted.words()}.", out
    # the standing one printed first, the rejected one after it, each with its channel
    out = _after(f"A-weighted {weighted.words()} (L); THD+N {thdn.words()} (L).", [weighted, thdn],
                 {("thdn", "L")})
    assert out == f"A-weighted {weighted.words()} (L); THD+N {GATE} (L).", out
