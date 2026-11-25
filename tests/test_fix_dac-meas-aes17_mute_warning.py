"""The mute warning names what all-zero codes were compared with [design 10.1, the row for 6.4.2]: the noise under the
-60 dB tone, the stimulus's own dither taken out, never "the dither alone", which the check does not read. A run of
all-zero codes and the -60 dB tone alone (no dithered zero) raises it; all-zero codes read exactly silent say so."""
import tests.test_dac_aes17 as TA
from app import dacanalyse as DA
from dac import meas


def _warn(res):
    return [c["text"] for c in DA._checks([res], {}, None, [], []) if "mute" in c["text"].lower()]


def test_the_mute_warning_names_the_tone_it_was_compared_with():
    parts = TA._noise_parts(1024)
    del parts["zero"]                       # no dither alone in this run
    res = meas.run("aes17.idle_noise", TA._inp(parts))
    assert res.record["muteSuspected"] is True
    w = _warn(res)
    assert len(w) == 1, w
    assert "dither alone" not in w[0], w
    assert "−60 dB tone" in w[0] and "(L)" in w[0], w


def test_the_mute_warning_says_when_all_zero_codes_read_exactly_silent():
    parts = TA._noise_parts(1024, codes_noise_dbv=None)
    del parts["zero"]
    res = meas.run("aes17.idle_noise", TA._inp(parts))
    w = _warn(res)
    assert len(w) == 1 and "dither alone" not in w[0], w
    assert "exactly silent" in w[0], w
