# Mockup v2, 9 Nov 2026: Audio Precision-style layout

The second mockup, published on the same design canvas as v1
(https://claude.ai/artifact/6kVtgujySpESdefobDXME2, version 1794287671-7895), on the page "v2". v1 stays on its own
page, unchanged (`../v1`).

Layout, after the APx500: a navigator on the left (analyzer, signal path, a checklist of measurements); Bench and
Sequence modes; the selected measurement's settings above its readings and graph; filter menus beside the meters;
draggable limit lines with PASS/FAIL; a film strip of runs that can be opened or overlaid; a Sequence table with
limits, verdicts and report buttons; an Analyzer page with the calibration read from the QA403 and a demo mode. The
guide, the plain-words explanations, Explain mode and the hookup check carry over from v1.

| File | What it is |
|---|---|
| `MainV2.dc.html` | the artboard (a Design Component page; it renders inside the canvas, which supplies `support.js`) |
| `canvas.json` | the canvas index with both pages |
| `mockup_v2_data.json` | the data it loads (uploaded to the canvas as `/_blob/0d8031cb70b90baca14af78783ece6a1`) |

Every graph and reading is real data from the QA403 over USB, 9 Nov 2026:

| In the mockup | Source |
|---|---|
| Level & distortion (spectrum, readings for each filter), frequency response, THD+N vs frequency, THD+N vs level | `captures/2026-11-09_loopback_sweeps` (21:01, through the driver) |
| Film-strip overlay "trial 19:57" | tube-bench `captures/2026-11-09_qa403_usb_trial` (run 1) |
| Noise & hum | a silent 0 dBV-range capture at 20:19 (also v1's) |
| Calibration table | the analyzer's calibration page (`tests/data/calibration_1234_ABCD.bin`) |

Not real: the sequence's timing (it plays back the stored results at about one per second; the durations shown are
the analyzer's own), and the report and demo-mode buttons, which only say what the app would do.
