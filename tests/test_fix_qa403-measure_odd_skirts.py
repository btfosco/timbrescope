"""The tone's modelled leakage and each harmonic's skirt are taken at the spectrum's own transform length
(Spectrum.nfft), odd lengths too: a period-matched record need not be even [design 8.2], and the leakage is the
window's transform at the length in use [design errata, "The windows" (Decision 2A); design F4/F5 4]. Rebuilt from
the bin count as 2 (bins - 1), a 7895-point record was modelled through a 7894-point window, while the leakage
message took 7895."""
import numpy as np
import pytest

from qa403 import measure as M

FS = 48000
N = 7895


def test_the_tone_leakage_model_is_the_direct_transform_at_an_odd_length():
    k = 164.37
    x = np.cos(2 * np.pi * k * np.arange(N) / N + 0.3)
    s = M.spectrum(x, FS, "hamming")
    assert s.nfft == N
    lobe, k0 = M._LOBE["hamming"], 164
    frac = M.tone_offset(s.amp, k0, "hamming", s.nfft)
    p1 = float(s.pwr[k0 - lobe:k0 + lobe + 1].sum())
    fit = np.zeros(len(s.pwr), bool)
    fit[20:140] = True
    fit[190:600] = True
    model, _ = M._leakage_model(s, k0, frac, lobe, p1, fit)
    sel = np.flatnonzero(fit)
    # a lone tone, no noise: the model at the right length is the spectrum itself, to rounding
    assert np.max(np.abs(model[sel] - s.pwr[sel]) / s.pwr[sel]) < 1e-8


@pytest.mark.parametrize("win", ["kaiser7", "hann", "equiripple"])
def test_every_skirt_is_taken_at_the_spectrum_length(monkeypatch, win):
    t = np.arange(N) / FS
    f0 = 164.37 * FS / N
    x = (np.cos(2 * np.pi * f0 * t + 0.3) + 0.01 * np.cos(2 * np.pi * 2 * f0 * t + 1)
         + 0.003 * np.cos(2 * np.pi * 3 * f0 * t + 2) + 1e-6 * np.random.default_rng(2).standard_normal(N))
    seen = []
    skirt, edge = M._tone_skirt, M._skirt_edge

    def spy_skirt(w, n, k, lobe):
        seen.append(n)
        return skirt(w, n, k, lobe)

    def spy_edge(w, n, lobe):
        seen.append(n)
        return edge(w, n, lobe)

    monkeypatch.setattr(M, "_tone_skirt", spy_skirt)
    monkeypatch.setattr(M, "_skirt_edge", spy_edge)
    M.analyse_tone(x, FS, f0, window_name=win)
    assert seen and set(seen) == {N}
