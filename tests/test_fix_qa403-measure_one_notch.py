"""One notch for the analogue and the DAC readings: one default Q and one second-order response [AES17 5.2.8;
design Decision 8]. Equal figures at Q 3 are not enough; a second copy of the default or of the formula could be
changed alone, so these check that both callers use the same object and the same function."""
import inspect

import numpy as np

from dac import filters as F
from dac import thresholds as T
from qa403 import measure as M


def test_the_default_q_is_one_object():
    assert M.AES17_NOTCH_Q is T.AES17_NOTCH_Q
    for fn, arg in ((M.aes17_notch_gain, "q"), (M.aes17_combined_q, "q"), (M.analyse_tone_spectrum, "notch_q")):
        assert inspect.signature(fn).parameters[arg].default is T.AES17_NOTCH_Q, fn.__name__
    assert F.Notch.__dataclass_fields__["q"].default is T.AES17_NOTCH_Q


def test_the_dac_notch_uses_the_driver_s_response(monkeypatch):
    seen = []
    real = M.aes17_notch_gain

    def spy(f, f0, q=T.AES17_NOTCH_Q):
        seen.append((f0, q))
        return real(f, f0, q)

    monkeypatch.setattr(M, "aes17_notch_gain", spy)
    f = np.linspace(0.0, 96000.0, 501)
    got_default = F.notch_response(F.Notch(997.0), f)
    got_141 = F.notch_response(F.Notch(997.0, 1.41), f)
    assert seen == [(997.0, T.AES17_NOTCH_Q), (997.0, 1.41)]
    assert seen[0][1] is T.AES17_NOTCH_Q
    assert np.allclose(got_default, real(f, 997.0, 3.0), rtol=1e-12, atol=1e-15)
    assert np.allclose(got_141, real(f, 997.0, 1.41), rtol=1e-12, atol=1e-15)
    # the removed-bins shape is not the second-order response and does not go through it
    seen.clear()
    F.notch_response(F.Notch(997.0, shape="removed-bins"), f)
    assert seen == []
