# Timbrescope

A Mac app for the QuantAsylum QA403 audio analyzer. It talks to the analyzer directly over USB — no Windows, no
virtual machine, no QA40x application — and aims to look and work like a professional instrument while explaining
each measurement to someone who is new to it.

**Status:** the app works end to end on the QA403, and a documented local HTTP API drives all of it
([docs/api.md](docs/api.md)). On a balanced stereo loopback (10 Nov 2026, `captures/2026-11-10_app_api_hw`) it reads
THD+N −107.5 / −107.4 dB at 1 kHz 0 dBV, level within 0.011 dB, flatness −0.004 / +0.015 dB from 20 Hz to 20 kHz, the
analyzer's own noise −112.1 / −112.3 dBV: the same as the driver's scripts of 9 Nov, which agreed with QuantAsylum's
application (level within 0.011 dB, THD+N within 0.1 dB). The plan and progress are in issue #1.

What it measures:

- **Level & distortion**: level, THD, THD+N, SNR, SINAD and ENOB, harmonics to H20 with phase, crosstalk, 1/N-octave
  bands, the waveform with a trigger, the residual, X–Y; live, with peak hold and a recorder.
- **Frequency response**: a log sweep (one or several, averaged, with coherence), stepped tones or noise; gain, phase,
  Bode, group and phase delay, impulse and step (gated if wanted), waterfall, burst decay, harmonics against
  frequency, Nyquist and Nichols; a stored calibration and a correction curve; readings at chosen frequencies.
- **Noise & hum**: band and weighted noise (A, C, 468, ARM, RIAA, a curve of your own), hum lines, density, a
  spectrogram; live.
- **Stepped sweeps** against frequency and level: THD+N, harmonics, gain, phase, with a noise-floor trace, adaptive
  FFT sizes, lists of your own, a parameter stepped across several runs, and levels set at the device's output in
  volts or watts (a quiet probe reads the gain first, so "THD at 1 W into 8 Ω" works on an amplifier).
- **Crosstalk** against frequency (stepped or swept), **output impedance** and damping factor (two loads), a
  device's **input impedance** (a known resistor in series, read at the device's output), **common-mode rejection**, **square and triangle waves** (rise time, overshoot, ringing, tilt), **intermodulation**
  (SMPTE, DIN, CCIF, DIM, tones of your own, multitone; against level or frequency), **maximum output** (the level
  for a given distortion, at one frequency, across the band, or with bursts after CEA-2006), **readings over time**,
  **switching transients**, a **signal generator** (sines, two tones, bursts, AM, FM, noise, a WAV file) and
  **impedance** through a series-resistor jig.
- **Recipes**: a kind of device measured whole, as one job of steps that each set themselves up, ask what they must
  and are graded: built in for the analyzer itself, line stages, power amplifiers and headphone amplifiers, each valve and
  solid-state; copied, changed, or written from nothing. **Ticked runs** and **Repeat** remain.
