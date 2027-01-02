# How the program is built

This page is a map of the code for a contributor. It says which package does what, where safety is enforced, how one
run goes from a click to a saved result, and which places assume a QA403. It is a guide, kept up to date by hand: when
the code and this page differ, the code is right, and the page should be corrected in the same change.

It names modules and functions, not line numbers. Sizes and counts are of version 0.79.0.

**On this page:** [Packages](#the-three-packages) · [The driver](#the-driver-in-layers) ·
[The DAC package](#the-dac-package) · [Safety](#where-safety-is-enforced) · [Simulation](#what-is-simulated) · [The app](#the-app) ·
[The installed app](#the-installed-app) · [New releases](#the-check-for-newer-releases) · [Storage](#what-is-stored-where) · [One run](#one-run-from-a-click-to-a-saved-result) ·
[Names](#a-map-of-names) · [Modules of app/](#modules-of-app-whose-names-do-not-say-what-they-hold) ·
[QA403 assumptions](#where-a-qa403-is-assumed) · [Known, not yet put right](#known-and-not-yet-put-right)

## The three packages

| Package | What it holds |
|---|---|
| `qa403/` | The USB driver for the analyzer, its safety rules, the simulated analyzer, and the basic measurement arithmetic (spectrum, THD, THD+N, noise, sweeps). It can be used alone from Python. |
| `dac/` | Everything special to measuring a DAC (a digital-to-analogue converter): test signals, test files, playing to an audio device, simulated DACs, bringing the DAC's clock and the analyzer's together, and the DAC measurements. |
| `app/` | The Mac app: the controller, the acquisition and analysis of each measurement, the HTTP API, storage, reports, and the window (`app/ui/`). |

### The imports as they are

The three packages form a cycle. This is how the code stands, not a rule to follow:

| From | To | Where |
|---|---|---|
| `app` | `qa403` and `dac` | Almost every module. This is the intended direction. |
| `dac` | `qa403` | When the module loads: `dac/filters.py`, `dac/spectra.py`. Inside functions: `dac/meas/spectra.py`, `dac/run.py`, `dac/signals/response.py`, `dac/sim/presets.py`. |
| `qa403` | `dac` | `qa403/measure.py` imports `dac.thresholds` (constants only). |
| `dac` | `app` | Inside functions only: `dac/meas/spectra.py` imports `app.engine` and `app.imd`; `dac/names.py` imports `app.terms`. |

So `qa403` alone needs `dac` to be present, and two DAC functions need `app`. Do not add more imports from `dac` or
`qa403` to `app`.

## The driver, in layers

| Layer | Module | What it knows |
|---|---|---|
| Wire format | `qa403/protocol.py` | USB identifiers, registers, the calibration page, the scaling between samples and volts. Pure functions: it opens nothing. |
| Transport | `qa403/transport.py` | Moving bytes. `Transport` is the interface, `UsbTransport` the real one (libusb). It knows nothing about ranges, volts or safety. |
| Instrument | `qa403/analyzer.py` | Class `QA403`: connect, ranges, arming, single acquisitions, and the safety rules. |
| Continuous streaming | `qa403/live.py` | `LiveSession`: blocks one after the other without a break, for continuous mode and for listening runs. |
| Helpers | `qa403/signals.py`, `arrivals.py`, `acquisitions.py`, `scheduling.py`, `errors.py` | Test signals; whether a stream lost frames; when an acquisition is repeated; thread priority; the errors. |

The driver ends there. **Measurements begin** in `qa403/measure.py` (the reading of one recorded block),
`qa403/sweep.py` (stepped sweeps) and `qa403/response.py` (impulse and step response), and go on in `app/engine.py`
and its sister modules (`app/imd.py`, `app/xtalk.py` and others) and in `dac/`.

[protocol.md](protocol.md) records what is known about the hardware and from which source.

## The DAC package

`dac/` does everything that is special to a DAC, for PCM and DSD. A signal is described once, as a `SignalSpec` in
`dac/model.py`. The signal library makes it, a sink carries it to the DAC, the analyzer records the DAC's output, and the
recording is brought onto the DAC's clock before anything is measured.

| Folder or module | What it holds |
|---|---|
| `dac/signals/` | The test signals. `make` takes a `SignalSpec` and returns the signal: tones, noise and multitones, and the sweep for the impulse and step response. |
| `dac/dsd/` | DSD signals: the 1-bit modulators and their two profiles for each DSD rate (`profiles.py`), the checks made on each profile (`checks.py`), and `render`, which makes the stream. `pieces.py` runs a modulator over a long signal in pieces, so that the signal need not be in memory as a whole. `reference.py` defines the modulator loops. |
| `dac/native/` | The same loops in C, which must give the same bits as `dac/dsd/reference.py`, and the inner loop of the resampler. Compiled on first use. |
| `dac/files/` | The file formats (`wav.py`, `dsf.py`, `dsdiff.py`), DoP frames (`dop.py`), the audible header of a test file, and the list of a set of test files. |
| `dac/sink/` | Where a signal goes. `base.py` has the interface and the conditions that a device must meet before anything plays. The sinks are an audio device of the Mac (`device.py`), test files (`files.py`) and the simulated DACs (`simulated.py`). `restore.py` and `guard.py` put an audio device's settings back, however the app ends. |
| `dac/run.py`, `dac/capture.py` | Playing a signal and recording it, and the choice of the input range |
| `dac/clock/` | The DAC's clock against the analyzer's: the ratio and its drift, resampling onto the DAC's grid, and lost frames |
| `dac/pathcheck.py` | The checks that the signal reaches the DAC unchanged. They run with every DAC measurement. |
| `dac/meas/` | The measurements, each a function that takes a `MeasInput` and returns a `Result`: those of AES17, those for DSD, and others |
| `dac/sim/` | Simulated DACs ([below](#what-is-simulated)) |
| `dac/names.py`, `dac/text.py` | The names and figures that a person reads |
| `dac/thresholds.py`, `dac/checkvalues.py` | Every threshold and default, each once and with its source; the values that tests compare with |
| `dac/levels.py`, `dac/filters.py`, `dac/spectra.py`, `dac/dither.py`, `dac/grid.py`, `dac/response.py` | The arithmetic: levels, AES17's filters, spectra, dither, loop lengths and frequencies, and the analysis of an impulse response |

What the citations in this code refer to is in [dac-sources.md](dac-sources.md).

## Where safety is enforced

The [Safety section of the README](../README.md#safety) states the limits for the user. This table says which code
holds them. No change loosens any of them: see the house rules in [CONTRIBUTING.md](../CONTRIBUTING.md#house-rules).

| Layer | What it refuses or does by itself |
|---|---|
| `qa403/protocol.py` | `pack_write` refuses every register that is not in `PUBLISHED_REGISTERS`. `pack_read` accepts those and `STATUS_REGISTERS`, which can only be read. The simulated analyzer calls the same functions, so a test meets the same refusal. |
| `qa403/analyzer.py`, at rest | `connect` and `close` write the resting state (`_rest`): streaming off, output range −12 dBV, input range +42 dBV. |
| `qa403/analyzer.py`, before a signal | Nothing plays until `arm` was called (`_check_ceiling`). A signal whose true peak at the device is above the ceiling is refused (`AboveCeiling`). A signal on an output that was not armed is refused (`_need_outputs`). At 384 kHz nothing plays (`_no_playing`, `CaptureOnly`). These checks run again directly before the block is sent. |
| `qa403/analyzer.py`, during and after | A block that read more than 0.1 dB (`INPUT_OVER_DB`) past `INPUT_PEAK_LIMIT_V` disarms the outputs and sets `input_over`, which stays set until the caller clears it (`_inputs_read`). This holds for a block during which a signal played. A silent block is held to the limit only where the caller asked for it (`limit_silent`), as a DAC run does. After an error during a tone the driver disarms and sends silence (`_after_failed_tone`). On the way to the 0 dBV input range it waits at +6 dBV (`set_input_range`). |
| `app/engine.py` and the measurement modules | Levels set at the device's output start with a quiet probe tone (`probe_level`, `PROBE_RUNGS_DB`). A level set at the output that would go past the ceiling, a part's rating or the input limit is refused before it plays. A level set at the generator cannot be refused for a part's rating, because the device's gain is not known: the run's result says afterwards in red that the rating was passed (`parts_checks`), a stepped sweep stops before a step that it expects to pass the limit or after the first step that did (`input_limit_dbv`), and Level over time stops if its first reading passed it. `app/idle.py` does the same for an input whose channel does not play. |
| `app/controller.py` | The hookup confirmation (`confirm_hookup`, `hookup_holds`, `_need_tone_ok`), the project's level limit, one job at a time, and the end of every job: outputs disarmed. The one exception is the setting `analyzer.idle = "Keep playing"`, which keeps the Level & distortion tone playing between runs ([api.md](api.md#safety-what-a-script-may-and-may-not-do), rule 4). A script leaves it `"Off"`. When the driver reports `input_over`, the controller withdraws the confirmation (`_input_limit_hit`). |
| `dac/run.py`, `app/dacsource.py` | For a DAC run: the analyzer's outputs stay silent. Where a saved check of the DAC or a measurement of this run gives its full-scale level, the peak that a part would put on the inputs is worked out before the part plays, and a part past the limit is refused (`_peaks_before`, `peak_on_inputs`). With neither, the first part plays, and the stop comes after its record if that read past the limit. |

One boundary matters to anyone who uses the driver without the app: **`QA403.arm` trusts its caller.** The driver
cannot know whether a person has confirmed the hookup. The app asks; a script that uses the driver directly must ask
itself, as the scripts listed in [testing.md](testing.md#checks-on-a-real-analyzer) do.

## What is simulated

Nothing in the tests or in demo mode needs hardware. Four stand-ins make that possible:

| Stand-in | Stands for | Where |
|---|---|---|
| `FakeAnalyzer` in `qa403/fake.py` | The real USB transport. It answers registers, holds a calibration page, loops the outputs back to the inputs, and adds noise, delay and faults. The driver above it is the real one. | Tests and demo mode |
| `qa403/dut.py` | The device under test: an amplifier, a line stage, a loudspeaker, a feedback loop. Demo device on the Analyzer page chooses one. | Tests and demo mode |
| `dac/sim/` | DACs, each with a clock and faults of its own. A simulated DAC is given to `FakeAnalyzer` as its `source`. `dac/sink/simulated.py` offers them as audio devices. | Tests and demo mode |
| `dac/sink/fakehal.py` | macOS's audio system (`dac/sink/coreaudio.py`), behind the interface in `dac/sink/hal.py`. | Tests |

In demo mode `Controller.connect` builds `QA403(FakeAnalyzer(...))`; otherwise it builds `QA403()`, which opens the USB
device. Everything above that line is the same code. The environment variable `TIMBRESCOPE_AUDIO_LAYER` chooses the
audio layer; the tests set it to `off` ([testing.md](testing.md#what-the-tests-are-kept-away-from)).

## The app

- **`app/__main__.py`** starts everything: the store, the controller, the server and the window. Only one Timbrescope
  runs at a time (`_second_start`): a second start is refused and exits with status 3.
- **`app/controller.py`**, class `Controller`, owns the analyzer, the settings, the open project, the run on show, the
  running job and the hookup confirmation. Every change of state goes through its methods.
- **`app/engine.py`** holds the measurements as pairs of functions in two tables, by measurement id. `ACQUIRE[m]`
  plays and records, and returns a `Raw` (the recordings and what is needed to read them). `ANALYSE[m]` works out the
  results from a `Raw` and the settings. A saved run can therefore be analysed again without the analyzer. DAC runs
  use `app/dacsource.py` for the first half and `app/dacanalyse.py` for the second.
- **`app/settings.py`** is the one schema of every setting: type, choices, default, unit, label. A change to it
  changes the window, the API and `docs/api-reference.md`.
- **`app/server.py`**, class `AppServer`, is the HTTP API. Each route is a method marked `@route`, and the list
  `ROUTES` is what `docs/api-reference.md` is generated from. It listens on 127.0.0.1 only.
- **`app/client.py`** is the Python client and the command line `python -m app.client`.
- **The window** is a web page in `app/ui/`, shown in a native window by pywebview. It is one client of the HTTP API:
  what changes the app's state goes through a route, as a script's request does. Some actions stay in the window, such
  as opening a card (`tests/test_api_audit.py` lists them and holds every click to a route).
  Its scripts are in `app/ui/js/`:

  | Script | What it does |
  |---|---|
  | `core.js` | The calls to the API, the formatting of figures, and the list of actions |
  | `main.js` | Follows the app's state, fetches what the page needs, and turns clicks into API calls |
  | `pages.js` | The header, the navigator, the banners, the table, the footer and the hookup sheet |
  | `panels.js` | The settings of every page |
  | `tiles.js`, `graph.js`, `present.js` | The readings; the graph; a saved run's results |
  | `creator.js`, `help.js` | The sequence editor; the Guide |
  | `selftest.js` | The window's self-test ([testing.md](testing.md#3-the-windows-self-test)) |
- **The token.** Each start makes a new token. The server writes it to `~/.timbrescope/api.json` for scripts and puts
  it into the page it serves for the window. Every `/api/` request must carry it.
- **What a result page shows** is prepared in Python, in `app/present.py` and the `app/present_*.py` modules, and drawn
  by `app/ui/js/present.js`. `app/report.py` and `app/runpage.py` use the same presentation for the PDF and the CSV.

## The installed app

`scripts/make_installer.py` packages the program with PyInstaller into a Timbrescope.app that holds its own Python 3.13,
the packages, the libusb library and the compiled helper library, and puts it into a disk image. In that app
`sys.frozen` is set. The code is the same as in a checkout. These points differ:

| | From a checkout | In the installed app |
|---|---|---|
| Entry point | `python -m app`, or the launcher script that `scripts/make_app.py` writes | `app/installed.py`. It does what that launcher does: `--front-if-running`, `~/.timbrescope/app.log`, an alert with the cause when a start fails. |
| The program's own files (`app/ui/`, `app/recipes/`) | Beside the modules that read them | The same: the package data named in `pyproject.toml` lies in the same folders in the app. No code asks which case it is. |
| The compiled helper library | Compiled on first use into the cache (`dac/native/__init__.py`) | Compiled when the app is built, and loaded from the app (`BUILT_IN`) after the same known-answer check. No compiler is looked for and no cache is used: `TIMBRESCOPE_NATIVE_DIR` and `TIMBRESCOPE_NATIVE_CC` have no effect. `TIMBRESCOPE_NATIVE=off` still works. |
| A process that the program starts (`sys.executable -m NAME`: the guard of an audio device's settings, the parts of the self-test) | Python | The app's own program, which runs the modules listed in `MODULES` in `app/installed.py`. A new module that is started this way must be added there; `tests/test_installer.py` checks it. |
| libusb | Homebrew's | In the app, beside the `usb1` package, which looks there first |
| Matplotlib's list of the Mac's fonts | `~/.matplotlib`, shared with other programs | `~/.timbrescope/matplotlib` (`MPLCONFIGDIR`, set by `app/installed.py`), so that all that the app writes is its own |
| NumPy | The wheel that pip chooses: on macOS 14 and later the one that uses Apple's Accelerate for linear algebra | The same version, built from its source for macOS 13.3, also with Accelerate. NumPy's own wheel for macOS 11 and later has OpenBLAS instead: it is slower here and gives other last digits, so results would differ from a checkout's. |
| Uninstall Timbrescope | Not there | In the app's own menu (`APP` in `app/menus.py`), and not with `--headless` |
| A macOS older than the app supports | Not checked | `app/installed.py` says so in an alert before anything else is loaded |
| Without the compiled helper library | The slow reference code runs, and each run's record says so | The same, and the app says it at every start, in its log and in a line in the window (the state's `app.slow`) |
| The build in `GET /api/v1` | The commit | None: the version alone |

A module that is imported by a name made at run time is found too, because the build script names every module of the
three packages. A new kind of file that the program reads must be in the package data.

The app has an ad-hoc signature, which Apple silicon requires of every program. It is not signed by a developer and not
notarized.

**The identifier.** Both the installed app and the launcher that `scripts/make_app.py` makes for a checkout have the
identifier `com.btfosco.timbrescope`. macOS uses the identifier for three things:

- which app opens by name (with both on one Mac, either may open)
- the permissions that the user has given it, such as access to Documents
- its data in `~/Library`, in `WebKit`, `Caches`, `HTTPStorages`, `Saved Application State` and `Preferences`

The window's own memory (layout, appearance, date format, folded cards) is the web view's, under `WebKit`. The installed
app's data there goes by this identifier. The launcher only starts Python, and the window then belongs to Python, so a
checkout's data is under `org.python.python`. The two therefore keep separate window settings. The settings, which are in
`~/.timbrescope`, are the same for both.

**Uninstalling** (`app/uninstall.py`). Only a person can start it: the menu calls `Uninstalling.chosen` itself, and macOS's own
alert asks. No HTTP route, window command or option carries it out or prepares it. The steps:

1. `check` decides everything before anything is moved. It either refuses, with a cause and a remedy, or gives a plan that
   has the device and file number of each thing to move. It refuses to uninstall if anything is not clearly the app's own: a
   link, another user's file, a folder with a project in it, a folder that it can't read. The running app adds its own
   reasons to refuse (`Controller.uninstall_refusal`, `AppServer.nothing_at_work`): a job, a held audio device, settings
   still to be put back, a request under way that writes something, another Timbrescope.
2. The app shuts down as it always does, but its server keeps answering `GET /api/v1`, so that another copy that is started
   can find it. If the shutdown fails or something does not end in time, nothing is moved.
3. `finish` checks everything again. `carry_out` moves the app first, and nothing else if that fails. The numbers are compared once
   more just before each move. No module may be imported from here on, because the app's own files are in the Trash.

The app to move is the one that this process was started from (`remember_start`, at the very beginning). `ITEMS` is the whole list of
what is moved besides it, and `WRITTEN` the names that the app writes at the top of `~/.timbrescope`: with any other name there,
that folder stays. If the app starts to write a new file there, add it to `WRITTEN`; if it writes to a new place, add that to `ITEMS`
and to "Remove it" in the README. Tests check all three. For the account's own home folder only this Mac's Trash is used, and
under pytest the function refuses that home folder.

## The check for newer releases

`app/releases.py` contains all of this: the host and the repository (the only place that names them), the comparison of
versions, and what is accepted as an answer. `Controller.look_for_release` asks once, on a thread of its own, as the app
opens with its window, and the answer goes into the state as `newRelease`. No redirect is followed, a draft or a pre-release
is not offered, and the whole request is limited to 5 seconds, including the DNS lookup. The link to the release's page is
made from its tag, never taken from the answer. It is an ordinary link with `target="_blank"`, which pywebview opens in the
default browser. A preference that can't be read counts as off. `TIMBRESCOPE_UPDATE_CHECK=off` turns the check off; if it is
set to an address on this Mac, `http://127.0.0.1:PORT`, that address is asked instead of GitHub, also with `--headless`. The
tests and `scripts/check_installer.py` use these two. Under pytest the app never asks GitHub, whatever the variable says.

## What is stored where

A project is a folder, by default in `~/Documents/Timbrescope` (`app/store.py`, classes `Store` and `Session`):

| Path in `<Name>.qa403/` | What it holds |
|---|---|
| `project.json` | The project's fields, settings, limits, list of runs and log |
| `runs/r0001.json` | One run: the settings it was taken with, results, verdict, analyzer |
| `runs/r0001.npz` | The same run's raw recordings |
| `reports/` | PDF and CSV reports |

What belongs to the app and to no project is in `~/.timbrescope`: `api.json`, `events.log`, the recent list and the
preferences, presets, the person's own sequences (`recipes/`), and the saved figures of each analyzer. The compiled
helper library is in `~/Library/Caches/Timbrescope/native` (`dac/native/__init__.py`), or inside the installed app.

## One run, from a click to a saved result

This is an ordinary run of Level & distortion.

1. **The click.** Run in the window calls `start` in `app/ui/js/main.js`. It reads `GET /api/v1/hookup`. If the hookup
   is not confirmed, the hookup sheet opens and nothing is sent. Confirm and run on the sheet sends
   `POST /api/v1/hookup/confirm` with the key of the checks that were shown (`Controller.confirm_hookup`).
2. **The request.** `go` in `main.js` sends `POST /api/v1/run` with `{"measurement": "thd"}`. `post_run` in
   `app/server.py` calls `Controller.run`.
3. **The checks before a job.** `Controller._start_job` needs an open project, a connected analyzer and no other job.
   `_need_tone_ok` needs the confirmation for the settings as they are now, and a level under the ceiling. Then it
   makes a `Job` and starts a thread.
4. **The job.** `Controller._job_main` takes a copy of the settings, sets up the driver (`E.set_bench`,
   `_driver_from`), checks once more, under the lock, that the hookup holds, and arms the outputs that the hookup names
   (`QA403.arm`).
5. **The recording.** `E.ACQUIRE["thd"]` plays and records through `QA403.record`. The driver makes its own checks
   (above) and returns volts at the device. `_job_main` then disarms the outputs, whatever happened.
6. **The analysis.** `E.ANALYSE["thd"]` works out the results. `app/limits.py` (`grade`) judges them against the
   limits.
7. **The save.** `Session.add_run` in `app/store.py` writes `rNNNN.npz`, then `rNNNN.json`, and adds the run to
   `project.json`.
8. **The page.** The controller raises its revision number. The window is waiting on `GET /api/v1/state`, sees the
   change, asks for the results and draws them.

A test sequence runs the same loop once for each step. A DAC run differs in steps 4 and 5: the DAC plays and the
analyzer only listens.

## A map of names

The window uses the industry's names ([terminology.md](terminology.md)). The code, the API and saved files often keep
an earlier name, because projects and scripts depend on it.

| In the window | In the code and the API |
|---|---|
| Test sequence | `recipe`: `app/recipes.py`, `app/recipes/*.json`, `/api/v1/recipes`, job kind `recipe` |
| Batch (several measurements as one job) | `sequence`: `POST /api/v1/sequence`, job kind `sequence` |
| Sequence editor | `app/ui/js/creator.js` |
| Continuous mode | `live`: `/api/v1/live/...`, `qa403/live.py` |
| Project | `session`: the settings group `session`, class `Session`; the folder ends in `.qa403` |
| Generator level limit | `session.ceiling` |
| Test configuration: Loopback, DUT, Impedance jig | `session.dut`: `none`, `device`, `jig` |
| Signal source: Generator, Audio device, File playback | `dac.source`: `Analyzer outputs`, `Audio device`, `Test files` |
| Playback mode: Automatic, Manual | `dac.player`: `This computer`, `I play them` |
| Outcomes of a check: not checked, inconclusive, limited by … | `not shown`, `cannot tell` and a reason (`dac/names.py`) |

The pages have short ids, used as settings groups, in routes and in file names:

| Page | Id | Page | Id |
|---|---|---|---|
| Level & distortion | `thd` | Maximum output | `maxout` |
| Frequency response | `fr` | Data logging | `trend` |
| Noise & hum | `noise` | Switching transients | `pop` |
| Stepped frequency sweep | `tvf` | Wow & flutter | `wf` (`app/flutter.py`) |
| Stepped level sweep | `tvl` | Signal generator | `gen` |
| Crosstalk sweep | `xtalk` | Impedance | `imp` |
| Output & input impedance | `zout` | DAC: device and path | `dac` |
| CMRR | `cmrr` | Noise modulation, Out-of-band tests | `nmod`, `oob` |
| Square & triangle response | `wave` | Low-level signals, J-test & jitter | `lowlevel`, `jtest` |
| IMD | `imd` | Impulse & step response | `impulse` |

`TITLES` in `app/settings.py` is the full list.

### Modules of app/ whose names do not say what they hold

| Module | What it holds |
|---|---|
| `awake.py` | Asks macOS not to slow the app while a run listens |
| `baseline.py` | The analyzer's own saved readings, and how far a result stands above them |
| `canned.py` | Loads the built-in sequences from `app/recipes/` |
| `capture.py` | Records both inputs in one piece to a WAV file, while the analyzer only listens |
| `characterise.py` | The analyzer's characterisation, for DAC measurements |
| `check384.py` | The analyzer's own check for the 384 kHz sample rate |
| `compare.py` | Several runs side by side: the table of readings, and what changed between them |
| `dacsource.py`, `dacanalyse.py`, `dacviews.py`, `dacdisplay.py`, `dacplayer.py` | A DAC run: recording; analysis; tables and graphs; one spectrum for display; the players of test files |
| `dsdfiles.py` | The sentences on a DAC run that played DSD from test files |
| `dynamics.py`, `recovery.py`, `speaker.py`, `xcorr.py` | Extra readings: compressors and limiters; recovery from overload; response into a loudspeaker; cross-correlation of the two inputs (its cards are in `xcorr_cards.py`) |
| `export.py` | Writes a run's recording as a WAV file that carries its own notes, for other programs |
| `figs.py`, `words.py`, `textnums.py`, `jsonin.py` | Small helpers: how a figure is written; figures in sentences; numbers from text files; strict JSON |
| `headline.py` | The sentence above a result |
| `hookupdraw.py` | The hookup drawing |
| `idle.py` | Protects an input whose channel does not play |
| `levels.py` | The level choices of a test sequence |
| `lost.py` | How a result says that a recording may have lost frames |
| `ltspice.py` | Reads LTspice exports as reference curves |
| `older.py` | Converts sequences saved by versions before 0.57.0 |
| `outside.py` | Sweeps whose tones come from an external source |
| `present.py`, `present_*.py` | What a result page shows, one module for each group of pages |
| `reads.py` | Reads saved recordings in the background, so that the window does not wait |
| `releases.py` | Asks GitHub for the latest release |
| `readings.py` | A run's results as rows of text, for the report, the CSV and the API |
| `reanalyse.py` | Analyses a saved run again from its recording |
| `runpage.py` | A result page as the PDF and the CSV draw it |
| `shown.py` | The last changes of wording before a text is shown |
| `terms.py` | Reads the list of names, `app/ui/terms.json` |
| `uninstall.py` | Moves the installed app and its own data to the Trash |
| `titlebar.py`, `menus.py`, `plots.py` | The window's title bar; the menu bar; graphs drawn in Python for pictures and reports |

## Where a QA403 is assumed

A second analyzer model would meet the code in these places. The table states facts only. It is not a design, and it
may not be complete. `qa403/protocol.py` also defines `PID_QA402`; nothing uses it, and no QA402 has been
tested. The QA402 is not in scope unless it is agreed in an issue.

| Area | Where |
|---|---|
| Identification | `VID` and `PID_QA403` in `qa403/protocol.py`; `UsbTransport.__init__`, `_open` and `_gone` in `qa403/transport.py`. One USB configuration, interface 0, four endpoints (`EP_*`). |
| What is written at open | `UsbTransport._recover` writes the stop command to register 8 **before the unit's serial number is read**. If the unit is not the expected one, `QA403.connect(expect_serial=…)` then closes it without writing anything more, and the error says so. A second model must mind this: the write goes to every unit that has the USB number asked for. |
| Registers | `REG_*`, `PUBLISHED_REGISTERS`, `STATUS_REGISTERS`, `pack_write`, `pack_read`, `unpack_read` in `protocol.py`; `Transport.ping`; `QA403.connect`, `_verify_link`, `_read_identity`, `_read_telemetry`, `keepalive`, `_rest`. The LINK indicator follows register 0. |
| Calibration and scaling | `CAL_PAGE_*`, `decode_calibration`, `encode_calibration`, `volts_to_dac`, `adc_to_volts` and their inverses in `protocol.py`; `Controller.calibration`. |
| Channel order | `interleave_out` in `protocol.py`: the first output slot is OUT R. |
| Ranges and the attenuator | `INPUT_RANGES_DBV`, `OUTPUT_RANGES_DBV`, `ATTENUATOR_FROM_DBV` in `protocol.py`; `set_input_range` and `output_range_for` in `analyzer.py`; the automatic range in `qa403/sweep.py` and `_quiet_range` in `app/engine.py`. **The list of ranges is repeated** in `dac/thresholds.py`, `app/settings.py` (`RANGES`) and `app/ui/js/panels.js` (`RANGES`, and again on Switching transients). |
| Electrical limits | `REST_INPUT_DBV`, `REST_OUTPUT_DBV`, `INPUT_PEAK_LIMIT_V`, `via6_s` in `analyzer.py`; `CEILING_MAX_DBV` in `app/settings.py`; `SHEET_LEVELS_DBV` in `app/characterise.py`. |
| Sample rates | `SAMPLE_RATES`, `CAPTURE_RATE` in `protocol.py`; `analyzer.rate` and `DAC_CAPTURE` in `app/settings.py`; `CAPTURE_RATES` in `dac/sink/files.py`; `app/check384.py`; the sample-rate bar in the window. |
| Delay and settling | `LOOPBACK_DELAY_FRAMES` in `qa403/sweep.py`; `lead_frames` in `qa403/signals.py`; `LATENCY_MARGIN` in `qa403/live.py`; `RELOCK_S` in `analyzer.py`; `settle_wait`, `relock_wait` and `relock_away` in `app/baseline.py`. |
| Streaming | `FRAME_BYTES`, `CHUNK_BYTES`, `CHUNK_FRAMES` in `protocol.py`; `OUT_IN_FLIGHT`, `STREAM_QUEUE_S`, `stream_depth`, `UsbTransport._stream` in `transport.py`; the loss rules in `arrivals.py`. |
| Published performance | `SPEC` in `app/baseline.py`, and the limits in `app/recipes/analyzer.json`: the QA403's product sheet. |
| The simulated analyzer | `FakeAnalyzer` in `qa403/fake.py`: its registers, calibration page, noise for each range (`FLOOR_DBV`), delay and the burst after a range change. |
| Test data | `tests/data/calibration_qa403.bin`, and most expected figures in the tests. |
| Hardware scripts | Every script in `scripts/` that uses a real analyzer. `scripts/hw_check.py` holds expected figures of one unit. |
| Words | "QA403" in `app/hookupdraw.py`, `app/controller.py`, `app/ui/js/`, `app/ui/help.json` and the window's title; the names `QA403`, `UsbTransport` and the package `qa403`. |
| File and protocol names | `.qa403` (project), `.qa403setup.json`, `.qa403runs.zip`, the header `X-QA403-Token`, the page's `qa403-token`, the browser storage keys `qa403-ui` and `qa403-char-end`. Saved projects and scripts depend on these. |

What a new model must bring is in [CONTRIBUTING.md](../CONTRIBUTING.md#adding-another-analyzer-model). Its protocol page
is described in [protocol.md](protocol.md#adding-another-model).

## Known, and not yet put right

These are recorded so that nobody is misled by them. None is an invitation to change it as part of other work.

- **The import cycle** between `qa403`, `dac` and `app` ([above](#the-imports-as-they-are)).
- **Very large modules.** `app/controller.py` has about 19,300 lines and `app/engine.py` about 9,700; `dac/pathcheck.py`,
  `app/dacsource.py`, `app/imd.py`, `app/present_pages.py`, `dac/meas/spectra.py`, `qa403/measure.py`,
  `dac/meas/aes17.py`, `app/report.py`, `app/present.py` and `app/characterise.py` have 3,000 to 4,900 each. Search by function name rather than reading them whole.
- **One flat test folder.** `tests/` holds more than 800 test files side by side ([testing.md](testing.md)).
