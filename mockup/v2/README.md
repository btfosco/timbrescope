# Mockup v2, 9 Nov 2026: Audio Precision-style layout

> **History, November 2026.** This page is left as it was written. Its figures, names and layout are of that time, and
> some were corrected later. It mentions a "tube-bench trial" that is not in this repository. The
> app's window is in `app/ui/`; see [mockup/README.md](../README.md).

The second mockup, published on the same design canvas as v1
(https://claude.ai/artifact/6kVtgujySpESdefobDXME2, version 1794303009-c8bf), on the page "v2". v1 stays on its own
page, unchanged (`../v1`).

Layout, after the APx500: a navigator on the left (analyzer, signal path, a checklist of measurements); Bench and
Sequence modes; the selected measurement's settings above its readings and graph; filter menus beside the meters;
a Spectrum / Waveform switch on the level and noise graphs; a signal-path setting for unbalanced or balanced output
and input, with levels at the device and a hookup check that follows the wiring;
draggable limit lines with PASS/FAIL; a film strip of runs that can be opened or overlaid; a Sequence table with
limits, verdicts and report buttons; an Analyzer page with the calibration read from the QA403 and a demo mode. The
guide, the plain-words explanations, Explain mode and the hookup check carry over from v1.

| File | What it is |
|---|---|
| `MainV2.dc.html` | the artboard (a Design Component page; it renders inside the canvas, which supplies `support.js`) |
| `canvas.json` | the canvas index with both pages |
| `mockup_v2_data.json` | the data it loads (uploaded to the canvas as `/_blob/e6d9991a0a0071502822b5142e64973c`) |
| `build_option_data.py` | adds the analysis-option tables and each step's level and ranges to that data, from the raw recordings |

Two channels throughout: every reading has a row per channel, plus channel match and crosstalk; the graphs draw both
channels; the signal path, wiring list, hookup check and guide describe both. Defaults match the hookup the data came
from: balanced output and input, both channels.

Every graph and reading is real data from the QA403 over USB, 9 Nov 2026:

| In the mockup | Source |
|---|---|
| Level & distortion, frequency response, THD+N vs frequency and vs level, both channels | `captures/2026-11-09_balanced_stereo` (21:51, balanced stereo loopback through the driver) |
| Noise & hum, and its waveform | the same hookup, settled floor (`noise_settled.npz`, 21:53) |
| Film-strip overlays | the unbalanced left-only loopback at 21:01 (`captures/2026-11-09_loopback_sweeps`) and the tube-bench trial at 19:57 |
| Calibration table | the analyzer's calibration page (`tests/data/calibration_qa403.bin`) |

Not real: the sequence's timing (it plays back the stored results at about one per second; the durations shown are
the analyzer's own), and the report and demo-mode buttons, which only say what the app would do.

## Version 8: session, options, help, stepped sweeps

- **Session.** A Session page, first in the navigator: a name, what's connected (nothing, a loopback check; or a device
  with its model, serial and tubes), the operator and notes. The navigator, the hookup check and the guide take their
  labels from it instead of a fixed "stereo loopback"; the app can't see the cables, so it never guesses, and after a
  run it checks the result looks like what was stated (a loopback reads 0 dB and the analyzer's own 0.965 ms).
- **Options to match QuantAsylum's application.** Windows: Rectangle, Bartlett, Hamming, Hann, flat top, plus
  Blackman-Harris. FFT 1k to 1M. Averages 2 to 100, power or synchronous. Band presets and a custom band; weighting
  none, A, C, user curve (planned). Fundamental from the generator, the strongest peak or typed; harmonics to the band
  edge, H5 or H10; THD in dB or %. Units dBV, dBu, V, dBr, and external gain. Round to the FFT; two-tone (SMPTE, ITU-R,
  DIN), multitone and white-noise generators, and listen-only (planned). Frequency response: log sweep or stepped, fade,
  length, right input as reference, smoothing, gain / phase / group delay, relative or absolute, the analyzer's delay
  removed or included. Noise: mains 50 or 60 Hz, SNR against a level. Analyzer: generator between runs, the wait after
  a range change, the burst guard.
- **Help on every control.** Each setting has its own (i) with a topic (what it is, how it changes the result, the
  trade-off, a recommendation) and a line under it saying what the current choice does, with real numbers where
  there are some. Topics also cover the toolbar, the sequence table, the hookup check ("why am I asked this?"), the
  film strip, the steps table and the planned measurements; Explain's numbered lines open them.
- **Stepped sweeps.** THD+N against frequency and against level are now stepped frequency and level sweeps, with
  level, gain and output-level views, a stop-on-THD+N limit, dwell, per-step range and FFT, and a table of every step.
  Frequency response can be stepped too: the stepped points from 21:51 sit on the sweep within 0.0001 dB. The engine
  behind it is `qa403/sweep.py`.
- **Real numbers for analysis options.** Window, band, weighting, harmonic limit and units are worked out from tables
  built from the raw recordings (`build_option_data.py`), which reproduce the engine to 0.005 dB. On the 1 kHz
  reference: Hann, Hamming, Blackman-Harris and flat top read THD+N −107.0 to −107.5 dB; Rectangle reads −100.5 dB on
  the right channel (its +9 mV DC was still settling, and the drift leaks without a taper); Bartlett reads −57 dB (its
  skirts spill the tone past the notch). Settings that need a new acquisition are named in the amber note.
- **One measured artefact, explained.** The 20.5 Hz step of the frequency sweep reads 0.8 dB low: the analysis cut the
  tone at the 20 Hz band edge. Fixed in the engine (the fundamental now counts in full at a band edge); the mockup marks
  the point rather than hiding it.

Checked before publishing: the board's logic was run in JavaScriptCore (`osascript -l JavaScript`) against the real
data, 887 renders across every page and option, with no errors, no missing help topic, no NaN, and every template
hole filled.

Version 9: the film strip shows only on the measurement pages, not on Session, Analyzer or Signal path (owner's review).

Versions 10 and 11 (owner's review):
- The stepped sweeps have their own group in the navigator, "Stepped sweeps": Frequency sweep and Level sweep (the
  APx500's stepped frequency and level sweeps), with the planned crosstalk sweep; Intermodulation and the other
  planned tests sit under "Other tests". Each step can now settle, as on the APx500: measured again until two readings
  agree within 0.1 or 0.01 dB, up to five tries (`settle_db` in `qa403/sweep.py`).
- A setting that needs a new run is drawn in the note's amber: its label, its value and the selected button, with a
  "Next run" tag beside it. The note names them and has Undo, which puts back only those settings. Settings the
  readings follow at once (band, weighting, window, units) stay as they are. The Signal path and Analyzer pages show
  the note too, for wiring and sample-rate changes.

Version 12 (owner's review: changing the weighting wasn't marked): every changed setting is marked, in one of two
colours. Amber with "Next run" when it needs a new acquisition; blue with "Applied" when it is worked out from the
recording on show, so the readings already follow it (band, weighting, window, harmonics, units, external gain,
smoothing, the response's reference). Each colour has its own note at the top with its own Undo, and the band and
weighting menus on the reading tiles follow the same colours. Weighting is blue on Level & distortion and Noise, amber
on the stepped frequency sweep (that run kept only unweighted readings). Views and markers aren't marked. The
response's method (log sweep or stepped) is now a next-run setting.

Version 13 (owner's review): the spectrum's markers (Tone, H2 to H5, and the hum lines on Noise & hum) are buttons;
a click opens a card with the frequency and, per channel, the level in dBc, % and the units in use, the share of THD,
and what that harmonic or line usually points to. The cursor stays. The stepped frequency sweep is now the hardware
run of 10 Nov 2026 (captures/2026-11-10_stepped_sweeps): 31 ISO third-octave points 20 Hz to 20 kHz with settling,
gain, phase (at the measured 46.3036-frame delay), THD, THD+N, SNR and H2 to H5 at every step, so its Phase, SNR and
harmonic views show real data, with a "Phase at 20 Hz / 20 kHz" tile; Frequency response's stepped method overlays
those points on Gain and Phase (within 0.0006 dB and 0.02 degrees of the log sweep).
