# Mockup v1, 9 Nov 2026

> **History, November 2026.** This page is left as it was written. Its figures, names and layout are of that time, and
> some were corrected later. It mentions a "tube-bench trial", which is not in this repository, and an "issue #2", which it does not link.
> The app's window is in `app/ui/`; see [mockup/README.md](../README.md).

The first clickable mockup of the main window, saved as published on the design canvas
https://claude.ai/artifact/6kVtgujySpESdefobDXME2 (version 1794285207-03c2). On the canvas it stays as the page "v1".

| File | What it is |
|---|---|
| `Main.dc.html` | the artboard: a Design Component page, which renders inside the canvas (the canvas supplies `support.js`) |
| `canvas.json` | the canvas index as it was |
| `mockup_data.json` | the plot data the artboard loads (uploaded to the canvas as `/_blob/7e71c5dbfe938f241f5b29a82efd5844`) |

The data is real, from the QA403 over USB: the 1 kHz 0 dBV loopback (128k, Hann) from the tube-bench trial, and a
silent floor capture on the 0 dBV range. Spectra are reduced to 640 log-spaced columns, each holding the maximum
and minimum of its FFT bins in tenths of a dB; the waveform is 10 ms in millivolts.

Owner's verdict: "GUI looks great." v2 follows the Audio Precision APx500 layout (issue #2).
