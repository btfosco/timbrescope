"""A summary rebuilt once its readings were withdrawn keeps what it is about and no verdict [design 0, rule 2; 7.3,
8.4]: a first sentence that is itself the verdict (X12's "The square wave's ringing clips (L).", no colon and no figure
in it) is no heading; the heading is then named from the readings themselves."""
from app import dacanalyse as DA
from dac import model as M


def _gate_dash(r):
    return M.dash(r.key, r.label, r.unit, "the clock's leakage is within 10 dB of this figure", channel=r.channel)


def _headroom(ch, fam="square", v=-0.4):
    what = "square wave" if fam == "square" else "sequence"
    return M.Reading(f"headroomClip:{fam}", f"Where the {what}'s ringing clips", v, "dB FS peak", channel=ch)


def _withdrawn(summary, as_run):
    final = [_gate_dash(r) for r in as_run]
    return DA._summary_withdrawn(summary, as_run, as_run, final, "spectra.x12_peaks")


def test_a_verdict_that_is_the_first_sentence_is_not_kept_as_the_heading():
    rs = [_headroom("L"), _headroom("R")]
    out = _withdrawn("The square wave's ringing clips (L).", rs)
    assert "ringing clips (L)" not in out and not out.startswith("The square wave's ringing clips"), out
    assert out.startswith("Where the square wave's ringing clips: — (shown as a dash by the clock's gate, 8.4)."), out


def test_a_wrap_verdict_goes_the_same_way():
    rs = [_headroom("L", "mls"), _headroom("R", "mls")]
    out = _withdrawn("The sequence's ringing wraps (L, R).", rs)
    assert "wraps" not in out, out
    assert out.startswith("Where the sequence's ringing clips: "), out


def test_a_heading_that_names_its_reading_is_kept():
    r = M.Reading("gainMatching", "Gain matching, left less right", -0.12, "dB")
    out = DA._summary_withdrawn("Gain matching 0.12 dB, R louder.", [r], [r], [_gate_dash(r)], "proc")
    assert out.startswith("Gain matching: — (shown as a dash by the clock's gate, 8.4)."), out
