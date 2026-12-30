# Timbrescope

Timbrescope is a Mac app for the QuantAsylum QA403 audio analyzer. It communicates with the analyzer directly over
USB, so you don't need Windows, a virtual machine or QuantAsylum's software. It saves every run and explains each
setting and reading in plain words.

So far it has been tested on Apple silicon with a single QA403: on loopback cables, a phono stage, amplifiers and a
DAC. Some measurements have so far run only on the simulated analyzer (see [Status](#status)). There is a disk image to
install it from ([Install](#install)), for Macs with Apple silicon.

What is planned next, with an estimated date for each release, is in the [plan and timeline](docs/plan.md).

## What it measures

Every measurement page of the program is listed here: sixteen for analogue devices, six more for DACs.

| Measurement | What it covers |
|---|---|
| Level & distortion | Level, THD, THD+N, SNR, SINAD, ENOB; harmonics to H20 with their phase; crosstalk; 1/N-octave bands; the waveform with a trigger; the residual; X–Y; live, with peak hold and a recorder |
| Frequency response | Stepped tones, noise, or log sweeps (averaged, with coherence); gain, phase, Bode, group and phase delay, impulse response, step response, a spectrogram of the sweep, harmonics against frequency, Nyquist and Nichols plots; RIAA for phono stages |
| Noise & hum | Noise in a band, unweighted or weighted (A, C, ITU-R 468, CCIR-ARM, CCIR-RMS, RIAA or a curve of your own); hum lines; noise density; spectrogram; live; cross-correlation averaging through a splitter |
| Stepped frequency sweep | THD+N, harmonics, gain and phase against frequency, with a noise-floor trace; levels in volts or watts at the output; can record tones from an external source (a test record, a CD, a tape, a DAC playing a file) |
| Stepped level sweep | THD+N, harmonics, gain and phase against level, with a noise-floor trace; levels in volts or watts at the output |
| Crosstalk sweep | Crosstalk vs frequency, stepped or swept |
| Output & input impedance | Output impedance and damping factor from two loads; input impedance through a known series resistor |
| CMRR | Rejection of common-mode signals |
| Square & triangle response | Rise time, overshoot, ringing, tilt |
| IMD | SMPTE, DIN, CCIF, DIM, tones of your own, multitone, noise power ratio, three tones; against level or frequency |
| Maximum output | The level at a given distortion: at one frequency, across the band, or with bursts based on CEA-2006 |
| Data logging | Readings at set intervals or by hand |
| Switching transients | The largest excursion at switch-on, switch-off, a relay or a mute |
| Wow & flutter | From a test tone on a record or tape: weighted and unweighted peak and RMS, the speed error, the speed's spectrum |
| Signal generator | Sines, two tones, bursts, AM, FM, noise, a WAV file |
| Impedance | A part's impedance against frequency, through a series-resistor jig |

For a DAC (PCM and DSD), Timbrescope supplies the digital test signals and the analyzer only listens. Level &
distortion, Noise & hum, the stepped sweeps, Crosstalk sweep, IMD and Data logging measure a DAC too; these six pages
are for DACs only:

| DAC measurement | What it covers |
|---|---|
| DAC: device and path | The maximum input level and the output there, the gain, the DAC's clock against the analyzer's, DSD's offset against PCM; the signal path checked by measurement on every run |
| Noise modulation | Whether the noise changes with the signal: signal modulation noise and low-level noise modulation, both from AES17-2020 |
| Out-of-band tests | Out-of-band noise, images, the reconstruction filter's pass band, edge, ripple and stop band, intersample peaks and headroom, the impulse and step, compression at full scale against frequency |
| Low-level signals | A −90.31 dBFS tone as an averaged waveform, a monotonicity staircase, a small tone on DC offsets, the offset sweep for idle tones, a test for a shortened word |
| J-test & jitter | The J-test with a high and a mid-band tone: sidebands read as jitter |
| Impulse & step response | From one test file, played on this computer or on any player: how long the filter rings before and after the peak, and how far a step overshoots |

The DAC pages follow AES17-2020 where it has a method: maximum levels, gain and compression, frequency response, gain
matching, interchannel phase, polarity, THD+N (also against frequency and level), dynamic range, idle channel noise,
crosstalk, difference-frequency and modulation distortion, gain non-linearity, gain stability, power-line products,
phase linearity and group delay, images and overload. Every headline figure is compared with the analyzer's own,
which Characterise on the Analyzer page measures.

**Test sequences** run a kind of device as one job, with limits: built in, or your own.

[docs/measurements.md](docs/measurements.md) describes each measurement in full, with the tools for reading results,
the window and how Timbrescope names standards.

## What you need

- For the disk image: a Mac with Apple silicon and macOS 13.3 or later. Nothing else has to be installed. The image is
  built for macOS 13.3, but it has been started only on macOS 27.
- To run from a checkout: a Mac with macOS 13.3 or later and [Homebrew](https://brew.sh) installed. Timbrescope has been
  tested only on Apple silicon.
- A QA403 is optional: demo mode simulates the analyzer, so you can try every feature without one.
- For a first measurement, BNC cables to connect the analyzer's outputs to its own inputs: two per channel for a
  balanced loopback, or one per channel and a shorting cap on each IN− for an unbalanced one.

## Install

### From the disk image

1. Download `Timbrescope-<version>-arm64.dmg` from a release that has one, on this repository's
   [Releases page](https://github.com/btfosco/timbrescope/releases).
2. If Timbrescope is running, quit it. Then open the image and drag Timbrescope onto Applications. If an older Timbrescope is
   there, let the Finder replace it. Your projects and settings are saved elsewhere and stay.
3. Eject the disk image. Timbrescope can't be uninstalled when it was opened from there.
4. Open Timbrescope from Applications. It is not signed by a developer that Apple has identified, and not notarized, so macOS does
   not open it the first time, and says so. Close that message without moving the app to the Trash.
5. In System Settings, open Privacy & Security and find the line about Timbrescope, below the other settings there. Choose
   Open Anyway beside it, then confirm what macOS asks. It may want your password. The line is there only for a while
   after step 4: if you don't see it, do step 4 again.

From then on, Timbrescope opens with a double-click. A newer version needs all these steps once more.

- **Without permission to change Applications**, make a folder named Applications in your home folder and drag Timbrescope there
  instead.
- **On a Mac that an organization manages**, its rules may not allow an app like this one at all. Then only the
  organization can change that.
- **macOS asks once whether Timbrescope may use the Documents folder**, because your projects are saved there. If the answer was
  no, Timbrescope says so when it opens, and closes. Let it use the Documents folder in System Settings, under Privacy &
  Security, and open it again.

### From a checkout

```sh
brew install libusb python@3.13
git clone https://github.com/btfosco/timbrescope.git
cd timbrescope
/opt/homebrew/bin/python3.13 -m venv .venv
.venv/bin/python -m pip install -e ".[app,dev]"
```

The `app` extra adds the window and the graphs; `dev` adds the test tools. A script that uses only the `qa403` package
(Timbrescope's own USB driver and measurement engine) needs just `pip install -e .`. The app and the `qa403` package
both need Python 3.12 or later.

No system driver or kernel extension is needed. The QA403 is a plain USB device, not an audio device, so the analyzer
never goes through Core Audio. Timbrescope uses the Mac's audio output for two things only: playing a DAC
measurement's test signals ([docs/dac-playback.md](docs/dac-playback.md)), and the Listen button, which plays a run's
residual through the Mac's sound output (whatever device macOS has selected). Playing to a device has not yet been
tried on the bench with a real DAC.

## New releases

When Timbrescope opens its window, it asks GitHub once, in the background, which release is the latest. If that one is
newer than yours, a line in the window says so, with a link to its page, which opens in your browser. The app never downloads or
installs anything. Drafts and pre-releases are not offered. Without a whole answer within 5 seconds, nothing is shown.

The question is one ordinary web request to `api.github.com` that carries the app's name and version. It sends nothing about
your projects, your settings, your Mac or your analyzer. GitHub sees your network address, as every website does. The app goes
nowhere else, even if the answer sends it on to another address.

To turn it off, open the Analyzer page and set Check at startup, under New releases, to Off. The setting takes effect when the
app is next opened. If the app can't read the setting, it asks nothing. With `--headless` it never asks GitHub.

## Remove it

**The installed app**: choose Uninstall Timbrescope in the menu named Timbrescope. A question names everything that goes to the
Trash, and what stays. Only a person can start it: no script and no request can.

With Keep my settings on, as it is at first, the app goes to the Trash with this folder:

- `~/Library/Caches/com.btfosco.timbrescope`: temporary files of the window

With it off, these go too. Some may not exist:

- `~/.timbrescope`: settings and logs, with your presets, your own sequences and the analyzer's characterisation
- `~/Library/WebKit/com.btfosco.timbrescope`: what the window remembers, such as the layout and the appearance
- `~/Library/HTTPStorages/com.btfosco.timbrescope`: the same, saved by macOS for the window
- `~/Library/HTTPStorages/com.btfosco.timbrescope.binarycookies`: the window's cookies
- `~/Library/Saved Application State/com.btfosco.timbrescope.savedState`: where the window was
- `~/Library/Preferences/com.btfosco.timbrescope.plist`: settings that macOS keeps for the app

What to know about it:

- **Your projects are never touched.** They are in `~/Documents/Timbrescope`, unless you chose another folder.
- **It is refused, and nothing is moved**, while something runs, plays or is being written, while an audio device is held or
  its settings are still to be put back, while another Timbrescope runs on this Mac, and where the app can't be moved. It is
  refused too where a project lies in one of these folders, or where one of them is a link to another place. The message says why and what to do.
- **A file in `~/.timbrescope` that Timbrescope did not put there** keeps that folder where it is. The message at the end says so.
  In its folder `recipes`, that is every file that is not a sequence. Your own sequences go with the settings.
- **A Timbrescope that runs from a checkout on the same Mac uses the same settings**, those in `~/.timbrescope`. To remove only
  the app, leave Keep my settings on.
- **macOS may write a few small files again** while the app closes: the file in `Preferences`, and nearly empty folders in
  `Caches`, `WebKit`, `HTTPStorages` and `Saved Application State`. They hold none of your work, and you can move them to the
  Trash yourself.

**From a checkout** there is no such command. Quit Timbrescope, then move these to the Trash yourself: the checkout's folder,
`~/Applications/Timbrescope.app` if you made one, `~/.timbrescope` (unless an installed app is to go on using it) and the compiled
library in `~/Library/Caches/Timbrescope`, which the installed app neither uses nor removes. In the Finder, Go > Go to Folder opens a
folder by its path. The window of a checkout saves its data under Python's own name (`org.python.python`), together with that of
any other Python program, so leave that where it is.

**An installed app that no longer opens**: move it and the folders listed above to the Trash yourself.

## Start it

Open Timbrescope from Applications. To try it without an analyzer, click Connect in demo
mode on the Analyzer page. From a checkout:

```sh
.venv/bin/python -m app --demo    # with the simulated analyzer
.venv/bin/python -m app           # with the QA403 plugged in
```

In demo mode the simulated analyzer is wired as a loopback; Demo device, on the Analyzer page, connects a simulated
line stage, amplifier or feedback loop instead. A real QA403 connects automatically, and the indicator in the top bar
turns green and shows QA403. Only one program can use the analyzer at a time, so quit QuantAsylum's application and
make sure that no virtual machine has claimed the USB device.

Optionally, `.venv/bin/python scripts/make_app.py` puts a Timbrescope.app in `~/Applications` that starts this
checkout with a double-click and logs to `~/.timbrescope/app.log`. It is not signed, so build it on the Mac where you
will use it, and again if you move the checkout. The script never replaces an installed Timbrescope.app that is already in that
folder: move that one first, or name another folder with `--dest`.

## A first measurement

This takes about ten minutes and needs only the loopback cables (plus shorting caps for an unbalanced loopback).
With only the loopback cables connected, nothing can be damaged. The same steps are in the app's Guide, under "A first
measurement, step by step".

1. Connect each output to its own input. Balanced: OUT L+ to IN L+ and OUT L− to IN L−, and the same for R.
   Unbalanced: OUT L+ to IN L+ and OUT R+ to IN R+, with a shorting cap on each IN−. Skip this in demo mode.
   Connecting to a real analyzer plays no test signal, but it can put a click on the outputs: it sets the sample rate
   where that differs, which resets the converters. Have only the cables connected when Timbrescope starts.
2. On the Projects page, where the app starts, give the project a name. Choose Test sequence, then Use an existing
   sequence, then Analyzer baseline from the list. Choose Unbalanced or Balanced to match the cables. Click Create the
   project.
3. Open Test sequences and click Run on Analyzer baseline. Compare the hookup sheet with your bench, tick each line,
   and click Confirm and run. No test signal plays before that.
4. Within a minute or two, the sequence measures the analyzer's noise, level, distortion, response and crosstalk, and
   marks each step that has a limit as Pass or Fail. It saves the analyzer's own noise and distortion, against which
   analogue readings are judged. To save this baseline at every sample rate (48, 96 and 192 kHz), click
   Characterise on the Analyzer page.
5. Open Level & distortion, turn Continuous off and click Run. A sentence above the result cards describes the result,
   and the (i) button beside any item explains it.

To measure a real device, make a project and select the type of device under Test sequence. The project opens with a
sequence for that type of device, with suitable limits.

## Safety

| Limit | Value |
|---|---|
| Resting state: on connect and on close | Outputs silent; input range +42 dBV (attenuator in), output range −12 dBV, streaming off |
| After an error while a signal plays | Outputs disarmed and silent; the input and output ranges stay as they were |
| Output ceiling | 1.414 V peak at the device, the peak of a 0 dBV sine |
| Raised ceiling (Generator level limit, Project page) | Up to +17.5 dBV, for a device that needs more than 1 V RMS in |
| The analyzer's characterisation | Up to +16.5 dBV, in loopback only |
| Input limit | Connect nothing over ±40 V (peak, DC included) to the analyzer, except through a divider rated for it. |
| The QA403's own input ratings | 40 V RMS, ±40 V DC, ±56 V of peak and DC together |
| Outputs | 100 Ω per leg, for loads of 200 Ω or more |

The number of an input range (0 to +42 dBV) is the largest sine wave that the range measures without clipping. It is
not a voltage that the input can withstand. Levels and the ceiling are voltages at the device: with a balanced output,
each leg plays half.

### Before anything plays

- A signal plays only after you confirm the hookup, including whether the outputs are wired balanced or unbalanced.
  Changing anything that the hookup check states withdraws the confirmation: the wiring, the channels, the test
  configuration, the device's name, its load or the load's rating, a gain before the inputs, an attenuator, or a raised
  ceiling. So does opening another project.
- A level you type at the generator stays at or under 0 dBV, whatever the project allows. Above 0 dBV, the analyzer
  plays only after it has measured the device's gain. That happens when you set a level at the device's output, run a
  level sweep set that way, or use the Maximum output search. The analyzer's characterisation, below, is the only
  other exception.
- If you enter External attenuation on Signal path, the analyzer raises its output by that many dB, so the device
  still receives the level you set. The hookup check names the attenuator and asks for confirmation again whenever its
  value changes. Without the attenuator in place, the device would receive the full raised level.
- Don't short an output or leave a terminator on it.
- With a Load power rating entered on the Project page, a level set at the device's output (volts or watts) that is past
  the rating is refused before anything plays. A level set at the generator cannot be refused beforehand, because the
  device's gain is not known: a run that measured more than the rating says so afterwards in red, a stepped sweep stops
  before a step that it expects to pass the rating or after the first step that did, and Level over time stops if its
  first reading passed it.

### Levels set at the output, and sweeps

- A level set at the device's output, in volts or watts, is found by a probe tone that climbs from 80 dB to
  40 dB below the target, never below −100 dBV or above −20 dBV. Timbrescope refuses the level if reaching it would
  take the generator above the ceiling or put more than 40 V peak on the inputs.
- A level sweep is refused if its highest level would put more than 40 V peak on the inputs, and a running sweep stops
  before any step that would do so. A sweep that would go above the ceiling ends at the ceiling instead, unless its
  first step is already above the ceiling, in which case the sweep is refused.
- The power-amplifier sequences sweep up to the power that the inputs allow into the load (about 90 W into 8 Ω), or up
  to four times the rated output for a solid-state amplifier and sixteen times for a valve amplifier, whichever is
  lower.

### The input limit

Keeping to the input limit is your responsibility. Timbrescope cannot detect a high voltage before it reaches the
inputs, and its software stop is a last resort:

- it stops a run that plays a signal, a DAC run, or a recording of the inputs, once a block has been read in which a
  sample is more than 0.1 dB past the limit (about 40.5 V peak);
- it works only on the +30 dBV input ranges and above, because the lower ranges clip first;
- it never sees DC or a voltage common to both input legs, because the inputs are AC-coupled and measure the
  difference;
- it cannot stop your own player when that player is playing a DAC's test files.

Connect anything that could exceed the limit only through a divider or interface rated for it, with the device off
and discharged.

### The analyzer's characterisation

The characterisation measures the analyzer's outputs into its own inputs (harmonics, range steps and the like) at 48,
96 and 192 kHz. It saves the analyzer's figures for DAC measurements and its baseline for analogue ones. It runs in
loopback, with no device connected.

- **Starting it**: with no project open, click Characterise on the Analyzer characterisation card. The card is on the
  Projects page and the Analyzer page. The sheet "Characterise this analyzer" opens and the outputs turn off.
- **From inside a project**: click Close the project and characterise on the Analyzer page. This closes the project,
  shows the Analyzer page and opens the sheet, set to the project's input wiring. The project's settings and saved runs
  are not affected. Its hookup confirmation, Undo and Redo history and graph overlays are cleared. Any unsaved
  continuous reading is lost. To return to the project, click Reopen on the Analyzer page. Reopen is available until you
  open a project, quit Timbrescope, or move, rename or delete the project's folder. You can also open the project from
  the Projects page.
- **Confirmation**: it needs no project. You confirm the hookup and the level on the sheet, and the confirmation
  applies only to the analyzer that is connected. Only the sheet's own confirmation starts it; the page's hookup
  confirmation never does.
- **Level**: 0, +10 or +16.5 dBV, chosen on the sheet. A script can start the characterisation with a project open. The
  characterisation then never plays above the project's Generator level limit. It never changes that limit.
- **Tones above the level**: no tone exceeds the chosen level. A point that would need a louder tone is skipped. Its
  reading shows a dash, with a note that says the level that would let it play. A range step above the level is
  measured with the tone at that level instead.
- **During the run**: it refuses any step that plays while a DAC is the signal source, asks for each rewiring as a
  numbered list, and saves each step as it finishes.
- **Stopping**: it stops at once if the signal source becomes a DAC, the open project's Generator level limit drops below the chosen
  level, or a different analyzer reconnects after a change of sample rate. A tone already playing stops as soon as its
  authorisation is withdrawn.

### The driver

The driver writes only to registers that QuantAsylum has published. It never touches the analyzer's firmware-update
mode, which has a USB identity of its own.

## Projects

- A project is a folder, `Name.qa403`, by default in `~/Documents/Timbrescope`. Every measurement needs an open
  project; the analyzer's characterisation does not.
- It holds the device's settings and limits, every run's settings, results and raw recordings, the reports and the
  log, saved as they happen. A continuous reading is saved only when you press Save. Saved recordings let you analyse any run again with other settings.
- On the Projects page you create a project, or click Browse / Open Recent Project to open, delete or import one. Deleted
  projects go to the Trash.
- A new project takes four steps: give it a name, choose Manual mode or a test sequence, choose how the signal path is
  wired (Unbalanced, Balanced or Mixed), then click Create the project. A step is greyed until the steps before it are
  complete. For Mixed, you choose the wiring of each end. No wiring is chosen for you.
- In a new project for a DAC, Signal source is File playback, Playback mode is Automatic and no Playback device is chosen.
  In every other new project, Signal source is Generator.
- A new project starts with the default settings. Only its name, its test sequence and its wiring are set when you
  create it. For a DAC, Signal source is also set to File playback. A project that you open again has the settings it
  was left with.
- With a project open, the top bar shows its name. Click Projects beside it to close the project and return to the
  Projects page. With no project open, the top bar has two pages: Projects and Analyzer.
- You can use the Analyzer page without a project. It has the connection, the characterisation, the 384 kHz check, demo
  mode and diagnostics.
- Click Export all project settings to write a `.qa403setup.json` file with the settings of all measurement pages, the
  signal path and the limits. The details of the device are not included. Any other project can import the file. You can
  export a whole project as a `.zip`.
- Runs take names and notes, notes can be pinned to a graph, runs can be copied to another project, and deleted runs
  go to the project's trash.
- PDF reports can hold any view, results graded against limits, harmonics, and runs overlaid or side by side; CSV
  reports hold the readings. Graphs save as pictures, recordings as WAV files, and LTspice simulations can be drawn
  over measurements.

## Driving it from a script

Everything the window does goes through a local HTTP API. Each time Timbrescope starts, it writes its address and a
new token to `~/.timbrescope/api.json`.

Save these lines as `demo.sh` in the repository's folder, and run it with `sh demo.sh`:

```sh
.venv/bin/python -m app --demo --headless &            # no window: the API only
APP=$!
until .venv/bin/python -m app.client status >/dev/null 2>&1; do kill -0 "$APP" 2>/dev/null || exit 1; sleep 0.5; done     # until it answers
.venv/bin/python - "$APP" <<'CHECK' || { kill "$APP" 2>/dev/null; exit 1; }
import json, pathlib, sys
from app.client import Client
started = json.loads((pathlib.Path.home() / ".timbrescope" / "api.json").read_text())["pid"]
if started != int(sys.argv[1]) or Client().status()["demo"] is not True:
    sys.exit("Another Timbrescope is running, not this demo. Quit it first. Nothing was changed.")
CHECK
.venv/bin/python -m app.client new-project "From the shell"
KEY=$(.venv/bin/python -m app.client hookup | .venv/bin/python -c 'import json, sys; print(json.load(sys.stdin)["key"])')
.venv/bin/python -m app.client confirm --by "the simulated analyzer: no bench to ask" --key "$KEY"    # the checks read
.venv/bin/python -m app.client run thd --wait
.venv/bin/python -m app.client readings thd
.venv/bin/python -m app.client quit
```

The check in the middle matters. Only one Timbrescope runs at a time, so if one is already open, the demo does not
start, and without the check the commands would reach the open one, perhaps with a real analyzer connected, and confirm
its hookup. If the check fails, the script also stops the demo that it was starting.

`python -m app.client --help` lists the commands; `app.client.Client` has a method for every endpoint. On a real
analyzer, a script should confirm the hookup only after someone has checked the wiring at the bench. An open window
follows a script's runs as they happen, and a script can set its zoom, cursor, Guide topic or appearance.
[docs/api.md](docs/api.md) is the guide; [docs/api-reference.md](docs/api-reference.md) lists every endpoint.

## When something misbehaves

- **The analyzer isn't found.** Check the cable, quit QuantAsylum's application, and release the USB device from any
  virtual machine. The banner says what Timbrescope found; Connect tries again.
- **A reading looks wrong.** Warnings for a clipped input, and for lost data or glitches in live mode, stay up until
  you clear them or start the next run. A run whose figures may not reflect the device is marked Suspect, with the
  reasons. The Guide's topic "Troubleshooting from the readings" explains what to check.
- **Sending evidence.** In live mode, Record saves the input signals as a WAV file. On the Analyzer page, "Make a
  diagnostics bundle" creates a zip of the logs, the settings, the results of the last five runs, the analyzer's
  status and calibration, recent requests and version numbers. It omits recordings and the analyzer's serial number
  but holds your project's names and notes, so check it before sending. Run records carry the serial number; WAV
  exports carry a random unit label unless you ask for the serial.
- **Logs**: `~/.timbrescope/events.log`, rotated as it fills.

## Status

The figures come from one analyzer; [docs/bench-log.md](docs/bench-log.md) has the dated passes.

| Area | Where it stands |
|---|---|
| Every measurement that runs on a loopback, at 48, 96 and 192 kHz; live mode; the loopback test sequences and the baseline they save; reports and exports | Checked on the QA403 (last full pass 12 November 2026): THD+N −107.4 / −107.3 dB at 1 kHz and 0 dBV, flat within ±0.015 dB, noise −112.2 dBV |
| The driver against QuantAsylum's application | Checked on the QA403: level within 0.011 dB, THD+N within 0.1 dB |
| A raised ceiling to +17.4 dBV; a limit curve; a solid-state phono stage; unplugging and reconnecting; the window | Checked on the QA403 |
| Amplifiers | Measured on the QA403 by the maintainer; the bench log has no dated pass for them |
| DAC measurements from test files played by an outside player, Impulse & step response among them | Run on the QA403 with a real DAC (December 2026); the bench log has no dated pass for them |
| Output and input impedance, CMRR, the jig, device sequences with loads, load ratings, overload recovery, levels in watts, valve phono sequences, external attenuation, menu items | Checked on the simulated analyzer; the bench log has no pass for them |
| The characterisation run from the app, the 384 kHz check, playing to a DAC through the computer's audio output | Checked on the simulated analyzer only |
| The 384 kHz sample rate | Built, for recording only. It stays greyed out until the analyzer in use has passed its own 384 kHz check, and no real unit has been through that check yet |
| DSD played by Timbrescope, native DSD, search-based DSD modulators, a notch fixture | Left out; for DSD, use manual file playback with a player that passes DoP untouched |
| Acoustics | Excluded: Timbrescope measures electronics |
| The QA451 load | Not supported |
| An installer | A disk image for Apple silicon, not signed or notarized: macOS asks before the first start ([Install](#install)). It is built for macOS 13.3 and later. Its app has been started on the Mac that built it (macOS 27), in demo mode only: without its window, where it also measured, and with it. With the window open, it was checked through its API: it found a newer release at a stand-in for GitHub, got a real answer from GitHub over HTTPS, and had no way to be uninstalled through the API. Nobody has yet looked at its window or chosen Uninstall Timbrescope from its menu. It has not been tried on a Mac that never had Timbrescope, on an older macOS, or with a QA403 |

What comes next, and roughly when, is in [docs/plan.md](docs/plan.md): the coming releases in order, with an estimated
date for each.

## How it fits together

| Part | What it is |
|---|---|
| `qa403/` | The USB driver, safety layer, basic measurements and simulated analyzer, usable from Python without the app |
| `dac/` | What is special to DACs: test signals and files, playing to a device, simulated DACs, and the DAC measurements |
| `app/` | The Mac app: a controller behind a local HTTP API, with the window as one client |
| `app/ui/help.json` | The Guide: notes, page guides, tutorial, glossary and handbook |
| `docs/` | The documents: what each one holds is in [docs/README.md](docs/README.md). Three of them are records: `changes.md` (every release), `backlog.md` (what is open) and `plan.md` (what comes next, and roughly when) |
| `scripts/` | Checks for developers, checks for a real analyzer, the app builder: see [scripts/README.md](scripts/README.md) |
| `tests/` | Tests on the simulated analyzer: see [tests/README.md](tests/README.md) |
| `captures/` | History: summaries, figures and pictures from the bench, and three recordings, all of November 2026 |
| `mockup/` | History: two mockups of the main window, of November 2026 |

## Tests

```sh
.venv/bin/python scripts/sanity.py                            # the quick check: about a minute
.venv/bin/python -m pytest -q -n 4 tests/test_protocol.py     # the tests of one file
.venv/bin/python -m app --smoke                               # the window clicks through every page of the demo by itself: about a minute
.venv/bin/python scripts/check.py --jobs 8 --out /tmp/check   # the release check: the whole suite (about 13,400 tests at 0.72.0) and the self-test
```

None of these needs an analyzer. The release check ends with CHECK PASSED or CHECK FAILED. On a 10-core Apple silicon
Mac the whole check took about 3 hours with `--jobs 2` at version 0.70.0 (27 December 2026). More workers shorten it; it
has not been timed with `--jobs 8` at this size. [docs/testing.md](docs/testing.md) explains each check, what it needs,
and the separate checks for a real analyzer, which are for a loopback and for a person at the bench.

## Contributing

Read [CONTRIBUTING.md](CONTRIBUTING.md) first: the terms, the house rules, the checks to run and what a
change must show.

## Credits

The USB protocol is QuantAsylum's, as published in [PyQa40x](https://github.com/QuantAsylum/PyQa40x) (MIT License,
Copyright (c) 2026 QuantAsylum) and in their [QA40x_BareMetal](https://github.com/QuantAsylum/QA40x_BareMetal) example;
see [NOTICE.md](NOTICE.md). Observations from [ASIO401](https://github.com/dechamps/ASIO401) are cited where they are
used.

Timbrescope is not affiliated with or endorsed by QuantAsylum.

Timbrescope has no licence: all rights are reserved. Copyright 2026 The Timbrescope Authors. To use the code beyond
reading it, or to contribute, agree the terms with the maintainer first ([CONTRIBUTING.md](CONTRIBUTING.md#terms)).
