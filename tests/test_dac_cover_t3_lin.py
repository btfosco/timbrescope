"""[design T3] ([design 13.3], clock offsets) at the level of the procedures for aes17more.gain_nonlinearity and
spectra.x5_linearity, at every offset of dac.thresholds.OFFSETS_PPM, with drift (0.01 ppm/s) and wander (0.01 ppm under
0.3 Hz). The parts and their timing are tests/test_dac_cover_t3_other.py's: lin:-20 and lin:-60 by their own lines,
lin:-5 and digital zero by the pilots' clock taken from lin:-20.

Each figure is held against the 0 ppm case's within the tone's tolerance (the thresholds' OFFSET_TOL_TONE_DB). These
figures are fitted lines, which a wrong clock leaves alone, so the check that the comparison can fail is a change of
the DAC planted at one offset (a gain error of 0.05 dB at -60 dBFS): the same comparison flags it. One test, so that
its parts are made once, never again on another worker."""
from dac import thresholds as T
from test_dac_cover_t3 import _native_dir, dac_at, departures, made, pilots  # noqa: F401
from test_dac_cover_t3_more import _split
from test_dac_cover_t3_other import OFFSETS, other_figures, other_parts, other_sigs

THIS = ("lin:-20", "lin:-60", "lin:-5", "zero")


def test_t3_gain_nonlinearity_and_linearity_hold_at_every_offset():
    """[design T3]: gain non-linearity [AES17 6.3.7] and X5's linearity [design 10.2 X5] (the deviation, its spread and
    the fitted one) within the tone's tolerance of the 0 ppm case's at every offset of OFFSETS_PPM; a gain error of 0.05
    dB planted at -60 dBFS at one offset departs."""
    assert set(OFFSETS) == {float(p) for p in T.OFFSETS_PPM}
    cases = [(ppm, other_figures(other_parts(ppm, THIS))) for ppm in OFFSETS]
    figs, tol = _split(cases)
    assert all(set(f) == set(figs[0][1]) for _, f in figs)
    assert {"gainNonlinearity", "linearity", "linearityStd", "linearityFitted"} <= \
        {k.rsplit(":", 1)[0] for k in figs[0][1]}
    bad = departures(figs, tol)
    assert not bad, bad

    o = other_sigs()
    ppm = OFFSETS[-1]
    parts = {"lin:-20": made("lin:-20", o["lin:-20"], dac_at(ppm)),
             "lin:-60": made("lin:-60", o["lin:-60"],
                             dac_at(ppm, gain_error_db=lambda dbfs: 0.05 if dbfs < -50 else 0.0))}
    pil = pilots(parts["lin:-20"])
    parts["lin:-5"] = made("lin:-5", o["lin:-5"], dac_at(ppm), fit=pil)
    parts["zero"] = made("zero", o["zero"], dac_at(ppm), fit=pil)
    changed = {k: v for k, (v, _) in other_figures(parts).items()}
    names = {b[0].rsplit(":", 1)[0] for b in departures([figs[0], (ppm, changed)], tol)}
    assert {"linearity", "gainNonlinearity"} <= names, names
