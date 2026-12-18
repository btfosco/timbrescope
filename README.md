# Timbrescope

A Mac app for the QuantAsylum QA403 audio analyzer. It talks to the analyzer directly over USB: no Windows, no
virtual machine, no QuantAsylum application. It measures what an audio bench measures (level, distortion, noise,
response, crosstalk, impedance, power), saves every run, and explains each setting and reading to someone who is new
to it.

It runs from a checkout of this repository. There is no installer yet.

## What you need

- A Mac (tested on Apple silicon) with [Homebrew](https://brew.sh).
- A QA403, or nothing at all: the app has a simulated analyzer (demo mode) for trying everything out.
- For a first measurement on the real analyzer, cables to connect its outputs to its own inputs (a loopback): two
  BNC leads a channel for a balanced loopback, or one lead a channel and a shorting cap on each IN− for an unbalanced
  one.

## Install

```sh
brew install libusb python@3.13
git clone https://github.com/btfosco/timbrescope.git
cd timbrescope
/opt/homebrew/bin/python3.13 -m venv .venv
.venv/bin/python -m pip install -e ".[app,dev]"
```

`app` brings the window and the graphs (pywebview, matplotlib), `dev` the tests. The driver and the measurement
engine alone (`pip install -e .`, Python 3.9 or later) are enough for scripts that use the `qa403` package directly.
No driver, kernel extension or permission is needed: the QA403 is a plain USB device, not an audio device, so the
analyzer never goes through Core Audio. Measuring a DAC is where the computer's audio output would come into a
measurement: today the DAC measurements write test files for any player to play (WAV for PCM, DSF or DSDIFF for DSD),
and nothing in them opens, configures or plays to the computer's audio devices yet. Playing to a device through Core
Audio comes once its trial on the bench with a real DAC is done: the program's own route to a device (taking sole use
of it, setting its rate and format, putting its settings back afterwards) has not been tried on one. The residual's
Listen button, which plays what is left of a run through the Mac's sound output (whatever device macOS has selected),
is not a measurement and is apart from them.

## Start it

### Without an analyzer: the demo

```sh
.venv/bin/python -m app --demo
```

The window opens on a simulated QA403 wired as a loopback. On the Analyzer page the simulation can be given a device
instead: a line stage, a push-pull or a single-ended amplifier, or a feedback loop.

### With the QA403

Plug it in and run:

```sh
.venv/bin/python -m app
```

The app connects by itself; the chip in the top bar turns green and says QA403. Only one program can hold the
analyzer at a time: quit QuantAsylum's application first, and see that no virtual machine has the USB device. The
outputs stay off until you press Run and have confirmed how the bench is wired.

`.venv/bin/python scripts/make_app.py` is optional: it puts a Timbrescope.app in `~/Applications` that starts this
checkout with a double-click (what the app would print goes to `~/.timbrescope/app.log`); a double-click while the app
runs brings its window to the front. It isn't signed, so it opens on the Mac that built it; run the script again if
the folder moves.

## A first measurement

Ten minutes, cables only, nothing at risk. The same steps are in the window: Guide, in the top bar, then
"A first measurement, step by step".

1. Connect each output to its own input: OUT L+ to IN L+ and OUT L− to IN L−, the same for R (balanced), or one lead
   a channel with a shorting cap on each IN− (unbalanced). With `--demo` there is nothing to connect.
2. On the welcome screen, name a project, choose Check the analyzer under Test sequence, and press Make the
   project. A project is a folder in which everything about one device is saved; a run needs one open.
3. Open Signal path and set Wiring to match the cables.
4. Open Test sequences and press Run on Check the analyzer. A sheet shows the hookup as the app understands it: tick each
   line that is true of your bench and confirm. Nothing plays before that.
5. In a minute or two it has read the analyzer's noise, level, distortion, response and crosstalk, and says Pass or
   Fail for each. A pass also saves these as the analyzer's baseline, which later results are set against.
6. Open Level & distortion, turn Continuous off and press Run. The sentence over the tiles says what was measured in plain words; the
   (i) beside anything explains it.

After that, make a project for a real device: choose it under Test sequence on the welcome screen and its
sequence is put forward.

## What it measures

- **Level & distortion**: level, THD, THD+N, SNR, SINAD and ENOB, harmonics to H20 with phase, crosstalk, 1/N-octave
  bands, the waveform with a trigger, the residual, X–Y; live, with peak hold and a recorder.
