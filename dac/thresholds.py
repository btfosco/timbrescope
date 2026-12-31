"""Every threshold, starting value and default of the DAC measurements, each once, with its source beside it.

A primary source is cited where the number comes from one ([AES17 6.2.1], [SA-CD Part 2 D.3.1], [DoP 1.1 §4]); the
design section that adopts it is cited as [design n]. "Starting value (15.2)" marks a number [design 15.2] sets from
bench work still to be done (the phrase is kept in that form beside each such number: tests/test_dac_model.py looks
for it): the code uses it now and the default changes when the bench says so; it is never repeated as a literal
elsewhere. A number that is a judgement of the program's own, with no source, is said to be."""
from __future__ import annotations

import math

# --- Input ranges [design 7.2] -------------------------------------------------------------------------------------------
RANGES_DBV = (0, 6, 12, 18, 24, 30, 36, 42)     # [QA403 sheet p.1, "Dynamic Range"]: eight input ranges, 0 to +42 dBV in 6 dB steps; [design 2.2, 7.2]
ATTENUATOR_FROM_DBV = 24                        # [QA403 sheet p.2, "Input Full Scale"]: +18 dBV with the attenuator off, so it comes in from the next range up; [design 2.2, 7.2 item 5]
RANGE_CLIP_ABOVE_NAME_DB = 0.5                  # [design 7.2 item 1]: a range clips at its name plus this; starting value (15.2), set from 7.6 on the unit
RANGE_SPARE_DB = 1.0                            # [design 7.2 item 1]: the lowest range that holds the peak with a decibel to spare; the design's own rule
HARMONICS_RANGE_MAX_UNDER_DB = 20.0             # [design 7.2 item 1]: harmonics never read from a range the tone sits more than this under; the design's own rule
REREAD_LEVEL_TOL_DB = 0.06                      # [design 7.2 item 3]: two readings on the first range agree in level; starting value (15.2), set from B2
REREAD_HARMONIC_TIMES_NOISE = 3.0               # [design 7.2 item 3]: a harmonic re-read agrees within three times the noise in its bin, as vectors; starting value (15.2), set from B2
LOOPBACK_TOL_DB = 1.0                           # [design 7.2 item 4]: the tolerance of the analyzer's loopback figure; [design 15.2] gives no starting value (the spread of B1's three pairs), so this is the program's assumption until B1
THREE_TIMES_DB = 20.0 * math.log10(3.0)         # [AES17 5.2.11, Table 2 NOTE (1)]: equipment three times better than what it verifies, 20 lg 3 = 9.54 dB; applied in [design 5.5, 7.2, 11.2], and the one margin by which a harmonic is limited by the analyzer, against the larger of the difference between ranges and the loopback [design 7.2 item 4] (in place of the design's own, larger figure there, so that the standing and the note never disagree)
VECTOR_RANGE_DB = 20.0                          # [design 11.2; AES17 5.2.11]: a verified single harmonic is given the range the DAC's own lies in while what adds to it as a vector (the analyzer's harmonic, and a DSD stream's own line or its bound) totals more than a tenth of the reading in amplitude, which for one line is less than this many dB under it. At the three-times margin the DAC's own may lie 3.52 dB under to 2.50 dB over the reading; at a tenth, within about 1 dB (0.92 dB under to 0.83 dB over), so nothing is added; the program's own rule

# --- Records and block checks [design 7.3], the gate [design 8.4], signals with no strong tone [design 8.5] ------------
# The block checks, the gate and the pilots are the program's own methods; none of these numbers has a publication.
BLOCK_SCATTER_TIMES = 6.0                       # [design 7.3]: a block's phase step stands out at six times the predicted scatter; starting value (15.2), set from B6, B13
BLOCK_FLOOR_S = 5e-9                            # [design 7.3]: ... with a floor of 5 ns; starting value (15.2), set from B6, B13
SINGLE_CLOCK_SPAN_S = 1e-9                      # [design 7.3]: the loopback self-check, one clock: block timings span less than this
GATE_EXCESS_MAX_S = 100e-9                      # [design 8.4]: the largest excess scatter the gate lets through (setting dac.gateExcessNs); starting value (15.2), set from B6, B13
GATE_MARGIN_DB = 10.0                           # [design 8.4]: the gate's margin (setting dac.gateMarginDb); starting value (15.2), set from B6, B13
GATE_MIN_SEEN = 0.6                             # [design 8.4]: with 60 blocks, nothing under 0.6 of the predicted scatter
WEAK_TONE_SCATTER_S = 10e-9                     # [design 8.5]: a tone whose predicted scatter is over this is too weak to time
PILOT_DRIFT_SHARE = 1.0 / 2.0                   # [design 8.5], the program's assumption ([design 8.5] gives no factor): "the drift between the two as its bound" taken as the timing by which a ratio that moved from the first pilot's value to the second's in one step departs from the straight line between them at the second pilot, where the pilots' check reads it [design 7.3]: a step just after the first pilot or just before the second leaves up to 1/2 of (the change in ratio x the gap); a step half way leaves 1/8 at the middle and none at the second pilot, and a ratio that moves steadily departs less