- **Reading what was measured**: a sentence in plain words over every result and what counts as good; the analyzer's
  own **baseline**, with how far above it a result stands; **hum split from hiss** and what a THD+N is made of; the
  hum by itself over two mains cycles; polarity, the two peaks, the transfer curve's bend; what lies above the audio
  band; **overload recovery** after a burst; the **response into a loudspeaker** worked out from the output impedance;
  runs **side by side** with their differences; **limits on any reading** and limit curves (from a file, a run, typed
  point by point or drawn on the graph); the harmonics as bars; the spectrum on a log or a linear frequency axis; readings taken **by hand**
  (a volume control's tracking, valves in turn); the bench's own **parts with their ratings**, which cap what a run
  may reach.
- **The window**: three arrangements (settings beside the graph or above it), dark and a light rebuilt for contrast,
  Check before Run with the hookup drawn, a list that finds a measurement by any of its settings, fields that take
  1k or 100 mV as written and keep a refused value in view, undo and redo of settings with Defaults on every panel,
  a Guide that can be searched with a first measurement step by step, a menu bar that greys out what would do
  nothing and ticks what is in force, and keys. An analyzer that is unplugged is looked for and comes back by itself.

Around the measurements: projects on disk with every run's recording, overlays, notes and names on runs, notes on
graphs, saved setups per measurement, runs copied between projects, reports (PDF and CSV: every view, results graded
against limits, a contents page, harmonics, runs together and side by side), pictures (carrying the app's mark in a
margin) and WAV files of any run, LTspice simulations
beside the measurements (AC analyses over the response, a transient's harmonics beside the measured ones), suspect
runs marked, and logs that are kept as they grow.

Where the app names a standard (AES17, IEC 60268-3, CEA-2006, ITU-R 468, SMPTE RP 120, DIN 45403) it follows the
method as it is generally described; the standards' own texts have not been checked against it. Its figures are made
"after" the standard and compare with other analyzers' made the same way; they are not a claim of compliance. The help
says where it knowingly departs.

To do, and not done:

- Impedance through the jig has been checked on the simulated analyzer only: its bench checks are still to come.
- Still needing a device on the bench, so run on the simulated analyzer only: output impedance and ticked runs into
  several loads (a device with loads), common-mode rejection (the inputs rewired between passes), and any level set
  at the output of something with gain.
- 384 kHz capture is built (capture only) and tested on the simulated analyzer, but greyed out in the app: QuantAsylum's
  own application shows that rate greyed out, and whether the QA403 supports it is a question still
  with them. Until then the app refuses it and never writes the register that selects it
  (`CAPTURE_384_AVAILABLE` in `app/settings.py` brings the switch back).
- Bench pass of 11 Nov 2026 (balanced stereo loopback, `captures/2026-11-11_*`): everything that runs on a loopback
  has now run on the QA403, at 48, 96 and 192 kHz, with every run's record, CSV, views, recording and a report
  fetched; and a project's raised ceiling was taken to +17.4 dBV (the +18 dBV output range). It found and fixed:
  distortion read from a short response sweep at the bottom of the band (the sweep's own ringing), the multitone and
  noise power ratio read before the inputs' coupling had settled, swept crosstalk reading an input still settling
  from the sweep before, a readings-over-time run exporting a 196-byte "recording". `scripts/bench_pass.py` repeats
  the pass and re-checks each of those.
- Built on 11 Nov 2026 and checked on the loopback where a loopback can show it (`captures/2026-11-11_recipes_baseline_hw`,
  `_hum_hiss_hw`, `_shape_recovery_hw`, `_out_of_band_hw`; `scripts/bench_pass.py` has a section for each): recipes
  and the baseline, hum and hiss, runs side by side, limits and a limit curve, readings by hand, polarity, peaks and
  the transfer curve, the recovery reading on a burst that isn't overloaded, above the audio band at 96 and 192 kHz.
  On the simulated analyzer only, for want of a device: the parts' ratings capping a run, overload recovery of
  something actually overloaded, the response into a loudspeaker (it needs an output impedance run), and the
  device recipes with their loads. The menu bar's keys were checked in the window; its items were not clicked through.
- Built on 12 Nov 2026. Checked on the QA403 on the loopback (`captures/2026-11-12_bench_pass_hw`, the section
  "added" of `scripts/bench_pass.py`): the spectrum on a linear axis with the same readings as on the log one, undo,
  redo and defaults over the API, the mark on a saved picture, a report with two runs side by side, and input
  impedance refused where there is no device. On the simulated analyzer only: input impedance itself (it needs a
  device and resistors; the simulation stands in a 47 kΩ input), a limit curve typed by hand or drawn on the graph, the harmonics as
  bars. The menu bar's greying and ticks were watched in the real window on a demo project, the items read back from
  the menu itself; nobody clicked them. Looking for a lost analyzer has only ever met a simulated unplug.
- The window as a display for the API (12 Nov 2026, `captures/2026-11-12_window_follows_api`): on the QA403, what
  listens only (a noise run and live listening started over HTTP, the outputs off throughout); with tones, runs,
  recipes and the rest, on the simulated analyzer.
- Unfinished, on the branch `merged-title-bar` and off unless asked for: the window's close, minimise and zoom buttons
  in the app's own bar. On macOS 27 the title bar's strip still drew over the bar and presses near the top were
  taken for a window move; `app/titlebar.py` there says what was seen. The window keeps its standard title bar.
- Left out on purpose: simulated devices beyond the demo ones, pushed updates to the window, manual axis ranges,
  microphones, phono, and the QA451.

## How it fits together

| Part | What it is |
|---|---|
| `qa403/` | Python package: the USB driver (registers, calibration, single and continuous streaming, live sessions for Bench mode), the safety layer (output ceiling, hookup confirmation, resting state) and the measurement engine (RMS, THD, THD+N, SNR, frequency response, stepped frequency and level sweeps; all of QuantAsylum's windows, A and C weighting, power and synchronous averaging), checked against QuantAsylum's application |
| `app/` | the Mac app: one controller (settings, projects, runs, jobs, live mode, the hookup check) behind a token-protected local HTTP API; the window (pywebview, `app/ui/`) is a client of that API like any script; matplotlib PNGs and PDF reports |
| `docs/api.md` | how to drive the app from a script or Claude Code; `docs/api-reference.md` lists every endpoint and setting (generated) |
| `scripts/` | `app_api_check.py` (every measurement through the API on a loopback, with a summary), `app_snapshots.py` (pictures of the window), `gen_api_reference.py`, and the hardware checks of the driver |
| `mockup/` | clickable design mockup of the main window |
| `docs/protocol.md` | everything known about the analyzer's USB interface, with sources |
| `tests/` | tests against a simulated analyzer, so most of the code can be checked without hardware; `test_api_audit.py` runs every measurement through the HTTP API and holds every click of the window to a route; `test_every_route.py` calls every route over HTTP |

[tube-bench](https://github.com/btfosco/tube-bench) (bench automation for the tube projects) will use the `qa403`
package for its measurement scripts.

## Safety

- Outputs are silent on connect, on close and after any error. The analyzer is left the way QuantAsylum's application
  starts it: input range +42 dBV (attenuator in), output range −12 dBV, streaming off.
- Output level has a ceiling: 0 dBV (1 V RMS) unless a project raises its own (Project page, up to +17.5 dBV) for a
  device that needs more than 1 V in. A level typed at the generator stays at or under 0 dBV whatever the project
  allows; above it the generator only goes where the device's gain has been measured first (a level set at the
  device's output, the Maximum output search), so the app knows what reaches the inputs. A raised ceiling is part of
  the hookup that has to be confirmed. Levels and the ceiling are the voltage at the device: with a balanced output (OUT+ and OUT−, driven 180° apart) that is twice either leg, so each
  leg plays half.
- A signal plays only after the user has confirmed the hookup, including whether the output is wired unbalanced or
  balanced.
- The driver writes only registers QuantAsylum has published. (The analyzer has a firmware-update mode under another
  USB identity; nothing here should ever get near it.)
- A level set at the device's output (volts or watts) is found with a probe that climbs from 80 dB under the target
  (never above −20 dBV), and is refused if reaching the target would take the generator above the ceiling, or put
  more than 40 V peak on the inputs. Level sweeps stop before a step would put more than that on the inputs.
- Nothing here checks for high voltage. The ±50 V rule and the HVIF jig procedures in tube-bench stay manual.

## Requirements

macOS (tested on Apple silicon), Homebrew `libusb` (`brew install libusb`), Python 3.9 or later for the engine, then
`python3 -m pip install -e .` in this folder. Only one program can hold the analyzer at a time: if Parallels has it,
untick the QA403 under Devices → USB & Bluetooth first.

## The app

Set up once, with Homebrew's Python (`brew install python@3.13`):

    /opt/homebrew/bin/python3.13 -m venv .venv
    .venv/bin/python -m pip install -e ".[app,dev]"

Then:

    .venv/bin/python -m app               # the window, on the QA403 (outputs off until Run and the hookup check)
    .venv/bin/python -m app --demo        # on a simulated QA403: no hardware (Analyzer page: a loopback, a line
                                          # stage, an EL84 or 300B amp, or a feedback loop on its outputs)
    .venv/bin/python -m app --headless    # no window: the API only, for scripts and Claude Code
    .venv/bin/python scripts/make_app.py  # Timbrescope.app in ~/Applications: double-click to open the window

**Timbrescope.app** is a small launcher for this checkout: it runs `python -m app` with the `.venv`, so it always has the
latest code and needs no rebuild after a change, but moving the folder breaks it until `make_app.py` is run again.
With no Terminal, what the app prints goes to `~/.timbrescope/app.log`, and a failed start shows an alert. It isn't
signed, which is fine on the Mac it was built on; another Mac would need a notarized build.

**Projects.** The window opens on a welcome screen: the projects opened lately, the ones in the projects folder, and a
new one (it can open the last project instead: the "At start" choice). A project is a folder, `Name.qa403`, by
default in `~/Documents/Timbrescope`, holding everything about one device: its settings and limits, what's connected, every
run's settings, results and raw recordings (so any analysis setting can be applied again later), its reports and its
log. Everything is written as it happens; "Save a copy" makes another project, with or without the runs (a template).
The analyzer connects without a project, but measuring needs one. A project's setup (every setting and the device's
design, not the unit's identity) can be saved as a template that new projects start from, or exported and imported as
a `.qa403setup.json`; a whole project travels as a `.zip`. Deleted runs go to the project's trash, with Undo and
Restore; runs take names and notes, graphs take notes pinned to a point, and reports are built from the runs and
sections chosen. Chosen runs can be exported to one file and imported into another project, or straight from another
project's folder. A measurement's settings can be saved under a name and applied in any project.

**On a Mac.** The QA403 is a USB device that this app drives directly through libusb, not an audio device: nothing goes
through Core Audio, so the things a sound-card analyzer has to watch for on macOS (Core Audio resampling a card that
isn't set to the measuring rate; the microphone permission, whose silent denial hands an app digital silence) don't
apply here. No driver, kext or entitlement is needed: macOS leaves the QA403 to whoever opens it (one program at a
time, so not while QuantAsylum's application or a Parallels VM has it).

**Driving it from a script or Claude Code.** Each start writes the address and a fresh token to
`~/.timbrescope/api.json`. `python -m app.client` is a command line for every endpoint (`status`, `set thd.level=-6`,
`run thd --wait`, `readings thd`, `plot thd --out x.png`, `report` …) and `app.client.Client` the same from Python.
A tone plays only after the hookup is confirmed, and a script confirms it only after the person at the bench has said
how it is wired. With the window open, whatever a script does shows there as it happens: a run it starts brings its
page up, running and then with its results (a ticked run or a recipe page by page, live mode live), and a setting, a
run put on show, an overlay or a limit changed from outside is redrawn. A script can also ask the window for a zoom,
a Guide topic or the appearance (`POST /api/v1/window`). Under Scripts and the API on the Analyzer page the window
can be told to stay where it is instead. See [docs/api.md](docs/api.md).

**Self-tests.** `python -m pytest -q` (no hardware). `python -m app --smoke` opens the window hidden in demo mode and
lets it click through every page and measurement by itself (six or seven minutes; exits 0 when all pass);
`--smoke-hw` does the same on the QA403 with the outputs off. `scripts/window_follows_api.py` drives the app over
HTTP with the window open and reads the window's own page after each step (`--hw`: on the QA403, listening only). `scripts/app_api_check.py --by "who confirmed the
hookup" --out captures/...` runs everything through the API on a loopback and writes a summary to compare;
`scripts/drive_check.py` does the same for levels set at the output, `scripts/wave_check.py` for square and triangle
waves, and `imd_check.py`, `xtalk_check.py`, `ir_check.py`, `analysis_check.py`, `peaks_noise_check.py`,
`live_overlap_check.py` and `glitch_check.py` for the rest; `scripts/bench_pass.py` covers the measurements added
since (every kind of intermodulation, maximum output, readings over time, transients, the generator, live and repeat,
a ticked run that asks, the higher rates, what a run gives back) and, with `--raised`, a raised ceiling. Their
summaries are in `captures/`.

**When something misbehaves.** Sticky warnings stay up for a clipped input, data lost in live mode and glitches caught
in live mode (a crackle, a dropout); a run whose numbers may not be the device's is marked Suspect, with the reasons;
live mode can record what the inputs hear to a WAV file, and any run's own recording can be written to one; the
Analyzer page makes a diagnostics bundle (logs, settings, recent runs, the analyzer's status and calibration,
versions) in one zip. The app's events are in `~/.timbrescope/events.log`, turned over as it fills.

## Credits

The USB protocol is QuantAsylum's, as published in [PyQa40x](https://github.com/QuantAsylum/PyQa40x) (MIT License,
Copyright (c) 2026 QuantAsylum) and their [QA40x_BareMetal](https://github.com/QuantAsylum/QA40x_BareMetal) example;
see `NOTICE.md`. Observations from [ASIO401](https://github.com/dechamps/ASIO401) are cited where used.

Not affiliated with or endorsed by QuantAsylum.
