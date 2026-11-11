# mac-qa403

A Mac app for the QuantAsylum QA403 audio analyzer. It talks to the analyzer directly over USB — no Windows, no
virtual machine, no QA40x application — and aims to look and work like a professional instrument while explaining
each measurement to someone who is new to it.

**Status:** the app works end to end on the QA403: every measurement of the design mockup (Level & distortion,
Frequency response as a log sweep or stepped, Noise & hum, stepped frequency and level sweeps), Bench live mode,
Sequence with limits and a PDF/CSV report, projects on disk, levels set at the device's output (volts, or watts into
the load: a quiet probe reads the gain first, so "THD at 1 W into 8 Ω" and THD+N against watts work on an amplifier),
output impedance and damping factor (two loads, with a pause for the swap), square and triangle waves (rise time,
overshoot, ringing, tilt, ramp linearity), intermodulation (SMPTE, DIN, CCIF, at one level or against level), crosstalk against
frequency, impedance through a series-resistor jig (speakers, transformers, capacitors), impulse and step responses
with a waterfall, and a documented local HTTP API that drives all of it
([docs/api.md](docs/api.md)). On a balanced stereo loopback (10 Nov 2026, `captures/2026-11-10_app_api_hw`) it reads
THD+N −107.5 / −107.4 dB at 1 kHz 0 dBV, level within 0.011 dB, flatness −0.004 / +0.015 dB from 20 Hz to 20 kHz, the
analyzer's own noise −112.1 / −112.3 dBV: the same as the driver's scripts of 9 Nov, which agreed with QuantAsylum's
application (level within 0.011 dB, THD+N within 0.1 dB). The plan and progress are in issue #1.

## How it fits together

| Part | What it is |
|---|---|
| `qa403/` | Python package: the USB driver (registers, calibration, single and continuous streaming, live sessions for Bench mode), the safety layer (output ceiling, hookup confirmation, resting state) and the measurement engine (RMS, THD, THD+N, SNR, frequency response, stepped frequency and level sweeps; all of QuantAsylum's windows, A and C weighting, power and synchronous averaging), checked against QuantAsylum's application |
| `app/` | the Mac app: one controller (settings, projects, runs, jobs, live mode, the hookup check) behind a token-protected local HTTP API; the window (pywebview, `app/ui/`) is a client of that API like any script; matplotlib PNGs and PDF reports |
| `docs/api.md` | how to drive the app from a script or Claude Code; `docs/api-reference.md` lists every endpoint and setting (generated) |
| `scripts/` | `app_api_check.py` (every measurement through the API on a loopback, with a summary), `app_snapshots.py` (pictures of the window), `gen_api_reference.py`, and the hardware checks of the driver |
| `mockup/` | clickable design mockup of the main window |
| `docs/protocol.md` | everything known about the analyzer's USB interface, with sources |
| `tests/` | tests against a simulated analyzer, so most of the code can be checked without hardware |

[tube-bench](https://github.com/btfosco/tube-bench) (bench automation for the tube projects) will use the `qa403`
package for its measurement scripts.

## Safety

- Outputs are silent on connect, on close and after any error. The analyzer is left the way QuantAsylum's application
  starts it: input range +42 dBV (attenuator in), output range −12 dBV, streaming off.
- Output level has a ceiling (0 dBV unless a higher one is asked for explicitly). Levels and the ceiling are the
  voltage at the device: with a balanced output (OUT+ and OUT−, driven 180° apart) that is twice either leg, so each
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
    .venv/bin/python scripts/make_app.py  # QA403.app in ~/Applications: double-click to open the window

**QA403.app** is a small launcher for this checkout: it runs `python -m app` with the `.venv`, so it always has the
latest code and needs no rebuild after a change, but moving the folder breaks it until `make_app.py` is run again.
With no Terminal, what the app prints goes to `~/.mac-qa403/app.log`, and a failed start shows an alert. It isn't
signed, which is fine on the Mac it was built on; another Mac would need a notarized build.

**Projects.** The window opens on a welcome screen: the projects opened lately, the ones in the projects folder, and a
new one (it can open the last project instead: the "At start" choice). A project is a folder, `Name.qa403`, by
default in `~/Documents/QA403`, holding everything about one device: its settings and limits, what's connected, every
run's settings, results and raw recordings (so any analysis setting can be applied again later), its reports and its
log. Everything is written as it happens; "Save a copy" makes another project, with or without the runs (a template).
The analyzer connects without a project, but measuring needs one. A project's setup (every setting and the device's
design, not the unit's identity) can be saved as a template that new projects start from, or exported and imported as
a `.qa403setup.json`; a whole project travels as a `.zip`. Deleted runs go to the project's trash, with Undo and
Restore; runs take notes, graphs take notes pinned to a point, and reports are built from the runs and sections chosen.
LTspice AC exports draw over the measured response.

**On a Mac.** The QA403 is a USB device that this app drives directly through libusb, not an audio device: nothing goes
through Core Audio, so the things a sound-card analyzer has to watch for on macOS (Core Audio resampling a card that
isn't set to the measuring rate; the microphone permission, whose silent denial hands an app digital silence) don't
apply here. No driver, kext or entitlement is needed: macOS leaves the QA403 to whoever opens it (one program at a
time, so not while QuantAsylum's application or a Parallels VM has it).

**Driving it from a script or Claude Code.** Each start writes the address and a fresh token to
`~/.mac-qa403/api.json`. `python -m app.client` is a command line for every endpoint (`status`, `set thd.level=-6`,
`run thd --wait`, `readings thd`, `plot thd --out x.png`, `report` …) and `app.client.Client` the same from Python.
A tone plays only after the hookup is confirmed, and a script confirms it only after the person at the bench has said
how it is wired. See [docs/api.md](docs/api.md).

**Self-tests.** `python -m pytest -q` (no hardware). `python -m app --smoke` opens the window hidden in demo mode and
lets it click through every page and measurement by itself (about a minute and a half; exits 0 when all pass);
`--smoke-hw` does the same on the QA403 with the outputs off. `scripts/app_api_check.py --by "who confirmed the
hookup" --out captures/...` runs everything through the API on a loopback and writes a summary to compare;
`scripts/drive_check.py` does the same for levels set at the output, `scripts/wave_check.py` for square and triangle
waves, and `imd_check.py`, `xtalk_check.py`, `ir_check.py`, `analysis_check.py`, `peaks_noise_check.py`,
`live_overlap_check.py` and `glitch_check.py` for the rest; their summaries are in `captures/`.

**When something misbehaves.** Sticky warnings stay up for a clipped input, data lost in live mode and glitches caught
in live mode (a crackle, a dropout); live mode can record what the inputs hear to a WAV file; and the Analyzer page
makes a diagnostics bundle (logs, settings, recent runs, the analyzer's status and calibration, versions) in one zip.

## Credits

The USB protocol is QuantAsylum's, as published in [PyQa40x](https://github.com/QuantAsylum/PyQa40x) (MIT License,
Copyright (c) 2026 QuantAsylum) and their [QA40x_BareMetal](https://github.com/QuantAsylum/QA40x_BareMetal) example;
see `NOTICE.md`. Observations from [ASIO401](https://github.com/dechamps/ASIO401) are cited where used.

Not affiliated with or endorsed by QuantAsylum.
