"""The check values of [design Appendix B], each once. Tests read them from here and assert them with a stated
tolerance; where the design's text quotes one, it is a copy of this.

Units are in the key's name (_db, _dbfs, _dbc, _hz, _pct, _ns); a tuple holds the values in the order the appendix
gives them. The five truncation rules carry the appendix's own words beside their values, so the meaning of "near" and
"level unchanged" stays where it was written. Each value was recomputed for the design from first principles; where a
publication gives the same figure or the formula it comes from, it is cited beside it."""
from __future__ import annotations

from typing import Any, Dict

B: Dict[str, Any] = {
    # A full-scale sine over triangular-dithered 16-bit noise, to half the rate: 6.02 N - 3.01 [Dunn AN-5 p.109]
    "tpdf_sine_snr_16_db": 93.32,
    # Dithered 16-bit silence, 20 Hz to 20 kHz, by sample rate. [Dunn AN-5 p.110] tabulates -93.73, -94.10 and
    # -97.11 dB FS for DC to 20 kHz from the rounded 3.01 and 6.02; these are the exact arithmetic from 20 Hz, 0.02 dB
    # lower
    "dither_silence_16_dbfs": {44100: -93.75, 48000: -94.12, 96000: -97.13},
    # A 16-bit dithered signal as a perfect DAC's output, by [AES17 6.4.1]: unweighted, and CCIR-RMS with no notch and
    # with notches of Q 1.2, 1.41 and 3 (the range [AES17 5.2.8] allows)
    "dr16": {
        44100: {"unweighted": 93.75, "ccir_none": 92.08, "ccir_q1.2": 92.25, "ccir_q1.41": 92.21, "ccir_q3": 92.12},
        48000: {"unweighted": 94.12, "ccir_none": 92.44, "ccir_q1.2": 92.62, "ccir_q1.41": 92.58, "ccir_q3": 92.49},
    },
    # The 468 network against 1 kHz: its theoretical response [BS.468-4 §1, Fig. 1a], which [BS.468-4 Table 1] rounds
    # to +5.6 and +12.2 dB
    "w468_db": {2000: 5.629, 6300: 12.217},
    # White noise, 20 Hz to 20 kHz, weighted against unweighted [design errata E13], from the program's own curves.
    # [Dunn AN-5 p.104] tabulates 7.01, 1.39 and -2.33 dB for a measured source (its unweighted reading -0.07 dB)
    "white_weighted_db": {"468": 7.30, "ccir": 1.67, "a": -2.05},
    # A quasi-peak detector on TPDF dither noise, over RMS [Dunn AN-5 p.104] (the design cites p.103, the page before):
    # not recomputed, and its band is to be established before it is tested (see NOT_TESTED)
    "qp_over_rms_db": 4.65,
    # The J-test [Dunn & Dennis 1994 §2.6]: the tone; the lines at the tone +-250 Hz at 24 bits and in the 16-bit form
    # (the program's adaptation, [design 5.3]); that form's 250 Hz line
    "jtest": {"tone_dbfs": -3.01, "lines24_dbc": (-172.0, -172.2), "lines16_dbc": (-123.8, -124.1),
              "line250_16_dbfs": -94.2},
    # Jitter to sidebands: each sideband J w / 4 of the tone for sinusoidal jitter of peak-to-peak J [Dunn AN-5 p.23,
    # eq. 8; Dunn 1992 §3.2, eq. 1]
    "jitter": {
        # 3.5 ns RMS on 12 kHz: the pair (eq. 8 summed over both; [Dunn AN-5 p.23, eq. 9] approximates it as -71.5)
        "rms3n5_12k_pair_db": -71.6,
        "pp500p_20k_each_db": -96.1,          # 500 ps peak-to-peak on 20 kHz: each, [Dunn 1992 §3.2]'s own example
        # 5 ns peak-to-peak on 12 kHz: each; [Dunn & Dennis 1994 §3.3.1] gives the same by its model 1
        "pp5n_12k_each_db": -80.51,
        # 12 ns peak-to-peak on 12 kHz: each; [Dunn & Dennis 1994 §3.3.2] gives the same by its model 1
        "pp12n_12k_each_db": -72.9,
        # going with their own frequency [Dunn AN-5 p.28, eq. 11], 5 ns p-p at 4.9 kHz on 12 kHz: below, above;
        # [Dunn & Dennis 1994 §3.3.1] tabulates 85.10 and 77.53 dB down by its model 2
        "own_freq_5n_4k9_12k_db": (-85.1, -77.5),
        # 1 ns RMS against noise at 1 MHz: 20 log10(2 pi f J), the design's own arithmetic; [Dunn AN-5 p.25] works
        # the same example to -44 dB
        "rms1n_noise1MHz_db": -44.0,
    },
    # Peaks between samples at a quarter, a sixth and an eighth of the rate [design 5.3, 10.2]: 1/cos(pi/4),
    # 1/cos(pi/6), 1/cos(pi/8) in dB, every sample at full scale
    "peaks_between_db": {4: 3.01, 6: 1.25, 8: 0.69},
    # A 3 kHz tone at 48 kHz, crest midway between samples: this much low by samples, 20 log10 cos(pi 3/48);
    # [Dunn AN-5 p.40] works the same example to -0.17 dB FS
    "crest_3k_48k_low_db": 0.17,
    # Window noise bandwidths in bins, NENBW [Heinzel 2002, eq. 21]: Hann 1.5000 and the four-term Blackman-Harris
    # ("BH92") 2.0044 as [Heinzel 2002, Table 2] lists them; Blackman (0.42, 0.5, 0.08), which the table lacks, by the
    # same equation. The amplitude factors: 1/sqrt(noise bandwidth in bins), as [design Appendix B] gives them (not the
    # coherent gain, the window's mean, which is 0.42 for Blackman)
    "nbw_bins": {"hann": 1.5000, "blackman": 1.7268, "blackmanharris": 2.0044},
    "amp_factor": {"blackman": 0.7610, "blackmanharris": 0.7063},
    # De-emphasis, 50/15 us: the response of a pole at 50 us and a zero at 15 us, the design's own arithmetic
    "deemphasis_db": {1000: -0.37, 20000: -9.49},
    # A reading near the analyzer's own, at a three-times margin [AES17 5.2.11]: as vectors, the DAC's own lies up to
    # 20 log10(1 + 1/3) over and 20 log10(1 - 1/3) under the reading [design 11.2]
    "near_own_db": (2.50, -3.52),
    # Ripple of 0.05 dB peak-to-peak as echoes: a pre- and post-echo pair, each 20 log10(10^(ripple/80) - 1), which
    # [Dunn AN-5 p.94] rounds to -57 dB; a single echo making the same ripple, 6 dB larger (the design's arithmetic)
    "ripple_echo_db": {"pair_each": -56.8, "single": -50.8},
    # A path that keeps N bits, by its rule: what the three signals of [design 6.2]'s third way show. "offset" is the
    # low-bits sine on its offset [Dunn AN-5 p.137], "plain" the same with no offset, "sublsb" the sub-LSB tone. Levels
    # at N = 16; the five rules' outcomes are the design's own computation.
    "truncation": {
        "floor": {
            "words": "Tone dithered for N + 1 bits: even harmonics (second, fourth, sixth near −113 dBFS at N = 16), "
                     "tone's level unchanged. Low-bits sine on its offset: silence; with no offset: pulses. "
                     "Sub-LSB tone: a square wave",
            "harmonics": "even", "levels_dbfs": {2: -113.0, 4: -113.0, 6: -113.0}, "levels_near": True,
            "tone_shift_db": 0.0, "offset": "silence", "plain": "pulses", "sublsb": "square",
        },
        "nearest-up": {
            "words": "By nearest, ties upward: Even harmonics, level unchanged. On its offset: pulses; no offset: "
                     "silence. Sub-LSB tone: gone",
            "harmonics": "even", "levels_dbfs": {}, "levels_near": False,
            "tone_shift_db": 0.0, "offset": "pulses", "plain": "silence", "sublsb": "gone",
        },
        "nearest-even": {
            "words": "By nearest, ties to even (the default of floating-point arithmetic): Odd harmonics (third "
                     "−102.5, fifth −117.9 dBFS at N = 16), tone 2.0 dB low. On its offset: pulses; no offset: "
                     "silence. Sub-LSB tone: gone",
            "harmonics": "odd", "levels_dbfs": {3: -102.5, 5: -117.9}, "levels_near": False,
            "tone_shift_db": -2.0, "offset": "pulses", "plain": "silence", "sublsb": "gone",
        },
        "nearest-away": {
            "words": "By nearest, ties away from zero: Odd harmonics (third −104.1, fifth −114.3 dBFS), tone 2.0 dB "
                     "high. On its offset: pulses; no offset: silence. Sub-LSB tone: gone",
            "harmonics": "odd", "levels_dbfs": {3: -104.1, 5: -114.3}, "levels_near": False,
            "tone_shift_db": 2.0, "offset": "pulses", "plain": "silence", "sublsb": "gone",
        },
        "toward-zero": {
            "words": "Toward zero: Odd harmonics (third −104.1, fifth −114.1 dBFS), tone 2.6 dB low. Both members of "
                     "the pair: silence. Sub-LSB tone: gone",
            "harmonics": "odd", "levels_dbfs": {3: -104.1, 5: -114.1}, "levels_near": False,
            "tone_shift_db": -2.6, "offset": "silence", "plain": "silence", "sublsb": "gone",
        },
        # The same tone dithered for N bits: no harmonics under any rule [Dunn AN-5 pp.124-125]
        "n_dither": "no harmonics",
        # At N = 24, floor: even harmonics near this
        "floor_24_even_dbfs": -160.7,
    },
    # The sub-LSB tone (-110 dBFS) through a path that floors to 16 bits: a square wave near this level, its third
    # harmonic this far lower ([design 6.2], word length, a second way; the design's own computation)
    "sublsb_floored": {"tone_dbfs": -94.2, "third_below_db": 9.6},
    # DSD levels, against 0 dB SA-CD, a sine of peak 0.5 of full modulation [SA-CD Part 2 D.2]
    "dsd": {
        "plus310_sacd_db": 3.10,          # 20/28 modulation [SA-CD Part 2 D.3.1]
        "full_mod_sacd_db": 6.02,         # full modulation: 20 log10(1 / 0.5)
        # the second idle line is under 20 kHz for inputs under this % ... ([design 5.5]: idle-tone lines at multiples
        # of the input times half the rate)
        "idle2_under_pct": 0.709,
        "idle2_re_full_db": -43.0,        # ... which is this, re full modulation
        # a 328-bit cycle at DSD64: the limit cycle of [Lipshitz & Vanderkooy 2001 §2], 2 822 400 / 328 Hz
        "cycle328_hz": 8604.9,
        "pm1_over_0sacd_db": 9.03,        # a +-1 stream over a 0 dB SA-CD sine: 10 log10(1 / 0.125)
    },
    # The linear model's figure for a pure differencing shaper, NTF = (1 - z^-1)^5 [Reiss 2008, eq. 24] (a reference,
    # not a bound for every loop of the order), fifth order, DSD64, sine at full modulation: in 20 kHz, in 22.05 kHz
    # [design 5.5], the design's own computation with the quantiser's error taken as the step squared over 12
    "linear_ceiling_5th_dsd64_db": {"20k": 165.8, "22k05": 161.1},
    # The analyzer against a DAC of 2 V and of 4 V (noise -116.0 dBV on the 0 dBV range, [design 2.2]): dynamic range at
    # which the two are equal, and the highest the three-times rule [AES17 5.2.11] verifies
    "analyzer_vs_dac": {2.0: (122.0, 112.5), 4.0: (128.0, 118.5)},
    # Between blocks of 0.17 s, 997 Hz, 2 V DAC: at full level; at -60 dB from the analyzer's noise alone; with a DAC of
    # 110 dB; at -80 dB; a 41 Hz tone at -40 dB. The scatter formula of [design 7.3], the program's own
    "between_blocks_ns": {"full": 0.006, "m60_analyzer": 2.2, "m60_dac110": 8.9, "m80": 22.0, "41hz_m40": 5.3},
}

# The analyzer's own noise on the 0 dBV range that "analyzer_vs_dac" rests on ([design 2.2], the unit measured on the
# bench; [QA403 sheet p.3] states -115 dBV). A property of one unit, kept here only as the input of that check value;
# the program measures its own unit [design 7.6].
ANALYZER_VS_DAC_NOISE_DBV = -116.0

# Values [design Appendix B] gives that are not tested, with the reason. (The page given in the reason below is the
# design's; the figure is on [Dunn AN-5 p.104].)
NOT_TESTED: Dict[str, str] = {
    "qp_over_rms_db": "from Dunn p.103, not recomputed; its band is to be established before it is tested",
}