- **Frequency response**: a log sweep (one or several, averaged, with coherence), stepped tones or noise; gain, phase,
  Bode, group and phase delay, impulse and step, a spectrogram of the sweep, harmonics against
  frequency, Nyquist and Nichols; a stored calibration and a correction curve; readings at chosen frequencies; for a
  phono stage, the generator shaped by the inverse RIAA curve and the response read against the RIAA curve.
- **Noise & hum**: band and weighted noise (A, C, ITU-R 468, CCIR-ARM, RIAA, a curve of your own), hum lines, density, a
  spectrogram; live.
- **Stepped sweeps** against frequency and level: THD+N, harmonics, gain, phase, with a noise-floor trace, adaptive
  FFT sizes, lists of your own, a parameter stepped across several runs, and levels set at the device's output in
  volts or watts (a quiet probe reads the gain first, so "THD at 1 W into 8 Ω" works on an amplifier). The curve is
  drawn point by point while a sweep runs. A frequency sweep can also listen to an outside source (a test record, CD,
  tape, or a DAC playing a file the app writes), recording each tone as it comes.
- **Crosstalk** vs frequency (stepped or swept), **output impedance** and damping factor (two loads), a
  device's **input impedance** (a known resistor in series), **common-mode rejection**, **square and triangle
  waves** (rise time, overshoot, ringing, tilt), **intermodulation** (SMPTE, DIN, CCIF, DIM, tones of your own,
  multitone, noise power ratio; against level or frequency), **maximum output** (the level for a given distortion, at
  one frequency, across the band, or with bursts after CEA-2006), **readings over time**, **switching transients**,
  **wow & flutter** (from a test record's or tape's tone: weighted and unweighted, peak and RMS, the speed error and
  the speed's spectrum),
  a **signal generator** (sines, two tones, bursts, AM, FM, noise, a WAV file) and **impedance** of a part through a
  series-resistor jig.
- **DACs** (digital-to-analogue converters), PCM and DSD, with the analyzer only listening: the path proved by
  measurement on every run (rate, word length and DoP lock; level and continuity too through an audio device, while a
  run from test files says its path was checked for rate and word length only, as a player's volume or equaliser is
  invisible to every measured check), each check ending in confirmed, not shown, cannot tell or failed; the maximum input and output levels, the DAC's clock against the analyzer's, and
  AES17-2020's measurements for converters with what lies beyond them (out of band, the filter, low-level signals,
  noise modulation, the J-test); every headline figure verified, an interval or a bound against the analyzer's own.
  The signals reach the DAC as test files for now (above).
- **Test sequences**: a kind of device measured whole, as one job of steps that each set themselves up, ask what they must
  and are checked against limits where a step asks for it: built in for the analyzer itself, line stages, power amplifiers and headphone amplifiers, each
  valve and solid-state, and phono stages, valve and solid-state, each at a moving-magnet and a moving-coil level; copied, changed, or written from nothing. A sequence is the way to run several measurements
  in a row; Run on a page runs that page. What must be known or set first (a warm-up, the volume) is on the sheet Run
  opens, confirmed once; after that a sequence stops where the bench must change (a cable swap, a load), and where a
  step has an instruction or asks for a reading.