# --- Waiting [design 7.4] ------------------------------------------------------------------------------------------------
STEADY_LEVEL_DB = 0.01                          # [design 7.4]: steady from block to block, level within this; starting value (15.2), set from B3, B9
STEADY_BLOCKS = 3                               # [design 7.4]: ... over three blocks running; starting value (15.2), set from B3, B9

# --- Two methods [design 8.6, Decision 16] and the tolerances across clock offsets [design T3] ---------------------------
METHODS_TOL_DB = 0.5                            # [design 8.6, Decision 16]: the two methods agree within this; starting value (15.2), set from B10
METHODS_MIN_OVER_NOISE_DB = 20.0                # [design 8.6, Decision 16]: ... on a line this far or more over the noise in its lobe; starting value (15.2), set from B10
OFFSET_TOL_TONE_DB = 0.01                       # [design T3, 13.3]: a tone's level across clock offsets; starting value (15.2), set from B10
OFFSET_TOL_HARMONIC_DB = 0.5                    # [design T3, 13.3]: a harmonic at -120 dBc across clock offsets; starting value (15.2), set from B10
OFFSET_TOL_NOISE_DB = 0.1                       # [design T3, 13.3]: noise across clock offsets; starting value (15.2), set from B10

# --- Path checks [design 6.2]: the program's own, but for the toggle signal's rule -------------------------------------
LEVEL_CONFIRM_MAKER_DB = 1.0                    # [design 6.2, level]: within this of the maker's figure is "confirmed"; starting value (15.2), set from the first DACs
LEVEL_CONFIRM_EARLIER_DB = 0.05                 # [design 6.2, level]: within this of the same DAC's earlier run; starting value (15.2), set from the first DACs
LEVEL_REPEAT_MINUTES_DB = 0.1                   # [design 7.3, last bullet]: a reading repeats to 0.1 dB over minutes [bench]; a starting value, the bench's
LEVEL_EARLIER_DOUBT_TIMES = 3.0                 # [design 15.2, the row for 7.2 item 3]: two readings may differ by three times their repeatability; the program's own reading applies it to an earlier run [design 6.2, level]: a difference past LEVEL_CONFIRM_EARLIER_DB but within this many times LEVEL_REPEAT_MINUTES_DB is "cannot tell", not "failed" [design 0, rule 2]; a starting value
TOGGLE_DROP_DB = (3.0, 9.0)                     # [AES17 6.7.3 b]: a fall of less than 3 dB means the bit is not in use; [design 6.2] adds the upper limit, 9 dB (an ideal bit gives about 6), so a fall much larger is not taken as a bit either
WORDLEN_FROM_BITS = 12                          # [AES17 6.7.3 b]: the generator's word length starts at 12 bits and rises one bit at a time; [design 5.3, 6.2]

# --- DSD modulators [design 5.5] -----------------------------------------------------------------------------------------
MOD_STATE_WATCH_TIMES = 4.0                     # [design 5.5]: the watch on the filter state, four times the largest seen at the profile's highest level; starting value (15.2), set from the profile's own characterisation

# --- Resampling [design 8.2]: the program's own resampler ----------------------------------------------------------------
RESAMPLER_REACH = 160                           # [design 8.2]: input samples either side; the design's starting value, raised until the acceptance below is met
RESAMPLER_ATTEN_DB = 160.0                      # [design 8.2]: the Kaiser window designed for this; the design's starting value
RESAMPLER_ACCEPT_DBC = -150.0                   # [design 8.2] acceptance: nothing above this away from a 20 kHz tone at every offset
RESAMPLER_FLAT_DB = 0.001                       # [design 8.2] acceptance: flat within this to the top of the band in use
OFFSETS_PPM = (0, 0.01, -0.01, 0.1, -0.1, 1, -1, 50, -50, 200, -200, 1000, -1000, 37.3, -123.7)   # [design 13.3, T3]: clock offsets tried, round and not

# --- Capture, bands and levels [design 7.1, 9.1; AES17 4.3, 6.2.1, 6.4.1] -------------------------------------------------
CAPTURE_RATE_DEFAULT = 192000                   # [design 7.1]: the capture rate unless a setting says otherwise
UPPER_BAND_EDGE_HZ = 20000.0                    # [AES17 4.3]: the upper band-edge frequency at 44.1 and 48 kHz (a maker may state another at other rates)
L1_THDN_DB = -40.0                              # [AES17 6.2.1 a; design 9.1]: maximum input level, where THD+N reaches this
L1_SHORTFALL_DB = 0.3                           # [AES17 6.2.1 b; design 9.1]: ... or the output's rise falls this short of the test level's
DR_DOWN_DB = 60.0                               # [AES17 6.4.1]: dynamic range is read on a 997 Hz tone this far under the maximum input level
AES17_NOTCH_Q = 3.0                             # [AES17 5.2.8; design Decision 8]: the notch's Q (the standard allows 1.2 to 3)
GUARD_HZ = 12.0                                 # [design 7.3]: the guard round a tone, fixed in hertz; the design's own figure

