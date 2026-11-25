"""Each of three AES17 ratios is taken against a level read through the clause's own filter, not against the fitted
line of the tone alone:
- [AES17 6.3.5]: the 500 Hz band-pass at the lower fundamental ("the band-pass filtered rms level ... at 18 kHz (the
  lower fundamental)"; the ratio is to "the rms level of the lower fundamental");
- [AES17 6.3.6]: the band-pass of no more than 40 Hz at 7 993 Hz (the upper fundamental);
- [AES17 6.6.7]: the reference level read with "the standard low-pass filter (see 5.2.5)", for the wide sum and for
  the narrow band on the image alike.
Records are planted here on the grid: carriers, a product or an image of known RMS level, and a reference component
inside the reference filter; the expected ratios are computed here from those levels."""
import dataclasses
import math

import numpy as np

from dac import signals
from dac.clock import coherent as C
from dac.meas import aes17more as M
from dac.model import Capture, ClockFit, GridRecord, Part, spec

from test_dac_aes17_more import SETTINGS, _get, _inp, _native_dir, _readable  # noqa: F401

FS = 192000          # a 48 kHz DAC's grid at 192 kHz capture
RATE = 48000
NOISE_V = 1e-8


def _sig(kind, **kw):
    return signals.make(spec(kind, RATE, **kw))


def _planted(name, sig, periods, comps, seed=1):
    """A part whose grid holds exactly `comps` [(freq, rms volts)], plus a little white noise; split by the sent
    signal's line list, as the runner splits it."""
    period = sig.period * FS // RATE
    n = period * periods
    t = np.arange(n) / FS
    x = np.zeros(n)
    for i, (f, rms) in enumerate(comps):
        x += rms * math.sqrt(2.0) * np.cos(2 * math.pi * f * t + 0.3 * i)
    x += NOISE_V * np.random.default_rng(seed).standard_normal(n)
    g = GridRecord(fs=FS, left=x, right=x.copy(), period=period, periods=periods,
                   fit=ClockFit.of(FS, RATE, source="unity"), start_t=0.0)
    cap = Capture(fs=FS, left=x, right=x.copy(), input_range=6, overloaded=False, spec=sig.spec, digest=sig.digest)
    return Part(name, sig.spec, sig, cap, grid=g, split=C.split(g, sig))


def _whole(f, seconds):
    """f moved to a whole number of cycles in the record, so a planted line not on the list leaves no fit bias."""
    return round(f * seconds) / seconds


def _tone_freqs(sig):
    return sorted({ln.freq for ln in sig.lines if ln.channel == "L" and ln.role == "tone"})


def test_the_two_pairs_are_referred_to_the_level_in_the_fundamentals_band():
    # [AES17 6.3.5]: 100 mV carriers, 1 mV at the difference product, and 100 mV more inside the 500 Hz band at the
    # lower fundamental (18.1 kHz): the band holds twice the carrier's power, so the ratio is -40 - 3.01 dB
    hf = _sig("pair", params={"name": "hf"})
    f1, f2 = _tone_freqs(hf)
    periods = 15
    secs = periods * hf.period / RATE
    p = _planted("pair:hf", hf, periods, [(f1, 0.1), (f2, 0.1), (f2 - f1, 1e-3), (_whole(18100.0, secs), 0.1)])
    res = M.diff_freq(_inp({"pair:hf": p}, l1_dbfs=0.0))
    _readable(res)
    want = -40.0 - 10 * math.log10(2.0)
    for ch in "LR":
        assert abs(_get(res, "diffFreq", ch).value - want) < 0.05, (ch, _get(res, "diffFreq", ch).value)
        assert abs(_get(res, "diffFreqBand:2k", ch).value - want) < 0.05

    # [AES17 6.3.6]: 400 mV at 41 Hz, 100 mV at 7993 Hz, 1 mV at the lower sideband, and 100 mV at 7992 Hz, inside the
    # 40 Hz band at the upper fundamental. (Mid-band: at 8003 Hz, 11 Hz from the upper sideband's band, the window's
    # skirt on the remainder carries a little of it into that band, which is not what this test is about.)
    mod = _sig("pair", params={"name": "mod"})
    lo_f, hi_f = _tone_freqs(mod)
    periods = 2
    secs = periods * mod.period / RATE
    p = _planted("pair:mod", mod, periods, [(lo_f, 0.4), (hi_f, 0.1), (hi_f - lo_f, 1e-3),
                                             (_whole(7992.0, secs), 0.1)])
    res = M.mod_dist(_inp({"pair:mod": p}, l1_dbfs=0.0))
    _readable(res)
    for ch in "LR":
        assert abs(_get(res, "modDist", ch).value - want) < 0.05, (ch, _get(res, "modDist", ch).value)