- **Reading what was measured**: a sentence in plain words over every result and what counts as good; the analyzer's
  own baseline, with how far above it a result stands; hum split from hiss and what a THD+N is made of; polarity, the
  two peaks, the transfer curve's bend; what lies above the audio band; overload recovery after a burst; the response
  into a loudspeaker worked out from the output impedance; runs side by side with their differences; limits on any
  reading and limit curves; readings taken by hand (a volume control's tracking, valves in turn); the bench's own
  parts with their ratings, which cap what a run may reach.
- **Around the device**: a probe, divider or preamp before each input, and an attenuator after the outputs, each said
  in dB, so that every level and reading stays the device's own. The attenuator is for inputs that want millivolts
  (a phono stage): the analyzer plays that much more and its own hum and noise come down with the signal.
- **The window**: while a measurement runs its page says so in the graph's place, with that measurement's own
  progress, and the run before is put away until it ends; the close, minimise and zoom buttons in the app's own bar, four arrangements (one with the graph first), dark and light, Check before Run with the hookup drawn (across the window or down it as the width allows, a DAC's whole chain from what plays the codes to the analyzer's input pins, the same drawing in the guide and in a prompt that rewires the bench), a list that finds a
  measurement by any of its settings, fields that take 1k or 100 mV as written, undo and redo of settings with
  Defaults on every panel, a Guide that can be searched (a first measurement step by step, the words used, a handbook
  for testing line stages and power amplifiers), a menu bar that greys out what would do nothing, and keys. An
  analyzer that is unplugged is looked for and comes back by itself.

How standards are named. For DACs the app works to the texts themselves (AES17-2020, ITU-R BS.468-4, the Super
Audio CD specification's level annexes, DoP, DSF and DSDIFF), cited by clause and never copied in: a figure carries a
standard's name only where every clause it rests on was met as written, and otherwise says which clause it departed
from. A DSD figure made by an AES17-2020 method is named "by the method of" it, with 0 dB SA-CD as reference.
Elsewhere, where the app names a standard (the earlier editions of AES17, IEC 60268-3, CEA-2006, SMPTE RP 120,
DIN 45403) it follows the method as it is generally described: its figures are made "after" the standard and
compare with other analyzers' made the same way; they are not a claim of compliance. ITU-R 468's weighting curve is
checked against ITU-R BS.468-4 itself, and its quasi-peak meter against the recommendation's tone-burst tables. The Guide's Standards topic says
where the app falls short of a standard or knowingly departs from it.

## Projects

A project is a folder, `Name.qa403`, by default in `~/Documents/Timbrescope`, holding everything about one device:
its settings and limits, what's connected, every run's settings, results and raw recordings (so any analysis setting
can be applied again later), its reports and its log. Everything is written as it happens. The window opens on a
welcome screen: the projects opened lately, the ones in the projects folder, and a new one.

A project's setup (every setting and the device's design, not the unit's identity) can be saved as a template that
new projects start from, or exported and imported as a `.qa403setup.json`; a whole project travels as a `.zip`.
Deleted runs go to the project's trash; runs take names and notes, graphs take notes pinned to a point; chosen runs
can be copied to another project. Reports (PDF and CSV) are built from the runs and sections chosen: every view,
results graded against limits, harmonics, runs together and side by side. Any run's graph can be saved as a picture
and its recording as a WAV file. LTspice simulations can be laid beside the measurements.

## Safety

- Outputs are silent on connect, on close and after any error. The analyzer is left the way QuantAsylum's application
  starts it: input range +42 dBV (attenuator in), output range −12 dBV, streaming off.
- A signal plays only after the person at the bench has confirmed the hookup, including whether the output is wired
  unbalanced or balanced. Changing the wiring or what is connected withdraws the confirmation.
- Output level has a ceiling: 0 dBV, counted at the peak (1.41 V peak, a sine's at 1 V RMS; dBV is decibels against
  1 V) unless a project raises its own (Project
  page, up to +17.5 dBV) for a device that needs more than 1 V in. A level typed at the generator stays at or under
  0 dBV whatever the project allows; above it the generator only goes where the device's gain has been measured
  first. The one exception is the analyzer's own characterisation, played in loopback with nothing connected: on its
  own sheet it plays its fixed tones up to the level the person chooses there (0, +10 or +16.5 dBV: with no project
  open, at most +16.5 dBV; inside a project, never above its ceiling, which it never changes), and leaves out, saying
  so, the points whose tone would pass it. Levels and the ceiling are the voltage at the device: with a balanced output that is twice either leg, so
  each leg plays half.
- Characterising the analyzer for DAC work (its own outputs into its own inputs: harmonics, range steps and the like)
  starts from the welcome screen's card "Analyzer characterisation" or from Hardware, Analyzer, on one sheet
  ("Characterise this analyzer") that also saves the baseline for analogue readings. Opening the sheet silences the
  outputs and withdraws the page's hookup first. It needs no project, confirms its own hookup and level on the sheet
  (bound to the analyzer connected), refuses any part that plays while a DAC is the signal source, asks for each
  rewiring as a numbered list, saves each part as it finishes, and ends with what was saved and its results. Its own
  sheet's confirmation is the only way to start it: the page's hookup never does. The outputs are armed to the level
  chosen, and no tone passes it: a point whose tone would go above it is not played, its reading a dash that says the
  level that would let it play; a range step above it is read with the tone at that level instead. It stops at once,
  nothing more played, if the signal source becomes a DAC, the open project's ceiling drops under its level, or the
  analyzer opened again after a change of capture rate is another unit; a tone already playing stops as its
  authorisation goes.
- With an attenuator after the outputs said on the Signal path page, the analyzer plays that many dB more than the
  device is to get. The hookup check names it and asks again whenever the figure changes: with a figure typed and no
  attenuator in the lead, the device would get all of it.
- A level set at the device's output (volts or watts) is found with a probe that climbs from 80 dB under the target,
  and is refused if reaching the target would take the generator above the ceiling, or put more than 40 V peak on the
  inputs. A level sweep's top is refused if it is more than 40 V peak at the inputs; above the ceiling the sweep ends
  at it instead (it is refused only when its first step is already above it). Level sweeps also stop before a step
  would put more than 40 V peak on the inputs. The power-amplifier sequences' sweep goes no further than what the inputs
  allow into the load (about 90 W into 8 Ω), or, where that is less, four times the rated output for a solid-state
  amplifier and sixteen times for a valve one.
- Connect nothing over ±40 V (peak, DC included) to the analyzer, except through a divider rated for it (one that
  brings what reaches the analyzer within ±40 V). The limit is the person's to hold to: the program stops a run that plays
  (or a DAC run) when a captured sample reads past it, but only on the +30 dBV ranges and above (lower ranges clip
  first), and it sees neither DC nor a voltage common to both input legs (the inputs are AC-coupled and read the
  difference). The inputs' own limits, the hardware's, are 40 V RMS, ±40 V DC and ±56 V of peak and DC together. An input
  range's number (0 to +42 dBV) is the largest sine it reads before clipping, not what the input survives.
- The outputs are 100 Ω a leg and meant for inputs of 200 Ω or more: don't short one or leave a terminator on it.
- A load's power rating, typed on the Project page, caps what a run may put into it.
- Nothing here checks for high voltage. Keeping anything over ±40 V (peak, DC included) away from the analyzer (a divider or an
  interface rated for it, connected with the device off and discharged) is up to whoever wires the bench.
- The driver writes only registers QuantAsylum has published. The analyzer has a firmware-update mode under another
  USB identity; nothing here goes near it.

## Driving it from a script

Everything the window does goes through a local HTTP API, so a script can do the same. Each start writes the address and a fresh token to `~/.timbrescope/api.json`.

```sh
.venv/bin/python -m app --demo --headless &            # no window: the API only
until .venv/bin/python -m app.client status >/dev/null 2>&1; do sleep 0.5; done     # until it answers
.venv/bin/python -m app.client new-project "From the shell"
KEY=$(.venv/bin/python -m app.client hookup | .venv/bin/python -c 'import json, sys; print(json.load(sys.stdin)["key"])')
.venv/bin/python -m app.client confirm --by "the simulated analyzer: no bench to ask" --key "$KEY"    # the checks read
.venv/bin/python -m app.client run thd --wait
.venv/bin/python -m app.client readings thd
```

`python -m app.client --help` lists the everyday commands; `app.client.Client` has a method for every endpoint.
A tone plays only after the hookup is confirmed, and on a real analyzer a script confirms it only after the person at
the bench has said how it is wired. With the window open, whatever a script does shows there as it happens: a run it
starts brings its page up, a sweep draws itself point by point, and its results come up when it ends. A script can
also ask the window for a zoom, a cursor, a Guide topic or the appearance, and read back how the window looks.
[docs/api.md](docs/api.md) is the guide, starting with a first script; [docs/api-reference.md](docs/api-reference.md)
lists every endpoint, setting and error code.

## When something misbehaves

- **The analyzer isn't found.** Check the cable; quit QuantAsylum's application; see that no virtual machine has the
  USB device. The banner in the window says what the app saw, and Connect tries again.
- **A reading looks wrong.** Sticky warnings stay up for a clipped input, data lost in live mode and glitches caught
  in live mode; a run whose numbers may not be the device's is marked Suspect, with the reasons. The Guide's
  Troubleshooting from the readings goes from what you see to what to check.
- **To send someone the evidence.** Live mode can record what the inputs hear to a WAV file; the Analyzer page makes
  a diagnostics bundle (logs, settings, recent runs, the analyzer's status and calibration, versions) in one zip.
  Run records, exports and the bundle carry the analyzer's serial number.
- The app's events are in `~/.timbrescope/events.log`, turned over as it fills.

## Status

The app works end to end on the QA403. Figures are from one unit, on a balanced stereo loopback; the dated passes,
what each found and where its captures are, are in [docs/bench-log.md](docs/bench-log.md).

### Checked on the QA403

Last full pass: 12 November 2026, evening, on that day's code (`captures/2026-11-12_evening_*`).

- **Every measurement that runs on a loopback**, at 48, 96 and 192 kHz: Level & distortion, Frequency response (log
  sweep and stepped), Noise & hum, the stepped sweeps, Crosstalk (stepped and swept), Square & triangle, every kind
  of Intermodulation, Maximum output, Readings over time, Switching transients and the Signal generator's signals;
  live mode, Repeat, a list of measurements as one job, the recipes made for a loopback and the baseline; and each
  stepped measurement's points read while it ran. `scripts/bench_pass.py`, all sections: no expectation unmet.
- **The figures**, through the API at 48 kHz: THD+N −107.4 / −107.3 dB at 1 kHz and 0 dBV, flat within ±0.015 dB
  from 20 Hz to 20 kHz, the analyzer's own noise −112.2 / −112.2 dBV; THD+N −107.6 / −107.5 dB at 96 kHz and
  −107.5 / −107.1 dB at 192 kHz. The driver agrees with QuantAsylum's application on the same analyzer and cables:
  level within 0.011 dB, THD+N within 0.1 dB.
- **A raised ceiling**, taken to +17.4 dBV, on the +18 dBV output range (11 November).
- **What a run gives back**: its record, CSV, every view as a picture, its recording, a report, copies between
  projects.
- **A phono stage** (one solid-state unit, 12 November): the phono recipe's steps at 5 mV, and the recipe Phono
  stage, solid-state, moving coil from start to finish at 0.5 mV, its two stops answered in the window at the bench.
  Gain 44.35 dB at one setting and 49.24 dB at another, within 0.21 dB of the RIAA curve from 20 Hz to 20 kHz at
  both (a flat sweep with the curve subtracted by hand agreed within 0.03 dB), THD −107 / −111 dB at 5 mV, noise
  with the inputs terminated −90 dBV A-weighted, overload at 11.6 V out. It also showed faults, since fixed: mains
  hum under the quiet probe tone stopped a level set at the output, and the response sweep took that hum for
  distortion.
- **An analyzer unplugged and plugged in again** (moved to another USB port): lost, looked for, and connected again
  by itself 14 seconds later, with the hookup's confirmation withdrawn.
- **The window**: its own self-test with the outputs off (23 steps), and as a display for the API with tones playing
  (84 steps: a run brings its page up, a sweep draws itself point by point with the same gain as the finished run
  to 0.0005 dB, results, live mode, limits and curves, the project, and every look a script can ask of the window).

### Checked on the simulated analyzer only

These need a device, loads or a jig on the bench, which a loopback is not:

- Output impedance and input impedance (a device, two loads or a series resistor), common-mode rejection (the inputs
  rewired between passes), impedance through the jig.
- The device recipes with their loads, a load's rating capping a run, overload recovery of something actually
  overloaded, the response into a loudspeaker (it needs an output impedance run), a level set at the output in
  watts (in volts it was set at a phono stage's output, above).
- The valve phono recipes (the stage on the bench was solid-state; they differ from the solid-state ones in their
  limits and a warm-up line), and anything through an attenuator after the outputs (none on the bench yet).
- A limit curve typed by hand or drawn on the graph, the harmonics as bars, and the menu bar's items (its keys were
  checked in the window; nobody clicked the items).

### Left out, and why

- **384 kHz sample rate** is offered for an analyzer only once that analyzer's own 384 kHz check (Analyzer page)
  has passed in both parts: with nothing playing, and with a DAC this computer plays to (the analyzer never plays at
  that rate). Built and tested on the simulated analyzer; until the check is run on a real unit, it stays greyed out
  there. The check does not measure the response from 86 to 173 kHz, the level calibration beyond its two tones, or
  the rejection above 192 kHz.
- **Playing to an audio device** for DAC measurements (the computer's audio output, through Core Audio) waits for its
  trial on the bench with a real DAC; the test-file route works now. Native DSD, the search-based DSD modulator and
  a notch fixture ahead of the analyzer are left for later too.
- **Microphones and acoustics** (SPL, RT60, a room, a loudspeaker driver's parameters): not what this tool is for; it
  measures the electronics. **The QA451** load: no such hardware has been on the bench to build against.
- **A signed installer**: the app runs from this checkout.

## How it fits together

| Part | What it is |
|---|---|
| `qa403/` | Python package: the USB driver (registers, calibration, single and continuous streaming, live sessions), the safety layer (output ceiling, hookup confirmation, resting state) and the measurement engine (RMS, THD, THD+N, SNR, frequency response, stepped frequency and level sweeps; all of QuantAsylum's windows, A and C weighting, power and synchronous averaging), checked against QuantAsylum's application. It can be used on its own from Python |
| `app/` | the Mac app: one controller (settings, projects, runs, jobs, live mode, the hookup check) behind a token-protected local HTTP API; the window (pywebview, `app/ui/`) is a client of that API like any script; matplotlib PNGs and PDF reports |
| `app/ui/help.json` | the Guide the window shows: a note on every setting, reading and graph, a guide to each page, the tutorial, the glossary and the handbook |
| `docs/api.md` | how to drive the app from a script; `docs/api-reference.md` lists every endpoint, setting and error code (generated) |
| `docs/dac-sources.md` | the standards and publications the DAC measurements' comments cite, by key, and where each is cited |
| `docs/protocol.md` | everything known about the analyzer's USB interface, with sources |
| `docs/bench-log.md` | the dated passes on the real analyzer: what was run, what it found |
| `scripts/` | `app_api_check.py` and `bench_pass.py` (every measurement through the API on a loopback, with a summary), `window_follows_api.py` (the window as a display for the API), `app_snapshots.py` (pictures of the window), `gen_api_reference.py`, `make_app.py`, and the hardware checks of the driver |
| `mockup/` | clickable design mockup of the main window |
| `tests/` | tests against a simulated analyzer, so most of the code can be checked without hardware |
| `captures/` | summaries of the passes on the real analyzer |

## Tests

```sh
.venv/bin/python scripts/check.py --jobs 8 --out /tmp/check   # the release check: the whole suite and the self-test, about half an hour; ends CHECK PASSED or CHECK FAILED
.venv/bin/python -m pytest -q -n 8 tests/test_x.py  # the tests of one file (no hardware); the whole suite is some 8,800 tests
.venv/bin/python -m app --smoke                      # the window clicks through every page by itself, on the demo, in shards at once: about a minute
.venv/bin/python scripts/window_follows_api.py       # the real window, kept off screen, driven over HTTP
```

The self-test runs in shards, all at once, each a process with a hidden window and a throwaway folder of its own, set up
with only what its steps need; the simulated analyzer runs 64 times faster in the shards whose steps don't watch the
clock (the same data, sooner: each capture as at real time). Ctrl-C stops every shard and leaves nothing behind.
`--smoke-serial` runs it as one sequence in one window at real time, as it ran before (about fifteen minutes);
`--smoke-shard NAME` runs one shard.

On the analyzer: `python -m app --smoke-hw` is the window's self-test with the outputs off (it needs no hookup);
`scripts/window_follows_api.py --hw` listens only. Everything that plays a tone takes `--by "who confirmed the
hookup, and how"` and is meant for a loopback: `scripts/bench_pass.py`, `scripts/app_api_check.py`,
`scripts/window_follows_api.py --hw --tones`, and the driver's own checks (`drive_check.py`, `wave_check.py`,
`imd_check.py`, `xtalk_check.py`, `ir_check.py`, `analysis_check.py`, `peaks_noise_check.py`,
`live_overlap_check.py`, `glitch_check.py`). Their summaries are in `captures/`. `tests/test_api_audit.py` holds every
click of the window to a route of the API, and `tests/test_every_route.py` calls every route over HTTP.

## Credits

The USB protocol is QuantAsylum's, as published in [PyQa40x](https://github.com/QuantAsylum/PyQa40x) (MIT License,
Copyright (c) 2026 QuantAsylum) and their [QA40x_BareMetal](https://github.com/QuantAsylum/QA40x_BareMetal) example;
see `NOTICE.md`. Observations from [ASIO401](https://github.com/dechamps/ASIO401) are cited where used.

Not affiliated with or endorsed by QuantAsylum. No licence has been chosen for this repository's own code yet.
