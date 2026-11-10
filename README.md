# mac-qa403

A Mac app for the QuantAsylum QA403 audio analyzer. It talks to the analyzer directly over USB — no Windows, no
virtual machine, no QA40x application — and aims to look and work like a professional instrument while explaining
each measurement to someone who is new to it.

**Status:** planning and first code. A trial on 9 Nov 2026 (tube-bench `scripts/qa403_usb_trial.py`) showed the Mac
reading the QA403 directly agrees with QuantAsylum's application on a loopback cable: level within 0.011 dB, THD+N
within 0.1 dB, noise floors within 0.4 dB. The plan and progress are in issue #1.

## How it fits together

| Part | What it is |
|---|---|
| `qa403/` | Python package: the USB driver (registers, calibration, single and continuous streaming, live sessions for Bench mode), the safety layer (output ceiling, hookup confirmation, resting state) and the measurement engine (RMS, THD, THD+N, SNR, frequency response, stepped frequency and level sweeps; all of QuantAsylum's windows, A and C weighting, power and synchronous averaging), checked against QuantAsylum's application |
| `app/` | the Mac app: a native window with a web-technology interface and fast high-resolution plots, on top of the engine |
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
- Nothing here checks for high voltage. The ±50 V rule and the HVIF jig procedures in tube-bench stay manual.

## Requirements

macOS (tested on Apple silicon), Homebrew `libusb` (`brew install libusb`), Python 3.9 or later for the engine, then
`python3 -m pip install -e .` in this folder. Only one program can hold the analyzer at a time: if Parallels has it,
untick the QA403 under Devices → USB & Bluetooth first.

## The app

Set up once, with Homebrew's Python (`brew install python@3.13`):

    /opt/homebrew/bin/python3.13 -m venv .venv
    .venv/bin/python -m pip install -e ".[app,dev]"

Then `.venv/bin/python -m app` opens the window on the QA403 (outputs off until Run and the hookup check), or
`.venv/bin/python -m app --demo` on the simulated analyzer. Two self-tests open the window hidden and exit 0 when they
pass: `--smoke` (demo mode: a tone read and drawn, a live change, stop) and `--smoke-hw` (the QA403 with the outputs
off: live noise read and drawn, stop). So far the window has Level & distortion, live, both channels: generator,
wiring, input range, FFT size and window; level, THD, THD+N, SNR and phase per channel; the live spectrum.

## Credits

The USB protocol is QuantAsylum's, as published in [PyQa40x](https://github.com/QuantAsylum/PyQa40x) (MIT License,
Copyright (c) 2026 QuantAsylum) and their [QA40x_BareMetal](https://github.com/QuantAsylum/QA40x_BareMetal) example;
see `NOTICE.md`. Observations from [ASIO401](https://github.com/dechamps/ASIO401) are cited where used.

Not affiliated with or endorsed by QuantAsylum.