# --- Test files' audible header [design 4.3]: the program's own layout ------------------------------------------------------
PILOT_HZ = 997.0                                # [design 4.3]: the pilot tone, at AES17's reference frequency [AES17 3.12.1]
PILOT_DBFS = -20.0                              # [design 4.3]: its level
PILOT_S = 1.0                                   # [design 4.3]: its length
HEADER_TONES_HZ = (1200.0, 1600.0, 2000.0, 2400.0)   # [design 4.3]: the header's symbol tones
HEADER_SYMBOL_S = 0.1                           # [design 4.3]: one symbol's length
HEADER_SYMBOLS = 8                              # [design 4.3]: symbols in a header
HEADER_IDLE_S = 0.5                             # [design 4.3]: silence after the header

# --- Interference the analysis keeps apart [design 5.1, 8.3] -----------------------------------------------------------------
MAINS_HZ = (50.0, 60.0)                         # [design 5.1, 8.3]: the mains frequencies
MAINS_ORDERS = 5                                # [design 5.1]: multiples of the mains kept clear, up to the fifth
MAINS_CLEAR_BINS = 3                            # [design 5.1]: a period read by averaging keeps the mains and USB lines more than this many bins of the averaged record clear of its own bins; the design says "a few", three is the program's choice
USB_FRAME_HZ = (1000.0, 8000.0)                 # [design 5.1, 8.3]: the USB frame rates

# --- DSD levels and formats [design 5.4, 5.5; SA-CD Part 2 Annex D; DoP 1.1] ---------------------------------------------------
DSD_SACD_REF_AMP = 0.5                          # [SA-CD Part 2 D.2]: 0 dB SA-CD is a sine of peak 50 % of the theoretical maximum DSD level
DSD_MOD_LIMIT = 20 / 28                         # [SA-CD Part 2 D.3.1]: the largest DSD modulation level, 20/28 (+3.10 dB SA-CD); the annex writes the level (28 - 2N)/28 for N ones in 28 bits, [design 5.4] (2N - 28)/28: the same magnitude
DSD_LONG_TERM_DB = 1.51                         # [SA-CD Part 2 D.3.2]: the largest long-term average modulation level (L-Level), dB SA-CD
DSD_HF_LIMIT_SACD_DB = -20.0                    # [SA-CD Part 2 D.4]: signal plus noise from 40 to 100 kHz at most the RMS of a sine of this peak level, dB SA-CD
DSD_SEEN_OVER_FLOOR_DB = 10.0                   # [design 5.5]: a stream's tone, harmonic or line is "seen" when it stands this far over the local shaped floor; [design 15.2] gives no value, so this is the program's assumption (a lone bin of noise exceeds its mean by 10 dB with probability e^-10)
DSD_LONG_TERM_S = 1.0                           # The L-Level's averaging. [SA-CD Part 2 D.3.2] defines a meter: the modulation level peak-held with a 258 ms slow-down, then low-pass filtered with a 64 ms time constant. The program departs from it: a running mean of power over this length, an assumption of its own
DSD_LONG_TERM_STEP_S = 0.05                     # ... stepped in blocks of this length; an assumption likewise
DSD_FADE_S = 0.05                               # [design 5.5]: a DSD signal fades in and out over at most this; the design takes it from the SA-CD specification's Annex A, which is not among the local copies of that specification
DSD_SILENCE_BYTE = 0x69                         # [DSDIFF 1.5 §1.2, "Silence Pattern"]: every channel byte the same, four ones and four zeros; which such byte is the program's choice; [design 4.4]
DOP_MARKERS = (0x05, 0xFA)                      # [DoP 1.1 §2]: the marker bytes, alternating from one sample to the next
DOP_LOCK_MARKERS = 32                           # [DoP 1.1 §4]: consecutive markers on all channels before a receiver switches to DSD
DOP_WORD_BITS = 24                              # [DoP 1.1 §2]: a word is an 8-bit marker over 16 DSD bits, so it needs a 24-bit stream
DSD_RATES = (2822400, 3072000, 5644800, 6144000, 11289600, 12288000, 22579200, 24576000, 45158400, 49152000)   # [design 4.4, 12.2]: multiples of 2.8224 and 3.072 MHz, DSD64 to DSD1024 in both families; [DoP 1.1 §3] carries the higher rates by raising the PCM rate, here as far as DSD512 (dac.sink.base.DOP_CARRIER_MAX_HZ)

# --- Readings ----------------------------------------------------------------------------------------------------------------
ACQUISITION_S_DEFAULT = 1.4                            # [design 8.4]: a reading's length, seconds (the 1.4 s record)
READ_S_DEFAULT = ACQUISITION_S_DEFAULT                 # (its name before 0.23.0, kept for code that names it so)
