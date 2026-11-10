# Mockup v2, 9 Nov 2026: Audio Precision-style layout

The second mockup, published on the same design canvas as v1
(https://claude.ai/artifact/6kVtgujySpESdefobDXME2, version 1794291022-818f), on the page "v2". v1 stays on its own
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
| `mockup_v2_data.json` | the data it loads (uploaded to the canvas as `/_blob/e607ca3de39d5b0a59345e20a3b08dbd`) |

Two channels throughout: every reading has a row per channel, plus channel match and crosstalk; the graphs draw both
channels; the signal path, wiring list, hookup check and guide describe both. Defaults match the hookup the data came
from: balanced output and input, both channels.

Every graph and reading is real data from the QA403 over USB, 9 Nov 2026:

| In the mockup | Source |
|---|---|
| Level & distortion, frequency response, THD+N vs frequency and vs level, both channels | `captures/2026-11-09_balanced_stereo` (21:51, balanced stereo loopback through the driver) |
| Noise & hum, and its waveform | the same hookup, settled floor (`noise_settled.npz`, 21:53) |
| Film-strip overlays | the unbalanced left-only loopback at 21:01 (`captures/2026-11-09_loopback_sweeps`) and the tube-bench trial at 19:57 |
| Calibration table | the analyzer's calibration page (`tests/data/calibration_1234_ABCD.bin`) |

Not real: the sequence's timing (it plays back the stored results at about one per second; the durations shown are
the analyzer's own), and the report and demo-mode buttons, which only say what the app would do.
