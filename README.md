# Timbrescope

Timbrescope is a Mac app for the QuantAsylum QA403 audio analyzer. It talks to the analyzer directly over USB, so you
need no Windows, no virtual machine and no QuantAsylum software. It measures what an audio bench measures: level,
distortion, noise, frequency response, crosstalk, impedance and power. It saves every run, and it explains each
setting and reading for anyone new to them.

Timbrescope runs from a checkout of this repository. There is no installer yet.

## What you need

- A Mac with [Homebrew](https://brew.sh) installed. Timbrescope has been tested only on Apple silicon.
- A QA403. Without one, you can still try every feature in demo mode, which uses a simulated analyzer.
- For a first measurement on the real analyzer, cables that connect its outputs to its own inputs (a loopback):
  - balanced: two BNC leads per channel;
  - unbalanced: one BNC lead per channel, and a shorting cap on each IN−.

## Install

```sh
brew install libusb python@3.13
git clone https://github.com/btfosco/timbrescope.git
cd timbrescope
/opt/homebrew/bin/python3.13 -m venv .venv
.venv/bin/python -m pip install -e ".[app,dev]"
```

The `app` extra installs the window and the graphs (pywebview, matplotlib). The `dev` extra installs what the tests
need. Scripts that use the `qa403` package directly need only the driver and the measurement engine:
`pip install -e .`, with Python 3.9 or later.

You need no driver, kernel extension or special permission. The QA403 is a plain USB device, not an audio device, so
the analyzer never goes through Core Audio.

The Mac's audio output matters only when you measure a DAC. Timbrescope can send the test signals to a DAC in three
ways, chosen under Signal source and Playback mode:

| Route | What happens |
|---|---|
| Audio device | Timbrescope plays the signals to one of the Mac's audio outputs, through Core Audio. |
| File playback, automatic | Timbrescope writes test files and plays each one to one of the Mac's audio outputs. |
| File playback, manual | Timbrescope writes test files, and you play them from any player when asked. |

The test files are WAV for PCM, and DSF or DSDIFF for DSD. When Timbrescope plays to a device itself, it takes sole
use of the device, sets its sample rate and format, and puts its settings back afterwards. Playing to a device has
not yet been tried on the bench with a real DAC. On first use, the DAC measurements compile a small library of their
own with the Mac's C compiler (`cc`), which Homebrew's installation already provides.

The Listen button on the Residual view is not a measurement. It plays what is left of a run through the Mac's sound
output (whatever device macOS has selected).

## Start it

### Without an analyzer: the demo

```sh
.venv/bin/python -m app --demo
```

The window opens on a simulated QA403 wired as a loopback. On the Analyzer page, Demo device puts a simulated device on
the analyzer's outputs instead, such as a valve line stage, a push-pull or single-ended amplifier, or a feedback loop.

### With the QA403

Plug it in and run:

```sh
.venv/bin/python -m app
```

Timbrescope connects by itself, and the chip in the top bar turns green and says QA403. Only one program can use the
analyzer at a time. Quit QuantAsylum's application first, and make sure that no virtual machine has claimed the USB
device. The outputs stay off until you press Run and confirm how the bench is wired.

If you like, run `.venv/bin/python scripts/make_app.py` to put a Timbrescope.app in `~/Applications`:

- Double-clicking it starts Timbrescope from this checkout.
- What the app prints goes to `~/.timbrescope/app.log`.
- If Timbrescope is already running, a double-click brings its window to the front.
- The app is not signed, so build it on the Mac where you will use it.
- If you move the checkout, run the script again.

## A first measurement

This takes about ten minutes, needs only cables, and puts nothing at risk. The window has the same steps: click Guide
in the top bar, then "A first measurement, step by step".

1. Connect each output to its own input. In demo mode, there is nothing to connect.
   - Balanced: OUT L+ to IN L+ and OUT L− to IN L−, and the same for R.
   - Unbalanced: OUT L+ to IN L+ and OUT R+ to IN R+, with a shorting cap on each IN−.
2. On the welcome screen, name a project, select Check the analyzer under Test sequence, and click Make the project.
   A project is a folder that holds everything about one device. Every run needs an open project.
3. Open Signal path. In the Wiring panel, set Signal path configuration to Balanced or Unbalanced to match the cables.
4. Open Test sequences and click Run on Check the analyzer. A sheet shows the hookup as Timbrescope understands it.
   Tick each line that is true of your bench, then click Confirm and run. Nothing plays until you confirm.
5. In a minute or two, the sequence measures the analyzer's noise, level, distortion, response and crosstalk. It shows
   Pass or Fail for each step that has a limit. Timbrescope saves the results as the analyzer's baseline and compares
   later results with it.
6. Open Level & distortion, turn Continuous off and click Run. The sentence above the result cards describes the
   measurement in plain words. The (i) button beside any item explains it.

Then make a project for a real device, and select its kind under Test sequence on the welcome screen. The project
opens on a sequence of measurements for that kind of device, with suitable limits.

## What it measures

### Analogue measurements

- **Level & distortion**: level, THD, THD+N, SNR, SINAD and ENOB; harmonics up to H20 with their phase; crosstalk;
  1/N-octave bands; the waveform with a trigger; the residual; and X–Y. It can also run live, with peak hold and a
  recorder.
- **Frequency response**: measured with a log sweep (one or several, averaged, with coherence), stepped tones or noise.
  - Views: gain, phase, Bode, group and phase delay, impulse and step responses, a spectrogram of the sweep,
    harmonics against frequency, and Nyquist and Nichols plots.
  - A stored calibration, a correction curve, and readings at frequencies you choose.
  - For a phono stage, a generator signal shaped by the inverse RIAA curve, and the response compared with the RIAA
    curve.
- **Noise & hum**: noise in a band, unweighted or weighted (A, C, ITU-R 468, CCIR-ARM, CCIR-RMS, RIAA or a curve of
  your own); hum lines; noise density; and a spectrogram. It can run live, and it offers cross-correlation averaging
  through a splitter.
- **Stepped frequency sweep** and **Stepped level sweep**: THD+N, harmonics, gain and phase.
  - Each has a noise-floor trace, adaptive FFT sizes and lists of your own, and can step a parameter across several
    runs.
  - You can set levels at the device's output in volts or watts. A quiet probe measures the gain first, so
    "THD at 1 W into 8 Ω" works on an amplifier.
  - The curve is drawn point by point while the sweep runs.
  - A frequency sweep can also record tones from an external source as they arrive: a test record, a CD, a tape, or
    a DAC playing a file that Timbrescope writes.
- **Crosstalk sweep**: crosstalk against frequency, stepped or swept.
- **Output & input impedance**: output impedance and damping factor from two loads, or a device's input impedance
  through a known series resistor.
- **CMRR**: common-mode rejection.
- **Square & triangle response**: rise time, overshoot, ringing and tilt.
- **IMD**: SMPTE, DIN, CCIF, DIM, tones of your own, multitone and noise power ratio, against level or frequency.
- **Maximum output**: the level at a given distortion, at one frequency, across the band, or with bursts after
  CEA-2006.
- **Data logging**: readings over time, taken by the clock or by hand.
- **Switching transients**: the largest excursion when a device is switched on or off, or a relay or mute acts.
- **Wow & flutter**: from a test record's or tape's tone. It gives weighted and unweighted figures, peak and RMS, the
  speed error and the speed's spectrum.
- **Signal generator**: sines, two tones, bursts, AM, FM, noise or a WAV file.
- **Impedance**: a part's impedance against frequency, through a series-resistor jig.

### DACs

- **DACs** (digital-to-analogue converters), PCM and DSD. Timbrescope plays codes to the DAC, and the analyzer only
  listens. Five pages serve DACs only (DAC: device and path, Noise modulation, Out-of-band tests, Low-level signals,
  and J-test & jitter). Level & distortion, Noise & hum, the stepped sweeps, Crosstalk sweep, IMD and Data logging
  can also measure a DAC.
  - **The path is checked on every run.** Through an audio device, the check covers rate, word length, level and
    continuity. A run from test files is checked for rate and word length only. A player's volume or equaliser is
    invisible to every measured check.
  - **Each check ends in one of four words**: confirmed, not shown, cannot tell or failed.
  - **Levels and clock**: the DAC's maximum input and output levels, and its clock against the analyzer's.
  - **Standard measurements and more**: AES17-2020's measurements for converters, plus out-of-band content, the
    filter, low-level signals, noise modulation and the J-test.
  - **Every headline figure is set against the analyzer's own.** It is either verified, or given as an interval or a
    bound.

### Test sequences

- **Test sequences**: a test sequence measures one kind of device as a single job. Each step sets itself up, asks you
  for anything it needs, and is checked against a limit where it has one.
  - **Built in**: the analyzer itself, a quick check, line stages, power amplifiers and headphone amplifiers (each in
    valve and solid-state versions), phono stages (valve and solid-state, each at a moving-magnet and a moving-coil
    level), and four sequences for DACs.
  - **Your own**: copy and change a built-in sequence, or write one from scratch.
  - **Running**: a sequence runs several measurements in a row. Run on a measurement's page runs only that page.
  - **Stops**: anything that must be known or set first, such as a warm-up or the volume, appears on the sheet that
    Run opens, and you confirm it once. After that, a sequence stops only where the bench must change (a cable swap
    or a load), or where a step gives an instruction or asks for a reading.

### Making sense of the results

- **A plain sentence** above every result says what was measured and what counts as good.
- **The analyzer's own baseline**, with how far above it each result stands.
- **Noise broken down**: hum separated from hiss, and the parts that make up a THD+N figure.
- **Polarity and shape**: polarity, the balance of the two peaks, and the bend in the transfer curve.
- **Beyond the audio band**: what lies above it, and recovery from overload after a burst.
- **A loudspeaker as the load**: an amplifier's response into a loudspeaker, worked out from its output impedance.
- **Comparisons**: runs side by side, with their differences.
- **Limits**: a limit on any reading, and limit curves.
- **Readings by hand**: for example a volume control's tracking, or valves tried in turn.
- **Your bench's parts**, with their ratings, which cap the levels a run may reach.

### Around the device

- **Probes and attenuators**: on Signal path, you can enter a probe, divider or preamp ahead of each input, and an
  attenuator after the outputs, each in dB. Every level and reading then refers to the device itself.
- **Low-level inputs**: the attenuator is for inputs that need millivolts, such as a phono stage. The analyzer plays
  louder by the attenuator's value, so its own hum and noise fall with the signal.

### The window

- **Progress**: while a measurement runs, its page shows the progress where the graph was. The previous run is
  hidden until the measurement ends.
- **Layout**: the app's own title bar has close, minimise and zoom buttons. There are four page layouts, one with the
  graph first, in dark or light appearance.
- **Hookup drawing**: Check hookup draws the hookup before you run. The drawing runs across the window or down it,
  depending on the width.
  - For a DAC, it shows the whole chain, from the source of the codes to the analyzer's input pins.
  - The Guide, and any prompt to rewire the bench, show the same drawing.
- **Finding and typing**: a search box finds a measurement by any of its settings. Fields accept values as you would
  write them, such as 1k or 100 mV.
- **Undo**: undo and redo for settings, and Defaults on every panel.
- **Guide**: a searchable Guide holds a first measurement step by step, the words used, and a handbook for testing
  line stages, power amplifiers and other devices.
- **Menus and keys**: the menu bar greys out items that would do nothing, and keyboard shortcuts cover the main
  actions.
- **Reconnection**: if the analyzer is unplugged, Timbrescope looks for it and reconnects by itself.

### How standards are named

For DACs, Timbrescope works to the texts themselves: AES17-2020, ITU-R BS.468-4, the level annexes of the Super Audio
CD specification, DoP, DSF and DSDIFF. It cites them by clause and copies none of them. As a rule, a figure carries a
standard's name only where every clause it rests on was met as written. Otherwise, the figure names each clause that
was not met. A DSD figure made by an AES17-2020 method is named "by the method of AES17-2020", with 0 dB SA-CD as the
reference.

Elsewhere, where the app names a standard (the earlier editions of AES17, IEC 60268-3, CEA-2006, SMPTE RP 120 and
DIN 45403), it follows the method as generally described. Its figures are made "after" the standard, and they compare
with other analyzers' figures made the same way. They are not a claim of compliance. The ITU-R 468 weighting curve is
checked against ITU-R BS.468-4 itself, and its quasi-peak meter against the recommendation's tone-burst tables. The
Guide's topic "Standards this app names" lists where Timbrescope does not fully meet a standard, or knowingly departs
from it.

## Projects

- **A folder per device**: a project is a folder named `Name.qa403`, by default in `~/Documents/Timbrescope`.
- **What it holds**: the device's settings and limits, the test configuration, every run's settings, results and raw
  recordings, the reports and the log. Because the recordings are saved, you can apply any analysis setting again
  later. Everything is written to disk as it happens.
- **The welcome screen**: the window opens here. You can make a new project, or open a recent one or any other in the
  projects folder.
- **Templates and sharing**: you can save a project's setup as a template for new projects, or export and import it as
  a `.qa403setup.json` file. A setup is every setting and the device's design, but not the unit's identity. A whole
  project can be exported as a `.zip`.
- **Runs**: deleted runs go to the project's trash. You can name runs and add notes to them, pin notes to a point on a
  graph, and copy chosen runs to another project.
- **Reports**: PDF and CSV reports are built from the runs and sections you choose. They can include every view,
  results graded against limits, harmonics, and runs drawn together or side by side.
- **Pictures, recordings and simulations**: you can save any run's graph as a picture and its recording as a WAV file,
  and draw LTspice simulations over the measurements.

## Safety

### The outputs

- **Silent by default**: the outputs are silent on connect, on close and after any error. Timbrescope leaves the
  analyzer as QuantAsylum's application starts it: input range +42 dBV (attenuator in), output range −12 dBV,
  streaming off.
- **Hookup confirmation**: a signal plays only after you have confirmed the hookup, including whether the output is
  wired balanced or unbalanced. Changing the wiring or the test configuration withdraws the confirmation.
- **Output ceiling**: the analyzer's outputs play no signal past 1.414 V peak at the device, the peak of a 0 dBV sine
  (dBV is decibels relative to 1 V RMS). For a device that needs more than 1 V in, you can raise the Generator level
  limit on the Project page, up to +17.5 dBV.
- **Typed levels**: a level typed at the generator stays at or under 0 dBV, whatever the project allows. Above 0 dBV,
  the generator plays only where Timbrescope has first measured the device's gain.
- **Levels are at the device**: levels and the ceiling are voltages at the device. With a balanced output, that is
  twice the voltage of either leg, so each leg plays half.
- **External attenuation**: if you enter an attenuator on the Signal path page, the analyzer raises its output by the
  attenuator's value, so the device still receives the level you set. The hookup check names the attenuator and
  asks again whenever the figure changes. With a figure entered and no attenuator in the lead, the device would
  receive the full raised level.
- **Loads on the outputs**: the outputs are 100 Ω per leg and meant for inputs of 200 Ω or more. Do not short an
  output or leave a terminator on it.

### The analyzer's characterisation

The characterisation measures the analyzer's own outputs into its own inputs: harmonics, range steps and the like. One
run covers 48, 96 and 192 kHz, and saves the figures for DAC measurements and the baseline for analogue ones.

- **Starting it**: use the Analyzer characterisation card, on the welcome screen or on the Analyzer page. Its
  Characterise… button opens the sheet "Characterise this analyzer". Opening the sheet silences the outputs and
  withdraws the page's hookup confirmation.
- **Its own confirmation**: it needs no project. You confirm its hookup and level on the sheet, and the confirmation
  holds only for the analyzer connected. Its own sheet's confirmation is the only way to start it: the page's hookup
  never does.
- **Its level**: it is the one exception to the 0 dBV rule for typed levels. It plays in loopback with nothing
  connected, and its fixed tones go up to the level you choose on its sheet: 0, +10 or +16.5 dBV. With no project
  open, it plays at most +16.5 dBV. Inside a project, it never plays above the project's ceiling, and it never changes
  that ceiling.
- **Tones above the level**: the outputs are armed to the level chosen, and no tone exceeds it. A point whose tone
  would exceed the level is not played. Its reading shows a dash with a note that says the level that would let it
  play. A range step above the level is measured with the tone at that level instead.
- **During the run**: it refuses any step that plays while a DAC is the signal source. It asks for each rewiring as
  a numbered list, saves each step as it finishes, and ends with what was saved and its results.
- **When it stops**: it stops at once, and plays nothing more, in any of these cases:
  - the signal source becomes a DAC;
  - the open project's ceiling drops below its level;
  - after a change of sample rate, the analyzer that reopens is a different unit.

  A tone already playing stops as soon as its authorisation is withdrawn.

### Levels set at the output, and sweeps

- **Levels set at the output**: a level set at the device's output (in volts or watts) is found by a probe that
  climbs from 80 dB below the target. It is refused if reaching the target would take the generator above the
  ceiling, or put more than 40 V peak on the inputs.
- **Level sweeps**: a sweep is refused if its top would put more than 40 V peak on the inputs. A top above the ceiling
  ends the sweep at the ceiling instead; the sweep is refused only when its first step is already above the ceiling.
  A sweep also stops before any step that would put more than 40 V peak on the inputs.
- **Power amplifiers**: the power-amplifier sequences sweep no further than the inputs allow into the load (about
  90 W into 8 Ω). Where the rated output gives a lower figure, they stop at four times the rated output for a
  solid-state amplifier, or sixteen times for a valve one.
- **Load rating**: a Load power rating entered on the Project page caps the power a run may deliver to the load.

### High voltage and the inputs

- **The input limit**: Connect nothing over ±40 V (peak, DC included) to the analyzer, except through a divider rated
  for it. Keeping to this limit is your responsibility. Timbrescope's stop is a last resort, not a protection:
  - it stops a run that plays, or a DAC run, when a captured sample goes past the limit;
  - it works only on the +30 dBV input ranges and above, because the lower ranges clip first;
  - it sees neither DC nor a voltage common to both input legs, because the inputs are AC-coupled and measure the
    difference;
  - it cannot stop your own player when you play a DAC's test files.
- **The hardware's limits**: the QA403's inputs themselves take 40 V RMS, ±40 V DC, and ±56 V of peak and DC
  together.
- **Input ranges**: an input range's number (0 to +42 dBV) is the largest sine it measures before clipping. It is not
  the voltage the input survives.
- **No high-voltage detection**: nothing here checks for high voltage. Keep anything over ±40 V (peak, DC included)
  away from the analyzer: use a divider or an interface rated for the voltage, and connect it with the device off and
  discharged.

### The driver

The driver writes only registers that QuantAsylum has published. The analyzer also has a firmware-update mode under
another USB identity, and Timbrescope never touches it.

## Driving it from a script

Everything the window does goes through a local HTTP API, so a script can do the same. Each time Timbrescope starts,
it writes its address and a new token to `~/.timbrescope/api.json`.

```sh
.venv/bin/python -m app --demo --headless &            # no window: the API only
until .venv/bin/python -m app.client status >/dev/null 2>&1; do sleep 0.5; done     # until it answers
.venv/bin/python -m app.client new-project "From the shell"
KEY=$(.venv/bin/python -m app.client hookup | .venv/bin/python -c 'import json, sys; print(json.load(sys.stdin)["key"])')
.venv/bin/python -m app.client confirm --by "the simulated analyzer: no bench to ask" --key "$KEY"    # the checks read
.venv/bin/python -m app.client run thd --wait
.venv/bin/python -m app.client readings thd
```

`python -m app.client --help` lists the everyday commands, and `app.client.Client` has a method for every endpoint.

- **Confirming the hookup**: a tone plays only after the hookup is confirmed. On a real analyzer, a script should
  confirm it only after someone at the bench has checked how the analyzer is wired.
- **The window follows**: with the window open, whatever a script does appears there as it happens. A run it starts
  brings up its page, a sweep draws point by point, and the results appear when the run ends.
- **Asking the window**: a script can also ask the window for a zoom, a cursor, a Guide topic or the appearance, and
  then check how the window looks.
- **Documentation**: [docs/api.md](docs/api.md) is the guide, starting with a first script.
  [docs/api-reference.md](docs/api-reference.md) lists every endpoint, setting and error code.

## When something misbehaves

- **The analyzer isn't found.** Check the cable, quit QuantAsylum's application, and make sure that no virtual machine
  has the USB device. The banner in the window says what Timbrescope found, and Connect tries again.
- **A reading looks wrong.** Warnings for a clipped input, lost data in live mode, and glitches caught in live mode
  stay up until you clear them or start the next run. A run whose numbers may not be the device's is marked Suspect,
  with the reasons. The Guide's topic "Troubleshooting from the readings" leads from what you see to what to check.
- **You need to send someone the evidence.**
  - In live mode, Record writes what the inputs hear to a WAV file.
  - On the Analyzer page, Make a diagnostics bundle saves one zip with the logs, the settings, the last five runs'
    results, the analyzer's status and calibration, recent requests to the app, and versions.
  - The bundle leaves out recordings and the analyzer's serial number. It does hold your project's names and notes,
    so look inside before you send it.
  - Run records carry the analyzer's serial number. A WAV export carries a random label for the unit instead, and the
    serial number only if you ask for it.
- **Logs**: the app's events go to `~/.timbrescope/events.log`, which is rotated as it fills.

## Status

Timbrescope works end to end on the QA403. All the figures below come from one analyzer. Except where a device is
named, the analyzer was on a balanced stereo loopback. [docs/bench-log.md](docs/bench-log.md) lists each dated pass,
what it found, and where its captures are.

### Checked on the QA403

The last full pass ran on 12 November 2026, in the evening, on that day's code (`captures/2026-11-12_evening_*`).
Pages are named below as they are today.

- **Every measurement that runs on a loopback**, at 48, 96 and 192 kHz:
  - Level & distortion, Frequency response (log sweep and stepped), Noise & hum, the stepped sweeps, Crosstalk sweep
    (stepped and swept), Square & triangle response, every kind of IMD, Maximum output, Data logging, Switching
    transients, and the Signal generator's signals;
  - live mode, Repeat, a list of measurements run as one job, the test sequences made for a loopback, and the
    baseline;
  - each stepped measurement's points, fetched over HTTP while it ran.

  `scripts/bench_pass.py` ran every section and met every expectation.
- **The figures**, through the API:

  | Reading | Left / right |
  |---|---|
  | THD+N at 1 kHz and 0 dBV, 48 kHz | −107.4 / −107.3 dB |
  | Flatness, 20 Hz to 20 kHz, 48 kHz | within ±0.015 dB |
  | The analyzer's own noise, 48 kHz | −112.2 / −112.2 dBV |
  | THD+N at 1 kHz and 0 dBV, 96 kHz | −107.6 / −107.5 dB |
  | THD+N at 1 kHz and 0 dBV, 192 kHz | −107.5 / −107.1 dB |

  On the same analyzer and cables, the driver agrees with QuantAsylum's application: level within 0.011 dB, THD+N
  within 0.1 dB.
- **A raised ceiling**, taken to +17.4 dBV on the +18 dBV output range (11 November).
- **What a run produces**: its record, its CSV, every view as a picture, its recording, a report, and copies between
  projects.
- **A phono stage** (one solid-state unit, 12 November). The phono sequence's steps ran at 5 mV. The sequence "Phono
  stage, solid-state, moving coil" then ran from start to finish at 0.5 mV, with its two stops answered in the window
  at the bench.
  - Gain: 44.35 dB at one setting and 49.24 dB at another.
  - RIAA accuracy: within 0.21 dB from 20 Hz to 20 kHz at both settings. A flat sweep, with the curve subtracted by
    hand, agreed within 0.03 dB.
  - THD: −107 / −111 dB at 5 mV.
  - Noise with the inputs terminated: −90 dBV A-weighted.
  - Overload: 1 % THD at an output of 11.6 V.
  - Faults found, since fixed: mains hum under the probe's quiet tone caused a level set at the output to be refused,
    and the response sweep mistook that hum for distortion.
- **An analyzer unplugged and plugged in again** (moved to another USB port): Timbrescope noticed the loss, looked for
  the analyzer, and reconnected by itself 14 seconds later. It withdrew the hookup confirmation, as it should.
- **The window**:
  - its own self-test with the outputs off (23 steps);
  - the window as a display for the API, with tones playing (84 steps). A run brought up its page, and a sweep drew
    point by point, with the same gain as the finished run to within 0.0005 dB. Results, live mode, limits and
    curves, the project, and every look a script can ask of the window all followed.

### Checked on the simulated analyzer only

Most of these need a device, loads, a jig or a DAC on the bench, and a loopback has none of them:

- **Impedance and CMRR**: output impedance and input impedance (a device with two loads, or a series resistor), CMRR
  (the inputs rewired between passes), and impedance through the jig.
- **Devices and loads**: the device sequences with their loads, a load's rating capping a run, overload recovery of
  something actually overloaded, and the response into a loudspeaker, which needs an output impedance run.
- **Levels in watts**: a level set at the output in watts. A level in volts was set at a phono stage's output, above.
- **Valve phono stages**: the valve phono sequences. The stage on the bench was solid-state, and the valve sequences
  differ from the solid-state ones in their limits and a warm-up line.
- **External attenuation**: anything through an attenuator after the outputs. None has been on the bench yet.
- **Limits and menus**: a limit curve typed by hand or drawn on the graph, and the harmonics shown as bars. The menu
  bar's keyboard shortcuts were checked in the window, but nobody clicked its items.
- **Everything for DACs**: the DAC measurements, the analyzer's characterisation and the 384 kHz check. No DAC has been
  on the bench yet. The loopback sessions of 22 November 2026 that shaped the DAC measurements ran from scripts outside
  the app. Playing to an audio device has been tried on one real output only: an HDMI display, with digital silence.

### Left out, and why

- **The 384 kHz sample rate** is capture only, because the analyzer never plays at that rate. It is offered for an
  analyzer only after that analyzer's own 384 kHz check has passed both its parts, with the firmware it runs now.
  - The check is on the Analyzer page. Its first part runs with nothing playing. Its second part needs a DAC played from
    this computer.
  - The check is built and tested on the simulated analyzer. Until it has run on a real unit, the rate stays greyed
    out there.
  - The check does not measure the response from 86 to 173 kHz, the level calibration beyond its two tones, the
    rejection above 192 kHz, or the inputs' absolute polarity at 384 kHz.
- **DSD from Timbrescope's own playback**: the Audio device route and automatic file playback play PCM only. For DSD,
  choose manual file playback and use a player that passes DoP through untouched. Native DSD, the search-based DSD
  modulators and a notch fixture ahead of the analyzer are left for later too.
- **Acoustics**: Timbrescope measures electronics. Microphones and rooms are outside its scope.
- **The QA451 load**: it is not supported, because no QA451 has been on the bench.
- **A signed installer**: Timbrescope runs from this checkout.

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
.venv/bin/python -m pytest -q -n 8 tests/test_x.py  # the tests of one file (no hardware); the whole suite is some 9,500 tests
.venv/bin/python -m app --smoke                      # the window clicks through every page by itself, on the demo, in shards at once: about a minute
.venv/bin/python scripts/window_follows_api.py       # the real window, kept off screen, driven over HTTP
```

The window's self-test (`--smoke`) runs in 13 shards at once:

- Each shard is a process with a hidden window and a temporary folder of its own, set up with only what its steps need.
- In the shards whose steps do not watch the clock, the simulated analyzer runs 64 times faster. The data are the same
  as at real time; they only arrive sooner.
- Ctrl-C stops every shard and leaves nothing behind.
- `--smoke-serial` runs the self-test as one sequence in one window at real time, as it ran before (about fifteen
  minutes). `--smoke-shard NAME` runs a single shard.

On the analyzer:

- `python -m app --smoke-hw` runs the window's self-test with the outputs off, so it needs no hookup.
- `scripts/window_follows_api.py --hw` only listens.
- Everything that plays a tone takes `--by "who confirmed the hookup, and how"` and is meant for a loopback:
  `scripts/bench_pass.py`, `scripts/app_api_check.py`, `scripts/window_follows_api.py --hw --tones`, and the driver's
  own checks (`drive_check.py`, `wave_check.py`, `imd_check.py`, `xtalk_check.py`, `ir_check.py`, `analysis_check.py`,
  `peaks_noise_check.py`, `live_overlap_check.py`, `glitch_check.py`). Their summaries are in `captures/`.

`tests/test_api_audit.py` maps every click in the window to a route of the API, and `tests/test_every_route.py` calls
every route over HTTP.

## Credits

The USB protocol is QuantAsylum's, as published in [PyQa40x](https://github.com/QuantAsylum/PyQa40x) (MIT License,
Copyright (c) 2026 QuantAsylum) and in their [QA40x_BareMetal](https://github.com/QuantAsylum/QA40x_BareMetal) example;
see `NOTICE.md`. Observations from [ASIO401](https://github.com/dechamps/ASIO401) are cited where they are used.

Timbrescope is not affiliated with or endorsed by QuantAsylum. No licence has been chosen for this repository's own
code yet.