def test_image_ratios_are_referred_to_the_level_through_the_standard_low_pass():
    # [AES17 6.6.7]: the reference holds 80 mV at 997 Hz and 60 mV at 3.5 kHz, 100 mV through the standard low-pass;
    # a 10 mV first image of the 1 kHz tone is -20 dB re it, in the wide sum and in the narrow band alike
    ref = _sig("sine", freq=997.0, level=-20.0)
    t20 = _planted("t20", ref, 1, [(997.0, 0.08), (3500.0, 0.06)])
    sw = _sig("sine", freq=1000.0, level=-20.0)
    f0 = _tone_freqs(sw)[0]
    img = _planted("image:1000", sw, 5, [(f0, 0.08), (RATE - f0, 0.01)], seed=2)
    res = M.images(_inp({"t20": t20, "image:1000": img}, l1_dbfs=0.0))
    _readable(res)
    for ch in "LR":
        wide = _get(res, "images:1000", ch)
        narrow = _get(res, "imageNarrow:1000", ch)
        assert wide.bound is None and abs(wide.value - (-20.0)) < 0.05, (ch, wide.value)
        assert narrow.bound is None and abs(narrow.value - (-20.0)) < 0.05, (ch, narrow.value)


def _mod_with_spur_in_the_reference_band():
    """[AES17 6.3.6]'s pair planted with 400 mV at 41 Hz, 100 mV at 7993 Hz, 1 mV at the lower sideband, and 100 mV
    at 7992 Hz inside the 40 Hz band at the upper fundamental: that band holds twice the carrier's power."""
    mod = _sig("pair", params={"name": "mod"})
    lo_f, hi_f = _tone_freqs(mod)
    periods = 2
    secs = periods * mod.period / RATE
    return _planted("pair:mod", mod, periods, [(lo_f, 0.4), (hi_f, 0.1), (hi_f - lo_f, 1e-3),
                                                (_whole(7992.0, secs), 0.1)])


def test_the_analyzers_modulation_baseline_is_on_the_readings_reference():
    # the loopback baseline is each sideband in dBc of the upper carrier; the reading is re the level in the 40 Hz
    # band at the upper fundamental, here 3.01 dB over the carrier. The analyzer's two sidebands at -125 dBc each are
    # -125 + 3.01 dB re the carrier, so -125 dB re that band
    from dac.capture import characterisation_from
    p = _mod_with_spur_in_the_reference_band()
    cz = characterisation_from({"imdBaseline": [{"range": p.capture.input_range, "underDb": u,
                                                 "L": {"41": -125.0}, "R": {"41": -125.0}}
                                                for u in (0.0, 10.0, 20.0, 30.0)]})
    res = M.mod_dist(_inp({"pair:mod": p}, l1_dbfs=0.0, analyzer=cz.to_json()))
    _readable(res)
    for ch in "LR":
        own = _get(res, "modDistAnalyzer", ch)
        assert abs(own.value - (-125.0)) < 0.05, (ch, own.value)
        assert abs(res.record["modDist"][ch]["analyzerDb"] - (-125.0)) < 0.05
        assert any("band at the" in n for n in own.notes), own.notes


def _short(p, fs):
    """The part as if captured at fs: the capture's reach 0.45 of it (dac.filters.highpass_top)."""
    return dataclasses.replace(p, capture=dataclasses.replace(p.capture, fs=fs))


def test_the_modulation_reference_band_beyond_the_captures_reach_is_not_read():
    # a capture at 17 kHz reaches 7.65 kHz, under the 40 Hz band at 7993 Hz: no ratio, and the reason given
    p = _short(_mod_with_spur_in_the_reference_band(), 17000)
    res = M.mod_dist(_inp({"pair:mod": p}, l1_dbfs=0.0))
    _readable(res)
    for ch in "LR":
        r = _get(res, "modDist", ch)
        assert r.is_dash and "beyond the capture's" in r.reason, (ch, r.words())


def test_the_image_reference_short_of_the_band_edge_departs():
    # the reference captured at 44.1 kHz: its sum reaches 19.8 kHz, short of the 20 kHz band-edge the standard
    # low-pass passes [AES17 5.2.5, 6.6.7]; the shortfall is a departure on every image reading
    ref = _sig("sine", freq=997.0, level=-20.0)
    t20 = _short(_planted("t20", ref, 1, [(997.0, 0.08), (3500.0, 0.06)]), 44100)
    sw = _sig("sine", freq=1000.0, level=-20.0)
    f0 = _tone_freqs(sw)[0]
    img = _planted("image:1000", sw, 5, [(f0, 0.08), (RATE - f0, 0.01)], seed=2)
    res = M.images(_inp({"t20": t20, "image:1000": img}, l1_dbfs=0.0))
    _readable(res)
    for ch in "LR":
        wide = _get(res, "images:1000", ch)
        assert any(d.startswith("AES17 5.2.5: the reference") and "20 kHz" in d for d in wide.departures), \
            wide.departures
