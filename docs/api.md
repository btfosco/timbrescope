# Driving Timbrescope: the HTTP API

This is the guide for writing a script. It is long, and is not meant to be read whole: start with
[api-reference.md](api-reference.md), the generated list of every route and setting, then search this page for the route
(such as `/hookup/confirm`) or the setting (such as `session.ceiling`), or use the [contents](#contents). It is kept up
to date by hand; `tests/test_docs.py` checks that it names every route and every method of the client.

Everything the app's window does goes through a local HTTP API, so a script can do anything the window
can: connect, change any setting, confirm the hookup (after the person at the bench has), run
measurements and sequences, go live, read results, graphs and readings, overlay runs, make reports, open and make
projects. The window follows along: a run started from a script shows in the window as it happens, and a setting
changed in the window is in the next `GET /api/v1/state`.

New here? Read [A first script](#a-first-script), then [Safety](#safety-what-a-script-may-and-may-not-do). Words this
page leans on: a **project** is the folder a device's runs are saved in (a run needs one open); a **run** is one
measurement, saved, with its recording; a **job** is the app doing something that takes time (a run, a sequence) and is
what you wait for; the **run on show** is the one a measurement's page and `GET /results/{m}` give; the **hookup** is
what is wired to what, which the person at the bench confirms before anything plays; the outputs are **armed** only
while something is allowed to play.

The complete list of endpoints and settings, generated from the code, is in [api-reference.md](api-reference.md).
This page says how to use them.

## Contents

- [A first script](#a-first-script)
- [Starting the app](#starting-the-app)
- [Connecting to the API](#connecting-to-the-api)
- [Safety: what a script may and may not do](#safety-what-a-script-may-and-may-not-do)
- [Conventions](#conventions)
- [Following the app: state and revisions](#following-the-app-state-and-revisions)
- [The analyzer](#the-analyzer)
  - [A lost analyzer](#a-lost-analyzer)
- [Settings](#settings)
  - [The level at the device's output](#the-level-at-the-devices-output)
  - [Undo, redo and defaults](#undo-redo-and-defaults)
  - [The bench's parts and their ratings](#the-benchs-parts-and-their-ratings)
  - [Windows and what each one costs](#windows-and-what-each-one-costs)
  - [What is said of a DAC, and the low-level signals](#what-is-said-of-a-dac-and-the-low-level-signals)
- [The hookup check](#the-hookup-check)
- [Runs and jobs](#runs-and-jobs)
  - [A sweep's points while it runs](#a-sweeps-points-while-it-runs)
- [Test sequences](#test-sequences)
  - [The Test sequences page: each step's status, its tick, Abort this step and a timed rest](#the-test-sequences-page-each-steps-status-its-tick-abort-this-step-and-a-timed-rest)
  - [The sequence folder](#the-sequence-folder)
  - [A sequence's levels](#a-sequences-levels)
  - [The analyzer's baseline](#the-analyzers-baseline)
- [The DAC: a digital source](#the-dac-a-digital-source)
  - [The DAC hookup](#the-dac-hookup)
  - [The DAC check, and what GET /dac says](#the-dac-check-and-what-get-dac-says)
  - [A DAC result](#a-dac-result)
  - [The signal as sent](#the-signal-as-sent)
  - [Test files](#test-files)
  - [Characterising the analyzer](#characterising-the-analyzer)
- [Results](#results)
  - [Recordings that lost frames](#recordings-that-lost-frames)
  - [Level & distortion (thd)](#level--distortion-thd)
  - [Signal generator (gen)](#signal-generator-gen)
  - [Noise & hum (noise)](#noise--hum-noise)
  - [Frequency response (fr)](#frequency-response-fr)
  - [Stepped sweeps (tvf, tvl)](#stepped-sweeps-tvf-tvl)
  - [Output impedance (zout)](#output-impedance-zout)
  - [Square & triangle response (wave)](#square--triangle-response-wave)
  - [Impedance (imp)](#impedance-imp)
  - [Crosstalk sweep (xtalk)](#crosstalk-sweep-xtalk)
  - [Maximum output (maxout)](#maximum-output-maxout)
  - [CMRR (cmrr)](#cmrr-cmrr)
  - [Repeat](#repeat)
  - [A spectrum at full resolution](#a-spectrum-at-full-resolution)
  - [Notes on a graph](#notes-on-a-graph)
  - [A generator reference (dBrG)](#a-generator-reference-dbrg)
  - [Several loads, and asking first](#several-loads-and-asking-first)
  - [Overlays and exported pictures](#overlays-and-exported-pictures)
  - [The scope, X–Y and a second pane](#the-scope-xy-and-a-second-pane)
  - [Signal generator (gen): what it plays](#signal-generator-gen-what-it-plays)
  - [A frequency sweep from an outside source (tvf.source)](#a-frequency-sweep-from-an-outside-source-tvfsource)
  - [Switching transients (pop)](#switching-transients-pop)
  - [Wow & flutter (wf)](#wow--flutter-wf)
  - [Impulse & step response (impulse)](#impulse--step-response-impulse)
  - [Data logging (trend)](#data-logging-trend)
  - [IMD (imd)](#imd-imd)
  - [IMD, your own pair and the orders read](#imd-your-own-pair-and-the-orders-read)
  - [Multitone crosstalk and SNR](#multitone-crosstalk-and-snr)
  - [DIM (dynamic intermodulation)](#dim-dynamic-intermodulation)
  - [IMD against frequency](#imd-against-frequency)
  - [Averaging](#averaging)
  - [Verdicts](#verdicts)
  - [A device's input impedance](#a-devices-input-impedance)
  - [The response into a loudspeaker](#the-response-into-a-loudspeaker)
  - [Limits on any reading, and limit curves](#limits-on-any-reading-and-limit-curves)
- [Live mode](#live-mode)
- [Runs on file, overlays, plots and reports](#runs-on-file-overlays-plots-and-reports)
- [Projects and the log](#projects-and-the-log)
- [The window and the API, page for page](#the-window-and-the-api-page-for-page)
- [The window shows what a script does](#the-window-shows-what-a-script-does)
  - [Asking the window, and reading how it looks](#asking-the-window-and-reading-how-it-looks)
- [The window: pages, self-test, quitting](#the-window-pages-self-test-quitting)
- [Errors](#errors)
- [Worked examples](#worked-examples)
  - [Is the app there?](#is-the-app-there)
  - [A project to measure in](#a-project-to-measure-in)
  - [A measurement, from settings to readings](#a-measurement-from-settings-to-readings)
  - [Let the person watch](#let-the-person-watch)
  - [Try analysis settings on one acquisition](#try-analysis-settings-on-one-acquisition)
  - [A testing iteration after a code change](#a-testing-iteration-after-a-code-change)
  - [Output impedance, with the load swap](#output-impedance-with-the-load-swap)
  - [Leave the bench as you found it](#leave-the-bench-as-you-found-it)
- [The Python client and the command line](#the-python-client-and-the-command-line)

## A first script

From nothing to a reading, on the simulated analyzer, so nothing needs to be connected. In one terminal, from the
repository's folder (the client is part of this checkout: `from app.client import Client` and `python -m app.client`
work from here, with its `.venv`):

```sh
.venv/bin/python -m app --demo --headless      # the app with no window, on a simulated QA403 wired as a loopback
```

In another:

```python
from app.client import Client

c = Client()                                   # finds the running app through ~/.timbrescope/api.json
if not c.status()["demo"]:                     # another Timbrescope, perhaps with a real analyzer: change nothing
    raise SystemExit("Another Timbrescope is running, not the demo.")
c.new_project("First script")                  # a run needs a project to be saved in
c.set(thd={"freq": 1000, "level": -6})         # 1 kHz at -6 dBV, on Level & distortion
print(c.hookup()["checks"])                    # what has to be true of the bench before a tone plays
c.confirm_hookup(by="the simulated analyzer: no bench to ask")     # those checks; on a real analyzer: once the person has said so
job = c.run("thd", wait=True)                  # a job; wait=True returns when it ends (or stops to ask something)
assert job["state"] == "done", job
print(c.readings("thd")["rows"])               # every reading as [name, left, right], as the window prints them
print(c.results("thd")["results"]["channels"]["L"]["thdn"])        # or one number, in dB
c.plot("thd", out="thd.png")                   # the graph as a picture
```

The same without Python is a `curl` with the token: see [Connecting to the API](#connecting-to-the-api). The
simulated analyzer asks for the hookup's confirmation like the real one; on a real analyzer `by` records who at the
bench confirmed it and how, and a script never makes that up.

## Starting the app

```sh
.venv/bin/python -m app               # the window; connects to the QA403 if it's plugged in
.venv/bin/python -m app --demo        # a simulated QA403 wired as a balanced stereo loopback: no hardware
.venv/bin/python -m app --headless    # no window, the API only (scripts, a remote session)
```

Only one Timbrescope runs at a time. A start while another runs (the one `~/.timbrescope/api.json` names answers, or a
Timbrescope holds the port asked for) is refused: it says which one runs (its pid, port and the project it has open)
and how to quit it, on stderr and, for a start with the window, in an alert, adds a line to `events.log`, and exits
with code 3, touching nothing (the analyzer, `api.json` and the running app are left alone). Headless or not, the
same. An `api.json` whose app no longer answers is stale and ignored. A self-test (`--smoke`, each of its shards, `--smoke-hw`) keeps
to a throwaway folder and a free port of its own, and runs beside an app in use.

Opening Timbrescope.app (built by `scripts/make_app.py`) while the app runs is no refusal. Its launcher starts the app
with `--front-if-running` (and the app also tells its launcher by the process that started it, the bundle's
`Contents/MacOS/Timbrescope` script, so a Timbrescope.app built before the option does the same): the app that runs is
asked to bring its window to the front
(`POST /api/v1/window/front`, with the token from `api.json`), and once it has, the new start prints a line saying so,
adds a line to `events.log` and exits 0, with no alert. When that can't be done, the start is refused as above (exit
3, the alert): the app that runs is headless (the refusal then says so), is found only by its port (not through
`api.json`), or its window didn't come forward within 3 s (one still starting whose window isn't open by then). Any other start (from the command line without the option,
or a headless one: `--headless` wins over `--front-if-running`) is refused as above.

The app from the disk image (`scripts/make_installer.py`) behaves in the same way, without a launcher. Its program,
`Timbrescope.app/Contents/MacOS/Timbrescope`, takes the options below, and what it prints goes to `~/.timbrescope/app.log`.
With `-m app` or `-m app.client` as the first arguments, it works like `python -m app` or `python -m app.client`. You can
therefore use the client on a Mac without Python:
`/Applications/Timbrescope.app/Contents/MacOS/Timbrescope -m app.client status`.

Options: `--port N` (default 8403; a free port is used if a program other than Timbrescope holds it), `--projects-dir PATH` (the projects folder,
default `~/Documents/Timbrescope`; `--data-dir` is the same option's older name, and `dataDir` its name in the API),
`--project PATH` (open that project), `--rate 48000|96000|192000`, `--no-connect`, `--standard-title-bar` (the window keeps macOS's own title bar; otherwise its three buttons sit in
the app's bar), `--front-if-running` (when the app already runs with its window, bring that window to the front and
exit 0 rather than be refused: see above).

Self-tests: `--smoke` lets the window click through every page and measurement by itself on the demo
(`app/ui/js/selftest.js`), prints each step and exits 0 if all passed. It runs in shards, all at once: each a process of
its own (`python -m app --smoke --smoke-shard NAME`) with a hidden window, a throwaway data and config folder and a free
port, set up with only what its steps lean on (a project, the demo, the hookup, and the runs and settings the steps
before them would have left), then its steps in the sequence's order. The output groups the steps by shard (each with
its time, and how fast its analyzer ran), then one result line, `Self-test passed (demo)` or the failures with their
shard, then the wall time and each shard's: about a minute in all. The simulated analyzer runs 64 times faster in the
shards whose steps don't watch the clock (the same data, sooner: only the waits shorten, the driver's waits for the
inputs to settle with them; each of its streams has noise of its own, so what one holds never depends on how long the
streams before it ran), at real time in those that do (live mode, a sweep seen growing, a measurement's own progress,
a sequence's progress line). A shard that fails doesn't stop the others; every shard's log and result are then saved in
one folder, and said where (each shard's own data folder is still removed as it ends). Stopped (Ctrl-C, or SIGTERM or
SIGHUP to it), it stops every shard as that signal stops the app, says how far each got, and leaves nothing behind. `--smoke-timeout S` is each shard's (default 300 s).
`--smoke --smoke-serial` runs the whole sequence in one window at real time, as before the shards (about fifteen minutes;
`--smoke-timeout` is then the whole of it, default 1500 s). `--smoke-serial` without `--smoke`, and `--smoke-timeout`
without a self-test, end at once with a usage error (exit 2). `--smoke-shard NAME` runs one shard in this process.
`--smoke-hw` runs its own sequence in one window on the real QA403 with the outputs off, as it always has (no tone
plays, so it asks for no hookup confirmation; `--smoke-timeout` is the whole of it, default 900 s). A person at the
bench runs it: connecting to a real analyzer, here and at any start of the app, writes the sample rate where it differs,
which puts a click on the outputs.

Only one program can hold the QA403's USB at a time: quit the app (or `POST /api/v1/disconnect`) before running a
script that opens the analyzer itself, and see that neither QuantAsylum's application nor a virtual machine has it.

## Connecting to the API

Each start writes `~/.timbrescope/api.json` (readable by you only):

```json
{"url": "http://127.0.0.1:8403", "token": "9f2c…", "pid": 35836, "version": "0.2.0", "build": "3f0439d",
 "started": "2026-11-10T03:11:02", "dataDir": "/Users/you/Documents/Timbrescope"}
```

`version` is the program's version (`docs/changes.md` has a heading for each); `build` the checkout's short commit,
with "modified" when its tracked files differ from it and "on <branch>" off `main`, or null outside a git checkout.
`GET /api/v1` and the state's `app` block carry the same two.

Every `/api/...` request needs the token: `Authorization: Bearer <token>` (or `X-QA403-Token: <token>`). The token
changes every time the app starts, so read the file each time rather than keeping the token.

The server listens on 127.0.0.1 only, answers only requests whose `Host` is `127.0.0.1` or `localhost`, and refuses API
calls carrying another site's `Origin`: a web page in a browser can't drive the analyzer.

```sh
TOKEN=$(python3 -c 'import json,os;print(json.load(open(os.path.expanduser("~/.timbrescope/api.json")))["token"])')
curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8403/api/v1/status
```

`GET /api/v1` lists every endpoint with a one-line description; `GET /api/v1/help` returns the window's Guide,
`{topics: {key: {title, paras}}, guides, explain}`: the topics explain each setting and reading.

A call with a body is a JSON object and `Content-Type: application/json`:

```sh
curl -s -X PATCH -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
     -d '{"thd": {"freq": 1000, "level": -6}}' http://127.0.0.1:8403/api/v1/settings
```

The token keeps a browser's web pages out (as listed above), not programs on this Mac. `api.json` is readable by you
only, but the window's own page (`GET /`) carries the token for the window's use and is served to any caller, and
`127.0.0.1` answers every user signed in on the Mac: anything running on this Mac, yours or another user's, can read
the token there and reach the API.

## Safety: what a script may and may not do

The app enforces these; a script must also respect them in what it asks for.

1. **The hookup is confirmed by the person at the bench, never by the script on its own.** Nothing plays until the
   hookup checks for the current wiring, channels and device have been confirmed (`POST /api/v1/hookup/confirm`).
   A script may send that confirmation only after the person has said, in their own words, how the analyzer is wired,
   and it records who said so and how in `by` (for example `"Sam, in chat 10 Nov: balanced stereo loopback"`),
   sending the `key` it read with the checks, so that a hookup changed in between is refused, not confirmed.
   If anything that the checks state changes (the wiring, the channels, the test configuration, the device's name, its
   load or the load's rating, a gain before the inputs, an attenuator after the outputs, `path.pad`, or a raised
   ceiling), or another project is opened, the confirmation lapses by itself and must be given again; the log says what changed ("Hookup
   confirmation lapsed: the attenuator after the outputs, from 40 dB to none"). Putting the setting back, by hand or by
   Undo, doesn't bring the confirmation back: it has to be given again. What plays by it then stops: live mode
   (`liveStopped` says why), the tone kept between runs, and a `/sequence` job, which plays none of its later measurements
   (it ends `failed`, its error saying the hookup changed). A measurement already running (a `/sequence` job's current one
   among them) plays on to its end by the hookup it started with: the attenuator, the gain before the inputs and the
   ceiling it was confirmed with, whatever the settings now say. If the bench itself changed under it, stop it
   (`POST /api/v1/outputs/off`).
   Only the outputs the confirmed hookup names play: those `path.chan` gives (OUT L alone with the impedance jig, as
   its hookup says). The outputs are armed for those and no other, so a signal on another output is refused before it
   plays, whatever the measurement.
2. **The ceiling.** Nothing plays above 0.0 dBV at the device, counted at the peak: no signal's peak goes past a
   sine's at that level (1.41 V peak, 1.00 V RMS; on balanced outputs, half on each leg). A signal with less crest
   factor than a sine carries more RMS at the same peak: a square at the ceiling is up to 3 dB above it (1.41 V RMS).
   Settings above it are refused (`invalid_setting`), and so is a run that would exceed it (`above_ceiling`). A level
   set at the device's output ([below](#the-level-at-the-devices-output)) plays a quiet probe first and is refused,
   after the probe, if reaching it would take the generator above the ceiling.
   A project may raise its own ceiling for a device that needs more than 1 V in: `session.ceiling`, 0 to +17.5 dBV
   (not on the impedance jig). Raised, it changes three things only. A level set at the device's output (`drive`
   `Output volts` or `Output watts`, on a single reading, a sweep or a square wave) and the Maximum output search
   (`maxout.top`) may take the generator as far as it: both know the device's gain before they go above 0 dBV, and
   neither puts more than 40 V peak on the inputs. The analyzer's characterisation, played in loopback with nothing
   connected, may play its tones as far as it (at most +16.5 dBV; [below](#characterising-the-analyzer)). And the
   hookup changes: its key carries the ceiling, a check about it is added, so it has to be confirmed again. A level
   given at the generator (`thd.level`, `gen.level` and the like) still stops at 0 dBV, and the outputs are armed to
   0 dBV for those measurements whatever the project says.
3. **High voltage.** Connect nothing over ±40 V (peak, DC included) to the analyzer, except through a divider rated
   for it (one that brings what reaches the analyzer within ±40 V). The app can't see this whole: it is one of the
   hookup checks, and a script must not confirm it for a person. The app's stop (below) is a last resort, not a
   protection: it checks the inputs only during a run that plays, a DAC run or a recording of the inputs (`POST /capture`),
   and only on the +30 dBV range and above. It never detects DC or a voltage common to both input legs (the inputs are
   AC-coupled and read the difference). The inputs' own
   limits, the hardware's, are 40 V RMS, ±40 V DC and ±56 V of peak and DC together, on every range. The app keeps them to 40 V peak: levels set at the output, sweeps and searches stay under it from the gain they
   read, but a level given at the generator into a gain not yet measured can't be checked before it plays. The first
   block that reads past 40.46 V peak on an input (40 V and 0.1 dB for the reading, so a level
   held at 40 V isn't stopped; the run's red check below uses the same figure) silences the outputs as soon as it is read and withdraws the hookup ("Hookup withdrawn: IN L read
   70.9 V peak, more than the analyzer's inputs take (40 V peak). Lower the level, or put a divider before them
   (Signal path), then confirm the hookup again." in the log, and `alerts.inputLimit`). A run of that one block is
   saved as read; a run that would have taken another block ends `failed`, its error saying so ("IN L read 70.9 V peak,
   more than the 40 V peak this app lets the analyzer's inputs take: the outputs were silenced."); a `/sequence` job plays
   none of its later measurements; a Repeat saves that pass (or, where the pass had another block to take, the pass
   before it) and ends `cancelled`, saying why; a stepped sweep saves the steps it read and stops there, `stopped`
   saying why; Data logging, the Signal generator and Wow & flutter playing the analyzer's own tone end `failed`,
   saving nothing read after the outputs fell silent; live stops, `live.error` saying why. A DAC run (route Audio
   device or Test files), where the analyzer plays nothing, holds its records to the same limit: the first that reads
   past it ends the run `failed` and withdraws the hookup, as for the analyzer's own outputs ("IN L read 70.9 V peak,
   more than the 40 V peak this app lets the analyzer's inputs take: the DAC's stream was stopped, and nothing more
   plays to it." on Audio device; on Test files the error ends "stop the player now; no other file is asked for.", or,
   where this computer plays them, "the player was stopped, and nothing more plays."). Since 0.51.0 a DAC run also
   works out, before each part plays, the peak the part will put on each input: the DAC's full-scale peak as best
   known then (on each input, the larger of the run's own figure, from an earlier part or a test file's header pilot,
   and the saved DAC check's L2 raised by L1, each channel's own where the check kept one; never the maker's stated
   figure; for the DAC check itself only its own parts; a check made with the other input wiring is never used: the run
   asks for the DAC check again), times the gain before the input (`path.extL`, `extR`), times the part's peak against
   full scale (the larger of its true peak and its peak by formula, on the inputs its channels play) or the pilot's
   −20 dBFS, on both inputs wherever a pilot plays, whatever the part's channels or level. A part past the stop point
   above (past 40.46 V peak: 40 V and 0.1 dB, the same test, unrounded) is not played, and the whole job ends `failed`
   (a sequence or recipe goes no further, and the 384 kHz check keeps nothing) with the error `dac_peak_over_limit`'s
   words ("The 997 Hz tone at −1 dBFS would put 45.2 V peak on IN L. The limit is 40 V peak. The figure comes from the
   DAC's full-scale voltage as the DAC check of 21 Dec 2026, 14:05 measured it. Nothing played. Lower the DAC's output
   level, or put an attenuator after the DAC and enter its loss under Probe / preamp gain on the Signal path page. Then
   run the DAC check again."). Before the first part, every part is judged from the saved check, so a run is refused
   whole rather than half played (the part named is the one with the highest peak); then each part again before it
   plays ("The signal was not played, and the stream to the DAC was stopped." on Audio device; "The file was not
   played, and no other file plays." where this computer plays the files; "Do not play this file or any file after
   it." for a person); on Test files once more as soon as the file's pilot has been read, which is only after the span
   that holds it has ended, a quarter of a second or more into the signal. Then the file has started: this computer's
   player is stopped at once ("The file had started to play, and the player was stopped at once. The inputs may have
   had more than the limit on them."), a person is told "Stop your player now: the file has started to play. The inputs
   may have had more than the limit on them.", and, as after the stop, the hookup is withdrawn ("Hookup withdrawn: IN L
   was due 45.2 V peak from a file that had started to play, ..." in the log) and `alerts.inputLimit` is set, with its
   `head` ("Playback had started. The pilot tone shows that the 997 Hz tone at −1 dBFS would exceed the input limit.").
   A pilot that clipped the input range on both polarities in most of its cycles gives, on that input, a lower bound of
   the full scale (the range's clip over the pilot's −20 dB), which
   judges that part and every part still to come at once ("would put at least ... V peak", "as this file's pilot tone,
   which clipped the input range, measured it"); the part's own reading, taken on a range that holds it, then gives the
   full scale for the files after it. A refusal before anything played leaves the hookup as it was. Where no figure is
   known yet (no saved check, a DSD run before a test file's pilot or an earlier DSD part has shown one), nothing is
   refused on that ground and the stop after the record stands alone. Nothing
   plays again until the hookup is confirmed afresh after a stop. Only the +30 dBV input range and up read that far: on +24 dBV and lower the input clips
   first (at about 22 V peak on +24 dBV), and then nothing is stopped for it: the run's `overloaded` and its check say
   only that the input clipped, `alerts.clipped` is set, and live mode on a fixed range plays on. After any record that
   clipped on +24 dBV or lower, a DAC run's next record is on +30 dBV or higher: the record it takes next where that is
   on such a range, else a short record on +30 dBV first, so that an excess that lasts is seen; a run that did not clip
   records nothing more. A signal that the audio-device route plays once between two pilot tones has ended when its
   record ends, so no such record follows it.
4. **The outputs are silent unless something is measuring.** After every job, when live mode stops, on any error, and
   when the app quits, the outputs go silent and are disarmed. The only exception is `analyzer.idle = "Keep playing"`,
   which keeps the Level & distortion tone going between runs; leave it `"Off"` in scripts. It starts only after a job
   whose last run was Level & distortion with its sine, at that run's frequency and level (Level & distortion's page
   still giving the same tone and hookup), never after other measurements, never with the impedance jig connected,
   never where Level & distortion itself would be refused now (the hookup, the ceiling, the attenuator, 384 kHz), and
   never when the run's parts check found the level past the load's rating, a divider's limit or the analyzer's inputs'
   (a check of the run in red) or couldn't tell, the input having clipped, nor after a run stopped as it ended (a Stop
   that came after its last block) or while the app is quitting; when one of the reasons before these keeps it from
   starting, the log says why
   (kind `outputs`: "The tone between runs wasn't started: ...").
5. **What the outputs drive.** They are 100 Ω a leg, meant for inputs of 200 Ω or more: nothing should short one, and
   a raised ceiling's hookup check asks the person to confirm it.
6. **Unpublished registers.** The app writes only the QA403 registers QuantAsylum has published or confirmed.
   Don't add others without the explicit OK of whoever owns the analyzer.

## Conventions

- A body carries only the fields its call takes: each call's description says them (`GET /api/v1` lists them, and
  the Body column of [api-reference.md](api-reference.md#endpoints) gives them as the app checks them). A field a call
  doesn't take is refused, never ignored: 400 `bad_request` naming it, with `fields` (those refused) and `allowed`
  (those the call takes), and nothing is done. A misspelt `level` for `levels` on a sequence's run, say, no longer runs
  it at its default. A call that takes no body takes `{}` or none at all. The check is of the body's own fields; what
  they hold (a settings group's keys, a sequence's steps) is checked by the call. A sequence read with `GET` may be sent
  back as it is: the fields the app adds to it (`id`, `kind`, `file`, `order`, `made`, `changed`, `format`,
  `version`, `builtin`, `picks`, `levelText`, `aboutTpl`, `needsTpl`) are taken back and ignored.
- Send full paths in a body. The app takes a relative one from its own working folder, which isn't the caller's (a
  sequence's import and export refuse one), so `python -m app.client` and the `Client` class make every path they send
  whole from their own working folder (and expand `~`) first; a project made or opened by a relative path is saved by
  its full path.
- JSON in and out, UTF-8. Bodies are JSON objects. A body may be sent with a `Content-Length` or chunked. A list comes inside an object named for it: `GET /runs` answers
  `{runs: [...]}`, and likewise `/recipes` `{recipes}`, `/recipe-runs` `{recipeRuns}`, `/templates` `{templates}`,
  `/trash` `{runs}`, `/log` `{log}`, `/presets/{m}` `{measurement, presets}`. The Python client hands back the list
  itself: `runs()`, `recipes()`, `recipe_runs()`, `templates()`, `trash()`, `log()` and `presets(m)` return the bare
  list (`presets()` the object by measurement, and `recipe_folder()` the rest of `/recipes`' answer, `{folder,
  unreadable}`).
- Levels are dBV (0 dBV = 1 V RMS), at the device for the generator and at the inputs for readings. Gains, THD, THD+N
  and SNR are dB; phases degrees; frequencies Hz; times seconds unless the name says otherwise (`delayMs`, `gd20us`).
  The API always takes and returns dBV, whatever the window is set to print: `units` (dBV, dBu, V, dBr, W), `thdUnit`
  and `path.genUnit` only change what the window and the reports show. 0 dBu is 0.7746 V: dBu = dBV + 2.218. dBFS,
  and dB SA-CD, appear for a digital source only (a DAC fed codes, `dac.source` `"Audio device"` or `"Test files"`: see
  [The DAC](#the-dac-a-digital-source)): dBFS is an RMS level against that of a full-scale sine (a peak against full
  scale is `dB FS peak`), and dB SA-CD a DSD level against a sine of half full modulation. Nowhere else: a recording the
  app writes as a WAV is 32-bit float with 1.0 = 1 V at the device (any gain before the inputs
  taken out), and an input range's number (0 to +42) is
  the largest sine it reads before clipping, in dBV RMS.
- Balanced wiring: a generator level is the voltage across the pair at the device, each leg playing half (QuantAsylum's
  own application counts one leg, so its 0 dBV is 6 dB more than this app's). A reading is IN+ less IN−. So balanced
  outputs into unbalanced inputs (`path.mode` `Mixed`) read a gain 6 dB low: the input sees one leg.
- A reading that doesn't exist is `null` (THD with no harmonic in the band, phase where no delay is known, a channel
  that didn't play).
- Channels are always both: `L` and `R`. `channelsPlayed` (or `tone.channels`) says which outputs played; the other
  input then reads crosstalk, and its figures against the stimulus are `null` there, in the CSV (empty) and in the
  reports (a dash, no line on a graph): gain, `fundamental`, THD, THD+N, SNR, SINAD, ENOB, the harmonics (`[]`),
  phase, `volts` and `watts` on Level & distortion and the Signal generator (with `playing: false`), and on Frequency
  response `gain1k`, `gainRef`, flatness, phase, delays, corners, coherence and the marks' gain and phase (`playing:
  false`; the right input as the reference keeps its own where it carries the signal). Its plain levels (level,
  wideband RMS, peaks, noise alone, density, DC) stand. Nothing plays on an output `path.chan` leaves out (the hookup confirmed doesn't name it):
  Crosstalk, which plays each output in turn, is refused with one channel playing (`400 drive_unmet`; a sequence's step
  `409 step_unfit`).
- Measurements are `thd` (Level & distortion), `fr` (Frequency response), `noise` (Noise & hum), `tvf` (Stepped
  frequency sweep), `tvl` (Stepped level sweep), `xtalk` (Crosstalk sweep), `zout` (Output & input impedance), `cmrr` (CMRR),
  `wave` (Square & triangle response), `imd` (IMD), `maxout` (Maximum output), `trend` (Data
  logging), `pop` (Switching transients), `gen` (Signal generator), `imp` (Impedance), `wf` (Wow & flutter), and the
  DAC's own: `dac` (DAC: device and path), `nmod` (Noise modulation), `oob` (Out-of-band tests), `lowlevel` (Low-level
  signals), `jtest` (J-test & jitter), `impulse` (Impulse & step response, since 0.72.0). Pages are those plus
  `session` (the Project page; `project` is accepted too), `analyzer`, `signal` and `recipes`; with no project open,
  `projects` (the Projects page) and `analyzer` (since 0.54.0, see
  [the window](#the-window-pages-self-test-quitting)).
- Runs are `r0001`, `r0002` … within a project; jobs are `j0001` …, never the same twice within a project (the project
  saves the count, and an app start goes on from it).
- A sequence's run, saved whole (each of its steps a run of its own), is `q0001`, `q0002` … within a project: see
  [Test sequences](#test-sequences).

## Following the app: state and revisions

`GET /api/v1/state` returns everything at once:

| Field | What |
|---|---|
| `rev` | A number that goes up at every change |
| `app` | `{version, build, dataDir, projectsFolder, installed, slow}`; `installed` is true in the app from the disk image, false when the app runs from a checkout; `slow` is a message if the installed app can't use its compiled library, which makes DAC calculations much slower. Otherwise it is `null` |
| `analyzer` | As `GET /status`: `connected, demo, error, outputOn, reconnecting`, and while connected `serial, rate, inputRange, outputRange, armed, outputWiring, firmware, telemetry, clockSettling, linkError, settleS, unitLabel, rateWait` |
| `project` (also as `session`) | `{id, name, path, who, created, fields, runs}`, or `null` with no project open |
| `closeRefused` | Since 0.54.0: why `POST /project/close` would be refused now, as `{code, say}`, or `null`. `say` is the message that the refusal would give (a measurement runs, a report is being written). It is `null` with no project open. The window's Projects button is off while it is set. The same checks run again when you close the project |
| `reopen` | Since 0.54.0: the project closed to characterise the analyzer (`POST /project/close` with `reopen`), which the Analyzer page offers to open again: `{id, name, path, wiring, refused}`, or `null`. `id` names this offer, for `POST /projects/open` `{reopen: id}`. `wiring` is the project's input wiring (`unbalanced` or `balanced`), which the characterisation sheet starts with. `refused` is why opening it would be refused now, as `{code, say}` (for example, the characterisation is running), or `null`. The offer is checked against the project itself each time the state is read. The offer ends when any project is opened, or when the project's folder is moved, renamed, unreadable or holds another project. If only the project's name was changed, the offer shows the new name. The offer is lost when the app quits |
| `projectChange` | Since 0.54.0: a number that goes up each time a project is opened, made, copied, closed or deleted, including when the same project is opened again. When it moves, the window closes the characterisation sheet and any hookup sheet of another project, and clears the ticks of a hookup sheet whose project was opened again, with one line that says why |
| `recent` | The recent projects, as in `GET /projects` |
| `settings` | Every setting, by group |
| `changes` | Per measurement, the settings changed since the run on show: `{run: [...], applied: [...], limits, extras}`, each item `{group, key, label}`; `limits` is true when the limits that run is graded against have moved since it was saved (Limits on or off, the measurement's own limit, its limits on readings or its limit curve), so its `verdict` in `GET /runs` is no longer the page's; `extras` is true when what analysis takes beside the page's settings differs from what was saved with that run (`userWeighting`, `frCorrection`, `speaker` or `noise.mains`, whatever the measurement makes of them), so its `summary` and `verdict` there, worked out with the saved ones, may not be the page's. On a DAC-capable page (`thd`, `noise`, `tvf`, `tvl`, `xtalk`, `imd`, `trend`) the changes follow the route of the run on show and of the next run: a digital run reads only the `dac` group, the inputs' wiring and gain (`path.mode`, `path.in`, `path.extL`, `path.extR`), `analyzer.settle` and, of its own page, the sweep's tones and timings (and Noise & hum's mains); a setting neither reads is not listed, one only an analogue next run reads is under `run`, and the digital run on show is recalculated only for what it reads |
| `current` | Per measurement, the run on show (`null` before the first) |
| `overlays` | Per measurement, the runs drawn on its graph |
| `view` | `{page}`: the page the window shows. Since 0.54.0, with no project open, it is `projects` (the Projects page) or `analyzer` (the Analyzer page); before, the page of the last project |
| `job` | The latest job (see [Runs and jobs](#runs-and-jobs)), or `null`. Its `progress` counts the points of the sweep it is running |
| `live` | Live mode's state while it runs, or `null` (also `null` while a stopped session's view is held: see `liveFrozen`). Its `id` numbers the session |
| `capture` | The last recording of the inputs in one piece in the open project, running or ended, as `POST /capture` answers it, or `null`. See [Recording the inputs in one piece](#recording-the-inputs-in-one-piece) |
| `liveFrozen` | Live mode's last view, held after it stopped: `{measurement, id, seq, at, why, canKeep}`, or `null`. See [Live mode](#live-mode) |
| `hookup` | As `GET /hookup` |
| `runs` | The project's last 60 runs (the film strip); since 0.27.0 a run's `flags` as shown, without a quiet check's |
| `alerts` | Sticky warnings until cleared: `clipped` (a run's or a live block's input overloaded), `dropped` (live mode lost blocks or the output ran dry), `glitch` (a crackle or dropout caught in live mode) `ranged` (Noise & hum live raised its input range after a clipped block, its average started again) and `inputLimit` (a block read past 40.46 V peak on an analyzer input, on an input range of +30 dBV and up, or a DAC run's test file had started that its own pilot then showed would pass it: the outputs were silenced and the hookup withdrawn) and `dacRestored` (a DAC's settings were put back at the start as a session that ended without giving the device back had found them; `where` names the device), `dacNotPutBack` (a playback device could not be put back whole: `where` names it, each setting left and what to do by hand) and `dacOutputMoved` (this computer's default or alert-sound output moved while the program held a device: `where` says from what to what), each `{count, first, last, where}` when set. `POST /api/v1/alerts/clear` `{kind?}` clears one, or all. A run starting (a measurement, a `/sequence` job, a Repeat, a sequence, the characterisation, live mode) clears those a run raises (all but `dacRestored`, and `inputLimit` while the driver's stop for it is still latched) and `error`, unless it says why the analyzer isn't connected: what the run before left is never read as the new run's. Each goes into the log first, under the new job ("Cleared as job j0007 started: The input clipped twice, last in Level & distortion, r0012 at 14:02."), and its checks stay saved in the run's own record. Opening, making, copying or closing a project clears them all (they name the last project's runs), and `error` with them unless it says why the analyzer isn't connected (a Connect that failed, or one lost and looked for): a job's failure, live mode's stop or an analysis that failed goes with its project, whether the analyzer is connected or not |
| `dac` | The DAC as set up, as `GET /api/v1/dac`: the source, the device and whether it is held, the last DAC check's path checks, L1, L2, the gain, the clock, `restorePending` and `silent` (see [The DAC check, and what GET /dac says](#the-dac-check-and-what-get-dac-says)) |
| `error` | The last error worth showing, or `null` |
| `prefs` | The app's preferences: `{openLastAtStart, followRuns, resultLayout, checkForRelease}` |
| `newRelease` | A release of Timbrescope that is newer than the one running, `{version, url, have}`: its version, its page on GitHub and the version that is running. It is `null` if there is no newer release, or if GitHub was not asked or did not answer. See the preference `checkForRelease` |
| `stamps` | Per measurement, a number that goes up whenever the results on show are replaced or have to be recalculated, whatever the cause (a run, an analysis setting, the mains frequency, a correction or weighting curve, a limit on a reading or a limit curve that grades it, a setup that brings any of those, a note on the graph, anyone's call, and a read of the run's recording that has brought what it was for: see [Reading a run's recording](#reading-a-runs-recording-off-the-windows-path)): fetch `GET /results/{m}` again when it changes |
| `reading` | What is being read of a saved run's recording just now, off the window's path: `[{page, run, for, state, since}]`, `for` one of `analysis` (the run on show recalculated under today's settings), `spectrum` (a DAC tone's spectrum drawn from its raw capture), `axis` (a spectrum's columns for today's frequency axis), `zoom` (a zoomed stretch) and `overlay` (a run laid over the graph, analysed as the page is set); `state` `waiting` (behind another of the same kind) or `reading`. See [Reading a run's recording](#reading-a-runs-recording-off-the-windows-path) |
| `readsLanded` | Per measurement, how many of those reads have brought its page something; each moves its stamp too (the window's overlays follow the stamp less this count) |
| `analysing` | Per measurement, the run on show being recalculated (the `analysis` entries of `reading`, by page) |
| `analysisMode` | Per page built on its presentation, how its run on show is shown: `"as measured"` or `"analysed again"` |
| `windowAsk` | The last thing asked of the window itself (`POST /api/v1/window`): `{n, command, args}`, or `null` |
| `quitAsk` | The question the window puts before quitting while something plays, `{n, question}`, or `null` (see [quitting](#the-window-pages-self-test-quitting)) |
| `recipes`, `recipeRuns` | Every sequence, and the open project's runs of sequences (see [Test sequences](#test-sequences)) |
| `recipeFolder`, `recipeUnreadable` | The sequence folder (`null` when the app saves nothing on disk), and the files in it that can't be read as sequences, `[{file, error}]` |
| `recipeLevels` | The levels the open project saves for its sequences, as chosen on their cards, `{id: {level: pick}}` (only those away from the default, for sequences there now and the levels and choices they still offer; `{}` with no project): see [Test sequences](#test-sequences) |
| `recipeEvery` | The open project's saved ticks "Run at every level in turn", `{id: level name, or false}`, only where one differs from what the sequence's file asks (`{}` with no project): see [Test sequences](#test-sequences) |
| `recipeSet` | While a sequence runs, the settings that its steps set and nobody has changed since, by group: `{group: {text, recipe, name, step, stepName, job, keys}}` (`text` "Set by the sequence “Line stage”, step 2", `step` from 1; the last step to set any of a group's settings names it). A setting leaves it when it is changed by anyone but a sequence. After the run it has the group `limits` at most, because the run leaves the limits as its steps set them and puts every other setting back (before 0.66.0 every group stayed); `{}` after a project change |
| `baseline` | The connected analyzer's own readings at this rate and wiring, or `null` (see [The analyzer's baseline](#the-analyzers-baseline)) |
| `parts` | The bench's loads and dividers with their ratings |
| `history` | What undo and redo would do next: `{undo, redo, depth, recipe}` (`recipe` true while a sequence runs: neither is offered then) |
| `noiseLimitAs` | The project's noise limit and its metric: `{limit, level}`, `level` true for a noise level in dBV, false for an SNR in dB. If `noise.grade` is the other metric, the limit does not apply on the Noise & hum page (see [The noise limit and its metric](#the-noise-limit-and-its-metric)) |
| `settingsNotBack` | `{why, text}` while the settings from before a sequence's run could not be put back (nothing plays then: see [Settings while a sequence runs](#settings-while-a-sequence-runs)), else null |
| `limitDefaults` | The defaults of the project's own limits by its Test sequence: `{kind, name, values: {thd: -46.0, ...}, fromSequence: [keys its sequence gives]}` (since 0.27.0) |
| `presets`, `templates` | The presets by measurement, and the templates that `POST /projects` can start a project from (the window does not use them since 0.56.0): `[{name, from, made, path, source, dacOutput}]`. Since 0.55.0, `path` is the template's wiring `{mode, out, in}`, or `null` if the wiring in the template is missing or incomplete. `source` is its Signal source (`dac.source`), or `null`. `dacOutput` is how the DAC's own outputs are wired in a project made from the template: its `dac.output`, or the output end of `path` if it has none. It is `null` if the template has neither, or if `source` is `Analyzer outputs` |
| `references` | The project's LTspice imports: `[{id, name, kind, shown}]` |
| `trash` | The project's deleted runs |
| `capture384Available` | Whether the 384 kHz sample rate is offered for the analyzer connected: its own 384 kHz check passed in both parts with the firmware it runs now (since 0.34.0; before, always false) |
| `capture384` | Since 0.34.0: whether it is offered and why, `{available, case, words, why, checkedAt, parts}`, as `GET /api/v1/analyzer/check384` begins |

`live` also carries `recording` (`{path, seconds, of, done, pieces, why}` while the recorder runs or after) and `glitches` (the
last five caught: `{at, peakV, times, clusters, snippet, snippetMs, channel, block, when}`). `alerts.glitch` counts
them: a sharp step (sample to sample, twelve times the residual's usual step and over 10 µV, the tone and DC fitted out)
in one to three places of a block, not repeating as distortion does. `POST /api/v1/live/record {seconds}` (0.5 to
600) records what the inputs hear to a 2-channel 32-bit float WAV (1.0 = 1 V at the device: the calibration applied, any gain before the inputs taken out, so behind a −20 dB divider 1.0 is 0.1 V at the analyzer's input) in the project's `recordings/`;
`POST /api/v1/live/record/stop` ends it early. **This is not a recording in one piece.** Only the blocks that live mode
analyses are written, one after another. Blocks are missing if they were dropped, arrived before the signal had settled, or
were recorded during a change of input range. Nothing in the file marks where they are missing. `pieces` is the number of
separate stretches in the file: 1 means one piece. For a recording in one piece, use `POST /api/v1/capture`
([Recording the inputs in one piece](#recording-the-inputs-in-one-piece)). If few blocks are analysed, the file fills more
slowly than real time. A recording has a time limit: twice the seconds requested, plus 10 s, plus the time that the first
block can take (its length, 21.8 s for 1,048,576 points at 48 kHz, and the settling times). If the recording is not
complete by then, it ends and what was recorded is saved (`done` true, `seconds` below `of`). It also ends if live mode stops or fails, or if the file cannot be written, for example
because the disk is full. `why` gives the cause. It is `null` for a complete recording and `"Stopped"` after
`POST /live/record/stop`. `pieces`, `why` and this time limit are new since 0.63.0. `POST /api/v1/diagnostics/bundle` → `{path, bytes, runs}`: one zip of the
logs (of the app's own log, `events.log`, the open project's lines and the app's own only), settings, the last five runs' records,
the analyzer's status (without the unit's export label, `unitLabel`) and calibration, the recent requests and versions. All of these except the two log files are taken together at one moment, so a run saved while the zip is written changes none of them. The log files `events.log` and `app.log` are read just afterwards, so they can contain lines written after that moment. In every member this computer's home folder shows as `~`, and any other folder on this computer as `(a folder, left out)`; the serial of every analyzer the program has seen, connected or not, is left out, and so is the name this computer's user signs in under, where the program records it (a Continue that named no one: its words, its `by`, and a sequence's hookup confirmed by that Continue), out of the logs' entries only (never out of a setting), one entry of `events.log` or `app.log` at a time, with the names taken from the project's older logs as well. Only text values are touched: no key and no setting is rewritten. The open project's lines of `events.log` are told by its mark (below), so a project of the same name elsewhere doesn't bring its own.

To follow changes without polling, pass the last `rev` you saw: `GET /api/v1/state?after=REV&timeout=20` returns as
soon as something changes, or after `timeout` seconds (at most 60) with the same `rev`. The window works this way.

## The analyzer

- `GET /api/v1/status`: always `connected`, `demo`, `error` (the last error worth showing, or `null`; never the line naming what the open project's settings left out, which is the project's, not the analyzer's: the state's `error` carries it), `outputOn` (what
  is playing, in words, or `null`: live mode or the tone kept between runs only while its stream runs, not once it has
  failed or the analyzer is lost; a measurement's recording from when it is handed to the analyzer to its end, after a
  Stop or a withdrawal of the hookup too, whatever `armed` says; between a running job's recordings, while its outputs
  are armed) and `reconnecting` (see [A lost analyzer](#a-lost-analyzer)). Before the analyzer
  is connected, and once it is lost or let go, that is all: `{"connected": false, "demo": true, "error": null,
  "outputOn": null, "reconnecting": false}`. While connected it also has `serial`, `rate`, `inputRange` /
  `outputRange` (dBV), `armed`, `outputWiring` (`balanced` or `unbalanced` while the outputs are armed, else `null`),
  and:
  - `firmware`: the analyzer's firmware build (60 on the unit tested), from its status registers;
  - `telemetry {usbVolts, usbMilliamps, temperatureC, at}`: refreshed about once a second (`at` is Unix time). The
    board runs at 25-40 °C; above about 45 °C its noise floor starts to move;
  - `clockSettling`: seconds until the converters' clock has settled after a sample-rate change (0 when settled), as of when the status was built: it is not sent again as it runs down (the window counts it down itself from when the state arrived).
    Until then THD+N reads up to 15 dB high, so jobs wait it out (their progress message says so) and live mode
    doesn't average. `analyzer.relock` sets the wait (`Measured` by default: 1.5 times the unit's own relock at this
    rate as `POST /api/v1/analyzer/relock` or the characterisation's Sample-rate settling time timed it, the longest
    figure timed at this rate whatever the wiring, and never under 45 s; 45 s until it is timed, and at 384 kHz, where
    nothing plays to time it; 0 in demo mode). `analyzer.settle` likewise: `Measured` is 1.5 times the unit's
    attenuator release time, and at least 0.3 s. The Analyzer baseline sequence measures the release time. Until then,
    the wait is 1.5 s;
  - `settleS`: that wait after an input-range change as the driver now keeps it, seconds (the setting's figure, or the
    one `Measured` comes to); the window adds it to the time the signal generator plays;
  - `rateWait` (since 0.53.0): the wait after a change into the rate in use as it stands between runs, and where it comes
    from: `{seconds, setting, rate, source, relockS, relockAt, gaveUpAt, notUsedAt, notUsedS}`. `source`: `demo` (no wait in demo mode),
    `fixed` (the seconds `analyzer.relock` names), `none` (`analyzer.relock` 0), or on `Measured`: `timed` (this unit's
    relock at this rate, `relockS` seconds, the longest figure timed there, at `relockAt` (null for a figure saved
    undated by an earlier version); `seconds` is 1.5 times it and never under 45), `gaveUp` (no figure, and the latest
    timing, at `gaveUpAt`, never held steady: 45 s), `capture` (384 kHz, where the analyzer captures only, so no tone can
    time its clock: 45 s) or `untimed` (45 s). `gaveUpAt` beside `timed`: a later timing that never held steady, which
    was not used. `notUsedAt` and `notUsedS` beside `timed`: the latest timing at this rate found a shorter figure (on
    either wiring), which was not used: the longest figure stands. The window's line under Sample-rate settling time says it;
  - `linkError`: set if the link check (the scratch register written and read back four times a second, which also
    keeps the LINK LED lit) failed, else `null`. If the analyzer has gone, `connected` turns false and `error` says so
    within a second or two, even when nothing is measuring;
  - `unitLabel`: the random label the app gave this unit when it first saw it (at its first connect), the one its
    recordings' exports carry in place of the serial (see `POST /api/v1/runs/{id}/audio`); `null` without a serial.
- The 384 kHz sample rate is offered for the analyzer connected once its own 384 kHz check has passed in both parts
  with the firmware it runs now ("The 384 kHz sample rate: the analyzer's own check", below). Until then `analyzer.capture384`
  `"On"` and `analyzer.rate` `384000` are refused with 409 `not_available`, its words naming the case ("The 384 kHz
  sample rate is greyed out: not checked on this analyzer. …") and `case` carrying it; the state says
  `capture384Available: false` and, in `capture384`, why; a project saved with either comes up with the capture off
  and at 192 kHz (with no analyzer connected yet, always); a setup or a preset that asks for it lists it under
  `ignored` with the case. An analyzer that opens while the settings hold 384 kHz and whose own check has not passed
  (another unit, other firmware) puts it back to 192 kHz, said in the log. Where it is offered:
  `analyzer.capture384` `"On"` allows `analyzer.rate` `384000`, which captures to 192 kHz and only captures. The driver
  writes register 9 = 3, sends the outputs nothing but zeros, keeps more output chunks in flight (a chunk lasts 5 ms
  there) and refuses anything that would play (`CaptureOnly`); the app refuses a measurement that plays a signal with
  409 `capture_only`, so at this rate `noise`, `pop`, `thd` with `wave` `"Off: listen only"`, `trend` with no signal,
  `wf` from an outside source and live listening run. Setting `capture384` back to `"Off"` while the rate is 384000 returns the rate to 192000;
  setting the rate to 384000 while it is off is a 400. Since 0.44.0 a change of `rate` to 48000, 96000 or 192000 that leaves `capture384` out sets it `"Off"` with the rate.
- The DAC measurements (`dac`, `nmod`, `oob`, `lowlevel`, `jtest`, `impulse`) play digital codes to a DAC and nothing from the
  analyzer's outputs; `thd`, `noise`, `tvf`, `tvl`, `xtalk`, `imd` and `trend` do the same when `dac.source` is `"Audio
  device"` or `"Test files"`. Such a run's results are the generic DAC result: `generic: "dac"`, `summary`, `checks`,
  `channels` (the headline figures, null for a dash), `graph.views` (each `{title, x, y, series}`) and `dac` (the
  procedures' results, the path checks, the run's record, the clock); its readings, CSV, PNGs and report pages come
  from it, never from the analogue page's own fields, and it carries no verdict. A digital run of an analogue page draws
  each of that page's view names as the result's view of the same name where it has one (`spectrum`, imd's `imd` and
  `mtdist`, tvf's `phase`, tvl's `linearity`), else as its first view; the result's own views can
  be asked for by their own names too (`GET /api/v1/results/{m}/plot.png?view=spectrum-near`, `thdn-frequency`, `clock`, ...), and a report
  with `views: "all"` draws every one of them once.
  With `dac.format` `"DSD"` the result's `dac.procedures` is `"<key>/dsd"` and its procedures are the DSD measurements
  (`dsd.s1_reference` to `dsd.s15_above_band`): levels in dB SA-CD, every figure beside the same figure read from the
  stream as sent (its key with `Sent` added), none named "AES17". The record carries `sacdV` (volts RMS at 0 dB SA-CD,
  and `sacdVByChannel`) and `dsdOffsetDb` (the DSD-to-PCM offset, and `dsdOffsetDbByChannel`), as they stand after the
  clock's gate and a break in the stream (a channel's figure shown as a dash is not kept, and `sacdV` is then the lower
  of the channels that stand; S2's `l1DbSacd` is null where a channel's is a dash), and
  `silenceMuteSuspected` when the DAC may mute on the DSD silence pattern, and `dsdRateFigures` (its S1, S3, S4 and S5
  figures at its DSD rate); the device check's table across DSD rates (S10) adds those of the project's earlier DSD
  runs for the same device at other rates. Each rate's entry also holds `readings` ({figure: {channel: the whole reading}}) beside the numbers, so that a later
  run's table of rates gives an earlier rate's bound, standing, interval and departures as they were read; a figure
  saved as a number alone says that those are not known. The rows at this run's own rates are taken from the readings
  as they stand after the clock's gate and a break in the stream: a figure shown as a dash is null there, with no
  reading beside it. On the audio-device route the device check
  and `thd` also play `pcm:t0`, PCM full scale as plain PCM words on the same DoP stream, for the offset; `lowlevel`
  has a DSD form (the tone from two profiles, and low-level tones), while `xtalk`, `trend`, `nmod`, `jtest` and `impulse` are
  refused in DSD with `dac_not_built`. `pcm:t0` plays at the DoP rate, which is a sixteenth of the DSD rate. At
  DSD512 this is 1.4112 or 1.536 MHz, and only the demo's DSD512-capable DAC accepts it. A test file holds one format, so a run of DSD test files has
  no PCM part.
- The state's `dac` block is the DAC as set up: among its fields `silent` (the measurements in which the analyzer plays
  nothing under the settings in force, the one list the window reads), the last `dac` run's `checks`, `l1Dbfs`, `l2V`,
  `l1Why` and `l2Why` (why L1 or L2 has no figure, as the DAC check
  recorded it; null where it has one), `gainDbVfs` and `compressionFs` (dB(V/FS) and dB, the left channel's else the right's), `sacdV` (a DSD check's
  output at 0 dB SA-CD, null until a check gives it), `l1DbSacd` (the maximum input level (DSD) in dB SA-CD, null until a
  run gives it: the check plays nothing above 0 dB SA-CD, so it comes from the latest DSD level sweep, `tvl`, for the
  device and format in force) with `l1DbSacdRunId` (the run it is from),
  `dsdOffsetDb`, `ppm` and `driftPpmPerS`, and `profiles`: each DSD modulator profile's own figures at `dac.dsdRate`,
  `[{choice, name, highestDbSacd, snrDb}]` (`snrDb` the signal to noise in 20 kHz at 0 dB SA-CD). Since 0.15.0,
  `response`: on a project whose source is a DAC (`dac.source` a digital one), the project's latest frequency sweep of a
  DAC, as its card gives it, `{runId, created, format, name, per: {channel: {text, unit, where, why}}}` (the response's
  largest departure, from the run's stored result: nothing of its recording read), null where there is none or the
  source is the analyzer's outputs; the Frequency response page of such a project names it.
- The `dac` settings group (and `nmod`, `oob`, `lowlevel`, `jtest`, `impulse`) holds what a DAC measurement plays, captures and records;
  `GET /api/v1/schema` lists them. `dac.capture` `384000` is refused with a 400 while the 384 kHz sample rate is not offered for the analyzer connected
  (its words naming the case), and
  `dac.formats` is checked as it is set: each entry a rate and word length (`48k/24`) or a DSD rate (`DSD64`), a 400 naming
  the first that isn't one. `dac.device` belongs to this computer and is not meant to travel in an exported setup or
  a template. Nor is the Generator's file, `gen.file`, where it is a path on this computer (from `/`, `~` or `~name`, a
  drive letter, or `\\` as a Windows share): an exported setup and `GET /api/v1/setup` leave it out, a template saves it.
- `POST /api/v1/connect` `{demo?: bool, rate?: 48000|96000|192000}`: connects (the app also tries at start). Errors:
  `analyzer_not_found` (unplugged, or a virtual machine has it), `analyzer_busy` (another program has it),
  `analyzer_error`. The first two carry `demoAvailable: true`. A rate that isn't one of the three is `400 invalid_setting`.
  Since 0.59.0, `demo` and `rate` are saved in the open project even if the analyzer can't be connected. If they can't
  be saved, the settings do not change and the error message says so. If a request changes `demo` and asks for
  384 kHz, here or in `PATCH /settings`, the 384 kHz setting is saved only once the newly connected analyzer is known
  to have passed its own 384 kHz check. Otherwise the project is saved at 192 kHz.
  A `demo` that turns demo mode on or off withdraws the hookup's confirmation (below), and, as the same switch in the
  settings does, gives back a held DAC and tries the restore records waiting for a device before the new connection
  is tried.
- `POST /api/v1/disconnect`: leaves the analyzer at rest (input +42 dBV, output −12 dBV, streaming off) and lets go of
  the USB. The hookup's confirmation is withdrawn too: the app can't know the cables are as they were when it connects
  again.
- `GET /api/v1/calibration`: the corrections read from the analyzer, dB per range and channel.

Changing `analyzer.rate`, `analyzer.demo` or `analyzer.demoDevice` reconnects. A rate change keeps the hookup's
confirmation; turning demo mode on or off withdraws it (a hookup confirmed on the simulated analyzer, where nothing is
wired, says nothing of the analyzer's own outputs). `analyzer.demoDevice` (`Loopback`,
`Line stage`, `Push-pull amp`, `Single-ended amp`, `Feedback loop`, `Loudspeaker driver`) chooses what the simulated analyzer's outputs feed:
it fills the Project page's fields that are empty (or still hold what the demo device before put there) with its own
device, model, valves, load and jig resistor, and what's connected follows while no device of one's own is named; it never overwrites
a device, load, resistor or rating typed in (nor one sent in the same change). The wiring a device needs (the feedback loop's
and the driver's unbalanced) is set too. `Loudspeaker driver` is a 6.5-inch woofer in free air on the impedance jig, for the
Impedance page (its |Z| peaks at its resonance, 42 Hz, over a voice coil of 5.6 Ω): its jig has the resistor
`session.rs` names. So a script can try a device sequence with nothing connected. A rate change clicks the outputs and the inputs' DC settles for
a few seconds.

### A lost analyzer

When the analyzer stops answering (unplugged), whatever was running ends, the hookup's confirmation is withdrawn, and
`status` says `connected: false` with the reason in `error`. A job waiting at the bench ends at once, `cancelled`, its
`cancelReason` saying the analyzer stopped answering; a running one fails at its next call to the analyzer. With `analyzer.reconnect` `On` (the default; not in demo
mode) the app then tries to connect again every two seconds for a quarter of an hour: `status.reconnecting` is true
meanwhile, and `POST /api/v1/disconnect` stops the looking. A job is never interrupted to reconnect: no try is made
while one runs, and the quarter of an hour counts from when a try can first be made.

## Settings

- `GET /api/v1/schema`: every setting with its type, choices or range, default, unit, label, help topic and `kind`;
  `isoPoints {ISO3, ISO}` lists the frequencies the points choices `ISO3` (every third of an octave, 20 Hz to 20 kHz) and
  `ISO` (every other one, anchored on 1 kHz: 25 Hz to 16 kHz) play, before Start frequency and Stop frequency are applied (a tone within 0.1 %
  of either is kept), so a count shown before a run is the run's.
- `GET /api/v1/settings`: the current values. A value is saved as it was named even where the window now calls it
  otherwise: since 0.9.2 a graph view `THD+N` (the stepped sweeps' `show`) is listed as "THD+N and THD", and the
  frequency sweep's `THD, normalised` and `Harmonics, normalised` as, and titled, "THD, corrected for the response"
  and "Harmonics, corrected for the response" (titled "… normalised to the response" before); since 0.25.0, "THD,
  response-corrected" and "Harmonics, response-corrected".
- `PATCH /api/v1/settings` `{group: {key: value, ...}, ...}`: change any number at once. The whole patch is checked
  first (types, ranges, the ceiling, Start frequency below Stop frequency, frequencies below the Nyquist limit) and applies all or nothing.
  Returns `{settings, changes, liveStopped, stamps}`; a bad value gives `400 invalid_setting` with `group` and `key`.
  Since 0.59.0, if the change reconnects the analyzer and the project file can't be written, `notes` contains the same
  message as `error` in the state: "Connected, but the project file couldn't be written", with the cause. After a
  change of `analyzer.demo` with 384 kHz in the same request, it adds that the 384 kHz setting is not saved.
  Since 0.23.0 the setting the window calls "Acquisition length" (the stretch of recording analysed for one reading of a
  DAC run; "Each reading lasts" before) is `dac.acquisitionS`; it was `dac.readS`. What keeps working with the old key:
  `PATCH /settings` takes `dac.readS` as `dac.acquisitionS` and its reply's `notes` say so (where both are sent,
  `dac.acquisitionS` is used and the note says `dac.readS` was not); `POST /settings/defaults` and
  `POST /settings/revert` take it as a key; a preset, a setup file (`POST /setup`), a template, a sequence file, a
  project, a run's record and a saved capture recalculated on its own (`python -m app.reanalyse`) that hold `readS` are read as
  `acquisitionS` (so are an override for `python -m app.reanalyse --set` and a draft sent to `POST /recipes/check`). What
  a script must change: replies carry the new key only (`GET /settings`, `GET /schema`, `/state`, a run's record as
  listed, presets as listed), so a script that READS `dac.readS` from a reply must read `dac.acquisitionS`; a script that
  sends a whole group it read back with `readS` added gets the `acquisitionS` it read, as where both keys are sent the
  new one wins. Newly saved settings carry the new key: a project written by an earlier version is saved with it the
  next time it is saved or closed, the presets file when the presets are next saved. Records an earlier version saved
  are not rewritten: a run's record, a test-file manifest (its own top-level `readS`, the files' design length, keeps
  that name) and sequence files moved from an earlier version's single list may keep `readS`, and are read as before.
  Since 0.23.0 the window's names follow the industry's terms (docs/terminology.md): a setting's `label` in the
  schema, and the words of what a run's presentation and its CSV show, may differ from 0.22.0's; no other key,
  stored value or choice a program sends has changed (a choice keeps its stored value, `Triangular`, `468`,
  `Outside source`, whatever the window shows it as). What a program reads that did change is text: the words below,
  a DAC run's record as the window and its readings show it (row labels by the window's names, such as Playback mode,
  and a stored player or route shown by its name: `Automatic` and `Manual` for `This computer` and `I play them`, `File
  playback` for `Test files`; a real device's name always as it gave it), and the built-in sequences' step names
  (`IMD at {level}`, was `Intermodulation at {level}`). A run's CSV says the same: its details name settings by their new
  names (`generator level dBV`, `generator level dBV (equivalent sine)`, `probe / preamp gain L / R dB`, `SNR reference
  level`, `Sweep length`, `FFT size`, "less the … dB DUT gain (input-referred)"), a weighting by its name (`ITU-R 468`,
  `CCIR-ARM`, `Inverse RIAA`) and a DAC run's route by its name (`File playback` for `Test files`, `Generator` for
  `Analyzer outputs`); its numbers and the columns' order are unchanged. Pages and words a person reads are named
  as the window names them: a run's CSV line `run` names its page by its new title,
  `Data logging`, `IMD` or `CMRR`; recipes are called sequences and saved setups presets in
  messages, log lines ("Sequence started: …") and the report, while the API keeps its paths and keys (`/recipes`,
  `recipe`, `recipeRun`, `/presets`, the CSV header's `recipe` lines and the series summary's `recipe run` column) and
  its page id `recipes`. While a
  sequence runs, a setting its step set says "Set by the sequence “…”, step n" in `changes` (it said recipe).
  Since 0.25.0 the settings, their choices, the panels, the read-only rows and the column heads that 0.23.0 and
  0.24.0 did not reach carry the industry's names too (docs/terminology.md, part 3). What a program sends and the
  keys it finds are as they were, with one exception: the DAC's filter, mode and firmware, one text field before
  (`dac.shows`), are three (`dac.shownFilter`, `dac.shownMode`, `dac.shownFirmware`, text, label settings, in `GET
  /schema`, `GET /settings` and a project's file). `dac.shows` is still taken from a `PATCH /settings`, a project, a
  preset or a setup file, and saved as it is: a project that holds text there and nothing in the three shows that
  text under them, as it was typed, and a run that saved it shows it in its record. A new DAC run's record
  (`results.dac.record.answers`) carries the three beside `shows`. `dac.computer` has a fourth stored choice,
  `Mains, no earth pin`, and its choices are listed in the window's order (`Earthed`, `Mains, no earth pin`, `On
  battery`, `Not stated`); a stored `Earthed` is shown as "Mains, earth pin". `thd.release` and `noise.settleTime`
  still store `Off` and `Measure`, shown as Off and On. No other key, stored value or choice has changed: a choice
  keeps its stored value whatever the window shows it as (`Chirp` as Log sweep, `Keep playing` as Generator on,
  `Faster` as Auto (up to 87.5 %), `Rectangle` as Rectangular, `Left level` as Measured IN L). What changed is text:
  - a setting's `label` in `GET /schema` (`Test sequence` for `session.kind`, `DUT volume control` for
    `dac.control`, `Generator frequency` for `thd.freq`, `THD harmonic selection`, `Resample to FFT bin`, `Graph`
    for every `show` and `view`, `Limit check` for `limits.on`, `THD+N limit` and the other limits' names, `FFT
    size` and `Averages` for the sweeps' `fft` and `avg`, and the rest as docs/terminology.md lists them);
  - the page titles of `wave` (`Square & triangle response`), `oob` (`Out-of-band tests`) and `jtest` (`J-test &
    jitter`), wherever a page is named: `present`, the CSV's `run` line, the report, messages;
  - the CSV's details name a stepped sweep's FFT size `FFT size` (it said `FFT size per step`); its column headers
    (`L phase deg`, `IMD at most dB`) are as they were;
  - the DAC check page's rows of what the run was told (`present.asPlayed[]`, group `said`, by `key` as before):
    `DUT sample rate`, `DUT audio format`, `DUT volume setting`, `DUT output configuration`, `DUT volume control`,
    `DUT power supply`, `Computer earthing`, `Warm-up time`, `DUT de-emphasis`; every run has the rows
    `shownFilter`, `shownMode` and `shownFirmware` (DUT filter, DUT mode, DUT firmware; an earlier run's as not
    recorded, beside today's in Set now), and the row `shows` (DUT filter, mode and firmware) wherever the run holds
    text there or saved no three; a new run that saved the three and an empty `shows` has no `shows` row;
  - a DAC run's record (its readings rows, the CSV's record block, runs side by side) has the rows `DUT filter`,
    `DUT mode` and `DUT firmware` beside "What the DAC shows and how it is set": a person's typed words, given as
    typed, never a figure: a limit rule on one is refused (400, "your own words, not a figure") and one saved is not
    read, runs side by side give no difference for them, and they are not counted among a run's results ("What the
    DAC shows and how it is set" alike, which 0.24.0 read as a figure where it held one);
  - new, to tell such rows from figures: a section of `present.record` that holds rows of typed words lists their
    positions in `typed` (`{"title": "The record", "rows": [...], "typed": [2, 3, 55]}`; absent where it holds
    none), and such a row of runs side by side carries `"typed": true`, its `deltaL` and `deltaR` null;
  - the interface's `fold` and the window's saved folds take a panel's former title as today's (`{"panel":
    "thd:Input"}` folds `thd:Analyzer input`), from the list of names' `was` of each panel;
  - an undo's `labels` and a sequence step's settings (`label`) name a setting by today's name, the noise limit `SNR
    limit` where `noise.grade` is the SNR; `GET /schema` gives that as `labelsNow` (`{"limits.noise": {"label": "SNR
    limit", "unit": "dB"}}`), the group's own `label` staying `Noise limit`; a limit curve made in the window is
    first named `THD+N limit` (it was named for the most THD+N may be), a name the person may change;
  - an earlier version (0.24.0) refuses `dac.computer` `Mains, no earth pin` where it checks a choice
    ("dac.computer: choose one of Not stated, Earthed, On battery", as for a PATCH), and does not know the three new
    keys;
  - messages and refusals that name a renamed setting or choice ("384 kHz sample rate is greyed out", "thd.outV (DUT
    output voltage (RMS)) … Level control is “Generator” (it takes effect with “DUT output voltage”)", "Saved
    loads").
  Since 0.26.0 the results and words found while part 2 was built, and four names left from part 1, carry the
  owner's names too (docs/terminology.md, part 4). No key, id, path, setting, stored value or CSV key changes: a
  result is found by its `id`, a check by its `family`, a CSV row of the readings at full precision by its `key`, which
  keeps the name 0.25.0 gave it (docs/terminology.md lists the former names). What changed is text:
  - a result's `name` in `present`: `Mains hum re maximum output level` and `Out-of-band noise re maximum output
    level`, `Maximum input level (DSD)` and `Maximum output level (DSD)`, a converter's stepped sweep's `Frequency
    response flatness` (its figure carries `short`, "re" and the frequency the run read the response against: "re 997
    Hz" on PCM, a PCM run that saved no note of it included, a DSD run's own tone, "re 1 kHz"; only where every channel
    has its reading, so a channel without one keeps its own reason; its Detail row `Against` names the same
    frequency, "the reference tone, not read" only where the run says it could not read it, and a DSD run that says
    nothing of it has neither line nor row; a channel whose reference tone was not read says so in words), Noise &
    hum's `Noise spectral density at 100 Hz`, `… at 1 kHz` (`…, input-referred` with a probe or preamp gain),
    `… at 10 kHz` and Level & distortion's `Noise spectral density at 1 kHz`, Data logging's
    `RMS level, mean` and its nine other statistics, `Level (equivalent sine)` (IMD), `Peak-to-peak level` (Square &
    triangle response), `Lower ±1 dB point` and `Upper ±1 dB point` (Frequency response), `Repeatability` (a
    converter's repeat card), `Maximum output re rated output` or `… re rated 20 V` (Maximum output); the DAC check
    page's row `Maximum input level (DSD), used by the measurements` (since 0.39.0; it was `… for later runs`); a DSD run's procedure titled `DSD: the maximum input
    level`; the Guide's titles of those cards, and of Frequency response's flatness card (`Frequency response
    flatness`) and the Signal generator's distortion card (`THD, THD+N and SNR`);
  - the row names of `GET /results/{m}/readings`, of the CSV's readings block and of runs side by side: `RMS level,
    first`, `… last`, `… lowest`, `… highest`, `… highest less lowest` (was `Level, span`), `… largest jump` (Data
    logging), `Level (equivalent sine)`, `Peak-to-peak level`, `Lower ±1 dB point`, `Upper ±1 dB point`,
    `Noise spectral density at 1 kHz, tone on`, the
    sub-rows `  re rated output` (`  re rated output's voltage (…)`) and `  left out, not judged`; a converter's rows
    as the window names them (`Maximum input level (DSD)`, `Noise spectral density, …`; a repeated THD+N reading's
    row stays `THD+N range`, the card over it alone being `Repeatability`). A limit rule saved or sent
    under a row's 0.25.0 name is read as today's row, and a run graded now gives today's name in
    `verdict.more[].reading`; a run saved by an earlier version keeps the name it stored there (`Level, first` in
    `GET /runs/{id}`) while its results give today's (`RMS level, first`). A sub-row (its name begins with spaces)
    cannot be addressed by a rule, as before (a rule's name is stripped when saved): the list's aliases for the two
    sub-rows only keep their CSV key;
  - a converter's stored words that name AES17's L2 read "the maximum output level", and a stored name "… re L2"
    reads "… re maximum output level", where the window, the report and the CSV's readable text word them for a
    person; `present.record` (a converter's Noise & hum's rows among them) and `GET /results/{m}/readings` keep the
    stored words with the code as before ("Power-line products re L2 (…)"). A person's own words are never read out
    so ("Tap L2", "L2.wav"): a word is held back where the reading-out would change it, and only whole. The
    presentation's `typed` lists such words of the run that hold a figure or a bracket (its name and note, a label
    typed for a reading by hand and the variable, a file played, a weighting file's, a curve's and a sequence's names,
    the project's fields, each also with its first letter lower-cased); it is not a complete list: a route with no
    settings at hand can leave out the project's, and the window collects more of its own (the runs list's names
    and notes, the project as it stands);
  - where a limit could not judge a figure: the window's chip "Not judged", and the words the program writes:
    "PASS on R, L not judged" (a run saved before 0.52.0), "so L is not judged." in `verdict.unsure`, `ungraded` and a run's warn check, "not
    judged at 20 Hz" for a limit curve (the window, the report and the command line's verdict lines), the IMD check's
    cell and detail `not judged`, a sweep's summary "1 point left out (…), not judged". A run saved earlier keeps the
    words it stored; a step marked not to be graded (`limit: false`) is unchanged;
  - a script's job of several measurements (`POST /sequence`, job `kind` `sequence`) is a batch where a person reads
    it: the log's "Batch started: …", the progress line "Batch 1 of 3: …", a run's line "one of a batch, j0001" and
    Run history's "· batch" (the job's `kind`, the run's `sequence` field and the paths are as they were); a test
    sequence keeps its name ("Sequence started: …");
  - the sequence creator is the **sequence editor** (its title, "About the sequence editor", the Guide, the log's
    "(in the sequence editor, …"); a sequence file that sets `dac.formats` is refused with "Sequence formats is read
    from the DAC page when the run starts";
  - a sweep's notice "Harmonics outside the band" names the setting Measurement bandwidth ("Widen Measurement
    bandwidth, at an Analyzer sample rate that offers it.", or "Raise Analyzer sample rate (Analyzer page) and
    Measurement bandwidth.");
  - the errors of a sweep with no frequency in its span say "between Start frequency and Stop frequency" (Frequency
    response and the stepped sweeps, IMD, Maximum output, Crosstalk, CMRR, Output & input impedance);
  - the leakage message names a density point "Noise spectral density at 100 Hz", "… at 1 kHz", "… at 10 kHz".
  What a new run stores is what 0.25.0 stored, but for the program's own words above that a run saves: a converter
  DSD run's plan notes ("the device check's maximum output level", "The maximum input level (DSD) is sought up to
  +3.10 dB SA-CD"), the verdict's `unsure` words, a warn check's words and a sweep's summary ("not judged"), and the
  leakage message's names of the density points.
  Since 0.27.0 three decisions of 11 December and two things left from 0.26.0 change what a program meets. No key,
  path, stored value, CSV key or notice id changes, and nothing a run or a project stored is rewritten; one check's
  id and family change, on the runs the fourth item names.
  - An IMD run of the analyzer's own outputs (never a converter's, nor another page's record that holds an `imd`
    group) whose record holds no `imd.sum` (one saved before 11 November 2026, when the setting began to be saved with
    each run, or one whose record holds no `imd` group), of a standard the setting applies to (`SMPTE`, `DIN`, `CCIF`,
    `Custom`; DIM and the periodic tests have none), is worked out again with the value it was made with, not today's:
    `Powers`, or `Voltages` for difference tones (`CCIF`, or `Custom` with `Difference`) read against `Both tones`,
    which that version added as voltages. The one exception is a value asked for explicitly: `POST /runs/{id}/analyse`
    with `{"settings": {"imd": {"sum": …}}}`, or `python -m app.reanalyse --set imd.sum=…`, uses it, lists it in
    `changed` (`from` the inferred value) and drops the inferred line from `assumed`. Otherwise that holds on every
    route that works it out again: `GET /results/{m}` and `/readings` with the page analysed again (`POST /results/{m}/analysis`), `GET
    /runs/{id}/results` (an overlay), `GET /compare/{m}`, `GET /runs/{id}/data.csv`, the report, `POST
    /runs/{id}/analyse` and `python -m app.reanalyse` (its `assumed` lists `imd.sum` with the value and the word
    inferred). A run that holds the setting is worked out as before. Where such a run lists its settings it says so:
    `present.inferred` (absent on every other run) is `[{group, key, label, value, said, why}]`, `said` "Powers
    (inferred)" or "Voltages (inferred)", `why` a hover of at most 12 words; the IMD figure's Detail row "Products
    added" reads "every product added as powers (inferred)", or "an order's products added as voltages, the orders as
    powers (inferred)"; the CSV's details have a row `IMD summation method,Powers (inferred): …`; the report's settings
    say "IMD summation method Powers (inferred)". In `changes` it is a change for the next run: listed under `run` (not
    `applied`) wherever today's `imd.sum` differs, `was` the inferred value, `recorded` false, and `inferred` true with
    `inferredWord` and `inferredWhy` ("Made before runs saved it: always worked out as it was made."); changing `imd.sum`
    does not analyse such a run on show again; its Undo (`POST /settings/revert`) and `POST /runs/{id}/open` with
    `{"settings": "run"}` put the inferred value. `GET /compare/imd` reads each run with the settings it was analysed
    with: `differs` (as measured) names the summation method only where the runs' values, inferred ones included,
    differ; recalculated (`now`), `analysisWords` adds "but r0001 with IMD summation method Powers (inferred), as it was
    made".
  - The two-ranges check (`family` `ranges`, Same harmonics on two input ranges) is read from its saved evidence where
    its word is `not shown` for the reason `under-noise`: where no channel had a harmonic over the noise on either range
    (each harmonic not seen on the first range, its difference not seen, and its level on each range under the
    producer's margin over the noise kept for the pair), it is quiet: in `present.checks` its `verdict` and `label` are
    `noted`, its `cell` "nothing above the noise", and it carries `nothingToCompare: true` (so do its row, where no
    member compared, and that row of the check page's `summary.rows`); it raises no notice or flag, is not counted as inconclusive, and never outranks a
    member that compared: a row with one tone confirmed and another with nothing to compare is confirmed. Where every
    channel was confirmed but those with nothing to compare, the check reads `confirmed`. Any other evidence (a harmonic
    over the noise one range up, a record that saved no members), any other word (a saved `cannot tell` or `failed` with
    that reason) and any other check (`clock`, the averages check) is as saved. A run saved by an earlier version is read
    so, its file unchanged. `GET /runs`, the state's `runs` and `recipeRuns`, `GET /recipe-runs` (a step's `checks`)
    and the report's run lines list saved flags and warnings without that check's lines, read from the run's
    record (`GET /runs/{id}` gives the record as stored); a step whose run is no longer in the project (in the Trash,
    or deleted) shows its warnings as stored, that check's lines included. A new converter run saves the check's line in `results.checks` as `{"level": "ok", "outcome": "noted"}`
    (or `"confirmed"`, as above) with its text and reason, where 0.26.0 saved `"warn"`, so no flag of it is stored; the
    check's own word in its procedure stays `not shown`. `POST /runs/{id}/analyse` reads a saved run's line and a new one
    by the same rule, so `sameAsKept` is not false for that line alone.
  - Limits: `limits.on` is still false in a new project made without a template. The defaults of the project's own limits (`limits.*` but
    `on`) are its Test sequence's (`session.kind`): the figure its sequence gives the first step of each measurement
    that carries one a run takes (a run takes a limit of 0 as none, so it gives no default), else the schema's `default` (in Manual mode, `""`, and for a sequence not in the folder too).
    Noise & hum's belongs to a metric (a step's effective one: its own `noise.grade`, else its saved setup's, else
    `Level`; none where its saved setup is not here): with `noise.grade` `Level`, the sequence's level figure, else
    −110 dBV; with `S/N against the reference`, the sequence's S/N figure, else none. `POST /projects`: each limit
    starts at its kind's default (since 0.59.0, whatever project was open before), Noise & hum is judged by the level,
    and `limits.on` is false. The limits of a `template` (`on` among them, which may be true) are applied after and win.
    A change of `session.kind` (by `PATCH /settings`, a setup or a template) moves no limit by itself. `POST /settings/defaults` puts a limit to its kind's default,
    worked out with the settings as the call leaves them (`noise.grade` put back in the same call counts), and leaves a
    limit with no default alone. `GET /schema` keeps every `default` as it was and gives `defaultsNow` beside it, the
    limits whose default for the project is other than the schema's: `{"limits.thd": {"default": -46.0, "sequence":
    "Line stage, valve"}}`. The state carries `limitDefaults` `{kind, name, values, differs, fromSequence}`: `values`
    each limit's default (no `noise` where it has none), `differs` whether the limit in force differs from it, exactly
    (the window says the default and offers Reset only there), `name` "Manual mode" for none. A project saved earlier
    opens with exactly the limits it had. A sequence step's own limit judges by its figure, as before; no saved run's
    verdict changes.
  - An IMD sweep's check "R: …, so the sweep's worst isn't known and R is not judged." (or "… not graded." in an
    earlier run; the channel it names the one it begins with) is the not-judged check (`family` `imdgraded`, reason
    `ungraded`), as the other not-judged sentences are; it was a note saved with the run (`family` `note`,
    inconclusive). Its id in `present.checks` changes from `check:{n}` to `imd.ungraded:{n}` on such a saved run: the one
    id that changes.
  - The window sends `PUT /limits/rules` with each rule as saved: one saved under an earlier name of its row stays so
    until its reading is chosen anew; Add a limit takes a row no saved rule reads, an earlier name read as today's row.
    (Since 0.31.0 it sends one edit at a time instead, `PATCH /limits/rules`: a rule nobody touched is never sent.)
  What a new run stores is what 0.26.0 stored, but for a new converter run's line of the two-ranges check where its
  evidence reads it quiet or confirmed (above) and the flag it no longer makes.
  Since 0.29.0 a converter sweep's presentation (`tvf`, `tvl`, `xtalk` run through a DAC) has one more `record`
  section, `{title: "The record", rows, notes: [], typed}`: the rows of the DAC's answers its run's record holds, as a
  single-level run's section "The record" gives them (Rate the DAC shows, Format the DAC shows, Volume as set, Rated
  full-scale output, What the DAC shows and how it is set, and DUT filter, DUT mode and DUT firmware where the record
  holds them), `typed` the places of the rows of a person's words; its CSV has those rows. An earlier run's record
  gives what it saved: no row of a field it never held. On every converter page the record's answer rows follow one
  rule: a row for an answer the run saved, "— (not given)" for one saved empty, the format's `Not asked` as "Not asked"
  (it read "— (not given)"), and no row for an answer the run never saved. The record's row of the DAC's input word
  length is named `DUT input word length` (it still had the setting's name of before 0.24.0); a
  limit rule saved under the earlier name judges the row under today's name, and a verdict's `more[].reading` names it
  as the table does now, as the rows renamed since 0.24.0 are read. A person's typed answer reaches the CSV as typed (a minus
  sign it holds is no longer written as a hyphen). The list of names a program can read (`GET /ui/terms.json`) has
  three more parts: `retiredPhrases`, `qualifiers` (each with the names it may follow and where) and `unlisted` (each
  with where it is found and why it is held). The report's record of the setup of a converter run gives
  Computer earthing and DUT filter, DUT mode and DUT firmware (as typed) where the run's settings hold them. What a
  new run stores is what 0.28.0 stored, but for two sentences that name settings by today's names: a converter
  sweep's plan note "… the page's Start frequency and Stop frequency (… to …) do not narrow it." (where it named the
  two settings by their one-word names of before 0.23.0), and the refusal a step of a sequence saves where this
  computer's player cannot play the files, "Choose Manual under Playback mode …" (where it named the choice and the
  setting by their names of before 0.23.0). Every other key and id is as in 0.28.0, and some strings of prose differ (results,
  acquisitions and samples where 0.28.0 said readings).
  Settings may be changed while a job runs: each measurement takes the settings as they stand when it starts. A test
  sequence is the exception: while it runs, the settings are held (see [Settings while a sequence
  runs](#settings-while-a-sequence-runs)).
  `changes` (and the state's) lists per measurement the settings changed since its run on show, each item `{group,
  key, label, was, recorded, used}` (the last three since 0.17.0): `was` is the value the run on show had, or the
  setting's default where its record does not hold it, `recorded` false then (a run made before the setting existed;
  an earlier version may not have read it as that default does), but for a value the run was made with all the same
  (`inferred`, since 0.27.0: IMD's runs before the summation method was saved, worked out with `Powers`); `used` false where the run on show did not read it (not relevant under the run's own settings, or
  of the other route: a DAC's settings on a run from the analyzer's outputs, the analyzer's on a DAC run; a rule that
  reads a view setting, which only says where a control shows, is judged with today's view); neither changes which
  settings are listed. An `applied` item carries `inReadings` (since 0.17.0): false where the readings on show do not use
  it yet (a run shown as measured), but for what every page draws its run in with today's settings at once (its units,
  THD's unit, a level's dBr reference and value). While a sequence runs, an item its step set carries `recipe`, "Set by the sequence “Line stage”, step 2" (see the
  state's `recipeSet`). While live readings of a measurement run its `changes` list nothing (every change applies at once).
  Since 0.66.0 the `changes` of a measurement have `bySequence`, true, while its run on show was made by a test sequence's step (also as the
  run that it was recalculated from, and also in the project that it was imported from): they list what differs, and none of it can be
  applied to the page (409 `run_of_sequence`, below). It is absent for any other run.
- `POST /api/v1/settings/revert` `{measurement, kind: "run"|"applied"|"all"}` or `{measurement, group, key}`: puts
  settings of one measurement back to those of the run on show (a live view held after a stop: as it stopped), and only
  what its `changes` list now: where they list nothing (no change, or live readings of it running) nothing changes
  (`reverted` empty). `run`: what waits for the next run; `applied`: the analysis settings; `all` (since 0.17.0): every
  change listed (the window's Undo all). By kind nothing is left behind: a setting listed
  only once the rest is back (Frequency, skipped while the signal is listen-only) goes back with them; `group` and `key` (since 0.17.0): that one
  setting, if listed (the Undo on a changed row in the window); one not listed is taken with nothing changed. The load put
  back alone keeps the rating into the load it is into (`session.ratedLoad` said as it stands); put back by kind, the rating's
  load goes back too, as the run had it. Since 0.66.0 every form of it is refused for a run that a test sequence's
  step made, 409 `run_of_sequence`, with nothing changed: "This run was made by a test sequence. Its settings can’t be applied
  to the page. To repeat the run, run the sequence again or enter the values shown on the page." The page's settings can
  differ from the run's in many places, and applying only some of the run's would give a mix that neither the run nor the page
  used. A program that wants the run's settings reads them in the run's record (`GET /runs/{id}`) and sends those it chooses
  with `PATCH /settings`. Where
  putting the settings back moves another (the rules that tie settings together: Noise & hum's weighting and its
  detector, a sweep's fit and window; the rating's load), the answer names it in `with` ({group, key, label, value}),
  taken from the settings before against after. Where what is put back is not valid with what stays
  (a sweep's start above its stop: one side of a pair only valid together), nothing changes: 400 `invalid_setting`
  with the app's words, `group` and `key`. A `measurement`, `kind`, `group` or `key` that is not text, a kind beside a
  group and key, or an unknown setting is 400 `bad_request`. The answer is the PATCH's (`settings`, `changes`,
  `stamps`, `liveStopped`) with `reverted` ({group, key} of each put back), `with` and `history` (what the top bar's Undo
  and Redo would now do, as the state's `history` has it: a revert is one step for them). Taking back the last change,
  whatever it was, is `/settings/undo` ([Undo, redo and defaults](#undo-redo-and-defaults)); a revert is one step for
  it. While a sequence runs it answers 409 `busy`. (Up to 0.65.0, 409 `set_by_recipe` was returned for a setting that a
  sequence's step had left on the page.)
  Since 0.30.0 the program plays to a DAC itself through the computer's audio devices (see [The DAC: a digital
  source](#the-dac-a-digital-source)). What a program meets that is new: `GET /audio/devices` lists the devices on a
  Mac, each with `default` (the computer's default output), `inUse` (another program is playing through it) and
  `heldElsewhere` (another program holds sole use), and the answer's `default` names the default output's `id`
  (`words` only where the program has no access to the devices), each also with `speakers` (this computer's own
  loudspeakers: refused) and `drives` (a display, receiver or headphone output: one more hookup check); `GET /dac` has
  `computerPlays` (`"device"`, the program plays test files itself to the device chosen; `"system"`, macOS's own
  player; `"failed"`, the devices were asked for and can't be reached, with `audioWords`; `"simulated"`, demo mode);
  `dac.device` is relevant for File playback with Playback mode `"This computer"` too; the DAC hookup's key has
  `|to <device id>` after `|player This computer` where that device is set on a real analyzer (a confirmation, or a
  DAC check, made without it does not count for it), and the hookup's checks name the device by its name and
  connection, say it is unmuted and set to full volume, and add a check for a device that drives something aloud; a
  refusal's `condition` may be `in_use` (with `dac_device_busy`) or `speakers`; two alerts, `dacNotPutBack` and
  `dacOutputMoved`; confirming a DAC hookup on a real route with no playback device chosen is refused 409
  `dac_device_gone`; a test-file run's record fills `playback.transport` and `playback.soleUse` for files this
  computer played itself; each device also has `source` and `sourceCode` (its output's data source in a word, and
  the system's own code); the hookup holds the run to the source read when it was confirmed (condition `source`
  otherwise); its key ends `|drives` where the extra check is shown, and is made from a fresh listing; a device with
  more than one output stream is refused (`dac_path_not_exact`, condition `format`); a device stream's status (a
  direct run's `status` in each capture, `progress.playback`) has `faults`, `error`, `overloadsCounted: false` and
  `stopFailed` (a stop whose callback could not be confirmed stopped, in words: kept, and tried again at the next stop)
  where they apply, and a fault after any reading refuses the run (`dac_path_not_exact`); `playedTo` has
  `overloadsCounted: false` where the system did not let the program count them; a test-file run so played saves `playedTo` `{device, readbacks: [{rate, bits, readback}]}` in its
  raw recording's meta, and its record's `playback` has `playedTo` (the device's name) and `readBack` (each read-back
  in words), the rows "Played to" and "Read back before the files played". `TIMBRESCOPE_AUDIO_LAYER=off` starts the
  app without the computer's audio devices. Nothing stored by 0.29.0 is rewritten: an earlier run reads as it did.
  Since 0.31.0, what a program meets that is new: a limit rule may hold `under` and `nth` beside its `reading`, and
  `PATCH /limits/rules` makes one edit (see [Limits on any reading, and limit curves](#limits-on-any-reading-and-limit-curves));
  `GET /results/{m}/readings` has `places`; `GET /dac` (and the state's `dac`) has `plan`, `{tvf, xtalk, trend, lowlevel}` on a
  digital source (`{}` otherwise): what the next converter run of each will play, worked out by the planner itself,
  `{points, parts}` (a sweep's tones and the parts it plays), `{samples, spacingS, parts}` (Data logging's logged samples
  and their spacing), `{offsets: [{asked, played, lowered, volts, from}]}` (Low-level signals: each DC offset as set and as the run
  plays it, both as fractions of full scale; `lowered` is true if the run plays a smaller offset than requested, to leave room
  for the tone; `volts` is the DC level of the offset played, at the DAC's output; `from` is the source of `volts`: `levels`
  (the last DAC check's maximum input and output levels) or, without those, `maker` (`dac.fullScaleV`); `volts` and `from`
  are null if neither source is available; the list is empty if the test plays no offset or the format is DSD)
  or `{refused}` (the words Run would refuse it with), and `PATCH /settings`' answer has `dacPlan`, the
  same for the settings it answers with (`{}` on an analogue source), as have Undo's, Redo's, Defaults' and Revert's; a
  converter sweep (`tvf`, `tvl` from a DAC) makes one pass: a list of levels or frequencies (`nest`) the analogue sweep
  left in the settings is not played (it played the whole run once per entry); only `PATCH /settings` answers a reconnect
  that fails after the change is saved with the change made and the error in `analyzer.error`, every other change of the
  analyzer's rate (a DAC run's own among them) stops on it; the flags past the first six are saved in a new run's record as `flagsMore` (a
  run with more than six), and where one of its six becomes quiet the next takes its place in Run history and the
  report (a run saved before 0.31.0 has none: it shows one fewer, as it did); `PATCH /settings` writes the change into
  the project file before it is made, and one the file can't take is 500 `not_saved` with nothing of it made (it was
  made and left unsaved). A sequence step's `limit: 0` is a limit the run takes and a default it gives (it was run as
  none); `limit: true` is refused (400 `bad_recipe`). A new project is
  judged by the level (`noise.grade` "Level") with the level's default (its sequence's figure, else −110 dBV). A
  sequence step of several runs (`runs`) has its warnings (`checks`) read from every one of its runs, and again when
  one goes to the Trash or comes back. A converter check's `present.asPlayed` row `shownFormat` for a format not asked
  has `run` "Not asked" and `why` null (it was `run` null, `why` "not asked"). A converter run recalculated
  (`POST /runs/{id}/analyse`, and the window's Recalculate) has in its record's `answers`, and so in its CSV's record
  rows, only the DAC answers its own settings saved; one saved as a run (`keep`) holds no more of them in its settings.
  Nothing stored by 0.30.0 is rewritten.
  Since 0.32.0, what a program meets that is new: five view settings of a spectrogram's look on Level & distortion,
  the generator, Noise & hum and Frequency response (`thd`, `gen`, `noise`, `fr`): `sgColours` (`Rainbow`, the
  default, or `Violet to yellow`, the colours earlier versions drew), `sgRange` (the dB the colours span below the top:
  60, 90, 120, 150, 180 or 200, 150 by default; earlier versions drew 90), `sgTop` (`Peak`: the loudest cell rounded up
  to 10 dB, as before; `Typed`: `sgTopLevel`, dBV, −180 to +55, an empty or unreadable one read as `Peak`) and `sgAxes`
  (`Time across`, the default, or `Frequency across`, as earlier versions drew it); nothing is measured or analysed
  again for them, live mode's blocks included (nor for a change that changes nothing). The default look of the
  spectrograms `/plot.png`, `POST /export/png` and the report draw changed with them: every report draws each run's
  spectrogram with the look in force, whatever `analysis` it is asked with, a sequence run's and a series' too, and
  with the channels its `selection` shows for that run (both without one); bands under two FFT bins are drawn empty. Frequency response
  gains the view `Spectrogram` (`fr.view`, and `spectrogram` for `?view=`) and the analysis setting `fr.sgFrame`; a run
  made with the log sweep has `graph.spectrogram` (see [Frequency response](#frequency-response-fr)), one saved by an
  earlier version has it once recalculated, from the recording it saved. Taken out of Frequency response: the views
  `Waterfall` and `Burst decay` (`fr.view`; `waterfall` and `burst` for `?view=`), their settings `fr.csdSpan`,
  `fr.csdWin`, `fr.csdSlices` and `fr.burstPeriods`, and a result's `graph.csd` and `graph.burst`. Naming one is
  refused as any value not on the list or any key the group doesn't have: `PATCH /settings` 400 `invalid_setting`,
  `PUT /presets/fr` 400 `bad_settings`, `POST /runs/{id}/analyse` 400 `invalid_setting` (a view) or `no_such_setting`
  (a key), `?view=waterfall` or `burst` on `/plot.png` and `POST /export/png` 400 `bad_view`, as `POST /report` with
  `views` by measurement (a plain list of views leaves out the ones a page doesn't have, as before). A sequence sent
  with `POST`/`PUT` that holds them is taken without them and without an error, as a sequence file of an earlier
  version is read. A project saved by an earlier version that holds them opens without them, its view the default
  (Gain), and is saved without them the next time it is saved or closed, as any setting the program no longer has. A
  preset or a setup that holds them applies the rest as it did (a preset's group checked whole, without them), leaves
  the view on show as it is and lists them under `ignored` as not applied. A run saved
  with `graph.csd` or `graph.burst` still holds them in its record, unread; analysed again, it is the same as saved
  (`sameAsKept`) though its graph gains or loses them, its record read without the removed settings, and a setting
  only shown (a spectrogram's look, a graph's view) is no longer listed among what was assumed; a limit or the
  frequency scale still is. Nothing else stored by 0.31.0 is rewritten.
  Since 0.33.0, what a program meets: what served acoustics only is taken out (the owner's decision of 15 December
  2026). Of the Impedance page, a loudspeaker driver's parameters: the settings `imp.re`, `imp.sd` and `imp.mass`, a
  result's `ts`, the figures `fs`, `f1`, `f2`, `qms`, `qes`, `qts`, `re`, `r0`, `zmax`, `departure`, `sd`, `vas`, `mms`
  and `cms` of its `present`, the readings' `Driver: …` rows, the checks `ts.resolution`, `ts.inductance` and
  `ts.re_low` with their reasons (`peak-narrow`, `coil-inductance`, `re-low`), a recalculation's `pairedWith` and a
  saved recalculation's `freeAir`. The Impedance `present` now leads with `z1k`, `r1k`, `x1k` and `zMin` as its cards,
  their `order` counted from 1 (it was from 10 where a driver was read), and its `headline` is made from them; a new
  Impedance run's `summary` has no driver's words and its `checks` no driver's lines; `changes.imp.extras` no longer
  counts an added-mass run's pairing. The demo device `Loudspeaker driver` stays, as the page's part and a curve `PUT
  /api/v1/speaker` can take; it no longer takes a mass. Of Frequency response, the Impulse gate: the settings
  `fr.gate` and `fr.gateMs` and a result's `gate`; every log sweep is read from its whole impulse response. The help
  topics `ts`, `card_ts`, `card_ts_mass`, `fr_gate`, `check_tsres`, `check_tsind` and `check_tsre` are gone. Naming one
  of the five settings is refused as any key the group doesn't have: `PATCH /settings` 400 `invalid_setting`, `PUT
  /presets/{m}` 400 `bad_settings`, `POST /runs/{id}/analyse` 400 `no_such_setting`, `POST /settings/defaults` 400
  `invalid_setting`, `POST /settings/revert` naming one 400 `bad_request`. A sequence sent with the gate's two settings
  is taken without them (an Impedance run is never a sequence's step); a preset or setup that holds any of the five
  applies the rest and lists them under `ignored` as not applied, and `GET /presets` names them in a preset's
  `retired`. A project file that holds them opens without them and is saved without them the next time it is saved or
  closed; run records are never rewritten. A run saved with `ts` or `gate` still holds them in its record and in `GET
  /results/{m}`'s `results`, as it holds its `summary` (with a driver's words where it had them: the run's `results`
  and the history entry of a run not on show give it; the page's head and the history entry of the run on show give
  the `headline` in its place), and a saved run's lines of the three driver checks stay in its record, read by no
  check, notice, flag, report, CSV or list of runs (`GET /runs` and `?suspect=1` list it without them; the project's
  list is unchanged). New members say what such a run was measured under and what a recalculation left
  out: `measuredUnder` (`GET /results/{m}`, `GET /runs/{id}/results`: words such as `gated 5 ms when measured` or `10 g
  on the cone when measured`, for a run shown as measured with the gate on, or made with a mass on the cone; absent
  otherwise), also in the run line, the graph's words, `/plot.png` and `POST /export/png`'s title, an overlay's legend
  entry there and in the report, the report's settings and its list of runs drawn together; a recalculation saved as a
  run (`keep`) of a run made with a mass carries that mass in its own settings (`imp.mass`, how its recording was made;
  no analysis reads it) and says it so; `takenOut` (`[{member, version, words, why}]`: on `POST /runs/{id}/analyse`, always, empty where the
  record held nothing taken out, and on `GET /results/{m}` of a run shown analysed again that held one), its `member`
  never left to the first twenty `differences`; and a comparison (`GET /compare/{m}`) whose runs differ in such a
  condition, held to the gate's length and the mass as numbers, names it in `differs` and `analysisWords`, its CSV
  too (the window's table says `differs` in a line under its head). Analysed again, such a run is read without them:
  the same as saved where they said nothing (`null`), otherwise not (its summary without the driver's words, its curve
  from the whole impulse response), `differences` naming `results.ts` or `results.gate` where they fall among the first
  twenty. A limit rule saved on a `Driver: …` row finds no row and judges nothing, as a rule on any row a run lacks: it
  is listed in `GET /limits` and can be removed; alone it gives no verdict, beside others it is `not read` and the
  verdict counts the rules it read. A verdict a run saved with such a rule graded is read so too wherever it is shown
  as saved (the limits unchanged since): the rule `not read`, its figures dropped, `pass` and `perChannel` worked out
  from what remains, no verdict where nothing remains; the record is not changed. A preset whose `retired` keys are
  left out matches the page as Apply would leave it ("In use").
  Since 0.34.0, what a program meets: the 384 kHz sample rate follows the analyzer's own 384 kHz check, no longer one
  switch of the program's (the owner's decision of 15 December 2026). New: `GET /api/v1/analyzer/check384`, `GET
  /api/v1/analyzer/check384.csv` and `POST /api/v1/analyzer/check384` `{part, by?}` (a job of kind `check384`, its
  prompt then `POST /jobs/{id}/continue`); `capture384` in `GET /state` beside `capture384Available`, which is now
  true for an analyzer whose check passed; and `analyzer.check384` `{checkedAt, case}` in the record of a run made at
  384 kHz (the date of the check it rested on). The refusals of 384 kHz (`409 not_available` for
  `analyzer.capture384` or `analyzer.rate`, the 400 for `dac.capture`, an `ignored` entry of a setup or a preset, a
  sequence's preset) now name the case (`case` carried by `not_available` and by the 400 for `dac.capture`; a setup's,
  a preset's or a sequence's refusal says it in its words), judged on the value as taken (`"on"`, `384000.0`); `POST
  /connect` with `rate` 384000 where it is not offered is `409 not_available`. Every connection opens at 192 kHz or below
  first, a project's 384 kHz kept aside until the analyzer is identified (see "The 384 kHz sample rate: the analyzer's
  own check"), kept for its own project, key group by key group, a change of those keys made since winning; while
  the check runs or waits the settings can't be changed (`409 busy`); `POST /api/v1/analyzer/check384/export` writes
  the check's CSV. The capture-only refusals (`409 capture_only`) are word for word
  as they were. Nothing stored is rewritten: a run at 48, 96 or 192 kHz keeps the record it had, and the check is saved
  in the analyzer's own file beside its characterisation (under the unit's entry), read by no earlier version.
  Since 0.35.0, what a program meets: the Analyzer characterisation card is made plain (the owner, 16 December 2026).
  The words `GET /api/v1/analyzer/characterisation` (and `POST /api/v1/analyzer/characterise/prepare`, which answers
  the same) gives people say "characterised", "not characterised", "saved" and "not supported in this version" where
  they said "kept": a baseline's `words` read "Unbalanced, 48 kHz: characterised 12 Dec 2026." (was "kept"), "…: not
  characterised." (was "not kept"), "…: not characterised (characterised at 96 kHz)." where it is saved at another
  rate only, a flagged one "…, flagged: its noise and distortion read worse than a healthy analyzer's figures." (was
  "its noise and thd failed a mark"); the balanced standing's `words` "Balanced: not supported in this version, which
  cannot characterise balanced inputs for DAC measurements. …" (was "not available in this version"); `words` when
  no DAC characterisation is saved at the rate and wiring in use "No DAC characterisation is saved for this analyzer
  at 48 kHz with unbalanced inputs: …" (was "Nothing is kept …", which stood beside a saved baseline), and for
  balanced inputs "No DAC characterisation for balanced inputs: this version cannot characterise balanced inputs for
  DAC measurements."; `words` with no analyzer "… its own figures are saved for the unit …"; the sheet's labels say
  "measurements" for "readings", its balanced part's `beside` "Not supported in this version: …". An out-of-date
  standing's `words` are unchanged, because a DAC run's note quotes them: their reasons may still say "kept" ("no
  harmonics kept"); `why` gives the same reasons apart, in "saved" words. A current or skipped standing's `words`
  say the rate its loopback's figures are held at, and its noise at the others: "Unbalanced: characterised 1 Nov 2026,
  at 48 kHz (its noise at 48, 96 and 192 kHz). …" (was "at 48, 96 and 192 kHz"). New: `cardRate`, in every answer,
  with or without an analyzer (the rate everything else is given for: the rate in use, or 192 kHz while the analyzer
  captures at 384 kHz, where the procedure plays and saves); `dacCapture` `{rate}` (the rate DAC measurements capture
  at, `dac.capture`, whose record a DAC run is judged against; at 384 kHz that is a record the procedure never makes,
  so none); in each of `wirings`, `why`, `steps` (what its record at `cardRate` was read with) and `savedRates` `[{rate,
  state, made, steps}]` (its record at each rate that plays: the loopback's parts stay with the rate they were read
  at, only the noise and the waits are copied to the others, so a record whose `steps` lack `loopback` holds copies or
  a run stopped before the loopback); in each baseline, `savedRates` `[{rate, at}]`; in each of `others`,
  `baselines`. A characterisation job's result `kept` now says what the run itself wrote: `stepsRun` (the parts
  written, confirmed), `partRates` `{part: [rate, …]}` (the noise and the waits at the rates this run read them at;
  the loopback, the swap and the polarity at the rate it ran at), `rates` (all of those together; never figures it
  inherited), `unitLabel`, and `notSaved` `{part, rates}` (a part whose write failed, with the rates its record
  reached) or null; the `ending` then says that part was saved at those rates only. Where every part was saved as it
  finished, a failed last rewrite of the whole record no longer stops the job, and its `ending` says the parts saved
  stand. Programs read `state`, which is
  unchanged, as is everything measured and judged; the `ending` words stay as they were ("… kept for this analyzer
  …"). One thing stored changes: a baseline saved at a rate and wiring keeps the sample-rate settling wait timed there
  (`relock`, `relockReadings`, `relockAt`, from `POST /api/v1/analyzer/relock`), which was lost when the entry was
  written anew.
  Since 0.51.0, the analyzer is characterised for DAC measurements with balanced inputs too (see "Characterising the
  analyzer"), and a DAC run read with balanced inputs is judged against the record saved for balanced inputs, as an
  unbalanced run is against the unbalanced record; neither is ever judged against the other's. `POST
  /api/v1/analyzer/characterise` takes `wiring` ("unbalanced", the default when left out, or "balanced"; anything
  else `400 bad_request`): the inputs the run's DAC figures are for. A balanced run asks for the same steps (`steps`
  keys unchanged) on the balanced loopback, its prompts' `step` `loopback-balanced`, `rate-wait-balanced` and
  `swap-balanced` (the shorted inputs and the polarity keep `shorted` and `polarity`), arms the outputs `balanced`, and
  saves each part per rate under the wiring "balanced"; a baseline of the other wiring is read after its swap, on its
  own loopback, as a balanced baseline is in an unbalanced run. `GET /api/v1/analyzer/characterisation`: `wirings[]`,
  `chars.balanced.dac[]` and `dacJudged` for balanced inputs give `current`, `skipped`, `outOfDate`, `partial` or
  `none` where they gave `notBuilt`; `notBuilt` stays a state for a wiring this version cannot characterise, and none
  is now. New members: `stepsBalanced` (the steps as the balanced procedure asks for them, each with its `prompt` id),
  `readoutsByWiring` `{unbalanced: {rate: readout}, balanced: {rate: readout}}`, `sheet.stagesBalanced` (a balanced
  run's cabling in its order) and `sheet.minutes.balanced`; the sheet's `balanced` part is enabled (greyed only, as the
  unbalanced one, with a DAC as the source), ticked where a rate lacks a balanced record, its `beside` the balanced
  standing's `words`; `sheet.plans` gains the keys with `balanced` in the place of `unbalanced`. Words a program could
  match that changed: a balanced standing's `words` ("Balanced: not characterised. DAC readings with balanced inputs
  will read 'not judged' until it is." where they said "not supported in this version"); `words` with no DAC
  characterisation for balanced inputs ("No DAC characterisation is saved for this analyzer at 48 kHz with balanced
  inputs: …"); the window's banner names the inputs ("The analyzer is not characterised for unbalanced inputs at
  192 kHz, …"); a balanced-input DAC run's notice and "What to do" are the check's own (they redirected to unbalanced
  inputs); a balanced record's clip point not reached reads "the balanced procedure plays at most +16.5 dBV across the
  inputs, as the unbalanced one does" and its `notReadRows` row "Not reached: the balanced procedure plays no more than
  +16.5 dBV across the inputs, as the unbalanced one does". The CLI's `characterise` takes
  `--wiring`, the Python client's `characterise(wiring=...)`. Everything for unbalanced inputs (its steps, prompts,
  levels, records and the judging of every DAC result) is as in 0.50.0, and a record saved by an earlier version reads
  as it did.
  Since 0.51.0, too, a DAC run (Audio device or Test files, either player) works out before each part plays the peak
  it will put on each analyzer input, from the DAC's full scale as best known then, and refuses a part past the point
  where a record of it would be stopped (40 V and 0.1 dB, unrounded): the job ends `failed`, its error the words of the
  new code `409 dac_peak_over_limit` (the part, the peak and the input, the limit, where the full scale came from, what
  to do), said the same in the log. It acts before the first part plays (every part, from the saved DAC check; the DAC
  check itself is judged by its own parts only), before each part plays (this run's own figure where it has one), and
  on Test files as soon as a file's pilot has been read, when the file has started: this computer's player is stopped
  at once, a person is told to stop theirs, the hookup is withdrawn and `alerts.inputLimit` set (see the rules, item
  3). Every such refusal ends the whole job. After a record that clipped on +24 dBV or lower, a DAC run's next record is
  on +30 dBV or higher (a short look on +30 dBV first where the record it takes next would be lower; none after a
  signal played once between two pilot tones, which has ended by then). A DAC check's
  levels count for the analyzer's input wiring it was made with (a newer check that failed, with either wiring, still
  refuses the run, as before): a balanced run takes
  nothing from a check made with unbalanced inputs ("... was made with unbalanced inputs, so its maximum input level
  and the path aren't known for the DAC as set up now. Run the DAC check again ..."), nor the reverse; a check saved
  before then counts as made with unbalanced inputs. A run it passes and that clipped nowhere plays, ranges, reads and
  is stored exactly as in 0.50.0; the stop after a record past the limit is unchanged on every route.
  Since 0.50.0, a converter project's Intermodulation run plays Three-tone too: one more fixed signal of its set, the
  part `threetone` (kind `three-tone`), played last in a PCM run's set, after the multitone, its three equal tones'
  peaks meeting at −1 dBFS before dither (each tone −10.54 dBFS; dither adds at most 1.5 LSB). PCM only: a DSD run
  plays AES17's two pairs alone, as before. New setting, an addition: `dac.threeTones` ("Three-tone frequencies";
  "9, 10.05 and 20 kHz", the default, or "8.6, 9.725 and 19.313 kHz"; topic `dac_three_tones`). Each tone moves to
  the nearest bin of the signal's loop that shares no factor with the loop's length, as the pairs' do; a part's record
  says where. The result gains the procedure `spectra.three_tone` in `dac.results`, after every other: readings
  `threeImd` ("Three-tone IMD"), `threeD2` ("Second-order IMD"), `threeD3` ("Third-order IMD"), `threeBeat` ("Triple
  beat"), each per channel in dB against the three tones' RMS sum as measured: a figure; a figure with an `interval`
  [seen, upper end] and the standing "interval" where the products under the noise could add 0.5 dB or more (a rule
  grades the upper end, unrounded; a range kept with no upper end is given as a ">" bound at its lower end, and no
  maximum judges it); or a "<" bound at the products' detection thresholds summed where none stood over the noise. Each product's threshold is set for the products tested on both channels, as on the analogue page. And
  `threeTone1` to `threeTone3` ("Lower tone", "Middle tone", "Upper tone"), in dBFS against the DAC's full scale the run
  fitted (the capture's `fitFullScaleV`) where it is known on every channel, else in dBV: one full scale for every level
  of the part (the volts beside a tone, the cards, the markers and the spectrum take the same, never the gain of the
  DAC check). Its `record.three` holds the analogue-shaped reading: `hz` (as
  played), `relDb`, `levelDbfs`, `reference`, `maxOrder` (3), `bandHz` (the highest frequency the capture reads:
  products are counted up to it, as the other pairs' are, which for a 44.1 or 48 kHz file includes the sum products
  above half the DAC's rate), `mainsHz`, `fullScaleV` per
  channel and `channels` {L, R}, each as a three-tone channel of an analogue run gives it (`products[]` with `name`,
  `formula`, `hz`, `order`, `cls`, `coeff`, `on`, `why`, `mains`, `hum`, `dbc`, `dbv`, `boundDbc`; `totals`; `tone1`
  to `tone3` in dBV; `refDb`). A product's `on` may also be "image" (on an image of a tone, a multiple of the DAC's
  rate less or plus the tone: left out of the totals). Where the three tones were not read, `record.three` is null and
  `record.absent` says why. Which set the capture holds is told channel by channel, at each tone's place on the run's
  clock (its fit; with none, over the clock offset the run looks for its lines over): where, on a channel, all three
  tones of the other set stand out and the setting's do not (test files written under the other choice, played after
  the setting changed), `record.playedOther` names that set, every reading is a dash saying "the test files played hold
  other Three-tone frequencies, … than the setting, …: write the test files again, or set Three-tone frequencies back
  to …", and no frequency of the setting is given as played: the signal's record says the files hold the other set,
  `display.spectrum.threetone` has `hz` null and `playedOther`, and the page shows no card for Three-tone but the line
  "Not measured in this run: Three-tone IMD (…)" under the cards. Where both sets stand out on a channel, or neither,
  the result is the plain one: `record.absent` "the three tones were not found in the capture", every reading a dash,
  no frequency given as played. A product read alone on a mains
  multiple is counted and marked, and the run's checks gain one warning, `id` "three.mains" (reason
  "product-on-mains", `affects` the four totals), named on the page and in the report as the check "Products clear of
  the mains", as an analogue Three-tone run's warning now is too (its `imdmains` family). The presentation of `imd`
  adds the figures `threeImd`, `threeD2`, `threeD3`, `threeBeat` (cards) and `threeTone1` to `threeTone3`, the table
  `products3` (the analogue Three-tone products table's columns and note), `cardsMost` (10: every card of the set at
  once, where a page otherwise shows at most 8) and a member `three` {`stimulus`, `hz`, `unit` ("dBFS" where the run
  fitted the DAC's full scale on every channel, else "dBV"), `reference`, `channels` {L, R: {`tone1`…`tone3`,
  `products` with `level`}}}, the levels in `unit`, for the markers of the view `three` ("Three-tone spectrum"): the
  three tones' capture drawn for display, `display.spectrum.threetone`, in that unit. Where the run withholds a channel's
  totals (the clock's gate, a break in the stream), `products3` and the markers give no figure for that channel either:
  with every channel withheld the table has no rows and its `empty` gives the cards' cause, and each marker's channel
  has `withheld` (a tone's own, `tonesWithheld`). `POST /api/v1/export/png` with `stimulus` "threetone" and `view`
  "three" draws that capture, as the view does. The view "Products, pair by pair" and the view "Spectrum" are as
  before. The three tones never time the run's clock: it is timed on a part the set held before, and where none can be
  timed block by block, the run takes the offset from the first part timed by its own lines and gates as 0.49.0 does;
  the three tones are read on whatever clock the run has. `turnback.k5_methods` skips the three tones as it skips the
  multitone (its record's `skipped` names them), and `path.continuity` covers the new record as it covers every
  record (its words and record name it), so a break in that record fails the check. Every other procedure's readings,
  series, checks and summary are as in 0.49.0, on both routes, unless the new record's stream broke. On the test-file
  route, a run in which every file before the new one was missed is refused before the new one plays, in 0.49.0's
  words. A stored run analysed again reads the three tones as played from its own record, whatever the setting holds
  now. A set of test files
  written for a player before 0.50.0 holds no `threetone` file: a run takes that set and plays every other part, its
  raw meta and record gain `notInSet` [{`name`, `part`, `since`, `words`}], and Three-tone's readings are dashes "not
  in these test files, which were written before Three-tone was added: write the test files again to measure it": the
  page shows no card for it but the line "Not measured in this run: Three-tone IMD (…)" under the cards. A run made
  before 0.50.0, stored, reads, shows and exports as it did. `POST /api/v1/dac/testfiles` with `imd` now writes the
  `threetone` file last. The settings snapshot a run, a preset and a template save holds `dac.threeTones`.
  Since 0.49.0, Intermodulation has a type "Three-tone" (`imd.std`; on an analogue device, played by the analyzer's
  generator). New settings, each an addition: `imd.tf1`, `imd.tf2`, `imd.tf3` (Lower, Middle and Upper tone
  frequency, Hz; 9000, 10050 and 20000 by default, rising, under 0.9 of half the rate), `imd.tl2`, `imd.tl3` (Middle
  and Upper tone level, dB against the lower tone, −40 to +20, 0 by default). The level is the sine's with the same
  peak, as for every IMD signal: the three tones' peaks added equal that sine's peak. `imd.maxOrder` applies
  ("Standard": orders 2 and 3; 2: the second order alone; any other order, set for another type, is read as
  "Standard"); `imd.ccifRef` applies ("Both, RMS": the three tones' RMS sum; "One tone": the loudest as played, the
  upper when they are equal; "Both tones": their voltages summed, used where it is already set, and listed in the
  window only then); `imd.sum` does not (every product adds as a power). Refused, `PATCH` (400): "the middle tone must be above the lower one",
  "the upper tone must be above the middle one", "below … Hz at this sample rate", "Three tones have no rule for moving
  together across the band: at one level, or against level" (Frequency mode). Refused before anything plays, as
  `POST /api/v1/run` answers 202 with the job and the job then fails (`state` "failed", `error` the words as given):
  "The lower tone (…) lies too near 0 Hz to be read whole: it must be at least 20 Hz and 9 bins up (…). …", "The
  lower tone and the middle tone lie closer than 9 bins (…): move them apart, or choose a larger FFT size.", "The
  upper tone (…) lies above what … reads (0.45 of the rate): …", "None of these three tones' products can be read
  alone: …". A three-tone result adds `f3`, `tones3` `{hz: [3], relDb: [3]}`, `refTone` (1 to 3 with "One tone", else
  null) and per channel `tone3`, `refDb`, `beat`, and `totals` `{imd, d2, d3, beat}`, each `{imd, imdMax, bound,
  productsRead, productsSeen}` as a two-tone channel gives them (`imd`, `d2`, `d3` are the totals' figures; `d3` holds
  every third-order product, the triple beats among them). Each `products[]` row adds `formula` (as `name`, "f3 − f2
  − f1"; f1, f2 and f3 are the lower, middle and upper tone), `cls` ("d2", "d3", "beat"), `coeff` `[a, b, c]`, `on`
  (null where read alone, else "band", "tone", "harmonic" or "product"), `why` (its words, "on the lower tone's 2nd
  harmonic"), `mains` and `hum` (the multiple of the mains a product read alone lies on and that in words, "on the
  21st multiple of the 50 Hz mains", else null: it is read and counted, as CCIF's 1 kHz product is, and the run's
  checks warn) and `boundDbc` (under the noise: the level it lies below, its detection threshold). A product is
  screened against every product of orders 2 and 3, whatever order is read, from 0 Hz to half the rate, and against
  every harmonic of each tone below half the rate. `kind` is "Three-tone"; `summing` "every product added as a power".
  A level sweep's steps each hold the same per-channel figures. The presentation's figures `imd` ("Three-tone IMD",
  graded by `limits.imd`), `d2` ("Second-order IMD"), `d3` ("Third-order IMD"), `beat` ("Triple beat"), `tone1`,
  `tone2`, `tone3` ("Lower tone", "Middle tone", "Upper tone"); its products table has the columns Product, Group,
  Frequency, dB and dBV per channel, and Note; a sweep's steps table adds a Triple beat column. The readings table's
  rows "Three-tone IMD", "Second-order IMD", "Third-order IMD" and "Triple beat" (a level sweep's each "… at the last
  step", beside "Worst IMD" and "Best IMD") take limit rules; a total given as a range is graded by its upper end and a
  bound by its unrounded value. A three-tone run's CSV adds, after every column a pair's has, "tone 3 Hz" and each
  input's "triple beat dB" and "tone 3 dBV", and its products section has the columns "L dB", "R dB", "group" and
  "note". New help topics `imd_three`, `card_imd3`, `card_imd3_orders`, `card_imd3_beat`, `card_imd3_tones`. A run of
  any other type stores, reads and shows what it did before. A converter project's Intermodulation page plays AES17's
  pairs and multitone as before: it does not offer Three-tone.
  Since 0.49.0 too, a multitone's number of tones can be typed: `imd.mtSpacing` ("Tones per octave", the default, as
  before; "Number of tones") and `imd.mtCount` (2 to 20000, a whole number, 31 by default; read only with "Number of
  tones"). The tones are logarithmically spaced over the band the multitone covers, placed by the same rules (each on a
  bin twice an odd number, 4 bins apart at the least, from the sixth bin), and at most one in ten of the bins a tone
  may take is used (341 at 48 kHz on 32k points): more would leave too few gaps for the odd-order products to be read.
  Refused, `PATCH` (400): "a whole number of tones". Refused before anything plays: "N tones don't fit between 20 Hz
  and 20 kHz at this FFT size and rate: at most M do. More would leave too few gaps between the tones for the
  distortion to be read. Choose a larger FFT size for more, or type M or fewer." `POST /api/v1/run` answers 202 and
  the job fails with those words; where the level is set as an output target held to a part's rating at one level,
  the run is refused at once, 400 `drive_unmet`, with the same words. A typed multitone's result adds `mtCount` (the
  number typed; `mtDensity` is then null) and its stored plan holds `count` in place of `density`; no other result
  gains a key. A preset, template or sequence step saved before 0.49.0 that holds a multitone gives Tones per octave.
  Tones per octave plays, reads and stores what it did, bit for bit. What does change for every run is the settings
  snapshot a run, a preset and a template save: it holds the new settings' keys (`imd.tf1` to `imd.tl3`,
  `imd.mtSpacing`, `imd.mtCount`) beside the others, at their defaults unless set.
  Since 0.48.0, what a program meets (every word a program could match that changed; no route, member, key, code,
  value, figure, verdict or hookup sentence moved). The names of thirteen results and views in a presentation's
  `figures[].name` and `views[].name`, in a report and in the CSV's text column: "THD+N breakdown" (was "THD+N is
  made of"; its CSV rows "THD+N breakdown: hum" and so on), "Parallel capacitance (Cp)" (was "Capacitance across
  it"), "Fitted signal and residual" (was "Fitted tones and leftover noise"), "Multitone TD" (was "Distortion
  alone, the noise taken off"), "Wideband residual" (was "Everything but the tone, to the reach"), "Transient
  duration" (was "Lasts"), "Ramp asymmetry" (was "Rise against fall"), "Measured carrier frequency" (was "Tone
  heard at"), "Sidebands" (was "Lines beside the tone"), "AM component" and "FM component" (were "AM part: the
  level moving" and "FM part: the timing moving"), "DC span" (was "DC, highest less lowest") and "Settling time
  (1 %)" (was "Settling to 1 %"). The CSV's readings at full precision keep each renamed row's former key, a limit
  rule saved under a former name still grades its row, and a converter run's stored labels and view titles are
  shown under today's names; nothing stored is rewritten. "DUT gain" where a page note, a detail, a card's help, a
  headline, a report's graph note and the CSV's level row named the gain otherwise ("less the 20 dB DUT gain"; the
  CSV's full-precision key of that row is unchanged). Gain's and Gain matching's `alt` say "phase +0.00°". Square &
  triangle response's rise-time note ("The stimulus's own rise time is 47.07 µs: a rise near it is the
  stimulus's"); IMD's low-tone notice says "Set SMPTE low tone to Away from mains"; a Wow & flutter run line in
  a report and the CSV says "listened for 3150 Hz". Six new help topics in `GET /api/v1/help`: `thd_xtalk`,
  `wave_drive`, `maxout_levels`, `sig_gen_level`, `sig_gen_phase`, `sig_gen_duration`; and the words of many topics of
  the analogue pages, the Generator level limit named where they said the ceiling. `GET /api/v1/schema` names those
  topics as each setting's `topic`: `thd.xtalk` `thd_xtalk`, `wave.drive` `wave_drive`, `maxout.startLevel` and `maxout.top`
  `maxout_levels`, `gen.level` `sig_gen_level`, `gen.phaseR` and `gen.polR` `sig_gen_phase`, `gen.duration`
  `sig_gen_duration`. Readings rows renamed too, each keeping its full-precision key: Switching transients' "transient
  duration", Data logging's "DC span", IMD's "Multitone TD", "AM component" and "FM component", the input
  impedance's "Parallel capacitance (Cp)". A limit rule saved on a row under a renamed row (Wow & flutter's "its
  level") still grades that row.
  Since 0.47.0, what a program meets (every word a program could match that changed; no route, member, key, code,
  value, figure, verdict or hookup sentence moved). `GET /api/v1/analyzer/characterisation`: a flagged baseline's
  `words` say "failed its limit (or their limit) or a healthy analyzer's figures" (was "read worse than a healthy
  analyzer's figures"), and a flagged rate's `why` in `chars` says the same and adds "; analogue results are still
  set against it"; a standing's `short` (and the sheet's `beside` that
  quotes it) reads "Not measured: levels above 0 dBV, and channel polarity. In Characterise, choose a louder level
  and tick Polarity to measure them." (was "…; channel polarity. Both are options in Characterise…."), with the
  sample-rate settling time named so where it said "the wait after a rate change"; `readout.notReadRows` names range
  steps above the level played "range steps, tried with a quieter tone instead", the generator's own limit's `fix` "Nothing: the generator
  cannot play these tones cleanly or loudly enough", followed, where its points include them, by "Nearer a range's
  top, the nearest harmonics measured stand in, as context only" and "A clip point not reached keeps its starting
  value, the range's name plus 0.5 dB", and the wait
  "the sample-rate settling time"; the sheet's `levels[].adds` for 0 dBV ("Points that need a tone above 0 dBV … are
  left out and listed in the results."), `levels[].why` ("Above this project's Generator level limit, 0 dBV. To play
  it, close the project or raise the limit on its Project page."), the balanced part's `beside` ("…: DAC results
  with balanced inputs run, but are not judged."), and the options' `label` and `beside` ("Polarity,
  with a 1.5 V dry cell" and when it makes polarity absolute: both inputs pass, for DAC results judged against this
  characterisation; where part 2 of the 384 kHz check runs; the settling time's times "saved with the
  characterisation").
  `GET /api/v1/analyzer/check384`: part 1's `hint` ("the largest line" for "stray lines"), `figureHints` ("minus" for
  "less"; the true rate "a coarse guard"; the largest line "Largest line, 20 kHz to 192 kHz, re the range's full
  scale."), one `notMeasured` line ("The level calibration at 384 kHz, beyond the two tones of part 2 (with a DAC).")
  and the CSV's matching row, and the
  passed case's `why` ("384 kHz · capture only can be chosen in the sample-rate bar", was "can be turned on"). The
  words of help topics `front` (a hover), `rate`, `relock`, `check384`, `check384_quiet`, `char_384`, `characterise`,
  `char_pick`, `char_analogue`, `conn`, `session`, `tutorial`, `reconnect`, `c384_noise`, `c384_line`, `c384_rate`, `c384_level` and `c384_thdn`.
  The characterisation's ending, which the log keeps, is unchanged. A part of the 384 kHz check saved from 0.47.0 on
  keeps that new line in its own `notMeasured`; a part saved earlier keeps the earlier line ("…beyond the check's own
  two tones."). No route, the window or the CSV reads a part's own `notMeasured`: each gives the program's present
  list, so a part saved earlier is shown and exported in today's words, and nothing stored is rewritten.
  Since 0.46.0, what a program meets (every word a program could match that changed; no route, member, key, code,
  value, figure, verdict or hookup sentence moved): the words of six help topics in `GET /api/v1/help`, `film` (a run
  made with Run is saved, a page that repeats until stopped saves its last pass, a continuous reading is saved when
  you press Save), `compare` (the table follows the way the page
  shows its run: as measured, or recalculated), `report_builder` ("the run each page shows", "the newest run of each
  measurement", a cover with the project), `more_limits` ("a minimum, a maximum or both"), `dac_source` (all four
  signal sources named) and `ext_max` ("exceed" for "pass"). Everything else this version rewords is the window's own
  text, which no route returns.
  Since 0.45.0, what a program meets (every change a program can observe): a quiet first reading on the four pages that
  play at a generator level with no probe.
  - The check. Signal generator (`gen`), Data logging (`trend`) with `signal` "Tone", Wow & flutter (`wf`) with `source`
    "The analyzer" and Impedance (`imp`, the jig) play the level typed at the generator with no probe first. Before
    anything plays at that level (the automatic range's own play included), one silent reading of 8192 frames on the top
    input range (+42 dBV) gives each input's background, its true peak; then the same signal plays 40 dB lower with both
    inputs on the top input range, and both inputs are read. Where 40 dB under the level is below the lowest
    level the generator is set to (−120 dBV), it plays −120 dBV and the true rise is used. Where either input would get
    more than 40 V peak at the full level, or a reading isn't one, the run is refused and nothing louder plays.
    Everything the run would have refused with nothing played is refused first, still with nothing played: the
    analyzer's ceiling, an output the hookup doesn't name, an output range that can't play the level (a pinned one among
    them), and Data logging's limit from the entered gains and the load's power rating. It plays nothing where the run
    plays nothing (Data logging's Listen, Wow & flutter from an outside source, a DAC run), needs what the run needs
    (the hookup confirmed), never plays above the level asked, and enters nothing the run saves (the run's reached
    levels are its own).
  - Three assumptions. The figure is a prediction: the device's path to each input behaves linearly between the quiet
    level and the full level; nothing else reaches the inputs at or beside the signal's frequencies; and the device
    answers within 118 ms (at 48, 96 and 192 kHz alike). Within them the figure is never below the true peak; outside
    them the analyzer's own stop, which silences the outputs once an input reads past 40 V, is still the protection. A
    device that answers later than 118 ms can't be seen by any quiet reading.
  - The figure. A sine, two tones and an AM tone are recorded for at least 8192 frames, two periods of the lowest tone
    and of the slowest beat between two tones, and long enough that the tones stand six bins apart; longer, doubling up
    to 1.4 s, while what the tones put on an input can't be told from the rest or is still changing (a reading still
    changing at its longest is unknown), and while the rest outweighs the tones where the figure would refuse the run.
    Each tone is fitted at its frequency and scaled by the rise, the tones added as if their peaks met, and what the fit
    leaves counted once at its true peak, the largest of every attempt. The start and the end of the signal are
    guarded: where the recording's true peak outside the fitted part is more than 1 % above its true peak inside it,
    plus twice the background, the device answers the signal's start or end more than its steady state, and the figure
    is at least the rise times that peak plus the background (the largest of every attempt). Every other signal is recorded for one
    whole loop of what the outputs play (with the steady tone the automatic range plays first, for Wow & flutter with
    flutter added, and the automatic range's own 8192-point tone for Data logging by hand): where both outputs' lines
    explain the waveform (all but 0.01 % of its peak) and can be fitted, they are charged together at the true peak of
    what they put on each input, scaled, the rest once; otherwise (noise, a burst, most music files, a file too long for
    one recording of 262144 frames, then recorded in parts that overlap) and for the impedance sweep, the whole
    recording, lead-in and tail included, is charged its true peak plus the background, scaled. Every recording plays
    the signal 85.3 ms longer before the part that is fitted, and runs on silent for 128 ms past the signal's end, so
    that a device answering up to 118 ms late is read. Every recording is judged whole before anything of it is read. True peaks are read at 32 points in every interval between samples, and 0.1 % is added for
    the reading's own error. The figure is in volts at the analyzer's own inputs, so a Probe / preamp gain plays no part
    in it.
  - Refusals. A refused run fails as any refused run does (`state` "failed", nothing saved), its `error`: "The Signal
    generator at 0 dBV would put about 56.6 V peak on IN R. The limit is 40 V peak. Lower the level, or fit a divider
    before IN R and enter its gain as Probe / preamp gain on the Signal path page. Nothing louder than the quiet first
    reading was played." The same form for "Data logging at …", "Reading 3 at …" (Data logging's Manual trigger mode,
    where the last sentence ends "… was played for this reading." after the first reading), "Wow & flutter's test tone
    at …" and "The impedance sweep at …"; where the input's own output doesn't play (not on the jig, which plays OUT L
    alone by design), "OUT R is off, but the signal still reaches IN R." follows the limit. A figure is rounded up, so
    it never reads at the limit. A reading that isn't one (missing, empty, cut short, not finite anywhere in the
    recording, still changing, made at another sample rate or on another input range than the one asked for, or a
    silent reading that can't be read): "Timbrescope could not measure the level at IN R, so it cannot tell how much the test
    signal would put on that input. Nothing louder than the quiet first reading was played." An input the quiet first
    reading itself overloaded: "The Signal generator at 0 dBV would overload IN R: even the quiet first reading, 40 dB
    lower at −40 dBV, overloaded that input on the analyzer's top input range. Lower the level, or fit a divider …".
    While it plays the job's progress says "The quiet first reading, −50 dBV on the top input range".
  - Where a level can rise during a run. Signal generator, Data logging by time, Wow & flutter and the jig play one
    level for the whole run: a level changed meanwhile is a setting for the next run, which has its own quiet first
    reading, as has each step of a sequence and each pass of a run repeated until stopped. Data logging's Manual trigger
    mode plays the same level at each reading, but anything may be turned up while the outputs are off, so each reading
    has its own quiet first reading. A reading it refuses ends the run as Stop would end it there: with two readings or
    more they are saved, `hand.held` holding the refusal and a check saying the next reading was not played; with fewer,
    the run is refused. Where an input reads past 40 V even in the quiet first reading, so that the analyzer's own stop
    trips, the reading is refused there and then by what was read, and nothing more is played.
  - The time it adds to a start, measured on the simulated analyzer playing in real time at 48 kHz: about 1.1 s for a
    steady tone (Signal generator's sine, Data logging, Wow & flutter's steady tone), more where its tones are slow or
    close together; a whole loop or sweep adds its own length and a little more (a 131072-point Signal generator square
    wave about 3.9 s, a 131072-frame impedance sweep about 3.7 s, a 32768-point pink noise about 1.6 s, Wow & flutter
    with flutter added about 3.8 s, a WAVE file its own length).
  - Still not covered, and left to the analyzer's own stop: live mode at a generator level (Level & distortion in
    continuous mode); the first block of a sweep or search set at the generator; and 0.42.0's list: a foreign signal at
    or within about a bin of a test frequency, a path that distorts strongly (it is taken as linear), two outputs whose
    signals cancel at one input, and DC. The figure also rests on the analyzer's own calibration between its output and
    input ranges, which the quiet first reading and the full level may use differently. The figure's own error is within
    the analyzer's tolerance of 0.1 dB (2 mV and 0.16 V at 40 V in the cases found). A part of a file's signal
    more than 100 dB under its strongest part is not charged on its own, so a path that raises that part alone by as
    much is not seen. At the start and the end of a steady signal, hum or noise that hides a crest can hide a larger
    answer from the device than the guard on the start and end allows for.
  - What the check costs on the safe side. Tones whose frequencies are related (a harmonic pair) are charged as if their
    peaks met, as 0.42.0's check charges them; measuring the waveform with its phase would cure it. A signal read by its
    peak has hum and noise scaled with it, and the background beside it: at a 40 dB rise, 4 mV peak of hum adds about
    0.8 V to the figure, and about 0.2 V of hum on its own refuses the run (a burst that puts 36 V on an input with
    30 mV of 50 Hz hum there is refused at 42.1 V). A noise loop is refused when its own loudest peak would pass the line, even where
    a shorter run would not reach it. The 0.1 % added for the true peak's reading refuses a figure from 39.96 V.
  - Nothing else changes: a run that is not refused plays what 0.44.0 played after its quiet first reading, on the same
    input ranges, and nothing measured, judged or stored moves. With the check off (a test's switch, `app.idle.QUIET`)
    each of the four plays exactly what 0.44.0 played, buffer for buffer. The window says before each of the four plays
    (Run's hover, the Guide's steps and the generator level's hint) that a quiet first reading comes first and why; the
    help topic `quiet_first` holds the explanation.
  Since 0.44.0, what a program meets (every change a program can observe):
  - The window's 384 kHz control: "384 kHz · capture only" is the fourth choice of the Analyzer page's sample-rate bar,
    in place of the Off/On switch for `analyzer.capture384`. Chosen, it sends one `PATCH /api/v1/settings` of
    `{"analyzer": {"rate": 384000, "capture384": "On"}}`, the two writes the switch and the rate made before; 48, 96
    and 192 kHz send their rate with `capture384` `"Off"`. When it may be chosen is unchanged (`capture384.available`).
    `rate` 384000 alone is still a 400 while `capture384` is `"Off"`. Going down, a `PATCH /settings`, an Undo, a Redo
    or a revert that names a rate of 48000, 96000 or 192000 without `capture384` sets it `"Off"` with the rate (before,
    it stayed `"On"` at a lower rate). An Undo, a Redo or a revert that goes back to 384000 sends `capture384` `"On"`
    with the rate, and is refused where the choice is greyed out. An older project saved with it `"On"` at a lower rate
    opens at that rate and asks for no 384 kHz.
  - A run's verdict is the one saved with it. A run shown as measured (`GET /results/{m}`, `GET /runs/{id}/results?analysis=measured`,
    a report and a run's CSV as the window shows it) gives the verdict saved when it was measured, whatever the limits
    are now, and none where Limits were off then: `gradedNow` is false, `present.grade.inForce` and `ungraded` follow
    the run's own limits, and a report's run line no longer says "graded again … with the limits then in force".
    `POST /api/v1/results/{m}/analysis` takes `regrade` with `mode` `"as measured"`: true grades the run on show
    against today's limits (`gradedNow` true; nothing stored changes, and the report keeps the saved verdict); false,
    or another run put on show, gives the saved verdict again; a `regrade` that is not true or false is a 400. A
    recalculation (`"analysed again"`) is graded against today's limits, as before. A sequence's stored step verdicts are
    untouched. A regrade lasts for one showing of one run: putting another run on show (or the same again), deleting
    or restoring it, a change of mode (a recalculation ends it before its recording is read, even one that fails) and
    another project end it. A request with `regrade`, true or false, names its `run`: without it, a 400 `bad_request`;
    409 `not_on_show` where that is not the run on show. A Noise & hum run graded by another rule than today's (its
    level against an S/N, or its S/N against another reference; a key an older record lacks taken as the setting's
    default; a digital run, which does not read that setting, never) can't be regraded: 409
    `regrade_needs_recalculate`. A refused request leaves no regrade asked for the page. A run shown as measured carries `gradedWith`
    `{curve}`: the limit curve its saved verdict was graded against, as the run saved it.
  - Every verdict says which case it is: `GET /results/{m}/readings` carries `analysis` and `gradedNow`, and the
    command line's `readings` prints the case under the verdict; `GET /runs/{id}/results` carries `analysis`
    (`"analysed again"` by default: recalculated, graded against today's limits; `"as measured"` with
    `?analysis=measured`). `GET /runs/{id}/data.csv` by default gives the run as the window shows it, as a report does:
    as measured with its saved verdict and limits on a page with both modes, unless the run on show is recalculated
    there. A report "as the window shows each run" gives a run not on show as measured with its saved verdict (0.43.0
    recalculated it against today's limits); each grade carries `basis` (`"saved"` or `"recalculated"`), a
    recalculated run's line says so, and the tally says how many were recalculated. A verdict saved with Limits off,
    or by an older record whose settings say Limits were off, is none anywhere (`limits.in_force`, on where a record
    does not say; the runs list follows it). A saved verdict whose rule was on a row this version took out keeps its
    recorded outcome, the rule "not read".
  - `GET /api/v1/results/{m}` before the page's first run (`runId` null) carries `planned` `{measurement, source:
    "dac", views: [{id, name}], figures: [{id, name, card, order}]}` for every page a DAC run draws from a list of cards
    (Level & distortion, Noise & hum, Intermodulation, Data logging and the four pages only a DAC plays; not the
    stepped sweeps): the cards a DAC run of that page gives, from the same lists (`app/present.py` `dac_planned`). The
    window draws them, empty, on a project whose signal source is a DAC. It is given only on such a project, from the
    selection a measured run's page makes (at most four on a page only a DAC plays; a DSD stream's own list on
    Out-of-band and Low-level, its bands cut at the capture's reach), with the graph's views only on Level & distortion;
    none for a format a page has no form of, nor for the DSD forms of Level & distortion, Noise & hum and
    Intermodulation. On an analogue project, the results of Level & distortion also have `planned`, with
    `source: "analogue"` and no `views`. It lists the cards that a sine run on both channels shows, each with its
    `tile` (`analogue_planned`).
  - The recipe list (`GET /state` `recipes`, `GET /api/v1/recipes/{id}`): the built-in sequences "DAC: AES17" and "DAC:
    DSD" carry `beforeAsks: ["dac.warmupMin"]`, the setting the window asks for beside their warm-up step's Done tick
    (saved as any setting, `PATCH /settings`).
  Since 0.43.0, what a program meets (every word a program could match that changed; no route, member, key, code,
  value, figure or verdict moved):
  - `GET /hookup` `checks`: a loopback (`session.dut` "none") has one tick fewer. Its first tick says "this project is
    a loopback check" (was "this session"); the two ticks of a device's wiring are one tick of cables, as the drawing
    shows them ("OUT L+ to IN L+, OUT L- to IN L-, OUT R+ to IN R+, OUT R- to IN R-: four cables, each output leg to the
    input leg of the same name."; a mixed loopback's pin-by-pin sentences joined in one tick); the unbalanced
    terminators' tick ends "that the readings then include". Every hookup: "Any unused input pair is terminated on both
    legs; …" (was "An input pair with nothing on it is terminated; …"); a balanced device's inputs, "… hot (+) to IN+,
    cold (−, or return if unbalanced) to IN−, with no terminators on connected inputs.". A DAC: "Nothing else is on …'s
    outputs: no amplifier, loudspeakers or headphones (only the analyzer's inputs)."; the volume tick follows
    `dac.control` ("No volume control": this computer's or the player's volume alone). The key is as it was:
    `dac.control` is not in it, so a confirmation stands when DUT volume control changes. `confirm_hookup` takes as
    many trues as the checks it read, as before.
  - `state.analyzer.outputOn` in continuous mode: "continuous mode · …" (was "live · …"). `state.error` and the log:
    "Continuous mode stopped: …" (was "Live stopped: …"), "Continuous mode: <page>" (was "Live: <page>"), "Saved from
    continuous mode …" (was "Saved from live …"), "Outputs off: …, continuous mode stopped, …". Alerts: "Continuous mode
    lost data", "Continuous mode caught a glitch", and a `where` of "<page> in continuous mode" (was "live <page>").
    Messages of 400 `not_live`, 409 `nothing_live` and 409 `dac_live_not_offered` say "Continuous mode"; their codes stay.
  - Templates: 400 `not_a_setup` says "That isn't a QA403 template file (format qa403-setup)."; the log says
    "Template applied from …" (was "Setup applied from …") and "<page>: the preset '<name>' applied" (was "the setup").
    The file's form, `.qa403setup.json` and `format` "qa403-setup" stay.
  - The presentation: the cards `asym` and `recovery` are named "Peak asymmetry" (was "The two peaks") and "Burst
    compression" (was "Burst squashed by"), the readings row and the CSV's row label too; a converter run's check row
    of Word-length reduction (`family` "dither") has `finding` "No rounding detected", or "No rounding to 16 bits
    detected" where the width is known (was "none found", "no rounding to 16 bits shown"), and the run's line of path
    checks says it so; the setting `thd.liveSettle` is labelled "Continuous mode settling time".
  - Words an earlier version stored with the old names are shown in today's (app/shown.py); nothing stored is rewritten.
  Since 0.42.0, what a program meets (every change a program can observe, by route and member):
  - With one channel playing (`path.chan` "Left" or "Right"), the input that doesn't play is checked before anything
    louder than the level played last plays. The check is a prediction on two assumptions: the device's path to that
    input behaves linearly between the last level and the next, and nothing else is connected to that input at or
    beside the test signal's frequencies. Within them the figure is never under the true peak; outside them the
    driver's own stop is the protection, as in 0.41.0. The check never plays what 0.41.0 would not play.
  - Where: the probe's next rung; the level set from the probe and each correction up of the trim (Level & distortion,
    Frequency response, Stepped frequency sweep, Crosstalk sweep in each direction, Output & input impedance, live
    mode); each move of the Careful approach; the loudest end of an inverse-RIAA sweep (`emph` "RIAA inv"); every
    acquisition of a Stepped frequency sweep that raises the generator after its level is set (`regulate` "On" or
    `approach` "Careful"); every acquisition of a Stepped level sweep, set at the output or at the generator; every
    block of IMD; every trial of Maximum output's searches (steady, the confirmation and the bursts, the bound carried
    from one frequency to the next); and Output impedance's second pass, before the load is swapped, by the true ratio
    of the two loads against the analyzer's input impedance. A block that overloaded is refused first, as 0.41.0
    refuses it, and is not read.
  - The figure: the rise in level, times what the test signal put on that input at the level played last, plus what
    else was there then, once. Steady tones (a sine, a pair, a multitone) are fitted together at the frequencies
    played; each is charged the larger of its fitted amplitude and its own reading, the tones are added as if their
    peaks met, and what the fit leaves is counted once at its true peak. A burst, NPR's noise, DIM's square wave, and
    any block whose tones the fit can't account for are charged their whole true peak, scaled. Where that input itself
    rose more than a dB a dB over the last move, the rise is taken at its own slope. Nothing is ever subtracted.
  - A run refused for it fails with `error`: "20 V RMS at the device's output would put about 56.6 V peak on IN R. The
    limit is 40 V peak. OUT R is off, but the signal still reaches IN R. Lower the level, or fit a divider before IN R
    and enter its gain as Probe / preamp gain on the Signal path page. Nothing louder than the probe was played." The
    same form for the probe's next step ("The probe's next step, … dBV from the generator, would put about …"), a trim's
    correction ("…, reached at … dBV from the generator, …"), a Careful move ("…, coming up to it at … dBV from the
    generator, …"), a sweep's first step ("The sweep's first step, … at the device's output, …"), IMD at one level
    ("… V RMS peak as a sine at the device's output would put about …"), the inverse-RIAA end ("The sweep's 20000 Hz
    end, shaped by the inverse RIAA curve (+19.6 dB over its level at 1 kHz), …") and Output impedance's second pass
    ("The second pass, into 800 Ω, which can raise the output by up to 39.9 dB, … Nothing louder than the first pass was
    played."); live mode shows it as `live.error`. A figure is rounded up, so it never reads at the limit. Where the
    level can't be measured (samples missing, not finite, of the wrong length or shape, a block too short, no tone to
    read it by): "Timbrescope could not measure the level at IN R, so it cannot tell how much the test signal would put
    on that input. Nothing louder than the probe was played." Such a reading is taken once more at the same level on the
    top range in the probe, the trim and the Careful approach; elsewhere nothing louder plays after it, and its block is
    never kept.
  - A sweep or search that ends for it keeps what it measured and acquires nothing more (no refining step, no noise
    floor): a Stepped level sweep's, a Stepped frequency sweep's and IMD's `stopped` "step 13 would put about 44.9 V
    peak on IN R, above the 40 V peak limit (OUT R is off, but the signal still reaches IN R)", or "the level at IN R
    could not be measured, so nothing louder was played", with `stopReason` "level" and meta `heldShort` true. Its
    drive's `generatorDbv` is the level it reached, with no ceiling note; an IMD sweep cut to one step is still a sweep;
    and the run has no verdict, as a run a cancel cut short has none. Maximum output's search stops with `stops`
    "unplayed R 45.2130771" (the figure in full; "unplayed R" where IN R couldn't be measured), its result's `why` "IN R could exceed 40 V peak"
    or "IN R could not be measured"; held before its first level, the run is refused. A sequence's step so ended is saved
    with no verdict; where the step stops the sequence on a failure, the sequence stops there, its note saying "…: it
    ended early to keep IN R within the 40 V peak limit, so it couldn't be graded …", and the steps after it don't run.
    A hold while a sweep refines its marks is what the run says, and no noise floor follows it.
  - A bridged input that doesn't play (twice the playing one) plays up to the line: a 1 dB move (a trim's correction
    up, a Careful move) plays until that input reads 35.7 V peak, and a 2 dB step of a level sweep or IMD until it
    reads 35.6 V (the next step would put 44.9 V there).
  - Not covered, and so left to the driver's stop as in 0.41.0. A foreign signal at or within about a bin of a test
    frequency, locked to the generator or not, can hide part of the test signal from the figure. A path whose gain to
    the input that doesn't play changes with frequency is taken as flat: the inverse-RIAA curve beyond its 1 kHz gain,
    Maximum output's next frequency, a sweep's later frequencies and IMD's first block. A path that distorts strongly is
    taken as linear. Pages that play at a generator level with no probe aren't checked (Signal generator, Data logging,
    Wow & flutter, the impedance jig, live mode at a generator level, and the first block of a sweep or search set at
    the generator). Two outputs whose signals cancel at one input aren't seen. Neither is DC, which the AC-coupled
    inputs don't pass. A block that clipped is kept only as 0.41.0 keeps it, marked overloaded.
  - What the check costs on the safe side. With a very large rise from the quiet probe, a little hum or noise beside
    the test frequency is enough to refuse a run: at an 80 dB rise, 4 mV peak there predicts 40 V. A multi-tone
    signal stops early, because its tones' peaks are taken to coincide. Output impedance's second pass from 8 Ω to
    800 Ω is refused once that input reads about 0.4 V peak in the first pass. A safe run with unequal Probe / preamp
    gains is still refused before anything plays, by 0.41.0's check, which takes the larger gain for both inputs.
  - Nothing else changes: where no figure passes the line, each run plays the same levels on the same input ranges
    as 0.41.0, and nothing measured, judged or stored moves.
  Since 0.41.0, what a program meets (every change a program can observe, by route and member):
  - Every refusal, warning and automatic range at the analyzer's inputs takes the exact figure on the inputs, each input
    with its own Probe / preamp gain (`path.extL`, `path.extR`) and, where it was measured, its own return: stricter
    than 0.40.0 behind a preamp, and behind a divider no longer refusing what the inputs take (0.40.0 held the volts
    at the device there).
  - The tone kept between runs (`analyzer.idle` "Keep playing") whose block reads past the analyzer's inputs' limit is
    stopped as a run is: `GET /state`'s `alerts.inputLimit` is raised with `where` "The tone between runs: IN L read …
    V peak", the project log gets the `hookup` line "Hookup withdrawn: …", `hookup` is no longer confirmed (a run is
    refused `409 hookup_not_confirmed` until it is confirmed again) and `outputOn` is null (it said "idle tone" while
    the faded stream ran on). In 0.40.0 only the driver's stop was set, with nothing said.
  - No such block goes unsaid on another way either: live mode stopped, restarted by a setting, turned off by the
    output light or a run, or failing just as one is read (`where` "live …"); the analyzer let go by a connect,
    disconnect or quit with one latched (`where` "The analyzer"); the 384 kHz check's part with a DAC ("The 384 kHz
    check"); a DAC run whose feed can't be put back after one. `POST /hookup/confirm` while one is latched and not yet
    said says it first and answers `409 input_limit` ("IN L read … V peak just before this confirmation, … the
    confirmation was not recorded. … then confirm the hookup again."): the confirmation is given again; so does one
    latched while the confirmation is being recorded. Where live stops for such a block, `GET /state`'s `live.error`
    and, once stopped, `liveFrozen.why` are its words ("IN L read … V peak, more than …"); a stop from before live
    listened is not said again nor taken for live's error. The 384 kHz check's part with a DAC that reads such a block
    ends as a failed job (it was kept as the 384 kHz rate not having heard the DAC). `POST /live/start` over a tone
    that had just read one answers `409 hookup_not_confirmed`.
  - Square & triangle response, level set at the output (`wave.drive` "Output volts"): the refusal before anything
    plays holds the run's own rule (the flat top on the inputs with the overshoot budget, as the settings' check does)
    and its words are those: "… V peak to peak at the device's output puts about … V peak on the inputs, and a square's
    overshoot (budgeted at 30 % of the step) could take that past the 40 V they may take. Nothing was played." (0.40.0:
    "… V peak to peak is … V peak at the inputs, above the 40 V this app drives to.", the flat top alone, past 80 Vpp
    with no gain entered). With a Probe / preamp gain entered (`path.extL`, `path.extR`) the run's check and the
    automatic range are worked out on the inputs, each input with its own gain and both inputs whatever plays (with the
    level set at the output, from what came back to each in the probe): the figure "puts about … V peak on the inputs"
    is the analyzer's, and the run's `inputRange` may differ. A return the probe couldn't read refuses the run ("The
    probe couldn't establish the level at IN …"). A run with no gain entered is unchanged, but for an input that
    doesn't play and takes more than the one that does, which is now refused. A level it would refuse is refused when
    the run is asked for (`400 drive_unmet`, and in a sequence's check before it starts), not once it has started.
  - Square & triangle response's overshoot allowance is said as what it always was, 30 % of a square's step (1.6 times
    its flat top: no square's refusal moves; its words gave twice that share, which the check never applied). A triangle, which has no step, carries
    none: its own peak on the inputs is held to 40 V (it was held to 25 V), its automatic range follows that peak, and
    its refusals say "… puts about … V peak on the inputs, past the 40 V they may take." `GET /help`'s `wave_level`
    says so. This changes ordinary triangle runs, no gain entered: their `inputRange` on Auto is a range or so lower
    (1.4 V peak on the inputs: +6 dBV, was +12; 5 V: +18, was +24; 20 V: +30, was +36). Runs already saved keep theirs.
  - A DAC run's input range read from the pilot (Test files) puts each input's gain before it back: with a preamp
    entered it is higher than in 0.40.0 (it was too low by the gain), with a divider lower; its first range is from each
    channel's L2 (`l2VByChannel`) with that channel's gain, the larger taken, where the check kept them (it was the
    quieter channel's `l2V`); a pilot that clipped gives no level, and its reading goes on the highest range. The
    ranges a DAC record keeps (`ranges`) follow.
  - `GET /help`: the topics `range` and `hb_safety` say that the tone left playing between runs is stopped as a run
    is, with the same warning, and the hookup asked for again.
  - The window only (no member changes): a level set at the output is flagged past the inputs with the gain before
    them counted; the input range's hint holds the signal at the inputs; Square & triangle response's DUT output
    voltage is marked by the run's own rule. A sequence step that connects its own load is checked into that load.
  Since 0.40.0, what a program meets (every change a program can observe, by route and member):
  - `GET /hookup` `checks`: the clause that states the analyzer's input limit says "Nothing over ±40 V (peak, DC
    included) reaches the analyzer except through a divider rated for it." (it said "Nothing connected to the analyzer
    is above" another limit); in the DAC's hookup, "…, and nothing over ±40 V (peak, DC included) reaches the analyzer
    except through a divider rated for it." Every other check, the `key` and what a run needs are unchanged.
    The same checks are what `GET /state`'s `hookup.checks`, the answer of `POST /hookup/confirm` and the project log's
    confirmation lines carry, so each says the new clause where it said the old.
  - `GET /state`: new `needs` `{zout, imp}`, each null or `{code, say, to}`: what that page's next run would be refused
    for, from the same rule the refusal uses and in its order (`code` `pad_in_the_way`, `drive_unmet`, `zout_setup` or
    `imp_setup`, `say` its message, `to` where it is put right: `session`, `signal` or the page itself; Crosstalk's
    channels are `signal`); null also where a refusal of the level comes first (above the ceiling, or past what the
    outputs can give through the attenuator). `PATCH /settings`, Undo, Redo, Defaults and Revert answer with `needs`
    too, a reply that changed nothing included. Those four refusals now carry `to` beside `code` and `message`; their
    words and when they come are unchanged.
  - Messages: a level set at the output past the inputs ends "… above the 40 V peak this app drives to (the hardware's
    own limits: 40 V RMS, 56 V of peak and DC together). Nothing was played."; the probe's overload "… far more than
    the ±40 V (peak, DC included) the analyzer may be given. …" (both said 40 V RMS without the program's line).
  - `GET /help`: the topics that state the input limit, the ceiling, the dBrG reference's button, the result check's
    delay, setups and templates, FFT overlap, Running, and the parts of the window say what 0.40.0's window says.
  - The window only (no member changes): the input range's warning shows from +30 dBV (it showed from +36 dBV);
    Switching transients' range note warns past ±40 V (it warned past ±56 V).

  Since 0.39.0, what a program meets (every change a program can observe, by route and member):
  - Settings: `dac.warmupMin`'s default is 0 ("not entered"; it was 5). A project file holds every setting it was
    made with, so an existing project keeps its 5. Since 0.55.0, a new project starts at 0. A DAC run made with it at 0 records
    `warmUp.statedMin` 0 and carries the departure it carried for a 0 before (stored as "AES17 4.5: the DAC's warm-up
    before measuring is not stated"). The labels of `dac.inputBits`, `dac.fullScaleV`, `dac.mainsV`, `dac.warmupMin`
    and `dac.temperatureC` end "(0: not entered)" (they said "not stated", "not given" or "not known"); a refused
    `dac.inputBits` says "0 (not entered) or 8 to 32 bits". The room temperature is still `dac.temperatureC`, in °C:
    the window turns a value typed in °F into °C as it is entered, and stores only °C.
  - `POST /api/v1/run` refused 409 `dac_not_checked`, and a sequence's start refused so, also carry `say` (the
    window's sentence, no API path: "Not run: this DAC has not been checked at PCM 48 kHz 24-bit. Open DAC: device and
    path and press Run.", or "Not run: the last DAC check at … failed (…). Put right what it found, then open DAC:
    device and path and press Run."; a sequence's is led by its step) and `page` ("dac"); `message` keeps its
    pointer for programs. The DAC check's words where a run's path is not known say "Run on DAC: device and path
    makes the DAC check (again)" where they said "Run the DAC check (again)".
  - The DAC plan for a sweep gains `firstHz` and `lastHz` (the first and last tone the run plays) wherever the plan is
    carried: `GET /api/v1/dac`'s `plan`, `GET /api/v1/state`'s `dac.plan`, and the `dacPlan` of the answer to
    `PATCH /api/v1/settings`. Data logging's hint says the samples' span from first to last, "longer than Measurement
    duration" only where it is longer.
  - The presentation (`GET /api/v1/runs/<id>/presentation` and the page's): where a person's field is empty, the
    cell and `why` say "not entered" (they said "not given", "not stated", "not asked" or the dash), and the DUT audio
    format left at "Not asked" has value null; the as-played rows `Maximum input level, used by the measurements`,
    `Maximum input level (DSD), used by the measurements` and `Maximum output level, used by the measurements` (they
    said "…, for later runs" and "Output there, for later runs"); the record's group "What you entered"; the warm-up's
    words "as entered, not timed" (were "as stated, not timed"); `INPUT_BITS_UNKNOWN` "not entered, and no DAC check's
    6.7.3 toggle carried into this run".
  - The DAC check's summary line begins "Measurements can go ahead." or "Measurements wait: …" by the program's own
    rule (a failed path other than word length holds measurements back); the rate clause says "the rate-check tone's
    image where 48 kHz puts it" (was "at the rate sent") and the maximum input level "usable to −1 dBFS on both
    channels" only where both channels share it; no word length is promised. Its Polarity note reads "not measured by
    the DAC check; Level & distortion measures it." with topic `dac_polarity`; a level check held against an earlier
    run with no maker's figure says so in its row's `compared` ("Held against an earlier run's 2 V; no maker's figure
    entered."); the next step for a missing maker's figure reads "Enter Rated full-scale output under DUT
    specifications, on the DAC page.".
  - A card's `why` where the analyzer limits a figure: with a bound in the reading, "DAC's own ≤ this, only 4.5 dB
    clear" (≥ for a lower bound), else "the DAC's own is at or below this" (or above); with no bound, the reading's
    own reason where it is short enough for a card (it keeps its figure: "2.3 dB above the analyzer's own"), else "no
    bound can be given either way" or "no bound: analyzer harmonics may cancel the DAC's", said by one card of a page
    (a later card that shares it says "no bound, as for THD+N"); `whyWhole` holds the whole reason, ending "; no bound
    can be given either way.". Noise modulation's largest change at or under the steady-noise figure has no bound and
    `why` "within steady noise, analyzer noise may hide changes" (its stored reading and its CSV row are untouched).
    "Not judged" has one reason, "the analyzer's characterisation has no figure for them" ("… for it" on a card); an
    interval says "the true value lies in this range" (was "within the range given"); the noted mark is "•" (was "i");
    the view "Clock" is "Clock timing"; by-tone columns of one name are numbered ("known distortion 1", "known
    distortion 2"); the topic ids of `l2V`, `#fullScale` and `clockPpm` are `max_output_level`, `dac_extrapolated_fs`,
    `dac_clock_offset`.
  - A balanced-input DAC run's not-judged notice ends "Balanced inputs: set them unbalanced on Signal path." and its
    "What to do" reads "Balanced inputs are not characterised for DAC runs: set them unbalanced on Signal path, then
    characterise." (both said "This version makes no characterisation for balanced inputs.").
  - The presentation's characterisation notice, where a characterisation is saved and used but has no figure for some
    readings, reads "N readings not judged: no figure for them in the saved characterisation, and characterising again
    gives none." with `action` null (it offered `characterise`); with no usable characterisation, or one that reaches
    only so far under a range's top, it keeps `characterise`. On Noise modulation, a low-level reading no larger than
    steady noise shows has no bound in the presentation wherever it is shown (cards, Detail, record rows, the checks'
    evidence); a card whose channels differ says "L within steady noise, R above it". A label typed for a point taken
    by hand is in the presentation's `typed`, whatever its words.
  A program matching on any of those words must follow. No member, route, value or stored text was renamed; words a
  run stored before 0.39.0 are not rewritten, and the window and report show a stored "not stated" of a condition in
  today's words ("not entered (Test conditions, DAC page)").
  Since 0.38.0, what a program meets: "saved" where the words said "kept" (the owner, 16 December 2026: "Saved
  instead of kept. Period."). The words of `ending`, `message`, `words`, `why`, `summary`, a check's `text` and the log's
  lines that said a thing was kept now say it was saved ("Saved as r0004 in the run history.", "Baseline saved for this
  analyzer at 48 kHz, …", "the readings so far are saved", "Nothing was saved."); a program matching on those words must
  follow. No member, route or value was renamed: `kept`, `keptAs`, `sameAsKept`, `canKeep`, `unitLabelKept`,
  `POST /api/v1/live/keep`, the `keep` request member and answer, `--keep`, `live keep`, and the stored values `Keep
  playing`, `Keep the last` and `Keep the median try` stay as they were. Words a run or the log stored before 0.38.0 are
  not rewritten; the window and the report show them in today's words.
  Since 0.37.0, what a program meets: the characterisation at every sample rate in one run (the owner, 16 December
  2026: "Have char run at all possible rates"). `POST /api/v1/analyzer/characterise` reads every part ticked at 48, 96
  and 192 kHz in one job, each prompt once (the shorted inputs, the unbalanced loopback with the baseline at each
  rate, the swap, the balanced loopback, the cell; the polarity is read once, at whatever rate the analyzer is at,
  and saved into every rate's record), and puts the analyzer back at the rate it started at however the job ends;
  an analyzer lost inside the job leaves the settings at the rate the run started at. While a characterisation runs
  or waits no setting may change (`409 busy`, "The characterisation is running (job N): …"), as while the 384 kHz
  check runs. It takes `check384` (true or false; left out, false; read only where `steps` holds `shorted`): the 384 kHz check with
  nothing playing, read on the shorted inputs by the check's own code and rules and saved just as `POST
  /api/v1/analyzer/check384` `{part: "quiet"}` does, after the noise (or first, where the run is at 192 kHz); the
  part with a DAC is still run on its own. The job's result
  gains `endingLead` and `endingRates` `[{rate, words}]` (one plain line per rate, the 384 kHz check's last), and
  `readouts` `{rate: readout}` (each rate's own record); `ending` is the lead and the lines joined, and its words
  changed ("Characterisation finished, <when>. 48 kHz: saved the DAC characterisation (unbalanced) and the unbalanced
  baseline. …", "saved" where they said "kept"). In `kept`: `byRate` `{rate: {steps}}`, `baselines` (each rate's, as
  saved; `baseline` is the last of them), `check384` `{part, passed, error, rows}` or null, and `partRates` gives the
  loopback, the swap and the polarity at every rate they were saved at; `anySaved` is true where the run saved
  anything at all (the 384 kHz check's part included). Where the analyzer did not end at the rate the run started
  at, the result carries `backTo` `{rate, at}` (the rate before the run, the rate it is at), or `{rate, at: null,
  lost: true}` for an analyzer lost inside the job. `GET /api/v1/analyzer/characterisation` adds
  `charRates` (48000, 96000, 192000) and `chars` `{wiring: {analogue: [...], dac: [...]}}`, one entry per rate of
  `charRates`, each from that rate's own record and no other: `{kind, wiring, rate, state, made, why, ...}`, the DAC
  kind's `state` `current`, `skipped`, `outOfDate`, `partial` (only the shorted inputs' noise or the waits saved at
  that rate: not characterised), `none` or `notBuilt`, with `steps`, `short` and `words`; the analogue kind's
  `current`, `flagged` or `none`, with `flags`. `check384` is the card's 384 kHz line: `{rate, available, case, words,
  checkedAt, parts [{key, name, state, made}], failed {part, words} or null, notJudged}` (`failed.words`: the first
  figures not within their limits, each signed, with its limit). `dacJudged` is the state at the rate DAC
  measurements capture at (`dacCapture.rate`) for the input wiring in use, what the banner and a DAC result's notice
  say (`notSupported` at 384 kHz: the analyzer never plays there). `readouts` `{rate: readout}`. `sheet.options` gains
  `check384`; `sheet.minutes` gives each part's time at every rate without the waits; `sheet.plans` `{ticked keys joined
  by ",": {changes, waitMinutes, minutes, measured, everyRate}}`, the whole run for each set of ticks from the rate
  the analyzer is at, its changes of rate counted as the run makes them, each with its destination's own wait;
  `sheet.rates`. With no analyzer connected the answer carries `charRates`, `chars`, `check384`, `dacJudged` and
  `readouts` too, empty. `cardRate` stays the rate in use (192 kHz while
  the analyzer captures at 384 kHz), and `wirings`, `baseline`, `baselines` and `readout` are still given at it for
  programs that read them, but the card shows every rate and no rate stands for another. Stored records keep their
  form: a unit characterised by 0.36.0 at one rate reads `current` (or `skipped`) there and `partial` or `none` at
  the others, with no migration. A DAC run is judged against the record of the rate it captured at and no other, as
  before; captured at 384 kHz, its why now names that rate.
  Since 0.36.0, what a program meets: cross-correlation averaging on Noise & hum. `noise.avgType` takes
  "Cross-correlation" (relevant, as every averaging type, when `avg` is above 1), set by `PATCH /api/v1/settings`, a
  preset, a setup or a Test sequence step like any analysis setting; `thd.avgType` and `gen.avgType` do not take it
  (400 `invalid_setting`), nor does `noise.avgType` with a DAC as the signal source (`dac.source` an audio device or test
  files; a setup lists it as not applied). The project's hookup, its key and its checks are unchanged. A run with it
  stops once before it reads, a job prompt of `step` "splitter" in the ordinary form (`head`, `steps`: "Connect one
  output of the device to IN L and to IN R, with a splitter." and "Leave nothing else on the inputs."), answered by
  `POST /api/v1/jobs/{id}/continue`; cancelled, nothing is read. A Test sequence step stops the same way, once for
  the steps with it that follow one another, and the sequence stops again before its next step without it, for the
  splitter to be taken out (`prompt.step` `restore`, `prompt.restore` `splitter`: "Take the splitter out." and "Put
  the inputs back as the hookup has them."); a single run asks for nothing afterwards (the page says so). Continued,
  the run is an ordinary run of both inputs, every member of its result what "Power" gives for the same blocks, with
  `xcorr` added: `{inputs, averages, effectiveAverages, window, kSigma (3), measuredAt (5), minDof (100), splitter
  {at, by} (the stamp the continued prompt gave), shown, restsOnHookup, withheld (why, where not shown), check
  {outcome ("agrees", "contradicts", "nothing to go by"; "withheld" for a run without the stamp), how ("band"),
  levelDb, phaseDeg (IN R against IN L), coherence, commonZ, phaseTolDeg, reason}, figures {noise, snr, density}}`,
  each figure `{name, unit, value, sigma, bound, power, sd, dof, withheld}` (the density also `input`, referred to the
  device's input as the ordinary one is): measured where the real-part sum stands `measuredAt` standard deviations
  clear (`bound` null, `sigma` the larger side of its one-sigma in dB), else `bound` "<" (">" for SNR) and `value` the
  bound, from max(P, 0) + `kSigma` sigma; `value` null with `withheld` where an input overloaded, the ordinary figure
  was not made, or `dof` (bins times effective averages) is under `minDof`. The checks begin with `xcorr.same`
  (reasons `agrees`, `nothing-shared`, `levels-differ`, `phases-differ`, `no-splitter`). Live mode gives `xcorr`
  `{live: true, words}` and the check `xcorr.live` alone. The spectrum graph gains `Xmx`, `Xmn`, `Xav` (the
  cross-spectrum's magnitude: a picture, no figure is read from it) and `Xres` (what unshared noise alone would leave,
  dashed). The readings, the CSV and the report gain the row "Cross-correlation" and one row per figure, named "…
  (cross-correlated)", the same figure in both columns ("−121.4 dBV ± 0.3 dB", "< −118.2 dBV", "— (withheld: …)"); a
  limit rule on such a row reads a bound as on any bound; the summary line adds "· cross-correlated <… dBV". A
  comparison (`GET /compare/noise`) of a run with these figures and one without names it in `differs`
  ("Cross-correlation") and `analysisWords`, and makes no change of a bound. A saved run recalculated with the choice
  has its figures only where it carries the stamp. The saved baseline is read against the ordinary figures alone.

`kind` decides what a change does:

| kind | Effect after a run | In the window |
|---|---|---|
| `run` | Needs a new acquisition (range, FFT size, level, wiring …) | its row tinted amber in the settings column, "Next run" |
| `analysis` | Applied at once to the run on show, from its stored recordings (window, band, weighting, harmonics, units …) | its row tinted amber, "Applied" ("Not applied" where `inReadings` is false) |
| `view` | What is shown or checked (graph view, limits) | not marked |
| `label` | Describes the project | not marked |

So a script can measure once and then try every window, band and weighting on the same data: set the analysis
setting, then read `GET /results/{m}` again. The settings it was taken with stay saved in the run's own record.

A band is read no higher than 0.45 × the sample rate. A `Custom` band (`lo`, `hi`) with nothing left under that (21.7 to
22 kHz at 48 kHz) is refused in words naming the band and the rate; the level sweep (`tvl`) and the frequency sweep
(`tvf`) refuse it before anything plays. One whose `hi` is at or below its `lo` is refused when it is set, `400
invalid_setting` with `key` `hi` ("the band's upper edge must be above its lower edge"). For `thd` and `noise`, a
`Custom` band holding no FFT bin centre at the page's FFT size and the rate is refused too, with `key` `lo` ("the band
100–120 Hz holds no FFT bin at 1024 points (46.9 Hz apart): widen it or choose a larger FFT"), and so is `thd.fundHz`
with `fund` `Typed` at or above 0.95 × half the rate, as `thd.freq` is. A saved run read again with such a band (its own
FFT size and rate), or with a typed fundamental at or above half its rate, fails in the same words rather than
reading from nothing.

### The level at the device's output

`thd`, `fr`, `tvf`, `xtalk`, `zout` and `imd` have `drive` (`"Generator"`, `"Output volts"` or `"Output watts"`) with
`outV` (V RMS) and `outW` (W); `tvl` has `drive` with `fromV`/`toV` or `fromW`/`toW`, its `step` still in dB; `wave`
sets a square's output in volts peak to peak (`outVpp`). With `"Generator"` the level
is `level` (`from`/`to`), dBV at the device's input, as always. Otherwise the target is at the device's output, the
analyzer's inputs:

1. **Before anything plays**, the target is checked: watts need `session.load` (ohms, with `session.dut = "device"`),
   and no target may put more than 40 V peak on the inputs (+29.0 dBV for a sine): that is the app's own limit, under
   the 40 V RMS (and 56 V of peak and DC together) the inputs take on every range. A failure is `400 drive_unmet`.
2. **The probe** climbs, because the gain is unknown: short readings on +42 dBV at 80, then 60, then 40 dB under the
   target (each between −100 and −20 dBV at the device), at the measurement's frequency (`fr` and `tvf`: 1 kHz),
   stopping at the first that sees the device (THD+N under −35 dB) or whose next rung could bring the output within
   20 dB of the target. So a device with 60 dB of gain is probed 80 dB under its target. Then one longer reading at
   that level on the most sensitive range. Its gain, per playing channel, sets the generator: target minus the larger
   gain. A probe that reads mostly noise or distortion (THD+N above −30 dB) stops the run, nothing louder played.
   The readings are 8k frames on the rungs and 32k on the last, longer for a low tone (doubled, to 256k at most,
   until the tone stands at least 6 bins up, so its THD+N can be read: 64k for 20 Hz at 192 kHz); a tone too low for
   even that stops the run there, since a probe whose THD+N can't be read can't be told from noise. A probe tone
   between bins (`thd.round` `Off`) whose leakage stands too far over what it leaves for its model to be trusted
   (`leakageOver` below) is read again resampled onto a bin, where there is no leakage to model.
3. **The trim** (`thd`, `fr`, `tvf`): one 8k-frame reading at that level (longer for a low tone, as the probe's), and
   one correction toward the target (at most +1 dB, −3 dB) for a gain that sags as the level rises. A trim reading that overloads its range (more than 3 dB
   over the target) stops the run. The generator is never set above the ceiling: a target
   that would need more fails the run, after the probe, with the gain in the message.
4. **A level sweep** steps through output levels from `from…` to `to…`, `step` dB apart, each at target minus the
   probe's gain. The steps that would need more than the ceiling are dropped (a check says where the sweep ends).
   Every level sweep, set either way, also stops before a step expected to put more than +29.0 dBV on the inputs, and
   stepped frequency sweeps stop after one that did (a device with more gain away from 1 kHz). A log sweep can't stop
   part way: keep its target well under the limit for a device whose gain rises somewhere in the band.

The run records it all as `results.drive`: `{by, unit ("V"|"W"), loadOhms, target, from, targetDbv, fromDbv, text
("1 W into 8 Ω"), key, probeDbv, probeHz, probeRange, gainDb {L, R}, probeOutDbv {L, R}, generatorDbv, trimDb, trimTries,
achievedDbv, shortDb, thdnDb}` (a Stepped frequency sweep with `tvf.approach` `Careful` adds `trimMoves` and, where held short
under the level limit, `trimHeld`) (the trim reads, corrects and reads again, up to 4 times, until the output is within 0.02 dB;
`achievedDbv` is what the last reading gave, `shortDb` the target less that, `thdnDb` the THD+N there, from 20 Hz to 20 kHz (for
a tone under 13.3 Hz from 1.5 times the tone, so that the harmonics its clipping puts under 20 Hz count); a shortfall over 0.25 dB,
or THD+N over 10 % there, raises a flag on the run, and a level the device gives only by clipping is refused, as is one
short of the target where THD+N can't be read) (a level
sweep: `generatorFrom`, `generatorDbv` for its last step, `endsAtCeiling`, and no trim). `results.loadOhms` is the load
named when the run was taken, and per channel `volts` (RMS) and `watts` (null without a load) go with every Level &
distortion reading and every step.

The groups: `session` (the project's fields: name, what is being tested (`kind`, the window's Test sequence)
and what's connected, device details, `load` and its rating, the ceiling), `path` (wiring and channels: `mode`
`Balanced`, `Unbalanced`, or `Mixed` with `out` and
`in` each given; what sits before an input), `analyzer` (rate, demo and its device, idle generator, settling after a
range change, what to do when unplugged), one group per measurement, and `limits` (the pass/fail limits and whether
they show). The full table is in [api-reference.md](api-reference.md#settings).

### The noise limit and its metric

`limits.noise` is a noise level in dBV (at most) or an SNR in dB (at least), as `noise.grade` was when the limit was set. The
project saves which (`noiseLimitAs`, in the same write as the limit). The limit judges only a reading of that metric, in every
place that judges one: a new run, a sequence's step, live readings, a run analysed again or regraded, the report, the CSV and
the list of runs. If the reading is of the other metric, because `noise.grade` was changed or because a sequence's step left its
limit, the limit gives no verdict. (Up to 0.65.0 a limit of −100 dBV was judged as an SNR of at least −100 dB, which every run
passes.) `ungraded` gives the reason, "The project’s limit is for noise level, not for SNR." or "The project’s limit is for SNR,
not for noise level.", and so does a step's `notJudged`. Such a run is saved with `limits.noise` null and `limits.noiseFor`
(`noise level` or `SNR`) in its settings. Limits on other readings are judged as before. A limit sent by `PATCH /settings` is for
the metric that the page has then. A limit is its figure and its metric together: −100 dBV and an SNR of −100 dB are different
limits. This holds wherever a limit is replaced (`PATCH /settings`, a preset, a template, a setup, `/settings/defaults`,
Undo). A preset saved while the limit is for the other metric has
no limit. A preset's limit is for the metric that the preset was saved with, and so is a `limit` sent with `PUT
/presets/noise`. A project saved before 0.59.0 may not say what its limit was set as: it is then taken as set for the metric that the
page has when the project is opened.

### Undo, redo and defaults

- Every change to the settings is a step that can be taken back: `POST /api/v1/settings/undo` and `POST /api/v1/settings/redo` (409
  `nothing_to_undo`, `nothing_to_redo`; 409 `cannot_undo` when the step can't be made as things stand: while a
  measurement or the relock runs it is kept, to be tried again when that ends; one that no longer fits the
  settings is dropped, so the older steps can still be reached, and the message says which).
  How a graph is looked at (view settings) is not a step; the limits are. Up to sixty steps, per project, for as long
  as the app runs. Each answers `{settings, changes, did: {labels, where, n}, undo, redo}`, and the state carries
  `history {undo, redo, depth, recipe}`: what each would do next (`{labels, where, n}` or null). While a
  sequence runs neither is offered (`history.recipe` true, both null) and both answer 409 `busy`. The settings that the
  sequence sets and puts back are not added to the history, so after the run Undo takes back the last change made before it.
  A step that touched a limit the run set keeps only its other settings. A label that you change while the
  sequence runs is a step as usual. (Up to 0.65.0 a step from before the run lost every setting that the run set.)
- `POST /api/v1/settings/defaults` `{keys: ["thd.fft", "thd.win"]}` resets those settings to the
  values of a new project, as one step. The default of some settings depends on other settings (`defaultWhen` in `GET /schema`), for
  example a list of levels in volts or watts. Such a setting gets the default that matches the other settings as this call leaves them.
  Finding the default and applying it is one operation, so no other change can come between. A limit (`limits.thd`) is reset to its
  default for the project's Test sequence (since 0.27.0). The project's and the analyzer's own details (`session.*`, `analyzer.*`) have no defaults.

### The bench's parts and their ratings

- `session.loadWatts`: the power the load on the device's output is rated for (0: not given). `path.extMaxV`: the most
  a divider before the inputs takes, volts RMS (0: not given; it counts while `path.extL` or `extR` is negative).
  With either, the most a run may reach at the device's output is the lower of the two (the volts that put the rated
  power into the load) and what the analyzer's inputs take: a level set at the output beyond it is refused with 400
  `drive_unmet` (a square or triangle by its RMS: half its peak to peak, or its peak over √3; an IMD level,
  `imd.outV` or `outW` peak as a sine, by the RMS of what it plays, a 1:1 pair 0.7071 of it and a 4:1 pair 0.8246, a
  multitone, NPR or DIM's square and sine as their own signal has it, the refusal giving both: "25.69 V RMS peak as a
  sine: 18.17 V RMS in all, 1 W, more than the 0.75 W …"; a sequence's load stops count its power the same way; the
  analyzer's inputs' 40 V peak is held to the level itself), a sweep or a search
  stops before a step it expects to pass it, or after the first step that does (`stopped` says so; the first step can,
  where the level is set at the generator and the device's gain isn't known yet), and a run whose readings went past
  it carries a `bad` check saying by how much ("The output reached 8.241 V RMS, 8.49 W into the 8 Ω load at its
  loudest: more than the 5 W …"; where a block clipped the input, which reads low, "reached at least …", the check
  ending "(a block clipped the input, so it reads low)", and Data logging's stop "put at least …"), in every measurement and in live mode (`/live/latest`, and the run `live/keep` saves): from the run's
  `meta.reach` (below), the highest RMS over any 0.2 s that either input read in any block of the run, gain probes,
  retakes and settling tries included (IMD's `level` is the level of the sine with the same peak, not an RMS; Output
  impedance reads its first load's level, as its second load has a rating of its own, and a Frequency response
  against the right input reads IN L alone). A run saved before `meta.reach` was reads the highest level in its
  results on either input, a reading over time's highest, and for Frequency response, Square & triangle response, Crosstalk
  and IMD the highest RMS of the recordings, read as `meta.reach` reads a block (below). Data logging with a tone fails after its
  first reading instead, Crosstalk by sweep after the first output's sweep, and Output impedance after its first look
  at the output. Crosstalk by sweep at the generator's level on an Auto input range first plays a 1 kHz tone of 8192
  frames on each output alone, and a Frequency response by Chirp or Noise there a short piece of its own, 32768 frames
  at 48 kHz (in proportion at higher rates; the whole where that is shorter; a period of Periodic noise at least), each read
  on the +42 dBV range, which it doesn't clip, read as `meta.reach` reads a block: the run fails there, before the
  whole plays, where it passes the limit, and the range the run starts on is the one its peak needs. A Chirp's piece is
  a short sweep of the same band, level and shape, a Noise piece a stretch of the very noise the run plays
  (`fr.periodic`) holding its loudest 0.2 s, for Periodic noise starting where one of its noises plays the second time.
  A short sweep crosses each frequency too quickly to read what the whole will (an inverse-RIAA one about 4 dB under,
  and less of a sharp peak in the device's response), so for a Chirp and for Periodic noise the device's response is
  read from the piece (the recording over the stimulus at every frequency it holds, taken as at the band's edges
  outside it; a sweep's response kept to its first three quarters, which leaves out its harmonics) and the whole
  worked out from it, read as `meta.reach` reads a block: the run fails there where that passes the limit ("A short
  sweep at the run's level put 4.956 V RMS at the device's output; the whole sweep, worked out from what the device
  made of it, would put 9.179 V RMS (+19.3 dBV) there, more than …"). A device driven into clipping is worked out
  less exactly (up to about 2 dB high where it clips an inverse-RIAA sweep hard). Random noise is not worked out:
  through a device with a sharp peak in its response it can read a dB or two higher in the whole than in its piece;
  such a run plays through, and the parts check after the run says so. A recording that clipped reads less than the output put
  out, so its level isn't known: past the limit it is said as "at least" what it read, and nothing more is played at
  that level on a range that can't read it: the run fails rather than play the other output's Crosstalk sweep, or a
  Chirp's next sweep to average (`sweeps`, which also stop after one past the limit). On an Auto input range
  (Crosstalk by sweep, Frequency response by Chirp or Noise, Square & triangle response) a recording that clipped is played once
  more on the +42 dBV range, which reads its level: the run fails there where that passes the limit, and else plays on
  the range its peak needs (at least one above the range that clipped), rather than a range at a time up, each played
  at a level not known; where the load's rating or a divider's limit is what holds the level, the clip fails the run
  at once instead (whether it stayed within can't be told). A run that ends with an input clipped carries
  `overloaded` (Crosstalk and IMD too) and, under the limit, a `warn` check that whether it stayed inside can't be told. A stepped Frequency response stopped short gives `stopped` and a `warn` check saying why. The
  hookup's check of the load names the rating.
- The analyzer's inputs: a run (or live) whose inputs read past 40.46 V peak (40 V and 0.1 dB, the figure the
  outputs stop at), DC included, carries a `bad` check
  whether or not a rating is given: "IN L read 70.9 V peak, more than the 40 V peak this app lets the analyzer's inputs
  take (they are rated 40 V RMS and 56 V of peak and DC together): lower the level, or put a divider before them
  (Signal path)." ("IN L and IN R read up to …" for both; "at least" where the input clipped). A level set at the
  output, a sweep or a search stays under it; a level typed at the generator, into a gain not yet measured, can pass it.
- `meta.reach`, saved in a run's recording (the project's `runs/rNNNN.npz`): what every block the run read reached,
  per input: `{"L": {"rmsDbv", "peakV"}, "R": {…}}`. `rmsDbv` is the highest RMS over any 0.2 s at the device (the gain
  before the inputs taken off; each 0.2 s Hann-weighted, its weights adding up to 0.1 s, and 0.05 s from the next, the
  block's mean taken off; a block no longer than 0.2 s the whole of it, Hann-weighted; a tone reads its own RMS within
  0.01 dB from 20 Hz up, a multitone up to 0.3 dB over its RMS over the whole block and NPR up to 0.6 dB, a burst
  shorter than 0.2 s its power spread over the window: Maximum output's burst of 20 cycles at 1 kHz about 7 dB under
  its own level; null for silence; the stops during a run that read a recording's level read it the same way), `peakV` the largest peak on the analyzer's input itself, volts, DC included; both to 3 decimals. Live mode
  counts from its start, and afresh when it restarts (a new FFT size, a new target at the output), so its red check
  stays once the load has been past its rating, though the level is lowered meanwhile. The two checks above read it
  whenever the run is recalculated.
- `session.ratedLoad`: the load a rated output in watts (or milliwatts) is into (0: the load named, `session.load`;
  −1: none). The app sets it: when a sequence's step connects another load, the rating stays into the one the Project
  page named, so it still reads "50 W into 8 Ω" and the SNR re rated output is still stated against its
  20 V, as are maximum output's readings against the rating (`againstRatedDb`, `ratedBandwidth`, `headroomRatedDb`:
  see [Maximum output](#maximum-output-maxout)); a level taken from it is a
  power, that power into whatever load is connected (a third of the rated power is 16.7 W, 11.5 V into the 8 Ω and
  8.16 V into the 4 Ω a step connects: see [Levels](#a-sequences-levels)). With no load named on the Project page when
  a step connects one, it is −1: no load a step connects stands in for the one the rating is into, so the rating
  can't be worked out (`rated` and `ratedDbv` in the results are null, an entry from it takes its `else`, and one
  without is refused with 409 `level_unmet`). After the run `load`, `loadWatts` and `ratedLoad` are as before it. Only naming
  a load changes the rated load impedance: when `session.load` is changed otherwise (another load named), it goes
  back to 0, so the rating is into that load; changing the rating, its unit or what is connected leaves it as it is (a
  rating of 50 W into 8 Ω, edited to 60 W in a project where 0.65.0 or earlier left a step's 4 Ω on the page, is 60 W
  into 8 Ω, and the Project page's hint under the rating says so). Naming a load does that even when it is the one the
  page shows: sending `session.load` (unchanged: the window's Rated into button sends it, while the rating is into none,
  −1, or into another load than the one shown), so a step's load never becomes the rating's
  without being named, and is named in one go.
- `GET /api/v1/parts`: `{loads: [{name, ohms, watts}], dividers: [{name, db, maxV}]}`, saved with the app for every
  project (the state carries it as `parts`); `PUT /api/v1/parts` replaces the list (400 `bad_parts`). A sequence's step that
  has another load connected takes that load's rating from this list (the least, where several have the same ohms;
  none given when it isn't listed).

### Windows and what each one costs

Every `win` setting (`thd`, `noise`, `gen`, `tvf`, `tvl`, `maxout`, `trend`) offers the same ten windows. In `GET
/api/v1/schema` each such field carries `recommended`: the four the window marks with the word "recommended" beside
their names, Hann, Blackman-Harris, Flat top and Equiripple (one list in the program, `app.settings.WINDOWS_RECOMMENDED`).

- `GET /api/v1/windows?n=65536&rate=48000` (or `&name=Hann` for one window): what each window costs at a transform of
  `n` points (64 to 1,048,576), worked out from the window as the transforms apply it at that length, never from a
  table. `{n, rate, binHz, recommended, windows: [{name, window, recommended, mainLobeBins, enbwBins, betweenBinsDb,
  worstInBinDb, highestSideLobeDb, sideLobeAtBins, mainLobeHz, enbwHz, sideLobeAtHz}]}`: `mainLobeBins` the width of
  the main lobe between its first minima; `enbwBins` the noise bandwidth, n Σw² / (Σw)²; `betweenBinsDb` what a tone
  half-way between two bins reads against one on a bin; `worstInBinDb` the largest such error anywhere within the bin
  (the same unless the top of the lobe ripples); `highestSideLobeDb` the highest side lobe against the peak, at
  `sideLobeAtBins` from it. With a `rate` each width is given in Hz too (bins × rate / n; null without one). Hann at
  65,536 points and 48 kHz: a main lobe of 4 bins (2.93 Hz), a noise bandwidth of 1.5 bins (1.10 Hz), −1.42 dB between
  bins and side lobes −31.5 dB down. `n` is digits alone; a length outside the range or written otherwise (`65k`,
  `1_024`, with spaces), a rate that isn't a positive number of Hz, or a name that isn't one of the ten (in any case) is
  400 `bad_query`, in words. An empty `name=` is taken as no name, as every empty query value is: all ten. The figures are worked out once per window and length and
  kept; the first ask at 1,048,576 points takes up to two seconds a window, so the window asks one window at a time and
  shows each as it comes. From the shell: `python -m app.client windows 65536 --rate 48000 [--name Hann]`.

No window removes the skirts around −110 dBc within about 120 Hz of a large tone that the analyzer's own gain wander
makes: they are in the capture before any window is applied.

### What is said of a DAC, and the low-level signals

Three settings of the `dac` group say what the person knows of the DAC and the room; nothing measures them:

- `dac.inputBits`: the DAC's input word length as its maker states it (AES17-2020 3.7), 8 to 32 bits, or 0 when not
  stated (the default). AES17-2020 5.1.3 dithers the stimulus at the DAC's own input word length, which may differ from
  the stream's (`dac.bits`): a DAC that keeps 16 bits of the 24 it is sent wants dither at 16. Kind `run` (it changes
  what plays) and a whole number; 1 to 7 bits or more than 32 is `400 invalid_setting`. PCM only.
- `dac.emphasis`: the DAC's de-emphasis as it was set (AES17-2020 4.4): `Not stated` (the default), `No emphasis
  control`, `Off, as the maker recommends`, `On, as the maker recommends`, `Off (supplementary)` or `On
  (supplementary)`. The clause wants the maker's recommended position, or off where none is stated; a run at another
  setting is a supplementary result, reported beside the one at the recommended position. Kind `label`: recorded with
  every DAC result.
- `dac.temperatureC`: the room's temperature in °C, 0 to 60, 0 meaning not stated (the default). AES17-2020 4.1 measures
  at 23 ± 5 °C unless the maker says otherwise. Kind `label`, recorded with every DAC result beside `warmupMin`.

The Low-level signals page (`lowlevel`) has three more, each in force only where `lowlevel.what` uses it (the schema's
`conditional`):

- `lowlevel.offsetPlan` (for `Tone on an offset` and `All`): `1/2, 1/4 and 1/8 of full scale` (the default) steps the
  low tone through those three offsets in turn; `One offset` plays the one in `lowlevel.offset`.
- `lowlevel.offset` (with `One offset`): an offset as Audio Precision's generators have it, −1.0 to +1.0 of full scale
  (unit `FS`), 0.5 by default, the same on both channels; the sine and the offset together are held within full scale.
  The DC level each offset comes to is said before it plays.
- `lowlevel.toneAt` (for `Low-level tone` and `All`): `1 kHz` (the default) or `Near 1 kHz, clear of mains and USB
  lines`, a frequency close to 1 kHz chosen so that the mains' multiples and the USB frame lines fall clear of the
  tone's bins; the result says which frequency played.

All three are kind `run`.

## The hookup check

- `GET /api/v1/hookup`: `{key, confirmed, checks: [text, ...], drawing, ceilingDbv, confirmedAt, confirmedBy, lead}`.
  The checks are written for the current `path` and `session` settings: what must be connected where. `drawing` is the
  same hookup as the window draws it, made from the very parts the key and the checks are made from (so it shows no
  connection the checks don't name): `blocks` in the chain's order, each `{id, title, sub, pins: [{id, label, side,
  ch, row, state}], changed}` (`state`: `used`, `open`, `cap` for a 50 Ω terminator, `listens` for an input on a
  channel that isn't played); `links` (plain cables between two boxes, `{from, to, label}`: what plays the codes to a
  DAC, labelled `"digital"`); `leads` `{from, to, ch, dashed, mark, changed}` from pin to pin (`mark`: an attenuator, a gain or a resistor on
  the lead); `apart` (boxes with nothing on them: the analyzer's outputs in a DAC's hookup); and `label`, the whole
  hookup in one sentence. The drawing is the truth of the wiring or it isn't drawn: an attenuator on every leg it is
  in (through a common-mode tee too), a gain or divider before an input on the lead that reaches it, a lead's hot
  conductor and its return apart (`kind` `signal`, `return`; `idle` for a channel not played), each input's state from
  the leads that end on it; a wiring it can't draw truthfully (a loopback between balanced and unbalanced) has
  `notDrawn`, the reason, and nothing else, and the checks say how it is wired. No connector is named that the app
  doesn't know (a DAC's link is "digital"). `drawings.noise`, with a device, is Noise & hum's own wiring, the device's
  input as `noise.input` has it (shorted; terminated, with `inputOhms`; or the generator connected and silent): the
  wiring of that reading, not part of what the confirmation covers. A prompt that asks for the bench to be changed
  carries a drawing of the same form, of the state to reach, with what changes marked `changed`. `ceilingDbv` is
  the project's ceiling (0 unless `session.ceiling` raises it, which adds a check about what the device's input and
  the analyzer's outputs then have to take). A confirmation belongs to the analyzer it was given on: Disconnect,
  an unplug, and turning demo mode on or off withdraw it (a rate change keeps it). It also belongs to the open project.
  Opening, making, copying or closing a project ends it, and its key is valid only for that project (see `key`, below).
- `GET /api/v1/hookup?recipe=<id>`: the same answer, and in `recipe` what a run of that sequence would play and stop for.
  The hookup sheet's description of a sequence is made from it. The options are those of `POST /recipes/{id}/run`:
  `levels=<JSON object>` (`{"level": "2.83v"}`, `{"level": 1.5}`), `every=<a level's name, true or false>` and
  `only=<step numbers from 0, separated by commas>`. In `levels`, `"1"` is a choice with that name and `1` is a value. An
  option that you leave out is as saved in the project. A `levels` that is not a JSON object, or an empty `only`, is
  refused, 400 `bad_query`. Anything else that the run would refuse is refused here with the same code
  (`409 all_steps_off`, `400 bad_level`). It comes from the same check that the run makes before anything plays. `recipe` is `{id, name, before, lead, plan, blocked, rounds, levels, rests, steps}`:
  - `before`: what the person must know or do before the sequence starts, at the levels requested. Empty if there is nothing.
  - `steps`: `[{round, step, plays, neverAboveDbv, search, probe, rewired, putBack, load, hookup, load2}]`, the steps that
    will run, in the order they run (`round` and `step` from 0). A step that runs in several rounds is listed once for each.
    Steps that run once, after the last round, may be in a different order from the sequence's: those that use the load
    already connected come first. A step that is turned off, or left out by `only`, is not listed. Its settings, such as
    Signal source (`dac.source`), do not apply to the steps after it. `plays`: `dac`, `analyzer` (its outputs) or `nothing` (it
    listens). `neverAboveDbv`: the highest level that the analyzer's outputs give the device in that step, in dBV, or
    `null` if they play nothing. It is the step's highest generator level, a level list of its own included. If the level is
    set at the device's output, or is not known before the run, it is the limit for the outputs. `search`: whether they raise the level step by step.
    `probe`: whether a quiet probe reads the gain first. The rest say what the run stops for, in this order, and are `null`
    where there is no such stop (`rewired` is then `false`):
    - `rewired`: whether the wiring must be changed.
    - `putBack`: the first load, to be connected again after Output impedance's second load (0: disconnect the load).
    - `load`: the load to connect (0: disconnect the load).
    - `hookup`: `PCM` or `DSD`, if the DAC's hookup must be checked again for that format.
    - `load2`: `{ohms, first, times}`, the second load during an Output impedance step (`ohms` 0: none, only the analyzer's
      input). `times` is its ratio to the first load, if the sequence states one, else `null`.
  - `rests`: the timed rests that will run, by their step number from 0. `rounds`: how many times the run goes through the
    steps whose settings follow the level, or through the DAC page's list of formats (1 in a run at one level).
    `levels`: `[{level, label, text, all}]`, the levels used by the steps that will run, and the switches of the steps that
    this run includes. `text` is the choice, in words. `all` is the number of rounds if the run goes through every entry in
    turn, else `null`.
  - `lead`: the sheet's opening sentence. It is the hookup's `lead`, but it says that the DAC plays the test signals and the
    analyzer's outputs stay silent only if a DAC plays every tone.
  - `blocked`: `null`, or `{step, code, words}` if the run would certainly be refused, or stop before a step plays, even with
    this hookup confirmed. `step` is the step (from 0) or `null`. `words` gives the cause and what to do. `code` is
    `other_hookup` if a step needs a different hookup from the project's. There are two cases. (1) A step plays through a
    DAC in a project set up for the analyzer's outputs, or the other way round, or through a DAC set up differently from the
    project's. A run can stop for a change of wiring or load, and for a change between PCM and DSD if some of its steps
    play in the project's own format, but never for a change of Signal source. (2) In a project set up for a DAC, a step that
    only listens has Signal source set to Generator, which ends the DAC's hookup confirmation, and the run then stops at the
    bench: for the splitter in that step, or, at a later step that only listens, for its instruction, the reading it asks
    for, its load or its wiring. A later step that plays is held up in the same way, if it plays through the DAC or takes its
    Signal source from the step that listens. `step` and `words` then name the step that listens, not the one it holds up: the
    first that sets a Signal source other than the project's. The same applies in a project set up for the analyzer's outputs if
    a step that only listens sets Signal source to a DAC. Otherwise `code` is the one that the run would be refused with
    (`wrong_bench`, `level_unmet`, `step_unfit`, `dac_source_set`, `dac_source_needed`, `capture_only`); `steps` is empty where the check did
    not get to the last step. The window then shows `words` above the ticks, and Confirm and run is disabled. This answer does
    not say whether the DAC has been checked. If it has not, the run is refused (`409 dac_not_checked`).
  - `plan`: 16 hexadecimal digits, a digest of the fields above and of everything else that affects the run: each step's
    settings, its instruction (`ask`), the reading it asks for (`note`), its limits if a fail stops the run (`onFail`
    `"stop"`), the length of each rest, and the analyzer's sample rate. It does not include the test conditions on the DAC
    page. Send it with the run (`POST /recipes/{id}/run {plan}`): if the sequence has changed since that description was
    read, the run is refused.

  Reading it does not change the checks, the key or the confirmation.
- `POST /api/v1/hookup/confirm` `{checks: [true, true, ...], key: "…", by: "who confirmed it, and how"}`: one `true`
  for each entry of `GET /hookup`'s `checks`, in order (five on a plain hookup with a device, four on a plain loopback since 0.43.0, whose cables are one check; a
  load named, an attenuator after the outputs (`path.pad`), a gain before the inputs, unbalanced inputs and a raised
  ceiling each add one; the impedance jig
  has five, whatever else is set, since its ceiling is never raised and it takes no attenuator: send one per entry
  rather than counting). `key` is the `key` `GET /hookup` gave
  with the checks that were read out to the person: if the hookup has changed since (another caller, or the window,
  changed the wiring, channels, device, load, the load's rating, attenuator or ceiling, or opened another project), the
  confirmation is refused, 409
  `hookup_changed`, and nothing is recorded. Read the checks
  out again and confirm them. The message gives the reason: what differs ("the load, from 8 Ω to 4 Ω"), that the checks were
  read in another project, that the project has been closed or opened again since, or that the key is not valid. `say` is the
  same reason in the window's words. A script that opens, makes, copies or imports a project must read `GET /hookup` again
  and have the checks confirmed again, even if the wiring is the same. Over HTTP `key` is required (400 `bad_request` without one). A block past the analyzer's inputs' limit latched
  and not yet said (continuous mode or the tone between runs had just read it) is said first and the confirmation refused, 409
  `input_limit`, nothing recorded: confirm again. The Python client's `confirm_hookup(by, checks,
  key)` sends, when `key` is left out, the key of that client's own last `hookup()` read (the checks it was given to
  read out), never the hookup as it is when it sends: a client that has read no checks is refused before anything is
  sent (`ClientError` 400 `bad_request`); `checks` left out is every one of them true. On the command line `confirm`
  needs `--key`, the `key` the `hookup` command printed with the checks. Only after the
  person at the bench has confirmed it (see [Safety](#safety-what-a-script-may-and-may-not-do)). `by` is required: a
  text of at least 3 characters saying who at the bench said the hookup is as described, and how (saved, at most 200
  characters, as `confirmedBy` and in the log); without one the confirmation is refused, 400 `bad_request`: it is the
  record that a person at the bench said the wiring is as described. (A job's Continue, below, takes `by` too, but is
  never refused without it.)
- `POST /api/v1/hookup/revoke`: withdraw it (stops live mode and the idle tone). A job running or waiting is stopped at
  once: the outputs are disarmed, so nothing more plays (a block already streaming runs to its end, the analyzer can't
  stop one part-way, and `outputOn` says so until it has; one still waiting for the inputs to settle is refused before
  it starts), and the job ends there, `cancelled`, with `cancelReason` "the hookup was withdrawn" (a repeat saves
  its last full pass as before; a run at every level tries no further round).

The confirmation belongs to a `key` made of the wiring out and in, the channels that play, what's connected, the device,
its load and the load's rating (`session.loadWatts`, which the load's check states), the jig's resistor, any gain before
the inputs, a raised ceiling, the attenuator after the outputs and demo mode: everything the checks say, so checks that
read otherwise have another key. Changing any of them makes it lapse. The key ends in `|project <mark>`, or in
`|no project <mark>` if none is open. The mark is 16 random hexadecimal digits. A new one is made each time a project is
opened (new, opened, opened again, copied, imported, made from a template, or opened as the app starts) or closed. It
contains nothing about the project and is never saved: the project's file, log and copies have the key without it. A
confirmation therefore counts only for the project whose checks were read, for as long as it stays open. If you close it and
open it again, its checks must be read and confirmed again. A key without a mark (saved by an earlier version, or taken
from the log) is refused. A run that plays a tone without a confirmation gets `409 hookup_not_confirmed`. Noise & hum, and
Level & distortion with `thd.wave = "Off: listen only"`, play nothing and need no confirmation.

## Runs and jobs

- `POST /api/v1/run` `{measurement, show?}` → `202` with the job. The window, if one is open, goes to the measurement's
  page, so whoever sits there sees it run and its results come up (see [The window shows what a script
  does](#the-window-shows-what-a-script-does)); `show: false` leaves the window where it is. `show` is taken the
  same way by `/repeat`, `/sequence`, `/recipes/{id}/run` and `/live/start`.
- `POST /api/v1/sequence` `{measurements: [...], show?}` → `202` with the job: the listed measurements one after the
  other, each as its page is set, as one job (kind `sequence`; its runs carry the job's id as `sequence`). `thd`,
  `fr`, `noise`, `tvf`, `tvl`, `xtalk`, `wave`, `imd`, `maxout`, `trend`, `pop`, `gen`, `wf` and the DAC's `dac`, `nmod`,
  `oob`, `lowlevel`, `jtest` and `impulse` may be listed; `zout`, `cmrr`
  and `imp` stop for the bench to be changed and none can be in a `/sequence` job (`400 not_in_sequence`): `zout` and `cmrr` run on their own or as a
  step of a saved test sequence, `imp` on its own. No
  list is `400 empty_sequence`. It is a script's shorthand and has no button in the window: steps with settings,
  loads and questions of their own, saved under a name, are a [test sequence](#test-sequences), run by
  `POST /api/v1/recipes/{id}/run` (job kind `recipe`).
- `GET /api/v1/jobs/{id}`: the job now. `GET /api/v1/jobs/{id}/wait?timeout=S` waits until it finishes or stops to wait for the bench (`state` `waiting`: its `prompt` says for what; default 120 s,
  at most 600) and returns it. `POST /api/v1/jobs/{id}/cancel` stops it at the next step; the outputs go silent at once.
- `POST /api/v1/jobs/{id}/continue` `{prompt, by?, answer?, choice?}`: a job in state `waiting` carries on. Its `prompt`
  `{text, n, needs, ...}` says what the person at the bench must do first (swap a load); a script sends this **only after
  they have said they did it**. Every prompt has a `head` (what it asks, in a few words), `caution` where there is
  something to know before anything is done (a load's rating, why a track is asked for again, the DC a track plays),
  `steps` (each thing to do, one to a line, in the order it is done; `after`, where there is one, what to do once
  Continue is pressed, the polarity's cell), `notes` (what else its words say: what a result rests on, why a pass is
  taken) and `reads` (what is read next); `next` gives how long that takes, as `{seconds}` where it is known or
  `{meas, share}` (that measurement's share of its run, for the window's own estimate, with `settings`, the
  measurement's own, its path and its settle, where a sequence's step is about to run with settings the page doesn't
  hold yet; none where the app can't estimate it); `emphasis` lists the connectors its words name (IN L+, OUT R−), for the window to set them apart, whole;
  `continueLabel` names its Continue for what was done ("Done: load swapped"); and where the bench changes, `drawing` is
  the bench as it is to be, in the form of `GET /hookup`'s, what changes marked `changed`. The plain `text` is the banner
  flattened once, each part once, in its order: the head (the sequence's own heading, where it gives one), what to know
  first, each thing to do, the notes, what is done once Continue is pressed or the choices offered, and "Then it reads:
  …" ("Connect the 4 Ω load. The load must be rated for the power this step reaches. Connect the 4 Ω load across each
  measured output, in place of the 8 Ω one. Keep the analyzer's inputs across the outputs. Then it reads: Level &
  distortion."). None of these is ever needed to answer it. A test signal a person plays names its file in the live prompt's
  `file` and this computer's own events.log alone: never in the project's log, its archive, an export or a diagnostics
  bundle. A plain Continue is never taken as an answer: `needs` says what the Continue
  must bring, `null` for nothing (Done), `choice` for one of the prompt's `choices` (`[{id, label}]`, each label named
  for what it does: the characterisation's polarity offers `check`, "Check polarity now", and `skip`, "Skip it"), sent as
  `choice: <id>`; `answer` for something typed (`note` names what: a reading taken by hand, a sequence step's note where the
  step says `noteRequired`; any other note may be left empty, and a plain Continue takes it), sent as `answer` (text: anything
  else is `400 bad_request`); `choice or answer` for either (a reading by hand from the third on also offers `finish`, "Finish: no more
  readings"). A Continue without what `needs` asks for, a choice the prompt doesn't offer, or nothing but spaces typed is
  `400 answer_needed`, its message saying what is needed, and the prompt stays up (a `choice` sent to a prompt that offers
  none is `400 bad_request`); each such refusal is said in the log ("Refused a Continue (answer_needed): …"). A script
  written for the polarity's old yes or no answer gets that refusal, naming `check` and `skip`. The choice made is in the log line "Continued by … Chosen: Skip it". `continueLabel`, where
  there is one, is what the window's Continue says ("Take the reading").
  `prompt` is the number of the prompt answered, the `prompt.n` that was shown to them (each stop of a job has the next
  number, from 1): a Continue for a prompt no longer up (a second Continue for a stop already answered, from the window
  and a script both) is `409 prompt_changed`, its message quoting the prompt now up, and nothing is carried on, logged or
  saved from its `answer`; a number the job never showed (above the one up, or below 1) is refused the same way, its
  message saying the job showed no such prompt; without `prompt` it is `400 bad_request`. The Python client's `continue_job` sends, when it is given no
  `prompt`, the `n` of the last prompt that client read of the job (`job()`, `wait()`, a run's `wait=True`), never the
  prompt up when it sends: a client that has read no prompt of the job is refused before anything is sent
  (`ClientError` 400 `bad_request`); `continue_job(..., choice=...)` sends a choice. On the command line `continue` needs
  `--prompt`, the `prompt.n` the `job` or `wait` command showed, and takes `--answer` and `--choice`. `by` records who and how, a text of at least 3 characters, or the project's operator as typed however short (initials:
  saved, at most 200 characters, in the log line "Continued by …" and its `by`). A Continue without a usable one is never
  refused: it is recorded as the project's operator
  (`session.operator`, the Project page's Operator) when one is typed, else as the name this computer's user signs in
  under, and the log line says which, and why ("Continued by Sam (the project's operator: the Continue named no one):
  …"; "the name the Continue sent (“x”) is too short to say who" for one under 3 characters). The window's
  Continue sends the `prompt.n` of the banner on show, once (a second click on that banner sends nothing; one the app refused can be sent again); a prompt that needs a choice shows its choices as buttons and no Continue, and one that needs something typed has the field, its Continue greyed until something is in it. It sends the project's operator as `by` when one is typed, else no
  `by`, so the app records this computer's user. The hookup's confirmation, above, still needs its `by`. The outputs are silent and disarmed while a job waits. `wait`
  returns when the job starts waiting: call it again after `continue`. Afterwards (done, failed or cancelled) the hookup
  confirmation is withdrawn, because the bench no longer matches it.

A job:

```json
{"id": "j0003", "kind": "run", "measurements": ["thd"], "state": "done",
 "created": "2026-11-10T03:11:20", "finished": "2026-11-10T03:11:29",
 "progress": {"measurement": "thd", "index": 0, "of": 1, "k": 2, "n": 3, "message": "Crosstalk: R driven",
              "capture": {"s": 12.3, "of": 21.9}},
 "runIds": ["r0001"],
 "results": [{"measurement": "thd", "runId": "r0001", "summary": "THD+N −107.5 / −107.4 dB",
              "verdict": {"metric": "THD+N", "limit": -100.0, "values": {"L": -107.5, "R": -107.4}, "pass": true,
                          "perChannel": {"L": true, "R": true}},
              "checks": [{"level": "ok", "text": "Reads like a straight loopback: gain -0.007 dB."}]}],
 "error": null}
```

`state` is `running`, `waiting` (for the person at the bench, with `prompt`), `done`, `cancelled` or `failed` (then
`error` says why). `progress` counts the job's measurements (`index` of `of`), the parts of the one running (`k` of `n`,
with `message`), and, while the analyzer streams a block, `capture {s, of}`: how many seconds of the block's length have
gone; the state is bumped once a second meanwhile, so a long capture visibly moves. A job also has `cycle` (the passes a repeat has made), `prompt` (`null` unless waiting) and, for a
saved test sequence (job kind `recipe`), `recipe` (and `progress.recipe`, see [Test sequences](#test-sequences)). A job stopped by something other than a cancel (the
hookup withdrawn, the analyzer lost while it waited, the app quitting) is `cancelled` with `cancelReason` saying what. A
job that failed on a refusal with a code of its own (a DAC part refused for its peak, test files of an older set
played) carries that code as `errorCode` (`dac_peak_over_limit`, `dac_older_test_files`, …) beside `error`.
A job, a `/sequence` job, a sequence or a repeat is said to have ended (`state` and `GET /jobs/{id}/wait`) only once its ending
is done: the outputs disarmed, the hookup withdrawn where the bench was changed, a sequence's run saved; until then
nothing else (Live, another run, a change of project) can start on what it leaves. Each finished measurement becomes a run, is saved with the project (settings, results, verdict and
the raw recordings) and goes on show.

**Waiting for a job.** `GET /jobs/{id}/wait` is the way: it answers when the job ends or stops to ask, and also when
its own `timeout` passes (120 s unless given, 600 at most) with the job still `running`, so always look at `state`.
The client's `run(..., wait=True)` waits up to 600 s (`sequence` 1800, `run_recipe` 3600) and then returns whatever
the state is; each plain request of the client times out after 30 s. `GET /state?after=REV` is for following
everything at once, as the window does.

**One job at a time.** While a job runs or waits, starting another, connecting, disconnecting, going live, switching
demo mode, changing the rate, and making, opening or closing a project all give `409 busy`. Starting a job stops live
mode and the idle tone by itself. Several clients may call at once (the window is one): the app doesn't keep them
apart, so two scripts driving one analyzer need to agree between themselves. Jobs are remembered for as long as the
app runs; `state.job` is only the latest.

### A sweep's points while it runs

A stepped measurement hands on each point as it is measured, so a curve can be drawn while the job is still running
(the window does: the graph grows point by point). `progress.points` counts them and `progress.series` counts the
curves the job has begun: one for each measurement of a `/sequence` job or a sequence, each pass of a repeat, each value of a
nested sweep.

`GET /api/v1/jobs/{id}/points?after=N&series=S` → `{job, state, measurement, series, xUnit, count, after, points,
readings}`. `points` are those from index `after` on, each `{trace, x, L: {reading: value}, R: {...}}`: `x` in `xUnit`
(`Hz`, `dBV` at the generator, or `s`), `trace` naming the pass or curve where there are several (`"L→R"`, `"Load 2"`,
`"Common mode"`, a frequency of the Maximum output search), and only the inputs that were read. Pass the count and the
series you hold and you get only what is new; when the series has moved on, `after` comes back 0 and the points are
the new curve's from its start. `readings` names the keys: `thdn`, `thd`, `gain`, `level`, `xtalk`, `imd` in dB or
dBV, `phase` in degrees; the first key of a point is the measurement's own (THD+N for the sweeps, gain for a stepped
response).

```python
job, got, series = c.run("tvf"), [], None
while c.job(job["id"])["state"] == "running":
    r = c.job_points(job["id"], after=len(got), series=series)
    got, series = got[:r["after"]] + r["points"], r["series"]
    # ... draw got: [(p["x"], p["L"]["thdn"]) for p in got]
```

Which measurements have points: `tvf`, `tvl`, `fr` with `method` `Stepped`, `xtalk` tone by tone, both passes of `zout`
and `cmrr` (each pass's level: the answer needs both), `imd` against level or frequency, the `maxout` search (every
level tried) and `trend`. A measurement made from one recording (a log sweep, `imp`, a single reading) has none. They
are the quick readings the sweep takes as it goes: unweighted, in the 20 Hz to 20 kHz band, before the run's own
analysis. Keep the run's results, not these; after the job ends the last curve's points can still be read.

Typical times at 48 kHz: Level & distortion at 128k with crosstalk 9 s; Noise & hum with floors 3 s; a log sweep 3 s;
the stepped response at ISO third-octaves 26 s; the stepped frequency sweep with settling 52 s; the level sweep, 21
levels, 19 s.

## Test sequences

A sequence measures a kind of device whole: a list of steps run in order as one job. `GET /api/v1/recipes` lists them:
`kind` `builtin` (Analyzer baseline, a valve and a solid-state line stage, a valve and a solid-state power amplifier, a
valve and solid-state headphone amplifiers, `headphone-sbaf` "Headphone amplifier, 330 Ω and 33 Ω (SBAF)" (named "Headphone amplifier, SBAF set" before 0.9.2), a valve and a solid-state phono stage, each for moving magnet and for moving coil, a quick check, and four for a
DAC: `dac-aes17` "DAC: AES17", `dac-quick` "DAC: quick look", `dac-posting` "DAC: graphs for a review (SBAF)" ("DAC: posting set" before 0.9.2) and `dac-dsd` "DAC: DSD"), `user`
(your own, saved with the app for every project) and `planned` (shown, not to be run: none just now). Each has `id`, `name`, `about`, `needs`, `session` (`{dut}` when it is for cables only or
for a device), `device` (the kind of device it is written for: `line`, `amp`, `headphone`, `phono`, `dac` or `analyzer`;
a project whose `session.kind` names a sequence for a `dac` takes its rated output in volts, the full-scale output;
`null` for any other), `from` (the name of the sequence it was copied from, set by `POST /recipes/{id}/copy` and by
the export of a built-in one, and kept through a save or an import; `null` otherwise), `file` and `steps`, each step
with `title`, its measurement's name as the window heads it; a built-in one has `order` (its place in the list), one
of yours `made` and `changed`, a sequence that offers its level as a choice `levels`, `picks` and `levelText` (see
[Levels](#a-sequences-levels)), and one run once for each format of the DAC page's list `everyFormat` (below). The answer is `{recipes, folder, unreadable}`: `folder` is the sequence folder (below), and
`unreadable` lists the files in it that can't be read as sequences, `[{file, error}]`, each with why.

A step runs with the app's defaults for every run and analysis setting of its measurement, then its own `settings`. Since
0.57.0 nothing comes from the measurement's page. What describes the device, the hookup and the analyzer comes from the
project: `session`, `path`, `analyzer`, `limits`, and the settings that `GET /api/v1/schema` lists as `steps.projectOwn`:
`noise.mains` (most analyses read it), `fr.cal`, `fr.corr` and `fr.corrOn`, `gen.file` (chosen on this computer), and the
settings of the `dac` group for the DAC and its connection (`source`, `device`, `player`, `conversion`, `format`, `rate`, `bits`, `inputBits`,
`dsdRate`, `transport`, `dsdFile`, `formats` and `capture`). Every step that runs with a DAC, not only a DAC check, starts the
rest of the `dac` group (`level`, `dither`, `zero`, `profile`, `modDither`, `seed`, `threeTones`, `acquisitionS`, `settleS`, `checks`,
`bandEdge`, `notchQ`, `gateExcessNs`, `gateMarginDb`) from the defaults too, then sets its own `dac` settings. A setting of
`steps.projectOwn` that a step sets stays in force for the steps after it, so a DAC check that sets `dac.rate` sets it for
the sequence. The settings of kind `view` and `label` stay as they are.

What the pages hold does not affect how a step is set up. No other measurement's page is read. An automatic choice (the
window for an outside source read with `tvf.fit` `Window`) is made as if every page were at its defaults. The check before a
run, the run and `POST /recipes/check` use the same function.

While a sequence runs, the pages hold the settings of the steps, and `GET /settings` gives them. When the run ends, however
it ends, every setting but the limits is put back as it was when the run started (up to 0.65.0 the pages kept the settings of
the last steps). The settings are put back as one change, with the same effects as a change by hand: the
hookup's confirmation lapses if it does not cover the settings put back, and the analyzer is connected again if they have
another sample rate (a sequence for a DAC switches the analyzer to the DAC's `capture` rate). If it can't be connected at that rate, the state's
`error` and the log say so. If 384 kHz is no longer offered, it becomes 192 kHz, as in a project that is opened, and what
192 kHz can't read (a sweep's stop, for example) is lowered to fit; the log gives each setting. If no analyzer is connected
then, the project's file keeps the request for 384 kHz until one is. Any other value stays, for example a playback
device that was detached during the run, and the next run on its page is refused as for a project opened with it. The runs
stay on show as measured, or as you chose to show them during the run, and `changes` lists what differs. The limits and
`limits.on` stay as the steps set them.

#### Settings while a sequence runs

Since 0.66.0, from the moment that a run of a sequence is accepted until its ending has put the settings back, stops and rests
included, only the run itself writes anything. Every request that writes is refused with 409 `busy`, and is not carried out
later. The message depends on the request:

- a setting, a limit or anything else that a step reads (a preset, the parts list, a curve, a calibration): "A test sequence is running.
  Settings can be changed when it has ended."
- a run, continuous mode, a check or a characterisation: "A test sequence is running. Another run can start when it has ended."
- an export (a report, a graph, a recording, sweep tones, a DAC's test files, settings, runs, the project, the diagnostics):
  "A test sequence is running. You can export when it has ended."
- anything else, opening another run on a page among them: "A test sequence is running. This can be done when it has ended."

So when a waiting step continues, the presets, the parts list, the weighting curve, the calibrations, the limits, the DAC
check and every file it plays are as they were when the run was checked. An export asked for just before the run is refused
too if its file is not yet in place.
This applies to every `POST`, `PUT`, `PATCH` and `DELETE`, including any that a later version adds, except these:

- Stopping: `POST /jobs/{id}/cancel`, `/outputs/off`, `/live/stop`, `/hookup/revoke`, `/quit` and `/quit/answer`.
- The run's own prompts: `POST /jobs/{id}/continue` (with an answer or a choice), `/jobs/{id}/abort-step`, `/jobs/{id}/skip-rest` and
  `/hookup/confirm`.
- The labels: `session.name`, `model`, `serial`, `tubes`, `operator` and `notes` (`PATCH /settings` or `/project`), but not
  `session.device`, which the hookup is confirmed with; and a run's `PUT /runs/{id}/name`, `/note` and `/annotations`.
- What is shown: the settings of kind `view` in `PATCH /settings`, `analyzer.reconnect` among them, but not `path.genRef`, the frequency
  scales (`fscale`), which the analysis reads, or `analyzer.idle`, which is taken only as `Off` (switched on, the last step's tone would
  play on after the run); `POST /results/{m}/analysis` (as measured, analysed again or
  regraded: nothing of it is saved, and no step reads it); `PUT /view`, `/overlays/{m}` and `/references/{id}`, `PATCH /prefs`,
  `POST /alerts/clear`, `/window`, `/window/front`, `/dialog` and `/reveal`.
- What only returns data in its answer: `POST /recipes/check`, `/recipes/load-preset`, `/recipes/import` with `save: false`,
  `/runs/{id}/analyse` without `keep`, `/runs/import` with `list: true` and `/dac/signal`. Every `GET` is answered too.
- The self-test's own `POST /selftest` and `/selftest/reads`.

These requests work as at any other time. `PATCH /settings` and `PATCH /project` are refused whole if any of their settings is
held; `group` and `key` name the first one. A value that is
the same as the one in force is refused too, because it may be a step's and not the page's own. A script waits for the end with
`GET /api/v1/jobs/{id}/wait` and then sends the change.

The project's file has the settings from before the run at every save from the start of the run to its end. A project whose run
was cut off, because the app quit or crashed, opens with them. `GET /setup` gives them too while a sequence runs. If a
sequence fails as it is being started, the settings are as they were before it. If something else fails as a run ends, the
settings from before the run are still put back, the hookup's confirmation is withdrawn, no tone is played and `error` says
what failed. It also says so if the project's file could not be written.

If the settings can't be put back, the pages have the settings of the sequence's steps, and the project's file has those from
before the run.
The state then has `settingsNotBack`, `{why, text}`, null at any other time. Until the settings are back, every run, sequence, continuous
mode, check and characterisation, `POST /connect`, and every change of a setting or a limit, is refused (`analyzer.idle` `Off`
is taken). Listen in the window is refused too, and stops if it is playing. The refusal is 409 `settings_not_back`,
"The settings from before the sequence could not be put back: (why). Put the settings back, or close the project and open it
again." The labels can be changed,
and are saved. Stopping, `POST /disconnect`, closing the project and quitting work as at any time.
`POST /api/v1/settings/put-back` tries again and answers `{settings, changes, needs}`; 409 `settings_not_back` if it fails again, 409
`nothing_to_put_back` if they are in force. A project that is closed and opened again has the settings from before the run too.

#### Another page's setting that no longer fits

During the run, if a step changes
a project setting and another page's setting no longer fits it (for example, a sweep's stop is above what the DAC's rate
allows), that page's setting changes to one that fits. No level on that page is raised. If the start of a sweep on that page
is above its stop, the start is set below the stop. If the lowest level leaves no room for that, both are set to the lower of
the two.

A step is `{meas, name?, settings?, load?, ask?, askAfterPrevious?, usesPrevious?, note?, limit?, marginal?, onFail?, series?, switch?}`:
- `meas`: the measurement (any but `imp`); the same one may appear as often as wanted. Since 0.52.0 a step may instead
  be a timed rest, `{meas: "rest", name?, seconds?}` (see [the Test sequences page](#the-test-sequences-page-each-steps-status-its-tick-abort-this-step-and-a-timed-rest)).
- `settings`: `{group: {key: value}}` for the measurement's own group (and `path`, the wiring it needs, and `dac`, the DAC
  and the format it plays; any other group is refused, naming the step and the group). What only the project states
  (`steps.notInSteps` in `GET /api/v1/schema`) is refused, 400 `bad_recipe`: `dac.device`, the audio device, which is left out
  of anything shared; `dac.conversion`, which is set on the DAC page and applies to every step; `dac.formats`, which a run
  reads as it starts; and, since 0.57.0, `noise.mains`, `fr.cal`, `fr.corr` and `fr.corrOn`. A file in the sequence folder that states one of those four is still listed and opened. Its run is 409
  `step_unfit` where the project has another value. A choice may be written in any case, and a number among choices as text
  (`"audio device"`, `"8192"`): since 0.57.0 it is saved, and answered, as `GET /api/v1/schema` writes it. The settings are applied to the project before the step runs, as if set on its page, so
  the page shows what was measured. Where the step's `path` needs another hookup than the one in force (the outputs'
  or inputs' wiring, the channels, the attenuator after the outputs, the gain before the inputs), the run stops before
  the step, the outputs off (`prompt.step` `wiring`): the text says what changes and each check of the new hookup the
  old one didn't have ("Change the wiring for this step: the channels, from both to left. OUT L+ and OUT L- go to the
  device's balanced input (…). Then it reads: …"), with the step's own `ask` in the same stop, its words first. Its
  drawing is the bench as that Continue leaves it: a Noise & hum step whose input is shorted or terminated drawn so. The Continue is the
  person's word that it is wired so, as for a load: the Signal path is set and the confirmed hookup carried over to it
  (logged as such), and the hookup is withdrawn when the job ends, as after any stop. In a run at every level a step
  on other wiring than the first step's changes the bench, and every step names the wiring it runs on (see `every`,
  below). A value may be given relative to the
  project: `{"timesLoad": 2}` (twice the load named on the Project page), `{"ceiling": true}` (the project's ceiling),
  `{"rated": -3, "unit": "V", "else": 1}` (the rated output on the Project page, 3 dB down, or 1 V when it gives none,
  as it gives none for a rating in watts with no load named there, whatever load a step connects:
  a level of the rating's kind, played into the load connected when the step runs, so from a rating in watts a power,
  half of 50 W into 8 Ω being 25 W into 8 Ω and into 4 Ω alike, 14.1 V and 10 V, and from one in volts a voltage, the
  same into any load), `{"ratedDbv": 0, "else": 9.03}` (the rating itself in dBV: its own voltage, into the load the
  Project page names, whatever load is connected, as the reference the SNR is stated against; `rated` on that same
  setting, the one output level in dBV, gives it too), `{"timesRate": 0.48}` (that much of the sample rate: a response
  as wide as the rate allows), `{"fromGain": {"mv": 5, "else": -6}}` (the output for 5 mV in, from the gain a Level &
  distortion step before it measured), `{"inputMax": true, "dB": -0.5}` (the most the analyzer's inputs allow at the
  device's output, 40 V at the peak after any gain or divider before them (Signal path), into the load connected when
  the step runs, here 0.5 dB under it; with `"rated": 3` as well, the rated output on the Project page 3 dB up instead
  wherever that is lower, as `rated` works it out (twice a rating of 50 W is 100 W into 8 Ω or 4 Ω): the inputs' limit
  follows the load, here about 89 W into 8 Ω and 178 W into 4 Ω, while the rated cap is that power into any load, so
  with a rating of 50 W a sweep into 8 Ω tops out at about 89 W and one into 4 Ω at about 100 W; with no rating given
  there is nothing to cap it by, while a rating in watts with no load named on the Project page, which can't be worked
  out, refuses the step before anything plays with 409 `level_unmet`: the cap has no `else`, and is never dropped),
  `{"fromL1": -20}` (20 dB under a DAC's maximum input level, L1, in dBFS, on a setting in dBFS, `dac.level`: L1 from
  the project's last DAC check for the device and format the step plays, looked up as the step is set up, so a DAC
  check earlier in the run counts; 0 dBFS when none has found it, or found only a bound; in DSD 20 dB under 0 dB SA-CD;
  its dB from −140 to 0, the level it gives held at −140 dBFS at the least, as `dac.level` takes), or a level token,
  `{"level": "V"}` (see [Levels](#a-sequences-levels)). Each form is checked when the sequence is saved or checked, and
  refused with the step and setting named: its numbers are numbers (`timesLoad` and `timesRate` over 0, `fromGain`'s
  `mv` millivolts over 0, `inputMax`'s `dB` between −20 and 0 and its `rated` between −60 and +20 dB), it has only its own keys (`fromGain` an object with `mv` and an optional
  `else`; `ceiling` and `inputMax` are `true`), and it sits on a setting of its kind: `timesLoad` on one in ohms,
  `timesRate` in Hz, `ceiling` on a generator level in dBV (`maxout.top`), `fromGain` and `ratedDbv` on an output
  level in dBV (`noise.snrRef`), `rated` on an output level whose kind its `unit` is (`"W"` on one in watts, `"V"`, the
  default, on one in volts or in dBV, where it is given in dBV), `inputMax` on an output level in volts or watts
  (`tvl.toW`, `tvl.toV`, `thd.outW`, …: in watts it needs the load, and it is never more than the setting allows, 100 V
  or 1000 W). An `else` that is a plain number is in the setting's unit. Where `inputMax` comes to the analyzer's inputs'
  own limit (below its `rated` cap, or with none in force: no `rated`, or no rated output on the Project page) and a
  sweep reaches it (not stopped by its distortion stop or an overload, nor held lower by the ceiling, and its top step
  kept: one left out of the curve, its block not holding the tone, reached nothing), its run says what
  capped it, at the end of its `summary` and as a check: "sweep top 26.7 V (88.9 W): the analyzer's 40 V peak input; a
  divider in Signal path reaches further" ("a larger divider" where one is fitted; "level …" on a setting that isn't a
  sweep's top). The words are saved with the recording, so the run says them however often it is recalculated.
- `preset` and `base` are read and never written since 0.57.0.
  - `base` (`"page"` or `"defaults"`, any other value refused) is not used: every step starts from the app's defaults.
  - `preset` names a preset of the step's measurement. `POST` and `PUT /recipes`, `POST /recipes/import` and
    `POST /recipes/{id}/copy` save its values in the step's `settings`, under the ones the step gives, and leave the name
    out. The values are the preset's run and analysis settings that this version can take, so that the step is set up as it
    was with the preset named, without its limit and without what only the project states (`steps.notInSteps`). A preset that
    isn't there is 400 `bad_recipe`, with the `step`. `POST /recipes/check` does the same,
    and gives a missing preset as its `problem` (`field` `preset`). Its `older` says what saving changes: ask it before you save.
    Since 0.57.0, the answer to saving, copying or importing a sequence that names a preset also has `older`:
    `{changes, missing}`, as in the check's answer (`missing` empty: a preset that isn't there is refused).
  - A file in the sequence folder, written before 0.57.0, may still name one. `GET` then gives the step's `preset` as the
    file has it. Its run looks the preset up by name, as before. It applies the defaults, then the whole preset with its
    limit, then the step's own settings. The check before the run does the same, so a step that can't be set up, or whose preset isn't there,
    is 409 `step_unfit` before anything plays. An export of it holds the values, and its answer lists what differs (`changes`).
    `POST /recipes/import` with `save` false gives the name back, for the caller to deal with.
- A step that sets its own level (a setting of its measurement a level can be bound to: `outV`, `outW`, `level`, a
  sweep's `toW`, …, in any form) plays that level alone, flat, from the analyzer, unless it sets `tvf.nest`, `tvl.nest`,
  `fr.emph`, `tvf.emph` or `tvf.source` itself: their defaults are empty, `"None"` and `"The analyzer"`.
  Generator shaping other than
  `"None"` (`fr.emph`, `tvf.emph`) on a step whose level is set at the device's output (`drive` `"Output volts"` or
  `"Output watts"`) is refused before anything
  plays (409 `step_unfit`, naming the step and where the shaping comes from): the inverse RIAA curve plays up to about
  20 dB above that level at the top of the band. Not where the Project page says the device is a phono stage
  (`session.kind` names a sequence for one, built in or of one's own: its `device` `"phono"`), whose playback curve takes
  it off again. Where the level is the sequence's set at the generator (an input level, the step's own token), the same is refused where the Project page names a kind of device that isn't a
  phono stage, or names none and the sequence's own `device` isn't `"phono"` (a phono sequence's cartridge levels are
  stated at 1 kHz, as the curve has them): into anything else the top of the band plays 20 dB above the level's words
  (100 mV in, 45 W at 20 kHz from an amplifier rated 12 W). A level typed at the generator, not the sequence's, is the
  level at 1 kHz with the curve around it, and isn't refused.
- `load`: ohms. If it differs from the project's load the job waits (`prompt.step` `load`) with the outputs off ("Connect
  the 8 Ω load across each measured output, rated for the power this step reaches, in place of the 4 Ω one. Then
  Continue."; with none connected before it, without "in place of …"); the Continue is the person's word that it is
  connected, the project's `session.load` follows, and the hookup's confirmation moves to the new load where it still
  holds for the page as it stands at the stop; where it had lapsed meanwhile (the attenuator after the outputs changed
  while the job waited, say) or none was given, Continue confirms nothing, and a step after it that plays is refused
  for want of one. The load stays
  on for the steps after it, in the order the run takes them, until one connects another load or measures into none,
  with nothing asked again, so the stop asks for one rated for what all of them reach: "rated for the most power steps
  12 to 18 reach (step 17, Power at 1 % distortion into 4 Ω, drives the device to its limit)", the first of them that
  drives the device to its limits named (a maximum output search, or a level sweep to a distortion stop, the inputs'
  limit or the ceiling), and in a run at every level the rounds it stays on through ("rated for the most power this
  step reaches in rounds 1 and 2"); "the power this step reaches" where it is the only one, and "the most power this
  step reaches (it drives the device to its limit)" where that one is a clipping search. Where the run then changes
  its plan so that the load stays on for a step the stop didn't name (a step that was to take it off saved as couldn't
  run with nothing asked; the steps after the last round regrouped from the load actually on), and that step drives
  the device to its limit or reaches more power than the steps it named (a stepped frequency sweep's power the most of
  its level and its Nested sweep levels, `tvf.nest`, which it plays as well; or its power isn't known before it
  plays, its level set by the generator), the job waits again before that step (`prompt.step` `load`, `prompt.again` true,
  `prompt.load` the load on): "The 4 Ω load on now will also take step 6, Maximum output, which drives the device to its
  limit: make sure it is rated for that, then Continue.", or "… will also take step 13, Gain and distortion at rated
  power into 4 Ω, in round 4, at 10 W, more than the steps it was connected for: make sure it is rated for the most
  power steps 13, 14 and 19 to 21 reach, then Continue." Where the power of some of the steps it named wasn't known
  before they played (a level the generator sets), that reads "more than the steps it was connected for whose power was
  known before they played", and where none was, "at 0.2 W, where the power of the steps it was connected for wasn't
  known before they played". Nothing more is asked once the load has been asked for a step
  that drives the device to its limit. The load it
  goes in place of is the one actually on, by the job's own record of what it asked for, never the Project page's
  when they differ: after Output impedance, its second load ("… in place of the 2 Ω one."), and where that second
  load is the value this step wants, the stop is still made ("… The load must be rated for the most power steps 12 to 18
  reach (…). Connect the 4 Ω load across each measured output: the 4 Ω one put on for Output impedance can stay if it
  is rated for that. …"), as Output impedance asks for its second load to be rated for its own lower power only.
  Loads are said as the rest of the app says them: "10 kΩ", never "10000 Ω".
- A step's stop that leaves the bench changed when the step ends (Output impedance's second load, the series resistors
  of the input's impedance, the inputs rewired for common-mode rejection) is put back before the next step that runs,
  wherever it runs: in the same run, the same round, the steps after the last round, or the next round. The job waits
  first (`prompt.step` `restore`, `prompt.restore` `load`, `series`, `cmrr` or, after a cross-correlated Noise & hum
  step, `splitter`; for a load `prompt.load`, the one put
  back), naming the loads: "Put the 8 Ω load back on each measured output in place of the 2 Ω load, as the hookup has
  it, then Continue." (with no first load, "Take the 2 Ω load off each measured output, as the hookup has it, then
  Continue."). So a level worked out for the first load never plays into the second (1 W into 8 Ω is 2.83 V: 4 W into
  2 Ω). A step that connects a load of its own, or measures into none, gets no put-back of a load: its own stop names
  the load actually on as the one it replaces, and the log says why the put-back wasn't asked. The check before
  anything plays works each step out at the load it will run into: its own, else the first one, put back. A step
  that can't run waits for the next that can, as in a round after the first (below); a run that ends with none after
  it says so in the log.
- `askAfterPrevious`: `true` marks the step's `ask` as undoing what the sequence's step before it changed on the bench
  ("Connect the analyzer's outputs to the amplifier's inputs again." after "Short the amplifier's inputs."). The ask is
  then shown right after that step, whenever it runs, and nowhere else: by the step itself when it is taken up next (in
  a single run always, as before); in a run at every level where another step comes next (this one runs after the last
  round while the step before runs once in the first, or the step before is placed after the last round), first thing
  before that step (the job waits, `prompt.step` `prompt`, `prompt.undoes` the step whose change it puts back, from 0),
  so nothing runs on the bench as the step before left it, and the log says so ("Step 2's instruction (“…”) is shown
  before step 3, …"); a step handed on to a later round takes the ask with it. The step itself, where the step before
  didn't run just before it (the rounds after the first, or after the last round), runs without it (with its `note`,
  if it has one), and the log says so ("… wasn't shown: …"). The same step taken up again (the next round's) leaves
  the bench as it asks: nothing is put back between. A run that ends right after the step before, with nothing after
  it to put back, says so in the log. Refused (400 `bad_recipe`,
  `field` `askAfterPrevious`) on the first step, on a step without an `ask`, and
  as anything but `true` or `false`; `false` keeps nothing. The built-in amplifier, line and headphone sequences mark their
  step 2, the phono sequences their step 3.
- `usesPrevious` (since 0.52.0): `true` says the step takes a value from the result of the step before it (not a timed
  rest) by other means than a setting can say: turned off, skipped and run again with that step (see [The Test sequences
  page](#the-test-sequences-page-each-steps-status-its-tick-abort-this-step-and-a-timed-rest)). Refused (400
  `bad_recipe`, `field` `usesPrevious`) as anything but `true` or `false`, and with no step before it. The built-in line
  stage and headphone sequences mark their input overload step.
- `switch`: the name of one of the sequence's levels that is a switch (see [Levels](#a-sequences-levels)): the step runs only
  while that level's pick is an entry that is on, and otherwise in no round (it stays in the sequence's steps, read back
  with `off: true`, as in the job's `recipe.steps`, and its saved sequence run lists it `not run` with `off: true`). Anything else is refused (400
  `bad_recipe`, `field` `switch`). DAC: AES17's hour of gain stability is one, its level `stability`, `skip` unless
  `hour` is chosen.
- `series`: `"first"` or `"last"`: where a step that doesn't follow the level runs once in a run at every level (see
  below), in the first round or after the last one, in place of the app's own rule; a step that follows the level runs
  in every round whatever it says. Left out: the app places it. Anything else is refused (400 `bad_recipe`, `field`
  `series`).
- `noteRequired`: `true` makes the step's `note` a reading that must be typed before Continue is taken (`prompt.needs`
  `answer`); left out (the default) the note may be left empty. `true` on a step without a note is refused (400
  `bad_recipe`, `field` `noteRequired`).
- `bench`: how the step's `ask` changes the bench, for its prompt to draw: `"swap"` (the leads at the analyzer's inputs
  crossed, left for right) or `"swapBack"` (put back as the hookup has them). Its prompt's steps are then made from the
  drawing's own pins, in the order they are done (every lead unplugged, the caps taken off where a lead goes on, each
  lead connected, a return said as such, the caps fitted where a lead came off, the caps that stay), and the ask's
  words come first, above them, in their order (`caution`). A cable swap is a step of its own: `bench` on a step that
  also sets the wiring (`settings.path`) or a load is refused (400 `bad_recipe`, `field` `bench`, "a cable swap is a step
  of its own: put the wiring or load change in the step before it"). Anything else, or one on a step without an `ask`, is refused (400 `bad_recipe`, `field`
  `bench`). The built-in DAC AES17 sequence marks its cable swap and the swap back. The sequence editor offers it under the
  instruction, and clearing the instruction clears it. An ask before a Noise & hum step whose input is shorted or
  terminated draws that reading's wiring, and one that undoes such a step draws the hookup again.
- `ask`: a line shown before the step (the job waits): for a change at the bench only (a cable swap, shorting plugs,
  a load, a control turned). Written on several lines (`\n` between them), each line is a step of the prompt, one thing
  to do, in order; a first line ending in a colon is the prompt's head. The API's and the log's `text` is the lines joined. What the person must know or set before the run begins (a warm-up, the volume, the tone
  controls) is the sequence's own `before` instead (below), never a stop once the run has begun. In a run at every level the sequence's first step's `ask` is its
  setup (connect the stage as it will be used, let it warm up): it is shown the first time that step runs, in the
  first round, and not again (the log says so in each round after: "Step 1, …: its instruction (“…”) is the sequence's
  setup, shown in the first round only."). Where the first step isn't the first the series runs (it runs after the last
  round), the setup is shown before the step that is, in the first round (`prompt.setup` true, `prompt.recipeStep` that
  step), the log saying so ("Step 1's instruction (“…”) is the sequence's setup: it is shown before step 2, …, the first
  step the series runs, and step 1 runs later without it."), and the first step runs later without it. Not a setup:
  a first step's `ask` that the second step's undoes (`askAfterPrevious`): it changes the bench for the first step
  ("Take the right channel's input lead off."), so it is asked in every round the first step runs, and the undo right
  after. `note`: something for the person to type, sent as `answer`
  with the Continue and saved on the step's run as `answers {note: answer}` (`prompt.note` says what is asked for).
  The answers gather as the sequence goes: each step's run, its row in the job's `results` and the sequence run carry
  every answer typed so far in that run (a run at every level starts each round with none), so a reading noted at
  the first step (the mains volts, say) is saved with every step measured after it.
  `name`, `ask` and `note` are text (anything else is refused); a `name` over 80 characters is cut at a word.
  A placeholder (`{level}`) in `name` or `ask` names one of the sequence's levels, and `note` takes none (it is the name
  the reading is saved under, never filled in): either is refused otherwise, as the sequence's `about` and `needs` are.
- `limit`: a number in the measurement's unit to grade the step against (it becomes the project's limit for that
  measurement, and turns `limits.on` true). A noise step's own limit is a level in dBV, and the step grades the level
  (`noise.grade` `Level`, the default), unless its settings set `noise.grade` to the S/N, when it
  is an S/N floor in dB. Left out: the project's limit as it is, while the project's limits are shown (`limits.on` true
  when the run started, and still true when the step runs); with them off the step has no verdict, and so never fails
  (an `onFail: stop` doesn't stop there) (`graded` stays `true`, and its job row and saved step
  carry `limitsOff: true`; its run is saved with `limits.on` false in its settings, so the runs list gives it
  `limitsOn: false`), even after an earlier step's own limit turned them on (a noise step's only where the limit was set while the Noise & hum page graded as the step does, the S/N or the level: by hand, or by a step's own limit or preset, in this run or an earlier one. The project saves what its limit was set as, across runs and whatever grade the page has been switched to since, by hand or by a step (Undo and Redo restore this with the limit, and it stays with the settings that remain in force when a project is closed. A new project does not take it over. Its noise limit is the default, which is a level, or the template's limit); a limit it holds no record of (a project from an earlier version) counts as set as the page grades when the settings are next changed or a sequence next runs. The project's limit is otherwise the other quantity, a level in dBV or an S/N floor in dB, and the step has no limit: no verdict, `graded` stays `true`); `false`: not graded. `marginal`: `false` grades the step pass
  or fail only, never marginal (a production test's verdict); left out (or `true`), a pass close to its limit reads
  marginal as anywhere else. Anything but `true`, `false` or nothing is refused. The step's run record and its entry in
  `GET /api/v1/runs` carry `recipe.marginal: false`, its verdict `marginal: false` and `marginalOff: true` (and each
  rule's `state` `pass` where it would have read `marginal`, its `marginal` per channel false), wherever it is graded
  again (the page, a re-analysis) too. `onFail`: `continue` (default) or `stop` (at a step that fails a limit in force:
  one taking the project's limit while limits are off never stops the run; and at a step that was to be graded but
  couldn't be, because the analyzer's input clipped or no signal was found: its run has no verdict, the round stops
  there, and the job's note says why).

- `POST /api/v1/recipes/{id}/run` `{show?, levels?, every?, only?, plan?}`: 202 and a job of `kind` `recipe`, with `recipe {id, name, run,
  note, steps}` (and, for a sequence with levels, `levels`: the levels it runs at, in words). `levels` chooses them:
  `{"level": "2v"}`, a choice's id or a number in the level's own unit (400 `bad_level` for a level or choice it
  doesn't have; 400 `bad_request` when `levels` isn't an object); a level not given runs at the one the project saves for the sequence (below), else at its default.
  `plan` is `recipe.plan` from `GET /hookup?recipe=<id>`, read before the run with the same options. If the sequence, a preset
  it names, a setting or a tick has changed since that description was read, in a way that affects the run, the run is
  refused, 409 `plan_changed`. Nothing plays, and the hookup's confirmation ends. Without `plan` nothing is compared.
  `every` (a level's name, or `true` for the sequence's first level; 400 `bad_level` on a sequence with no levels, or when
  the level named, or the first, offers one entry, as the file check refuses it) runs the
  sequence at each entry of that level in turn, as one job, from the lowest level to the highest as the project works
  them out (the level at the device's output, into the load the level's first step runs into, so a power and a level
  from the rating are compared as they play; the generator's level for a level of the device's input), entries that
  come to the same level in the order the sequence lists them, so no clean round follows a round at rated power (1 W,
  a third of a rating of 5 W into 4 Ω, 2.83 V, then rated power). Where the steps that play the level run into more
  than one load, a power keeps its power into each and a voltage its voltage, so entries that mix the two can rise in
  another order at each load (2.83 V is 1 W into 8 Ω but 2 W into 4 Ω): the rounds then run by the most power each
  puts into any of those loads (where two come to the same, by their power into all of them together), so the round
  that works the device hardest runs last (a rating of 1.5 W into 8 Ω with steps into 8 Ω and 4 Ω: a third of rated
  power, 1 W, rated power, then 2.83 V), though at one load a round can then play less than the round before (2.83 V
  plays 1 W into 8 Ω after the rated round's 1.5 W). Where one order rises at every load, it is that order. Each go is
  a **round**
  (a pick sent in `levels` for that level is checked as any pick is, 400 `bad_level` when the level doesn't offer it,
  then gives way to every entry; the app log's line for the run says so when it isn't the pick saved for the sequence, or
  its default). Left out, `every` is as the project saves it for the sequence (the card's tick, below), else as the
  sequence's file asks. The job carries `series {level, index, of, entries, skipped, once, referred}`, its
  `recipe` is the round now running (`run` its sequence run's id, `levels` its words), and each round is saved as a sequence
  run of its own (`series {level, index, of, skipped?}` on the record), so the records read "at 1 W", "at a third of rated power"
  and so on. The field names say `pass` and `series.index` where the words say round.
  How the rounds are made up:
  - An entry whose every step plays what an entry before it plays, on this project (to within 0.03 dB: "2.83 V" is
    "1 W" into 8 Ω), is left out: `series.skipped` lists them, `[{entry, same}]` (its words, and the entry it comes to),
    `series.of` and `entries` count only the rounds that run, and the job's `recipe.note` says so ("2.83 V was left out:
    on this project it comes to the same level as 1 W.").
  - A step follows the level only where what it plays or records comes out different in some round: its settings of
    the `analysis` and `view` kinds ([schema](#settings)) don't count. One whose rounds differ only in those (a noise
    step's `snrRef` against the round's level, or against the output the round's gain gives for it: a reference
    applied to the same recording) is **recorded once**, where a step that runs once runs (below), and every other
    round saves a run of that same recording analysed with its own round's settings, worked out as its own setup
    would work them out (a level in watts into the step's own load, the one it names, else the one it was recorded
    into, never the one the round connected last), and graded as the step is (one marked `marginal: false` pass or
    fail only, its record's `recipe.marginal` false): nothing is asked and nothing plays for it, so the inputs are shorted once a series and
    connected again once (the built-in line, headphone and phono sequences' noise steps). Such a run is in its round's
    place, or, where the recording is made after the last round, right after it, and is that round's: its row in the
    job's `results` and its sequence run step carry `referred {round, run}` (the round that recorded it, from 0, and the
    recording's run id), its record `recipe.referred` the same, and it says so, as a check ("The noise recorded in
    round 1 (run r0003), referred to this round's level: the same recording, read with this round's settings.") and at
    the end of its `summary` ("· recorded in round 1"), however often it is recalculated; the page's analysis
    settings follow it, as a step's settings would. A round that stops before it hands the recording on to the next
    round, as below; the referred runs each have their own verdict, so one that fails with `onFail` `stop` stops its own
    round only. A round's run of a recording made after the last round counts among that round's steps: a round none of
    whose own steps could run (saved `failed`) is `done` once it has it, and its note, the series' note and the count of
    its steps say so ("1 of 2 steps couldn't run: …"). A recording taken out of the project (to the trash) before a
    round refers it leaves that round's run of it couldn't run, saying so ("the recording made in round 1 (r0002) is no
    longer in the project, so there is nothing to refer to this round's level."), and the series goes on.
  - A step whose settings come out the same in every round doesn't follow the level and runs **once per series** (where
    a Maximum output search starts, its `startLevel`, doesn't count: it finds the same maximum from any start): in the
    first round, in the sequence's order; or once after the last round, as part of the last round's run, where it
    changes the bench (it measures into another load than the one the sequence's first step runs into, its own or else
    the Project page's, or on wiring whose hookup is another than that step's, or it stops to swap a load or rewire:
    Output impedance, CMRR), so each swap or rewiring is made once, or where it drives the device to its limits, so no clean round follows a clipping run: a Maximum output
    search, and a level sweep (`tvl`, or `imd` with `mode` `Sweep`) that runs to a distortion stop (`stopAt`), or to the
    inputs' limit or the ceiling (its top an `inputMax` or a `ceiling` value, or a level at the generator at the
    project's ceiling), each step's settings taken as it will find the page. After the last round those run on the load
    it left connected first, then each other load's, in the order the sequence first comes to it, in the sequence's order
    within a load (a sequence that clips into 330 Ω and into 33 Ω, its rounds ending on 33 Ω: the 33 Ω search, then the
    330 Ω one, one swap). No step moves across one among them with an `ask` of its own (not `askAfterPrevious`): what
    it asks holds for the steps the sequence puts after it ("Turn the volume down"), so it keeps its place, and the steps
    after it, up to the next such step, are grouped from its own load; a load may then be connected again after it (a
    sequence on two loads with a clipping search and an input overload search with the volume turned down on each runs
    them in the sequence's order, never one load's clipping search after the other's volume was turned down). But one
    of them with an `ask` of its own, not marked `askAfterPrevious`, that comes right after a step with an `ask` run once in the first round stays there, right after it: its ask may put back what that
    step changed ("Connect the outputs again." after "Short the inputs."), and the rounds must not run without it; the
    app log's line for the start of the run names it. A step's own `series` (above) places it instead. With one round
    left (every entry came to the same level) the sequence's order stands, but for a step whose `series` is `"last"`. The
    other steps run in every round, in order. The job's `series.once` says it step by step, in the sequence's order: `null` for a step that
    has a run in every round (it follows the level, or it is recorded once and referred to each round's level), else
    `{round, after}`, the round it runs once in and whether that is after the last round; `series.referred` likewise
    `{round, after}` for a step recorded once and referred to each round's level (where it is recorded), else `null`.
    In the rounds where a step doesn't run, its sequence run step reads `once`, with `round` the
    index of the round that ran it (or saved it as couldn't run); where no round did, `not run`; a step run once after
    the last round carries `after: true` in every round's run.
  - A round that stops at a failed step (`onFail` `stop`) before a step it was to run once hands that step on to the
    next round, in the sequence's order (the stopped round's run reads `not run` for it); with no round after it, it
    isn't run. The check made before the run is made again for the order the run then takes (the steps the stopped
    round skipped left out, as they connect no load and set no wiring): where the step would then run differently
    from what that check worked out, it is saved as couldn't run in that
    round, saying why ("round 1 stopped before it, and in round 2 it no longer fits as the check before the run worked
    it out: …"), with nothing asked or played, and the app log says so. A step run once after the last round still
    runs there when any round got to its place in the sequence (did not stop at a step before it), and the last round's note says so. A step that doesn't follow the level and fails
    with `onFail` `stop` would fail in every round: every round stops there, and the steps after it run in none.
  - Each step names the load it measures into (the one an earlier step of the sequence connected, or the Project
    page's), so a round that finds another load on the bench asks for it first. With no load on the Project page, a
    step before any step of the sequence connects one measures into none: a round that finds the load a later step
    connected still on asks for it to be taken off first (`prompt.step` `restore`, `prompt.load` 0: "Take the 8 Ω load
    off each measured output, as the hookup has it, then Continue."), the project's `session.load` goes back to none
    and the hookup's confirmation moves with it, as for a load connected: only one that still holds at the stop. Where a step sets the wiring it needs (`path`), each step names the
    wiring it runs on too (the settings of `path` any step sets: its own, else as the steps before it in the sequence
    leave them, else the Project page's), so a round that finds other wiring stops for it to be changed first
    (`prompt.step` `wiring`). A step that follows the level and
    changes the bench (an Output impedance step that follows it) runs in every round, and the step after it, in its
    round or the next (the first that can run), asks first for the bench back as the hookup has it (its `prompt.step` is
    `restore`), naming the loads: "Put the 8 Ω load back on each measured output in place of the 4 Ω load, as the hookup
    has it, then Continue." (with no first load, "Take the 8 Ω load off each measured output, as the hookup has it, then
    Continue."), as after any step that leaves the bench changed (see the step's `load`, above). The steps run once
    after the last round start on the load actually on as the rounds end: where steps of the last round couldn't run
    and left another load on than the plan expected, that load's steps come first, then the others as planned, so no
    load is connected twice (the app log says so), among those before the first step with an `ask` of its own only, as
    above; where the check made before the run would refuse that order (a step
    that leaves a setting to the page would find it as a round left it, not as the step planned before it), they run as
    planned, and the log says why.
  - No bench change for nothing: in a round after the first, before anything is asked for a step (a bench to put back,
    an `askAfterPrevious` ask owed by the step before, a load to connect or take off, its own `ask` or `note`), the step
    is worked out as its setup will set it, with the gain measured so far: the latest the job read into the same load at
    the frequency the step's own probe reads it (within a twelfth of an octave), the channel with more, as that probe
    will read it; a probe's reading counts whether or not the level it was read for could be reached, a Level &
    distortion run whose input clipped reads none of its own (a clipped tone reads less than the device gave: only a
    lower bound, which would work a level out louder than meant), and a gain read
    into another load, or at another frequency (20 Hz through coupling capacitors), never stands in for it: with none
    read there, nothing is worked out and the step asks as ever. One that can't run (its settings don't fit; a level
    above the ceiling, at the generator or at the device's output as that gain reaches it, a sweep by its first step, a
    Square & triangle wave set in output volts by the peak to peak it takes at the device; past the inputs' limit) is
    saved as couldn't run, its reason saying so ("12 V RMS (+21.58 dBV) takes +2.70 dBV at the device, as the gain
    measured so far reads +18.88 dB: above the +0.0 dBV ceiling. Nothing was asked for it, and nothing played."), and
    nothing is asked for it. An owed ask waits for the next step that can run (the log saying "… is shown before step 5,
    …: it undoes what step 3 changed on the bench, and step 4 couldn't run."), and so does a bench to put back; a round
    none of whose remaining steps can run ends without asking anything. A step with nothing to ask is tried as ever. A
    step whose one question is its `note` (nothing for the bench), with its level set at the device's output, asks it
    once it has found that level (its probe, and the level set), before it records anything: the job waits there with
    the outputs off, and the step then plays at the level found. So a step the device can't take to its level (a gain
    that sags as the level rises, past what the ceiling allows) asks nothing; its reason says so ("… Nothing louder was
    played. Nothing was asked for it.").
  A round (or a single run) that stops at a failed step (`onFail` `stop`) is saved `stopped`. A step that can't run (a
  level the ceiling doesn't allow, a target out of reach, a setting that doesn't fit) is saved as such, its sequence run
  step `failed` with the reason as `why`, and the rest of the run goes on, in a single run as in a round: the run ends
  `done` with a `note` counting them ("1 of 9 steps couldn't run: Step 4, *the step's name*: *why*", each step named
  once), and `failed` when not one of its steps could run (`error` saying the same). A generator level within 0.1 dB
  above the ceiling plays at the ceiling (a unity-gain stage reading a hair under 0 dB, asked for 1 V out; a step's
  level at the device's input, 1.005 V, set to 1 V), and is refused only further above it. A step's level held so is
  saved as played: the run's settings carry the level at the ceiling, and the run has a check saying so, "The level was
  held to the 0 dBV ceiling (asked 1.005 V, played 1 V): …", so a gain read from it is never taken for one at the
  level asked. In a series the job ends `done`, or `failed` when not one round could run; once some
  round had a step that couldn't run, the job's `recipe.note` is the series' own note, counting those rounds as the
  Test sequences card counts them and giving each one's reasons: first those that went on past steps that couldn't run ("1 of
  3 rounds went on past steps that couldn't run: Round 2 of 3, at 20 W: 1 of 2 steps couldn't run: …"), then those
  where not one step could ("1 of 3 rounds couldn't run through: Round 3 of 3, at 40 W: 2 of 2 steps couldn't run:
  …"; for a series that failed, `error` says the same), while each round's own note stays on its saved run. The hookup lapsing
  mid-run (the wiring, what's connected, the load or its rating changed) ends the job `failed`: nothing more may play. Withdrawing it
  (`POST /hookup/revoke`) disarms the outputs and stops the job at once, saved `cancelled` with `cancelReason` "the
  hookup was withdrawn" (the sequence run's note says so); a series tries no further round.
  An entry that can't be worked out from the project is refused before anything plays, as a level asked for is.
  The "Your own" entry of a sequence's levels is not among the rounds. A level that is a switch is never stepped through (400 `bad_level`).
  A sequence with `everyFormat` (`true`, `"PCM"` or `"DSD"`, in its file) runs instead once for each format of the DAC
  page's list (`dac.formats`, as `GET /api/v1/settings` has it; `"PCM"` and `"DSD"` take only the entries of that kind),
  in the list's order, as a run at every level does: every step of a round plays its format (`dac.format` with
  `dac.rate` and `dac.bits`, or `dac.dsdRate`, in place of any the step sets), each round is saved as a sequence run of its
  own with `format` (its words, "PCM 44.1 kHz 16-bit") and `series.level` `"dac.formats"`, and the job's `series.entries`
  are the formats' words. Each round needs its own DAC check (409 `dac_not_checked`, before anything plays): one saved
  in the project for the device at that format, or a `dac` step earlier in the run at that same device and format, so
  a check in one round never stands for another's. A list with both PCM and DSD entries needs the DAC hookup of one
  family confirmed; the DAC is first opened in the format of the first round that hookup covers, and the run stops
  for the other family's before its first round, nothing opened in that family before (see [Several loads, and
  asking first](#several-loads-and-asking-first)). With the list empty, or none of the kind, it runs once as the DAC
  page stands. It goes
  beside `every`, never with it: a file with both is refused (400 `bad_recipe`, `field` `everyFormat`), and a run of
  such a sequence sent `every` (or with the card's tick on) while the list holds formats is refused with 400 `bad_level`.
  A sequence can ask for this itself: `every` in its file, a level's name
  (the sequence editor's and the card's "Run at all 3 levels in “<the level's name>”"; `true` isn't taken in a file); a run that leaves `every` out then goes through that level's entries,
  `every: false` runs once at the pick, and the card starts with its tick on.
  The job's `results` have one row per step run, every round's: `{step, name, measurement, runId, summary, verdict,
  load, answers, graded, limitsOff?, cancelled?, referred?}` (`graded`: false for a step the sequence doesn't grade, `limit: false`;
  `limitsOff`: true for a step that left its limit to the project while `limits.on` was false as the run started, or
  had been turned off before the step ran, so wasn't graded; `cancelled`:
  true for a sweep a cancel cut short, saved as far as it got with no verdict; `referred`: a round's run of a recording
  made in another round, above), and in a run at every
  level `pass` (the round's index, as `series.index` counts) and `level` (its entry, in words) too, so the rows of the
  round now running are the ones whose `pass` is `series.index` (a run referred to an earlier round after the last
  round's recording carries that round's). `recipe.note` says how the run ended when it didn't end
  at its last step, or what couldn't run (as above for a series), and `series {level, index, of, entries, skipped, once, referred}` says
  which round is running (or ran last), at which entry of which level. While a step runs, the job's `progress` carries
  `recipe {name, stepName, round, rounds, level}` beside its `index` and `of` (the step's place in the sequence):
  `round` (from 0), `rounds` and `level` (the entry, in words) are null outside a series, so a progress line can read
  "Line stage, round 2 of 3 at 0.3 V · step 2 of 9 · Frequency response". It needs the hookup confirmed if any step plays, a sequence for cables only refuses
  when the Project page names a device (and the other way round) with 409 `wrong_bench`, and every step of every round
  is worked out against the project before anything is asked at the bench, in the order the run takes them, each as it will be set up (its load
  connected, a load it changes taking its power rating from the parts list, or, for the load the Project page named
  with its rating when the run began, that rating (the smaller where both give one; a rating the page gave a load as a
  step took it off counts too, never loosening the others), the app's
  defaults first, then its settings): a value the project doesn't give is
  refused with 409 `level_unmet` (a level that needs the load or the rated output, `timesLoad` or watts with no load
  named, and with nothing connected there is no load whatever load was named for a device before; `rated` or
  `ratedDbv` without `else` and no rated output, which a rating in watts with no load named on the Project page is
  for every step, whatever load the step connects; `fromGain` without `else` and no Level & distortion step before it; with one before it whose input clipped, the
  step's run in the job is saved as couldn't run, saying its gain isn't known),
  and a setting that doesn't fit as worked out with 409 `step_unfit` (a value out of its setting's range, an input
  level above the ceiling by more than 0.1 dB, a level set at the output past the inputs' 40 V or the load's rating, watts or volts the
  attenuator after the outputs can't give, each of a stepped frequency sweep's Nested sweep levels (`tvf.nest`, which
  it plays before its own) held to the same as its own level and said with where they come from ("Nested sweep
  levels, as its preset “T” sets them, 12 W: 12 W into 8 Ω is more than the 5 W the 8 Ω load is rated for …"),
  output impedance's loads, its second load taking more than the parts list
  rates a load of its ohms for (its second pass plays the level the first set: a level set at the output puts V² ÷ R2
  into it, twice the power into half the load; whatever the first pass runs into, a first pass with no load included,
  where a level in volts is that voltage across the second load; into a larger second load that is the least it takes,
  the output's own impedance raising the voltage, up to R2 ÷ R1 times, which isn't known before the run: the second
  pass stops at the load's rating as it plays, see Output impedance), the generator shaped (`fr.emph`, `tvf.emph`) on a
  level set at the device's output but for a phono stage, or on the sequence's level at the generator where the device
  isn't one (above), a preset named in an older file that isn't there, or a level token
  whose setting does nothing with the step set up so, the drive in force being another), each naming the step once ("Step 4, *the
  step's name*: *why*"; for a run at every level, the entry and the round too: "(the entry '1 V' of a run at every
  level, round 2 of 2)", or for a step the series runs once, where: "(a step run once in a run at every level, after
  the rounds)", "(… in round 1 of 3)"; "recorded once" for one recorded once and referred to each round) and carrying it as
  `step` (from 0). At run time each step's level tokens are checked again, before
  anything is asked for the step and once its settings are set: one with no effect there is saved as couldn't run with the reason ("… has no effect with the step's other
  settings, so the step would play a different level: …"), and never plays another level than its own. At those same two moments, each step is worked out again as the check before the run
  worked it out (the project as it stands now, and for an older file the preset it names), and where what it would play differs from what the check worked out for it (the load it plays
  into, the drive, a level, a sweep's levels or its stop, the generator's shaping, the tones' source, Nested sweep
  levels, Output impedance's side or second load) it is saved as couldn't run, nothing asked for it or played, its
  reason saying what changed and where: "… the preset “Flat” for
  Frequency response was changed while the sequence ran.", "no preset “Flat” for Frequency response: it was taken
  out while the sequence ran." (since 0.66.0 only by another program that writes the preset file), or the step that was to connect the
  load and couldn't run. Both checks, the level tokens'
  and this, are made once more as the run copies the page for the measurement, after every stop asked for the step (in
  a round after the first, a step whose note is all it asks, at a level the generator sets, asks it once it is set up), and
  neither the window nor the API can change the page in between. A setting worked out from the gain that an earlier step
  measures (`fromGain`) is not compared, because the check before the run can't know it.
  The check is made again, from the project and the presets as it found them, where the run takes the steps in
  another order (the steps after the last round regrouped, a step moved into the next round, a round stopped at a
  failed step).
  What can only be known once something plays (a level set at the output that the measured gain puts above the
  ceiling) is found at the step itself, which is then saved as couldn't run, as above (in a round after the first, a
  step with something to ask is worked out with the gain measured so far before it is asked, and a step's note waits
  for its level: above). A sequence that
  stopped to ask anything ends with the hookup withdrawn.
- The job's `recipe.steps` are `[{name, meas, load}]`: `load` is the load in ohms the step asks to have connected, as
  the sequence gives it, or `null` where it gives none (the step then measures into whatever is connected). In a run at
  every level each step names the load it measures into, as above, so every round starts on the load the job started
  with: where a step of the round before changed it, the job waits there for the swap (or, with no load on the Project
  page, for the load to be taken off). The load a step did run into
  is its `results` row's `load` and its sequence run step's `load` (ohms; `null` with no load named).
- `PUT /api/v1/recipes/{id}/levels` `{levels, every?}` saves in the open project the levels a sequence is to run at, as its card
  on the Test sequences page does when a level is chosen there: `{"level": "0.5v"}`, a choice's id or a number in the level's
  own unit. A level not given is back at its default, so `{}` forgets them all. Only what differs from the default is
  saved, in the project file under the sequence's id, so each project remembers its own and the card shows it again
  when the project is opened again. `every` is the card's tick "Run at every level in turn": a level's name, `true`
  (the sequence's first level) or `false`/`null` (once, at the pick); it is saved the same way, per sequence, until it is
  changed again (only where it differs from what the sequence's file asks), and a run that leaves `every` out runs as
  saved. With `every` sent, `levels` may be left out: the levels saved stay as they are. It answers `{id, levels, picks,
  levelText, every, worked, series}`: `levels` what is saved, `picks` every level's pick, `levelText` their words, `every` the level the
  sequence runs through in turn as things stand (saved, or as its file asks), `null` for once, and `worked` what each entry
  worked out from the project (from the rated output, or the same as another level) comes to as the project stands,
  `{level: {entry id: words}}`: "3.33 W" (a rating in watts in watts, one in volts in volts), or "needs the load",
  "needs the rated output" (the card shows "a third of rated power (3.33 W)"); where the level's steps run into a load
  other than the one the rating is into (a step of the sequence connects another, or the Project page now names another
  while the rating stays into the one named with it), beside it the other unit into each load they run into: "16.7 W
  (8.16 V into 4 Ω)", "16.7 W (11.5 V into 8 Ω, 8.16 V into 4 Ω)" (the card's pulldown shows "A third of the rated
  power (Project page: 16.7 W)", and under it, for the entry chosen, "16.7 W (8.16 V into 4 Ω) on this project"). With
  no rating given, or one in watts with no load named on the Project page (no load a step connects stands in for it),
  an entry from it that falls back to its `else` says the else in its own unit, and beside it, where its steps run
  into another load, the other unit as it plays there: "1 V (250 mW into 4 Ω)"; one without an `else` says "needs the
  load" (watts with no load named) or "needs the rated output", and the run is refused. An entry held the same
  as another level says what it keeps, in that level's own unit, and beside it the other kind into the load its own
  steps run into (the load a step of the sequence connected for them, else the Project page's): "1 mW (0.182 V)",
  "0.574 V (10 mW)" (the card shows "Same power as 330 Ω — 1 mW (0.182 V)"), or into each where they run into more
  than one, "16.7 W (11.5 V into 8 Ω, 8.16 V into 4 Ω)" (the card's pulldown shows "Same power as 8 Ω — 16.7 W" and the
  rest under it; with the card's tick on, one held the same as the level the run steps through shows its rule alone,
  "Same power as 8 Ω", in the pulldown and the steps' names, what it comes to changing every round); an entry in
  watts or milliwatts of the level it is held
  to says its voltage into the load it is held at, "0.574 V" (the card shows "1 mW (0.574 V)"), or, where that level's
  own steps run into other loads as well, its power and its voltage into each, the held-at one among them, "1 W (2.83 V
  into 8 Ω, 2 V into 4 Ω, 4 V into 16 Ω)" (the card's pulldown shows "1 W" and the rest under it). An entry that is a
  power (from a rating in watts, held at the same power, or stated in watts) of a level an Output impedance step's
  output level follows says besides what its second load takes, the level the first pass set being played into it:
  "3.33 W (Output impedance’s second load: 6.67 W into 4 Ω)", "1 W (Output impedance’s second load: 2 W into 4 Ω)"
  (a voltage is that voltage there too, as it says); into a second load larger than the first that is the least it
  takes, the output's own impedance raising the voltage up to R2 ÷ R1 times, so it says both and the stop: "2 W (Output
  impedance’s second load: at least 1 W into 16 Ω, up to 4 W with the output’s own impedance; the run stops if it passes
  the rating Saved loads gives it)" (several second loads are then parted by "; "). The second load and the side are the ones the step will actually
  set: its own, else the app's defaults (between them, the preset that an older file names). `series` is what a run at every
  level would make of the sequence as the project stands, before it is run, worked out as the run's own plan does:
  `{level, rounds, entries, order: [{entry, id}], skipped: [{entry, same, id, sameId}], unmet: [{entry, id}]}`, the level it would go through (as the card's tick was
  left in this project, else the one the sequence's file asks for, else its first level with more than one entry), the
  rounds it would run of that many entries, the entries of those rounds in the order they would run (`order`: from the
  lowest level to the highest, as above; one the project can't give yet last), and the entries it would leave out as coming to the same level as one
  before ("2.83 V" is "1 W" into 8 Ω: their words, as the job's `series.skipped` gives them, and their entry ids), the
  other levels at the picks saved; `null` for a sequence with no level of more than one entry. An
  entry the project can't give yet (it needs the load or the rated output, and the Project page gives none) is never
  counted the same as another, and `unmet` lists them (their words and entry ids): while it holds any, a run at every
  level is refused (409 `level_unmet`, as above), so a card can say why rather than offer the run. 409 `no_project` without a
  project, 400 `bad_level` for a level or choice the sequence doesn't have, and for an `every` naming no level of the
  sequence, a level with one entry only, or `true` on a sequence without levels. `GET /api/v1/recipes/{id}/levels` answers the same (the defaults with no project open, or
  nothing saved); a saved entry the sequence no longer offers is left out, so its default stands, and so is a value of one's
  own once the level's `custom` unit has changed (the project saves the unit it was typed in with it, and never reads it
  again in another: the default stands). The state carries the same `worked` (worked out from the steps as written:
  each Output impedance step's second load and side as above) for every sequence that has such an entry as `recipeWorked`, `{id: {level: {entry id: words}}}`, at the picks saved for it, and `series` for every sequence with a
  level of more than one entry as `recipeSeries`, `{id: {level, rounds, entries, order, skipped, unmet}}` (worked out again
  only when the sequences, the project's settings or its saved levels and ticks change). The state carries the
  open project's as `recipeLevels`, `{id: {level: pick}}`, only for sequences there now and the levels and choices they
  still offer, and the saved ticks as `recipeEvery`, `{id: level name, or false}`; deleting a sequence of yours takes both
  out of the open project, so a new sequence given its id
  starts at its defaults there (a project that wasn't open keeps its entry: in it, a new sequence given the id starts at
  the saved pick where its levels offer it). A run that names no level runs at these; the run records say the levels
  either way.
- `POST /api/v1/jobs/{id}/continue` `{prompt, by?, answer?}` carries a waiting sequence on (`prompt`: the `prompt.n`
  answered), as any waiting job (without a usable
  `by`, recorded as the project's operator, else this computer's user). A load the step connects is confirmed by that
  Continue, under the same name.
- `GET /api/v1/recipe-runs`: the project's runs of sequences, oldest first, `{id, recipe, name, job, started, finished,
  state, note, answers, passed, failed, marginal, steps: [{name, meas, runId, summary, pass, marginal?, ungraded?, graded, limitsOff?, load, state, why?, round?, after?, referred?, runs?, checks?, trashed?}]}` (and,
  for a sequence with levels, `levels` in words and `picks`; for a round of a run at every level, `series {level, index,
  of, skipped?}`). `job` is the id of the job that ran it: the rounds of a run at every level share it, and each round has its own
  `id`, `started` and `finished`. `state` is `done`, `stopped` (at a failed step, as the sequence said), `failed` (not one
  step could run, or the run ended on an error) or `cancelled`. A step's `graded` is false for a step not graded (`limit: false`), `limitsOff` true for one not graded because the project's limits were off as the run started or as it ran (the card reads Limits off), `pass` is `null` where it had no verdict, `marginal` is true where it passed and a run of it passed inside its margin (`marginal` on the sequence run counts those steps, which `passed` counts too); `ungraded {L, R}` where it passed on some channels only (an IMD or Crosstalk channel not judged: its runs' verdicts' `unsure`, the words): the card reads "✓ Pass on R, L not judged", the words in its title, and the tallies of the card and the report say "1 passed (1 on one channel only)"; such a step carries on as a pass would (a bound that settles nothing is no sign of danger, unlike a clipped input); a step that ran at more than one level (its page's Nested sweep levels) has a run at each, listed in `runs` (`runId` is the last, the page's own level): it fails if any of them failed (and a step with `onFail: stop` stops there), and its `summary` gives each level's, `; ` between; `checks` `[{level: warn|bad, text}]` are the warnings its runs carry, each once;
  `load` is the load it ran into (ohms, `null` with none named), its `state` is `done`, `cancelled` (its sweep was cut
  short by a cancel: saved as far as it got, with no verdict, never counted as passed), `failed` (it couldn't run:
  `why` says why), `once` (a step that doesn't follow the level, run in the round `round` of the series) or
  `not run`; `after` is true, in every round of a series, for a step run once after the last round (above);
  `referred` `{round, run}` on a round's run of a step recorded once in another round and referred to this round's
  level (above: `state` `done`, its own `runId`; where that recording was never made, the step reads `once`); and
  `trashed` is true once the step's run went to the trash (it opens again only if it is restored). The
  project holds up to 200 recent sequence runs: past that the oldest are removed as each new one is saved, but never
  part of a series: the cut moves on to the end of a series it would split, so the oldest series goes whole (and fewer
  than 200 can remain); the runs of their
  steps stay on file. The state carries the last twelve as `recipeRuns`, and each step's run record says
  `recipe {id, name, run, step, stepName}` (with `levels` for a sequence that has them, for a round of a run at every
  level `pass` and `level`, its entry in words, `referred {round, run}` on a round's run of a recording made in another
  round, and `marginal: false` for a step graded pass or fail only) and `load`, the load the step had connected.
- `GET /api/v1/recipes/{id}`: one sequence, bound at its default levels, at the levels in `?levels=<JSON object>`
  (`{"level": "2v", "level33": "same-voltage"}`), or at `?pick.<level>=<choice id or number>`
  (`?pick.level=2v&pick.level33=same-voltage`; a number that is also a choice's id is taken as that choice): its words and values as they would run. `?raw=1`: as its file has it,
  levels, tokens and placeholders as written, with `id`, `kind` and `file` (the levels sent are then ignored). To change the
  levels themselves (a choice's words or value), start from `?raw=1`: a bound form sent back with its `levels` edited
  no longer matches its own templates, so a plain value worked out from an edited choice is saved as sent and stops
  following the level, and so do its step's name and question. A sequence read without `raw` and sent back with `PUT`
  keeps its levels: beside every text with a placeholder and every setting that follows a level it carries the
  template as written (`aboutTpl`, `needsTpl`, and on a step `nameTpl`, `askTpl`, `settingsTpl`), and whatever you
  changed is saved as you sent it. `picks` and `levelText` say what the form was read at and aren't saved: what you
  send is compared with the templates at those picks (for a level whose `levelText` words are another of its choices',
  at that choice). A setting still holding a level token bound to a choice (with `is`) whose token is as its template
  makes it was never changed and follows the level, whatever levels or `picks` were sent with it; one whose token you
  changed (its unit, `dB` or `times`) is saved as a token of your own, without `is` (`{"level": "W", "dB": -3}`). A
  name, question, about or needs left as the form's `levelText` words made it follows the level too while every
  setting of its step does (of the sequence, for the about and needs), so it says the level that is played.
- `POST /api/v1/recipes` `{name, about?, needs?, session?, levels?, every?, steps, ifExists?}` saves a new sequence of your own,
  its `id` made from its name. `ifExists` says what happens when the name is taken: `rename` (the default) takes the
  first free id (`my-amp-2`); `refuse` answers 409 `recipe_exists` with what is in the way; `replace` writes over it.
  `PUT /api/v1/recipes/{id}` replaces one of yours (its id and file stay what they were, whatever its name becomes),
  `DELETE /api/v1/recipes/{id}` deletes one; `POST /api/v1/recipes/{id}/copy` `{name?}` copies any sequence, a built-in
  one too, as yours to change (its levels and `every` with it). A built-in sequence can't be changed or deleted (409
  `builtin_recipe`); a sequence that isn't sound, or holds a value that doesn't fit its setting (what the check lists as
  `problems`: a step would stop there; the first is named, "step 2: thd.fft: choose one of …"; an import with `save:
  false` only reads it, problems and all), is refused with 400 `bad_recipe`, its `step` (counting from 0, as the
  check's `problem` counts; null when the fault isn't one step's, and the message's words count from 1: "step 2: …")
  and `field` saying where: `{"error": {"code": "bad_recipe", "message": "step 2: no setting thd.nope", "step": 1, "field": "settings"}}`.
  The sequence's `name`, `about` and `needs` are text and `session` an object (anything else is refused); a name over 80
  characters is cut at a word. A sequence's numbers are finite (a `NaN` or an `Infinity` anywhere in it is refused, as
  JSON can't carry them back out, and so is a whole number too large to be a float), and its objects and lists go 32
  deep at most (the built-in ones go 9); a body nested deeper than the server can read is refused with 400 `bad_json`,
  and so is a body that gives a key twice in one object (`{"levels": {"level": …, "level": …}}`: which one was meant
  can't be told, so neither is read last-wins); a sequence file that does is unreadable (listed in `unreadable`, or 400
  `bad_file` on import).
- When a name is taken: with `ifExists` `refuse` or `replace`, a built-in sequence's name (or the id it makes) is
  refused with 409 `builtin_recipe` (the built-in sequences are read-only); then a sequence of yours with that name
  (`by: "name"`), one whose id the name makes (`by: "id"`), or a file of that name in the folder that can't be read
  (`by: "file"`, with its `error`) is what is in the way. The 409 says which in `error {id, name, file, by, error?}`,
  beside `code` and `message`. `PUT` refuses a name changed to a built-in sequence's.
- `POST /api/v1/recipes/check` `{recipe, original?, editing?, levels?}` checks a sequence without saving it (no project
  or analyzer needed), and answers

  ```json
  {"ok": false,
   "problem": {"step": 1, "field": "settings", "message": "step 2: no setting thd.nope"},
   "problems": [{"step": 0, "group": "thd", "key": "fft", "message": "choose one of 1024, 2048, …"}],
   "id": "my-line-stage", "file": "my-line-stage.json",
   "clash": {"id": "my-line-stage", "name": "My line stage", "file": "my-line-stage.json", "builtin": false, "by": "id"},
   "changes": {"fromDefaults": [...], "fromOriginal": {"recipe": [...], "steps": [...]}, "counts": {"fromDefaults": 4, "fromOriginal": 1}},
   "steps": [{"tokens": {"thd": {"outV": "measurement level, in volts"}}, "preview": {"thd": {"outV": 1.0}}, "why": {},
              "setup": {"settings": {"thd": {"freq": 1000.0, "…": "…"}, "path": {"…": "…"}}, "setBy": {}, "dac": false, "may": {"generator": true, "dac": false}}}],
   "picks": {"level": "1v"}, "levelText": {"level": "1 V"}, "worked": {"level": {"third": "3.33 W"}},
   "text": {"about": "…", "needs": "…", "steps": [{"name": "Gain and distortion at 1 V", "ask": "…"}]},
   "older": null}
  ```

  `problem` is the first thing the check refuses (`step` counts from 0), `problems` the values that don't fit their
  setting (its type, bounds and choices; the rate and the project aren't looked at), and `ok` is true when there are
  neither. A sequence holding a `NaN`, an `Infinity` or a number too large, or nested too deeply, is answered with that `problem` alone and
  the rest empty. `editing` is text (400 `bad_request` otherwise). `id` and `file` are what saving would take (with `editing`, the sequence being edited), and `clash` what is in
  the way (the rule above; `builtin: true` for a built-in sequence's name; editing, only the name counts). `changes` is
  the change summary: `fromDefaults`, each setting a step gives that differs from its default (`kind` `value`),
  follows a level or the project (`relative`), a step not graded (`ungraded`) or graded against a limit of its own, and a step
  graded pass or fail only (`passfail`, its `marginal` false), each `{step, stepName,
  meas, group, key, label, unit, kind, value, default, inEffect, main, aside, text}` (`inEffect` false: the setting does nothing as
  the step sets the rest over the app's defaults; since 0.57.0 there is no `kind` `preset` or `page`, and no entry for
  `base` or `preset`). Since 0.57.0 `text` is short, for a list grouped by step: it names neither the step nor its
  measurement, which `step`, `stepName` and `meas` give. `main` is its first part and `aside` the part in brackets:
  `"Generator frequency: 2000 Hz (Default: 1000 Hz)"` is `"Generator frequency: 2000 Hz"` and `"Default: 1000 Hz"` (before:
  `"Level & distortion, step 1: Generator frequency 2000 Hz (the app’s default is 1000 Hz)"`). `fromOriginal`, given `original` (a sequence's id, read as written, or a sequence), what changed
  from it: the name (when editing), about, needs, what it runs with and its levels, then steps `added`, `removed` and
  `changed` with their `fields`, steps paired by measurement and name (each step's `meas` too, and `main`, `aside` and `text`
  in the same form: `"Averages: 4 (Was: 2)"`). Since 0.60.0 `default` and `aside` are what the step has without its own value:
  for a setting that a step may take from the project (`steps.projectOwn` of the schema, and `path`) the project's value or the one
  that an earlier step sets (`"PCM sample rate: 48 kHz (Project: 96 kHz)"`, `"(Step 1: 96 kHz)"`; `null` and `"Default: project
  setting"` with no project open), and the setting is listed whatever its value; for a limit `null` and `"Default: project limit"`, and
  a limit of the step's own is always listed; for a setting whose default depends on another setting (`defaultWhen` of
  the schema), the default that applies. If a step always runs with a DAC, its generator level in dBV is not listed.
  `steps` gives each step's level and relative values in words, with what they work out at now (`preview`, against the
  open project, or the app's settings with none open; `null` with the reason in `why` when it can't be, and, since
  0.60.0, when the run may play a different level. This is so for a `fromL1` or `fromGain` whose L1 or gain is measured
  by a step of the sequence, for an L1 that no DAC check has found, and for an L1 that depends on which steps run),
  `worked` what the draft's entries worked out from the project come to as it stands (as the levels answers below give
  it), and `text` the sequence's words at `levels`.
  Since 0.57.0:
  - each step's `setup` is what it runs with as the project stands, from the function that sets a step up for a run:
    `settings` (its measurement's group and `path`, and `dac` for a step that may run with a DAC), `dac` (whether it
    runs with a DAC when every step runs), `may` (since 0.60.0: `{generator, dac}`, whether the step may play the
    analyzer's generator, and whether it may run with a DAC. Both can be true, because a step that is turned off sets no
    Signal source for the others) and `setBy` (`{"dac.rate": {"step": 0, "name": "DAC check"}}`: the settings of
    `steps.projectOwn` that an earlier step of the sequence sets, `step` from 0). `null` for a step that can't be read.
  - `projectLimit` (since 0.60.0), for a step with no `limit` of its own while a project is open: `{on, unit, value, applies}`.
    `on` is whether Limits is on in the project, `unit` the unit of its limit (`dB` where Noise & hum's was set as an SNR),
    `value` the figure and `applies` false where a Noise & hum step is judged by the other metric, so that it has no limit.
    `value` and `applies` are `null` if the run may use a different limit. A step's own limit replaces the project's
    limit from then on, so later steps of that measurement without a limit are graded by it. `null` for any other step.
  - `older` is for a sequence that names a preset, or states what only the project states since 0.57.0; `null` for any other.
    `{steps, changes, missing}`: `steps` as saving it would make them, `changes` every difference between what the stored
    steps do when run and what the saved ones will do, `[{step, name, meas, preset, items: [{group, key, label, was, now,
    main, aside, text}]}]` (`"THD+N limit: the project’s, −70 dB (Was: −90 dB)"`). A value that a step works out when it
    runs is worked out as the check before a run does, at `levels`. If that isn't possible (`{"rated": 0}` with no rated
    output), the rest of the step is compared, and its first item has `group` and `key` `null`, `main` `"Could not be
    compared"` and the reason as its `aside`: treat it as a difference. `missing` is the steps whose preset
    isn't there, `[{step, name, meas, preset}]`, which keep its name in `steps`.
- `POST /api/v1/recipes/load-preset` `{step, preset}` (since 0.57.0) gives a step of a sequence with a preset's values in place
  of its measurement's own settings: `{step, limitRemoved, text}`. Nothing is saved, and nothing in the answer names the
  preset but `text`. The preset's limit is not loaded. The step's own `limit` stays, unless the preset changes what it is
  checked on (Noise & hum's `noise.grade`: a noise level or an SNR): it is then `null`, with `limitRemoved` true. 404
  `no_preset` for a preset that isn't there.
- `POST /api/v1/recipes/import` `{path, ifExists?, save?}` reads a sequence file in as one of yours: `ifExists` `refuse`
  by default (409 `recipe_exists` or `builtin_recipe`, carrying the checked sequence as `recipe` so it can be opened and
  renamed), `replace` or `rename`: the first free id and, when the file's name is already a sequence's (yours or a
  built-in one), a name of its own as well, "My amp (2)", so the two can be told apart in every list. The name is the
  file's: a `name` sent in the body is ignored (change it afterwards with `PUT`, or in the file). `path` is the file's
  full path, as text, from `/` or `~` (the app's own folder isn't
  the caller's, so a relative path is refused; `python -m app.client` and the `Client` class make a relative path whole
  from their own working folder before sending it, for export too). A path that isn't one, a file that isn't there, something that isn't a
  file (a folder, a device), a file that can't be read, isn't a sequence file, is over 1 MB or is from a newer version is
  refused with 400 `bad_file`; one that isn't sound with 400 `bad_recipe`. Its `builtin`, `order`, `made` and
  `changed` are left out. `save: false` only reads it: `{recipe, id, file, clash}`.
- `POST /api/v1/recipes/{id}/export` `{path}` writes a sequence out as a file of its own (`.json` added when the path has
  no suffix): `{path, bytes}` (with `changes`, as in the check's `older`, if saving a preset's values in a step changed anything), or 400 `bad_path`, saying why in words: `path` not a full path as text (from `/` or
  `~`), a folder (name the file to write in it), or a place that can't be written. A file already there is written
  over. A built-in one is written without its marker and place, with `from` its name, so the file is yours to post,
  import or drop into the folder. A step's Generator file (`settings.gen.file`) that is a path on this computer is left
  out of the file: where the sequence is run, such a step plays the file chosen on the Generator page.

### The Test sequences page: each step's status, its tick, Abort this step and a timed rest

Since 0.52.0. Each step of a sequence's job (`job.recipe.steps[]`) and of a saved sequence run (`recipeRuns[].steps[]`)
carries `status`, one of these words, each meaning one thing (the window shows the same words, capitalised; "Couldn’t
run" is its spelling of `couldn't run`):

- `not run yet`: it hasn't run in this run.
- `running`: it runs now (a timed rest counting down too).
- `waiting for you`: it waits at the bench, the outputs silent.
- `passed`: it ran and passed its limit (`marginal` true: inside its margin).
- `failed`: it ran and failed its limit; also a step of several levels aborted at a later level where an earlier one
  failed.
- `not judged`: it ran under a limit in force that could not judge it; `why` (a saved run: `noVerdict`) gives the cause.
- `measured`: it ran with no limit in force; `why` (a saved run: `noVerdict`) is `No verdict: no limit.`, `No verdict:
  limits were off.` or `No verdict: limits are off for this step.`
- `rested`: a timed rest that ran its time.
- `couldn't run`: it could not be measured; `why` says why.
- `skipped`: it did not run; `why` says why (`You skipped it.`, `It uses the gain that step 1 measures, which was
  aborted.`, `The sequence was stopped before it.`).
- `aborted`: ended before its end by Abort this step or a Stop, with no verdict (`pass` null); `why` is `You aborted this
  step. Nothing was saved.` or `You aborted this step. The part of the sweep that was measured is saved without a
  verdict.` (a Stop's step: `The sequence was stopped during this step. …`).
- `turned off`: it doesn't run in this run; `why` says why (`You turned it off.`, `This step was not part of the run.`,
  or, where a step whose result it uses is turned off (by a tick, a run of some steps again or a sequence's switch,
  worked out at every start once the switches are bound), `It uses the gain that step 1 measures, which is turned off.`).
  A run whose every step ends up turned off so is refused, `409 all_steps_off`.

Besides `status`: `headline` (the one or two figures the step is for, from its summary: the table shows that alone),
`enabled` (false for a step turned off for this run), `aborted` (true: ended by Abort this step) and `incomplete` (true:
it ended before its end, so it has no verdict; a saved step's `state` is then `cancelled`). A run a step saved cut short
carries `incomplete: true` in its own record (and in `GET /runs`, for a run saved since): it is never graded, on its
page analysed again, in a regrade, the API's run, a report or a CSV either, whatever its `stopped` words say, and no
later step takes a gain or a level from it. An IMD sweep cancelled while its 1 % point was refined says so first in
`stopped` ("cancelled while refining where IMD reaches 1 %", an earlier stop of the sweep after it in brackets). The fields before stay as they were (`state`, `pass`, `summary`, `why` of a step that
couldn't run). A step a run at every level runs once in another round has no `status` in that round. A run saved before
0.52.0 has none: the window reads one from what it saved. `job.recipe.endedWhy` and a saved run's `endedWhy` say why it
ended before its last step, in the stop's own words, after the step's number (`Stopped at step 4: you stopped the
sequence.`, `Stopped at step 2: the analyzer stopped answering (unplugged?).`; a stop at a failed step says `Stopped
after step 3, …`). `job.recipe.only` lists the steps of a run of some steps again (else null); a saved run's `written`
lists each step's name as the sequence writes it, so a run whose sequence was edited since is known. A step is named by
its row in the table: `job.progress.recipe` gains `step` and `steps` (`progress.index` + 1, of the recipe's steps, a rest
and a step turned off among them: "step 5 of 9") and `status`.

Which steps run: `GET /api/v1/recipes/{id}/steps` gives `{id, off, added, dependsOn}`: `off`, the steps (from 0) the
open project keeps turned off for the sequence, and `dependsOn`, `[{step, uses, words}]`, each step that uses another
step's result (a step with `fromGain` uses the gain of the last Level & distortion step before it; every step after a
DAC check uses the maximum input level that check finds, as does `fromL1`; a step with `usesPrevious` uses the result of
the step before it). `PUT /api/v1/recipes/{id}/steps {off}` saves the list in the project file (as `recipeOff`, each
step with its place, its measurement and its name: a tick whose step is no longer there after the sequence was edited is
dropped, and that step runs; a sequence's file is never written). A step that uses the result of one turned off is
turned off with it, listed in `added`; sending the earlier list undoes it. While a sequence runs: 409 `busy`, nothing
saved. Whatever the project file holds, every start of a run turns off the steps that use the result of a step turned
off, worked out from the sequence as it stands. GET /state carries `recipeOff` `{id: [steps]}`, and each step of `GET
/api/v1/recipes` its `uses` (the steps whose results it uses). A step turned off runs as a step its switch turns off
does: it is left out of the plan and of the check before the run. Where it would have connected a load or set the
wiring, each step after it that runs on that load or wiring names it itself, so the run stops for it as the whole
sequence would. The hookup a run needs is worked out from every step, turned off or not, as before. Every step turned
off: 409 `all_steps_off`. `POST /recipes/{id}/run {only: [steps]}` runs those steps alone, with the steps whose results
they use, through the same checks as a whole run; the others read `turned off` for that run.

`POST /api/v1/jobs/{id}/abort-step {step, round?}` (the index of the step running, from 0, as `progress.index` names
it; `round`, as `progress.recipe.round` names it, required in a run at every level) ends that step alone. The outputs
are silenced at once and then made sure of: the generator disarmed and read as disarmed, a DAC's stream (the step's,
and the one held for the DAC once the step has let it go) and this computer's player of the test files stopped and read
back as stopped, never taken as stopped for want of an error; where any of those fails, the sequence ends there
(`failed`), saying which. The same is made sure of before every timed rest and step of a sequence and after its last
step, and after a Stop (one whose outputs could not be made sure of ends `failed`, saying which): a rest never begins,
and no later step runs, with an output that could not be stopped.
With `dac.player` "I play them" the run then stops (`prompt.step` `player`: "Stop your player. Then continue.") before
the next step or a rest. The step is saved as a Stop would save it (a sweep kept as far as it got, `incomplete`, no
verdict; anything else not saved), `status` `aborted`, and the sequence goes on with the next step; a step that uses its
result (in the round that measured it) is `skipped`, `why` saying so. A step of several levels aborted at a later level
is `aborted` with no verdict, unless an earlier level failed: it stays `failed`, and its `onFail` `stop` still stops the
sequence. A stop at the bench it was aborted at stays owed: the bench put back, an instruction that undoes the step
before (or its own, which may have been done) is asked again before the next step plays; aborted at its load or wiring
stop, the steps after it name that load and wiring themselves, and the load and the wiring are each unknown until the
person confirms that one: the next step asks for each that its own stops don't name (`prompt.step` `bench`) before it
plays, and a stop for one never confirms the other. Aborted at the splitter's stop, the splitter's removal is owed as
though it had been continued: the next step that is not cross-correlated asks for it.
Taken only while the step measures or waits at its prompt (the prompt is put away at once, and a Continue for it is 409
`not_waiting`): once its acquisition has ended and its result is being saved, a second time for the same step, another
step or another round, 409 `step_changed`, nothing done, and the step is saved as it is; no step of a sequence running:
409 `not_running`. A Stop (`POST /jobs/{id}/cancel`) still ends the whole sequence; a lost hookup, a stop at the
analyzer's input limit, a DAC part refused for its peak, test files of an older set played (`dac_older_test_files`) or a
lost analyzer still end it, Abort or not, and so does any
other fault that comes with an Abort, as it would without one: the analyzer's refusal to play counts as Abort's own only
where Abort of that step and round was asked before the refusal was seen and the refusal is of outputs found disarmed
(one for an output the hookup doesn't name, or for wiring changed while it waited, ends the sequence). After a stop at the analyzer's input limit no later step
runs, and the sequence never ends `done`. Keep playing (`analyzer.idle`) follows a sequence only where its last step ran
to its end and nothing was aborted, and only if the last step's tone is the same as the tone on the Level & distortion page,
which has its settings from before the run again.

A timed rest is a step `{meas: "rest", name?, seconds}` (5 to 3600 s; 120 when left out): it waits with the outputs
silent, counting down (`progress.measurement` `rest`, `progress.rest {step, seconds, left}`), and goes on by itself
when the time is up. `POST /api/v1/jobs/{id}/skip-rest {step, round?}` ends it at once (it reads `skipped`; Abort this
step does the same on a rest); a rest already skipped or ended: 409 `step_changed`. A Stop, a withdrawn hookup or a lost
analyzer ends it at once. It runs right before the next step after it that runs, and not at all where that step is
turned off; it has no tick of its own, no settings, load, ask or limit, can't be the last step, and the step after it
can't be `askAfterPrevious`. The two power amplifier sequences have one, of 2 minutes, before Power bandwidth.

A step's `usesPrevious` (true) says it takes a value from the result of the step before it (not a rest) by other means
than a setting can say: the built-in line stage and headphone sequences' "Input overload, the volume turned down" turns
the volume down to a third of the maximum output the step before reached. It is turned off, skipped and run again with
that step.

With `show` (the default as the window's preference has it), a sequence's job puts the window on the Test sequences
page as it starts and leaves it there; it no longer goes to each step's page.

### How a reading is graded

Since 0.52.0 every reading of both sources is held against a limit by the rules Three-tone's totals were built with
(0.49.0, 0.50.0); the help's topic "How a reading is graded" says them for a person. No key is renamed and no stored
value changes; only which verdict a figure gets.
- A figure is graded before rounding. A converter's every reading is graded on its own value (before, as printed:
  −100.6 dB, printed −101 dB, passed "at most −101"); `verdict.more[].values` gives that value. An analogue row the run
  keeps no value behind is graded as printed, and is not judged where the limit lies within its rounding. Where the
  page's own figure, printed on its card, reaches its limit or seems past it, `present.grade.atLimit` `{L, R}` gives it
  with the decimals that show its side ("−79.96 dB"), and the line's `limit` text and the report's grade line say it.
- A reading given as a range (an IMD whose products under the noise could add 0.5 dB or more: "−81.0 to −78.0 dB", a
  sweep's Worst IMD "−81.0 dB (< −78.0 dB with what is under the noise)", a converter's reading with an `interval`) is
  graded by one rule for every limit (the page's own, a rule, Three-tone's totals): it passes only where the whole
  range passes, fails only where the whole of it fails, and is otherwise not judged, its cause in `unsure` / `ungraded`
  ("IMD on L: the limit lies inside the range −81.0 to −78.0 dB: …"); a cut range failed before, Three-tone's too. A "<"
  bound under an "at most" passes, above it is not judged; at or under an "at least" it fails. Level & distortion's
  channels carry `exact` {thd, thdn, snr, sinad, enob}, the figures as measured, which every limit grades (the stored
  figures stay rounded to the thousandth); a converter's time in ns is graded in ns.
- An analogue two-tone IMD (SMPTE, DIN, CCIF, Custom) under the noise is "<" the level a product must pass to be seen
  (its `bound`, each order's `orderBounds`), rounded up, and a rule grades that level unrounded; before, "<" that figure
  rounded either way. The products table, and the spectrum's marker, give a product under the noise below its own
  threshold, worked out from its `floorDbc` and `seenDb` (0.11 dB higher for their rounding), with Three-tone's note.
  The page's own IMD limit passes a channel under the noise where that level is under the limit
  (`verdict.upperBound`), and leaves it not judged where it is over.
- A limit on both channels is never passed on one channel's figure. A fail on either channel is a fail; otherwise,
  where a channel the run measured has no figure, or a bound, a range or a rounding that can't settle the limit,
  `verdict` is null and `ungraded {L, R}` (`GET /results/{m}`) gives the words naming the channel, and the window says
  "Not judged" ("PASS on R, L not judged" before, `verdict.unsure` with `pass` true). A rule left so has `state`
  `not read`, `ok` null and `unsure {L, R}` with its words, in a verdict that failed on another limit. A channel the run
  did not measure plays no part, a measured one with no entry, a placed rule's cell of words, a curve with no series on
  it (its `unsure {L, R}`) and a converter's reading withheld on both channels are not judged. A sequence's step left so
  has no verdict: `status` `not judged`, `pass` null, and `ungraded {L, R}` with the words; a job's result for that run
  carries `notJudged {L, R}`.
- Since 0.69.0 a run that used a recording that may have missing frames is not judged against any limit, whether it would pass
  or fail ([Recordings that lost frames](#recordings-that-lost-frames)).
- One run, one account: `GET /results/{m}` carries `gradedAgainst`, `saved` (the verdict saved with the run) or `today`
  (analysed again, or regraded on request); the window, the report (its grade's `basis`, `today` for a run regraded on
  its page) and the run's CSV give the same verdict. The CSV's row `verdict` is "PASS" or "FAIL: …", followed by "(graded
  against the limits saved with the run)" or "(graded against today's limits)", or it is "Not judged: …" with the cause. A
  report or CSV made while the page shows today's grading carries today's. A run shown as measured keeps the verdict saved
  with it until you regrade it.
- A run saved before 0.52.0 keeps the verdict it saved, graded by its version's rules, in the window, the report, the
  CSV and `GET /results/{m}` alike; a regrade (`POST /api/v1/results/{m}/analysis` with `regrade` true, the window's
  Regrade against current limits) grades it by these. No saved file is rewritten.

### Small points of behaviour

Since 0.53.0:
- The characterisation's `rate-wait` step (Sample-rate settling time) also times the clock's relock at 48, 96 and
  192 kHz, the figure `POST /api/v1/analyzer/relock` times, by the same readings (384 kHz stays untimed: the analyzer
  captures only there). After each rate's 87 s record the rate is changed away, held there 10 s with the outputs silent
  (so that the clock has truly left), and changed back, unwaited; then a 1 kHz tone at -10 dBV on OUT L of the step's
  loopback (quieter than the step's own tone, on the generator's automatic output range whatever `analyzer.outRange`
  pins) is read on IN L, the readings starting a second apart and each timed from the change back to its record's end.
  A reading counts only where it shows the tone (its fundamental within 3 dB of -10 dBV, no overload). THD+N is steady
  once every reading over at least 10 s lies within 0.5 dB. The means of the earlier and the later half of the span
  must differ by less than 0.25 dB. The figure is the time of the span's first reading. It is given up
  120 s after the change. The figure is saved where that call saves it, with the analyzer's baseline for that rate and
  the wiring the run is for (`relock`, `relockReadings` `[{t, thdn, dbv, tone}]`, `relockAt`). A timing that gives up
  replaces and removes nothing: it is saved beside the figure as the latest attempt that gave up (`relockGaveUp`
  `{at, readings}`). A timing that finds less than the figure saved for that rate and wiring replaces nothing either:
  the longer figure stays with its own readings and date, and the shorter is saved beside it as the latest attempt
  (`relockNotUsed` `{at, relock, readings}`). A timing in which the tone never arrives saves nothing. One figure serves a rate: the wait on
  `analyzer.relock` `Measured` follows the longest figure timed at that rate, whatever the wiring and whenever it was
  timed (an undated figure of an earlier version counts), for the driver, `GET /state`'s `analyzer.rateWait`, the job's
  result and `POST /analyzer/relock`'s `waitS` alike, and it follows at once. After the part's own changes of rate the
  wait in force is 1.5 times the figure, never under what it was (with no figure, at least what the run's settings
  give), counted from the change back, and it is waited out before anything else is measured. Nothing of it goes into
  the characterisation's own figures: `waitsS` and `rateWaits` are as before. Each rate's line in the job's
  `endingRates` ends with what became of the clock: "The clock took 42 s to settle after a change to 96 kHz. Measured
  now waits 63 s.", "THD+N did not hold steady within 120 s after a change to 96 kHz, so the clock was not timed.
  Measured waits 45 s.", "The tone did not arrive on IN L, so the clock was not timed. Check the loopback." or "The
  clock was not timed: " and the cause. Stop, `POST /outputs/off` or a withdrawn hookup during it, even one that arrives
  as the figure is about to be saved, end the job cancelled with nothing saved for it; an input past its limit ends the
  job as it ends any step (failed, the hookup withdrawn), and a lost analyzer as a lost analyzer does, with nothing
  saved; a figure that can't be written stops the job, saying the program's settings folder couldn't be written. In
  demo mode the readings run, the analyzer is not held at the other rate, and no clock figure is saved: the ending says
  "The simulated analyzer has no clock to settle, so no clock time was saved." The sheet's `minutes` and `plans` count
  the part (two more changes of rate at each rate, unwaited; about 9 minutes as an estimate), and the option's `beside`
  states its minutes once (its stages' words no longer say "a few minutes").
- Inside the characterisation and the 384 kHz check, the wait after each change of rate is the one the job's own
  settings gave when it started, never shorter than the settings in force would make it. A change of Sample-rate
  settling time is refused while a characterisation or the 384 kHz check runs. `POST /analyzer/relock` is not a job:
  a change of `analyzer.relock` during it is allowed, puts no wait back while it reads, and takes effect when it ends;
  a settings change that unconfirms the hookup, or a new confirmation, stops it (409 `relock_stopped`, nothing saved).
- `POST /api/v1/analyzer/relock` times by the same rules: the clock held 10 s at the other rate with the outputs
  silent, readings a second apart timed from the change back, the tone checked, steady as above, on the automatic
  output range. `readings` carry `{t, thdn, dbv, tone}`. A timing that gives up keeps the figure saved before it (`waitS`
  stays by it). New answers, each with nothing saved: 409 `no_tone` (the tone never arrived on the input read), 409
  `input_limit` (an input read past its limit: the hookup is withdrawn, as after any run) and 409 `not_connected` (the
  analyzer stopped answering). The call takes about 15 s longer.

Since 0.52.0:
- Test files played by hand after a setting of the `dac` group changed: where a set written for the player (`POST
  /dac/testfiles`) holds a part with another level, dither, word length or seed under the number the run's own set
  gives it, each play of that part is told by its strongest tone's level against its own header's pilot, compared only
  where that tone lies between 50 Hz and 5 kHz. The comparison takes the DAC's response as flat between the pilot tone
  and the signal's tone, and the playback volume as unchanged. The old set's level within 1.5 dB and nearer it than the
  setting's by 0.5 dB: the run stops there, whatever the signal (in a sequence the whole sequence ends there, as for a
  part refused for its peak: no later step runs); the job fails with `errorCode` `dac_older_test_files`, "The test
  file played for {part} was written with other settings (−1 dBFS where the setting gives −7 dBFS). The run was
  stopped. Write the test files again and play the new ones. Stop your player now.", nothing of it is saved and nothing
  more is asked for or played. Otherwise the run's `record.olderFiles` lists each such part
  `{name, part, number, said, found, words, why?, seenDb?}`, `found` `asked` (the new file was played) or `cannot tell`
  (the two levels less than 3 dB apart, a tone far from the pilot, a pilot that clipped, DSD, no tone to compare, only
  dither, word length or the seed changed, or a level in between: `why` the cause, `words` "The run cannot tell whether
  the test file played for {part} is a new one or one of an older set: {why}."), the readings standing; each `cannot tell`
  is a warning among the run's checks (`id` `part.olderFiles`).
- A DAC project's Intermodulation page: `display.spectrum` holds each pair and the multitone as well as the three tones
  (a pair's `hz` its two tones, the multitone's null), the Spectrum view's `per` gives them `full` (`threetone` `none`:
  it has its own view), and `present.pairs` `{part: {hz, reference, channels: {L, R: {products: [{hz, order, name, db,
  bound, why}]}}}}` gives each pair's products as `spectra.x16_pairs` read them, for the view's markers. A picture
  (`/export/png`) of the Spectrum view takes `stimulus` a pair or `multitone`.
- A presentation's `mode` gains `recalc` false and `recalcWhy` where analysing the run again can change nothing (an
  analogue Data logging run saves its readings, never a recording); `POST /results/{m}/analysis` still answers as before.
- The Signal generator's progress `message` counts the seconds measured against Generator duration ("Playing sine,
  1000.12 Hz · 3 of 12 s measured · IN L −10.0 dBV"); the play time in all stays the result's `signal.playedS`.

### The sequence folder

Every sequence is a JSON file, named by its id: `~/.timbrescope/recipes/<id>.json` (the state's `recipeFolder`, the
answer's `folder`). At every start the app writes the built-in sequences there as this version ships them, read-only
(mode 0444) and carrying `"builtin": true`; they are there to read, copy and share, and what runs is always what the app
ships, whatever the folder's copy says (a changed one is written again at the next start, and the app log says so). A
built-in sequence a later version no longer ships is removed from the folder; nothing without the marker is ever written
over or removed, and a file carrying the marker that the app didn't put there (a copy made in the Finder) is listed as
unreadable until that line is taken out. Your sequences are the other files there, writable; a file dropped in appears
at once, and one that can't be read is listed in `unreadable` with the reason (a file that isn't a sound sequence, one
holding a `NaN`, one nested too deeply, a link that points to nothing), never stopping the listing or the state. The sequences of earlier versions, saved as one file
(`~/.timbrescope/recipes.json`), were moved into the folder once, the old file renamed `recipes.json.migrated`.

A file there may be a symbolic link to a sequence file saved elsewhere: it is listed as one of yours, by the link's name,
and saving it (`PUT /recipes/{id}`, or `POST` with `ifExists: "replace"`) writes through to the linked file, keeping
the link and that file's mode; deleting it removes the link only, never the file it points to. A link that isn't read
as one of your sequences (one that points to nothing, to a file that isn't a sequence, or to a built-in sequence's marked
copy) stays unreadable, and replacing it writes a file of its own in its place, leaving what it pointed to as it was.
A sequence that can't be written (the folder, or the linked file and its folder, can't be written) is refused with 400
`bad_path` naming the folder.

A sequence file (one of yours, or an exported one):

```json
{
 "format": "timbrescope-recipe",
 "version": 1,
 "name": "My valve amplifier",
 "device": "amp",
 "about": "A valve power amplifier at {level} into the load named on the Project page: its distortion, then its response.",
 "needs": "A power load of the amplifier's rated impedance.",
 "before": "Let it warm up for a quarter of an hour, and set any tone controls flat.",
 "session": {"dut": "device"},
 "levels": {"level": {"label": "Measurement level", "default": "1w", "custom": "W", "choices": [
   {"id": "1w", "label": "1 W", "short": "1 W", "watts": 1.0},
   {"id": "2.83v", "label": "2.83 V (1 W into 8 Ω)", "short": "2.83 V", "volts": 2.83}]}},
 "steps": [
  {"name": "Gain and distortion at {level}", "meas": "thd", "settings": {"thd": {"drive": "Output watts", "outW": {"level": "W"}, "fft": 65536}},
   "preset": "", "load": null, "ask": "Connect the analyzer's outputs to the amplifier's inputs.", "note": "Mains volts",
   "limit": -40.0, "onFail": "continue", "base": "defaults"},
  {"name": "Response", "meas": "fr", "settings": {}, "preset": "", "load": null, "ask": "", "note": "", "limit": null, "onFail": "continue"}
 ],
 "from": "Valve power amplifier",
 "made": "2026-11-15T14:02:11",
 "changed": "2026-11-15T14:09:40"
}
```

`format` says what the file is (a file without it is still read if it is sound); a file of a higher `version` isn't
read. The id is the file's name, never stored inside it.

`before` (text, up to 1000 characters, placeholders as in `about`; left out where there is nothing): what the person
must know or set before the run starts, a warm-up, the volume at maximum or in its line mode, the tone controls flat
(the owner, 26 November: a recipe never stops after it has begun to ask for these). The window shows it on the sheet
Run opens, with the hookup, confirmed once; the job's `recipe.before` carries it and the log says it as the run starts
("Before it started: …"). The API doesn't stop for it: a script reads it before it starts, bound at the levels it will
run at (`GET /api/v1/recipes/{id}?levels=…` gives `before` with its placeholders filled; `check` gives it in
`text.before`), shows it to the person at the bench, and runs the sequence once they have done it. A copy keeps it. A
file without it reads as it always did, its steps' asks still stops. The built-in sequences'
start-of-run instructions are their `before`: each step's `ask` that remains changes the bench (the inputs shorted and
connected again, the cables swapped and put back, the volume turned down before Maximum output), and the DAC sequences
stop only for the AES17 set's two cable swaps.

### A sequence's levels

Every level has a `side`: `"output"`, the device's output level (volts or watts out of it, into its load: a
quiet probe reads the gain first and the generator is set so the output comes to the level, never above the
ceiling), or `"input"`, what the generator plays into the device (volts, millivolts or dBV: a power can't be
set at an input, so watts on an input level are refused, and so is an entry taken from the rated output or held the
same as a level of the device's output, which are the device's output, not what the generator plays). A file that leaves `side` out gets it worked out from
what its steps bind (a level token on `outV`/`outW`, or on a watts or volts-out sweep end, is the output; one on
`level`, a generator sweep end or inside `fromGain` is the input; nothing bound: output), and a sequence whose level
is bound to both sides, or against its declared side, is refused. `GET /api/v1/schema` lists which settings are
which as `levelSides` (`{"thd.outV": "output", "thd.level": "input", ...}`), and as `alone` what a step that sets its
own level plays beside it (`{"tvf": {"nest": "", "emph": "None", "source": "The analyzer"},
...}`: the app's defaults). `steps` lists what a step leaves to the project, `projectOwn`, and what of it a step can't
state, `notInSteps`, each `{group: [keys]}` (since 0.57.0). `defaultWhen` (since 0.60.0) lists the defaults that depend
on another setting of the group, `{"tvf.win": [{"when": {"source": "Outside source", "fit": "Window"}, "default":
"Kaiser 14"}], ...}`: a step that doesn't state such a setting runs with the first `default` whose `when` matches, or
otherwise with the setting's own `default`. The levels of `tvl.list` are in dBV, volts or watts by `tvl.drive`, and so
is its default.

A token inside `fromGain` is the input's, in its `else` as in its `mv`, where a token as the `else` of `rated` or
`ratedDbv` takes its setting's side. `fromGain` is the output that the gain a Level & distortion step measured (the mean
of the channels it played: an input it played nothing into reads no gain; the last such step before it, and none where
that one's input clipped, its gain then being only a lower bound) makes of an input level (`mv`), and its `else` stands in for that output when no gain was measured: the same input level with a
gain assumed, in the token's `dB`. The phono sequences put it so: `{"fromGain": {"mv": {"level": "mV"}, "else": {"level":
"dBV", "dB": 40}}}` on `noise.snrRef` is the output for the cartridge level, or that level and 40 dB of gain, so the one
level, the cartridge's, drives both. A level bound there and to an output setting as well is refused, as any level
bound to both sides is.

A level may instead be a switch, `{label, default, switch: true, choices}`, each choice `{id, label, short?, on}` with
`on` `true` or `false` (one of each at least; no `custom`, no `side`, and no level token may name it): a step whose
`switch` names it runs only while its pick is an entry that is on. Its pick is chosen as any level's, and its words
fill `{name}` placeholders as any level's do.

A sequence may offer the level it measures at as a choice: `levels` names up to four, each `{label, default, choices,
custom?, side?}` with 1 to 12 choices (`side` as above: read back, every level has it) and a label of its own (two
levels labelled alike, whatever the case, are refused: their pulldowns on the card couldn't be told apart). A choice is `{id, label,
short?}` and its level, one way: in units (`volts`, `mv`, `dbv`, or `watts`, `mw`;
two units of a kind only when they are the same level rounded, as `{"mv": 5.0, "dbv": -46.0}`), from the rated output
on the Project page (`{"rated": -3}`, with `"else": {"volts": 1}` for a project that gives none; without it the run is
refused), or the same as another level held at a load (`{"same": "level", "keep": "V" | "W", "at": 330}`: that level's
voltage or power into 330 Ω, kept as the load changes). A level is what it is stated as, into whatever load the step
has connected: a power that power, a voltage that voltage. An entry from a rated output in watts (or milliwatts) is a
power: a third of a rating of 50 W into 8 Ω is 16.7 W, 11.5 V into the 8 Ω and 8.16 V into the 4 Ω a later step
connects (never the 33 W that the 11.5 V would put into 4 Ω); from a rating in volts it is a voltage, the same into
any load; an entry held the same as another keeps the power or the voltage its `keep` says. The rating's own words
stay the Project page's: the results still say "50 W into 8 Ω" after the sequence, and the SNR re rated output
is stated against its 20 V (`session.ratedLoad`, under [The bench's parts and their
ratings](#the-benchs-parts-and-their-ratings)). A rating in watts is a power into the load the Project page names; with
none named, no load a step connects stands in for it: the rating can't be worked out, in the card's words, the check
and the run alike, so an entry from it takes its `else` everywhere (1 V into the 8 Ω and the 4 Ω the steps connect,
never 3 dB under 50 W into whichever a step connected first), and one without is refused before anything plays with
409 `level_unmet`. Naming a load on the Project page puts the rating into it. `custom` is the unit a value of one's
own is typed in (`V`, `mV`, `dBV`, `W`, `mW`); without it, only the choices. A value of one's own is between 1 µV and
100 V (−120 to +40 dBV), or 1 µW and 1 kW, in whichever unit it is typed; on the card and in the step names one in dBV
reads to 2 decimals.

A step follows a level with a token in place of a value: `{"level": "V"}` is the chosen level in volts, `{"level":
"dBV", "dB": -6}` 6 dB under it in dBV, `{"level": "V", "times": 2}` twice it (a square's peak to peak), `{"level":
"W", "param": "level33"}` the level named `level33`. The level itself may be stated in any unit: volts convert among
themselves and watts likewise; between volts and watts the load named on the Project page when the step runs is used,
and with none named the run is refused before anything plays, in one message whatever asks for the load: "Step 2,
*the step's name*: 1 mW needs the load on the device's output: name it on the Project page, or choose a level in
volts". A value the sequence fixes is named by its setting, and the only way out is the load: "“Second load” (twice
the load) needs the load on the device's output: name it on the Project page" (`timesLoad`, `rated` in the other
kind than the rating, watts from volts or volts from watts, `inputMax` on a setting in watts).
A token sits as a setting's whole value, in `fromGain`'s `mv` or `else`, or as the `else` of `rated` or `ratedDbv`;
anywhere else (inside `timesLoad`, `rated`'s dB, ...) it is refused. Its unit is of the kind of the place it sits in,
and the level is played in that place's unit:

| The setting (or place) | Its unit | A token on it | Refused |
|---|---|---|---|
| `outV`, `fromV`, `toV` | V | `V`, `mV` or `dBV` | `W`, `mW` |
| `outW`, `fromW`, `toW` | W | `W` or `mW` | `V`, `mV`, `dBV` |
| `level`, `from`, `to`, `startLevel`, `top`, `snrRef` | dBV | `V`, `mV` or `dBV` (`times` becomes dB) | `W`, `mW` |
| `wave.vpp`, `wave.outVpp` | Vpp | `V` or `mV` with `times`, the shape's peak to peak over its RMS (2 for a square, 3.46 for a triangle), the step setting `wave.shape` | `dBV`, a power, no `times`, another `times`, or no shape |
| `fromGain`'s `mv` | mV | `V`, `mV` or `dBV` | `W`, `mW` |

So `{"level": "mV"}` on `thd.outV` plays the level's volts (5 mV as 0.005 V), and `{"level": "V"}` on `thd.level`
plays 20·log10 of them (0.5 V as −6.02 dBV); a token across kinds is refused at the check with 400 `bad_recipe`
naming the step, the setting and both units ("step 1: thd.outV: it is in V: a level token on it is in V, mV or dBV
(worked out in V), not W"). On a peak-to-peak setting the token's `times` turns the level's RMS into the wave's peak to
peak, so it is the shape's own and the step sets `wave.shape` itself: one written for another shape (2.83, a sine's,
on a square plays it 1.41 times over, +3 dB), or no shape set in the step, is refused at the check, naming the step
and the setting ("times 2.83 isn't a square's peak to peak over its RMS (2): …"); `dB` moves the level up or down. The
check's `steps[].tokens` words say the unit the value plays in. A token on a setting
the step's other settings leave unused (`thd.level` with `drive` `"Output volts"`, `outV` with `"Generator"`, `imd.outV`
in a sweep, a level sweep's Start generator level and Stop generator level with `tvl.plan` `"Custom"`, whose list plays in their place) is refused too,
naming the step, the setting and what is in force ("step 1: thd.level (…) follows the
sequence's level, but has no effect as the step sets it: Level control is “Output volts” (it takes effect with
“Generator”)"), so a record never names a level that wasn't played. A setting that the step doesn't give counts at the
app's default (since 0.57.0; before, a step that left `drive` or `plan` to the page was checked only as it ran), so a
step with a token on `thd.outV` gives `drive` too. A file in the sequence folder with such a token is still listed, and
its run is refused. In an older file whose step names a preset, the token is checked with the preset applied, before
anything plays (409 `step_unfit`), and again as the step is set up (saved as couldn't run).

Changing a level's side moves its tokens to the other side's settings, each in the unit that setting takes. A level
of 1 V on the output side is `{"level": "V"}` on `thd.outV` with `drive` `"Output volts"` (`{"level": "mV"}` or
`{"level": "dBV"}` there plays the same 1 V); made the input side, it is `{"level": "dBV"}` on `thd.level` with `drive`
`"Generator"` (`{"level": "V"}` there plays the same 0 dBV). A level stated in watts is the output's only (an input
level is never a power): `{"level": "W"}` on `thd.outW` with `"Output watts"`, or `{"level": "V"}` on `thd.outV`,
worked out through the load. A placeholder, `{level}`, in the about, the needs and a step's name and
question becomes the chosen choice's `short` words; one that names no level of the sequence is refused. A choice held
the same as another level reads as what it comes to at that level's pick (worked out at the load `at`, in that level's
own unit of the kind kept, else in V, or W as mW below 1 W), then its rule, built from `keep` and `at`: "1 mW (same
power as 330 Ω)", "0.574 V (same V as 330 Ω)"; when that needs the project (the other level is taken from the rated
output) it reads as its `short` alone, which for such a choice defaults to the rule ("same power as 330 Ω"). These
words are `levelText`, and what the step names, the saved runs, reports and CSV files say. Every value worked out is
rounded as the other relative values are.

### The analyzer's baseline

When the built-in sequence `analyzer` ("Analyzer baseline", cables only) runs through and its noise and distortion
pass, its readings are saved as that analyzer's baseline, per serial, sample rate and input wiring, with the app (not
the project): the noise on every input range (its noise step runs with `noise.floors` `Every range`), THD and THD+N at
0 dBV, the response's flatness and the crosstalk.

- `GET /api/v1/baseline`: `{baseline, serial, rate, wiring, kept}`. `baseline` is the one for the connected analyzer
  at the rate and wiring in use, or null: `{at, serial, firmware, rate, wiring, project, recipeRun, runs, floors
  {range: {L|R: {flat, a}}} (dBV, 20 Hz to 20 kHz, unweighted and A-weighted), thd {level, inputRange, L|R: {thd, thdn,
  level}}, response {L|R: [min, max]}, crosstalk {L|R}, outputs {outputRange: {L|R: {total, alone}}} (the outputs' own
  noise per output range), settle {range: s} (the inputs' settling after a change to that range), release (s, the
  attenuator's release after the +42 dBV range; null: not within 2.5 s), relock (s, from `POST /api/v1/analyzer/relock`),
  loopbackDelayFrames (the unit's own, fitted from the response's chirp), inputCornerHz, tiltPct, tiltHz (the inputs'
  low corner from the 50 Hz square), crosstalkCurve {LR|RL: {f, db, bound}}, flags (["noise", "thd"]: what failed,
  its step's limit or its mark; the baseline is saved all the same), marks ([{what, read, spec, unit, pass}] against the QA403 product sheet's
  figures with 3 dB to spare: noise −115 dBV, THD −115 dB, THD+N −105 dB)}`. `kept` summarises every one saved for this
  analyzer. The state carries the summary as `baseline`. The unit's figures reach the driver and the measurements: the
  waits after a range or rate change (`analyzer.settle`, `analyzer.relock` on `Measured`), the pop listener's wait per
  range, each run's `analyzer.loopbackDelayFrames` (`loopbackDelayOwn` true when it is the unit's own).
- `DELETE /api/v1/baseline` forgets it (404 `no_baseline` when there is none; 409 `busy` while a run, a
  characterisation or `POST /analyzer/relock` holds the analyzer: its relock figure is what the wait after a change of
  sample rate follows).
- `POST /api/v1/path/measure` `{what: "pad" | "divider", by?}` measures the attenuator after the outputs or the divider
  before the inputs instead of typing it: with that part alone in the loop (the device out, the hookup confirmed so), a
  1 kHz tone at −20 dBV plays on the outputs `path.chan` names (both, or the one; OUT L alone with the impedance jig, as its
  hookup says) and each of those channels' input
  level against the generator is its gain (the wiring's own
  6 dB for balanced outputs into unbalanced inputs taken out; the `path.pad`, `extL` and `extR` already set are not
  applied to the probe, so it reads the part itself). `pad` becomes `path.pad` (the mean of the channels played, as
  attenuation; 409 `not_a_pad` when the loop shows gain), `divider` becomes `path.extL` and/or `extR`, of the channels
  played (the other left as typed). Returns `{what, at, channels, gainsDb, probeDbv, hz, applied}` (`channels` `LR`,
  `L` or `R`: the ones measured; `gainsDb` has those alone), saved in the project as `pathMeasured`. Live mode and the tone between runs stop
  first, as for a run; with no analyzer connected it is 409 `not_connected`, and 400 `drive_unmet` before anything plays
  when the tone is more than the divider before the inputs is rated for (`path.extMaxV`) or than the inputs take, on the
  channels it plays. The check ignores the attenuation of the part being measured, because it isn't known yet. A divider must
  be rated for the whole −20 dBV (one leg's 6 dB less where a balanced output feeds unbalanced inputs), and a gain already
  typed before the inputs counts as typed. `session.loadTol` (%) is the typed load's
  tolerance; results carry `loadTolPct` and the readings give the watts' ± dB.
- `POST /api/v1/analyzer/relock` `{by?}` times this unit's clock relock at the rate in use: the rate is changed away,
  held there 10 s with the outputs silent (since 0.53.0), and back (the driver's wait skipped), then a 1 kHz tone at
  -10 dBV, on the outputs `path.chan` names, on the automatic output range, is read
  (on IN L, or IN R where only the right plays), the readings starting a second apart, until THD+N holds steady: every
  reading showing the tone over at least 10 s within 0.5 dB, the later half's mean within 0.25 dB of the earlier
  half's. The relock is the time from the change back to the end of the first reading of that span. `{rate, relockS,
  steady, readings [{t, thdn, dbv, tone}], waitS}`; `relockS` null (and `steady` false) when it hadn't held steady
  120 s after the change. It is saved with the analyzer's baseline for this rate and wiring (`relock`,
  `relockReadings`, `relockAt`; a stub with `relockOnly` where none is saved yet; a timing that never held steady is
  saved beside them as `relockGaveUp` and replaces nothing; a figure shorter than the one saved for this rate and
  wiring is saved beside it as `relockNotUsed` `{at, relock, readings}` and replaces nothing), and the wait after a
  change of sample rate follows the
  longest figure timed at the rate on `analyzer.relock` `Measured`: 1.5 times it, never under 45 s. 409 `no_tone` when
  the tone never arrived on the input read (the level expected there is -10 dBV less the attenuator `path.pad`
  declares, plus that input's `path.extL` or `path.extR`, less 6 dB where balanced outputs feed unbalanced inputs; the
  generator still plays -10 dBV), 409 `input_limit` when an input read past its limit (the hookup withdrawn), 409
  `not_connected` when the analyzer stopped answering: nothing is saved. It
  is for a loopback with the hookup confirmed (a tone plays): 409 `wrong_bench` when `session.dut` is `device` or `jig`,
  and 400 `drive_unmet` when the tone, less `path.pad` and less one leg's 6 dB where a balanced output feeds unbalanced
  inputs, is more than the divider before the inputs is rated for (`path.extMaxV`) or than the inputs take, on the
  channels it plays. 409 `capture_only` at 384 kHz, 409 `demo` in demo mode. Each is answered before anything plays and
  before the rate changes. The level is checked again just before the tone (400 `drive_unmet`) and before every
  reading (409 `relock_stopped`; the message names the limit), because entering a rating doesn't cancel the hookup's
  confirmation. A settings change that puts the level over while the tone is armed turns the outputs off before it is in force, so
  no recording starts under it, and the call answers the same 409 with nothing saved. An analyzer whose serial number can't be read is refused, 409 `other_analyzer`: without
  it the app can't check that the same analyzer answers after the rate changes. Both changes of rate open the analyzer it started on: when another answers, or one whose serial number can't
  be read, it is closed again, 409 `other_analyzer`, with nothing played or saved and the rate setting as it was. The call takes a minute or
  two and holds the analyzer only: the rest of the API answers meanwhile, other calls that use the analyzer (a run,
  live, connecting, another project, `DELETE /baseline`) are refused 409 `busy`, and `POST /outputs/off` or withdrawing
  the hookup (or a path setting that unconfirms it, or a new confirmation) stops it, the call then answering 409
  `relock_stopped` with nothing saved: it runs under the confirmation it started with, checked again before the tone is
  armed and under the lock its figure is saved under. While its
  tone plays (a reading under way when it is stopped plays to its end), `outputOn` says `relock · 1000 Hz · -10.0 dBV`. A settings change meanwhile (to
  `analyzer.relock` or anything else) never puts a wait after the rate change back while it reads: the readings time
  the clock with none, and the wait the settings ask for takes effect when it ends. Since 0.53.0 the characterisation's
  `rate-wait` step times the same figure, by the same readings, at each of 48, 96 and 192 kHz (see "Characterising the
  analyzer").
- `GET /api/v1/results/noise`, `/results/thd` and `/results/xtalk` then carry `own`: `{what, unit, channels {L|R: {own, above, alone}},
  least, close, same, text, at}`. `own` is what the analyzer itself reads there (noise: its floor on the run's input
  range; THD+N: about, from that floor under the tone's level, its outputs' own noise on the run's output range under
  the generator's level, and its distortion at 0 dBV; crosstalk: its loopback curve at the device's worst point, per
  direction `LR`/`RL`, with `ownIsBound` true where the loopback read nothing over its noise there and `own` is only the
  bound its noise could hide; `directions {LR|RL: {own, ownBound, above, analyzers, couldBe, counted}}` per point, with
  how many counted points lie within the three-times margin (below) of an own counted reading (`analyzers`: partly the analyzer's) and of an own
  bound (`couldBe`: they could be, no more); `close` and `same` follow only from a counted own reading, and against a
  bound `couldBe` is true where the worst point lies within that margin of it), `above` how many dB the
  reading stands over it, `alone` (noise, 1 to 10 dB above) the reading with the analyzer's own taken off as powers.
  `close` is under the three-times margin above it, 20 lg 3 = 9.54 dB [AES17 5.2.11, Table 2 note (1)], the margin
  the DAC standings use (crosstalk too), `same` under 1 dB, each judged on the margin itself; `above` and `least` are
  given to a tenth on the margin's own side of each (9.54 dB exactly is given as 9.6, never 9.5). Null when nothing is saved for the run's analyzer, rate and wiring,
  for other bands than 20 Hz to 20 kHz, for a weighted THD+N, and for the baseline's own runs (those runs themselves,
  told by when they were made, so also in a Save as copy of their project: run numbers start again in each project, and
  a run is set against the analyzer, rate, wiring and gain before the inputs it was measured with in its own project).

## The DAC: a digital source

A digital-to-analogue converter is measured by feeding it codes and listening to its outputs with the analyzer's
inputs. The analyzer's own outputs play nothing then: the signal comes from the computer or from files a player at
the bench plays.

**Signal source** is `dac.source`: `"Analyzer outputs"` (as for everything else, the default),
`"Audio device"` (the computer plays the codes to the DAC named by `dac.device`) or `"Test files"` (the app writes
files and plays them itself, one by one, to this computer's sound output; or a player at the bench plays them when
asked: `dac.player`; the app listens). The `dac` group holds the rest: `player` (`"This computer"`, the default, or
`"I play them"`: who plays the test files, shown when File playback is selected), `conversion` (`"None"`, the default, or
`"Resampled or converted"`: whether that player changes the files before the DAC, by oversampling, sample-rate conversion
or conversion to DSD; shown and used only with test files and `player` `"I play them"`),
`format` (`PCM` or `DSD`), `rate` and `bits` (16 or 24), `dsdRate` (in Hz, DSD64 to DSD1024 in both families) and
`transport` (DoP; not used with test files), `dsdFile` (`DSF`, the default, or `DSDIFF`: the file DSD test files are
written as, shown with the DSD rows), `dither` (`Triangular` or
`Off`), `zero` (what digital silence is: dither alone, all-zero codes, or both), `profile`, `modDither` and `seed` (the
DSD modulator and the dither's seed), `level` (dBFS), `bandEdge` (20 kHz), `capture` (the analyzer's capture rate for
DAC work, 192 kHz; 384 kHz is refused unless the analyzer's own 384 kHz check has passed), `acquisitionS` (seconds a reading lasts), `settleS` (the least time, in
seconds, from a signal starting or the input range changing to a reading, 2 by default, 0 to 30, 0 for no wait; on the
audio-device route the level last seen moving counts too, time already spent counting, and the record starts at least
that long after, later by one acquisition's own overhead; on the test-file route with PCM played by `This computer`
the reading is placed at least that long into its file's signal and after the input range last changed (the
time since the change counted in frames the analyzer has captured since it, which no wait for its relays or gap
between records adds to), each file long enough for every reading the plan takes with the analyzer's wait for its
relays in force and the wait before each (no room for a retake: a reading that overloads has the part played again
on the range up); not offered, and not applied, for files the person plays (`I play them`: their copy of a set can't
be told from a newer one), for DSD test files or the analyzer's own outputs), `checks` (`All`, or
`Rate, level and continuity` for a quicker DAC check), the DAC as described (`fullScaleV`, the maker's full-scale
output in V, 0 when not given; `output`, `control`, `shows` (the one field of earlier versions), `shownFilter`, `shownMode`, `shownFirmware`, `shownRate`, `shownFormat`, `volume`, `supply`, `mainsV`,
`computer`, `warmupMin`, and `inputBits`, `emphasis` and `temperatureC`: see [What is said of a DAC, and the low-level
signals](#what-is-said-of-a-dac-and-the-low-level-signals)), the analysis (`notchQ`, `gateExcessNs`, `gateMarginDb`), and `formats` (the formats a sequence
repeats over: `"44.1k/16, 48k/24, DSD64"`). `GET /api/v1/schema` gives each one's choices, range and help.
Only the demo's two DSD-capable DACs take DSD over DoP, one up to DSD128 and one up to DSD512. DSD to a real audio device
is refused at every rate, because the program can't know whether the DAC decodes DoP. DSD1024 is refused over DoP on every
device. Both refusals are `dac_format_not_offered`. With test files the player decides, so `transport` is not shown or
listed.
`bandEdge` is refused (400 `invalid_setting`) above what the capture reads, 0.45 of `capture`, and with a digital PCM
source also above half the stream's `rate`, the folding frequency. With a digital source the sweeps' To (`tvf.stop`,
`xtalk.stop`) is held below 0.45 of `capture` and, for PCM, below 0.49 of the stream's `rate`, not to the analyzer's
own rate, which such a run doesn't use; on the analyzer's outputs it is held to the analyzer's rate. The limits a
digital source sets (the folding frequency, a digital sweep's To) are checked where a change names the `dac` group
or, for a To, that sweep's own group: a project saved before them still takes changes on its other pages.
`dac.device` belongs to this computer: an exported setup leaves it out, as it does the Generator's file (`gen.file`)
where that is a path on this computer (a template saves `gen.file` but not `dac.device`, which stays with the project).

With a digital source the DAC's own measurements (`dac`, `nmod`, `oob`, `lowlevel`, `jtest`, and `impulse` with test files) run, and so do `thd`,
`noise`, `tvf`, `tvl`, `xtalk`, `imd` and `trend`, as DAC measurements; the others play from the analyzer's outputs
and are refused (409 `dac_source_set`) until `dac.source` is `"Analyzer outputs"` again. With the analyzer's outputs as
the source the DAC's own six are refused, 400 `dac_source_needed`. Continuous mode (the routes under `live`) isn't offered for a digital source (409
`dac_live_not_offered`). `state.dac.silent` lists the measurements in which the analyzer plays nothing under the
settings in force; the window takes its list from there.

**The computer's audio output (since 0.30.0).** On a Mac the program lists the computer's audio output devices and
plays to one itself, with sole use of it. Every write to a device is preceded by a read that sole use is this
program's, and followed by a read-back that is acted on. Before anything changes it refuses a device another program
holds (`dac_device_busy`, condition `sole_use`) or is playing through (`dac_device_busy`, condition `in_use`; the
computer's own alert sounds can hold a device for a moment), one this program already holds (`dac_device_busy`), this
output the computer reports as its own loudspeakers (`dac_path_not_exact`, condition `speakers`: not a DAC to
measure), a device with more than one output stream (`dac_path_not_exact`, condition `format`), an output whose
source reads otherwise than when the hookup was confirmed (headphones pulled: condition `source`), a rate the
device does not offer (`dac_format_not_offered`, the words naming the rates it offers), a device with no integer,
mixable physical format offered at that rate (`dac_path_not_exact`, condition `format`), and one not attached
(`dac_device_gone`); a device is never chosen for the person: none chosen is `dac_device_gone` too. Then it reads the
settings as found whole (rate, physical format, volume and mute of each control that can be set; one that can't be
read is a refusal) and writes them to a restore record, starts the guard, reads again that no program is playing
through the device, takes sole use and reads it back, writes into the record what it will set, sets the rate and
the physical format and reads them, with the format the device's callback takes on every stream (32-bit float, this
computer's byte order, packed, at the rate), until they hold steady for a quarter of a second (at most 5 s; else
`dac_path_not_exact`, condition `rate` or `format`), sets each volume that can be set to 0 dB, the master first, and
every mute off; the conditions below judge the read-back, and any refusal puts the device back first. The samples go
to the device as 32-bit floating point (a code over 2^(bits−1), exact as floats for every word length up to 24),
through a callback in the program's compiled helper that counts the frames delivered, the frames it filled with
silence (an underrun), the overloads the system reports (where the system lets it listen: otherwise "not counted")
and any buffer layout it was not started for (silence written); a play with any of them is not clean. Putting back
(the stream closed, a refusal, the guard after the app was killed, the next start) tries every step whatever the
others did, touches a setting only while it still reads as the program set it (one changed since by someone is left
as it is, and the log says so), never while another program holds the device or plays through it, and gives up sole
use last; what could not be put back stays in the record and is said at once (the `dacNotPutBack` alert), with what
to do by hand. The computer's default output and alert-sound output are read before and after, never set: if either
moved, the `dacOutputMoved` alert says so. What this does not show: the codes are exact as floats; what the system does
after that (a software volume, scaling, a device's own processing) is not known by reading the device, so the path is
not claimed bit-exact until it is shown at the bench. Where the program has no access to the computer's audio devices
on purpose (another system, a self-test, `TIMBRESCOPE_AUDIO_LAYER=off`), `GET /audio/devices` lists none with `words`
saying why, and `dac.source` `"Audio device"` on a real analyzer is refused, 409 `dac_not_built`, as before; where they
were asked for and could not be reached, `words` and `GET /dac`'s `audioWords` say why, `computerPlays` is `"failed"`,
and a run by this computer is refused (never played by macOS's own player instead). In demo mode the source is four
simulated DACs (a sharp filter; a slow filter with a volume control of its own; one that takes DSD over DoP to DSD128
and one to DSD512), attached to the simulated analyzer's inputs, so everything below can be tried with nothing connected.

### The DAC hookup

With a digital source `GET /api/v1/hookup` gives the DAC's checks in place of the analogue ones, and `dac: true`: the
DAC's outputs go to the analyzer's inputs as the Signal path has them, pin by pin (on unbalanced inputs a 50 Ω
terminator on IN L− and IN R−; on balanced ones an unbalanced DAC's return on IN−), and nothing is on the analyzer's
outputs; nothing
else is on the DAC's outputs (no amplifier, loudspeakers or headphones: full-scale tones, signals past full scale
between samples and, for DSD that isn't recognised, a hiss near −50 dBFS are played); the DAC's volume is set to 0 dB
for the session and put back afterwards (with test files: the player's and the DAC's volume at 0 dB, put back by the
person); the DAC's stated output is within the analyzer's inputs, and nothing over ±40 V (peak, DC included) reaches the analyzer except through a divider rated for it; and the app may take sole use of
the device and change its rate (with test files: the player plays each file as written, with no volume control,
resampling or effects, or, with `dac.conversion` `"Resampled or converted"`, the player converts each file before the
DAC, with no volume control or other effects; with `dac.player` `"This computer"`: the DAC is this computer's sound output, set to the
rate and word length on the DAC page, and this computer's volume is at full). Its `key` is
`dac|<source>|<device id>|<PCM or DSD>|<output>|in <inputs' wiring>`, then with test files `|player <dac.player>`,
`|converts` when `dac.conversion` is `"Resampled or converted"`,
`|ext <dB before IN L> <dB before IN R>` where a gain or divider before the inputs is set (`path.extL`, `path.extR`: a
DAC's readings are scaled for it, as an analogue run's are, and a check says it), `|fs <volts>` when `dac.fullScaleV` is given (the value in volts, always with a decimal point: `|fs 2.5` for 2.5, `|fs 2.0` for 2), and `|demo` in demo mode
(`dac|Audio device|sim-slow-filter|PCM|Unbalanced|in balanced|demo`; the test files' device id is `test-files`:
`dac|Test files|test-files|PCM|Unbalanced|in balanced|player This computer`): changing the source, the device, the
format family, `dac.output`, the analyzer's input wiring (the Signal path's), who plays the test files, the gain or
divider before the inputs or `dac.fullScaleV` makes the confirmation lapse, as each is stated in the checks. Like every
hookup key, it ends in the mark of the open project ([The hookup check](#the-hookup-check)). A DAC check counts for later runs only
with the same `dac.player` (one saved from before the setting counts as `"I play them"`) and the same `dac.conversion`
(one saved from before the setting counts as `"None"`). It is confirmed as any hookup is
(`POST /hookup/confirm` with the checks, the key read and `by`), and nothing plays to a DAC without it: 409
`dac_hookup_not_confirmed`.

### The DAC check, and what GET /dac says

`POST /api/v1/dac/check` `{show?}` → `202` with the job: the `dac` measurement, as `POST /run` `{measurement: "dac"}`
would start it. It plays a quiet 997 Hz tone on the left alone, then the right (the guided check, each read on its
own input), the rate-check tone, a ladder of levels up to full scale, digital silence as `dac.zero` says, and with
`dac.checks` `All` the word-length signals; from them it finds L1 (`l1Dbfs`, the maximum input level, dBFS: a ladder
step above a channel's L1 that could not be read leaves it standing, with a note) and L2
(`l2V`, the maximum output level, V RMS), the gain (`gainDbVfs`, dBV against full scale), the DAC's clock against the
analyzer's (`ppm`, `driftPpmPerS`), and the path checks. Every other DAC measurement needs a DAC check in the project
for the device and format in force, or the `dac` measurement before it in the same job: 409
`dac_not_checked` otherwise (another DAC's, or another format's, L1 and L2 are never this one's). A check counts for
the device, the format, the analyzer it was made on (simulated or the bench), the output used (`dac.output`) and, for
test files in demo mode, the simulated DAC that played them; where the project holds a check for the device and
format made otherwise (on the other output, in demo mode or not, with another simulated DAC), the refusal and
`checkedWords` say how it was made. The same 409 answers, naming the checks, when the latest
such check failed a path check other than word length (the read-back, rate, level, continuity, channels, DSD decoding or
de-emphasis), until the DAC is checked again. A recalculated check that could not read every part as it was played (a
`checks` entry with the id `part.unreadable`) and failed no such path check is passed over here, as if it were not in the
project; a refusal then names it ("Run r0007 is a recalculation in which a part could not be read as it was played, so it
does not count."). A word length the check found is carried, not refused; none is carried
from a toggle check that did not find it (`figures.bitsInUseFound` false) or where a channel's later toggles are what
a shorter word's dither explains (`ditheredFrom`); a `cannot tell` carries none, whatever its doubt: later runs dither
at `dac.inputBits` or the format's width.

A DAC run, whatever starts it, first switches the analyzer to `dac.capture` (the change is said with the run, its
raw recording's `captureSwitched {fromHz, toHz}`), then opens the device and holds it for the session: sole use taken,
its volume at 0 dB, its settings as found written to a restore record, a guard process watching that puts them back if
the app dies. A refusal from the device comes before any job starts, and the capture rate is put back: 409
`dac_device_busy` (another program has it), `dac_device_gone` (not attached), `dac_path_not_exact` with `condition`
(`rate`, `format`, `volume`, `sole_use` or `transport`: the one that didn't read back as set), 400
`dac_format_not_offered` (DSD to a device without DoP). The held device is read back again before each run starts
on it, before every signal is played and at the end of every reading: one that no longer reads back as opened (sole
use lost to another program, or its rate, format or volume changed) is refused with the same codes and `condition`
(sole use lost is `dac_device_busy`), one that can't be read back at all is refused too (nothing then shows that sole
use, rate, format and volume still hold), and the read-back saved in the run's record at the start is the one judged
there; and a change the device announced since it was opened is refused
`dac_path_not_exact` with words naming it; nothing more plays on it, and a refusal before a run gives the device back.
While it plays, the job's `progress.playback` is `{device, seconds, underruns}`. A Stop (`POST
/api/v1/jobs/{id}/cancel`), `POST /api/v1/outputs/off` or withdrawing the hookup stops the stream the job plays to the
DAC at once (in demo mode, the simulated DAC's feed), not after the capture under way. `POST /api/v1/dac/release` gives the device back (stream stopped and closed, rate, format, volume,
mute and sole use as they were found, the restore record removed): `{released, device, restored, dac}` (`released`
false when nothing was held). Quitting gives it back too, and so does choosing another source, switching demo mode or, since 0.59.0, creating, opening,
copying, closing or deleting a project;
another device or format gives the held one back when the next run opens its own. A restore record left by a session that died is applied at the next start (the `dacRestored` alert says so); one
for a device not attached is saved, in `restorePending` (each `{deviceId, deviceName, made, why}`), until it is, or
until it is dismissed: `POST /api/v1/dac/dismiss` `{device?}` (the `deviceId`; left out, every one) removes the records
without putting anything back and answers `{dismissed: [device ids], dac}`. A record another running session holds (its
`why` says so) is never dismissed.

`GET /api/v1/dac` (and `state.dac`): `{source, route, demo, devices, device, open, heldSince, heldDevice, readback,
soleUse, computerPlays, checks, checkedAt, runId, l1Dbfs, l2V, l1Why, l2Why, gainDbVfs, gainDbVfsByChannel, compressionFs, ppm, driftPpmPerS,
dsdOffsetDb, sacdV, l1DbSacd, l1DbSacdRunId, profiles, restorePending, silent, sentence, format}`. `format` is the
format selected, from the settings, held or not and checked or not: `{family: "PCM"|"DSD", rate, bits, words}`
(`rate` the PCM sample rate or the DSD rate in Hz, `bits` the PCM word length, null for DSD, `words` as
`"PCM 48 kHz 24-bit"`, `"DSD64 (2.8224 MHz) over DoP"` or, with test files, `"DSD64 (2.8224 MHz)"`).
With test files the words name no DoP, because the player decides how the DSD reaches the DAC. Before 0.79.0, `words` said
"over DoP" there too.
`checks` are the last DAC check's path checks for the device and format in force,
each `{name, word, detail, figures}`; `checkedWords` says so when there is none, and `words` when the route isn't built.
`readback` is what the held device reports (`{rate, physical, integer, width, volumeDb, unityDb, muted, soleUse,
transport}`), null when nothing is held. `computerPlays` says how this computer plays test files (`device`, `system`, `failed` with `audioWords`, or
`simulated`). `GET /api/v1/audio/devices`:
`{devices: [{id, name, transport, channels, rates, formats, volume, mute, dop, about, transportAllowed, default?, inUse?,
heldElsewhere?}], source, demo, default?, words?}` (the last four keys of a device, and `default`, on a real analyzer
with the computer's devices; `words` where it has none).

**The four words.** Every path check ends in one of `confirmed`, `not shown`, `cannot tell` or `failed`, exactly those
strings, never "passed". The checks:

- `rate`: the rate-check tone's image 100 Hz above it, where a converter at the signal's rate puts it, measured on every
  driven channel. Each channel is compared with the first of the run's 997 Hz tones that drives it.
  - It is `failed` if an image is well above the noise where a converter at another rate puts it, even if the expected
    image is there too. `figures.displaced` lists those places.
  - It is also `failed` if a line is at a frequency where no standard rate gives an image, and that line is stronger
    than the expected image or the expected image is missing. `figures.unexplained` is then true. If the expected image
    is there, `reason` is `line-unexplained`, and the text says that the path resampled to some other rate or another
    signal is present. If it is missing, `reason` is `image-filtered`, and the text names the strongest other line.
  - If no expected image is seen and the line taken for an image is on a multiple of the USB frame rate, the text says
    that it may be a USB frame-rate line, and `figures.usbLineHz` is that line.
  - It is `cannot tell` if the expected image is there and a weaker line above the noise is elsewhere above half the
    rate, at none of the other rates' image places. The text names that line.
  - The products of the tone and its images that an analogue stage makes (at k × the rate ± h × the tone, h from 0, a
    multiple of the rate itself, to 5) are expected beside the image and are neither.
  - Some lines are USB frame-rate lines, not the DAC's, and are not taken for an image: a line within 100 ppm of a
    multiple of the USB frame rate (1 kHz; the USB lines are on their own clock) that is less than 10 dB above the
    stronger of the lines at the multiples either side, or one at a multiple of 8 kHz that is less than 10 dB above the
    stronger of the lines at the multiples of 8 kHz either side. If such a line is at another rate's image place, the
    text names it and `figures.displacedLeftOut` lists it.
  - If the expected image is seen, a line on a USB multiple at another rate's image place counts as a resampled image
    only if the expected image, carried over by the same converter, is beside it (at its mirrored place, within 10 dB of
    the level that the image's ratio to the tone gives). Without it, a line that is above the multiples beside it gives
    `cannot tell`: the text names both places, and `figures.usbLineHz` is the line.
  - A confirmed rate does not show the converter's own rate. The summary of the run and the summary of the procedure both
    say so.
- `level`: the full-scale output against the maker's figure and earlier runs.
  - A run with no ladder takes each channel's L2 from a 997 Hz tone it played at the earlier run's L1, measured as L2 is.
    Such runs are a Level & distortion run, the level sweep (`tvl`, from its 0 dB step) and the compression sweep of
    Out-of-band tests (`oob`, only where L1 is one of its two levels), among others.
  - This run's levels are taken as a break in the stream left them and before the clock's gate (the path checks are
    exempt from it; the run's record still holds no L2 that the gate showed as a dash), so only a break withholds one.
  - Against the same DAC's earlier run, a level within 0.05 dB of it is `confirmed`. One further off but within 0.3 dB
    (three times the 0.1 dB that a reading repeats to over minutes) is `cannot tell`, and the text says that it can't be
    told from the reading's own spread. Only one past 0.3 dB is `failed`. The gain at a linear drive is judged against
    the earlier run's in the same three zones.
  - It is `cannot tell`, and the text says so, if there is no L2 of this run to compare with an earlier run's L2 (with the
    reason that this run has none). The same applies if L1 moved more than 0.5 dB from the earlier run's and no gain at a
    linear drive was compared, because a gain change before a limit in the path leaves the output at L1 as it was.
  - In a run with no ladder, the tone's level is corrected for the input range of the earlier L2 (the record's
    `l2BasisRange`) by the characterised step between the two ranges, which the text names (`+0.4 dB correction for the
    characterised step between the +6 dBV and +12 dBV input ranges`). If that step is not characterised, or the earlier
    check (of an earlier version) did not save its input range, the text says so. A level within the limits is then
    `cannot tell`, not `confirmed`, and that channel's `earlierOk` is null (reasons `range-step-unknown` and
    `range-not-saved`).
  - In a run with its own ladder, the same applies to the input ranges of the two L2 values (`dacLevels.l2BasisRange`)
    and of the two gains (`gainBasisRange`; `gainOk` for that channel is then null).
  - `figures.makerOk` and `figures.earlierOk` cover both channels. They are false if a channel is outside the limits,
    null if a channel was not compared, and true only if every channel was compared and is within the limits.
- `word length (toggle)`: whether the low bits arrive, by toggling them one at a time.
  - `figures.bitsInUse` counts a bit only if the noise of its recording rules out a shorter word with TPDF dither, which
    keeps the toggles' mean. `figures.lastToggleSeen` is the last toggle seen to fall, counted as a bit or not. So with a
    noisy analyzer a clean path can show fewer bits than it toggles and is `cannot tell`.
  - If a channel's later toggles are what a shorter word's dither explains, `figures.channels.<ch>.ditheredFrom` names
    the bit. The bits in use are then only those before it, even if a later toggle fails, and `figures.bitsInUseFound` is
    false.
  - `figures.bitsInUse` is therefore the width that the noise proves. `figures.bitsByCriterion` is the count by the
    criterion of AES17 6.7.3 b alone, the toggles' fall, and `figures.bitsByCriterionFound` is true if that count was
    found on every channel.
  - The reading "Bits in use (toggle, narrow band)" gives that count wherever it was found. If it is more than the width
    that the noise proves, a note says that the noise proves only the narrower width, because a path dithered to that
    width would measure the same, and the word is not `confirmed`. If the two counts are the same but one channel's count
    is only a lower limit, the reading has the bound `">"`, and a note gives the count for each channel ("L: at least 21
    bits, R: 21 bits").
  - `figures.channelsPlayed` lists the channels the toggles were played on. A count from one channel alone is that
    channel's (the reading's `channel`), and the text says that the other was not tested.
  - The toggle's tone is at a quarter of the rate, which at 48 and 96 kHz is a multiple of the USB frame rate (12 and
    24 kHz), whose line is on its own clock. If the tone is within 3 bins and 100 ppm of such a multiple, the line there
    is measured in the same check's recordings without a tone (`zero`, `zero:codes`). A toggle's fall outside 3 to 9 dB,
    or a toggle that is missing, is then `cannot tell`, not `failed`, if the line and the bin's noise together could
    explain it, and no bit is counted past it. A toggle is also not counted if it would be less than 10 dB above the
    noise in its bin after that line is subtracted, because the line alone could look like the toggle (`cannot tell`).
  - `figures.usbLine` `{hz, dbfs, read}` then gives the multiple and the strongest line measured there (`dbfs` null and
    `read` false if no recording without a tone was played). `figures.usbNote` says that the toggle's bin may include
    that line, in the detail and among the notes of the reading "Bits in use (toggle, narrow band)", a dash included.
- `word length (sub-LSB tone)`: whether the low bits arrive, by a tone below one bit. The sub-LSB tone, here and in the
  dither check, is measured on each channel against that channel's own full scale. This is the gain at a linear drive if
  the DAC check measured it (`gainDbVfsByChannel`), else this run's −20 dBFS tone, else its L2 plus the distance of L1
  below 0 dBFS (L2 is the output at L1; not used if L1 is only a bound), else that channel's figure in the run's other
  reference tones. If a channel has no full scale of its own, the other channel's is not used. Its `way` is `level not
  known`, never `clean`, and the word is `cannot tell`.
- `word length (dither)`: whether the low bits arrive, by dither.
- `continuity`: no dropout, repeat or splice.
  - `figures.byBlocksAlone` lists the records in which nothing else (pilot tones, predictor or periods) could show a slip
    of one frame. `figures.slipByBlocks` lists every record whose quoted smallest slip rests on its block check. For each,
    the text names the places it tried, none within half a block of the blocks' ends.
  - If the block check did not read a record's ends, `figures.parts.<label>.unreadS` is `[start, end]` in seconds, and
    the text and the record's row in the evidence say so, unless pilot tones time the whole stretch.
  - If the check is `failed`, the text also names the records that were not judged.
  - The text says that the pilot tones give the clock's rate only at the start and end of a record. A clock that moved
    between them and came back is not detected, and the drift is assumed to be steady.
  - A record that could not show a slip of one frame keeps the word from `confirmed` (`figures.notTimed` lists those that
    nothing could time at all), except a record that the program does not time. That is one played with no pilot tones
    around it whose tone on every driven channel is over 0.45 of the rate (the rate-check tone, a 44.1 kHz sweep's 20 kHz
    point) or too weak to time by its block check (a predicted scatter between blocks over 10 ns), or a DSD record with
    no tone (`dsd:zero`, `dsd:silence`: pilot tones around a DSD stream are not built). It is named in the text and in
    `figures.setAside` (and its part's `setAside`) and does not hold the word.
  - A DSD record is checked for a slip of 16 DSD samples, not of one. On the audio-device route, 16 samples are one DoP
    frame, the smallest unit that DoP can drop or repeat. A run of test files
    is checked for the same 16 samples, and its text names no DoP: the files' player decides how the DSD reaches the DAC.
    `figures.parts.<label>.frameS` is that frame in seconds and `frameDsdSamples` is 16. Its `periods.<ch>.oneFrameTimes`,
    how far a slip of one frame would be above what the period comparison flags, is for that frame too, with
    `oneDsdSampleTimes` beside it for one DSD sample.
  - `smallestSlipS`, for any record, is the smallest slip that this comparison detects in the record. The program finds it
    by trying slips at several places in the record, working out the reference again each time. It is null if no slip of
    up to half a period is detected.
  - If a DSD record's block check could not tell only because its smallest slip was more than one DSD sample but not more
    than 16, and nothing else was flagged, that slip is taken as shown and `blocksOverOwnFrame` is true. The text names the
    DSD records checked in this way.
- `channels`: left is left.
- `dop`, for DSD: each channel's decoded tone against that channel's own PCM full scale, found as in `lock and switching`.
  - Full scale is measured in two cases: from this run's `pcm:t0` if it was played (withheld, and the detail says why, if
    that recording can't be read or its tone is not above its noise), else from that channel's own L2 if L1 is full scale
    (the record's `l2VByChannel`; the run's one L2 only if the record has none by channel).
  - Without either, full scale is not measured and `figures.channels.<ch>.fullScaleMeasured` is false. It then comes from
    the gain that the DAC check measured at a low level (`gainDbVfsByChannel`; the text gives the level and the input
    range of that measurement from the record's `gainSource` `{part, levelDbfs, inputRange}`, and says so if the record
    does not have them), else from L2 plus the distance of L1 below full scale (L2 unchanged if L1 is not known), else
    from `dac.fullScaleV` as entered, else from what that channel shows in the run's other PCM parts.
  - If full scale was not measured, a tone at the expected level is `cannot tell`, not `confirmed`, because a DAC's output
    at full scale can be lower than its gain predicts.
  - The DAC check's L2 and gain are corrected for the input range of the DSD tone by the characterised step between the
    two ranges. If that step is not characterised, or the check did not save its range, the word is also `cannot tell`,
    and `figures.channels.<ch>.rangeWhy` has the reason code. The same applies to the sub-LSB tone and the gain.
  - The tone's level, noise and THD+N are each compared and reported separately, the last two with the stream's own
    figures. The tone is "locked" only if it is at its expected level. If the noise is above the stream's own and the run
    played `dsd:silence` or `dsd:zero`, `figures.channels.<ch>.floors` gives beside it the noise floor measured with each,
    `{record, floorDb, floorDbv, rangeDbv, sumDb, overSumDb}` (dB re the decoded tone, dBV, and the stream's own noise and
    that floor added as powers), without changing the word.
  - `figures.judgedOn` names the recording that was judged. The run's other single DSD tones at or below 0 dB SA-CD are
    checked for lost lock (`figures.lockLookedAt`), and so are the further recordings of each tone, the one a range up and
    the first range again, overloaded ones left out (`figures.lockLookedAtFurther`). A burst of hiss in any of them, or no
    decoded tone or the tone in a hiss in one at −20 dB SA-CD or over, is in `figures.lockLostElsewhere` and fails the
    check.
- `lock and switching`, for DSD: the lock on the DSD stream, and the level of the decoded tone against PCM full scale. Its
  text says which of the sources of full scale above was used. `dsdOffsetDb` is worked out from the same figure, and the
  procedure's `record.pcmFullScale` has it by channel, `{v, measured, from}`.
- `readback` and `bit for bit`, where they exist.
- `de-emphasis`, in a converter's frequency sweep, on either route.

Only `failed` says the path is wrong; `not shown` and `cannot tell` say what the run could
not see, with the reason in `detail`. Beside the word, a check records why it is not `confirmed` as a
short stable code, `reason` (for example `no-loopback`, `not-on-grid`, `under-noise`, `slip`), and each member's own in
`reasons` (by channel, part, record, or reading and channel: `{"L": "moved"}`, `{"k1H3:t1|R": "under-noise"}`); a
confirmed check has neither, and a run saved before reasons were recorded has none (the window then says "reason not
recorded"). The word,
`detail` and `figures` stay as the producer made them; what each code means for the readings and what to do is
dac/names.py `REASONS`. The analyzer's own margin and continuity say their members in counts in `detail` ("212 of
240 figures are not three times clear of the analyzer's own: …"); the figures themselves are in `figures.standings`
and `figures.parts`. In a result's `checks` they come out as `ok` (confirmed), `warn` (not shown, cannot tell) and
`bad` (failed), each with its `reason` where it has one; the run's own checks carry an `id` (`stream.slip`,
`stream.glitch`, `procedure.failed`, `reading.limited` with its `reading` and `channel`, `dac.mute`, `clock.gate`,
`not.built`, `part.unreadable`, `part.left`) and their `reason`; an analogue run's checks carry `reason` beside
`outcome` where the outcome is not confirmed. Every DAC result carries the sentence of what was checked: "path checked for rate,
word length, level and continuity" (with test files: for rate and word length only, as a player's volume or equaliser
passes every measured check; with `dac.conversion` `"Resampled or converted"`: "The player converts the files: the path's
sample rate and word length are reported, not judged").

If the block check flagged a record, the run lists that record in `record.broken` (a step in time) or
`record.glitches`, with `words` and `flags`. Each flag has `kind` (`slip`, `gap` or `glitch`), `block` (from 1),
`levelDb` and `stepS` (null where the check gives none). Runs made with 0.61.0 or earlier have only `words`.

**A player that converts the files** (`dac.conversion`, test files played by a person): `rate`, the three word-length
checks, `dop` and `lock and switching` are reported and not judged. Their `word` is `not shown`, their `reason` is
`player-converts` and `figures.converting` is true. Their other figures are unchanged. The window shows "not judged",
and in the result's `checks` they are `ok`. Their `detail` gives what was measured (levels, lines, noise) and nothing
about what the DAC received. The check still fails if the rate-check tone does not come through, or if a DSD tone
comes out as hiss or not at all (`reason` `dsd-hiss`). `rate` then uses the run's first 997 Hz tone as the reference for both
channels. `dop` and `lock and switching` use only the first capture of each DSD tone, and `figures.lockLookedAtFurther`
is empty. "Bits in use (toggle, narrow band)" is a dash, not a lower bound.

In `continuity`, a record whose block check failed is `cannot tell`, not flagged, if the player can explain every one
of its flags. The player can explain a flag in two cases: (1) its level change and its time step are both within what
the other lines and the noise in that record can cause; (2) it is a level flag in the record's first or last block,
with a time step below one frame and a level change of 1 dB at most, or of the limit in case 1 where that is larger
(the player's filter settling). `reasons` gives `player-tones` for such a record, `figures.playerTones` lists them,
and the run's own check (`stream.glitch`, `reason` `player-tones`) keeps and flags the readings that use the record. A
record with any other flag fails the check as usual. Each record tested in this way has `blockMoves` in
`figures.parts`: `levelDb` and `stepS` (the bounds, twice what one block can be off), `ratio`, `channel`, `toneDbv`,
`near` (the lines close to the tone, `hz` and `dbv`), `lineHz` and `lineDbv` (the strongest other line) and `noiseDbv`
(dB re 1 V RMS).

With `"None"`, a record fails if the period comparison finds blocks that differ. With a converting player, that alone does
not fail it. The check fits two things to the difference of the two periods: what a slip would leave, and an offset that
drifts or steps. The fit covers 5 cycles of the lowest tone, and at least 5 ms, on either side of the blocks. The fit samples
places where the slip could lie and refines around the best one.

- **A change of the DC offset.** The part that only an offset can explain is subtracted first. A block that then no longer
  stands out is not flagged. The record then has `periods.<ch>.dcChange`: `volts` (the later period's offset less the earlier
  one's) and `atS` (the places where it may lie), and `notes`, the sentence that its row shows. A change of the offset alone
  does not fail the record. The fit also looks for a slip beside it. If it finds a slip that could be 100 ns or more, the
  record fails. If it finds none, but the noise could hide a slip of 100 ns, the record is `cannot tell` (`small-departure`),
  and its row says so.
- **A step of the DC offset in the splice search.** An abrupt step also trips the search for splices. It does not fail the
  record if all three of these are true: (1) the offset changes from one level to the other within 16 samples; (2) a fit over
  5 cycles on either side rules out a slip of 100 ns or more beside it; (3) the search finds nothing else.
  `predictor.<ch>.dcSteps` then lists the steps, each with `volts` and `atS`, and `notes` has a sentence for each. A step in
  the first or last cycle of the tone still fails the record, because there is too little signal to fit.
- **A slip.** The record fails if a slip of 100 ns (`PERIOD_SLIP_FAILS_S` in `dac/pathcheck.py`) or more could have caused
  the remaining difference. The limit is a time, not a fraction of the file's frame, because the length of a disturbance does
  not depend on the sample rate. It is less than one transport frame or sample of any stream a player sends today (0.33 µs
  for DSD2048 in 32-bit frames or PCM at 3.072 MHz).
- **Anything else**, such as a short burst of noise, is `cannot tell`. `reasons` gives `small-departure` for such a
  record, its part has `smallDeparture` true and `figures.smallDepartures` lists these records. They do not fail the
  check, so later DAC measurements are not refused.

Every record of one steady tone is searched for a lasting shift, unless the player's own tones disturb its blocks. After a
slip, the tone comes earlier or later from there on. A shift of 100 ns or more fails the record, whether or not a block is
flagged: a slip in the middle of a record of two periods changes most of its blocks, so none stands out. A smaller shift
fails a record that has a flagged block, and makes any other record `cannot tell` (`small-departure`), because a clock can
shift that much without losing a sample. In the first and last 20 ms, a shift of less than 100 ns does not count, because a
changing offset there looks the same. The period comparison alone never fails a record for a slip of less than 100 ns, such
as one DSD1024 bit (22 ns).

**What a confirmed record could have shown.** A record in which nothing is flagged is `confirmed` only if it could have shown
a slip of 100 ns: by its periods (`periods.<ch>.smallestSlipS`) or by the test for a lasting shift (`wouldShowS`), on at
least one channel. Otherwise it is `cannot tell`, `reasons` gives `slip-unseen`, its part has `slipUnseen` true and
`figures.slipUnseen` lists these records. The row gives the smallest slip that the record could show, and why the test for a
lasting shift could not be made. Records of quiet tones or of several tones are often in this list. With `"None"`, the limit
is one frame of the file, as before.

With `"None"`, every flagged block fails, and none of the following fields exist.

- `periods.<ch>.slipS`: the slip, in seconds, that fits the flagged blocks best. It is null if no slip can cause so large a
  difference, or if the signal has no steady tone (an impulse, a gated tone). The record then fails.
- `periods.<ch>.slipMostS`: an estimate of the largest possible slip: the slip found plus four standard deviations of the
  fit's noise. The record fails if it is 100 ns or more. With several tones, all of the remaining difference counts as a
  slip. In 1,588 seeded records of two periods with a slip of 60 to 250 ns, at 0 to −20 dBFS, `slipS` was within 3.4 ns of
  the slip, on either side. `slipMostS` was up to 11 ns above it and at worst 1.7 ns below it, because the clock also moves
  between two periods. A record with a slip just over 100 ns can therefore still be `cannot tell`.
- `periods.<ch>.frameS`: one frame of the file, in seconds (16 DSD samples for DSD).
- `periods.<ch>.judged`: `failed` or `cannot tell`, on a channel with a flagged block or a lasting shift of less than 100 ns.
  It is also `cannot tell` on a channel whose flagged blocks a change of the DC offset explains, if the noise there could
  hide a slip of 100 ns or more beside the change.
- `periods.<ch>.lastingShift`: `{"available": false, "why"}` if the test could not be made (the signal is not one steady
  tone, or the record is too short: at least 20 other places are needed), else `available` true with these fields:
  - `shifted`: whether a lasting shift was found. A step in the tone's timing counts as a shift if it is more than 6 times
    the largest step that the same fit finds elsewhere in the record. The timing is read in pieces of about 10 ms, and a
    clock's offset and drift are fitted with the step.
  - `shiftS` and `atS`: the step found, positive if the signal comes later after it, and its place in the record, whether or
    not it counts as a shift. The size of the step can be wrong by whole cycles of the tone.
  - `second`: `shiftS` and `atS` of another step elsewhere in the record, or null. The two are then fitted together and held
    against the places away from both. The larger of the two decides. Two steps less than about 30 ms apart count as one
    step, the sum of the two. If they cancel each other, this test does not find them, but the period comparison still can.
  - `times` and `places`: the ratio of the step to the largest step elsewhere, and the number of other places.
  - `wouldShowS`: an estimate of the shift that is found in most cases, wherever the slip could lie (in the middle nine
    tenths of a record without a flagged block). It is null, and `why` gives the reason, if the timing could not be read at a
    place where a slip could be.
  - `at`: the step fitted at the first flagged place, `{atS, stepS, wouldShowS}`. If the disturbance could be in either of
    the two periods, both places are listed, because the comparison shows only that the periods differ. The times in
    `flagged` are those of the later period.

Simulated trials with fixed random seeds counted how often the verdict on a record is wrong.
`tests/test_converting_player_trials.py` repeats a part of them. The records had noise, an offset drift and a clock like
those of real recordings. They were 0.5 to 10 s long and held a 997 Hz tone at 0 to −20 dBFS, and the shifts lay in the
middle nine tenths.

| Added to the record | Records | `failed` | `cannot tell` | `confirmed` |
|---|---|---|---|---|
| no slip | 5,000 | 0 | 0 | 5,000 |
| a shift of 22 ns | 1,000 | 519 | 481 | 0 |
| a shift of 50 ns | 1,000 | 688 | 312 | 0 |
| a shift of 105 ns | 1,000 | 1,000 | 0 | 0 |
| a shift of 709 ns | 1,000 | 1,000 | 0 | 0 |
| an abrupt step of the offset, 0.1 to 3 mV | 480 | 0 | 45 | 435 |
| such a step with a shift of 105 or 709 ns within 3 ms of it | 960 | 960 | 0 | 0 |

A shift as large as `wouldShowS` was found in 1,193 of 1,200 records.

Below −20 dBFS the noise hides more. With this noise, records of 2 s at −30 to −60 dBFS without a slip were all `cannot tell`
(500 at each of four levels), because they could not show a slip of one frame. A shift of 105 ns failed all 200 records at
−30 and at −40 dBFS and none at −60 dBFS, where all read `cannot tell`. A shift of 709 ns failed all 200 at each level.

Shifts near the start or end of a record are more likely to be missed. Of 120 records each at 0 to −20 dBFS, a shift of 105
ns was missed (`confirmed`) in 74 records at 0.25 ms from the start or end, in 33 at 2 ms, and in none at 3 ms or more. A
shift of 709 ns was missed in 10 at 0.25 ms, in 4 at 1 ms and in none from 2 ms on.

Every reading named after a clause has the departure "the player converts the files before the DAC, so this is a
reading of the player and the DAC together", so none is named "AES17" alone. Texts that otherwise say "the DAC's rate"
say "the file's rate". The DSD filter's response and 3 dB point (`dsdFilter`, `dsdFilterCut`) are withheld, with the
reason. The run's record has `playback.conversion` and a note, its presentation a `pageNote`, and its CSV the lines
`Player conversion` and `measured through`. The word length measured through such a player is never used as the DAC's
in later runs.

With `dac.conversion` `"None"`, a rate check fails with the `reason` `image-filtered` if it detects no image and the
strongest other line is not at the image frequency of any PCM sample rate. With either setting, it fails with
`nothing-through` if neither the rate-check tone nor the reference came through and another line was detected above
half the sample rate; with no such line, the check fails with the same words and no `reason` in the run's record.

### A DAC result

A DAC run's results are the generic DAC result (see [The analyzer](#the-analyzer) for how they are drawn and saved):
`generic: "dac"`, `summary`, `checks`, `channels` (`L`, `R`: the headline figures by key, null for a dash),
`graph.views`, and `dac`: `{route, device, format, procedures, results, paths, record, clock {ppm, driftPpmPerS,
sigmaNs, leakageDbc, gate, fromPart, label}, sentence, headline, l1Dbfs, l2V, gated, pathsWords, repeat,
channelBounds}`. `results` holds each procedure's `{procedure, readings, series, checks, record, summary}`.
The `view` of each series is the name of its view under `graph.views`. In a run saved by an earlier version, a series that
has its own view because of its units can still have the name of the original view. A reading
is `{key, label, value, unit, channel, bound, reason, standing, interval, named, departures, notes}`, with
`vectorRange` beside them on a verified harmonic near the analyzer's own (below): a number, a bound
(`bound` `"<"` or `">"`) or a dash (`value` null, `reason` saying why), never anything else. A procedure not built yet
is a dash "not built yet". `record` is what the run was: route, device, format, dither and seed, every signal's
description and digest, test levels, band and weighting, capture rate, ranges, the path checks' words, the answers
given (`dac.shown*`), the DAC's settings and power as described, the clock, departures from the standard by clause
(not for a reading that was withheld because of a break in the stream or replaced by a dash because of the clock. For
such a reading, departures in the signal played, such as a missing dither or a wrong level, go into `notes`, unless
another reading already has them. The others are dropped), `notes` (sentences on how the run was analysed. One of them
says that a reading was compared with an L2 from a DAC check of an earlier version, which did not save its input range.
That reading then departs from AES17 5.2.11), L1 and L2. It also carries `emphasis` (`dac.emphasis`, "Not stated" when not given), `temperatureC` (null when not
stated) and `warmUp` `{statedMin, timed: false}` (as stated: the program does not time the warm-up yet); the DAC's
input word length as `inputBits` (`dac.inputBits`, only when stated) and `bitsInUse` (the 6.7.3 toggle's figure from
the last DAC check, the bits it showed in use, only where that check found them, `confirmed` or
`failed`), which AES17 5.1.3's departure is judged against; `gainDbVfs` and
`gainDbVfsByChannel` where a DAC check measured the gain, with `gainSource` `{part, levelDbfs, inputRange}` (the tone it
was measured with: the −20 dBFS one, or the ladder's lowest step if that one could not be read) and `gainBasisRange` (the
input range the gain applies to), the check's own or carried from the last check for the
device and format into every later run (full scale in volts, beside every dBFS level, comes from it, as the window's
does, else from L2 raised by L1); and in each part's `points` the remainder spectrum's averaging at the band sums'
default block: `remainderPoints`, `remainderBlocks`, `overlapPct` and `effectiveAverages`. A procedure that reads a
narrow band of that part in longer blocks (fewer of them: AES17 6.3.6's and 6.5.1's bands, X13's and X16's products)
names them in its own record's `remainderBlocks` `{part: {channel: [block, ...]}}`, as do K1 and K5 for a short
record whose low-pass sum from 20 Hz reads the remainder in longer blocks than the default, and the part's `points` then
carry `ownBlocks`, a list of `{procedure, remainderPoints, remainderBlocks, overlapPct, effectiveAverages}`. Each
part's `points` also carry `lowpassBlock`, `{remainderPoints, remainderBlocks, overlapPct, effectiveAverages}` of the
block the low-pass sums from 20 Hz (THD+N, dynamic range, idle noise) read a short record with, where it is not the
default block, else null; the report and the window say it once, in words. A
procedure that sweeps (response, phase between channels, THD+N vs frequency, crosstalk, gain non-linearity,
images) saves its sweeps in its own record's `sweepCoverage`, one entry for each channel, level and driven direction
(`{clause, channel, keys, step, edge, rate, refHz, fixed, mostDb, slackDb, also}`, `keys` each point's reading and
its point, in Hz or, for a level sweep, dB re L1); the clause's coverage is judged on the points whose readings stand as figures, at the procedure's
end and again after the clock's gate, and a reading that falls short of it departs and is named by the method. A sweep
reaches its ends within 0.05 %, AES17's accuracy for a generator's frequency. The level that a clause sets (the steps of
a THD+N level sweep, the −60 dB tone of dynamic range, the −20 dB polarity signals, and those of gain stability, the tone
pairs, noise modulation, phase, images and overload) must be met within 0.01 dB, AES17's accuracy for the level of a
digital generator. Both the stated level and the actual level of the signal must meet it, on each channel. A signal
without a stated level does not meet it. For gain non-linearity and low-level noise modulation, the program uses the
levels that were sent, not the nominal levels of the steps. Signal modulation noise's tone, −5 dBFS, has no stated level
in the plan. The program uses the actual level of the signal. If that is not known, the reading departs from the clause.

**Standings.** A headline figure carries a `standing` `{word, marginDb, ownDb, text}`, `word` one of `verified` (three
times, 9.54 dB, or more clear of the analyzer's own figure), `interval` (a harmonic nearer the analyzer's own: the
truth lies between `interval`'s two figures, which the summary and the report print, each rounded outward; where
nothing keeps it from nought the text says it "is below" the top "and may be nought"), `bound` (no closer than the analyzer's own allows: a `<` or `>`),
`limited by the analyzer` (noise within 9.54 dB of the analyzer's own), `limited by the test signal` (within 9.54 dB of
what the signal itself carries as sent, the analyzer's own standing said beside it in `text`), or `not judged` (no
figure of the analyzer's own to hold it against: see the characterisation below). A `verified` single harmonic, measured
and judged against the analyzer's own harmonic of the same order where that figure was measured at its level (not
held from another tone), also carries `vectorRange` `[low, high]` in its own units while what adds to it as a vector
(the analyzer's harmonic, and for a DSD stream the stream's own line or its bound) totals more than a tenth of the
reading in amplitude (for the analyzer's harmonic alone, less than 20 dB under it): the range the DAC's own harmonic
lies in, the difference and the sum of the reading and what adds to it, as amplitudes, since they add at a phase
nobody knows (at the three-times margin the DAC's own may lie 3.52 dB under to 2.50 dB over the reading; at a tenth,
within about 1 dB). A sum of bands, sidebands or noise judged against the analyzer's own (modulation distortion, the
power-line products) has none. The standing stays `verified` and `interval` stays null: `interval` is only ever an
interval standing's (or a limit of the test signal's). The summary and the report print the range, each end rounded
outward, and `text` says it in words; the CSV gives its two ends at full precision in the columns `range low` and
`range high`. A reading either has the field or has no `vectorRange` key at all. Under `bound` the `interval` holds
the upper end alone (its low end null): nothing keeps the DAC's own from nought. The analyzer's own figures come from
its characterisation, which measures them at its inputs. They are then referred to the device, as the readings are, with
the gain set before each input (`path.extL`, `path.extR`). With an attenuator, the noise is higher by the attenuator's
loss. With a preamplifier, the noise is not changed, because the preamplifier's own noise is not known. The distortion is
the larger of two figures: at the tone's level at the input, and at its level at the device. If the characterisation has
no figure that can be a limit at the tone's level at the device (none there, or only one held from a quieter tone), the
figure at the input is shown but not used to judge the reading, because it was measured with nothing connected before the
inputs. A run whose settings do not hold that gain is `not
judged`, and the text says so. The analyzer's own THD+N holds every one of its harmonics in the band of the orders the
characterisation reads, 2 to 20 of 997 Hz (beyond the tenth too): where any of them has no loopback figure, a THD+N
(and the residual's level in dBV beside it) is never `verified`; 9.54 dB or more clear of the noise and the harmonics
known it is `not judged`, nearer them `limited by the analyzer` with no bound, as the harmonics not known add as
vectors and may cancel the DAC's. Between two distances under the range the
loopback was read at, the larger of the two figures is used, not an interpolated one. A note on the harmonic
says so. On the lowest input range (0 dBV) only, a tone further under the range than the
furthest distance any loopback harmonic was read at holds each harmonic from its own furthest point at the same level
in volts (its dBc rising as the tone falls, the larger side), a note on the reading saying so, and is judged with
them; if a harmonic was not measured at a distance where others were, it is not known there. Orders above the 20th in the band have no figure by design and are taken as far
under the band's noise; a note on the reading says so. SINAD and ENOB taken from it, and every dynamic range (what is
left under the −60 dB tone holds that tone's harmonics too), are judged against the same
harmonics. If any of those harmonics has no loopback figure, these readings have no bound. They are `limited by the analyzer`
within 9.54 dB of the known noise and harmonics, and `not judged` if they are further away. For a quiet tone on the
lowest input range, only some of these readings use the loopback figure held at the same level in volts. In a PCM run, the
AES17 THD+N readings and the level of their residual use it. Every dynamic range that is judged against the analyzer's
harmonics uses it too, for PCM and DSD. SINAD, ENOB, the THD+N of a DSD run, and the THD+N and residual level in the check
"Analyzer's share of each reading" do not use it. For these readings, a harmonic has no loopback figure if the tone is
further under the range than any tone with which that harmonic was measured. (The second harmonic of a tone below 200 Hz
can be an exception.) These readings then have no bound and are `limited by the analyzer` or `not judged`, as described
above. The THD+N of a DSD run can also be `limited by the test signal`. A loopback harmonic held from a quieter tone (none
was characterised nearer the range's top, where the analyzer's own is usually larger) is shown with where it was held
from, and nothing is verified or bounded against it. The DAC's harmonic is then `not judged`. In a DSD run it is `limited
by the test signal` if the stream's own line limits it. If a PCM harmonic above the noise is less than 9.54 dB over the
held figure, a note on it still says "limited by the analyzer", because the analyzer's own harmonic there is taken to be
at least the held figure. In the same case, the two-ranges check also marks the harmonic `limited by the analyzer`. DSD
runs have neither this note nor the two-ranges check. A harmonic is `limited by the analyzer` (a note on
it, and the two-ranges check's standing) by the same three-times margin that verifies it: less than 9.54 dB over the
larger of the difference between the two ranges and the analyzer's own in loopback, judged on the margin itself. The
run's record of the two ranges (`record.twoRanges`, its figures by part and channel) takes each harmonic's
`limitedByAnalyzer` (true, false, null where no loopback figure applies at its level, `"not judged"` where the check
did not judge it) and each channel's `moved` from the two-ranges check itself, so the two never disagree; where that
check did not run, the record carries neither. A DSD harmonic's interval and bound take in the test stream's own
line (or its bound under the stream's floor), which adds to the DAC's as a vector too. A term known only as under a
limit (the noise floor, a stream line not seen over its floor) raises the interval's top and lowers its bottom, never
raises the bottom; a harmonic not 9.54 dB clear of such a stream line's limit (or, under the noise, whose floor is
not) is `limited by the test signal`, the analyzer's own figure known or not under the noise. A DSD harmonic whose
stream line could not be read is `not judged`. If it is also under the noise, its `bound` is `<`: that applies to the
level read and is not a bound on the DAC's own harmonic, because the stream's line may cancel it.

**A DSD stream over the peak modulation limit.** The Scarlet Book (SA-CD Part 2, D.3.1) limits the modulation of a DSD
stream to 20/28 over any 28 consecutive bits, which corresponds to a sine's peak at +3.10 dB SA-CD. Near that level,
the program's plain 1-bit modulators can pass the limit, because their shaped noise adds to the tone. Such a stream is
still played, unchanged. Each reading that was made with it, or that is relative to an output level read with it, has
an entry in `departures` that starts with `the Scarlet Book's limit on peak modulation:`. The entry names the signals
and gives the largest value found in them, such as 24/28. `record.departures` lists it under `other`. The figures are
in `record.dsd.<signal>.streamFigures`: `peakModulation` (the signal), `peakModulationWhole` (the whole stream, with
the fades before and after the signal), both as a share of full modulation, and `limitsOk.peakModulation`, false for a
stream over the limit. Each DSD procedure's own `record.streams.<signal>` has the profile, seed, digest and figures of
every DSD signal of this run that its readings use. The table across DSD rates also has readings that the project's
earlier runs made at other rates (`rates:<rate>:<figure>`, the rate marked `earlier` in that procedure's
`record.dsdRatesTable`). Their entries are shown as the earlier runs saved them. A signal named in such an entry
belongs to the earlier run, at that run's rate, and not to this run, even if this run has a signal with the same name.
`streams` does not include it. The path checks (`path.dop`, `path.continuity`) and the clock readings have the entry
too, but no `streams`. The run's record has `sacdVTestSignal` (by channel: `signal`, `peakModulation`,
`peakModulationWhole`) only if the output at 0 dB SA-CD was read with a stream over the limit. If a later run uses
that output, its readings name the signal as `dsd:t0 from an earlier run`, and `streams` does not include it. A stream
within the limit adds no entry. A reading shown as a dash has no entry either. On a level sweep's page in `present`,
the figures `lowestThdn` and `topThdn` have `testSignal` if a reading in them has the entry. `testSignal` is the text
that the card shows and that the figure's row in All results and in the report adds to its reasons.

### The signal as sent

`POST /api/v1/dac/signal` `{spec}` reads a signal description as it would be sent, with no hardware: `spec` is
`{kind, rate, bits, level?, freq?, channels?, params?, dither?, zero?, seed?}` (`{"kind": "sine", "rate": 48000,
"bits": 24, "level": -1}`). It answers the description (`spec`, as made), `period` (frames), `lines` (each tone with
its frequency as moved onto the period, amplitude and phase), the four level figures, `figures.db`: `rmsDbfs`,
`peakFormulaDb` (the peak the formula gives), `largestSampleDb` (the largest code) and `truePeakDb` (between samples),
`notes`, `rounding`, `digest`, and `asSent` (`thdnDb` with `thdnWhy` when there is none, `noiseDbfs`, `byChannel`,
`own`: the signal's own strongest lines in dBFS, `band`, `weighting`). A description that can't be made (over full
scale, an unknown kind, a field missing) is 400 `bad_signal`; one that isn't an object 400 `bad_request`. The same
description, seed included, always makes the same codes: `digest` says so.

### Test files

`POST /api/v1/dac/testfiles` `{path?, measurements?}` writes the files a set of DAC measurements plays (default `dac`;
any of `dac`, `nmod`, `oob`, `lowlevel`, `jtest`, `impulse`, `thd`, `noise`, `tvf`, `tvl`, `xtalk`, `imd`, `trend`; a part two of
them share is written once, for the longer of their readings) into the folder `path` (a full path), as the `dac` settings stand: WAV (16 or
24-bit) for PCM, DSF or DSDIFF for DSD as `dac.dsdFile` says. Without `path`, the folder is in the project's recordings
folder and is named by the format, such as `DAC test files, DSD64 (2.8224 MHz)`. Before 0.79.0 the name of a DSD folder
ended in " over DoP". A set in such a folder is still found. Each file is
numbered, `0001-zero.wav`, and as long as the longest reading taken from it, and begins with a header the app can hear:
one second of 997 Hz at −20 dBFS (the pilot: it wakes a DAC that mutes, gives the clock ratio and marks the start),
eight symbols of 100 ms, each one of four tones (1200, 1600, 2000, 2400 Hz) carrying two bits of the file's 12-bit
number and its 4-bit check, then half a second of dither alone before the signal. A PCM file whose part has no tone of
its own to time the DAC's clock by (digital zero, the low-level signals and the like, the parts timed by pilots) also
ends with a closing pilot: the header's half second of dither again, then its one-second 997 Hz pilot, starting at
`closingPilotAt` (frames from the header's first), so the clock is interpolated between the two pilots and the drift
between them bounds it. Where this computer plays the files, so does the file of every other PCM part too weak to time by
its own lines: one that has no line the clock fit can time by at the capture rate, or whose strongest such line
(its peak against full scale, times its frequency, times the root of the reading's seconds; not the signal's peak)
is under 0.2 (the low-level noise modulation's lower tones, Level & distortion's part 90 dB down, the gain
linearity's lowest steps, the toggles, the offset tones): it is timed by its own lines where they can (the play is
then stopped, the closing pilot never waited for), by the two pilots otherwise. Files the person plays are written as
before. The closing pilot follows the signal, so no reading holds it. A file written before files carried
one gives such a part no reading, and its part says to write the test files again. A DSD file has the header's pilot
alone. A PCM file written for this computer to play is written for the wait for the input to settle, `dac.settleS`:
long enough for every reading taken from one play of it with the wait before each, and its entry says so in
`settleS`; one written while `dac.player` is `I play them` has no wait. A file whose header isn't read is
taken as the one asked for, by the manifest's order, and its part says so (`namedBy` `"user"`, `namedByWords`). `manifest.json` beside them, as the answer gives it:
`{version, made, header: {pilotHz, pilotDbfs, pilotS, tonesHz, symbolS, symbols, idleS, rampS, numberBits, checkBits,
seconds}, readS, files: [{number, name, path, digest, framesDigest, fileDigest, spec, seconds, fileSeconds, format,
container, rate, bits, signalBits, frames, headerFrames, signalAt, signalFrames, asSent, notes, closingPilotAt?,
settleS?}]}` (`closingPilotAt` only in a file that has a closing pilot, `settleS` only in one written for a wait to
settle), and the answer adds
`folder`, `measurements` and `format`. A measurement that plays nothing digital is 400 `bad_measurement`; a `path`
that isn't a full path as text (from `/` or `~`; a relative one would land in the app's own folder), or a folder that
can't be written, 400 `bad_path`. Nothing of the caller's own is ever deleted or written over: an earlier set in the
folder is replaced only when its `manifest.json` is this app's own (its `version` and `header` layout, every file it
lists one of the set's own names, in the folder, with the bytes its `fileDigest` records), and then only the files it
lists; any other `manifest.json`, an entry naming anything else, a file of the set changed since it was written, or a
file already there under a name the new set would take, is 409 `files_in_the_way`, naming the file, before anything is
removed or written. Every name of the new set is checked before the earlier set is touched, on the measuring route as
here. The earlier set's files and its `manifest.json` are then moved aside into a hidden folder of the app's own and
checked there (each file's bytes, and the manifest against the one read): one changed since that check puts every file
back where it was and is 409 `files_in_the_way`, with nothing deleted. Each new file is written under a hidden name of
its own and given its set's name only if that name is still free (409 `files_in_the_way` otherwise), never over a file
that appeared meanwhile. The earlier set is deleted only once the new set is whole: a write that fails part way (a full
disk, a signal that couldn't be made) removes the files it made, each only while it is still the file it made, and
puts the earlier set back. A file is put back only under a name still free, never over one that took its name
meanwhile (that file stays in the hidden folder). Two writes into one folder (two exports, an export and a run) take
turns, from the folder's check to the last `manifest.json`, so their files never mix, whether they come from this app
or from another process (an advisory lock on the folder, where the file system has one): a write that has waited
120 s for another process is 409 `files_in_the_way`, nothing written or removed.

To measure from them, set `dac.source` `"Test files"`, confirm the DAC hookup and run as usual. The run takes its
files from the set written for the player (the last `POST /dac/testfiles`, else the project's default folder for the
format) where that set holds every part it plays as written (the same signal in this format's container, written for
the same `dac.settleS`, long enough for its reading, with its closing pilot where the part needs one), and asks and
listens for those files by their numbers; otherwise it writes its own set, numbered from 1. With `dac.settleS` above 0,
PCM and `This computer`, every reading starts at least that long after its signal starts in the file and after the
input range last changed (one record holds at most half a second of the wait, the rest recorded and dropped a piece at
a time, so Stop acts within it; a run whose reading is too long for one record with that fails before anything plays, saying so),
the run's record carries `settleS`, and each capture in the run's raw record carries `settle` `{limitS` (the setting), `leadS`
(the signal before the first reading, at least), `signalS` (from the signal's start to the reading, on the DAC's
clock), `rangeS` (from the analyzer's last change of range to the reading, in frames it captured since; on the
acquisition's clock where an analyzer does not count them; `null` where neither is known), `sinceS` (the
smaller)`}`; with 0 a capture has no `settle`, as before.

Who plays them is `dac.player`. With `"This computer"` (the default) the app plays each file itself, nobody asked:
as each part of the measurement comes up it begins the analyzer's record on the range the pilot's level asks for (from
the last DAC check's L1 and L2, or the header of a part before it in the run; else the highest range), starts macOS's
`afplay` 0.1 s after the analyzer's samples begin to flow, to the sound output the computer has selected, and reads
the header from the same record, which allows the player 0.75 s to start sounding (twice as long, up to 4 s, after a
play that started late), so the record holds the whole pilot; the range changes only after the header has been read.
A part is taken only from a play whose header was read whole and is the part's own number, and whose player had not
stopped with an error or before the part had played through. Every reading is placed in the file by when its record
really began (the analyzer's clock, through the header's fit), the waits for the relays and the round trips counted:
one that can't be placed whole inside the part's settled signal is not taken (said in the part's notes), and the
part's own reading is played again. What plays is always a private copy of the file in a temporary folder of the
player's own, checked against the manifest's `fileDigest` (a set written again into the folder meanwhile ends the run
saying so, never plays as the part); the set and its manifest are untouched. One file plays at a time: the play is
stopped when its part has been taken, on a Stop, on Generator off, when the hookup is withdrawn, when the analyzer is
unplugged and when the job ends. A part not heard is played again at once, up to `5` plays in all, each after a longer
lead-in, the copy with quiet signal in front of it: none, then 1.5 s and 3 s of noise at −80 dBFS, then 3 s and 5 s of
a 200 Hz tone at −60 dBFS (never digital zero, which a DAC may mute on). Once a lead-in has worked, the parts after it
start with it, and the run saves it in `dac.record.plays.leadIn`: a run after that DAC check starts there too. Data
logging keeps its step between parts, each part's time being its reading's own first frame on the acquisition
clock. A record whose start the analyzer could not tell gives no reading placed by estimate; the closing pilot is
looked for in its own interval of the file alone. A play is a miss whenever its player stops (with an error, or
before its part has played through) during any record of it: the readings one range up and the first range again
included. With `afplay` not on this computer the run is refused at once (`dac_not_built`), before anything is
written or recorded; a player whose process could not be confirmed to have ended holds back every later run
(`dac_device_busy`) until it has. Each miss goes to the log as it happens, its timings with it, and its record (at
most 20 and 256 MiB to a run, the folder held to 512 MiB with its oldest dropped) is saved in the project's
`diagnostics/test-file plays` folder (`.npz`: `left`, `right`, `fs`, `inputRange`, `play`: the part, the play, its
kind, lead-in and timings), never through a link out of the project, and never in an archive of the project. A
hookup that lapses while the program plays the files (who plays them changed, the route, the DAC) stops the job,
`cancelled`, and its player with it. A DAC check that could not be made (nothing heard, refused) stands against the
DAC and format: later measurements are refused (`dac_not_checked`) as after a failed check, until one is made. A
part still not heard is left out: the result's `checks`
say so in one line (`"Tone at −60 dB was left out: it was not heard in 5 plays (…)."`), every play's timings and words are saved in its
`dac.record.leftOut`, and the rest of the measurement is read; no reading stands on a part left out as if
the run were whole: L1 is never interpolated across a ladder step left out (with none found under it L1 and L2 are
null, `l1Why` saying why, never an earlier check's), and a path check that did not see a part names it
(`figures.leftOut`) and reads `cannot tell` where it would have read `confirmed`. If the run's first two parts gave no pilot at
all in any play, the job ends failed (`dac_file_not_heard`: "Nothing was heard from the DAC …"). `dac.record.plays`
counts them: `{tries, retried: {part: plays again}, leftOut, leadIn?}`; each part's `meta.play` gives its `tries`,
the plays that `missed` (`{play, leadIn, leadInS, kind, why, timings, words, kept?}`, `kind` one of `nothing`,
`short` (the record held less of the pilot than the header reader needs), `header` (no header read whole), `wrong`,
`ended`, `player`, `listen`) and the timings of the play that was read (`listenS`, `onsetS`, `rangeS`, `recordS`,
`playerS`, `playerAfterS`: seconds from the play's start, or from the record's for the player; `pilotHeldS`, the pilot
the record held; `startAllowS`; `range`). A failed job, and a sequence's step that couldn't run, list the parts left
out with every play in the job's `leftOut` (`[{measurement, step?, leftOut}]`). The job's progress names the part in plain
words ("Rate check", "Level step −20 dBFS", "Word length, bit 17", "Silence (idle noise)"), never a file; retries are
counted in the record, not shown. With a real DAC, this computer's player plays PCM only: with DSD the
run is refused (`dac_format_not_offered`), and `"I play them"` is the choice. Since 0.30.0, on a Mac, the program plays each file
itself to the device `dac.device` names, with sole use of it, as the audio-device route opens a device (above): the
device is opened at the first file and held for the run, its rate set to each file's under the sole use held and read
back before the file plays (during the file's preparation, ahead of the analyzer's record), its volume at 0 dB, and
everything put back when the run ends; a play with an underrun or overload is said as the player's fault and played
again, and a device that changes under the run (its rate, format, callback format, output, sole use, or gone)
stops the run with that refusal. Confirming the hookup with no device chosen, or one not attached, is refused, 409
`dac_device_gone`; a run whose device is missing, held or in use fails as it starts, its job's `error` saying why.
The record names the device and each read-back (`playback.playedTo`, `playback.readBack`), and fills
`playback.transport` (the device's) and `playback.soleUse` (true where every read-back held it); the DAC table of the
run (`as played`) gives the device for "Playback device" and the read-backs for "Format the device reported". Where the program has no access to the computer's audio devices it plays
them with macOS's own player as before: the DAC must then be the Mac's sound output, its format set in Audio MIDI
Setup to the rate and word length on the DAC page, and the Mac's volume and the DAC's at full. In demo mode a
simulated player plays them the same way through the demo's DAC.

With `"I play them"` (a player the computer can't drive: a streamer, a disc player) the job stops at each file
(`state` `waiting`, its `prompt` `{text: "Play track 1 on your player. Play track 1, Silence (idle noise), on your player.
Then it reads: Silence (idle noise), as it plays.", n, file, number, name,
title, seconds, head, steps, reads, next}`: the words name the track and the test in plain words, never the file, which
`file` locates for a script and this computer's own events.log saves, never the project's log, its archive, an export
or a diagnostics bundle);
the person starts the player and the script sends `POST /jobs/{id}/continue` once they have; the app listens for the
header's pilot in short probes and records the header on the range it was heard on (changing range first only where
the analyzer's wait for its relays leaves the pilot whole), then reads the file. A file not heard is asked for again,
up to 3 times; one still not heard is left out as above, and a run in which nothing is heard ends the job failed
(`dac_file_not_heard`'s words in `error`), as does a run with nobody to ask (`dac_no_person`). In demo mode a
simulated player plays each file when asked, and nobody is asked.

### Characterising the analyzer

The standings need the analyzer's own figures, measured once per unit and saved beside its baseline.
`POST /api/v1/analyzer/characterise` `{by?, steps?, baseline?, confirm, level?, check384?, wiring?}` → `202` with the
job (kind `characterise`). Every part is read at each of the rates the analyzer plays at, 48, 96 and 192 kHz, in the
one job; `check384: true` also reads the 384 kHz check with nothing playing on the shorted inputs (left out, false: a
program's job is never taken to 384 kHz unasked; the window's sheet sends it while its tick is on). `wiring` (since
0.51.0): the inputs the DAC figures are for, `unbalanced` (left out) or `balanced`, one wiring per job.

**For balanced inputs** (`wiring: "balanced"`), every step is read by the same method as for unbalanced ones, at the
same rates, on the balanced loopback: OUT L+ to IN L+ and OUT L− to IN L−, the same for R (`prompt.step`
`loopback-balanced`, and `rate-wait-balanced` for the rate waits on it), then the swap with both legs of each input
crossed, OUT L± to IN R± and OUT R± to IN L± (`swap-balanced`). The shorted inputs (all four capped) and the polarity
(the cell on IN+) are the same steps, `shorted` and `polarity`: the analyzer reads IN+ less IN− either way. The outputs
are armed `balanced`, each leg playing half the voltage, and every tone is played at the same level across the input
pair as the unbalanced procedure plays it. The two procedures play the same levels across the inputs; with balanced
inputs each output leg plays half the voltage, so a few more points near the tops of the +12 and +18 dBV ranges can be
measured. No tone across the inputs is louder than +16.5 dBV, so the clip points above it stay unread (`notReadRows`:
"Not reached: the balanced procedure plays no more than +16.5 dBV across the inputs, as the unbalanced one does"). DAC
results with balanced inputs are judged up to about +16 dBV (6.3 V RMS) when +16.5 dBV is chosen on the sheet. The
analyzer checks the cabling of each step before it measures. Both procedures do (the unbalanced one since 0.52.0), with
the same tolerances and words: before the loopback's figures, and again before the swap's, the left output (pair) and then the
right play alone at −8 dBV on the 0 dBV range: each input must read its tone where the cabling puts it, within 1.5 dB of
the level sent, not inverted and not overloaded, the other input quiet; else nothing is saved for that step and the
prompt is asked again with what was found first in its `caution` ("No tone reached IN L. Check its cable.", "IN L is 3.2
dB low. Check its cable.", with balanced inputs "IN L is 6.0 dB low. One of its two cables is off or on the wrong
connector." where the figure lies within 1.5 dB of 6 dB, "IN R is inverted. Check its cable and any adapter on it.",
"The left output arrives on IN R: the cables are swapped.", "An input is overloaded by the check's tone: take out
anything but the cables between the outputs and the inputs." (the record does not say which input overloaded), each
followed by "Nothing was saved for this step. Put the cables
right, then continue."); with no one to ask, the run ends in those words, and once it is answered the check is made
again before the step's readings. The sheet's `options` polarity and the `shorted` part carry `tickedBy`
`{unbalanced, balanced}`, each wiring's own; `minutesBalanced` and `plansBalanced` time a balanced run's shorted inputs,
rate waits and polarity from the balanced records. The level chosen on the sheet is the ceiling
across the pair, as for unbalanced inputs; nothing about the inputs' protection changes. Each part is saved per rate
for balanced inputs alone: a DAC run read with balanced inputs is judged against it, never against the unbalanced
record, nor the other way round.

**Its own hookup, always** (`confirm`, as the window's sheet "Characterise this analyzer" sends it): a request
without `confirm` is `400 confirm_needed`, saying to fetch `GET /api/v1/analyzer/characterisation`, read the checks of
`sheet.levels`' entry for the level to the person at the bench, and send `confirm` with `level`. The page's hookup
never starts one. The sheet offers how loud this run may play, `level` 0, 10 or 16.5 (dBV; 0 left out), chosen by the
person, and `sheet.levels` gives each `{dbv, vrms, label, adds, covers, enabled, why, hookup}`: `label` the level as said ("0 dBV",
"+10.0 dBV"), `adds` what it measures that the level under it doesn't, `covers` (since 0.54.0, below) what a DAC is judged
on with it, and its own hookup `{key, checks, lead}`: nothing
but the analyzer connected; it plays up to that level; and above 0 dBV, that level in V RMS and V peak, and that no
shorting cap or terminator is on any output (OUT L+, OUT L−, OUT R+, OUT R−). The key contains the
exact level and the connected analyzer (demo or real, and a digest that identifies the unit, never the serial). Like every
hookup key, it ends in the mark of the open project, or of no project ([The hookup check](#the-hookup-check)). Send
`confirm: {key, checks: [true, ...]}` once the person at the bench has read the checks. It counts only for that level on
that analyzer, until a project is opened or closed. **Inside an open
project its ceiling still holds**: a level above it has `enabled` false and `why` saying to close the project or raise
its ceiling on its Project page, and is refused, `409 level_above_ceiling`; no ceiling is ever changed by the
characterisation. With **no project** open the three levels are offered, capped only by the analyzer's own limit
(+16.5 dBV), and the run reads the program's defaults with the connected analyzer's own settings, never what the last
project left (its source, ceiling or wiring); started with none open it runs with none open, and in a project it leaves
the page's settings as they are. In order, the refusals: while the signal comes from a DAC (`dac.source` a digital
one) a part that plays from the analyzer's outputs (`loopback`, `rate-wait`, `swap`, the baseline) is `409
dac_source_set`, before anything else is looked at (the shorted inputs and the polarity play nothing and may run:
`sheet.playsBlocked` says why the rest are greyed, and the sheet then offers the shorted inputs' noise as a part of
its own, `parts` key `shorted`); no `confirm`, `400 confirm_needed`; a level the sheet doesn't offer, `400
bad_request`; one above an open project's ceiling, `409 level_above_ceiling`; an analyzer whose serial can't be read, `409
unit_unknown` (what it reads couldn't be saved as its own); another key (another level, another analyzer connected
since, a project opened or closed since), `409 hookup_changed`; a check not true, `400 hookup_incomplete`. Starting withdraws the page's hookup (said in
the log), under the lock its checks were made under. What it was started with (the settings, the level, the analyzer
that owns it) is taken under that lock: a ceiling raised from elsewhere afterwards never reaches what it plays, and
before every arming (after each prompt that plays, after a change of capture rate, before each of the baseline's tone
steps) the confirmation, the source and the open project's ceiling are checked again. Since 0.37.0 no setting
may change while the job runs or waits (`409 busy`, "The characterisation is running (job N): …"), so nothing makes
the source a DAC or lowers the ceiling under it meanwhile. A change of capture rate inside the job opens the analyzer again: the
program takes the new driver at once (the driver in use, the job's and `analyzer.rate` always agree), then checks it is
the unit that owns the job, by its serial; another unit, or one whose serial can't be read, stops the job, never armed,
and nothing is saved under it. A tone already playing stops as its authorisation goes: the driver asks before each
chunk it hands the analyzer, so a Cancel or a withdrawal during a long tone (the 87 s rate wait) stops it at once. A DAC
held for the session is let go of as it starts. `POST /api/v1/analyzer/characterise/prepare` (the window, as it opens
the sheet): the outputs are disarmed and the page's hookup withdrawn at once (said in the log), live mode and the tone
kept between runs stop, and it answers as `GET /api/v1/analyzer/characterisation` only once nothing plays any more,
live mode's reader included; if that takes longer than a few seconds it is `409 still_playing` and the sheet doesn't
open. On the command line `characterise --confirm [--level 10]` never ticks what nobody saw: with `--key KEY` it sends
the key read out to the person earlier (one changed since is refused); at a terminal, without `--key`, it shows the
checks with their key and takes a typed `yes`; with neither (a script, a pipe) it refuses and sends nothing; `--check384`
also reads the 384 kHz check with nothing playing on the shorted inputs. The Python client's `characterise(confirm=...,
check384=...)` takes the `{key, checks}` shown. `baseline`:
`unbalanced` or `balanced` also saves the analyzer's baseline for analogue readings (the readings of the Analyzer baseline sequence:
noise per range, distortion, response, low corner, crosstalk, each graded as that sequence grades it) at each of the
three rates and that wiring, in the same job (a rate the analyzer will not take is skipped and said); no runs are saved in a project for it. Nothing to run (`steps` empty, no
`baseline`) is `400 nothing_ticked`. The parts run in the order that rewires least, whatever order they are ticked in, each stop asked for once
and everything it serves read at every rate before the next, the rates visited in the order that changes rate least
(the job waits out the settling after each change itself, the seconds left on its line, a Cancel honoured within a
second): every shorted-input reading (the noise at each rate, then the 384 kHz check's part when asked for, or that
part first when the run is at 192 kHz), then the unbalanced loopback (at each rate the loopback readings, the swap's
straight reading and the unbalanced baseline, then the rate waits; for an unbalanced baseline alone `prompt.step` `baseline` where the characterisation's own loopback didn't ask for it: its
prompt arms nothing, each of its tone steps arms itself on a hookup checked again, its noise step reads with the
outputs off), then the swap, then a balanced loopback for a balanced baseline
(`prompt.step` `baseline-balanced`), then the cell. A balanced run (since 0.51.0) keeps the same order on its own
cabling: the shorted inputs, the balanced loopback (with the balanced baseline on it, or `baseline-balanced` where its
own loopback didn't ask for it), the rate waits, the balanced swap, an unbalanced baseline's own loopback (`baseline`),
then the cell. Each part is saved per rate as soon as it is finished there, each rate's noise and wait as it is read, while the
job still runs: a run stopped part way (a Cancel, the hookup withdrawn, a failure, the program's process ended) keeps
every rate saved before it and loses only the part in progress; a part that can't be saved (the settings folder can't
be written) stops the job there. The outputs are armed only while a part that plays is read (never across a change of
rate or a baseline's turn). The job ends with the analyzer at the rate it started at; where that can't be had nothing
is forced: the settings show the rate the analyzer is at and the ending says so in one line. A reopen that fails on a
change of rate ends the job as a lost analyzer. The project's file is written only where the 384 kHz sample rate was
withdrawn by a check the run failed, never with a rate of the run's own. Each part's own `parts.<step>` `{made, seconds, firmware, ceilingDbv, notes, above,
genLeft, failures}` is saved in the record: a part run again replaces only itself, and the whole of itself (its other capture rates' noise
and waits read before go with it, and the loopback's close-in skirt, so no old reading carries the new part's date or
firmware), every other part keeping
its own date, firmware, level and notes; a
figure no part holds is absent, never an empty stand-in; `made` is its oldest part's, so a record never looks newer
than what it holds; a step asked for that read nothing says why in `unreadNotes`. `wirings[].state` `current` needs
every required part (shorted, loopback, swap), each with its firmware known, the noise of every input range at the
record's own rate on both channels (each rate's record is judged at that rate only), every harmonic (H2 to H20) of each point on both inputs, and the inputs' difference
(its level and both phase readings, 997 Hz and 20 kHz), the required parts all made with the firmware the unit runs
now (a unit whose firmware can't be read has no current record: said); an optional part (the rate wait, the polarity)
saved from another firmware is left out on its own, a line of `short` saying so, and the rest stands; a record that
isn't current (or current with points left out, `skipped`) is not handed to a DAC run, whose figures read `not judged`
against it (its `meta.characterisationWhy` says why), and one that is is handed without the optional parts left out;
a record without every required part reads `none` (not characterised: `words` say what it holds), for every reader;
a relock timed alone, or an entry without measured figures, is no baseline. The job's
`results[0]` says how it ended, in all cases, made from the run's one ledger of what was written: `endingLead`
("Characterisation finished, 16 Dec 2026, 17:45."; "The characterisation stopped before it finished (cancelled)."),
`endingRates` `[{rate, words}]`, a line per rate in the card's words since 0.38.0 ("48 kHz: saved for analogue
measurements and for DAC measurements (unbalanced inputs).", "96 kHz: saved for DAC measurements, only the shorted
inputs' noise (unbalanced inputs); not read: the loopback and the swap.", "read but not saved: … (why)"; "384 kHz: part 1
of 2 of the 384 kHz check (nothing playing) passed; part 2 (with a DAC) is still to run: Run part 2 (with a DAC) on the
Analyzer characterisation card's 384 kHz line." (it names the part, and what is true of part 2: passed, failed, made
with other firmware, or still to run); the way back's line
last, `rate` null, where it failed), `ending` the lead and the lines joined; `endedAt`, when it ended, and `endedWords`, the words the ending says it in, so the window can
say it in its own date style), `readouts` `{rate: readout}` (each rate's record holding its loopback), `readout` (the first of them),
`kept {wiring, stepsRun, rates, partRates, byRate {rate: {steps, baselines, notRead, notWritten}}, baseline,
baselines, notSaved {part, rate, rates, why}, check384, unitLabel}` (all from the ledger: a rate is credited a part
only where that part's own reading reached the file) and the notes as `checks`. The last characterisation's job stays in `GET /api/v1/state`'s `charJob`, apart from a project's
`job`, so its ending is still there after a project is opened, until the next run starts.

The outputs are armed to the level chosen on the sheet, and no tone passes it. At 0 dBV
the points whose tone would pass it (the harmonics, low frequencies and modulation distortion nearest the tops of the +6 to +18 dBV
ranges, the clip points) are not played: they are dashes, listed in `figures.aboveCeiling` (`{step, what, toneDbv}`)
and said in the job's notes with the sheet's level that would let them play; the range steps above it are read with
the tone at that level instead (`readAtDbv`). `figures.ceilingDbv` is the level it played up to. At +16.5 dBV every
step plays. The outputs are armed only for the steps that play (`loopback`, `rate-wait`, `swap`): the
shorted inputs' noise and the polarity check are read with them disarmed. A tone block that reads more than the inputs
take silences the outputs, raises `alerts.inputLimit`, is said in the log and withdraws the hookup, as in any run,
across a change of capture rate inside the job too. It stops at each step for the bench to be rewired, its prompt
`{text, n, step, ...}`: `shorted` (shorting caps on both inputs: the noise of every input range at each capture rate,
and from the same records its own power-line figure, `figures.mainsDbv` {`"<range>|<rate>"`: {`"50"`|`"60"`: {`L`, `R`:
the five bands of AES17 6.5.1, dBV}}}, which a DAC's power-line products are judged against; a characterisation saved
before it was read has none, and those products are marked "not judged" until the step is run again; its own noise
above the audio band, `figures.highNoiseDbv` {`"<range>|<rate>"`: {`L`, `R`: dBV in bands 2 kHz wide from 12 kHz to 0.45
of the capture rate, the last band ending there}}, which a DAC's out-of-band noise, AES17 6.4.3, is judged against.
It is summed over the band of the reading. A 2 kHz band that is only partly inside is counted in full. It is referred to
the device like the analyzer's other figures (`path.extL`, `path.extR`: see Standings, above). A characterisation saved
before this figure existed is still valid. Only out-of-band noise is then "not judged" until the step is run again, and
its departure says why; and, since 0.61.0,
the correlated input noise, `figures.sharedNoise`, described below),
`loopback` (loopback cables, unbalanced: its own harmonics of 997 Hz, H2 to H20, every one to the 20 kHz edge of the
band its figures are read in (against a characterisation saved with H2 to H10 only, its own THD+N at 997 Hz is only partly known, so a 997 Hz
THD+N is never verified or given a bound until it is run again: not judged where it is 9.54 dB or more clear of what
is known, nearer limited by the analyzer with no bound, the reading left as read),
read at 0.5, 2, 8, 14, 20, 26 and 32 dB under each range where the generator plays the tone cleanly (on the lowest
range further under too), the first where a DAC's
tone nearest a range's top sits (a characterisation saved before it was read holds the figure from 2 dB under for such
a tone, and says so, until it is run again), low frequencies (the second harmonic at 20, 50, 100 and 200 Hz, 0.5, 2
and 12 dB under each range where the generator plays it cleanly and the ceiling allows), modulation distortion, range
steps and close-in skirt), `rate-wait` (not run unless asked: at 48, 96 and 192 kHz, when the sampling phase of a
recorded tone stops stepping after a change of sample rate, and since 0.53.0 how long the clock takes to settle, the
figure `analyzer.relock` `Measured` waits by; about 9 minutes; 384 kHz stays untimed; in demo mode no clock figure is
saved), `swap` (the cables swapped left for right: the difference between its inputs), `polarity` (with a 1.5 V dry
cell: `needs` `choice`, Continue with `choice` `check` to check it now, `skip` to leave it; a plain Continue is refused). `steps` names the ones to run (default all but
`rate-wait`); the capture rate changes inside the job and comes back. As the bench was rewired, the hookup is withdrawn
when it ends. Each prompt carries its cabling as `steps` (each thing to do, in order) and `reads` (what is read next);
the first takes the loopback cables off IN L+ and IN R+ before the shorting caps go on.

**Correlated input noise** (since 0.61.0), `figures.sharedNoise` {`"<range>|<rate>"`: entry}, is the noise that the two
inputs have in common. It is calculated from the same shorted-input records as the noise of each range. Each record
holds both inputs, sampled at the same time. No capture is longer, and no other figure changes. It is what
cross-correlation averaging cannot remove. In opposite polarity it is subtracted from the device's own noise, so a
cross-correlated figure can be too low. An entry:

| Field | What it holds |
|---|---|
| `blocks`, `blockLen`, `band` | the number of Hann blocks averaged (7, overlapping by half, each with its linear trend removed), the number of samples in each (0.34 s), and the band in Hz, `[20, 20000]` |
| `kept` | the fraction of the band's width used for `noise`: 1 minus the width of the excluded lines |
| `noise` | `{none, A, CCIR-RMS}`: a figure per weighting, without the lines in `mains` and `lines` |
| `mains` | `{"50", "60"}`: a figure over the multiples of that mains frequency alone, unweighted, with `hz` (the mains frequency found in the record, within 1 % of 50 or 60 Hz) and `orders` (the multiples that stand above the noise, up to the 40th, the only ones left out); null where none stands out |
| `lines` | the other lines that stand out, all left out of `noise`: `[{hz, dbv {L, R}, cross, crossDbv, polarity, common, part, named}]`. `cross` is the line's signed part of the cross-spectrum in V², `common` whether it is on both inputs, `part` its power divided by the input's noise power, for the input where this ratio is larger. `named` is true if the window names the line. Lines common to both are named if together they carry at least a tenth of the cross power and at least one standard deviation of it, and a line on one input if it has at least a tenth of that input's noise power |
| `spectrum` | `[[from Hz, to Hz, share, standard deviation, interval from, interval to, measured], ...]` by third octaves, unweighted, without the lines (`measured` by the share alone, below); the lowest bands are joined |
| `notMeasured`, `channel`, `hz` | instead of all these, the reason why there is no figure: `overloaded`; `hum` or `line` (mains lines, or another line at `hz`, more than 15 dB above the noise of the input in `channel`); `belowBand` (noise or drift below the band, for example an offset that is still settling, would add more than 0.2 % of the noise power to the cross power, or more than 2 % to one input's noise power); `step` (a step of the DC offset would add that much); `unsteady` (the blocks differ by more than steady noise allows: 5 times the variance); `short`; `notFinite`; `gap` (the same value many times in a row). `channel` is `L`, `R` or null |

A line stands out if its power in the whole record's spectrum is 40 times the median beside it on either input (15 times for
a multiple of a mains frequency already found), or if it is 3.5 times the noise beside it in the averaged cross-spectrum.

A figure is `{share, shareSd, interval, dof, power, powerSd, measured, polarity, under, dbv, ofDbv, quadrature}`.
`share` is the sum of the real part of the averaged cross-spectrum divided by the geometric mean of the two inputs'
powers over the same bins: a correlation coefficient from −1 to 1, above zero in the same polarity and below zero in
opposite polarity. It is a part of an input's noise only if both inputs are equally noisy, and parts of opposite
polarity at different frequencies cancel. `power` is the same sum in V². `shareSd` and `powerSd` are one standard
deviation. Each is the largest of three estimates: the value that the averaged spectra give for steady noise, the
scatter between the blocks in groups of 8 bins, and the scatter between the blocks over the whole band. A burst common
to both inputs raises the last one. `dof` is the number of degrees of freedom of `shareSd`, or null if it is
unlimited. It is small if a few bins, or the scatter between the 7 blocks, make up most of `shareSd`. The thresholds
below are Student's points for `dof`; `power` has its own, not given. `interval` is `share` plus and minus Student's
point for 3 standard deviations, given whether or not it is measured. `measured` is true if both `share` and `power`
are far enough from zero. For `share` the threshold is Student's point equivalent to 5 standard deviations of Gaussian
noise, and for `power` it is the point equivalent to 3. With few degrees of freedom, these are more than 5 `shareSd`
and 3 `powerSd`. `polarity` is then `same` or `opposite`, and `dbv` is the level of the correlated part. Otherwise
`polarity` is null, `under` is a bound on the size of `share` in either polarity (its size plus Student's point for 3
standard deviations), and `dbv` is the level of that bound. In 37,799 simulated records of steady noise (white, 1/f
and 100 Hz wide; input powers equal or in a ratio of 10 to 1; true shares from 0 to 10 %), the true unweighted share
was outside `interval` in 47. Of the 31,508 records that gave a bound, the size of the true share was above `under` in
1. With true shares near the smallest that can be measured, it was above `under` in 2 of 2,292. `ofDbv` is the level
that `share` is relative to: the geometric mean of the two inputs' noise powers over the bins used. `quadrature`
`{share, shareSd, measured}` is the same for the imaginary part: noise that is on both inputs a quarter cycle apart
(in quadrature). `share` does not include it. It is null for `mains`. On the simulated analyzer, `shareSd` is
typically 0.0047 unweighted, 0.0057 with A and 0.0071 with CCIR-RMS, at every rate and on every range, and up to about
twice that where the blocks happen to scatter more.

Each rate's figures are saved in that rate's record, with the other shorted-input figures, for each input wiring. The
shorted inputs are measured in the same way for both wirings. A characterisation saved by an earlier version has no
`sharedNoise`: run it again to measure it. Its standing does not change. The figure has no limit or verdict, nothing is
judged against it, and a DAC run's `meta.characterisation` leaves it out.

`GET /api/v1/analyzer/characterisation`: `{rate, wiring, figures, steps: [{key, ask, needs, default, do, reads}], stepsBalanced}`
for the connected unit at the capture rate and input wiring in use; `figures` null (and `words` saying what to do) when
none is saved. The unit's serial is never in the answer. Beside them, what the card on the Projects page, the Analyzer
page's section "Analyzer characterisation" (a row per input wiring, a column per purpose: "Characterised <day>", "Not
characterised", or "Not supported in this version") and the sheet show:

| Field | What it holds |
|---|---|
| `connected` | false: no analyzer connected (`words` says so); `others` is still listed |
| `unit` | `{label}`: the unit's label (the one its exports carry), never the serial |
| `wirings` | per wiring, unbalanced then balanced, at `cardRate`: `{wiring, state, made, rates, words, short, why, savedRates, action}`. `state`: `current`; `outOfDate` (made by an earlier version that read less, a capture rate's noise missing, or a part not run: `words` says which, and what is not judged until it is made again); `skipped` (made, with points left out: `short` is one line, "Points above 0 dBV not read (the level played to); polarity not checked.", the level that of the parts that left them out); `none`; `notBuilt` (a wiring this version cannot characterise, its DAC readings run and read `not judged`: balanced inputs before 0.51.0, none now). `why`: since 0.35.0, each reason an `outOfDate` one is out of date, apart (`[]` otherwise), as the card's cell says them; `words` stays the whole line, as a DAC run's note quotes it. `action`: `view`, `again`, `characterise` or null |
| `readout` | what is saved for unbalanced inputs, as tables: `{made, wiring, rates, noise: [{range, byRate {rate: {L, R}}}] (dBV, 20 Hz to 20 kHz), ranges: [{range, thd {L, R} (dB: H2 to H20 read nearest the range's top, power summed), thdUnderDb, clip {L, R} (dBV), clipShared (true: a record saved before each input's own clip point was read, one bound for both), stepDb, stepTo}], channelDiff {levelDb, phaseDeg, sense: "L less R"}, polarity, polarityKnown, stepsRun, notRead (the notes, each thing not read and why), notReadRows [{cause, what, fix}] (the same grouped by cause: the level each part played to, the generator's own limit, a real failure each its own row (an input overloaded, the polarity's cell not seen, a rate this run couldn't change to, a wait that couldn't be timed), and only then what was not asked for), higherCeiling {points, needsDbv, inForceDbv, what} (what a higher level would add), parts [{step, made, firmware, levelDbv}], waits, missingRates, sharedNoise}` (`sharedNoise` since 0.61.0: `{name, byRate {rate: {line, mainsHz, rows [{range, noise {share, below, level}, mains {share, below, level}, why}]}}}` in the window's words, `below` the share in dB below the inputs' noise, `line` as in `sharedNoise` below, `mainsHz` the mains frequency whose multiples stand out with more power, null where none does; null where the shorted inputs were not measured); null with none saved. A figure not read is null (a dash in the window) |
| `baseline`, `baselines` | the baseline at this rate for the page's input wiring, and for each wiring: `{state (current, flagged, none), at, rate, wiring, flags, savedRates, words}`; `savedRates` (since 0.35.0): `[{rate, at}]`, every sample rate a baseline for that wiring is saved at, so one saved at another rate only is said ("Balanced, 48 kHz: not characterised (characterised at 96 kHz).") |
| `others` | the other units with figures saved, by label: `{label, wirings, baseline, baselines}` (`baselines` since 0.35.0, one per wiring) |
| `charRates`, `chars` | since 0.37.0: the rates the card shows (48000, 96000, 192000), and per wiring and kind one state per rate, each from that rate's own record: `{wiring: {analogue: [{kind, wiring, rate, state (current, flagged, none), made, flags, why}], dac: [{kind, wiring, rate, state (current, skipped, outOfDate, partial, none, notBuilt), made, steps, why, short, words}]}}` (also in each of `others`) |
| `check384` | since 0.37.0: the card's 384 kHz line, the 384 kHz check's own state: `{rate, available, case, words, checkedAt, parts [{key, name, state, made}], failed {part, words} or null, notJudged}` (`notJudged`: since 0.38.0 the line's one sentence, "Capture only: the analyzer does not play at 384 kHz, so it cannot be characterised at this rate."; its member keeps its name) |
| `dacJudged` | since 0.37.0: the DAC kind's state at `dacCapture.rate` for the input wiring in use (`notSupported` at 384 kHz), what the banner and a DAC result's notice say |
| `readouts` | since 0.37.0: `{rate: readout}`, each rate's own record holding its loopback (unbalanced inputs) |
| `readoutsByWiring` | since 0.51.0: `{unbalanced: {rate: readout}, balanced: {rate: readout}}`, each wiring's own records |
| `sharedNoise` | since 0.61.0: the card's row "Correlated input noise", `{unbalanced: {rate: line}, balanced: {rate: line}}`, each line from that rate's own record: `{state, words, notes}`, `state` `measured` (on at least one range), `under` (only bounds) or `notMeasured` (`words` gives the cause); `notes` are the notes under it: a range with no figure and its cause, an excluded line, a part in quadrature; null where the shorted inputs were not measured; `{}` with no analyzer connected |
| `projectChange` | since 0.54.0: the state's `projectChange` as these figures were read |
| `stepsBalanced` | since 0.51.0: `steps` as the balanced procedure asks for them, each with its `prompt` id and drawing |
| `hookup` | the characterisation's own hookup, for `confirm` |
| `sheet` | `{parts, options, levels, levelNotes, level, defaultLevel, levelFor, levelOff, cablingCheck, playsBlocked, minutes, stages, stagesBalanced}`: `parts` (baseline, with its `wiring` and `wirings`; unbalanced; balanced (enabled since 0.51.0: the window offers the one of the wiring chosen on the card); and with a DAC as the source, `shorted`, the shorted inputs' noise alone, the parts that play greyed) and `options` (polarity; check384, the 384 kHz check with nothing playing; rate-wait) each `{key, label, enabled, ticked, beside}`, ticked where missing or out of date; `levels` as above; `level` null since 0.54.0 (it was 0): none is chosen when the sheet opens; `levelNotes`, `defaultLevel`, `levelFor`, `levelOff` and `cablingCheck` as below; `minutes` each part's time (`balanced` since 0.51.0, from the balanced records); `stages`: the cabling each part needs, `{stage, for, words}` in the order an unbalanced run asks for it, and `stagesBalanced` in the order a balanced run asks for it |

**The level is the person's choice.** Since 0.54.0 the sheet opens with no level chosen: `sheet.level` is null, and
`sheet.defaultLevel` (0) is what `POST /api/v1/analyzer/characterise` plays to when a request names no `level`, as
before. In the window, Start is off until you choose a level. The checks for that level then
appear. `sheet.levels[].covers` says, for each input wiring (`{unbalanced, balanced}`), what a DAC can
be judged on after a run at that level: `judgedToDbv` and `judgedToV`, the level of the DAC's test tone (RMS; across the pair for
balanced inputs) up to which its THD+N and harmonics are judged; `clipRanges`, the input ranges whose clip point is
measured; `quieterSteps`, the range steps (`[lower, upper]`) measured with a tone quieter than usual; and `words`, the
line that the window shows for the level, for example `DAC outputs up to 3.16 V RMS.` (since 0.54.1; 0.54.0 gave two
longer sentences). The voltage is the tone's:
the −1 dBFS tone of a DAC with a 1.00 V output is 0.89 V, so 0 dBV covers it. The figures are worked out from the points
the procedure plays and by the code that judges a DAC run, with each range's clip point taken as its name plus 0.5 dB.
They hold for an analyzer whose inputs clip above each range's name, as every analyzer measured so far does.

`sheet.levelNotes` (since 0.54.0), `{unbalanced, balanced}`, each a list of sentences, describes what
the levels do not cover. Since 0.54.1 the window no longer shows these sentences under the levels. The help covers the
same points.

- A tone above the figure for a level: its harmonics are `not judged`. Its THD+N is `not judged`, or `limited by the
  analyzer`, with no bound, where it is less than 9.54 dB clear of the analyzer's own noise.
- A tone below 1.58 mV RMS (−56 dBV), such as a −90 dBFS tone from a DAC: its harmonics are `not judged` at any level.
- Channels at different levels: the figures assume equal levels on both channels. If one channel is louder, it sets the
  input range for both, and the quieter channel may be `not judged` below the figure for a level.

A DAC run changes input range 1 dB below the range's clip point. This is the clip point measured on the unit or, if none
was measured, the range's name plus 0.5 dB. Since 0.55.0, a measured clip point higher than the name plus 0.5 dB counts
as the name plus 0.5 dB when the run chooses a range, if the characterisation has a harmonic measured 0.5 dB under the
name of that range. The ranges therefore change at −0.5 and 5.5 dBV (0.94 and 1.88 V RMS), and for balanced inputs also at 11.5 dBV
(3.76 V RMS), or lower on a unit that clips lower. For unbalanced inputs no harmonic is measured so near the top of the
+12 dBV range, so that range is used up to 1 dB below its measured clip point. In earlier versions, a tone just above one of these points stayed on
the lower range. No harmonic had been measured so near the top of that range, so the tone's harmonics were `not judged`,
even below the figure for the level. `sheet.levelNotes` then had a sentence about this. The highest input range is still
used up to 1 dB below its measured clip point. The levels in volts, the stop at 40.46 V peak and the peak check still use
the measured figures.

`levels[].vrms` (since 0.54.0) is the level in volts RMS.

| Level | THD+N and harmonics judged up to, unbalanced | balanced | Clip points measured |
|---|---|---|---|
| 0 dBV | 0.94 V | 0.94 V | none |
| +10 dBV | 3.16 V | 3.16 V | 0 and +6 dBV ranges |
| +16.5 dBV | 3.16 V | 6.30 V | 0, +6 and +12 dBV ranges |

`sheet.levelFor` (since 0.54.0) lists the parts that need the choice, `unbalanced` and `balanced`: the loopback of the DAC
characterisation is the only step that plays above 0 dBV. The baseline plays up to 0 dBV, the settling time −2 dBV, the
swap −8 dBV, and the shorted inputs, the polarity and part 1 of the 384 kHz check nothing, whatever the level. If none
of the parts in `levelFor` is ticked, the window greys out the levels and shows `sheet.levelOff` ("The ticked parts play
nothing above 0 dBV."). It then starts the run at 0 dBV, after you confirm the checks for that level. `sheet.cablingCheck` (since
0.54.0), `[{for, words}]`, describes the check of the cabling. The window shows the first entry whose part is ticked. In
every run, the check of the loopback's cabling passes before any tone above 0 dBV plays. If only the baseline is ticked,
the cabling is not checked, because nothing plays above 0 dBV.

The characterisation is made on the loopback of the wiring the job is for (`wiring`), whatever wiring the Project
page names: the outputs are armed for it and the inputs taken as it for the whole job, and the figures are saved for
it. A DAC run looks the characterisation up by the project's input wiring, so a project whose inputs are wired
balanced is judged against the balanced record, and a DAC run read with balanced inputs gives its readings as `not
judged` only where no balanced record stands (none saved, or out of date). The generator is held at least 8 dB under
its output range's full scale, so the analyzer's own harmonics are read up to about +10 dBV (3.2 V) with unbalanced
inputs and about +16 dBV (6.3 V) with balanced ones, and only at a level that high chosen on the sheet: a DAC output
louder than that cannot be verified at full level. Its harmonics are `not judged`. Its THD+N, SINAD and ENOB have no
bound. They are `not judged` if they are at least 9.54 dB clear of the analyzer's own noise and known harmonics, and
`limited by the analyzer` if they are closer.

### The 384 kHz sample rate: the analyzer's own check

The 384 kHz sample rate (`analyzer.capture384`, `analyzer.rate` 384000, `dac.capture` 384000) is offered for the analyzer
connected once its own 384 kHz check has passed in both parts with the firmware it runs now (the owner's decision of
15 December 2026). `GET /api/v1/analyzer/check384` → `{available, case, words, why, checkedAt, connected, parts,
tolerances, notMeasured, figureHints, running}`: `case` is `noAnalyzer`, `notChecked` (never run on this unit),
`partMissing` (one part not run), `failed` (a part saved failed: `words` "Its 384 kHz check failed on 14 Dec 2026"),
`notJudged` (since 0.69.0: in a saved part, part of a recording may be missing),
`otherFirmware` (a part saved with other firmware, or a firmware that can't be read: counts as not made) or `passed`;
`words` is the case in twelve words at most (what the greyed control says), `why` two or three sentences, and
`checkedAt` the date of the check availability rests on (`GET /state`'s `capture384` begins the same, its `parts` a dict
`{quiet, dac}` of each part's state; here `parts` is a list). Each of `parts` (`quiet`, then `dac`) gives `{key, name,
hint, state, made, madeWords, firmware, rows, notes, head, steps, reads}`: `state` is `none` (not saved, or saved in a
shape this version can't read), `failed` (saved, but not whole: a figure this version reads missing, or not passed),
`notJudged` (since 0.69.0: part of a recording may be missing; to be run again),
`otherFirmware` or `passed`; each row `{id, figure,
where, input, at384, at192, readUnit, value, unit, limit, verdict}`: the figure read at 384 and at 192 kHz (in
`readUnit`), the figure judged (`value`, in `unit`: their difference, or the reading itself where only 384 kHz reads it),
its limit in words and its verdict (`pass`, `fail`, `not read` or `not judged`; only `pass` counts as passed). A part that failed is saved
with its rows. `tolerances` lists each limit `{name, figure, value, unit, from}`, `notMeasured` what the check does not
measure (the response from 86 to 173 kHz, the level calibration beyond its two tones, the rejection above 192 kHz, the
inputs' absolute polarity at 384 kHz), `figureHints` each figure's hint. `GET /api/v1/analyzer/check384.csv`: the same as
CSV, a row per figure (`part, figure, where, input, at_384_khz, at_192_khz, read_unit, figure_judged, unit, limit,
verdict`), then a row for each thing not measured; `POST /api/v1/analyzer/check384/export` `{path}` writes it to a file
(`{path, bytes}`). The
check is saved for the unit (beside its characterisation, under its serial, the simulated analyzer's marked apart so
that it never stands for a real unit whose serial reads the same; the serial is never in any answer), not for a
project: it reads the same in any project or none. Every connection opens the analyzer at 192 kHz or below; settings
that ask for 384 kHz (a project opened, a launch, a reconnection) are kept aside meanwhile, nothing lost, and honoured
once the analyzer is identified and its check found passed with the firmware it runs, else put at 192 kHz with a line
in the log naming the case. Since 0.59.0, this also applies to `analyzer.capture384` set to `On` with a lower sample
rate, in a project whose `dac.capture` is 384 kHz. Nothing takes the analyzer at 384 kHz where it is not offered: a
job, live mode or a characterisation started there is `409 not_available` and the analyzer is put back at 192 kHz.

`POST /api/v1/analyzer/check384` `{part, by?}` → `202` with the job (kind `check384`); its first prompt says what to
connect (`POST /jobs/{id}/continue` once done). `quiet`, nothing playing: the inputs shorted (the page's hookup
withdrawn as it starts); for every input range the noise at 384 kHz against the noise at 192 kHz, to 20 kHz and to
80 kHz, within 1 dB; the largest line from 20 to 192 kHz at 384 kHz, its level at most −100 dB re the full scale of
the range it was read on; 20 s captured at 384 kHz with no block lost or short (gaps, restarts, stalls, late and short
blocks, each counted once); the true rate from when the blocks arrived (on the simulated analyzer, its own time base),
within 1000 ppm of 384 kHz, a coarse guard. `dac`, with a DAC this computer plays to: as for any DAC test, a project,
a digital `dac.source`, the DAC hookup confirmed and the DAC checked (PCM only); a 997 Hz tone at −1 dB re L1 and a
19.1 kHz tone at −20 dB re L1, and the 997 Hz tone on the left channel alone, played by the route in force (the test
files, played by this computer or a person, or the audio device, held as the part is asked for; in demo mode the
simulated player), from the settings as they stood when it was asked (one snapshot for both rates), read at 192 kHz and
then at 384 kHz; both of the DAC's channels connected, in a PCM format. 192 kHz is the reference: before anything is
compared, neither reading overloaded, every part read at 192 kHz with a tone seen, each input's 997 Hz tone found
within 1000 ppm, within 6 dB of the level the DAC's check gives (which must be known) and 40 dB over the rest, each
input's 19.1 kHz tone found within 1000 ppm and within 6 dB of its place 19 dB under the 997 Hz tone, the left channel
alone found on IN L and at least 40 dB under on IN R; else the part could not be read. A tone found at 192 kHz and not
at 384 kHz (a DAC muted during the 384 kHz reading, a capture there that heard nothing) is a failure, saved, its rows
saying "not found at 384 kHz": run it again. Without the DAC's checked maximum when a rate's tones are about to play,
nothing plays (never a default level) and nothing is saved. Once valid, the 997 Hz tone's level within 0.3 dB, its
frequency within 100 ppm and its THD+N to 20 kHz (±12 Hz round the tone left out) within 1 dB, the 19.1 kHz tone's
level within 0.3 dB, the left channel alone at least 40 dB under on IN R at 384 kHz. The
analyzer's outputs never play in either part (at 384 kHz the driver sends zeros). The rate changes inside the job and is
put back after it, whatever the ending, with the input range: as it was where that is offered now, else 192 kHz and the
switch Off; a setting changed meanwhile never blocks the way back (the settings are clamped and the analyzer opened at
192 kHz, said in the log). Refusals, in order: another part `400 bad_request`; no analyzer `409
not_connected`; `409 rate_mismatch`; a job running `409 busy`; a serial that can't be read `409 unit_unknown`; then for
`dac`: `400 dac_source_needed`, `409 no_project`, `409 dac_hookup_not_confirmed`, `409 dac_not_checked`, a DSD format
`400 bad_request`. While a part runs or waits, the settings can't be changed: `PATCH /settings`, a setup or preset,
Undo, Redo and revert, a project opened, closed or made, and `POST /connect` are `409 busy`, the words naming the
check (as is any measurement, sequence, live mode or characterisation started meanwhile). A part that is read is saved,
passed or failed, with the firmware read as it started; one that could not be read (cancelled at any moment before its
record is written, the analyzer unplugged, the stream's own transfer error, another unit or firmware at its end, an
overload, a tone missing at 192 kHz, the DAC's checked maximum gone, an error) saves nothing, the record there before
stands, and the job's `error` says why. A saved part counts as passed only when whole: every figure this version reads for it there,
each finite and passed.

## Results

Start with `GET /api/v1/results/{m}/readings`: every reading of the run on show as rows of text, as the window and
the report print them. `GET /api/v1/results/{m}` has the same as numbers, with the graph's arrays; the sections
below say, measurement by measurement, what is in it and which settings shape it. Before any run, `results` is
`null` (the call still answers 200).

Since 0.24.0 results, checks, graphs and views carry the industry's names too (docs/terminology.md, part 2). Nothing a
script addresses by id or key has changed (a failed check's notice keeps the id 0.23.0 gave it, "failed:" and the
check's name then, `failed:Left and right not swapped` for Channel identification): a result is found by its `id` (`present.figures[].id`, the `figure` rows
of the CSV's readings at full precision), a check by its `family`, a view by its `id`, a setting by its key; the CSV's
header keys (`reading, L, R, how it stands, table`) are as they were; a `reading` row of the readings at full
precision keeps the `key` it had (`Channel match, R−L`, `Level`, a sub-row's `the largest sample`), the column beside
it giving today's name; its `standing` column keeps the stored value (`below the noise`, `a bound`), which a person
reads as "below noise floor". What a new run stores is what 0.23.0 stored (a converter's view titles say "against",
its parts' `partWords` as before, its procedures' labels and summaries as before: each shown under today's names, at
the places a name stands), with three exceptions: a run's flags name a failed check by today's name ("Channel
identification failed" for "Left and right not swapped failed"), a converter run's path-checks sentence names its
checks so, a check named for a fault with its finding ("In this run, confirmed: Stream continuity, De-emphasis (none
found)"), and a DSD check's note reads "found the way the maximum input
level is found". What changed is text, read as the window shows it:

- a result's, a check's and a view's `name` in `present` (`Gain matching` for `Channel match`, `Stream continuity` for
  `No dropouts`, `THD+N vs input level` for `THD+N against level`), `present.record[].title` and its rows, a check's
  summary and evidence, the evidence tables' heads (`Result`, `Status`, `Result vs what limits it`), the column heads
  of the run's tables (`Result`, `Status`, `Measurement`, `Type / parameter`), a step table's title (`Sweep data` for
  `Every step`) and a level sweep's `steps.unit` ("dB from the maximum input level");
- the row names of `GET /api/v1/results/{m}/readings` and of the CSV's readings block, and of runs side by side
  (`GET /api/v1/compare` and its CSV): `RMS level` for `Level`, `Gain matching, R−L`, `Gain matching, R−L, at 1 kHz`,
  `Interchannel phase, R−L`, `Interchannel phase, R−L, largest`, `SNR re 6 dBV` for `SNR against 6 dBV`, `SNR re
  rated output, …`, `Out-of-band noise, 20 to 24 kHz`, `Lower −3 dB cutoff` and `Upper −3 dB cutoff` for `−3 dB, low`
  and `high`, `Round-trip delay`, `Modulus margin`, `DUT input sensitivity`, the sub-row `  sample peak`, a figure
  under the noise "below noise floor";
- a converter's series labels and view titles as shown and in the CSV ("vs" for "against", today's names), the
  `label` of `tvl.xAxis` (`X-axis`) and of `fscale` (`Frequency scale`) in `GET /schema`;
- the built-in sequence files' descriptions and step names (`Noise and hum, as SNR re {level}`, "THD+N vs input level
  and gain non-linearity", "the maximum input level", "intersample peaks and headroom").

Checks are named for the thing tested, never with a leading "No" (13 December 2026): "No gain compression" is `Gain
compression`, "Frequency instability" `Frequency stability`, "Spectral leakage" `Spectral leakage below noise`, "No
de-emphasis applied" `De-emphasis`, "No tone found" `Tone found` (each check's `family` unchanged); a check named for
the fault it looks for carries its `finding` (checkTable's rows, above), and where it failed the checks line, its
notice and the run's flags say it ("De-emphasis: de-emphasis applied"), as does a converter run's stored sentence of
its path checks ("confirmed: De-emphasis (none found)").

A limit rule saved or sent under a row's earlier name is read as today's row (app/terms.py, `rule_reading`, a
converter's row by its label with its qualifier) and judges the same result; the verdict's `more[].reading` gives
today's name, a verdict a run saved is shown with today's, and the window's limits editor saves the rule back under
today's name. A run saved earlier is shown under the new names; its record is not rewritten.

- `GET /api/v1/results/{m}`: the run on show, analysed with the current settings: `{measurement, runId, created, results,
  verdict, changes, annotations, own, headline}` (`created`: when the run was made; the window keeps a run's checks off
  the banners while a job started after it runs, as they are that run's). `headline {text, good}` is the run in a sentence of plain words (what
  the reading is, what it is mostly made of, whether it is the analyzer's own) and the figures usual for that kind of
  reading: a yardstick, not a verdict. `ungraded {L, R}` is there only where limits are on, nothing failed, and a channel
  could not be judged against a limit for this measurement (since 0.52.0 any channel with no figure, or a bound, a range
  or a rounding that can't settle a limit, its own or a rule's; before, IMD and Crosstalk where each channel's range
  straddled the page's limit), so `verdict` is null: the words for each channel; the window says "Not judged" where the
  verdict would stand, the words in its title.
- Level & distortion (`thd`), from either source, also carries how its page shows the run: `analysis` is `"as
  measured"` (the run's stored results and grade, never recalculated: the default for every run put on show) or
  `"analysed again"` (under today's analysis settings: so after an analysis setting is changed, or when asked; see
  "Opening a run" under `POST /runs/{id}/open`);
  `gradedNow` is true where its stored readings were graded against today's limits: since 0.44.0 only on request
  (`regrade`, below), before it whenever the limits had changed since the run;
  `drawnAgain` where only its spectrum, a display, was drawn again for today's frequency axis. `POST
  /api/v1/results/{m}/analysis {mode}` sets it for Level & distortion, the three stepped sweeps, Noise & hum,
  IMD and Data logging (`"as measured"` or
  `"analysed again"`; 400 for a page not built on its presentation).
  `present` is the page's presentation, made from the run as it was saved (app/present.py): `{v (2: `problems` and
  `checkRows` of version 1 are gone, their content in `notices`, `flags` and `checkTable`; `line` and
  `checks[].evidence` take the shapes below), source ("analogue" or
  "dac"), mode {analysis, runId, created}, stimuli [{id, name, level, re, hz, default}] (each part by its real level,
  "−1 dBFS", never its code; the default 1 dB below L1), views [{id, name, trace ("full", "reduced": only what an older
  run saved, "none"), stimuli, per}], figures [{id, name, card, order, stimulus, per {L, R | LR | R−L | L→R, R→L: cell},
  standing, why, detail, graded}], missing [{id, name, why}] (a card's figure with nothing read: one line, not a card),
  checks [{id, family, name, guards, scope, verdict, symbol, label, mark, labelWord, cell, whyWords, do, reason,
  reasons, stimulus, coverage, affects, material, count, evidence {head, rows, words?, stored?}}] (each as its producer
  made it, once: `label` one of confirmed, failed, missing and unusable (both said "not checked"), inconclusive,
  limited ("limited by the analyzer"), signal ("limited by the test signal"), noted, none ("does not apply"),
  unrecorded ("reason not recorded": a run saved before reasons were), from the producer's word and `reason` through
  dac/names.py `describe`; `reason` the code every member shares, or "several" where they differ, `reasons` each
  member's own (a code or a list of them); `count` the analyzer's own margin's figures by standing, `{by {standing:
  n}}`; `stored` the long words of a run saved before, where no rows say them), checkTable {run
  [rows of the whole run], tone [rows made tone by tone, each with `cells` by part], columns [{id, name}], flat (one
  tone: one table), counts {label word: n} (worst first), marks {label word: [mark, label]}} (a row a check by its
  plain name, its label its weakest member's; since 0.24.0 a row of a check named for the fault it looks for, Gain
  compression, Word-length reduction, Zero-data auto-mute, Out-of-band energy or De-emphasis (dac/names.py
  `FAULT_NAMED`), carries `finding`: what it found, read beside `name` and `labelWord` ("Gain compression", "none
  found", "confirmed": no compression found), the check page's Found where it has one, its short reason or fault
  where it failed, "none found" where it passed with no words of its own (since 0.43.0 Word-length reduction's is "No
  rounding detected", or "No rounding to 16 bits detected" where the width is known), absent otherwise),
  notices [{id, level ("bad", "warn"), cause, text, head, count?, rows, action}] (one per cause, failed first, at most
  160 characters; `head` the few words its flag says), flags [{level, mark, text}] (the run's worst, then its first
  reservation: each the head of its notice), figures' `said {standing,
  per, reason}` (a card's standing once and its reason in at most eight words), grade {state ("pass", "marginal",
  "partial", "fail", "ungraded"), metric, figure, channels, unsure, limit, qualifier, inForce, rules}, line {level,
  head, text, limit (the limits' PASS or FAIL in words, "" where none failed)}}`. A cell is `{value, text,
  unit, kind, bound, interval, standing, why, alt}` (and `vectorRange` where the reading has it): the value, bound,
  interval and standing copied from the reading
  (never judged again), a bound and an interval's ends rounded outward, the reason a claim needs kept in `why` whatever
  its length ("at most …, perhaps nothing", "relative to an unverified input"); L and R are one cell (`LR`) only where
  every field agrees. Standings: verified, measured, between, a bound, below the noise, limited by the analyzer,
  limited by the test signal, limited by the window, not judged, withheld, clipped, not measured. Keys added beside
  these, none of them replacing one: a check's `topic` (its Guide topic), `tip` (its result's hover line), `compared`
  (the two-ranges check: the input ranges it compared), `quiet` (a member said by its failed sibling), `atNames` (where
  a stream check failed, by tone and input range) and `evidence.shown` `{head, rows, numeric, more?}` (the table the
  window draws, all strings; `more` the producer's whole finding beside a row, or null; `evidence.head` and `rows` stay
  as the run's words give them); a checkTable row's `hover` and `topic`, checkTable `failedNames`, `notedNames` and
  `topic`; a cell's `limitOf` (the analyzer's own figure a reading limited by it was held against: noise or THD+N, by
  what the reading is); a figure's `said.words` / `said.perWords` (the standing as the card says it), with
  `said.cardReason` only where the card's own note already says part of the reason (what is left of it; since
  0.74.0); and
  `recordShared [{text, raw, kind ("departure", "clause"), count (readings)}]`, what "All results" says once above
  its tables (the `record` itself unchanged). Since 0.9.1 a check's name where shown (`checks[].name`, checkTable
  rows, `present.record` section titles, the rows of `/api/v1/results/…/readings`) is its plain display name, which may
  change from version to version ("Continuity" is now "No dropouts"); its ids and the run's stored records are
  unchanged, so a program matches on `checks[].family` and `id`, a checkTable row's `family` and `members`, a
  `present.record` section's `family`, and the run's own `checks` (stored names and ids), never on the words. A
  check's verdict:
  confirmed, not shown, cannot tell, failed, noted (an after-run note explaining a figure: an analogue check's "ok"
  is never read as confirmed) or not applicable, each with its sign. Against the analyzer's own, each channel stands on
  its own margin, and a figure under a weighting or detector the baseline has none of has no such standing.
  Each figure names the tile the page draws it in (`tile`): a card is that tile, said by the same rules as the tiles
  of every other page, its stimulus beside its title and each channel's standing apart. `record` (a DAC run) is every
  reading of the run as the report's tables have it, a section per procedure, a row per reading with its L and R and
  the producer's notes: what "All results" shows (an analogue run's is every tile). A DAC run's views include `kept`,
  the remainder floor and fitted lines the run saved, drawn under that name (and what its spectrum draws without its raw
  capture). The state's `analysisMode` gives each such page's mode for its run on show; a mode belongs to the run it
  was set for, and a run put on show, made, deleted or restored is shown as measured.
  Since 0.11.0 the three stepped sweeps (`tvf`, `tvl`, `xtalk`) carry `analysis`, `gradedNow`, `drawnAgain` and
  `present` too, from either source (app/present_sweeps.py), and are shown as measured when put on show (`POST
  /api/v1/results/{tvf|tvl|xtalk}/analysis` sets their mode as for `thd`). Their `present` has the same keys, and
  beside them: `kind: "sweep"`; `steps {title, head, top [[group, columns]], numeric, rows, flags, axis, said, unit}`,
  every step a row of one table (its frequency or level, then each channel's figures; `allRows` what every row's note
  shares, said once above the table; `index` each row's step in the run, a frequency or level sweep's only, for its
  spectrum and waveform; `top` the names a header splits
  into columns, "THD+N" over L and R; a step left out of the curve a row of its own saying so; `flags` each row's notes,
  `axis` its frequency in Hz or its level, `said` the step as a sentence names it); a figure's `rows` (the steps it was
  read at), `detail` ([what, words, ""] rows its Detail says above the steps), `hover` and `topic` (its name's hover
  line and its (i)'s Guide topic), `quantity`, `count` (a count, never a standing) and a cell's `where` ("at 63 Hz"),
  `own {value, bound, margin}` (crosstalk: the analyzer's own loopback crosstalk at that point, from the baseline) and
  `whyWhole` (a DAC dash's whole reason where its card says a few words); `gradeFigure`, the figure the page's limit
  grades; a DAC sweep's `parts [{id, name}]` (its steps' records, "997 Hz, L driven, −20 dBFS", the columns of
  checks made step by step), `stimWord` ("Level") and `stimuli` (the levels a frequency sweep's THD+N was read at, the
  highest the default; none for a level sweep, whose levels are its axis); an analogue check's `atRows` and `atNames`
  (the steps it was found at). A sweep's stored after-run checks gain `id`, `outcome`, `reason`, `affects` and `at`
  beside their `level` and `text` (a run made before keeps its checks as saved: each its own row, its words as they
  were). A crosstalk point within three times (9.54 dB) of the analyzer's own loopback curve stands "limited by the
  analyzer"; one given as a bound keeps its bound and takes no standing from the curve. Opening a run: as "Opening a
  run" under `POST /runs/{id}/open` says.
  Since 0.12.0 Noise & hum, IMD and Data logging (`noise`, `imd`, `trend`) carry `analysis`,
  `gradedNow`, `drawnAgain` and `present` too, from either source (app/present_pages.py), are shown as measured when
  put on show, and `POST /api/v1/results/{noise|imd|trend}/analysis` sets their mode as for `thd`. Their `present` has
  the same keys, and beside them: `kind: "tables"`; `tables [{id, title, head, top, numeric, rows, note?, empty,
  allRows?}]`, what the run read as rows (Noise & hum: `lines`, each mains line, and `floors`, the noise read on each
  input range where the run read them; IMD: `products`, each product of the pair (a DAC run's, pair by
  pair), `gaps` (a multitone's), `notches` (noise power ratio) or `steps` (a sweep's); Data logging: `readings`,
  one a row), all strings, `top` the names a header splits into columns; a figure's `table` and `rows` (the table it
  was read in and its rows there), `detail`, `hover`, `topic` and a cell's `where`, as on the sweeps; a DAC run's
  `stimWord` ("Signal"). The run line's `stopped` says where a run of readings over time was stopped ("at 3:52 of
  1:00:00; the readings so far are saved", after the line's "Stopped before its end"). Their after-run checks that
  their producers save without an id (the
  clipping of an input, the mains under a product, a multitone's hum, a notch's line, a channel not judged, a sweep's
  stop) are named by the words their producer opens them with (dac/names.py `UNNAMED_CHECKS`): their `id` in
  `present.checks` is that name's (`imd.low_on_mains:0`), their stored record unchanged. Figures by id: Noise & hum
  `noise` (named by its weighting and detector), `ownMargin` (how far above the analyzer's own: a dash and "no
  analyzer figure for …" where the weighting, detector or band has none), `hum`, `largestLine`, `a`, `c`, `hiss`,
  `density:1000` (and `:100`, `:10000`), `band:audio`, `band:noHum`, `band:wide`, `oob`, `snr`, `offset`, …; a DAC's
  `idleNoise`, `powerLine`, `#largestLine`, `#ownMargin`, `ownNoise:zero`, …; IMD `imd` (or `npr`, or a
  sweep's `worst`, `best`, `at1pct`), `d2`, `d3`, `higher`, `level`, …; a DAC's `diffFreq`, `modDist`,
  `pairProducts:<pair>`, `multitoneResidue`, …; Data logging `levelDrift`, `levelSpan`, `levelJump`, `thdnMax`,
  `thdnMin`, `balance`, `hz`, and each quantity's statistics (`level:first`, `thdn:sd`, …); a DAC's `gainStability`,
  `clockPpm`, `clockDriftOverTime`, `clockSigma`. `GET /api/v1/live/latest` gives Noise & hum's live result its
  `present` beside it, so its page draws the live view with the same cards and tables. A live result of Level &
  distortion also has `present`. The window uses it when `resultLayout` is `"ledger"`. With `"columns"`, the window
  shows the live cards. `present.drawnWith` holds the page settings used to make `present`. For a view held after
  Stop, these are the settings at the time of Stop.
  Since 0.13.0 the four pages only a DAC plays, Noise modulation, Out of band, Low-level signals and J-test and jitter
  (`nmod`, `oob`, `lowlevel`, `jtest`), carry `analysis`, `gradedNow`, `drawnAgain` and `present` too (app/present_pages.py),
  are shown as measured when put on show, and `POST /api/v1/results/{nmod|oob|lowlevel|jtest}/analysis` sets their mode
  as for `thd`; a DAC run is their only source. Their `present` is a DAC run's of the pages of tables (`kind: "tables"`,
  `stimWord`), its figures each a reading the run stored, by its key, with a cell's `where` (the band, tone or line the
  reading's own notes or label give) and a figure's `table` and `rows`: Noise modulation `sigModNoise`, `noiseModLow`,
  `noiseModLowExpected`, tables `sigbands`, `lowbands` and `levels` (the levels played, from the procedure's record);
  Out of band `oobNoise`, `images`, `wideImage`, `stopAtten:1`, `passEdge`, `overloadLevel`, …, tables `images`,
  `compression`, `peaks`; Low-level signals `lowtoneDbfs`, `staircaseSmallestStep`, `staircaseWorstError`,
  `idleSpectrum:slow`, `truncWorst`, `offsetToneSpread`, …, tables `staircase`, `offsets`, `idle`; J-test and jitter `jtest`,
  `jtestControl`, `jitter`, `jitterSkirt:hi:<hz>`, …, tables `lines` (each line beside the tone, its offset from the
  tone, the J-test's and its control's level) and `skirts`, `pairs`; a DSD run of Out of band `ultra20to50k`,
  `ultra40to100k`, `ultraReach`, `dsdFilterCut` (table `dsdfilter`), of Low-level signals `h2:-60`, `h3:-60`, `whose:h2`, `whose:h3`
  (tables `whose`, `harmonics`, `harmonics3`); Noise modulation's levels table lists every level played, and the idle
  noise is a table of its own (`idle`). A table's cell reads as its card does; a time is in ps, ns or µs as the
  report gives it. Every other reading is in `present.record`, procedure by procedure, as before. A stimulus is named
  by what it is ("20 kHz at −1 dBFS", "the J-test", "the tone on +0.5 of full scale"), where the name had said
  "digital zero" of a part with no level of its own. `present.views` lists the page's own views first, in the order of
  its Graph setting, a view with nothing saved left out, Clock last; `views[].more` marks a view the window folds under
  More. `present.missing[].measured` tells a card the run played and could give no figure for from one it never played;
  `present.judgesOwn` says whether any reading of the page is of a kind its characterisation judges; a table's
  `allRows` holds a note every row shares, its rows' notes then empty. A run of these pages whose stored result is
  empty answers `noResults`, as one saved with none. Their result keys, their stored record and what the report and
  the CSV read are unchanged; the window no longer draws them with the tiles. On every page built on its presentation, a result's `appVersion` is the run's own record's where the
  project's list of runs saves none (it was null there, which read as a run made before reasons were recorded).
  Since 0.14.0 the DAC check page, "DAC: device and path" (`dac`), is drawn from its run's presentation too
  (app/present_check.py): `GET /api/v1/results/dac` carries `analysis`, `gradedNow`, `drawnAgain` and `present`, the run
  is shown as measured when put on show (its recording read only by `POST /api/v1/results/dac/analysis`), and a run
  whose stored result is empty answers `noResults` (and `GET /api/v1/runs/{id}/results?analysis=measured`, the overlay
  route, answers it alike). Its `present` (`kind: "tables"`) adds `summary`: `{line: {level: "ok"|"warn"|"bad", text},
  rows: [{id, kind: "check", name, family, found, label, mark, labelWord, why, do, reason, where, hover, topic}],
  notes: [{id, name, text, hover, topic, label}]}`: a row each check of this run (a row of `checkTable` by its `id`,
  its evidence there), its `labelWord` the word the run stored for it (never changed by its reason), what it found in
  figures from its own record (`found`, never more than the record says), why in a few words and what to do (`do`);
  `notes` what is no check of this run, under the table: the polarity on PCM ("not read by this check"; a DSD run's is
  its card) and the readings limited by the analyzer or the test signal, counted. The line counts every row, each word
  apart, and the checks the shorter set of path checks did not play (`reason: "not-played"`) apart. `asPlayed`:
  `[{key, group: "device"|"said", name, run, why}]`, what the run recorded of the route, device, format, read-back,
  room temperature, de-emphasis and what was said of the DAC, `run` null with `why` where it recorded none ("not known"
  where it recorded a value as not known; "not recorded with the run" where it saved none). Figures by id: `l1Dbfs`, `l2V`
  (each channel's reading with its bound and standing, else the record's), `#fullScale`, `clockPpm`, `#drift`, `#sigma`
  (each with "Fitted on" in its `detail`), `gainDbVfs`, `compressionFs`, `powerLine`, `powerLineReL2`, and a PCM
  record's `dsdOffsetDb` where one is saved; a DSD run's `sacdV`, `dsdOffsetDb`, `dsdPolarity` (degrees, its word in
  `where`), `#l1sacd`, `#l2dsd` and, where its run saved them, `gainDbVfs` and `compressionFs`. A run of one channel has
  its figures under that channel alone. `figures[].both` marks one figure of both channels (the clock's). Table `mains`
  (the mains lines on digital zero by frequency). `present.record`: the record's sections in the page's words, each
  cell whole (`whole`), the last, "Each signal played", a row a signal (`fold`: drawn folded closed). `present.views`:
  `clock`, `spectrum`, `levels`, `clock-s-ns`, and an older check's series saved only by its procedure by its own name.
  On this page alone, a path check that saved no reason of its own has its `reason` read from its own figures
  (dac.names.path_reason), "lock and switching" is named "DSD locks and stays locked", and a failed path check is
  named by its fault in `checkTable.failedNames` and the notices ("Channels crossed", "Channels mixed", "Right tone on
  the left input", …); every other page, the record, the report and the CSV say them as 0.13.0 did. Its result keys and stored record are
  unchanged; the window no longer draws its tiles or the DAC card above them.
  Since 0.15.0 the four pages only the analyzer's generator plays, Frequency response, Output & input impedance,
  Impedance and CMRR (`fr`, `zout`, `imp`, `cmrr`), are drawn from their run's presentation (app/present_analog.py):
  `GET /api/v1/results/{fr|zout|imp|cmrr}` carries `analysis`, `gradedNow`, `drawnAgain` and `present`, a run is shown as
  measured when put on show (its recording read only by `POST /api/v1/results/{page}/analysis`), and a run
  whose stored result is empty answers `noResults`, the overlay route `?analysis=measured` alike. Frequency response and
  Impedance are pages of tables (`kind: "tables"`): Frequency response's one table, `marks`, the response at the
  frequencies `fr.marks` names (a row a frequency: against the reference frequency, the gain, the phase, L and R, a note
  where it was read at the nearest point or not read). Output & input impedance and CMRR are stepped (`kind: "sweep"`):
  `steps` titled "Every tone", a row a tone (|Z|, phase, damping factor and level change, a column of notes only
  where a tone has one; CMRR's rejection, a bound "> " where nothing came through or the hum was in it, and the two passes'
  gains, or with IEC's method the lower leg's, the balanced source's and each leg's). Impedance's figures are of the part
  on the jig, never of a channel: their `per` key is `Part`, and `present.columns` is `[["Part", "The part"]]`; a
  response read against the right input names its columns `[["L", "L over R"], ["R", "R, the reference"]]` and says so
  once in `present.pageNote`. `present.compact` (true on these pages) asks for All results' compact table: where a
  figure was read beside it, each channel's standing and reason in one column, named by its channel where the two
  differ; a row's name opens its figure's Detail as a card's does. A run whose input clipped has every measured figure's
  standing `clipped` (its value, its sign and its reason kept; a value as typed, with no standing, is left as it is),
  its notice saying once that no figure is the device's. A value the run took as known or as typed (a stepped run's
  delay, a typed Sd or Re) has no `standing`, its `why` saying which. A run of one channel has no cell for the other,
  and `present.columns` names its one channel. A run saved before `channelsPlayed` reads its channels from
  `tone.channels`; corners saved before `corners.against` are against what the run's own `fr.bwRef` named.
  Frequency response's limit grades `departure`, the largest departure from the reference frequency (the lowest or
  the highest, whichever lies further, signed; the run saves no frequency for it): `grade.figure` is `departure`, and
  where one channel fails and the other passes, the failing channel's cell says "over the ±… dB limit" (by this page's own limit alone, `ownPerChannel`, never
  another limit's; nothing with limits off). Referred to the right input, only L is graded: `departure` has L alone. Figures by id:
  Frequency response `gain1k` or `lOverR1k` (to two places, as the run's line and its device-gain check), `departure`,
  `lo3`, `hi3`, `lo1`, `hi1` (a corner past the sweep a bound, `<` or `>`, rounded outward), `flatMin`, `flatMax`, and
  `lOverRMax`, `withinLo` and `withinHi` (only with the limit in force), `phase20`, `phase20k`, `gd20`, `match1k`,
  `matchMax`, `phaseApart`, `phaseApart10k` (`R−L`), `sweepThd`, `sweepThdMax`, `coherence`, `coherenceMin`,
  `stepRise`, `stepOvershoot`, `stepRing`, `stepSag`, `delay`, `averages`, `steps`, and with the loop gain `pmHigh`,
  `gmHigh`, `pmLow`, `gmLow`, `loop1k`, `feedback1k`, `closest`, `peaking` (key `L over R` where the loop was read so);
  Output impedance `z1k`, `df1k`, `dfMin`, `worst`, `zLo`, `zHi` (named for the tones the sweep played first and last,
  26.4 Hz for the series' 25 Hz, the series' own name in the Detail; with no loudspeaker set `change1k` is the fourth card),
  `speaker`, `speakerMax`, `speakerMin`, `seriesR`, `seriesL`, `change1k`, `steps`, and of an input `z1k`, `rp`, `cp`,
  `zLo`, `zHi`, `change1k`; Impedance `z1k`, `phase1k`, `r1k`, `x1k`, `zMin`, `zMax`, `z20`, `z20k`; CMRR `worst`,
  `atMains` (the mains the run was made on, its own Noise & hum setting), `at1k`, `at10k`, `at20k`, `atOther`,
  `counted` (named with the number of tones), `cmDrive`. A CMRR mark inside the sweep that a left-out tone kept from
  being read says so ("not read: a tone beside it was left out"); one a tone lies on is read at that tone. Every tone's
  frequencies are written as everywhere else ("26.4 Hz", "16 kHz"). Their checks saved without an id are read by their opening words (dac.names
  UNNAMED_CHECKS) as checks of their own, `present.checks[].id` that name's (`zout.load_unchanged:0`), a warning
  "cannot tell" (inconclusive), a failure "failed", a note "noted", as the run stored them; the reasons these pages
  brought have keys of their own (`right-ref-missing`, `fr-stopped-early`, `cm-nothing-through` beside the converter's
  `reference-missing`, `stopped-early`, `nothing-through`), and each that is not confirmed says what to do where there
  is something to do. `PUT /api/v1/speaker` with a curve also chooses it (`zout.spk` `Imported`). A loudspeaker curve
  imported or cleared, like a setup's response correction, leaves an Output &
  input impedance run shown as measured so, nothing of its recording read, until recalculated. On a converter project these four
  pages offer no Run, Continuous or Check hookup (each disabled, its hover the page's line), draw no graph and no
  Limits, and a run of one of them asked for there, by the API or a sequence, answers 409 `dac_source_set` with the
  page's own line ("Not read on a DAC project. …"). A saved Frequency response run's graph draws its own reference and
  offers the views its stimulus gave (L over R where it was read against the right input; Coherence for a noise run),
  whatever is chosen today. Their result keys, their
  stored record and what the report and the CSV read are unchanged; the window no longer draws their tiles, the
  headline sentence over them or Frequency response's table under the graph.
  Since 0.16.0 Square & triangle, Maximum output, Switching transients, the Signal generator and Wow & flutter (`wave`,
  `maxout`, `pop`, `gen`, `wf`; analogue runs alone) are drawn from their run's presentation too (app/present_analog2.py),
  in the same form as the four above: `GET /api/v1/results/{wave|maxout|pop|gen|wf}` carries `analysis`, `gradedNow`,
  `drawnAgain` and `present`, the run is shown as measured when put on show (nothing of its recording read; the
  Signal generator's spectrum on another frequency axis, or zoomed by `GET /api/v1/results/gen/spectrum`, is drawn from
  its columns alone, nothing of it recalculated, as Level & distortion's), and a run whose stored result is empty
  answers `noResults` (no presentation is built from it; so does `GET /api/v1/runs/{id}/results?analysis=measured`, and
  its picture is analysed for the picture, as an overlay's). Their `present` is of the pages of tables (`kind:
  "tables"`, `compact: true`, `columns` for a square or a search of one channel), each figure a reading the run stored
  to the decimals the page's tiles gave it, with its bound in every unit it is given in ("≤" at most is the bound `≤`),
  a level in dBV signed ("+8.909"), a zero unsigned, each second form (`alt`) also in the figure's Detail ("Beside it").
  Figures by id: Square & triangle `overshoot`, `rise`, `tilt` and `slew`, or `ring` where ringing was found (a square's
  cards), `linearity`, `flat`, `slew`, `symmetry` (a triangle's), `vpp`, `gain`, `polarity`, `settle`, `undershoot`,
  `fall`, `corner`, `slewRise`, `slewFall`, `stim:riseUs`, `stim:slewVus`, `stim:flatPct`, `blocks`; Maximum output
  `max` ("≤" where the gain fell first or THD's floor hid the target, ">" where a limit stopped the search), `input`
  (the level played there, never a bound), `rated`, `gainMax`, `burst`, `headroom`, `halfPower` (the half-power band's
  high end, its low end beside it), `halfPowerLo`, `powerBw` (a card only where it differs), `powerBwLo`, `levels` (the
  burst's levels counted too), tables `steps` or `points`; Switching transients `peak`, `aPeak`, `width`, `energy`
  (with a load named), `quiet`, `truePeak`, `rest`, `listened` (with no pop: the peak the limit graded, "below the noise",
  the quiet and how long it listened the cards); Wow & flutter `reading` (named by the standard quoted), `unweighted` (the
  peak the other way: unweighted, or weighted where Unweighted is quoted), `speed`, `line`, `line2`, `w:*`, `carrier`,
  `level`, `seconds`; the Signal generator Level & distortion's (`level` in the page's Units with its dBr reference
  and DUT gain (input-referred), `thd` and `thdn` in its unit, …) less the gain, match and crosstalk, and `made`, `oob`, `truePeak`,
  `window`, `averages`, `recovery`, `attack`; a clipped run's figures keep their values, the clipping added to each
  standing. Where one channel fails the page's own limit and the other passes (`ownPerChannel`, the verdict in force),
  the failing channel's cell says "over the … limit". Their after-run checks, saved without an id, are named by the words
  their producers open them with (dac/names.py `UNNAMED_CHECKS`: `wave.unheard`, `maxout.short`, `pop.none`,
  `wf.no_tone`, …), each in the word the run stored with its reason; the reasons they brought have keys of their own
  (`pop-blocks-lost` beside a sweep's `blocks-lost`). On a DAC project Square & triangle, Maximum output and the
  Signal generator are pages not read there, as the four above (no Run, Continuous or Check hookup, no graph, no
  Limits, a 409 `dac_source_set` with the page's own line, "Not read on a DAC project. …", and a button to where a DAC's
  nearest reading is made); Switching transients and Wow & flutter listen and are read there, each saying so in one
  line. Their result keys and stored record are unchanged; the report's "as shown" and a page's picture take their
  stored result as measured.
  Since 0.19.0 a figure is written one way on every page built on its presentation (app/figs.py; the window's twin is
  `QA.fig`, and `QA.m` and `QA.sg` round as it does: a tie to the even digit, nought unsigned, 0 to 20 decimals, 1e21
  and over a dash): a level in dBV, dBu, dBFS, dB FS, dBr, dBW or dB SA-CD above nought carries its "+" wherever
  `present` writes it (a card's `text` and `alt`, a table's cells, the run line, notices, checks' words, `record`),
  nought none, a bound its sign after the bound ("> +2.917"), never a density ("dBV/√Hz"), a step or a person's own
  words; the two channels of one reading (a card's cells, a row's two channel cells) are brought to the larger's unit
  prefix and written at the finer of the places each was written at, never coarser, a bound outward and never to
  nought, a pair with a dash, a word or nought in it left as it is; values unchanged. What grades and compares (the
  limits, the runs side by side), the CSV and the report read a DAC run's rows as 0.18.0 wrote them
  (`dacviews.readings_rows`), never the window's; a DAC crosstalk sweep's CSV has no columns for `crosstalk-full`. Added: `present.headline {text, parts [{id, name, text}], marks}`,
  the run's lines in the history strip made from its cards (the window shows the first two its page shows as cards,
  a line each; the stored `summary` is unchanged); a step table's `groups [{text, rows, where}]`, a note three or more
  neighbouring rows say said once ("12 steps from −70 dBFS down"), its rows and `flags` keeping it; `allRows` now
  only a note every row says (a row that did not read that quantity keeps its own; "read N times" adds ", every step
  but those left out" where a step was); a DAC record note the two channels share, said once, is headed "(both
  channels)", no longer "(left)"; a crosstalk sweep's `steps.align
  [{f, lr, rl}]` and a DAC crosstalk view's `align {keys {L, R}, rows [{f, L, R}]}`, the rows of
  `present_sweeps.xtalk_rows` (each direction's own point on each row, never two of one direction) that the table,
  the window's graph and the picture draw, with `rowTips` where the directions were read apart; a DAC sweep view's
  `places {dp, boundDp, signed}`, how its table's column writes its quantity (the cursor reads to them); the view
  `crosstalk-full` with `series` and `axes`; a record section's `once`, the rows that are one figure with no channel
  of its own (the window draws each across both columns and says once what such a cell is); the crosstalk baseline's
  `aboveRaw`, each margin before rounding, in `directions[]` and `channels[]`. An analogue Level & distortion run's
  `level` figure is in the Display panel's `thd.units` of today (dBu, V, dBr, W into the load; with no load named, dBV
  and why), its `alt` the same level in dBV; clipped, a bound in every unit, and against a left level itself clipped a
  dash. A one-channel maximum search's `steps` table has no columns for the channel not played, its title naming the
  one that played.
  Since 0.20.0 the report (PDF) and a run's CSV (`GET /runs/{id}/data.csv`, a report's) say what the run's page in the
  window says: each is made from the run's presentation as the window gets it (the same `present`, its input built by
  the one function the window's `GET /results` uses, `Controller._page_input`: the run's own figures beside the
  analyzer's, the external gain its figures are said with, why a limit could not be graded) and its words put through
  the window's own word passes (app/shown.py, the twin of present.js's `P.public`, `P.plain` and `P.named`, the person's
  own words of the project, the runs and the settings saved as written, held equal string for string by
  tests/test_shown.py): no clause number, no internal code or key (L1, L2, K1, a part's code), every part named by the
  stimulus it played. The JSON a program reads is unchanged; what a run stores is unchanged; every number of the CSV is
  the value it was, in its block, row and column (held by tests/test_stored_as_main.py against main's). What changed in
  every CSV, for the programs that read it:
  - Signs for programs and spreadsheets: every minus sign is the hyphen-minus "-" (U+002D), never "−" (U+2212), and no
    cell begins with "+" (a spreadsheet takes it for a formula): the window's "+0.9 dBV" is "0.9 dBV" here, its "−1.1
    dBV" "-1.1 dBV", in names and notes too ("R-L"), in the series summary too. What a person typed (a run's name, its
    note, a device's name, a sequence step's) stays as typed, a "+" at its head and "−" in it included. The report (PDF)
    and the pictures keep the window's signs.
  - The details at its head keep their keys and values; each of the run's notices is a row `notice`, its words the
    page's (on the DAC check page, all but those of its failed checks, which are its table's rows). `crosstalk readings`
    stays.
  - The readings table is "All results" as the window opens it, one record a row. Its head is `reading, L, R, how it
    stands, table`: the first three as before, two added. A page of steps or tables (and an analogue run) gives its
    figures a row each (`table` "The figures", the crosstalk figures' rows too; `how it stands` where it was read, its
    standing and why), each channel's figure under its own head (a run of one channel: under that channel's, the other
    empty); an analogue Level & distortion run then the readings no figure stands for (`table` "The run's other
    readings": output volts, fundamental, the peaks, the shares of THD+N, phase, …); a DAC run its readings procedure by
    procedure (`table` the section's title, "Headline readings", "THD+N", …), what many readings share said once in
    rows of its own (`table` "Applies to several readings", the reading the shared words with the count, "(12
    readings)") and left out of each of them (the old table repeated "  departs from" under every reading); a converter's page whose record has no
    section "The record" (a sweep's) keeps the run's own lines with a figure its readings always gave (the mains
    frequency, the clock's offset, the leakage the timing implies, the word length the system reports, …) as rows with
    `table` "The record". A row's name
    is the page's ("THD+N (by the method of AES17)", "Spectrum floor, the maximum input level tone", "Noise,
    unweighted, RMS"), no longer the stored label ("THD+N (by the method of AES17 6.3.1)", "Noise (band, weighting)"):
    a program that found a row by its stored label finds it by the page's name now, or reads the readings at full
    precision, whose `key` is unchanged. A cell's figure is as the window writes it (its digits; its signs as above):
    nought unsigned, the two channels of one reading to one place, a time or a voltage in the unit the window picks
    ("2.75 ms", "911.0 mV" where the old rows had "2747 µs", "-0.8 dBV"); a figure of both channels, a difference (R-L)
    or a count under L, R empty, as before. An analogue crosstalk figure is named "(L: L→R, R: R→L)"; a DAC's crosstalk
    readings stay by the channel that heard them, as the `crosstalk readings` row says (its figures named "(L: R→L, R:
    L→R)").
  - After it, each of the page's own tables a block: a row `table, <its title>`, its head always the row under it (a
    group over the head said in each column's head: "THD+N L"), a row a record as the window draws it, then the words
    said once about it as rows `note, …` (a note row never stands between the title and the rows): a sweep's steps
    ("Sweep data"), Noise & hum's mains lines, a response's marks, a maximum search's levels, a DAC run's tables. The
    numeric step tables of an analogue sweep, maximum search and the rest stay as they were.
  - The checks: one block `check, word, detail, at` (`at` added) for every run, analogue too, after the tables (a DAC
    run's after its readings at full precision and their notes; every run's after them since they are its too): each check of the whole run a row (its page name, its
    result's word, where and why; on the DAC check page what it found and why), each check made tone by tone or step by
    step a row a tone or step (`at` its name). A DAC run's block had the stored names ("continuity", "K1 …") and its
    records run together in one cell; each check's evidence is now a block of its own: `evidence, <name — result>`, its
    head the row under it where it has records, a record a row (a record's whole finding a row `, <words>` under it),
    then its why, what it compared, what to do and its own words as rows `note, …`.
  - Every run's CSV has its readings at full precision, an analogue run's too (new), in a block `readings at full
    precision` with the DAC's head and columns (`procedure, key, channel, label, value, unit, bound, reason, standing,
    interval low, interval high, named, departures, notes, range low, range high`; a column an analogue reading has
    nothing for left empty), after the page's tables and before the checks: a row a reading and channel of its
    readable table, and a row for each channel the run holds a number for though the page gives the two as one figure.
    Each figure of its page has `procedure` "figure" and `key` the presentation's id (`present.figures[].id`:
    "level", "thd", "thdn", "snr", "gain", "match", "xtalk", "polarity", "sinad", "enob", "noiseLevel", "density:1000",
    "max", "input", …, the ids GET /results' `present` gives); `channel` "L", "R", "LR" (one figure of both), "R-L",
    "L→R" or "R→L" (`LR` only for a number held once for both). Its other readings (an analogue Level & distortion
    run's "The run's other readings"; every other analogue page's readings as its old readings table gave them) have
    `procedure` "reading" and `key` the row's name ("Fundamental", "Positive peak"; a sub-row its own name alone, as
    "the largest sample" under "Peak, true (between samples)"); since 0.24.0 a row the list of names renamed keeps the
    key it had ("Channel match, R−L", "Level", "the largest sample"), the column beside it saying today's name. `value` is the number as the run holds it, at full
    precision ("-" its only sign, no unit, no "+"), in the unit it is held in, which `unit` names whatever the Display
    settings write (a voltage in V, a power in W, an impedance in Ω though the page writes "911.0 mV"; a THD in dB though
    the page writes it in per cent); `bound` "<" or ">" where the reading is a bound (a clipped output "more than …":
    ">"); a reading that
    is a word ("normal", "non-inverting") has its word in `value` and `unit` empty; a reading shown as a dash has `value`
    empty and why in `reason`; `standing` the page's word; a second figure beside it ("0.0125 %", "phase +0.06°"), where
    it was read and why it stands so in `notes`. A reading the run saves only as words ("THD+N breakdown: hum", "0 %";
    "Blocks' overlap, and the averages in effect") has those words in `value` and `unit` empty.
  - A DAC run's readings at full precision keep their columns and every number; `procedure`, `key` and `channel` stay
    the ids a program finds a reading by; `label`, `reason` (why a reading is a dash), `unit`, `standing` (the window's
    word: "between" where it said "interval", "a bound" for "bound"), `named`, `departures` and `notes` are in the page's
    words (on the DAC check page with its own: "less the gain in dB(V/FS): the compression at full scale"). The `note`
    rows after it likewise. A series' label and its axes' units are in the page's words ("dB from the maximum input
    level", no longer "dB re L1"); its `view`, `channel` and `role` are unchanged. The spectrum on show at one tone is
    headed `the spectrum shown` (it was `the spectrum on show`), another view `the graph shown, <view>`; every series
    under it a block of its own, an empty row before it.
  - Runs side by side (`GET /compare/{m}?format=csv`, `POST /compare/{m}/save`): the same heads; each reading's name and
    each run's cell in the page's words (the run on show's page, `P.named` over `P.public`); a DAC crosstalk reading
    keeps its own name (the window's table adds its direction to it; the CSV does not, so a program finds the row by the
    name it always had); the changes as before. `GET /compare/{m}` (JSON) unchanged.
  Besides the CSV, a program sees: the texts `GET /api/v1` lists for `POST /report` (its `sections` take `record`),
  `GET /runs/{id}/data.csv` and `GET /compare/{m}` say the above; the report's reply names in `views` the views each run's
  graphs and its CSV's series are taken from (for a report made as CSV only too, as before), the DAC check page's
  "Checks" replaced by the first view the window shows for it.
  The report: a report of one run of its own has no cover page; the report's own lines (its title, the project, the
  device, the operator, the notes, the analyzer, when and by which version it was made, its grade against the limits)
  head the run's first page, which carries what the window's first screen carries: the run line, its notices (a flag,
  the head of its notice, said once; on the DAC check page its verdict and table first, then its cards, then its other
  notices, as the window's), the cards (each channel's figure, how it stands and why, the limit's grade), what was not
  measured, the checks a line each and the first graph. Then the other views; "All results": the figures no card
  gave (a card's row is not said again under it) and the page's own tables and steps; the evidence of the checks not
  confirmed; the DAC as the run played it; and the record of the setup (a row a setting, each chosen option as the
  settings panel names it: "Log sweep", "1/24 octave", "Relative", "H2 – H10"). A run's full record, every reading
  procedure by procedure with what several share and the evidence of the confirmed checks, is the section `record`
  ("The full record" in the report dialog), off unless asked for, chosen alone or with the others: without it, where it
  leaves something out, one line says what (how many readings, the confirmed checks' evidence) and that the run's CSV
  holds it (written beside the report when it is made with its CSV). A report of
  several runs keeps its summary page, each run named with its lines as the history strip names them and its flags in
  the page's words. Every table is aligned: its head over its columns, figures to the right with L and R side by side,
  words to the left wrapping in their column, a figure never parted from its unit (nV/√Hz, Vpp, dB CCIR-RMS, LSB RMS, a
  "<", ">" or "±" before it), a table of one column never set as a heading, a table too wide for the page split into
  parts each with the first column again and "(columns a to b of n)" in its title, a heading never at a page's foot
  without its table's head and two rows, a row kept whole on one page where a page holds it, the head drawn again on
  the next page; a row taller than a page goes on over the next, its "(continued)" a line of its own. A graph is headed
  as the window heads it: the view's name ("Clock per block", "Crosstalk at −20 dBFS, through the low-pass"), then what
  is drawn against what ("dB relative to 1 kHz · log frequency · 1/24-octave smoothing", "dBV per bin · log frequency
  · Hann window"), its legend the left channel's trace first. The DAC check page's Graph setting "Checks" (the window
  draws nothing for it and shows the page's first view) draws that first view; a spectrum and its bands are drawn in the
  page's Display units less the external gain the run is drawn with (a picture too, `POST /export/png`), an overlay
  with its own run's external gain (`extGainShown`, as the window's), a DAC sweep's overlays at the channel on show; a
  level on a graph (an axis of levels, its title, legend and notes) carries its sign. The report's separators are " · "
  (they were two spaces each side).
  Since the 0.12.0 fix round: Noise & hum's `noise` figure is in the Display panel's `noise.units` of today (dBV, dBu,
  V, or W into the run's load; dBqps for the quasi-peak through the 468 curve in dBu), referred to the device's input
  through the external gain the run was read with (today's for a live view or a run recalculated), its `alt` the same
  level in volts or dBV; with an external gain typed a card's `note` says where its figure is read ("Referred to the
  device's input", "At the analyzer's inputs"); `ownMargin` is no card (its margin is the noise card's `where`), `snr`
  is; `blocksMean` is new, and a multitone's `noiseOff`, `td` and `gain1k`, a by-hand run's `levelRange`. A DAC's
  Noise & hum cards `idleNoise` (its margin in its `where`), `idleNoiseZeroCodes`, `powerLine`, `#largestLine`;
  IMD's `tables` hold `bands` (difference-frequency distortion's 500 Hz bands) beside `products`.
  `present.grade.rule` is the rule a grade was graded by, from the grade itself ("S/N against −6.02 dBV, at least
  115.0 dB"), and the line's `limit` says it. A bound's standing words carry its sign: "below what this reading can
  show" under the noise, else "at most this" or "at least this".
  The page's words name a standard without its clause numbers and a record by its stimulus, never its code. An overlay
  on such a page is read as the page reads its run: `GET /runs/{id}/results?analysis=measured` gives a run as it was
  made, and the comparison table follows the same way (`?analysis=measured`).
  A DAC's run plays several tones: `display {spectrum: {tone: columns}}` holds each one's spectrum drawn from the run's
  raw capture, for display only (the columns `graph.spectrum` has on an analogue run, in dBFS against the DAC's full
  scale as the run found it; the run's own window and FFT size, as measured); none where the raw capture is gone, and
  `present`'s spectrum view then says `trace: "reduced"`, the remainder floor and fitted lines the run saved. A tone is
  named by its real level everywhere a person reads it; the code (`t1`) is what a script sends as `stimulus` to `GET
  /results/thd/spectrum` (a zoom of that tone, from the raw capture; 409 where it is gone), `GET .../plot.png`, `POST
  /export/png` (the file named by the tone's level, so two tones never overwrite each other; `fitted: true` adds the
  fitted tones as stems, `kept: true` draws what the run saved of the tone, in the run's own view named, `spectrum-near`
  or `spectrum-log` among them; `channels` L, R or LR the channels drawn; a picture of one tone draws no overlay; the
  zoom on screen is drawn from the same columns the window fetched), `GET /runs/{id}/data.csv` (the spectrum on show
  at that tone after the whole run) and `POST /report` with `tones: "shown"`. A report draws a run of several tones at
  the default tone with the others' figures in a table under it (`tones: "default"`), the tone on screen (`"shown"`) or
  once per tone (`"every"`). The window sends what its graph drew, whole: a picture's body is that selection (run,
  mode, view, tone, kept or raw, fitted tones, channels, the overlays it drew), and a report's `selection`
  (`{measurement: {runId, view, analysis, stimulus, kept, fitted}}`, the view by its id) gives, for the run it names,
  its mode under `analysis: "now"`, its graph's view under `analysis: "now"` with `views: "shown"` (never "the view
  each run was measured with"), its tone under `tones: "shown"`, and that view's kept-or-raw and fitted-lines choice
  whatever the tone setting; the report draws it whole (its full range, both channels, no overlays: only a picture
  takes those), and a view of no one tone (Checks, Clock) adds no "on show" section to the CSV. Under `analysis:
  "now"` a run on show of such a page is reported as the page shows it: as measured (its stored readings, graded again
  with today's limits where they changed, and said so) or recalculated; any other run, and one saved without its
  results, is recalculated and says so; the cover names no mode of its own, each run's page says which.
  A note on such a page's graph is saved under a short place of its own, the view and the tone (`spectrum:t60`,
  `density:t1`), matched alike by the window, a picture and a report; a note saved under the view's plain label before
  shows on every tone of the view that label drew.
  `?graph=0` leaves out the graph arrays (thousands of numbers) when only the readings matter.
- `GET /api/v1/compare/{m}`: runs of one measurement side by side. `?runs=r0003,r0007` names them in column order (at
  most eight); left out, they are the runs laid over the graph, then the run on show. `?analysis=now` (the default)
  analyses every run again with the page's analysis settings and limits as they stand, as its overlay and the page's
  tiles show it, so a change a setting made between the runs (Weighting None, then A) is not read as a change in the
  device; a run that can't be recalculated is given as measured and its `note` says why (null otherwise). As the
  page's readings do, the level reading (Level, Noise) gets a row of its own under it in the page's Level unit and less its
  DUT gain (input-referred) (`  in dBV, input-referred (less the 20 dB external gain)`) where the tile shows it so.
  `?analysis=measured` gives each run as it was made, without that row, and `differs` names the analysis settings (by their labels) that
  differ between the runs: a change in a reading they bear on is partly the setting. Anything else is 400
  `bad_analysis`. `analysis` says which, `analysisWords` says it in words. `{measurement, runs: [{id, label, created,
  name, load, summary, note}], rows: [{reading, L: [...], R: [...], deltaL, deltaR}], delta, analysis, analysisWords,
  differs}`: every reading the report prints, one text per run, and `deltaL`/`deltaR` the second less the first (`delta`
  `difference`: two runs; a percentage follows for a single figure in a unit such as volts, watts, ohms or hertz) or the
  spread between least and most (`spread`: more; angles on the circle, never negative), null where the runs have no
  number in the same unit there, with the same words after it. A cell of several figures ("-7.2 ° / -72.0 ° / -144.0 °")
  is differenced figure by figure. Figures whose units differ only by a prefix (880 Hz, 1.02 kHz) are one quantity, and a
  change of figures printed with a prefix is printed to 3 significant figures in the prefix its size takes (1.2 kHz and
  1.26 kHz: "+60.2 Hz"). A change is worked out from the values themselves where each is the figure printed, in its
  unit, to within the printing (1203.8 Hz printed as 1200 Hz), else from the printed figures; a reading's cell is in
  the row's one unit whatever its size (a tone heard at 3150 Hz, not 3.15 kHz). Of the words after a figure only the place it is read
  at ("62.3 dB at 1 kHz": the change is "+1.0 dB at 1 kHz") is kept on the change; any others (an explanation of the
  reading) are not. A run's `label` is its name, else its load where the loads differ, else its id and time.
  `?format=csv` gives the table as CSV, its first line `analysis,<analysisWords>` (then each run given as measured, with
  its note); `POST /api/v1/compare/{m}/save` `{runs?, analysis?}` writes that CSV into the project's reports folder and
  returns `{path, name, rows, runs, analysis}`.
- `GET /api/v1/results/{m}/readings`: the readings as a table, as the report prints them:
  `{measurement, runId, summary, verdict, checks, rows: [[reading, L, R], ...]}`. The quickest way to read a run. A row
  with nothing under R (`""`) holds one figure for the pair of channels or the run, which the report prints across both
  columns: `Gain matching, R−L` (R less L), the phase between the channels on its own row, the analyzer's settings a
  reading was made with; a channel with no reading has `—`. A Level & distortion or Noise & hum run whose input clipped
  (`overloaded`) has a first row `The input clipped` saying its readings are the analyzer's, not the device's; its
  distortion, noise and ratio rows are `—`, and its levels, output power, volts, gain and peaks read `more than X` (rounded
  down: a clipped wave reads low); its `headline` says the same and gives no figure, and a Level & distortion run's
  `summary` (the run list, the log, a sequence's step) reads `The input clipped: no reading of the device's`. A reading below the noise is `<` the bound it is under
  (the overall IMD and each order, `d2`, `d3`, `d4`…, under its own; the worst crosstalk with nothing counted).
  Every reading is at the analyzer's inputs, in the unit its row names. With `units` other than dBV or an `extGain`
  (Level & distortion, the generator page, Noise & hum), the level the window's tile shows that way follows its row
  on one of its own: `  in dBu, input-referred (less the 34 dB external gain)` under `Noise (band, weighting)` (or
  under the detector's row), `  in V`, `  in W` (into the run's load; `—` where it named none), `  in dBr (0 dBr is
  …)` under `Level` (against the left channel's level the external gain falls out of the ratio, as on the tile: both
  sides of the ratio have it, so nothing is taken off, the row is not marked input-referred and the left channel reads
  0 dBr whatever `extGain` is). The report and the run's CSV have the same row, the CSV a `level reading as the window shows it`
  row among its details, and the report's settings line says which readings Level unit and DUT gain (input-referred) apply to.

`results` for every measurement has `meas`, `fs`, `summary` (one line), `checks` (after-run checks: `[{level:
ok|warn|bad, text}]`, for example whether a loopback reads like one; Level & distortion's that hold only of one steady
tone read, about its harmonics, its leakage through the window, the notch widened for it, its spread or no tone found,
also carry `about: "tone"`, and the generator's result leaves them out for a signal with no one tone), `channels` (per channel, below) and `graph`.
Frequency response's and Level & distortion's loopback check reads each channel that played on its own: one check
where their gains (Level & distortion's at its tone) agree within 0.1 dB (and, for Frequency response, their delays
within a frame), else a line for each, `IN L: ` and `IN R: ` before it, never a mean of two that differ; an input that
reads no signal is said so (`IN R reads no signal (-110 dB against the generator at 1 kHz: its own noise) ...`) and
left out of the gain and the delay (the words name the delay only where one is checked: a log sweep's or the noise
method's against the generator). Level & distortion's input reads no signal where its tone stands no more than 10 dB
over its noise, as `run_flags` tests it. With the right input as the reference the check quotes the device's gain, L over R
(`L over R at 1 kHz: +16.41 dB.`), except where IN L reads no signal: then only that is said. With the right input as
the reference both inputs are read whichever outputs play (IN R at the device's input, IN L at its output), so L over R
is formed with only the right output playing too.

### Recordings that lost frames

Sweeps, single tones, noise, the captures of a DAC run and most other measurements are made of separate recordings, one
for each acquisition. If the app is held up for more than about 0.2 s during one of them, the stream to the analyzer runs
dry, and frames may be missing from the recording. Since 0.69.0 the app notices this. It repeats the recording once, and
the results say what happened:

| Field | What |
|---|---|
| `acquisitions` | `{"repeated", "withLosses"}`. `repeated` is the number of recordings that were repeated and used; the window gives it in the heading of "All results" ("1 recording repeated after lost frames"). `withLosses` is the number of recordings that the run used although frames may be missing from them. Both are always there, and both are 0 for a clean run |
| `losses` | Only if `withLosses` is not 0: the places where frames may be missing. The entries have the same fields as those of a recording's `lost` (`frame`, `frames`, `cause`, `estimated`, `filled`, `withinFrames`, `placeWithinFrames`; see [What `lost` shows](#what-lost-shows)), and `acquisition`, which says which recording it is: `"1 kHz, −10 dBV"`, `"the sweep"`, `"outputs silent"`, `"Tone at −1 dB, next higher input range"`. `frame` is counted from the first frame of that recording that the measurement uses |

- **The second recording is made in the same way as the first**: the same signal at the same level, after the same checks
  (the ceiling, the hookup, the outputs, the inputs' limit). The first recording is thrown away.
- **The first recording is looked at before the second is made**, as if no frames were missing. There is no second recording
  if:
  - the run was stopped;
  - the outputs were switched off;
  - the first recording overloaded or an input went past its limit;
  - the first recording would have made the run end or change the level. A stepped sweep that stops at a THD+N or an IMD
    you set therefore stops there even if frames are missing from the step.
- **Some recordings are not repeated**, because the second would not be the same:
  - captures of a DAC that plays its signal only once, in step with the recording: test files, signals between two
    pilots, and DSD. A PCM signal that the app plays to an audio device keeps playing, so its capture is repeated;
  - recordings timed from a change just made: the attenuator's release (`thd.release` `Measure`), the settling of the input
    ranges (`noise.settleTime` `Measure`), the sample-rate settling time (`POST /analyzer/relock`), and, in the analyzer's
    characterisation, the settling after a change of sample rate and the polarity check;
  - recordings that must be evenly spaced in time, so that drift cancels or settling can be seen: the readings of a sweep
    step with settling on, and the pairs with which the characterisation compares two input ranges. A reading of a step
    that may have missing frames is left out, and the step goes on until enough others agree.
- **All losses here are estimated.** They are found from the arrival times of the transfers and from the times at which
  the app sent them. Nothing is put in a gap (`filled` is false). `frames` is `null` if only the arrival times are
  uneven, or if the arrival times and the send times contradict each other. Up to `withinFrames` frames may then be
  missing.
- **What is not reported**: transfers that arrive late just before the end of a recording, and a steady delay that
  begins within the first five transfers, if the analyzer always had something left to play and the delay is shorter than
  half a transfer plus 1 ms (about 6 ms at 192 kHz, 22 ms at 48 kHz) or begins in the part of the recording that is thrown
  away. A busy computer causes the same delays.
- If `withLosses` is not 0, `checks` has a warning (`id` `"run.losses"`), and the results page shows it above the results:
  how much may be missing, where, and in which recording.
- **Such a run is not judged against limits**: `verdict` is `null`, whether it would pass or fail. If a limit is set for the
  measurement, `ungraded` is `{"L": "part of a recording may be missing"}` (one entry for the whole run), and the page
  says "Not judged". A sequence's step has the status `not judged`. The readings are still given.
- **In a DAC run**, the checks that need the whole recording are not judged for a recording with a loss. In
  `dac.results[].checks` and `dac.paths` they have the word `not shown` and the reason `acquisition-lost-here`. These are:
  - Stream continuity. Its other recordings are still checked. A slip or a glitch is not reported for the recording;
  - the other path checks that read the recording: the sample rate, the output level, the word length (by toggle, by the
    tone under one LSB and by dither), left and right, DSD decoding and de-emphasis;
  - the path checks that take their full scale or their reference from the recording, even if their own signal is
    complete. The same applies to a later run that uses the levels of a DAC check with a loss: its `dac.record` has
    `earlierLevelsLost`, and its notes say so;
  - the checks of one recording against itself or against a second one: the two input ranges, FFT against filters, tones
    plus noise, power against synchronous averaging, resampled against not resampled, the known distortion and the
    staircase. The comparison of the two input ranges then does not say whether the analyzer limits a harmonic.

  The clock is timed from another recording if there is one.
- A loss does not count if the data is not used. This applies to the wait for the inputs to settle, the search for the
  input range, the short recordings that find a level, any recording that was replaced (by one on another range, at another
  level or with quieter pilots), and any recording that a sweep left out.
- The analyzer's characterisation has no such fields. Its `notes` say where frames may be missing. A baseline read from
  a recording with a loss is saved and flagged. **The 384 kHz check** is not judged if a recording of it may have lost frames: every row's verdict
  is `not judged`, the part's `state` is `notJudged`, and 384 kHz stays unavailable until that part has been run again and
  passed. A part that passed before with the same firmware is not replaced. The part with a DAC is not judged either if the
  DAC check whose levels it uses had such a recording: run the DAC check again first.
- **The sample-rate settling time and a path's gain** are not taken from a recording with a loss: nothing is saved, and the
  request answers 409 `recording_lost`.

Runs saved before 0.69.0 do not have these fields. **None of this has been tried on a real analyzer.** As with a recording of
the inputs, the app cannot tell whether the analyzer lost frames or only paused, so it says "may be missing".

### Level & distortion (`thd`)

`tone {hz, dbv, channels}` (or `null` when listening only), `fundamentalHz`, `noSignal`, `band [lo,
hi]`, `weighting`, `weightingUser` (true with `weightUser` On) and `weightingUserName` (the name of the user's curve where the figure went through it, by Weighting `User` or `weightUser` On; null where it didn't: the window, the headline and the verdict's `qualifier` name it with the weighting), `window`, `averages`, `averaging` (`Power`, `Exponential` or `Synchronous`: with Synchronous the level,
THD, the harmonics, their phases and the spectrum come from the blocks averaged in time, each shifted into line with the
first from its start frame, while THD+N, SNR, the noise level and density, spurs, made-of and the out-of-band check come
from a power average of the same blocks, since time averaging takes real noise out: `noiseAveraging` is always `Power`),
`inputRange`, `outputRange`, `overloaded`, `fit`, and per channel:

`fit` says how the fundamental was read. The analyzer's own tone sits on a bin and is read through `thd.win`:
`{how: "Window", window}`. Listening only, a tone from outside falls between the bins; with `thd.fit` `"Resample"`
(the default) it is read as Audio Precision's "frequency shifting" reads it (Cabot, Fundamentals of Modern Audio
Measurement): its frequency found to about 1e-7 Hz from the phase of a least-squares fit in each half of the first
block (seeded from the strongest peak, or `fundHz`, within a bin), every block resampled (a 256-tap Kaiser-windowed
sinc, its error under -140 dB to 0.46 of the rate) to a rate a hair under the analyzer's at which it holds a whole number
of the tone's cycles, and the blocks' spectra through `thd.win` averaged: `{how: "Resampled", toneHz, rateHz, periods,
frames, window}`. On a bin, a cosine-sum window (Hann, Blackman-Harris) leaks nothing of the tone or its harmonics past
its main lobe, so a 40 Hz tone's harmonics read where Hann on the record as it is puts THD+N 40 dB high, while the
window still tapers what doesn't repeat with the block (the inputs' drift, hum); `Rectangle` reads it with no window at
all, which lets those spread. The spectrum and every reading from it are then of the resampled record (`rateHz`); the
time views, phases and peaks stay the record's own. `"Window"` reads the record as it is through `thd.win`, for a signal
that isn't one steady tone.

| Key | Meaning |
|---|---|
| `level` | RMS in the band, dBV |
| `fundamental` | the fundamental alone, dBV |
| `gain` | fundamental against the generator, dB (null on an input the generator didn't play into, as `volts` and `watts` are then: it holds crosstalk and noise, whose `level`, `thd` and `thdn` stay) |
| `phase` | against the generator, the analyzer's own delay removed, degrees (null on an input the generator didn't play into, and at a rate without a known delay) |
| `thd`, `thdn`, `snr` | dB (`snr`: the tone against the residual less every harmonic in the band that stands clear, whatever `thd.harm` counts; THD and THD+N relative to the fundamental (THD reference), or to the whole signal with `thd.thdRef` `Whole signal (IEC, AP)`; the top-level `thdRef`, `notch` (`±10 Hz (QA40x)`, `One octave (AES17-2015)`: how much round the fundamental is taken as the signal, or `AES17-2020, second-order`: the fundamental's lobe removed as with ±10 Hz and every other bin of the residual weighted by a second-order notch of Q 3, which takes 0.21 dB off a second harmonic) and `thdCount` (`Clear harmonics`, or `Every harmonic bin`: each harmonic's bins as they are, noise and all, never `<`) say how they were read) |
| `peakHz` | the strongest bin's frequency |
| `snrMeasured`, `noiseOff`, `ein`, `dynamicRange`, `dynamicRangeRef`, `snrRange` | with `thd.snr` `Measured` (two extra acquisitions): the tone over the noise read with the generator off (dB), that noise (dBV, the band and weighting; on input range `snrRange`), the noise less the measured gain (equivalent input noise, dBV), and the tone over the THD+N residual read with it 60 dB lower (dynamic range after AES17, dB); `dynamicRangeRef` is the level the dynamic range is measured from (dBV, the tone's own, not the device's maximum) |
| `thdEven`, `thdOdd` (over the harmonics THD counts, `thd.harm` Band included, so they add up to it when `thd.thdRef` is the fundamental), `thdGroup` | the even harmonics, the odd ones, and orders `thd.hFrom`..`thd.hTo` (top level `harmonicGroup`, its own range whatever `thd.harm` counts), each summed, dB against the fundamental; null under the floor |
| `thdnLevel`, `thdLevel`, `noiseLevel` | THD+N's residual, the harmonics THD counts and the noise alone as levels, dBV: their own powers, so they don't move with `thd.thdRef` (null where the ratio reads nothing). The noise alone, like `snr`'s noise and `made`'s `noise`, is the residual less every harmonic in the band that stands clear of its floor, to the band's top, whatever `thd.harm` counts (with `H10` a clipping stage's H11 to H19 read as noise, -79 dBV for a true -117); `made`'s `thd` part, the distortion, holds them all |
| `density` | `{at, input, atHw, inputHw}`: the noise's density in nV/√Hz at "100", "1000", "10000" Hz with the tone on (medians: the tone, its harmonics and the mains lines' skirts don't count; `input` at 1 kHz only; `atHw`/`inputHw` each figure's 95 % half-width, which sets how finely it is printed, as under Noise & hum) |
| `rmsWide`, `peakV`, `samplePeakV`, `crest` | the whole first block, DC removed (the DC fitted with the fundamental where its frequency is known: the analyzer's own tone, or an outside one found by resampling; else the block's mean), no band or weighting: RMS (dBV; over whole cycles of the fundamental where it is known), the true peak between the samples (volts: the largest samples looked between to a sixteenth of a sample with a band-limited interpolation; a tone at a quarter of the rate can read 3 dB higher than its largest sample), the largest sample, crest factor from the true peak (dB; 3.01 for a sine) |
| `made` | the THD+N breakdown: `{thd, hum, noise}` each in dB against the fundamental (null: none), `share {thd, hum, noise}` of its power (they add to 1), `most` (the largest), `humLines [{n, hz, dbv, above}]`, `humKind {name, text}` when hum is over a quarter of it, `humCoarse` true when the bins are too coarse to read the mains' multiples apart (as Noise & hum's `humCoarse`): hum can't be told from noise there, so `hum`, `noise` and their shares are null and `humNoise` (dB) with `share.humNoise` gives the two together (`most` is `thd` or `humNoise`); a larger FFT splits them; `humCoarse` is true too where a multiple on the tone's own lobe but outside THD+N's notch, which can't be read as a line, holds a tenth or more of the hum and noise (what stands in its lobe over the tone's skirt; a lesser one counts as noise); `humOther` (Hz) where no multiple of the project's mains stands clear in either input and the other nominal's do (50 Hz hum on a project at 60, or the reverse: the check says so): `hum` and `noise` are null and `humNoise` gives the two together as under `humCoarse` (`humCoarse` false), with `mains` the project's nominal. Hum is every multiple of the mains (as the signal shows it, `mainsFound` below) up to 3 kHz whose line (its lobe's power less the noise expected there, from the ring of bins beside it with every other multiple's lobe left out) stands clear of that noise by a chi-squared quantile spread over the multiples tested (about 1 false line in 2000 spectra, 1 measurement in 1000 with both channels read), other than where one's lobe would reach the tone's or a harmonic's main lobe and a bin beyond (it can't be read apart, and any hum there counts in `noise`); one beside the tone is searched only where its lobe is clear of the tone's, taken only where it peaks there, and read with the tone's modelled skirt taken off its lobe and its ring; `above` is the lobe's power over the noise's, dB |
| `polarity` | from `phase`: `same` (within 45° of 0°: the tile's Normal), `inverted` (within 45° of 180°: Inverted), `unclear` (neither: one tone can't say), or null without a phase. One tone can't tell an inversion from a delay of half a cycle, so the readings' Polarity row says `inverted` as the headline does: "inverted, or delayed by about half a cycle, 500 µs" |
| `peakPos`, `peakNeg`, `asym` | the highest and lowest points of the first block, DC removed as above (volts; between the samples: each cycle's parabola top, the median over the cycles, or with under 16 samples a cycle the band-limited interpolation the true peak uses), and the positive over the negative in dB: 0 for a wave treated alike both ways |
| `sinad`, `enob` | SINAD in dB (−`thdn`) and the effective number of bits, (SINAD − 1.76) / 6.02 |
| `harmonics` | `[{n, hz, dbc, dbv, floorDbc, phase}]`, H2 up to H20 below 0.45 × the rate, whatever the band; `dbc: null` for a harmonic not clear of the noise around it (`floorDbc` is that noise; clear: more than noise alone shows in about 1 measurement in 1000, the quantile of the lobe's power over the noise estimated beside it for the averages and the window, the estimate's own scatter in, the rate shared over the positions searched, the harmonics sought (as many as the more of `thd`'s and this list's) and both channels: about 9.8 dB on one Hann spectrum, 5.2 dB with four averaged, 2.8 dB with sixteen, for the analyzer's own tone; `thd` uses the same gate); `phase` in degrees against the fundamental, as sines (fundamental sin ωt, harmonic sin(nωt + phase)), null under the floor |
| `releaseS` | with `thd.release` `Measure` (the analyzer's own tone, a range under +24 dBV): `{L, R}`, how long after leaving the +42 dBV range the tone read within 0.1 dB of its final level (counted from the range change: the driver's own wait, the time to the stream's start and the record's lead-in included, and on the way to 0 dBV the wait on +6 dBV; null: not within 2.5 s). The Analyzer baseline sequence times it; the driver's wait after a range change follows it on `Measured` |
| `thdFloor` | the harmonics' floors summed (the noise expected in each one's lobe), dB against the fundamental: the noise THD is read against |
| `thdBound` | the most the harmonics sought could hold and still read as they did, dB against the fundamental: THD is under this when no harmonic stands clear (`thd` null), and the window, the readings and the reports show it as `<`. Each harmonic's part is (√lobe + √(gate × floor))², its lobe's power read and the gate that lets noise through in about 1 measurement in 1000 (so the noise in its lobe is under gate × floor), summed over every harmonic sought: on a clean tone about 12 dB over `thdFloor` on one Hann spectrum, 9 dB with four averaged, 7.5 dB with sixteen. The floors summed would be broken by a harmonic between its floor and the gate, which isn't counted (a 5 kHz tone with H2 and H3 at about twice their floors read under it in every case) |
| `noSignal` | true (on the result and each channel) when the fundamental goes by the peak (`thd.fund` `Strongest peak`, or `Generator` with nothing played) and neither input's strongest peak in the band stands clear of the noise beside it, by the gate that lets noise alone past in at most 1 measurement in 1000 over every place in the band and both inputs: `fundamentalHz` is null, and `fundamental`, `thd`, `thdn`, `snr`, `sinad`, `enob`, `gain`, `made` and the other readings against a tone are null, `harmonics` empty (the levels, the noise and the spurs stay); the summary reads `No signal found`, a check says so, and nothing is graded. Silence was read as a tone at its largest noise bin, THD+N +22 to +32 dB, graded FAIL |
| `harmonicsUnread` | true when the tone is so few FFT bins up that its harmonics can't be told apart (a larger FFT reads them), and a check says so; also on each step of a frequency sweep. Two causes: H2's lobe overlaps the fundamental's (`thd`, `thdn`, `snr` and `made` are null), or the harmonics' lobes fill the bins between them, leaving fewer than 8 bins near a harmonic that hold no line to read its floor from (`thd`, `snr` and `made` are null; `thdn` still reads). Also true with `harmonicsBeside` (below), which has its own check |
| `harmonicsBeside` | true when, for a tone between bins a few bins up (or through a window whose sidelobes never vanish), its skirt through the window stands over its harmonics' bins so that a harmonic there can't be told from it, and a check says so (Round to FFT bin On, or Resample to FFT bin On, reads them; for a tone already on a bin, Hann or Blackman-Harris, and the check says that instead); also on each step of a stepped sweep, with a check naming the steps. Taking the skirt's power off can't take off its cross term with a harmonic, whose phase is locked to the tone's: 2 g sqrt(P1 P) at most for a harmonic of power P, with g found from the window's own kernel at the worst phases (a 27.7 Hz tone at FFT 16384 through Hann: H2 at -80 dBc read 2.5 dB either side by the two's phases). A harmonic is given only where that is at most a tenth of it (0.4 dB); and where the harmonics the skirt hides (one that lost its figure to that, or one under a floor the skirt raised, by the model's error, its beat with the noise or the cross term, over what the band's noise alone allows) could hold more than a tenth of what `thd` counted, or `thd` counted none but one stood clear of its floor and lost its figure to the skirt, `thd`, the harmonics and `snr` are null with `harmonicsUnread` true (`thdn` still reads); with none counted and none lost, `thd` is null under `thdBound`, which takes the cross term in. Where what the model's error and the cross term could hide (not the skirt's beat with the noise, which stays the noise's) is more than a tenth of the SNR's noise, `snr` alone is null. Before, a 27.7 Hz tone at FFT 16384 with H2 at -80 dBc read THD -90.3 dB from H3 alone, for a true -79.6 |
| `spreadHz`, `spreadCrowded`, `spreadOver`, `spreadByHarmonics` | `spreadHz`: where the tone wanders within the block (a record's wow, a tape's flutter, drift or modulation) and so spreads past the window's main lobe once the bins are finer than the wandering, the half-width (Hz) holding 99.9 % of its power in the notch; null for a steady tone. It is judged where the lobe holds under 97 % of the tone's power in the notch (less the noise and, for a tone between bins, its modelled leakage past the lobe), which no steady tone, on a bin or between, through any window, comes near; but not where the harmonics that stand clear enough to tell (H2 to H10, each looked at over h times the notch) keep their power in their lobes: a tone that wanders spreads its h-th harmonic h times as far, so the notch then holds separate lines (an interferer a few hertz off, a supply's sidebands), not the tone, and the tone is read as steady (a 1000 Hz tone with a line 5 Hz off at -12 dBc read the fundamental 0.27 dB high and was said to wander). It is judged too where the fundamental's lobe still holds it but a harmonic stands past its own lobe, in the run of bins next to it, clear of the noise and of the skirt a steady tone leaves through the window (at FFT 16384 the 3150 Hz tone with 0.1 % wow read SNR 82 dB for 110.7, the harmonics' skirts taken for noise): `spreadByHarmonics` is then true, the fundamental and each harmonic are summed at least one bin past the lobe (the h-th as far past as it shows), and the check says the fundamental stays within the lobe and the harmonics don't. The fundamental is then summed over that width and each harmonic h times as far past the lobe (at 131072 points through Hann, a 3150 Hz tone with 0.1 % wow read the fundamental 3.9 dB low and THD 2.5 dB too good summed over the lobe alone); no leakage model is taken off; THD+N's notch (`notchHz`) reaches past it as far as its skirt stands ten times over the noise, at most a quarter octave, and each harmonic's skirt that far is left out of the SNR's noise. A check says so and that a smaller FFT keeps the tone within the lobe. `spreadCrowded`: the harmonics, spread h times as far, reach halfway to each other: `harmonicsUnread` true, `thd`, the harmonics and `snr` null, `thdn` still read, with its own check. `spreadOver`: the skirt still stands ten times over the noise at that quarter octave, and what it leaves past the notch (summed from the notch's edge out, by how fast it falls there) is more than a tenth of what THD+N or SNR would read: that one, or both, is null with `leakageOver` true and a check (through Rectangular or Hamming, whose sidelobes fall slowly, the 3150 Hz tone read THD+N -43.7 dB and SNR 45 dB for -49.6 and 110.7). Each step of a stepped sweep (Level & distortion vs frequency or level) carries `spreadHz`, `spreadOver` and `spreadCrowded` too, read from the step's block (a block with a gap, or whose tone changes part way, spreads as a wandering one does), and one of the sweep's checks names the steps where they left THD, THD+N or SNR reading nothing; the library's `qa403.sweep.Reading` has them as `spread_hz`, `spread_over`, `spread_crowded`. The Signal generator's signals that are not one steady tone carry none of the four |
| `notchHz` | the half-width of the notch round the fundamental THD+N and SNR were read with (Hz): the stated one (`notchNominalHz`, ±10 Hz or the main lobe and a bin), or wider where a tone between bins (or a bin-centred one through Kaiser 14) leaks ten times over the noise past it, at most a quarter octave; with `notch` One octave, the octave's lower side, f0 less f0/√2 (the octave reaches f0/√2 to f0·√2, so further above: 293 Hz below a 1 kHz tone and 414 Hz above), or the one widened for leakage where that is wider |
| `notchQ`, `notchWords` | `notchQ`: the Q of the notch THD+N and SNR were read with where `notch` is AES17-2020, second-order (3: the residual's bins weighted by a second-order notch of that Q, AES17-2020 5.2.8), null for the others; `notchWords`: that notch's shape in words, printed with the reading ("notch Q 3, second-order (AES17-2020), the tone's lobe ±4.39 Hz removed", "notch ±10 Hz, removed bins", or the octave taken as the signal). The AES17 notch removes the tone's own lobe and a bin (not ±10 Hz) and weights every other bin by its response; it still widens where the tone leaks over the noise, as ±10 Hz does, with the same check. The THD+N tile's foot prints each channel's `notchWords` where that channel's THD+N is given (both, each with its channel, where they differ). Where the combined Q (the second-order notch with the band removed beside it) falls outside the 1.2 to 3 of AES17-2020 5.2.8, a warn check names the combined Q and the limit, and says THD+N and SNR depart from its notch (a 20.5 Hz tone through Hann at 16384 points: 1.17) |
| `thdTop`, `thdAboveListed` | the highest harmonic `thd` counted (it counts H2 to this; 0 when none could be read, as with `harmonicsUnread`): with `thd.harm` `H5` or `H10` at most 5 or 10, and with each as far as 0.45 × the rate (and half the rate less the window's lobe) reaches; with `Band` every harmonic below the band's top, so a low tone's THD can count far past the H20 of `harmonics` (a 100 Hz tone in the 20 kHz band: H200). `thdAboveListed` is what `thd` counted above H20, the harmonics there that stand clear summed, dB against the fundamental: null when none of them stands clear, or when `thdTop` is 20 or less |
| `leakageOver` | true when, for a tone between bins, the leakage taken off stood too far over what it left for the window's model of it to be trusted (more than 10 times through Hann, 0.5 through Blackman-Harris, 0.3 through the flat top, 0.2 through Kaiser 14, 1 through the others; and where the model missed the bins it was fitted to by a share e of more than 0.2, or too few of them stood 100 times over the noise to tell (e taken as 1), more than 0.1 / e times; for a tone on a bin (through Kaiser 5, 7, 14 or Bartlett, whose leakage is known but for its phase) where the model missed by more than 0.2 or was fitted to fewer than 5 bins (e taken as 1), more than 0.1 / e times, and wherever the scatter taking it off leaves (its beat with the noise, and how unsure the noise in the bins it was fitted to leaves its phase: one standard deviation) is more than 0.7 of what is left, 0.3 through Bartlett): `thdn` and/or `snr` are null rather than the model's error. A harmonic then has to stand clear of that share of the leakage in its lobe to count in `thd` |
| `spurs` | the largest spurs (peaks other than the tone and its harmonics), at most 10: `[{hz, dbv, dbc, above, what}]`, local maxima clear of the floor (the mean noise per bin, from the median of their 64-bin block) by 10 dB, or by about 14 dB in a single spectrum so that noise alone shows one in fewer than 1 spectrum in 2000, 1 measurement in 1000 with both channels read (the floor estimate's scatter counted in), neither the tone nor its harmonics; `dbv` from the power across the peak's lobe less the noise in it; `above` in dB over the floor; `what` is `mains × n` within two bins (or 0.5 Hz) of a multiple of the mains as the signal shows it (`noise.mains` where no multiple stands clear) up to the 50th, `mains × n (50 Hz)` for a multiple of the other nominal where the check says the mains reads there, else `spur` (Noise & hum has them too, without `dbc`) |
| `oob` | what lies above the audio band (from 20 kHz, or the band's top, to 0.45 × the rate; null at 48 kHz): `{from, to, rms, peak {hz, dbv, above, aboveRef}, suspect, wideDb, wide}`: `rms` the power up there, `peak` its largest line that isn't a harmonic of the tone (`above` over a bin's noise, `aboveRef` over the noise in a kilohertz around it), `suspect` when that stands 10 dB over the kilohertz's noise (the same tone then clears the same margin whatever the FFT size), `wideDb` the band's power, less the lobes of the tone's own harmonics that stand as lines up there (a peak over the floor around it by the margin `spurs` asks, at a multiple of the tone) and of every line listed, over what its own floor accounts for, and `wide` when that is 10 dB or more (broad energy that no tone accounts for: a wideband or bursting oscillation) |

How these are worked out:

- **THD** sums the harmonics `thd.harm` names: `H10` (the default) or `H5` count H2 up to H10 or H5 as far as the
  analyzer captures (0.45 × the sample rate), whatever the band; `Band` counts every harmonic below the band's top.
  Each harmonic is read at h × the fundamental (exactly on the bin for a bin-centred tone; found within 2 bins of it
  otherwise), and the noise expected in its bins (from the
  median of the bins either side) is subtracted: the floor isn't counted as distortion, so a clean loopback's THD
  reads lower than an analyzer that doesn't do this.
- **THD+N** is everything in the band outside the fundamental's notch (±10 Hz, or its main lobe if wider), against the
  fundamental. A tone that isn't bin-centred (an external source, or the analyzer's own with `round` Off) is resampled
  onto a bin first (`fit` Resample, the default), and read as a bin-centred one. Read through the window instead
  (`fit` Window), or through a window whose sidelobes never vanish (Kaiser 5, Kaiser 7, Bartlett), the tone leaks past
  its lobe: that leakage is modelled exactly (the window's own spectrum for a tone at that offset), the notch widened
  over the run of bins either side of the tone where it stands ten times over the floor (at most a quarter octave each
  side; a gap narrower than the main lobe doesn't end the run, a stray bin further off never widens it) and the rest of
  it taken off the bins outside (the tone's offset read from the window's own shape, the phase of its mirror image at -f
  fitted), and the harmonics are read from the spectrum less it. Each harmonic counted leaves its own skirt past its
  lobe the same way: modelled at h times the refined frequency, scaled to what its lobe holds, and taken off with the
  fundamental's (it was read as noise: SNR 53 dB for a true 110.7 with H2 at -20 dBc through Hann). Per channel
  `notchHz` is the notch's half-width used (Hz) and the top-level `notchNominalHz` the one stated (±10 Hz or the main
  lobe and a bin); where `notchHz` is wider, an ok check says how far and that anything within it (sidebands, hum beside
  the tone) is in neither THD+N nor SNR, the THD+N tile's foot adds the notch (with the AES17-2020 notch, its `notchWords`, below) and the readings a `THD+N notch` row (each only for a channel whose THD+N or
  SNR is given: no notch is said for a dash; and not with `notch` One octave, a notch chosen, not widened, and not the
  same either side).
  `fundamentalHz` (and the harmonics' `hz`, the spurs, the out-of-band check and the phases) is the tone's own
  frequency where it was found as the strongest peak or typed and read by Window, not the bin's centre: read from the
  window's own shape over the tone's top bins, within about 0.001 bin through every window (a typed one with no tone
  standing clear near it stays as typed). Per channel `leakageDbc` says how much was in the band, the harmonics' skirts with the tone's (null when
  none), and a check warns when it comes within 10 dB of the THD+N or the SNR's noise. For a tone between bins, where
  the leakage taken off stands too far over what it leaves for the window's model to be trusted, or the model missed
  the bins it was fitted to (see `leakageOver`), THD+N or SNR (whichever) is null and `leakageOver` true, with a check
  naming the channel where only one is affected: the reading would be the model's error. With Kaiser 5, Kaiser 7 or Bartlett chosen, or Rectangular or Hamming
  for a tone between bins read by Window, THD, the harmonics, THD+N, SNR and the noise readings are all taken through
  Hann from the same blocks (`noiseWindow` Hann); the spectrum keeps the window chosen. Resample (the default) is the
  best reading of an external source; Kaiser 14 the best window.
- **A tone too few bins up** (17.6 Hz in an 8k FFT: H2's lobe overlaps the fundamental's): no harmonic can be told
  from the fundamental and any notch wide enough for it takes in part of H2, so `thd`, `thdn`, `snr` and `made` are
  null, `harmonicsUnread` true, and a check suggests a larger FFT. Otherwise the notch stops short of H2's lobe.
- **Each harmonic's floor** (`floorDbc`) is the median of the 32 bins nearest it (within 64 either side) that hold no
  line: outside its own lobe and the bin beyond, and outside the lobes of DC, the fundamental and every other multiple
  of it (a bin-centred tone through a cosine-sum window leaves its lobe's edge bins empty, so those count). A low tone's
  harmonics a few bins apart filled the old 16 bins either side, and real harmonics read under the "noise". Where
  fewer than 8 such bins remain (Kaiser 14 at 12 bins up, a tone between bins at 5.5 bins through Hann) the harmonics
  can't be read: `harmonicsUnread`, `thd`, `snr` and `made` null, `thdn` still read.
- **Weighting** (A, C) applies to the noise only, THD+N and SNR, as on an analogue analyzer where the filter follows
  the notch. `level`, `fundamental`, `gain` and the harmonics stay unweighted.

plus `match {db, deg}` (R against L at the fundamental; null when the generator plays one channel only), `crosstalk {LR, RL, floorLR, floorRL, dpLR, dpRL}` dB (the listening input's tone as its lobe less the noise beside it, counted only where it stands the Crosstalk page's threshold clear of that noise, set for its two readings (about 8 dB with the noise), else null with `floor…` what it is under (the noise with that threshold on it, widened for the noise estimate's own scatter, as the Crosstalk page's bounds are); `dp…` the decimal places the window prints a counted reading to: 0 under 17 dB over its noise, 1 above, null where nothing counted; when both channels play and
`thd.xtalk` is On), `graph.bands {perOctave, base, f, lo, hi, nominal, L, R, unresolved}` (the spectrum added up into bands 1 / `rta` of an octave
wide, `rta` 1, 3, 6 or 12, on the IEC 61260-1 grid: `rtaBase` `Base 10` (centres 1000 × 10^(3k/10 rta) Hz, an even `rta` half a band off the 1 kHz line) or `Base 2`,
from 20 Hz to 20 kHz; each FFT bin counted by how much of it lies in the band, so a band's level depends little on the FFT size; `nominal` the ISO 266
nominal centres for the labels; bands narrower than two bins left out and counted in `unresolved`; each band's level in dBV; the `Bands` view;
Noise & hum has the same), and `graph.spectrum {fmin, fmax, cols, Lmx, Lmn, Lav, Rmx, Rmn, Rav}` (per log-spaced column the largest and
smallest bin and the power mean of its bins, in tenths of a dB: the max keeps a tone, the mean is what a floor reads, which density mode, its
cursor and the spectrogram's cells use, since a column's loudest bin rises with the bins it holds) and `graph.waveform {ms, dt, L, R}` (volts). With a tone the waveform is triggered:
it starts at the fundamental's first rising zero crossing (both channels from the same frame), runs at least two
periods (`ms` ≥ 10), and adds `trigger: true`, `rL`, `rR` (each channel less its own least-squares fitted fundamental
and DC: the residual THD+N sums, in volts) and `residualRms {L, R}` (over the block). `thd.view` `"Residual"` shows it;
with synchronous averaging the waveform is the blocks' average.

`graph.transfer` (with a tone whose frequency is known) is the transfer curve's bend: `{x: [...], L|R: {up: [...],
down: [...], peak}}`, each input less its own fitted fundamental, averaged at each of 81 places across the tone's swing
(`x`, percent of its peak, -100 to 100), as percent of the peak, the going-up and coming-down halves apart (the view
`Transfer`).

### Signal generator (`gen`)

reads what came back as Level & distortion does, and with `gen.signal` `Burst` and a quieter
tone between bursts (`gen.down` 10, 20, 35 or 40) also `recovery`: `{downDb, onMs, periodMs, cycleMs, expanded (the quiet tone came back further under the burst than it was played, by more than half a dB: an expander or a gate, not an overload), squashed (every channel's burst comes back under 1 dB over the quiet tone: squashed flat, no step to time from; such a channel has `squashed: true` and no timings; a burst within 0.17 dB of the quiet tone is no burst at all, and `recovery` is null), overloaded (the burst squashed by half a dB or more), slowReturn (the burst squashed by less than that, yet the quiet tone stays more than 1 dB down, and more than five times its own cycle-to-cycle scatter, for over two cycles after it: muting, a gate with a hold, or blocking with little compression; the text and the tile then give its return time instead of 'there at once'), text,
channels {L|R: {burst, rest (dBV), stands (the burst over the settled quiet tone, dB), compression (how much less than
played: 0 when not overloaded), recoveryMs, settleMs (after the burst's end until the quiet tone stays within 1 dB and
0.1 dB of where it settles: a compressor's release), attackMs, overshootDb (after the burst's start until the burst
stays within 1 dB of where it settles, read from its first whole cycle, and how far above that it stood first: a
compressor's attack; null with under 8 cycles on), releaseMs (the quiet tone's return read by the same rule as
attackMs; `gen.timing` picks the rule for both: `Within 1 dB`, the default and recoveryMs's own; `ANSI S3.22`, 3 dB
after the step up and 4 dB after the step down; `Time constant`, the time from the first whole cycle until 63 % of the
change in dB is made, null with no change to time), dip, dipMs (its deepest departure and when), baselineV, baselineMs
(the largest shift of the output's mean and how long until it is back to a tenth), periods}}, graph {ms, on, L|R: {env,
base}}, rule}`: the tone's
level a cycle at a time against the settled quiet tone, the burst periods in the first block laid over each other (the
view `Recovery`). Null when the block holds under two burst periods or no burst came back.

### Noise & hum (`noise`)

`blocks {n, max, min, mean, sd, overlap, effective, independent}` per channel (with 4 averages or more: each block's noise on its own, dBV, and their
standard deviation in dB; live blocks at the Faster hop share frames: `overlap` is the shared fraction, 0 for consecutive blocks,
`effective` the blocks' effective number of averages for one bin of the spectrum (Welch's count), from the window's overlap
correlation as `effectiveAverages` is, and `independent` that rounded: a bin's count, not a count of independent noise
readings, which can amount to fewer where blocks overlap heavily, eight rectangular blocks at 87.5 % overlap being
1.97 averages for a bin and about 1.5 for the band's noise), `detector` and per channel `detected` (with `noise.detector` `Quasi-peak`, ITU-R BS.468's meter, or `Average`, CCIR-ARM's:
the noise as that meter reads it, dBV, a sine reading its RMS, the meter run through each contiguous record the blocks came from (a run over
2^22 frames is several records; live blocks overlap and are rebuilt into one, each frame once) and its readings pooled; null for `RMS`, or no contiguous record of 2 s; the
limit grades it; `detector` names the meter in force, which is `RMS` when the record was too short for the quasi-peak, with the one asked for in `detectorAsked` and a check saying so; with the quasi-peak, `noise.qpRead` `Mean` (the meter's mean after its first second) or `Highest`
(the most it reached) picks which is `detected`, and both come back as `detectedMean` and `detectedHighest`, the
choice as `qpRead`), `rated`, `ratedDbv`, `snrRated {L, R}` (the device's rated output from `session.rated` and
`session.ratedUnit`, in words and dBV, and the signal-to-noise ratio against it; null when none is given, or it is
in watts and no load is named on the Project page, whatever load a sequence's step connected), `inputCondition` (what the device's input saw, from `noise.input`: `Shorted`, `Terminated` with
`noise.inputOhms`, or `Generator, silent`; in words, and in the summary; null when `Not stated`), `band`, `weighting` (None, A, C, `468`: ITU-R BS.468 0 dB at 1 kHz, or `ARM`: the same 0 dB at
2 kHz, also offered as CCIR-RMS, AES17-2020's name for it; read as RMS), `weightingUser` (true with `weightUser` On) and `weightingUserName` (the name of the user's curve where the figure went through it, by Weighting `User` or `weightUser` On; null where it didn't: the window, the headline and the verdict's `qualifier` name it with the weighting), `window`, `averages`, `inputRange`, `overloaded`, `overloadedBlocks` (live: how many blocks of the average clipped; the flag is set while any did), `mains`, `densityOffsetDb` (add it to the
spectrum's dBV for dBV/√Hz), `floors {"6": {L, R}, "42": {L, R}}` (or `null`; all eight ranges with `noise.floors` `Every range`), and per channel `rms` (band and
weighting chosen), `unweighted`, `a`, `c`, `itu468` (dBV), `density {at, input}` (nV/√Hz at "100", "1000", "10000" Hz:
the median over a third of an octave with every mains line's and harmonic's skirt left out, as far as the lines' modelled skirts together stand over a tenth of the noise floor there (the floor from 64-bin block medians with the lines left out); null with fewer than 6 clean bins in the third octave; `input` is `at` divided by `extGain` at 1 kHz only, where the typed gain holds, the device's input noise there; `atHw` and `inputHw` each figure's 95 % half-width in nV/√Hz, from the clean bins and the averages behind it (a median of a few bins at one average is known to about ±30 %): the window and the readings print a figure rounded to the smallest power of ten at least a tenth of it, three significant figures for a run saved without it), `dc_mv`, `lines [{hz, dbv, above}]` (the mains and its 2nd and 3rd harmonics; `above` = dB over the noise
around), `biggestLine` (the largest of `lines` that stands clear, `{hz, dbv, above, clear}`; null when no line stands clear), `snr` (against `noise.snrRef`, saved as `snrRef`; its readings row is named with that reference, `SNR re 6 dBV` or `SNR re rated 10 W into 8 Ω` (`SNR against …` before 0.24.0), as the card is, and a run's CSV details give it as `SNR reference level`, so runs side by side against different references keep separate rows; a run saved without `snrRef` takes the setting's, else the bare `SNR`), and the noise split in two: `hum` (every multiple of the mains
up to 3 kHz that stands clear of the noise around it (the test `made` describes, about 1 false line in 2000 spectra, 1 measurement in 1000 with both channels read), each less the noise under it, with the part of it the window spreads past its lobe, together; dBV, in the band
and weighting; null: none), `hiss` (the rest, dBV: the band with every mains multiple's lobe and skirt, as far as it stands over a tenth of the floor, replaced by the noise floor under it, from 64-bin block medians (on logarithmic scales, carried down the floor's slope below the lowest block read) with the modelled skirt left in the clear bins taken off; null with `hissCovered` true where those skirts cover over half the band, or the floor put under them would be over half the hiss, as a strong hum through Rectangular, Hamming or Kaiser 5 or 7 can), `humShare` (of the noise's power, 0 to 1), `humLines [{n, hz, dbv,
above, p}]` (each line's level is its lobe less the noise, with the part the window spreads past its lobe, `p` that power unweighted; the test is the one `made` describes),
`humCoarse` (true when the bins are too coarse to read the multiples apart (a line searched near one multiple, with
its lobe, reaches the next one's: 4096 points at 48 kHz with Hann) or to read a noise ring beside any: nothing is said
about hum then, rather than 'none', `lines` and `humLines` are empty, and `hiss` is the whole band, hum and hiss
together), `lines` (the first three multiples: `{hz, dbv, above, clear}`, `dbv` null where the line
doesn't stand clear), `humKind {name, text}` (what its make-up usually points to, judged from the lines' unweighted
powers so the weighting doesn't change it, and named only where hum is a tenth of the noise's power or a line stands
15 dB clear: the mains frequency itself, twice the mains:
ripple, a buzz, odd multiples, a mix) and `humPp` (the hum alone, volts peak to peak, unweighted, 10 Hz to 3 kHz; null where the hum doesn't stand 3 × over the noise left in the fold, whose RMS is `graph.mains.residual`). Top level `mainsFound` `{L, R}` (the mains as
the signal shows it, null where none stands clear: read from its clearest multiple of the first six, each looked for within
n × 1.5 Hz of n × the project's nominal, the strongest bin there taken where it is a peak, not at either end of the search
(a slope: another line's skirt), and its lobe stands clear of the noise beside it by the quantile noise alone passes once
in 1000 spectra over every place searched; a multiple shared with the other nominal, 300 Hz, is not used), `mainsUsed`
`{L, R}` (the frequency the multiples were sought at: `mainsFound`, else the nominal). Where neither input shows the
project's mains and one shows the other nominal's (50 Hz with the project on 60, or the reverse: two of its multiples
standing clear at one mains, or one clear by the gate noise alone passes once in a million spectra; one noise bin near
50 Hz is no mains), a check says so and
names the setting, and in each input that shows it `humOther` is the mains read there (Hz; the words name its nominal, 50 or 60) and `hum`, `hiss`,
`humShare`, `humKind` and `biggestLine` are null and `lines` and `humLines` empty: the hum at the project's mains
isn't the hum, and is not given; `spurs` names the other family's lines `mains × n (50 Hz)` and the density leaves
them out. Level & distortion makes the same check (its `made` then has `humOther`). Live, either check is made only
where the update before found the other nominal's mains too, so a chance find on noise doesn't flash it for one update. `mainsHz` is the mains
as found (null: no hum to find it by) and `floorsOwn` the floors again at 20 Hz to 20 kHz, unweighted and A-weighted
(what is saved with a baseline); with `noise.settleTime` `Measure` (and `floors` `Every range`) `settleS {range: {L, R}}`, how long
after the change to that range the inputs took to settle (DC within 50 µV, level within 1 dB of their final values;
counted from the range change: the driver's own wait, the time to the stream's start and the record's lead-in included; a
range the run was already on is left and come back to first, so it too is timed from a change; null: not within 3 s); with `noise.outputs` `Every range` `outputsOwn {outputRange: {L|R:
{total, alone}}}`, what the inputs read with the outputs silent on each output range (−12, −2, 8, 18 dBV; 20 Hz to 20 kHz,
unweighted, dBV) and the outputs alone with the inputs' floor taken off as powers (null: under it); and per channel `bands {audio, noHum, wide}`: the noise unweighted over 20 Hz to 20 kHz, 400 Hz
to 20 kHz (hum left out) and 10 Hz to `bandsWide[1]` (80 kHz, or as far as the rate allows), dBV. `graph.mains` `{ms, dt, L, R, hz, locked, pp}` is the hum by itself over two cycles of the
mains: every sample laid at its place in the mains cycle and averaged (the view `Hum`). With 4 averages or more, `graph.spectrogram` `{rows, cols, fmin, fmax, dt, offset, blocks, merge, L, R}` holds
each block's spectrum (oldest first; `merge` blocks power-averaged per row to fit 160 rows; `cols` log-spaced columns,
each the power mean of its bins): `L` and `R` are base64 bytes, row by row, each whole dBV plus `offset`. `noise.avg` also takes
200, 500 and 1000 for long recordings (8M frames at most). With more than one block, `graph.spectrum` also has `Lpk`, `Rpk`: peak hold, each
column's loudest in any one block (tenths of a dB, as `Lmx`); in live mode it runs since live started or since
`POST /api/v1/live/peak/reset`, and starts again when the tone or the input range changes or live restarts (a new FFT
size, the signal turned on or off, `thd.round` changed, a new target at the output); `live.peakBlocks` counts the blocks
in it.

### Frequency response (`fr`)

`method` (`Chirp`, `Stepped` or `Noise`), `level`, `channelsPlayed`, `channelsRead` (the channels whose readings are
given, which the window's tiles, the readings rows, the CSV and the time views go by: those that played, and with
`reference` `Right input` R wherever it carries the signal and L, L over R, wherever IN L hears the device, whichever
output fed it; a channel not in it has its response's readings null), `inputRange`, `smoothing`, `retaken` and
`missing` (`Stepped`: the points taken twice, and left out, as the stepped sweeps' are; empty for the other methods),
for `Noise` `noise` (`Pink`, `White`), `nfft` (the block) and `periodic` with per channel `cohMean`, `cohMin`, `cohMinAt` (the
coherence, 0 to 1, mean over the bands from 20 Hz to 20 kHz, lowest searched to the band's ends too where they are read between two near points) and `graph.{L,R}.coh` per band (from repeated chirps, the repeatability R of M sweeps converted to the coherence it estimates, (M·R − 1)/(M − 1)). `fr.periodic` `Random`:
noise that never repeats, Hann blocks overlapping by half (Welch), H1 = Gxy / Gxx against the noise played; its peaks
are held to a sine's at `level`, its RMS about 10 dB lower. `Periodic` (the default): periodic random noise, `navg`
noises of `nfft` frames, each with every FFT bin from `start` to `stop` at the same level (white) or falling 3 dB an
octave (pink) and random phases (the lowest crest factor of four draws), scaled so its peaks reach a sine's at `level`
and no further, between the samples and where one noise steps to the next (a draw whose step rings over is played that
much lower), with no clipping, each played twice over: the first time to settle, the second read whole with no window (nothing
leaks, every bin is exact), H1 summed over them; a new noise each time lets hum and distortion average out and show in
the coherence. It takes about four times as long. Either way the analyzer's delay is taken out first,
`corrected` (`{cal, curve}`: what was taken out of the response. With `fr.cal` `On`, the stored loopback calibration,
gain and phase, `{runId, created, rate, wiring}`: store one with `POST /api/v1/fr/calibration {runId?}` from a run of the
path without the device, forget it with `DELETE`; the calibration is taken out only over the span it was measured on (its first to its last point, 1 % either side): points of the response beyond it are left out, not shown with the path's own response left in, and a `warn` check names both spans; where no point of the run lies within it, the response is empty, `nothingRead` and the `summary` say so ("Nothing read: the calibration covers 21.4 Hz – 191 Hz, and no frequency of this run lies within it") and name no band, every frequency view (Gain, Phase, Bode, Group delay, Phase delay, Harmonics, Nyquist, Nichols, Coherence) draws that sentence in place of a curve, in the window and in a saved picture, and the time views keep the impulse response (`nothingRead` is null whenever the response holds a point, and names any other reason it holds none, such as every tone of a stepped sweep clipping the input); with `fr.corr` `On`, the correction curve's name, and `curveOn`,
the inputs it was taken out of (`fr.corrOn`: `Both inputs`, the default, `IN L` or `IN R`); with `fr.ref` `Right input`
a curve on both inputs cancels in L over R, so `curve` is null, `curveCancelled` holds its name and a check says so; set it with
`PUT /api/v1/fr/curve` `{points: [[Hz, dB] or [Hz, dB, degrees], ...]}` or `{path}`, clear it with `{points: null}`;
a body with neither a points list nor a path, or points that aren't 2 to 5000 finite pairs (or triples), is 400 `bad_curve`
and the curve set stays. A frequency written with kHz or a k after it is read in Hz, units after the numbers are passed over, and a line led by a number but holding other words is 400 `bad_curve`, naming the line, as for the user weighting curve. A file written with decimal commas (`31,5;-39,4`: no decimal point in the file, the fields separated by semicolons, tabs or spaces) is read as such; cells in double quotes are read (a quoted number with a comma inside it, `"-1,25"`, is refused: a decimal comma and a thousands separator can't be told apart), and a quoted line that isn't a number (a calibration file's note) is skipped; a file with decimal points on some lines and decimal commas on others (a comma between digits on a line that also has a semicolon, a tab or a space between fields, or a comma-separated line with another number of fields than the file's others), or a line with another count of numbers than the curve takes, is refused, naming the line, rather than read as other numbers (400 `bad_curve`). In a comma-separated file, a decimal comma on a line that keeps the file's number of fields can't be told from a separator and is read as one (`31,5,-1.0` among `20,-1.25,10.0` lines is 31 Hz, +5 dB, -1 degree): write every number with a decimal point.
`GET /api/v1/fr/correction` says what is stored. Both belong to the project, travel in its setup, and apply to any run
recalculated),
`sweeps` (`fr.sweeps`, 1 to 16: the log sweep played that many times and the recordings averaged in time before
anything is worked out, so noise falls 3 dB a doubling; with two or more, `graph.{L,R}.coh` and `cohMean`, `cohMin`,
`cohMinAt` say how alike the sweeps read in each band, 1 / `sweeps` at the lowest),
`irEdgeHz` (where the impulse and step views' Gaussian roll-off sits, −3 dB: 0.15 × the rate, or 0.35 × the sweep's top when the sweep stops lower),
`tonesPlayed` and `tonesClipped` (stepped only, else null: the tones played and, of them, those that clipped the input and are no point of the curve; the graph's chip counts the tones drawn against the tones played and says why fewer were),
`graph.plane` (`{L, R: {label, f, gain, phase}}` with Loop gain off: the response against the generator with the phase
unwrapped, which the `Nyquist` and `Nichols` views draw; with `ref` `Right input`, one entry, L over R; the `Bode` view
draws `gain` and `phase` on one graph),
`stopped` (a stepped sweep that ended short of its last tone: why, as qa403's sweep says it, "step 2 would put about
+12.5 dBV on the inputs, above the +9.0 dBV this sweep may reach there, set by the 1 W the 8 Ω load is rated for (2.828 V
RMS across it)" (the limit named: the load's rating, a divider's limit or the analyzer's inputs' 40 V peak; Crosstalk, CMRR,
Trend and the level sweep's stops say the same) or "cancelled before step 5 of 31"
(a first step more than a third of an octave from the probe's frequency is played 20 dB under its level
first, not kept, to read the gain there, and with `regulate` Off comes up from there by half the room the last block left
under the limit at most, divided by the output's rise per dB of the generator read between the last two where that is
over 1, each block read before the next and none kept; the step isn't played where the last block read puts it past
the limit even at 1 dB a dB of the generator, or, once the moves are too small to make, at the rise read (with
`tvf.approach` `Careful`, each move 1 dB at most): "step 1 would put about +6.1 dBV on the inputs, going by the gain read 20 dB under its level, above …; the block played to read that gain put about -13.9 dBV on the inputs. A device that compresses near its top would come in lower: a lower level, or Hold On, which reads its way up to the step, is the way round" (the figure is an estimate from
the gain read under the step, carried up to it, not a reading at its level: a device that compresses near its top, set
within a few dB of the limit, is refused though it would come in under it; with `regulate` On the last sentence ends at
"lower", and where the sweep has no `regulate` to offer (`emph` `RIAA inv`; Frequency response's Stepped method) it ends
"a lower level is the way round"), with "and the output's rise read under it (2.44 dB a dB of the generator)" after "its level" where the rise
read was over 1, or, where a block on the way up passed it already (a gain that rose
more than twice as fast as read before it, an expander, a gate opening, can't be foreseen), "a reading of step 1, played
under its level to read the gain there, put about +8.8 dBV on the inputs, above …"; a sweep that stops at its first
step this way returns no result, the error carrying these words; a block of a stepped sweep that overloaded an input on
an Auto range is played again on the range above, except where what it read, low as an overloaded block reads, is past
the limit already: the sweep stops there, "step 1 put at least about +7.9 dBV on the inputs,
above …: a reading of it overloaded the input on its +6 dBV range (an overloaded reading reads low), and wasn't played
again on a higher one", or for a block played under the step's level to read the gain, "a reading of step 1, played 0.2
dB under its level to read the gain there, put at least about …"), with a `warn`
check saying so; null otherwise and for the log sweep and noise), `stopReason` (with `stopped`: `cancelled`, `overload`
or `level`; else null). Where the stop left the reference frequency or the top of the band unread that the points asked
for would have read, no flatness is given: `flatMin` / `flatMax` are null on both channels, so there is no verdict, the
summary reads "Stopped after 3 points: no flatness" and the check adds "Only 20.5 Hz – 80 Hz was read, short of the
reference frequency (1 kHz) and the top asked for (20 kHz): no flatness is given."; where the sweep stopped short of the
reference frequency (`normHz`) that the tones asked for reached, a `warn` check says "The sweep stopped before the
reference frequency" rather than that it lies outside the sweep. A stop that left them read adds " · stopped early after
the 20 kHz tone" to the summary. A stepped sweep's tone that overloaded the input is left out of the curve, the flatness
and the verdict, with a `warn` check naming it ("The tone at 630 Hz clipped the input and is left out ..."), and sets
`overloaded` true; when every tone overloaded the curve holds no point and the `bad` check "The input clipped during the
sweep" is given,
`refHz` (the reference frequency, `fr.normHz`, 1 kHz unless changed: with `fr.norm` `1 kHz`, which reads "relative", the
graph's gain is against the gain there), `match {at1kDb, bandDevDb, bandMaxDb, bandMaxAt, phase1kDeg, phase10kDeg,
phase20kDeg, phaseDevDeg, phaseDevAt}` (right less left: level at 1 kHz, `bandDevDb` its largest change from that
across `flatSpan`, `bandMaxDb` the largest difference itself across `flatSpan`, signed, at `bandMaxAt` Hz; the
phase between the channels at 1, 10 and 20 kHz (a stepped sweep's read with the delay between the channels found from its tones and taken out first, null between two tones where the phase can't be followed) and its largest across `flatSpan`, with where; the largest differences and phase take in the band's ends where they are read between two near points, as `flatMin` / `flatMax` do, so `phaseDevAt` can be 20 or 20000; `match` and `graph.rel` are null with one channel playing, unless the right input is the reference: the other input holds only crosstalk and noise), `reference` (`Generator`, or `Right input`: then every reading of channel L below, the summary and the verdict are of L over R, the RIAA target when chosen taken out of that ratio, and channel R's are of the reference itself against the generator; each channel's `readOf` says which. IN R is read whichever channels play, a stepped sweep's too, and is first tested for the signal: a log sweep's impulse response must stand 20 dB over its quiet stretch, the noise method's coherence average 0.5 over 20 Hz – 20 kHz, a stepped sweep's tone stand 10 dB over its band's noise at most of the tones. Where it fails, `reference` is `Generator`, L is read against the generator, the summary has no ", L over R", `graph.rel` and `loop` are left out, and `referenceMissing` says why (`IN R reads no signal`, `IN R wasn't read`, `the calibration covers none of IN R's frequencies`, or `the two inputs weren't read at the same frequencies`; null otherwise), with a `bad` check saying so first, which asks whether IN R is on the device's input unless the calibration is the reason. L over R and `match` are formed at the frequencies both inputs were read at: where one input lost points of its own (a device later than the log sweep's tail cut on that input alone, a calibration holding one input only), they cover the shared points rather than being refused), and per channel `playing`, `gain1k` (dB against the
generator; a channel that didn't play, other than the right input as the reference, isn't read: every figure of it is null, its `graph` series empty and without `coh`, so the readings rows, the report, the CSV's point table (its cells blank) and limits on readings have nothing of it), `gainRef` (the same at `refHz`), `flatMin` / `flatMax` (dB against the gain at `refHz`, 20 Hz – 20 kHz, the band's ends included where the points reach them: a point within 0.5 % of an end, or the end between two points at most a quarter octave apart, never interpolated across a wider gap such as a stepped sweep's), `flatSpan` (`[lo, hi]` Hz: the part of 20 Hz – 20 kHz the points cover, which the summary and the result's own `flatSpan`, the judged channels' narrowest, name when the sweep doesn't reach the band's ends; the gain matching, the interchannel phase and the coherence are read over it too), `at`
(`[{hz, gain, abs, phase, readHz?, between?}]`: the response at each frequency listed in `fr.marks`, text, twelve at most;
`readHz` where no point lies at `hz` and the end point up to 5 % beyond was read instead, as a stepped sweep's first tone at 20.5 Hz is, or where `hz` falls between two points more than a quarter octave apart, one of them outside 20 Hz – 20 kHz, and the nearer, up to 5 % away, was read (a straight line across such a gap is no reading: a stepped sweep's 18.3 and 23 kHz tones would put the converters' roll-off at 23 kHz into 20 kHz); `between` (`[lo, hi]`, Hz) where neither is that near, and `gain`, `abs` and `phase` are then null; `gain` against
`gainRef`, `abs` against the generator, null outside the sweep; with `fr.target` RIAA `gain`, `phase`, `flatMin` / `flatMax`,
`phase20` and `phase20k` are of the deviation from the curve, while `abs`, `gain1k` and `gainRef` stay the gain itself). The verdict adds `within {L, R: {lo, hi: {hz, beyond}}}`:
the frequencies between which each channel stays inside ± `limits.fr` of its gain at `refHz`, read outward from there
(`beyond`: still inside at the sweep's end; null when it is outside at the reference itself). Also `readAt` (`{"20": hz, "20000": hz}`: where the readings named for 20 Hz and 20 kHz were taken, when no point lies there and the end point was read instead; empty when the points reach them), `phase20`, `phase20k` (degrees, delay removed), `gd20us` (group delay at 20 Hz, µs) and `pd20kUs` (phase delay at 20 kHz, µs, its 2π branch anchored at `refHz`, the phase there taken as within three quarters of a cycle of lag and a quarter of lead of the phase a minimum-phase response would have there, worked out from the gain across the whole sweep by Bode's gain-phase relation (a gain falling 20 dB a decade throughout is 90° of lag; −270° to +90° where the gain is flat); both, and the graph's `gd` and `pd`, are read from the phase with every fitted delay taken out, the device's own share, and the analyzer's with `fr.delay` `Included`, added back as time, so they don't alias where a delay left in the phase would turn more than half a cycle between bands; a stepped sweep, which has no fit, finds the delay from its tones' phase, and where the phase still turns more than 120° between neighbouring tones the figures that need that step are null, in the graph too, and a check says so), `delayFrames` and `delayMs` (the analyzer's own calibrated output-to-input delay, which is
what is removed from the phase, so a device's own lag shows), from a log sweep `stepRiseUs`, `stepOvershootPct`,
`stepSagPct`, `ringKhz` (the step response through a Gaussian roll-off at 0.15 x the rate; overshoot and ringing are
read against the step's own top state level, its trend over 1-3 ms extrapolated back to the edge, so a response that
falls at low frequencies, whose step sags there, reads its sag as `stepSagPct` (by 1-3 ms, percent of the top), not as
overshoot (IEEE 181); `stepRiseFloorUs` and `stepOvershootFloorPct` at the top level are a flat device's; with `fr.target` `RIAA` the impulse and the step are of the response against the curve, as
the gain is; with `reference` `Right input` L's step and impulse are of L over R, R's of the reference against the generator, for each channel in `channelsRead` whether or not its output played; each channel's `irZeroMs` and `irDeviceMs` (log sweep only, else null) give its views' time 0, which is also the time 0 of its harmonics' windows: each channel's own, where its response arrives (its `fittedDelayFrames` where it carries the signal, the analyzer's own delay where it doesn't, moved from the analyzer's own delay by whole frames), `irZeroMs` in ms after the generator and `irDeviceMs` how much of it is past the analyzer's own delay, so a channel later than the other is drawn and read from where it answers and their timing against each other is the difference of their `irZeroMs`; for L over R, `irZeroMs` is null and its views start where the device answers, `irDeviceMs` after the signal reaches IN R (L's arrival over R's, in whole frames; null where it wasn't found, and then they count from where the signal reaches IN R). Runs saved before these were per channel carry one `irZeroMs` and `irDeviceMs` at the top level, the earlier channel's; all three `null` where the step has no settled value to rise to, a response far from flat) and `sweepThd1k`, `sweepH2_1k`, `sweepH3_1k`, `sweepThdMax {hz, db}` (harmonics from the sweep itself,
Farina: each harmonic's impulse response lands ahead of the main one; `graph.harm.{L,R} {f, h2..h5, thd, floor}` in
dB against what the device put out at the frequency driven, whatever target the response is read against and
however the sweep was shaped; `null` where a harmonic doesn't stand clear of the noise beside it, by 3 dB in a wide
band and up to 10 dB in a narrow one, or is a steady line such as hum; `sweepThdMax` comes only from bands 6 dB over
the floor, `null` when there are none, and `sweepFloor1k` (also `sweepThdBound1k`) is the bound THD at 1 kHz is under: the harmonics found plus what each unseen one of H2–H5 could hide under its gate (the window shows `<` it when none was found; `graph.harm.bound` holds it per band, `graph.harm.floor` H2's window noise alone); `graph.ir` holds
the impulse and step responses; `graph.spectrogram` (since 0.32.0; the view
`Spectrogram`) short FFTs through the whole recording of each input, Hann, `fr.sgFrame` points each (256 to 8192,
2048 by default), an eighth of a frame apart or further, 320 frames at most, in the form Level & distortion's has it
(`{rows, cols, fmin, fmax, dt, offset, frame, frameMs, hopMs, L, R}`, a row a frame, oldest first): the sweep a rising
line, each harmonic of the device a line above it; null where the run saved no recording of its inputs), `fittedDelayFrames` (the delay the data alone suggest: the
window's Delay tile shows this, in ms. Every method defines it alike: whole frames from where the impulse response peaks,
then the fraction from the phase slope between 100 Hz and 10 kHz where that is under a frame, or, where the peak is
flat (the frames either side within 0.1 % of it), the vertex of a parabola fitted to its top, so a response spread out in
time (a low-pass, a crossover's output), which has no single delay, reads its peak by each method, to a fraction of a frame; the noise method first
lines the record up on the cross-correlation of the noise as played with the whole record, so a delay longer than a block
is found whole, and takes the peak of the impulse response worked out from the noise) and `extraDelayUs` (the difference: a device's lag, or a digital device's real delay). The record bounds that delay: a log sweep is followed by 2048 silent frames (42.7 ms at 48 kHz, 10.7 ms at 192 kHz), and for an input whose `fittedDelayFrames` passes them the bands from a little below where the sweep was when the record ended (by the time the record's hard end ripples the response there, and a band's width) are left out of `graph`, the flatness and the corners, with a `bad` check naming the delay and the frequency; the noise method lines its blocks (random) or periods (periodic) up on the delay, and where that leaves fewer than `fr.navg` in the record it reads those and a `warn` check says how many were left. `corners {ref, refHz, against, lo3,
hi3, lo1, hi1}` (the −3 dB corners and the ±1 dB band, each `{hz, beyond}`, read outward from the reference frequency `refHz` against the
passband's median gain over a decade centred on it (316 Hz to 3.16 kHz for 1 kHz), or the gain at the reference frequency, `refHz`, with `fr.bwRef` `1 kHz` (the value's name; the window names that entry for the reference frequency); the interpolation held to the pair; `beyond` true: not reached, `hz`
is the sweep's end), and `gated` (true when the
chirp was long enough for its harmonic echoes to be gated out of the response: 131072 frames and up at 48 kHz, 262144 at 96 kHz, 524288 at 192 kHz, the lengths being in frames and the gate's need a time; a check says so when it was not).
`pd20kUs` (phase delay at 20 kHz, µs), `graph.L`, `graph.R` and (both channels, not when the reference is missing) `graph.rel` (L over R, its phase wrapped to ±180° as each channel's is) are `{f, gain, phase, gd, pd}` (`pd`: phase
delay, −phase ÷ 360f, µs, the phase unwrapped and its 2π branch anchored at `refHz` as for `pd20kUs`, so an inverting device reads half a cycle
late and a high-pass leading by more than a quarter cycle there reads as a lead) with the display settings
(normalisation, delay) applied. With `fr.loop` On, `loop` holds a feedback loop's stability, keyed `L` (L over R with
`fr.ref` `Right input`: an injection; null when the reference is missing, since L against the generator is then −T/(1 + T), not the loop) or `L` and `R` (each against the generator: a broken loop), each `{label, inverted, inversionFrom, inversionUnclear, peak {hz, db}, loop1k, feedback1k (dB, 20 log |1 + T|),
above (the loop gain reaches 0 dB anywhere in the sweep), hf, lf, closest {dist, hz, peakingDb, unresolved}, assumed, positiveFeedback}`.

`inverted` says whether the measurement includes the loop's inversion (−T, not T): `true` (the inversion is taken out),
`false`, or `null` if it isn't known. `fr.loopInversion` says how it is decided, and `inversionFrom` which way it was:

- `included` and `excluded` (the inversion is in the measurement, or isn't) are taken as given: `inversionFrom` `set`.
- `auto` with `fr.ref` `Right input`: an injection as the Guide wires it, IN R where the signal goes into the loop and
  IN L where it comes back, reads −T (`hookup`), unless the response plainly fits T.
- `auto` otherwise: read from the response alone (`automatic`). The phase, less the phase that the slope of the gain
  accounts for, is that of a delay (T), or of a delay plus 180° (−T). It is answered only where one of the two fits within
  20° over the band that was well measured, whatever the gain does beyond the sweep, and the other doesn't.

Where that can't be told, `inversionUnclear` is true, `inverted`, `feedback1k`, the fields of `closest` and every margin
are null, and the phase stays as measured. An all-pass or a zero in the right half plane far below the sweep's start
looks the same as an inversion: set `fr.loopInversion` for a loop that has one.

`hf` (above the band) and `lf` (below) are each `{crossHz, crossPhase, pm, crossings, pmAtMost, gmHz, gm, conditional,
gmFall, gmFallHz, gmBeyond, gmBelow, pmUnresolved, gmUnresolved, unresolved, positiveFeedback, turnUnclear, delayTurnsMs,
wrongWay, endHz, endDb}`; those after `gm`, `crossings` and
`pmAtMost` are there only where they apply. The margins are read from the finest bands (1/96 octave; a stepped sweep's own
tones), before `fr.smooth` smooths the graph, and between two points along the curve through the six nearest (the gain in dB and
the phase against log frequency; straight where the points are fewer than 6 an octave). Their signs come from one count over the
whole sweep, of how often the loop gain goes round −1. It starts at the largest loop gain anywhere in the sweep and goes out to
each side: every pass of ±180° above 0 dB counts, with its direction. Where a side's passes don't cancel, the loop would oscillate.

- `pm`, `crossHz`, `crossPhase`: the smallest phase margin of the `crossings` 0 dB crossovers on that side, degrees.
  Negative: the loop would oscillate. It then counts everything past ±180° (a crossover at −530° reads −350°, not −10°).
  Turns of 360° that a delay adds below the band, before the gain rises above 0 dB, are not counted. They don't affect stability.
  The gain has to pass 0 dB by 0.1 dB to count as a crossover. Where it only touches 0 dB, goes back and forth over it within 0.1 dB,
  or is that near it when the sweep ends, every point there still counts for the smallest margin: `crossHz` is then that point's.
- `gm`, `gmHz`: how far the loop gain can rise before the loop oscillates, dB, and where. Negative where it would
  oscillate as it is: how far the gain must fall for it to stop. `gmBeyond` true: ±180° is passed above 0 dB and the
  sweep ends above 0 dB, so there is no gain margin. `gmBelow` true: the loop would oscillate, and the pass that says how far
  the gain must fall lies below the sweep's start.
- `conditional` true, `gmFall`, `gmFallHz`: the phase goes past ±180° and comes back while the gain is above 0 dB (a
  conditionally stable loop). The loop oscillates if its gain falls by `gmFall` dB. Where that can't be read, `gmFall` is
  absent and `gmUnresolved` holds the step. A sweep that ends above 0 dB says it too.
- `pmAtMost`: the sweep ends above 0 dB after a crossover. `pm` is null, and the margin is that or less. It isn't rounded, and a
  limit is held against it as it is. The card and the readings show it rounded up. From 179.5° it says nothing, so they say only
  that the crossover is beyond the sweep. The CSV carries the figure, with the bound `<`.
- `unresolved` `[Hz, Hz]`: the phase between these two points is unknown, and the margins on that side depend on it, so they are
  null. Nothing past such a step counts on either side. The causes:
  - the phase changes by more than 90° between them;
  - a tone between them clipped, was left out or has no figure;
  - a delay turns the phase too fast for their spacing;
  - one of them isn't clear of the noise.

  The margins depend on it if the loop gain beside it is higher than 0 dB, than −6 dB (beside a point that isn't clear of the
  noise) or than −20 dB (where a tone or a point is missing). Further down, the figures are given and `assumed` names what is
  missing.
  `gmUnresolved`: only the gain margin depends on such a step. `pmUnresolved`: the points there are too few to read the phase margin within 0.15°
  (a sharp resonance at 12 points an octave); `gmUnresolved` says it too where the gain margin can't be read within 0.05 dB.
  `closest.unresolved`: the loop gain may come nearer to −1 there.
- `positiveFeedback` true (on `loop` itself too): the loop gain is above 0 dB at its largest with its phase within 30° of ±180°,
  and the rest of the response doesn't confirm that reading. The loop oscillates or latches, or `fr.loopInversion` is wrong. A negative
  margin is given; where there is none, the margins, `feedback1k` and the fields of `closest` are null.
- `turnUnclear` true: the phase at the largest loop gain leads the phase expected from the gain's slope by more than 90°, in a
  sweep that starts above 0 dB. The true phase may be 360° lower, so the margins are null. Start the sweep lower.
- `delayTurnsMs`: the phase falls with frequency as a delay of this many ms would make it. The delay alone turns the phase by more than
  180° at the largest loop gain, and the sweep doesn't show from where, so which side a pass of ±180° belongs to isn't known: no
  margins. Where the response tells the whole turns too (a sweep from low enough down), the margins are given.
- `wrongWay` true: the count has a sign that no real loop can give. The inversion is probably wrong, and the margins are null.
- `endHz`, `endDb`: the sweep's end on that side and the loop gain there.

`assumed` lists the assumptions behind the margins and what the sweep can't show, one sentence each (where `inversionUnclear`, only the ones on the
tones of a stepped sweep and on what was left out):

- unless `inversionUnclear`: "The phase at the largest loop gain is taken to be within 180° of the loop's true phase. Extra turns of 360° below
  the start of the sweep can't be seen." (The card and the readings leave it out where no margin is given.)
- `inversionFrom` `automatic`: "The app found the inversion by comparing the phase with the slope of the gain over the band. This can
  be wrong for a loop with a right-half-plane zero. For such a loop, set Loop inversion yourself."
- fewer than 6 points an octave at a crossover: "The sweep has fewer than 6 points per octave where the loop gain crosses 0 dB. The
  phase is assumed to change by less than 180° from one point to the next."
- a stepped sweep, always: "The loop gain is assumed to be smooth between the tones. A resonance narrower than their spacing doesn't
  show."
- a tone or a point inside the sweep that was left out, clipped or gave no figure: "There is no reading at 4 kHz, 4.24 kHz and 4.49 kHz. The
  sweep can't show what the loop does there." (the first six are named, then "and 3 more").
- `positiveFeedback`: "The feedback is positive at the largest loop gain. The loop oscillates or latches, or Loop inversion is
  wrong."
- `delayTurnsMs`: "The phase falls with frequency like that of a 0.78 ms delay. The sweep doesn't show how many turns of 360° came
  before it, so the margins can't be calculated. Start the sweep lower."

`closest.peakingDb` is −20 log `dist`, how much feedback raises errors there (the peak of |1/(1 + T)|). It is not the peak of
the amplifier's own response. A run saved by an earlier version keeps the fields and figures it was saved with until it is recalculated.
`graph.loop.{L,R} {f, gain, phase}` is T with its phase unwrapped from the band outward. Band frequencies are the mean of the FFT bins each band averages.

**A phono stage.** `fr.emph` `"RIAA inv"` shapes the generator by the inverse RIAA curve (the log sweep and the stepped
tones; not the noise method), as a cartridge's signal is: `level` is then the level at 1 kHz, the bottom of the band
plays 19.3 dB under it and 20 kHz 19.6 dB over it, and it is that loud end the ceiling is held to (`400 above_ceiling`
before anything plays). The response is still worked out against what was played at each frequency. `fr.target`
`"RIAA"` (an analysis setting) takes the RIAA playback curve out of the response, in gain and phase, so that
`flatMin` / `flatMax`, the graph, the limit and a limit curve are the deviation from the curve: the stage's RIAA
accuracy. The results say which with `target` (`Flat`, `RIAA`, or `RIAA + IEC 7950 µs`: the 1976 IEC replay pole added, −3 dB at 20 Hz) and `emphasis`; `fr.emphTop` (`Unlimited`, `3.18 µs pole`, `Flat above 20 kHz`) caps the inverse curve's rise. `tvf.emph` shapes the stepped
frequency sweep the same way (each step's `dbv` is its own level, and its gain is against that). The sequences
`phono-valve` and `phono-solid` use both at 5 mV (moving magnet), `phono-valve-mc` and `phono-solid-mc` at 0.5 mV.

### Stepped sweeps (`tvf`, `tvl`)

`tvf.pts` is `ISO3`, `ISO`, `1`, `3`, `6`, `12` (per octave), `10`, `31` (points),
`PPO` (`tvf.perOct` per octave, 1 to 96), `N` (`tvf.count` points, 2 to 400) or `Custom` (`tvf.list`, text: the
frequencies as typed, `"20, 50, 100, 1k, 10k"`, played in that order; `start` and `stop` don't apply). `tvl.plan` `Custom` plays `tvl.list` (text) instead of
`from`/`to`/`step`: the levels in the unit they are set by (dBV at the device, or volts or watts at the output),
lowest first. `nest` (text, four values at most) makes one run a family: `tvf.nest` lists more levels (in the unit the
level is set by), `tvl.nest` more frequencies; the listed ones are measured first and the one in the settings last, each
saved as its own run (its record carries `nest: {label, index, of}`), the job's `runIds` and `results` list them all,
and the earlier ones become the overlays of the measurement's graph. `avg` (1 to 16) records that many blocks per step and averages their spectra's
power; `tvf.fftMode` `Adaptive` doubles the FFT size for the low steps until the tone sits on bin 32 or higher (256k at
most). `tvf.approach` (`Normal`, the default, or `Careful`; with the level set at the output): how a frequency sweep
comes up toward its level limit (the load's rating, a divider's limit, the analyzer's inputs). `Normal` sizes each move
up by the readings so far, as `stopped` and `regulated` below say, and keeps the limit only where the output rises over
a move no more than twice as fast as read. `Careful` bounds the generator's moves within a step, for a device whose gain changes with the
level (an expander, a gate, a limiter's release): none of them up toward the limit is larger than 1 dB (less near it, as
`Normal`), each block read before the next, up to 40 moves a take; that covers a held step's moves, a held step's start
above where the step before ended or above its sighting, and, with `regulate` Off, the way up from a first step's
sighting, the step never played straight after that block (and not played, `stopped` "step 1 wasn't played: coming up
on it 1 dB at a time at most, the last reading, 3.0 dB under its level, put …, when the moves ran out", where the moves
run out more than 1 dB under it). The level set at 1 kHz before the sweep comes up the same way from the probe's
reading (its trim's first reading no longer at the level the probe's gain gives, one move from it; up to 100 moves, and
the trim's corrections up held to the same bound, and neither going past what the trim without it can reach (the level the probe's gain gives plus 3 dB) nor on into an output read clipping (THD+N over 10 %): a device that can't give the level is refused or flagged as under `Normal`, at no higher a drive; `drive.trimMoves` counts those readings, and `drive.trimHeld` is true
where the trim was held short under the limit, which the shortfall's check names where it is over 0.25 dB). A later step is sighted as a
first step is, held or not, where no gain has been read within a third of an octave of it (0.36 octave, so ISO 266's
rounded third-octave centres count as near) and the gains read so far leave it less than 20 dB under the limit: its
first block is played where the highest gain read so far puts it 20 dB under the limit (20 dB under its level at
most), and it comes up from there as a first step does, refused as one is (`stopped` "step 2 would put about …, going by
the gain read 2.7 dB under its level …"), the steps before it saved. With `regulate` Off, a step whose level is more than
1 dB over the step before's (an `emph` `RIAA inv` sweep's curve) is sighted 1 dB over the step before's level and comes
up the same way. It costs readings: about 20 more for a first step 20 dB over its sighting, as many as the dB from the
probe to the level set (40 to 80, as a rule), and about 20 more for each later step sighted (a sweep of one point an
octave near the limit has most of its steps so). A gain that jumps within one move by more than the room left after it
(a gate opening 10 dB at once with 6 dB to the limit) can still pass the limit; so can a later step's gain more than 20
dB over any read before it, or, at a step within 0.36 octave of a gain read, higher than that by more than the
room left (a sharp peak in the response); such a reading ends the sweep after its step, as with `Normal`. `Careful`
doesn't reach the probe's own readings at 1 kHz, which climb 20 dB at a time from 80 dB under the level set while they
can't hear the device, and stop 40 dB under it as a rule. `steps`, one per tone, each `{set, f, dbv, inputRange, outputRange, tries, settled, spread, overloaded, target, fft,
averages, L, R, calibrated}` with per channel `{level, fundamental, gain, phase, gainRaw, phaseRaw, thd, thdn, snr, h: [H2..H5 dBc], h6p
(H6 to H10, summed), noise (-SNR: the noise in the band against the tone, every harmonic in the band left out, where THD counts H2 to H10; `snr` and `noise` are null where a bin-centred tone's leakage through Kaiser 5, Kaiser 7 or Bartlett had too few bins left between those harmonics' lobes for its model to be fitted to, or where the scatter taking it off leaves is more than 0.7 of the noise (0.3 through Bartlett): see `leakageOver`), hAll: [[h, dBc], ...], even, odd (the even and
the odd harmonics summed), thdFloor, thdBound (as Level & distortion's: THD is under `thdBound` where `thd` is null), floor, floorLevel (with `floor` On: the noise read with the generator off on this step's
input range, in dB against the step's tone and in dBV), volts, watts}` (`gain` and `phase` have the stored loopback
calibration taken out where one is stored for this rate and wiring, `calibrated` true and the top-level `calibration`
`{runId, created, rate, wiring, inputRange}` saying which; `gainRaw`, `phaseRaw` are the readings as made) and, for `tvf`, `hNorm` (H2..H5 each corrected as `thdNorm` is) and `thdNorm` (THD with each harmonic corrected for the device's gain at its frequency, from the sweep's own gain
curve; harmonics above the sweep's top aren't counted; each step gated for its channels) and `thdNormSweep` (the same from the harmonics that stand clear for the whole sweep, every step and channel together, null where none does: what `worstThdNorm` is the worst of; absent for an outside source) (`target`: the output level the step aimed at, dBV, set at the output; else null); `stopped` (why a sweep ended
early, or `null`) and, for `tvl`, `stopReason` (`cancelled`, `overload`, `thdn` (THD+N in the run's band and weighting, or THD (H2 to H10, unweighted, whatever the band) where it reads higher, over the stop limit; `stopped` says which),
`level`, or `unread`: a step's THD+N read nothing, a dash, so the THD+N stop couldn't be watched and the sweep went no higher); `floors` (`[{range, outputRange, L, R}]`, the generator-off noise in dBV on each (input range, output range) the steps used, the output range pinned while silent so the generator's own noise on that range is in the floor; null with `floor` Off); `levelTop` (the highest RMS level any block the sweep played read on a measured input, each block's mean taken off, dBV at the device: kept or not, a held step's first block, its regulating and settling tries, an overload's retry, a retake, a first step's sighting; the check of the load's rating reads it besides the kept steps, and one past the sweep's limit ends the sweep after its step, `stopped` saying "a reading of step 3 that wasn't kept put about ..."; null where nothing was read, and for a run from an outside source. A sweep set at the output whose first step lies more than a third of an octave from the probe's 1 kHz plays that step once 20 dB under its level first, a block not kept, to read the gain there: a held sweep starts from it (never higher than the probe's gain would put the generator, nor more than half the room that block leaves under the limit above it), and a step it shows would pass the limit isn't played, "step 1 would put about ..., going by the gain read 20 dB under its level", the words naming that figure an estimate and what the block played to read it put out: a device that compresses near its top, set within a few dB of the limit, is refused though it would come in under it, and a lower level, or `regulate` On, is the way round); `band`, `weighting`, `weightingUser` (true with `weightUser` On) and `weightingUserName` (the name of the user's curve where the figure went through it, by Weighting `User` or `weightUser` On; null where it didn't: the window, the headline and the verdict's `qualifier` name it with the weighting),
`window`; `retaken` and `missing` (below); and per channel summaries: for `tvf` `worstThdn, worstAt, bestThdn, bestAt, worstThdNorm, worstThdNormAt, gainMin, gainMax, phaseFirst,
phaseLast, thdFirst` (the worst and best, the normalised THD and the gains over the steps that didn't overload the
analyzer's input, which stay in `steps` and are said in a check; over every step only when all overloaded; each
step's harmonics are gated for its channels, noise alone showing one in about 1 step in 1000, and `worstThdNorm`
counts only the harmonics that stand clear for the whole sweep, every step and channel together (the steps' `thdNormSweep`); where a step's own `thdNorm` stands over it by more than 0.05 dB, or gives a figure where it is null, `worstThdNormStep` and `worstThdNormStepAt` give the highest such step and its frequency (else null), and the readings name it ("highest step, gated alone"); `bestThdn`, `bestAt`
are taken over the steps whose H2, its window lobe and a bin more, lies inside the band (above it THD+N is the noise
alone), over every step only where none does, `bestBlind` then true; a step's harmonics that fall within 2 + 2 lobes of
bins of a mains multiple (to the 20th) where hum is read, no more than 10 dB under the harmonic as read (the
generator-off floor block for the step's range shows a clear line there, or, with no floor, the nearest multiples no
counted harmonic falls on show one in the step's own spectrum, when they are listed in `hMainsBeside` too: hum seen
beside the multiple, not read on it), are listed in the step's `hMains` (its hum reads as
distortion there), left out of `thdNorm`, `hNorm` (null there), `thdNormSweep` and `worstThdNorm`, and of `thdFirst`,
whose `thdFirstLeftOut` lists them (null when none; `thdFirst` null when none is left), and a check names each step
with its harmonics ("Hum was read where ..." from the floor, "Hum was seen on the mains' multiples beside ..." without
it); one on a multiple where no hum is seen is counted, and with no floor block (`floor` Off) it is
listed in the step's `hMainsCounted` (hum there can't be ruled out) and a check names those steps; one the floor block
reads hum under, more than 10 dB but no more than 25 dB, is counted and listed in `hMainsMoved`, with `hMainsMovedDb`
the most that hum can have moved any of them (hum in the harmonic's own bins adds to it by their phases: hum 10 dB under
can move it by +2.4 to −3.3 dB, 20 dB under by +0.83 to −0.92, 25 dB under by about 0.5), and a check names those steps
with the most; the step's `thd` stays as measured); for `tvl` `thdnAt {"0", "-10", "-20", "-40": {dbv, thdn}}`, `worstTopThdn` (−20 to 0 dBV, or the whole sweep, as `worstTopWindow` says),
`regulated {steps, held, capped, cappedWhy, missed, lost, tolDb}` (a frequency sweep with `tvf.regulate` On and the
level set at the output: at how many steps the output was held within `tolDb` of the target, the steps left out counted
among `steps` but never as held; `capped` the frequencies where the generator reached the ceiling on any reading (a
later one that came back down too) or was held short of the sweep's limit, `cappedWhy` saying which for each
(`ceiling`, `limit`: another input, not held, would have passed the load's rating or the inputs' limit at the gain it
read; a step starts no higher than the highest gain heard on any input so far in the sweep allows (a gain that dipped at the
step before may be back at this one), and a reading found past that, a gain risen past any heard before, is brought down as soon as it is read, before anything else, whether or not the held input
heard its tone (one that overloaded the input is
first taken again on a higher range, unless what it read is past the limit already: see `stopped`); a move up takes the generator by half the room left under the limit at most, divided by the output's rise per dB of the generator where that was read over 1 (an expander, a gate opening: between two of the step's readings 0.2 dB or more apart, or nearer where it rose more steeply than the readings' scatter (0.05 dB of the output's rise) could make it, and until it has those, as the step before last read it), and never from below past the level the step would have started at without a reading there; each move is read again before the next, and those moves, up to ten a take, come on top of the four tries; a step starts no more than half the room above where the step before ended; a reading brought down is brought down by the output's fall per dB the step has read (a compressor's gain is higher lower down); the limit is kept only where the output rises over a move no more than twice as fast as read so far: a gain that begins to rise between two readings, rises faster than that, or jumps (an expander's knee, a gate) can't be foreseen, and such a reading past the limit ends the sweep after its step; `tvf.approach` `Careful` takes every one of those moves 1 dB at most); `missed` where the output wasn't held when its readings ran out (its check says how many); `lost` where the held input heard no tone on a reading
(a block dropped, a relay muting, a sense lead off): only a reading that holds its tone moves the generator up, so it was
left where it was, and the step taken again, or left out, or else brought down, where another input heard its tone past
the limit, and read again, and kept from a later reading that held its tone (a step's `lostLast`: the reading with no
tone ended the take; a run saved before `lostLast` was lists only those); each says so in a `warn` check; each step's
meta, and each `missing` entry that was regulated, carries its own `regulated {tries, held, capped, why, lost, lostLast,
ceilingTries}`), `gainRef` (the gain a linear device would have: the median gain over the steps where the sweep is cleanest, THD+N
within 3 dB of its lowest, overloaded steps left out; with fewer than three such, over the stretch from 3 dB under the
loudest step down 20 dB; with fewer again, the middle half of the sweep), `gainDeparture` (the largest departure from it: compression reads below 0; taken only over the steps whose tone
stands clear of the noise in its own lobe, its gain read to 0.1 dB (95 %), about 42 dB over that noise; null where no
step does), `departureAt` (the level where it is largest; null with it), `departureLeftOut` (how many steps it left out
for the noise, a `warn` check saying so), `departureSteps` (how many steps it was taken over: neither overloaded nor left out
for the noise) and `gainFirst`; each step's `linDev` is its own departure, for the Linearity view. `noiseMod`
(`tvl`; Fielder's noise modulation, as Cabot's Fundamentals of Modern Audio Measurement describes it): `{f (the
third-octave centres, 20 Hz to 20 kHz), levels (each step's generator level, dBV), chanceDb, ranges (the input ranges
the steps used: more than one moves the analyzer's own floor, about 6 dB a range, and a check says so), rangesChanged (true when they hold more than one: each channel's `worst.excessDb` is then null and `worst.judged` false, the spread kept as data), L|R: {bands (per step, the
noise in each band, dBV: the step's spectrum through `tvl.win` with the tone's and every harmonic's bins left out and
the bins left scaled to the band's whole width; null above 0.45 of the rate or with no bin in the band), spread (per band, the highest less
the lowest over the steps, dB), bins (per band, the bins x averages its noise was read from, the masked ones left out),
chance (per band, what steady noise alone spreads it by over that many steps: the 99th percentile of the spread, by
Monte Carlo from the band's sigma, 4.34 sqrt(K / bins) dB, K the window's n sum w^4 / (sum w^2)^2, 1.94 for Hann), worst
{db, hz, chanceDb, chanceWorstDb, excessDb} (the band that spread most among those whose chance is `chanceDb`, 1 dB,
or less; chanceWorstDb is what chance allows the largest spread over all those bands, the same percentile, and excessDb
the worst band's spread over it: modulation that is more than chance when positive), from (the lowest such band)}}`;
null with under two steps. The view `Noise
modulation` draws it (`dynamics` also carries `ratioAbove`, one over the slope above the knee alone, and `ratioTop`, from the top three steps: a soft knee reads short of its ratio until the sweep is well past it). `dynamics`
per channel (`tvl`): the static curve, the fundamental against the generator's level fitted with two straight lines
meeting at a knee (`app/dynamics.py`): `{kind ("linear", "compression", "limiting" (10 : 1 or more), "expansion",
"upward compression", "upward expansion"), ratio (the steeper slope over the shallower; a linear device's 1 / its
slope), ratioAtLeast (true at 100 : 1, a slope flat to within the readings), thresholdIn, thresholdOut (dBV at the
knee; null when linear), slopeBelow, slopeAbove, fitDb (the fit's RMS error), points, clipping}`; `clipping` is true where a compression or
limiting bend's steps above the knee reach 1 % THD+N, 20 dB or more over the steps below it (a plain stage swept past
clipping, which two lines fit as a 'ratio' that only says how far past it the sweep ran), with `thdnAbove` (the worst
THD+N above the knee, dB): the window and the readings then give no ratio; steps with THD+N above −10 dB
or that clipped are left out; null under three steps. A knee needs three steps each side, slopes 0.1 apart, and two
lines leaving under a quarter of one line's squared error.

**Each point proves its tone.** Before a stepped sweep (`tvf`, `tvl`, `fr` stepped, `xtalk` tone by tone, `cmrr`'s
first pass, both passes of `zout`; `imd`'s swept pairs too, below) keeps a point, it checks that the block holds the
tone asked for, on every input measured: the tone stands 20 dB over the noise beside it (a gap in the block, a splice
or a change of tone part-way spreads the tone around it, so it doesn't); the strongest line between a few hertz and
0.45 of the rate (the mains' first 20 multiples aside, `noise.mains`) is not the tone played before (a stale block, or
half a change); and its level is
within 6 dB of what the gain so far leads to expect (the last point whose tone stood clear; the first point, the
probe's gain where the level is set at the output, else nothing), widened by 24 dB an octave between the two points.
Whether a tone is expected at all is judged against the quiet: the lowest of the noise beside it, the block's own noise
across the band and the noise beside the last point kept (so a bad block's spread can't excuse it), with the 6 dB
widened by one octave's 24 dB at most (a silent first point five octaves from the probe is still caught). A level
sweep proves the frequency and that the tone is heard, not its level (a gate or a clipping device moves the gain). A
tone expected under the quiet, or with nothing to expect and not heard, is kept as it is, unless the strongest line,
standing clear of the noise beside it, is the tone played before (a stale block); a tone expected over the quiet
fails where another line, clear of the noise, is the strongest and it isn't heard. A tone heard clear of the noise holds
whatever else is stronger (hum at the other mains frequency, a supply's whine): the point is kept, and an `ok` check
names the points and the strongest such line, with the tone's level on the same input beside it ("At 4 steps (−80 dBV,
−75 dBV, −70 dBV, …) another line was stronger than the tone, at its strongest 49.8 Hz (−60.0 dBV on IN L, where the
tone read −80.0 dBV); ..."), in `tvf`, `tvl` and `fr` stepped; a level sweep's points are named as its axis names them,
by the output each aimed at where the level was set at the output ("100 µV, 316 µV"). Where such a line lies within a
bin of one of the other mains frequency's first 20 multiples (50 Hz with `noise.mains` 60, or the reverse) and not the
project's, a `warn` check says which multiple it sits on, not that it is mains (a device's own line can sit there too),
and asks for Mains frequency to be set if it is hum. The check reads the spectrum the
point is analysed from; nothing more is recorded when it passes. A point that fails is recorded once more, its tone
played 0.5 s longer first (or the dwell again, where longer). It is kept if the second block holds its tone, or if both
blocks held the tone, failing only on its level or on how clear it stood, and read it within 1 dB of each other: a
steady device's own response (a steep filter, a notch), which a stale, dropped or changing block doesn't repeat. Kept,
it is listed in `retaken` (frequencies in Hz as played; a level sweep's, generator levels in dBV at the device; `xtalk`
adds `retakenDriven`, the output playing for each); failing again, it is left out of `steps`, the curve and the
grading, and listed in `missing: [{f, dbv, why}]` (the tone in Hz as played, the generator level in dBV, and in words
why the block didn't hold it; `xtalk`'s entries add `driven`, the output playing; a `tvl` or `imd` level sweep set at
the output adds `target`, the output level it aimed at in dBV). The summary ends `· 1 point left out (5.02 kHz), not
graded` when any was, a `warn` check names them and what to look at with the controls the measurement has (the run's
`flags` carry code `missing`), an `ok` check names those retaken, the readings have a "Retaken and left out" row, and
the job's log one line per run ("Stepped frequency sweep: 3 points retaken: 2 kHz, 5.02 kHz, 8 kHz"). The words name
`xtalk`'s points with their way ("2.52 kHz L→R"), and a level sweep's set at the output by the output aimed at, in the
drive's unit ("39.8 mV"). A sweep whose every point is left out fails with the first reason. Both lists are empty when
nothing was retaken, and in runs saved before this existed.

A stepped sweep (`tvf`, `tvl`, `fr` stepped, `imd` swept) cancelled with two steps or more measured is saved: the run
is saved with what it measured, `stopped` reading `cancelled before step k of n` (or `cancelled during step k of n`,
where Stop came while step k was being taken: that step is left out, or `cancelled during the noise floor: every step
was measured, the floor is left out`, where Stop came during the generator-off floor pass after the last step: the run
has no floor, since a pair of ranges not read would borrow another output range's floor), and the job still ends `cancelled`
with the run in its `runIds`. Such a run has no verdict, in any job (a measurement, a `/sequence` job, a repeat, a sequence's
step): `verdict` is null in its record, in `GET /results/{m}` while it is on show and in `GET /runs/{id}/results`, so it
never counts as passed. The view setting `dist` (`dB`, `%`; in `tvf`, `tvl` and `imd`) labels the distortion views' axis in percent on a log scale, in the
window and in report plots; the numbers in the results stay in dB. The view
setting `tvl.xAxis` (`As set`, `Generator level`, `Output level`, `Output volts`, `Output watts`) picks what the window
and report plots draw a level sweep against, from the same steps (`dbv`, and per channel `level`, `volts`, `watts`). A `tvl`
set at the output has instead `outAt {"1", "3", "10"}` (the output, in W or V, where THD+N first rises through that
percentage, read between the steps either side, after each mark has been refined by halving between them to 0.1 dB in
extra steps the sweep adds (`outAtRefined`; the run's `refined` counts them); null if it never does, or if the output
fell 3 dB or more between the two steps either side (muting, protection, fold-back: a collapsed output's THD+N is no
distortion), and `outAtWhy`
says why per mark: `over` where THD+N is over the mark from the sweep's first step,
`never` where it never rises through it, null where there is a figure; the summary then says `over 1 % THD+N from the
first step` instead of the largest output), `thdnAtOne` (THD+N at 1 W or 1 V), `maxOut`,
and `worstTopThdn` over every step, or after a THD+N stop over the steps below the one that tripped it less the
refining steps whose THD+N (or THD, where it reads higher, as the stop watches them) is over the stop limit: most of
them are; a refining step under the limit counts, and so does every step of the sweep's own, over the limit or not
(null when no step is left, and a check says so; no window: the verdict's metric says `short of the stop` after such a stop, `every step`
otherwise). Its steps are in level order, the refining steps among them: each played to refine a mark has
`refine: true`, the step that stopped the sweep has `stop: true`, and `stopped` names that step by its row in the
table. A `tvl` set by generator level takes `worstTopThdn` over
the steps from −20 to 0 dBV (`worstTopWindow` says so, or `the whole sweep` when none fall there, and the verdict's
metric names the same); `thdnAt {"0", "-10", "-20", "-40": {dbv, thdn, at}}` is the nearest step's, `at` false where that step isn't within half a dB of the nominal level (the table then says where). Either way a step whose input
overloaded is left out of `worstTopThdn`, `thdnAt`, `outAt`, `thdnAtOne`, `maxOut` and `gainDeparture` (what it reads is
the analyzer's input clipping, not the device; a check says which, and the table keeps it), unless every step
overloaded; and a sweep set at the output that stopped on an overload refines none of its marks. `tvf` has `level`; `tvl` has `freq` (as set) and `freqPlayed` (the tone every step played, the FFT bin nearest `freq`: 17.58 Hz for 20 Hz at 192 kHz on 32768 points; its hum, harmonic-reach and too-few-bins checks are about this tone), and the run's own plan: `stepDb` (the step, dB; null for a Custom list) and `stopAt` (the THD+N stop, % or `Off`), as the run was made whatever the page's settings are now. `spread` (with settling: how far apart, in dB, the
step's readings were, the largest on any input; the last try is kept, or with `settleOn` `Keep the median try` the try
nearest the tries' median)

### Output impedance (`zout`)

two passes of stepped tones (`zout.start` to `zout.stop`, `zout.pts`), the same
generator level (or `drive`, set into the first load: a level in watts is that power into the first load, and the
second takes what that level puts into it, twice the power into half the load) on the same input range: first into the load named on the
Project page (`session.load`), then, after a pause for the person to swap it, into `zout.load2` (0 is no load, allowed
only with `zout.openOk`). Refused before anything plays (`400 zout_setup`) without a device, with the same load twice,
or with no load unless allowed. With the level set at the generator, the output is read once at 1 kHz before the
sweeps; where it passes what the bench's parts allow (the load's rating `session.loadWatts`, a divider's
`path.extMaxV`) the run fails there, saying so. The pause before the second pass says what the second load takes at
the highest level the first pass read, at any of its tones (V² ÷ R2: the sequence card has it at 1 kHz, but a response that
rises away from 1 kHz puts more into the load there; into a smaller second load, or after no load, the level falls by the
output impedance's share at every tone, so it says "at most"; into a larger one it rises, up to R2 ÷ R1 times the
voltage where the output impedance is far above both loads, so it says "at least" and "up to" V² × R2 ÷ R1²) and asks
for one rated for twice the most it takes (4 Ω to 8 Ω at 5 W: up to 20 W, rated for 40 W). What the result rests on
(the loads as given), the rating and how the analyzer's inputs sense the output come before the swap itself. Where the parts list (Saved loads) rates a load of the second one's ohms, the pause says so
and the second pass stops at the level that puts that rating into it: after the first tone that passes it (or before
its first, expected there from the first pass's level at 1 kHz), the run fails (the outputs off, nothing saved) with
"Into the 16 Ω second load the output reached 4.56 V RMS (1.3 W) at 82 Hz, more than the 1.2 W Saved loads rates it
for: stopped. Into a larger load the output's own impedance raises the voltage the first pass set. Fit a load rated
for more, or lower the level." With no rating listed nothing stops it. It says too how far each load's error carries into the figure, each load named, in plain
figures (8 and 4 Ω: about once for the 8 Ω, 2 times for the 4 Ω; 8 and 7.99 Ω: about 800 times each; a share under a
hundredth is "next to nothing"; more where the output impedance is a sizeable part of the loads). From the complex level at each tone, `Z = (V2 − V1) / (V1/R1' − V2/R2')`, where each
load is taken in parallel with the analyzer's input (`inputOhms`: 100 kΩ unbalanced, 200 kΩ balanced) and, where `zout.cin` is typed (pF, 0 unless typed: the analyzer's sheet gives none and cables differ), the input's and cable's capacitance, as an admittance per frequency; a check asks for it where the output impedance reads over 5 kΩ at the top of the band (200 pF reads 38 kΩ 10 % low at 10 kHz, 28 % at 20 kHz). The impedance jig takes `imp.cin` at its node the same way. Results:
`loads [R1, R2]`, `inputOhms`, `nominal` (`zout.nominal`, the damping factor's reference), `level`, `drive`,
`inputRange`, `ends {lo, hi}` (the series' first and last tones in Hz, named as set: 25 and 16 kHz for `ISO`'s two-thirds
of an octave, anchored on 1 kHz; the played tone sits on an FFT bin near it), per channel `zLo` and `zHi` (|Z| at those
two tones: the readings and the window name them for `ends`), `z20`, `z1k`, `z20k` (read at 20 Hz, 1 kHz and 20 kHz,
`null` where no tone lies within 5 % of it), `worst`, `worstAt` (|Z|, Ω), `df1k`, `dfMin` (damping factor in the form `zout.dfForm` chooses, `dfForm` saying which; `dfComplex1k`, `dfComplexMin` from the complex |Z|, `dfScalar1k`, `dfScalarMin`, `zScalar1k` from the two levels alone as Audio Precision derives it),
`seriesR` (Ω) and `seriesLuH` (the best series R + L), `change1k` and `changeMin` (dB: the level change the
reading comes from), `watts2` (the most power into the second load), `level` (the highest output on the first load,
dBV: the check against the load's rating reads it); and `graph {f, L, R}` with per channel `mag`,
`phase`, `r`, `x` (Ω), `df` and `change`. Checks flag a level change under 0.003 dB (the load was probably not swapped)
and a change the wrong way (the loads swapped the other way round). Both passes prove their tones as a stepped sweep's
points do (the first against the gain read at 1 kHz, the second against its own steps, since the swap moves its
level): the second plays only the tones the first kept, and a tone the second leaves out is left out of both
(`retaken`, `missing`; the same for `zout.side` `Input`). No verdict.

### Square & triangle response (`wave`)

`shape`, `freq` (bin-centred: the block holds whole periods), `vpp` (generator, peak to
peak at the device), `drive` (set by `"Output volts"`: `wave.outVpp` at the device's output at the gain a sine probe reads, the
generator set from it: a square's `stepV` comes near it, and its `vpp` takes in overshoot and sag on top; `drive.text`
says so), `averages`, `inputRange`, `overloaded`, `stimulus` (the same readings of the stimulus itself: its own rise time
is the fastest any device can read), and per channel `vpp` (the output period's own peak to peak, overshoot and sag included), `stepV` (a square's step between its flat tops at their middles), `gainDb` (a square's from `stepV` against the stimulus's, a triangle's from `vpp`), then for a square `riseUs`, `fallUs` (10-90 %, of the step between the tops' levels where the edge leaves and meets them, so a drooping top's sag, or the rise of a top still rising at the next edge, is not read as the edge; a top that settles before the next edge is read from its settled level; null where a crossing isn't found near the edge), `lfCornerHz` (from the tilt, as below; on a drooping top the overshoot is read against an exponential fitted to it; several low corners read about their sum), `topRises`,
`overshootPct`, `undershootPct` (against the flat top's own line, or the curve fitted to a sagging or rising top, fitted from where the output has settled, `fitFrom`
as a fraction of the half period, and read over the whole half period, as a share of that edge's own step between the tops' levels where it leaves and meets them), `ringKhz` (null unless at least two extrema over 0.5 % of the step alternate about the top) and `settleUs` (to 1 % of that step; null with
`settleBeyondUs`, the half period, and `settled` false when the output was still outside 1 % at the next edge: tilt
and the corner are then null too), `topRises` (a flat top rising towards the next edge: no corner is read from it; one still rising at the next edge by more than the fit's own miss is judged settled against the exponential fitted to it, as a drooping top is, the fit ending short of the next edge's run-up), `tiltPct` (each
flat top's sag against half the step, the stimulus's own shape taken off; null when the period is too short for a flat
top) and `lfCornerHz` (the tilt t inverted, f / π · t / (1 − 0.1 t): π fL / f ≈ tilt, the sag's curve allowed for; null under 0.2 %), `slewVus` (the fastest slope, V/µs: the slew rate when
it no longer grows with level) with `slewRiseVus` and `slewFallVus`; for a triangle `linearityPct`, `symmetryPct`,
`flatPct`, `slewVus`. A channel is read only where the wave came back on it: its fundamental's bin more than 20 dB
over the median noise bin beside it (from half to one and a half times the fundamental, its own three bins left out;
with under six periods in the block, the eleven bins above it that aren't the wave's odd harmonics), powers averaged over
the blocks; and only where that fundamental is no more than 80 dB under the stimulus's, nor 40 dB under the other
played channel's (an open input beside a live one picks up its crosstalk, clear of the noise: it is leakage, not the
device's output). Otherwise the channel is `{noSignal: true}` with every figure null, its trace isn't
in `graph`, the verdict doesn't grade it (`unsure`, as below: a pass on the other is "PASS on L"), the summary gives "—" and a `bad` check says "IN R reads no square: nothing came back above the noise. Is it
connected?" (or, for leakage, "IN R reads no square of its own: what it reads is 60 dB under IN L's, too little to be
the device's output (IN L's crosstalk, most likely). Is it connected?"). `phaseDeg` and `polarity` (`same`, `inverted` or `unclear`, as Single
reading's: within 45° of 0 or 180) are read from the fundamental's phase against the stimulus's, the analyzer's own
delay taken off; an inverted channel gets an `ok` check saying so, since each channel's period is lined up on its own
rising edge and the graph doesn't show it. A square's odd harmonics make an inversion and a delay of half a period the
same wave, so this assumes the device adds no delay of its own past an eighth of a period (`unclear` from there to three
eighths; a delay near half a period reads `inverted`): the readings' Polarity row, the check and the Peak-to-peak level card say
`inverted` with that hedge ("Inverted, or delayed by about half a cycle, 500 µs"). Every period recorded is averaged into one, from the harmonics of the block, so noise and hum not
locked to the generator drop out. `graph {T, points, stim, stimScale, L, R, edges {rise, fall: {t0Us, dtUs, stim, L, R}}}`: one
period at 4096 points and each edge at full resolution, the stimulus there scaled to the output by the first channel's gain at the flat tops (`stimScale`, by which the period's `stim` is drawn too). The highest frequency
is a twentieth of the rate (a square needs its 9th harmonic). The levels are peak to peak: 2.83 V at most (the 0 dBV
ceiling is a peak). On the loopback the analyzer's own 0.31 Hz corner tilts a 50 Hz square by 1.9 %.

### Impedance (`imp`)

through a jig (`session.dut = "jig"`, its series resistor `session.rs`; unbalanced wiring): a
log sweep on OUT L alone, IN L before the resistor and IN R after it, `Z = rs x V(R) / (V(L) - V(R))`, the analyzer's
input (`imp.rin`, 100 kΩ) taken off. Refused before anything plays without the jig (`400 imp_setup`); with the jig
named, every other tone is refused (`409 jig_connected`). Results: `rs`, `part`, `inputOhms`, `channels.Z {z20, z1k,
phase1k, z20k, min {hz, ohm}, max {hz, ohm}, at1k {r, rFigures, x, lH, cF, xBoundOhm, xWhy?}}`, `graph {f, mag, phase, r, x}`. Not in `/sequence` jobs.
`z20`, `z1k` and `z20k` are read at their frequency, or at the curve's end where it stops up to 5 % short of it, and are
`null` further out: a sweep that doesn't reach 1 kHz has `z1k`, `phase1k` and `at1k` `null` (its summary says "1 kHz
not in it"), never the end's value. `at1k` is the part there as a resistance `r` in series with a reactance `x` (ohms),
given as an inductance `lH` (henries) or a capacitance `cF` (farads) by its sign only where it stands clear of its own
noise: `x` is a quadratic in log frequency fitted to the finest curve's points within a twelfth of an octave either
side (a local curve, not a model of the part, so a resonance near 1 kHz, with points either side of it, reads true). Where the curve's end cuts that
span, as when 1 kHz is read at its end, the points reach a sixth of an octave in from it, and since a quadratic read
so near one end of its points is as far off as the curve departs from one there, `x` is then a cubic over the same
points, its standard error taking in how far the quadratic reads from it and how far the cubic misses the two points
nearest 1 kHz (through a resonance at the curve's start the cubic and the quadratic were both 2.2 Ω off, a tenth of
an ohm apart, and "400 µH" was named for 756 µH; the points themselves lie within their noise of the curve, so how
far the cubic misses them is how far it is off there); the finest curve then reaches as far as the
graph's curve does, so the fit is read among its points, never carried past them (carried 1/64 octave past its last
point it named a tank's 10.8 µF "6.4 µF"). `x` must be more than 4 standard
errors of that fit from zero (a resistor names neither in under 0.1 % of runs). Otherwise `lH` and
`cF` are `null` and `xBoundOhm` is a bound on the reactance, `|x|` plus those 4 standard errors (the gate alone is
no bound: a reactance a few standard errors out falls under it in some runs; the summary: "no reactance measurable
(|X| < …)"); it is `null` where an L or a C is named. Where fewer than 8 points lie in that span (a sweep spanning
less than about a twelfth of an octave near 1 kHz) no fit is made: `lH`, `cF` and `xBoundOhm` are all `null` and
`xWhy` says why, `too few points near 1 kHz` (the summary: "no reactance read (too few points near 1 kHz: a wider
sweep reads it)"); `xWhy` is absent otherwise. `lH` and `cF` carry three significant figures at most,
fewer where the fit's 95 % half-width is wider than ten times the last one's step. `r` is rounded to the step it holds (none finer than a tenth of
its 95 % half-width, from the same local fit of the resistance) and `rFigures` is how many significant figures that
leaves, four at most (the rows and tiles print that many: a capacitor's R is its noise, `-0.0008` ohm, one figure).

### Crosstalk sweep (`xtalk`)

stepped tones (`xtalk.start`, `stop`, `pts`) at one level (`level`, or set at the output),
first on the left output alone, then on the right. Both outputs play in turn, so `path.chan` must be `Both`: with one
channel playing it is refused before anything plays (`400 drive_unmet`, a sequence's step `409 step_unfit`). Set at the
output, each output is probed and its level set alone, as it then plays, both before anything is recorded, so each
driven output gets the level set whatever the two channels' gains: `levels {LR, RL}` gives each direction's generator
level in dBV and `drives {LR, RL}` each one's drive record (null at the generator's level); `level` and `drive` are
L→R's as before (`drive.gainDb` and `probeOutDbv` carry both channels, each read with its own output alone), and a
right output short of the level set is said in a check. Runs saved before this have neither. `xtalk.method` `Sweep` plays one log sweep (`xtalk.len` frames) each
way instead: each input's share of the sweep is read from the 50 ms of its impulse response around the sweep's own, in
bands of a sixth of an octave, and the same gate moved away from the response (16 places across the record, averaged)
reads the floor, which rises 3 dB an octave. A band counts when it stands clear of the floor by the tail of its power over the floor's (two degrees of freedom per independent reading, the floor mean's scatter in) at one noise-made band in 10,000 (9 dB at least) and a neighbouring band stands clear too (crosstalk is smooth across frequency, and noise isn't); a sweep of one band (a span under about a third of an octave) has no neighbour, and its band counts alone at the rate the rule gives two bands together (one in a hundred million). A band that stands clear with no neighbour that does is not counted: it is listed in `lone`, its bound is at least its own reading with the noise's most at that rate added in amplitude ((√reading + √(need × floor))²), and a check says so (the Stepped method reads such a narrow leak tone by tone). The sweep reads only what arrives from 10 ms before the sweep to 40 ms after it (160 ms under 100 Hz): where the driven input's own response peaks outside the part of that gate read in full (10 ms before to 35 ms after the sweep, 155 ms under 100 Hz: the last 5 ms fade it out, and fade a leak shaped unlike the driven response differently, so a capacitive leak read 1.5 dB high at 112 Hz 36 ms late and 8.7 dB at 38 ms) (a device that delays its output by more than about 35 ms: a DSP stage, a converter loop) the bands it misses are not read, a check gives the delay and points to the Stepped method, and the direction's `late` gives that arrival in seconds after the sweep (`null` where the response came inside the gate); the bands under 100 Hz are read through a gate four times as long; `method` in the results says which was used; the sweep's settling fit (an input's slow
recovery taken out before the bands are read) runs at the full rate. A stepped tone is played only on a bin 6 or more from
every mains multiple's own (fractional) bin, up to the 6th multiple of `noise.mains` (a tone's Hann lobe and the hum's, 2 bins each side of
a line that falls between bins, then don't meet): one nearer is moved to the nearest such bin of a long period that lies between its neighbours and
inside From..To (`moved [[from, to]]`, and a check), and left out where there is none (`dropped [from]`, and a check: a larger FFT reads it; an `at…` mark between two tones with one left out between them is null), so
the device's own hum isn't read as leak; the tones stay rising, each on its own bin. A stepped tone whose reading doesn't stand 7 × over
what the listening input holds in that tone's lobe in every other step (the median over them: a hum line's skirt, which can reach past 6 bins),
or over what the mains' own lines (to the 6th multiple, each read from its own lobe, less the noise beside it, in the steps' per-bin
median spectrum) put in that lobe through the Hann window's skirt (this needs no other steps, so a run of three tones or fewer has it too), is
not counted: it is listed in `hum`, its bound is at least its own reading (the leak is no more than it), and a check names it. Where the
listening input hums at the other nominal's multiples (50 Hz with `noise.mains` 60, 60 with 50: the per-bin median of its spectra across the
steps, two or more of the first 6 multiples not within 6 bins of the set mains' standing over the noise beside them at about 1 false line in
1000 runs), a `warn` check says so and asks for the other setting, the tones within 6 bins of those lines are listed in `mainsOther` and given
as bounds at least their own reading, and the result's `mainsOther {LR, RL}` gives `{hz, lines}` for each direction it was found in (null where none). `directions {LR, RL}`, each `{f, db, floor, bound, driven, at1k, at10k,
at20k, worst, counted, boundMax, floorBest, unheard, lone, hum, mainsOther, late}`: the listening input's tone against the driven one's, in dB, read as a harmonic is (lobe power
less the local noise), `null` where it doesn't stand clear of its floor by the detection threshold (the `floor`, in dB against the driven tone; `bound` is the floor with the detection
threshold on it, floor × (1 + need), never under the band's own reading (a `lone` band's): what an uncounted tone is under, and `boundMax` the highest of those).
Tone by tone (Stepped) the threshold `need` is set so that noise alone counts a tone in at most 1 measurement in 1000 (`xtalk.TONE_FALSE`), every
tone of both directions together, from the bins the floor is read from at that tone (the median of 16 each side of the lobe, fewer at the lowest
bins): about 10 dB over the floor at the defaults (9.7 dB with 15 tones each way at 32 bins), up to 12 to 13 dB at the lowest few bins of a short
FFT; a fixed 9 dB let noise through in 0.3 % of default runs and 0.5 to 0.7 % at 6 an octave. The floor is one spectrum's median, which reads
low as often as high, so tone by tone the bound is floor × (1 + need) × the floor's 99.9 % allowance (`exp(3.09 σ)`, σ the log-scatter of the
median: about 4 dB at 32 bins, 5.6 dB at 16): a leak near the threshold stood over the narrower bound in up to 9 % of tones. `dp` gives, per tone,
the decimal places a counted reading is printed to (`null` where uncounted): 0 where it stands under 17 dB over its floor (its own 95 % scatter is
then more than ±1.2 dB, ±2 dB at 10 dB over), else 1 (always 1 by sweep); `worst`, `atLo`, `atHi` and the `at…` marks carry it too (a mark the
coarser of its two tones'). The window, readings and report print every bound in whole dB, rounded outward; every figure is saved in full in the CSV.
The driven input must hold the tone (or the sweep's response) clear of its own floor by the same gate: a tone or band where it doesn't (a channel that
gives nothing, a response past the sweep's gate) is listed in `unheard` and has no `db`, `floor` or `bound` (`null`), nor a mark beside it (`at…`
`null`); nothing is said there, and a check names the input (`bad` where nothing in the direction was heard, or by sweep nothing from 100 Hz up: the
summary then says `not read`, the direction's `worst` and `boundMax` are `null` (its `f`, `db` and `bound` keep what was read under 100 Hz), and the channel is not judged; `warn` where only some tones were missed); `at…` are read
between the tones either side (log frequency) as `{hz, db, floor}` (`floor` there is the bound, with `bound: true`, where either tone is uncounted: the larger of the uncounted tone's bound and the other tone's reading, with `mixed: true` where the other tone counted, so the bound may be a reading over the noise, and `hum: true` where an uncounted tone beside it is a bound because the listening input's hum was in its reading (`hum`, `mainsOther`), which the words beside it name; `null` beyond the
tones played: `ISO`'s two-thirds of an octave stop at 16 kHz), and, tone by tone, `atLo` and `atHi` the same at the series' first and
last tones, which the result's `ends {lo, hi}` names as set (the readings' and the window's top end is `atHi`, named for it; a sweep has
neither); `worst {hz, db, bound}` is the worse of the worst
counted reading and the highest uncounted bound (`bound` says which; with nothing counted it is `null`, below the noise, unless a band stood clear
alone, when it is that highest bound). Tone by tone, the worst counted reading is not given as a figure where it is only the largest of
readings that each scatter: the leak plus the largest noise excursion (a flat leak read 1.5 dB high at 12 dB over its floor, 1.2 dB at 15,
0.6 dB at 20, at the tone where the noise added). That is where it stands under 17 dB over its floor (`dp` 0), and above that where it
doesn't stand clear of the rest (its lower 99.9 % edge, every counted tone's noise at its 99.9 % point for that many tones taken off in
amplitude, isn't over every other reading's upper edge) and its own 95 % scatter is 0.05 dB or more (under about 47 dB over its floor). `worst`
is then `{hz, db, bound: true, noneClear: true, nearFloor, spread, reading, counted}`: `db` the highest of the counted readings' upper 99.9 %
edges (the lobe's noise at its 99.9 % point, `_need` for one test, added in amplitude: the truth stood at or under it in every one of 400
directions at each of 12, 15, 20, 30 and 40 dB over), whole dB rounded up, `nearFloor` true where the worst reading is under 17 dB over its floor, `spread` that
reading's 95 % scatter (dB, rounded up to 0.1), `reading` the reading itself, `counted` the readings counted; the summary and readings say
"< -130 dB (near the floor: the largest of 15 readings, each within about ±2 dB)", or further over "< -116 dB (no one tone stands clear: the
largest of 15 readings, each within about ±0.4 dB)", the readings' "worst at" row "near the floor, no one tone" or "no one tone stands
clear", and `channels` gives the bound (`worstIsBound` true). It is still the worse of that and the highest uncounted bound. Each direction's
`worstAtLeast` is the least the worst can be: tone by tone the highest counted reading's lower 99.9 % edge (as above), by sweep the highest
counted band's reading; `null` with nothing counted. Per channel `worst` (L: L→R, R: R→L; `worstIsBound`, `worstAtLeast`) for the verdict
against `limits.xtalk`, and `under` (the highest bound) where nothing counted; both `null` for a direction not read, which the verdict leaves
out. A figure is graded as it reads; a bound (`worstIsBound`, or `under`) passes where it is within the limit, fails where `worstAtLeast`
is already over it (the verdict's value is then `worstAtLeast`, with `lowerBound` true for that channel, as for IMD below), and otherwise that
channel is not judged: the verdict's `unsure {L, R}` gives the words and, with limits on, a warn check says so (a bound graded as a figure
failed a flat leak 5 dB under the limit in 40 runs of 40). A bound passed has `upperBound` true for that channel: the report's grade line prints it
with "<" in whole dB rounded up, and the margin "by at least". A pass with a channel not judged covers the graded channel alone: the tile's chip,
the run's card, the graph's header, the navigator, the readings command and the report's grade line say "PASS on R" (the series cell, the report's run
lines and its runs-together page "PASS on R, L not judged"), with the words of `unsure`; the readings command prints the bound with "<" too,
and the words for the channel not judged on a line of their own. With both channels not judged there is no verdict, and the results' `ungraded`
gives the words (see `GET /results/{m}`); the series table's figure is
then every channel's reading, the not-graded one's too ("< -124 dB", never the graded channel's "< -131 dB" alone); a figure that is `worstAtLeast`
reads "at least -126.9 dB", never "<" (likewise for IMD). The check that the channels are separated better than the analyzer can read is given only where every tone of
both directions was heard and nothing counted or stood clear alone. Tone by tone with the level set at the device's output, each tone proves itself on
the input that is driven (see the stepped sweeps); at the generator's level nothing is expected of a tone's level until one is heard, and the driven input's test
above is what keeps noise from reading as a figure. The live points as the run goes are drawn only where the driven input holds the tone. `retaken` and `missing`
are the two directions' together (`retakenDriven`, and each missing entry's `driven`, say which output played), and a
tone left out one way is missing from that direction's `f` alone. `overloaded`: an input clipped, in either direction's
sweep or any tone (a `bad` check says so).

### Maximum output (`maxout`)

a search for the output where `maxout.metric` (`THD+N` or `THD`) reaches
`maxout.target` percent: the generator rises from `startLevel` in 3 dB steps until it is passed (never above `top`, nor above the project's
ceiling, which `top` equals by default, nor above what the outputs can give through a pinned output range or an
attenuator after them), then halves the gap to 0.1 dB. `mode` `One frequency` (`freq`), `Across frequency` (`start`, `stop`,
`pts`: the search at each, its power bandwidth) or `Burst` (the steady search, then again with a burst after CEA-2006:
the tone 20 dB down with one burst of 20 cycles at full level in the middle of each acquisition, faded in from silence,
read from 16 whole cycles inside the burst, found where it came back in each recording, so a device's own delay doesn't
misplace it; the standards repeat 20 cycles in every 500). In `Burst` both searches play the burst's frequency, the nearest
to `freq` with a whole number of frames a cycle, 8 at least (`freq` in the results is it; `askedHz` the one asked); one
that moves `freq` more than 5 % (9 kHz at 48 kHz) fails before anything plays, naming the nearest it can play. Results:
`mode`, `metric`, `target`, `targetDb`, `holdS` (`maxout.hold`: how long each level played before it was read; `shortTerm` true at 0, about a block), `freq`, `loadOhms`, `steps` (every level tried, as a stepped sweep's, each with
`grp`, its frequency's index), `points` (`[{f, played, L, R}]`, one per frequency: as asked for, and as played, bin-centred) and `channels`, each point and channel
`{reached, bound, dbv, volts, watts, genDbv, gain}`: the output at the target (log-interpolated between the levels either
side, never under an output already read under the target), the generator level that gave it (the sensitivity) and the
gain there. `bound` says what the figure is: `eq` the maximum (`reached` true), `le` at most it (compression, THD
floor), `ge` more than it (a limit, the input range or a collapsing output stopped the search, THD's floor hid the
target, THD read over the target near its floor), `none` no figure (over the target at every level tried, no signal, THD's floor hid the target with no level
read clear under it). A level whose input overloaded is the analyzer's clipping, not the
device's, and never a side of the crossing; a level whose output fell 3 dB or more under the highest read under the
target at a lower level (muting, protection, fold-back) is no crossing either, nor are the levels above it. With
`reached` false the same at the highest level tried (the last clean one), `at` (the metric there, dB) and `why`, as the
search recorded it when it stopped (the run's `stops`, by frequency, per channel; a run saved before that has it guessed
from the levels, at the top what the settings now say set it where they still give the run's top, else `the top of
the search`): what set the top, `the At most you set`, `the project's ceiling` or `what the outputs can give`, with
`whyMore` giving it in full for the check (`the At most you set, -20.0 dBV`; `what the outputs can give, -16.5 dBV at
the device (the attenuator after them)`, naming a pinned output range or the attenuator that set it; with the At most
and the ceiling within 0.05 dB of each other, as at the defaults, `the project's ceiling, 0.0 dBV, with the At most you
set at 0.0 dBV too: raise both to go further`); `the inputs' limit`, `the load's
rating` (`session.loadWatts` into the load), `the divider's limit` (`path.extMaxV`); `the input range` (the analyzer's
input overloaded at the next level: a check gives the last clean output and asks for a higher range); with both channels played, a channel whose search such a limit or the input range stopped while the other stood 1 dB or more higher (at the device, or at the analyzer's input for the input range) reads `IN L reached its limit first` (or `IN R`), `otherFirst` naming that channel and `whyMore` the rest: its figure is a lower bound on its own maximum, the limit having been the other channel's; `stopped where IN L's gain fell` (or `IN R`: a run saved from before each channel's search went on alone, with one compression figure a step and no stops recorded, whose search stopped where the other channel's gain fell 1 dB and this one's did not, at this channel's highest level played; a run saved with each channel's own figure but no stops gives the reason guessed from the levels, as its search went on alone), with `whyMore` naming the level and the fall: its figure is a lower bound, `bound` `ge`; `the output
collapsed`, with `collapse {genDbv, fromDbv, toDbv}` (the level it fell at, from and to what output) and a check; `not
reached as read now`, with `whyMore` `not at the levels tried, read with the band, weighting and window set now; the
search ran with …` (the search crossed the target as it read the levels, the run's `read_as` naming its band, weighting
and window, and the run read again with others doesn't); `held where IN L's search stopped` (its stop `held`), with
`whyMore` naming the level: the other channel's search had stopped on its THD floor (`floorStop` below) and this one's,
both outputs playing, went no higher, so its figures are the last level's read under the target, `bound` `ge`; `over the target at every level
tried` (the summary then gives no figure), `compression`, with `compressedDb`: the search also stops at the first
level where a channel's gain has fallen 1 dB under its largest value at a lower level at that frequency (the device compressing or clipping where the metric can't
see it), and the figures are then that level's, an upper bound (also where THD's floor hid the target lower down:
then with `floorDb` and `floorGenDbv` as below, and the check says whether THD passed the target there isn't known). Each channel by its own fall: the steps carry
`compressed` `{L?, R?}`, the fall in dB of each channel that fell 1 dB or more there (a run saved before this had one
figure a step, the larger fall: read again, each channel's own fall is worked out from its own saved gains, in the order the
levels were played, and only where neither channel's shows it is the figure read for both); or `THD floor` (metric THD), with `floorDb` and
`floorGenDbv`: at the highest level read under the target THD was under its floor (no harmonic clear of the noise, or
none further over it than the floor itself) and that floor lay over the target, so where THD passed the target isn't
known; the figures are those of the lowest level past the last one read clear under the target whose THD stays over
the target with ten times its own floor's power taken off (the noise in the harmonics' bins only adds to THD), an upper
bound, and a check says so; or `THD's floor hid the target`, with `floorDb` and `floorGenDbv`, the same where no level
read over the target stands that clear of its floor (whatever the stop: the inputs' limit at a level under a floor
over the target is no lower bound): the figures are the last level's read clear under the target, `bound` `ge`, or
null with `bound` `none` where none was, and a check says so, with how far the search played past that level; `floorStop`
true where the search stopped climbing there (its stop `thd floor`: THD its floor alone, that floor over the target, at
a level past the one the floor would have fallen under the target by, from the first level it lay over it, and one 3 dB
step more, or risen back over the target above a level read clear under it; both outputs play in each channel's own
search, so the other channel's search goes no higher than that level, and the run's `floor_stops`, by frequency,
`{L?: dBV, R?: dBV}`, records where each channel's search stopped so; a run saved before that, two channels played, has no
`floorStop`, as the other channel's search may have played higher); `heldPast` `{channel, genDbv}` where, both channels
played, the other channel (`channel`) had reached the target at `genDbv` and this channel's own search went no further
than one 3 dB step past that level, its THD its floor alone there and that floor over the target (its stop `held`; the
run's `held_past`, by frequency, `{L?: [channel, dBV]}`), and the check says so: a channel with a harmonic clear of its
floor there climbs on to its own crossing (a run so held, read again with another band, weighting or window where it
isn't under its floor, reads `held past where IN R crossed` (or `IN L`), with `whyMore` naming the level); or `THD near its floor` (metric THD),
with `nearDb`, `nearGenDbv` and `floorDb`: the level read over the target just above the last one read under it had a
THD floor over the target or less than 10 dB under it, and its THD doesn't stay over the target with ten times that
floor's power taken off (noise in the harmonics' bins put a THD 4 dB under the target 1.5 dB over it), so where THD
passed the target isn't known: the figures are the last level's read under the target, `bound` `ge`, and a check says
so; or `no signal`, with
every figure null: the channel read THD+N at or over 0 dB (its fundamental under its own noise) at every level tried
while another channel read a tone, so it is left out of the search (neither steering it nor its compression check) and
a check asks whether it is connected and working; `noSignal` lists such channels with the frequencies (as asked for)
where they had none, `{R: [1000]}`, and the burst's channel reads the same where the burst found no signal on it. A
channel that had a signal at a lower level and loses it higher is not that: it reads over the target there. The metric sees only harmonics within its reach (THD+N's
band top; 0.45 × the rate for THD): a frequency whose second harmonic lies beyond it is refused (One frequency, Burst) or
left out (Across frequency, listed in a check, and in the results' `skipped`); one whose third harmonic does is run with a
check (`blind_odd`), since symmetrical clipping can't be seen there; `reach_hz` says the reach. The FFT grows with the frequency (as the stepped sweeps' adaptive size) so the tone sits clear of DC, for THD and THD+N alike; where THD still can't be resolved (the tone too few bins up for its harmonics to be told apart: `harmonicsUnread`) the step is judged by THD+N, the frequencies listed in `judgedByThdn` and a check; a step where no harmonic stands clear of the noise is not that case: THD is under its floor there, which counts as under the target (the steps' `thd` is then null and `thdFloor` the floor); and where neither reads anything the job fails, saying why, rather than search blind. With both channels played, once the worse one has crossed the target the search goes on for the other, judged by it alone, so both resolve. Across frequency adds per channel `bandwidth {lo, hi: {hz,
beyond, over?, unknown?, atMost?}}` (where maximum output is 3 dB under its value at the reference frequency `refHz`, the point nearest 1 kHz, which the list always holds; read outward from it on the frequencies played: `over` places the edge between a frequency over the target at every level and its neighbour, `unknown` ends the walk where a limit stopped the search (a point `bound` "ge") or at a point only at most a figure (`bound` "le": the gain's fall or THD's floor stopped its search) that is less than 3 dB under the reference, since its true maximum may lie either side of the 3 dB; such a point 3 dB or more under settles the edge, which then lies no further out than given (`atMost`: the low edge at or above `hz`, the high at or below it); only a maximum found (`bound` "eq") is a reference; `{lo: null, hi: null, underAtRef, refDbv, atRefDbv}` when the output at the reference frequency is already 3 dB under the reference) and `reachedAt` (the frequencies where a maximum was found, `bound` "eq"); Burst adds `burst {hz, cyclesOn,
cyclesPeriod, downDb, cyclesBefore, steps, waveform {dt, t0, L, R}}` (`cyclesPeriod` the standards' 500; `cyclesBefore`
the cycles 20 dB down that played before the burst in each acquisition; `hz` the frequency both searches played;
`deviceDelayMs` how much later than the analyzer's own delay the burst came back, the device's own, null where no burst
was found; a burst with no 20 dB step to be found in it is not read, and counts as over the target in the search) and per channel `burst {reached, dbv, volts, watts, genDbv, gain,
headroomDb}`, `headroomDb` being the burst's output over the steady one's, with the steady point's `why`, `bound` and
the rest. The burst's THD is its harmonics' bins as they are, noise and all; its floor is that noise (for each harmonic
the median of the bins between it and its neighbours, summed), and where the floor lies over the target and the THD read,
that noise taken off, is no more than the floor, the burst is under its floor as the steady search's step is (a bound,
under the target as the search goes, and the channel blind there), so the burst search keeps the steady search's holds:
it stops climbing on a floor alone (`thd floor`), the other channel's search goes no higher than that stop (`held`),
and a channel on its floor alone goes no further than one 3 dB step past where the other crossed (`held`, with
`heldPast`); the run's `burst_stops`, `burst_floor_stops` (`{L?: dBV}`) and `burst_held_past` (`{L?: [channel, dBV]}`)
record them (a run saved before has none: its burst was judged by THD as read). No verdict.

With `maxout.confirm` "On", the level found at each frequency is played again, held (`maxout.hold`, 5 s at least),
and read: `confirms` lists `{f, level, holdS, dropDb {L, R}, metricAgain {L, R}}` (the fall in the fundamental, dB, and
the metric held, dB). The check says "Confirmed" only where the fundamental fell less than 0.5 dB and the metric held
stands within 1 dB of the target; a held metric further over (3.1 % against the 1 % found) warns that the held maximum
is lower than the short-term figure, since a clipped tone's fundamental moves far less than its clip level (a supply
sagging 1 dB moves it about 0.2 dB); a fall of 0.5 dB or more warns too. `metricAgain` is read as the run was taken,
with the band, weighting and window the search ran with, and is not read again: where the run is read now with others,
the check names the ones it was read with ("as the search ran").

With a rated output given (`session.rated`, `session.ratedUnit`: watts or milliwatts into the load the Project page
names, never one a sequence's step connected with none named, or volts), each channel also has
`againstRatedDb` (how far the maximum output is over it; only where the maximum was reached, `reached` true), across frequency `ratedBandwidth {lo, hi}` (the power
bandwidth: where the maximum output falls to half the rated power, 3 dB under the rated output's voltage; its edges as `bandwidth`'s), and the burst `headroomRatedDb` (dynamic headroom
against rated, as the standards set it). All three are against the rating's own voltage, into the load the Project page
named with it (`session.ratedLoad`), whatever load a sequence's step has connected: with a rating of 50 W into 8 Ω, a
maximum of 60 W into a 4 Ω step (15.5 V) reads −2.2 dB against the rating's 20 V. The result carries `ratedVolts`
(the rating's voltage), `ratedVoltsText` ("20 V"), `ratedLoad` (the load a rating in watts or milliwatts is into; null
for one in volts) and `ratedByVolts` (true where that load isn't the one connected, `loadOhms`): then the summary, the
readings and the tiles name the voltage ("−2.2 dB against the rated 20 V (50 W into 8 Ω)", "re rated output's
voltage (20 V)", "Maximum output re rated 20 V", "Power bandwidth (3 dB under the rated output's voltage, 20 V)"), since by power the comparison would
differ (60 W is +0.8 dB on 50 W) and the power bandwidth's edge is not half the rated power there.

### CMRR (`cmrr`)

two passes of stepped tones (`cmrr.start`, `stop`, `pts`, `level`), with a wait
between them, as Output impedance has: after the first (the hookup as confirmed: differential) the job is `waiting`
with `prompt.text` asking for both legs of the device's input to be tied together and fed from one generator leg;
`POST /api/v1/jobs/{id}/continue {prompt, by}` when the person at the bench has done it. Results: `level`, `cmDriveDb` (the
common-mode pass's drive against the first's: −6.02 with balanced outputs, where one leg carries half), `graph {f, L, R:
{cmrr, floor, gainDiff, gainCm, dp}}` (per tone: the rejection in dB, null where the common-mode tone doesn't stand clear of its floor by Crosstalk's
tone-by-tone threshold, set for every tone, channel and common-mode pass of the run together (1 + 2 with IEC's imbalance) at 1 noise-made tone in
1000 measurements; `floor`, the most the noise lets that step read, the detection threshold and the floor's scatter allowance included (as
Crosstalk's bounds): the rejection is more than it; the gain across the legs and on both together; `dp` the decimal places a counted rejection is
printed to, 0 under 17 dB clear of the floor, as Crosstalk's)
and per channel `worst {db, hz, bound, dp}` (the lowest rejection: the lower of the lowest counted and the lowest uncounted bound, `bound` saying
which; null with no tone at all; where the lowest counted rejection stands under 17 dB clear of its floor, it is `{db, hz, bound: true,
nearFloor: true, reading, counted}`: `db` the reading's lower 99.9 % edge (the common-mode tone with the lobe's noise at its 99.9 % point,
`xtalk._need` for one test, added in amplitude), whole dB rounded down, `reading` the rejection read, `counted` how many came through; the
summary and readings say "more than 104 dB (near the floor: the lowest of 12 readings, each within about ±2 dB)" and name no tone;
further over the floor, Crosstalk's rule: where the lowest reading doesn't stand clear of the rest (its upper 99.9 % edge, every counted tone
at once, under every other reading's lower edge), unless its own 95 % scatter is under 0.05 dB, it is `{db, hz, bound: true, noneClear: true,
spread, reading, counted}`: `db` the lowest of the counted readings' lower 99.9 % edges, whole dB rounded down, `spread` the lowest reading's
own 95 % scatter (dB, one decimal, rounded up); the summary, readings and tile say "more than 99 dB (no one tone stands clear: the lowest
of 15 readings, each within about ±0.3 dB)" and name no tone), `counted`, `floorWorst` (the lowest uncounted bound), and `at50`, `at60`, `at1k`, `at10k`, `at20k` (`{hz, db,
floor, tones}`: read between the two tones either side in log frequency, `tones` naming them, or a bound where either is under the floor: the smaller of the uncounted tone's bound and the other tone's reading, `mixed` true where the other tone came through, so the bound may be a reading over the noise, `hum` true where an uncounted tone beside it is a bound because the hum was in its reading (listed in `graph.L.hum` or `mainsOther`): the words beside it then say "(a bound: the hum at a tone beside it)"; a run stored before marks carried `hum` is read from those lists, in the window and in the report, CSV and comparison alike). Tones are kept 6 bins or more from every mains multiple as Crosstalk's are: moved to the nearest clear bin between their neighbours (`moved`, and a check), or left out where there is none (`dropped`, and a check; a mark between two tones with one left out between them is null). A common-mode tone whose reading doesn't stand the threshold over what the input holds in its lobe in every other step of that pass, or over what the mains' own lines put in its lobe through the window's skirt (as Crosstalk's: hum beside it), is not counted: its `floor` is at most the rejection it read (more than that), the tone is listed in `graph.L.hum` / `graph.R.hum`, and a check names it. Where a common-mode pass's input hums at the other nominal's multiples (as Crosstalk tells it), a `warn` check says so, the tones beside those lines are given as such bounds (`graph.L.mainsOther`), the result's `mainsOther {L, R}` gives `{hz, lines}` (null where none), and a lowest figure that is such a bound says "(a bound: the hum there)".
The first pass's tones prove themselves as a stepped sweep's do (`retaken`, `missing`); the passes after it read what
the input rejects, which may lie under the noise by design, so they prove nothing and play only the tones the first
pass kept. It runs on its own, not in a `/sequence` job, and the hookup is withdrawn afterwards. No verdict.

### Repeat

`POST /api/v1/repeat {measurement}` starts a job of kind `repeat` that runs the measurement again and again;
each pass replaces what `GET /api/v1/results/{measurement}` returns (with `runId` null while it repeats) and raises the
job's `cycle`; settings changed between passes apply to the next. `POST /api/v1/jobs/{id}/cancel` ends it with state
`done`, and the last pass is saved as a run (its record carries `repeat`, the number of passes). A repeat that ends
`failed` or `cancelled` (a later pass failing, the hookup changed or withdrawn) saves its last full pass the same way:
the job keeps its state and error, and `runIds` holds the run. If no pass is saved, the run on show before the repeat is
put back on show. Not for `thd` and
`noise` (they have live mode), `zout` and `cmrr` (they wait for the bench) or `trend`, `pop` and `wf` (they run for a set
time).

### Reading a run's recording, off the window's path

Whatever needs a saved run's recording is read in a thread of its own with the program's lock released, so the window,
its other pages, Stop and every other request answer meanwhile: an analysis again under today's settings ("Analyse
again now", or an analysis setting, a correction or weighting curve, the mains frequency or a setup changed while the
page shows its run recalculated), a DAC tone's spectrum drawn from its raw capture, a spectrum's columns for today's
frequency axis, a zoomed stretch (`GET /results/{m}/spectrum`) and a run laid over the graph analysed as the page is set
(`GET /runs/{id}/results`). Each such read has an identity (what it fills, the project, the run, what it is for and the
settings it is read with): the same read asked again joins the one at work. One read is at work for a page (or an
overlay) at a time; a newer one waits for it and takes the place of any still waiting, which ends at once, and the
result of the one at work is then dropped: changes made quickly never pile up and an older result never lands over a
newer one. A unit or another setting that is only drawn moves nothing of a read. Opening another run, "Show as
measured", a run sent to the Trash, another project and quitting drop the reads they make unwanted: nothing of them is
shown, listed or kept. While a measurement captures (a job running: a measurement, a `/sequence` job, a Repeat, a sequence,
the characterisation), a read waits before it starts, its `state` `held`, and the window says it waits for the
measurement to finish: the capture and its timing come first. A live view is not such a capture: reads start beside
it, so a saved run opens while live listening runs, as in 0.17.1. The state's `reading` lists the reads at work,
waiting behind another, or held (an analysis's `keys`: the settings it applies); when one brings its page something,
the page's stamp moves. What an overlay's or a zoom's read brought is kept a while (the newest 16): asked again, it is
answered from there.

What a script written for 0.17.1 meets, and what to do:

- **The second "Recalculate" joins the first** (0.17.1: 409 `busy`): both answer the same analysis. Nothing to do.
- **`GET /results/{m}` waits while the run on show is recalculated**, "Recalculate" included (0.17.1 answered
  at once, as measured, during "Analyse again now"; after a changed setting, `PATCH /settings` itself waited). A script
  that changes a setting and then asks for the results gets the new analysis, as before. It waits at most
  `READ_WAIT_S` (600 s), then answers 503 `still_reading` (never the answer from before the wait): ask again.
  `?wait=0` (the window's) answers at once with what is to hand: the last analysis or the run as measured, `reading`
  saying what is read; a DAC run's `display` left out till its spectrum is in; Level & distortion's stored columns on
  their own axis (`drawnAgain` false) till today's are in. `GET /results/{m}/readings` takes `?wait=0` too.
- **The stamp moves twice**: when the run on show is to be recalculated, and when the analysis is in. A script that
  follows the stamps fetches twice; the first answer waits for the second unless `?wait=0`.
- **A failed analysis again is in the results, not in the state's `error`**: `readFailed` (why) and `readFailedKeys`
  (the settings it could not apply); the earlier analysis, or the run as measured, stays on show and is said so.
  `POST /results/{m}/analysis` that could not read the recording answers 409 `no_recording`, whatever earlier analysis
  is still shown.
- **A zoom can answer 409 `superseded`** where another zoom of the same page was asked before it was read: ask again
  if it is still wanted. One request at a time is never superseded. A zoom asked while another project is opened
  answers 409 `project_changed`.
- `POST /api/v1/results/{m}/analysis {wait: false}` and `POST /api/v1/runs/{id}/open {wait: false}` answer at once, as
  `GET /results/{m}?wait=0`; left out, as before.
- `GET /api/v1/runs/{id}/results` (an overlay) answers once the run is analysed, graded with the limits taken with
  the settings it was analysed under: one set, never a mix. If a newer request for the same run, made after a change
  of settings or limits, takes its place while it waits, it answers with that request's analysis and grade; a change
  with no newer request leaves it the analysis and the grade it was asked under. Its `extGainShown` is the external
  gain its figures are drawn with (its own as measured).
- **`?wait=0`, the window's form**, on `GET /runs/{id}/results`, `GET /results/{m}/spectrum` and `GET /compare/{m}`:
  a read the request needs that has not ended answers at once, 409 `still_reading` (or `held_for_measurement` while a
  measurement captures), and the read goes on; ask again once the state's `reading` no longer lists it, and the answer
  comes from what it kept; a read that failed answers that asking with why it failed (once: asked after that, the
  recording is read again). Without it, the request waits as before. The window asks so, so its requests never hold
  the browser's connections while recordings are read, and Stop and the state always get through.
- **Every wait has one limit**: a request that waits for a read waits `READ_WAIT_S` (600 s) in all, whatever newer
  reads take its place meanwhile, then 503 `still_reading`. `app/client.py` gives up after its own `timeout` (30 s by
  default): a script on a long DAC run (an analysis again of a 28 MB Level & distortion run takes about 14 s, of a
  frequency sweep about 23 s) gives the client a longer one, `Client(timeout=...)`, or asks without waiting
  (`?wait=0`, `wait: false`) and asks again when the state's `reading` empties.
- **DUT gain (input-referred), one truth**: `extGainShown` is the DUT gain the run on show's figures are drawn and said
  with everywhere (cards, the spectrum, Bands, the headline, `/readings`, a picture): its own shown as measured, 0 dB
  where it saved none (made before the setting: nothing was taken off its levels), today's recalculated.
  `measuredWith {extGain}` is what the run saved (`null`: none). Level & distortion's Level card is less that gain (in
  0.17.1 the card was at the analyzer's inputs while the spectrum took today's gain off).
- `POST /api/v1/export/png` waits as `GET /results` does while the run on show is read.
- `POST /api/v1/selftest/reads {hold}` (the client's `selftest_hold_reads`): the self-test's hook (refused, 409
  `not_a_self_test`, unless the app runs its self-test): while held (60 s at most, let go at the self-test's end), a
  read's result waits before it is shown.

The command-line client (`app/client.py`) sends what it sent; the answers differ only as listed above.

### A spectrum at full resolution

the results' `graph.spectrum` holds the whole band as a fixed number of log-spaced
columns (each the largest and smallest bin under it). `GET /api/v1/results/{measurement}/spectrum?fmin=&fmax=` returns
the same structure for just that stretch (`thd`, `noise`, `gen`, `imd` at one level; `?run=` for a run other than the
one on show), so a narrow range comes back bin by bin; `binHz` says how far apart the bins are. The window fetches it
when a spectrum is zoomed.

### Notes on a graph

`PUT /api/v1/runs/{runId}/annotations {annotations: [{view, x, y, text}, ...]}` (at most 40; `view`
is the label of the view the note belongs to, `x` and `y` are in that view's own units). With `x2` and `y2` as well the
note is a box from (`x`, `y`) to (`x2`, `y2`). The window numbers a view's notes in order, lists them under the graph,
and lets a note be dragged; pictures and reports draw them with the same numbers. A view that picks its unit by the
signal's size picks it from the run's data alone, the same in the window, the PNG and the report: a waveform, residual
or hum in V from a peak of 0.5 V, mV from 0.5 mV, else µV; a square wave's time in ms when the period (or the edge's
span) is 5000 µs or more, else µs; an envelope in seconds past 2000 ms; a transfer curve in ppm of the peak below
0.05 %; readings over time in minutes past 300 s. So a note or a `zoom` made in one lands at the same place in the others.

### A generator reference (dBrG)

`path.genRef` holds a generator level in dBV that the window can show levels against
(`path.genUnit` `dBrG`: levels relative to the dBrG reference; both are view settings). `POST /api/v1/generator-reference` sets it:
`{dbv}`, or `{runId?, measurement?}` to take the generator level a run used (its own level, or the one its probe found
when the level was set at the output: `drive.generatorDbv`), by default the Level & distortion run on show. The API
itself always takes and returns levels in dBV.

### Several loads, and asking first

a [sequence](#test-sequences) can include both load changes and prompts. A step with `load` stops for that load
to be connected (`prompt {step: "load", load}`), one whose `path` needs another hookup stops for the wiring to be
changed (`step: "wiring"`), and one with `ask` or `note` puts a question (`step: "prompt"`), each
until `POST /api/v1/jobs/{id}/continue`. A sequence run once for each format of a list with both PCM and DSD entries
(`everyFormat`) is taken when some of its DAC steps play on the DAC hookup confirmed; before the first step in the
other format family it stops, nothing of that family played, with `prompt {step: "hookup", dac: true, checks}`
(`checks`: that family's DAC hookup checks), and Continue confirms that family's DAC hookup once the step's settings
are set. A sequence whose DAC steps are all in the other family is still refused, 409 `dac_hookup_not_confirmed`; every run is saved with the load it was made into. A job that waited
withdraws the hookup when it ends.

### Overlays and exported pictures

`PUT /api/v1/overlays/{measurement} {runIds}` lays up to four earlier runs on the
window's graph, on every page and in every view that draws lines; each has its own colour and dash pattern, its right
channel the fainter line. The window draws each in the units of the run on show, converting where a view picks its
unit run by run (V, mV or µV; seconds or minutes; % or ppm); one it can't draw there (another quantity across or up, or
no lines in that view, or a run that saved no results) keeps its legend entry, which says "nothing to draw in this view"
and why. While an overlay is fetched (again, after a change) its legend says so ("reading its recording" where it is
recalculated) and it is not drawn with the analysis it had before. An earlier DAC sweep is laid on a DAC sweep where
both runs have the view on show. `POST /api/v1/export/png` takes `overlays` (run ids, or `true` for the ones on the window's
graph), `zoom {x0, x1, y0, y1}` in the axes' own units, `title` and `stamp` (`true`: the date, the run ids drawn and the
project along the bottom; or your own text), besides `width` and `height` in pixels; the window's PNG button sends its
overlays, its zoom and a stamp.

In a PNG and in a report's runs-together page, each overlay is drawn in the main run's units and against its x
quantity: a run whose hum was drawn in mV laid on one drawn in µV is converted to µV, minutes to seconds, % of the peak
to ppm, and a level sweep is drawn against what the main one is drawn against (its watts or volts at the output, or
dBV). A run that can't be drawn that way (a run of another kind: one IMD level under a sweep, Maximum output's search
under its sweep across frequency; a level sweep with no load on a watts axis; a view with no lines, such as the pop's
whole recording, the bands or the spectrogram) is left out: the PNG's legend and stamp don't name it, a line along its
bottom says `not laid on: <run>, <why>` (runs left out for one reason named together, `r0001 and r0002, <why>`), and
the answer carries `overlays {drawn: [runId], leftOut: [{id, why}]}`. The scales stay the main run's (with a `zoom`,
the zoomed ones, and a run is judged against the span of the zoom and the main run's own scales together, so a zoom in
cuts an overlay no more than it cuts the main run and a zoom out can hold one the main run's scales cut): a run whose
line doesn't cross the scales drawn at all (`none of it falls within this graph's scales`; its line between two points
counts, as a stepped sweep's does zoomed between two steps, just as the main run's is drawn there), or under half of
which (where it falls across the span judged) lies within that span, is left out the same way (`only 0.5 % of it falls
within this graph's scales`, the share within the scales drawn, or `only its line between two points crosses this
graph's scales` where no point does); one that runs off the span judged is drawn, cut at the edges, named along
the bottom with `cut at this graph's edges, <share> of it outside` (the share outside the scales drawn), and listed in `overlays.cut: [{id, why}]` as well
as in `drawn` (`cut` is there only when one is). The bottom lines wrap to the room right of the Timbrescope mark. The
report says `Laid on it:` only of the runs drawn (each cut at the edges followed by `(cut at this graph's edges, …)`),
and `Not laid on it: <run> (<why>)` of the others.

### The scope, X–Y and a second pane

(Level & distortion and the generator's page): `graph.waveform {ms, dt, preMs, trig
{kind, found, level, ch}, trigger, L, R, rL, rR}` follows the analysis settings `scopeMs` (`Auto`, or the span in
ms), `trig` (`Tone`: the fundamental's rising zero crossing; `Rising`, `Falling`: where `trigCh` crosses `trigV` volts,
a tenth of the span, `preMs`, shown before it; `Free`: the start of the block) and holds at most 1200 points per
channel. A span of 2000 samples or fewer is drawn between its samples (`interp`, points to a sample: up to 8, and 4000
points at most; `dt` is then the points' spacing): band-limited by a Kaiser-windowed sinc reaching 64 samples either side, flat to 10 µV in
0.5 V up to 0.44 of the rate, so a 17 kHz tone at 48 kHz draws as a sine; the trace then starts at least 64 samples
into the block, and the triggers fall on the crossing between the samples (a hard edge shows the band limit's ripple,
as a sin x / x oscilloscope shows it). The view `X–Y` draws `R` against `L` from the same frames. `panes` (a view
setting, also on Noise & hum) adds a second view of the same run under the window's graph.

`graph.spectrogram` (Level & distortion and the generator; the view `Spectrogram`): short FFTs through the first block,
`thd.sgFrame` points each (256 to 8192, 2048 by default), a quarter of a frame apart or further, 120 frames at most:
`{rows, cols, fmin, fmax, dt (the frames' spacing, s), offset, frame, frameMs, hopMs, L, R}`, the cells as Noise &
hum's spectrogram saves them (whole dB plus `offset`, a byte each, base64, each column the power mean of its bins). Null for
live mode's own results (`/live/latest`), or a block under two frames; a run saved from live (`/live/keep`) has it.
Every spectrogram is drawn (the window, the PNG, the report) under its page's view settings `sgColours`, `sgRange`,
`sgTop`, `sgTopLevel` and `sgAxes`, with a colour bar in dBV beside it; a cell below the range is drawn in the lowest
colour, one above its top in the highest, and the span never reaches under −200 dBV, the lowest a cell holds. It draws IN L
where it is shown, else IN R (the PNG's `channels`), that channel's loudest cell setting the top, and leaves empty the
columns centred under two of the FFT's bins (`2 × 2 × fmax / frame`, or `2 / block` for Noise & hum's whole blocks): the
FFT does not resolve them, so no reading or top is taken from them, and the words beside the graph say from where.

`GET /api/v1/runs/{id}/residual.wav` is what's left of a run, to be heard (Cabot: listening to the distortion products
tells what kind they are): for Level & distortion and the generator, each block less its own least-squares fundamental
and DC, through the run's band (edges rounded over a sixth of an octave); for an IMD run in `Single` mode by
sidebands (SMPTE, DIN, a pair of your own), the high tone's demodulated envelope (the low tone filtered off, the high
tone's analytic signal's magnitude, its mean and the carrier filtered off again), as an analogue SMPTE analyzer outputs
it. Every block in turn with 10 ms fades, repeated to at least 4 s (20 s at most), raised so its peak is half of full
scale: 2 channels, 16 bits, at the run's rate; the `X-Gain-Db` header says how far it was raised. `POST
/api/v1/runs/{id}/residual` `{path?}` writes it (the project's recordings folder without a path) and returns `{path,
bytes, what, rate, seconds, gainDb, rmsV {L, R}}`. Other runs: `409 nothing_to_hear`. The window plays it from the
Residual view (Listen) and saves it (Save it).

`graph.envelope {dt, t0, winMs, ms, L, R}` (Level & distortion, the generator, Noise & hum; the view `Envelope`): the
level in dBV against time across the first block as recorded, the RMS of `winMs` windows (1 ms, or two periods of a
tone under 2 kHz; 5 ms on Noise & hum) every `dt` seconds from `t0`, at most 1500 points. `GET
/api/v1/runs/{id}/stretch?from=&to=` (ms into that block; 64 frames at least, else `400 too_short`; other
measurements `400 no_stretch`) reads a stretch of it on its own: `{from, to, frames, window (the run's), binHz,
levels {L, R} (dBV), peaks {L, R} (V), spectrum (as `graph.spectrum`), waveform (its first 10 ms, as `graph.waveform`),
blockMs}`; the window draws it under the graph (Spectrum of this stretch, on the zoomed Envelope view).

### Signal generator (`gen`): what it plays

plays one loop of `gen.signal` round and round without a break
(`Sine`, `Square`, `Triangle`, `Sawtooth`: `freq`; `Two tones`: `freq`, `f2`, `ratio` (each tone moved onto a bin of
the `fft` block as a tone's frequency is placed: 7000 Hz plays 6984.38 Hz at 192 kHz on 4096; `signal.hz2` gives the
second as played, and a check says when it is more than 1 % from `gen.f2`); `White noise`, `Pink noise` (to `noiseTop`: 20 kHz, the band's top, or 0.45 × the rate);
`Burst`: `freq`, `on` cycles in every `period`, `down` between; `AM`: `freq`, `modHz`, `depth`; `FM`: `freq`, `modHz`,
`deviation` (the loop is one `fft` block, so the modulation plays at a whole number of cycles in it: `modHz` moved to a multiple of the rate over `fft`: the nearest, or the one beside it when the nearest would repeat within 256 frames, as a tone's frequency is placed (375 Hz on 131072 at 48 kHz plays 374.634 Hz); `signal.modHz` gives the rate played); `File`: `file`, a WAVE at the analyzer's rate, looped, scaled by the true peak of the loop as it repeats (between the
samples, the step from its end back to its start and the overshoot at the ends of flat tops included), so it plays at
`level`'s peak and never over it). `level` is the RMS of the sine with the signal's
peak; `phaseR` leads the right channel by that many degrees of the fundamental (exactly) and `polR`
inverts it. It plays for at least `gen.duration` seconds: whole blocks of `gen.fft` frames are read until
`gen.duration` has been read and at least `gen.avg` blocks, after a lead-in (the fade in, 2048 frames at 48 kHz scaled
with the rate, and the analyzer's wait after a range change, `settleS` in the status), and the output queued ahead of
the inputs (0.2 s) plays on after the last block before the fade out: Generator duration 3 s with a 131072 block at 48 kHz plays
about 5.9 s (`signal.playedS` is what the outputs carried, all of that included). The last `avg` blocks of `fft`
frames that came back are kept and analysed as Level & distortion analyses a
signal it listens to, with this group's own `win`, `band`, `weight`, `fund`, `units`, `view` …: the results are that
page's (`channels`, `graph.spectrum`, `graph.bands`, `graph.waveform`, harmonics against `fundamentalHz`), with
`meas` `gen`, `extDb` (as Level & distortion's), `signal {kind, text, hz, dbv, rmsDbv, modHz, hz2, channels, playedS, phaseR}` (`dbv` the level setting, the RMS of the sine with the same peak; `rmsDbv` the signal's own RMS as played; `modHz` the AM or FM rate as played, null for other signals; a check says when it is more than 1 % from `gen.modHz`) (`phaseR` the right channel's lead against the left as played, degrees, exact: a fractional delay in the frequency domain); with a signal that holds no tone (noise, a file) `toneless` is true, `fundamentalHz` is null and THD, THD+N, SNR, SINAD, ENOB, the harmonics, `made`, `noiseLevel`, `density` and `spurs` are null: they would read against a random bin, and the whole band is the signal (the level gives it; a bin of the noise played is no other peak) (the readings say `— (no tone in this signal)`); with white or pink noise, which repeats once a block, each played channel's `repeats` is the percentage of what it read that repeats from one block to the next, read through Hann with every steady line (a bin 20 dB over the median of the bins 4 to 16 away, and the 4 bins each side of it) taken out of what repeats but kept in what was read (what came back of the noise; the input's own noise doesn't repeat, and a hum that would, where a block holds close to a whole number of its cycles, is a steady line), and under 50 a warning says little of the noise played came back to that input and its level is mostly noise or hum of its own (a lead out, the device off; absent for a file and for a run saved before it was given); with a signal of several lines or a changing envelope (Two tones, AM, FM, Burst) `notOneTone` is true and THD, THD+N, SNR, SINAD, ENOB, the harmonics, `made`, `spurs`, `thdnLevel`, `thdLevel`, `noiseLevel` and `density` are null (the second tone would read as a harmonic, the modulation's sidebands as hum, a burst's quiet part as the noise), the check that the mains reads the other nominal is left out (the signal's own lines stand at multiples of 50 or 60 Hz as readily as hum), and for Burst and AM `peakPos`, `peakNeg` and `asym` too (read from the median cycle, the quiet part or the trough; the true peak, `peakV`, stands); the level, the wideband reading, the crest factor, the spectrum, `fundamentalHz` and a burst's `recovery` stand, and an ok check says so; with `toneless` or `notOneTone` no check speaks of the tone's harmonics, leakage, notch or spread (Level & distortion's checks marked `about: "tone"` are left out); `stopped` (`cancelled` when stopped early: the last
blocks are saved). The driver side is `QA403.live(waveform=(left, right))` and `qa403.signals.loop_wave`.

### A frequency sweep from an outside source (`tvf.source`)

`tvf.source` `"Outside source"`: a test record, CD, tape or a DAC playing a file plays the tones and the analyzer only
listens (no hookup confirmation is needed; nothing plays). It streams the inputs and looks at the last 0.5 s every
block (about 85 ms); a tone is one spectral peak holding at least half the power, louder than `tvf.silence` dBV. When
three looks in a row agree within 0.2 % in frequency and 0.5 dB in level it records `tvf.fft` × `tvf.avg` frames from
there on and reads them as a step (`app/outside.py`). The next tone is a new step when it moves 1 % in frequency or
3 dB in level, or after silence or anything that isn't one tone (a glide, music). It ends `tvf.quiet` seconds into a
silence once a tone has been recorded, at `tvf.listen` seconds, at 400 tones, or when cancelled (saved from two
tones). `tvf.range` `"Auto"` is set once at Run from what arrives and goes up a range whenever a block clips (the
tone being recorded is dropped). Nothing heard is a failed job saying what to do. With `tvf.fit` `"Window"`, setting
`tvf.source` to `"Outside source"` (or `tvf.fit` to `"Window"` while it is) also sets `tvf.win` to `"Kaiser 14"` when
it was `Hann`, `Hamming`, `Bartlett`, `Rectangle` or `Flat top` (unless the same change names a window): read as they
are, the tones fall between the bins and those windows' skirts read them as noise.

Each step is read as a tone from outside: with `tvf.fit` `"Resample"` (the default) resampled onto a bin and read through
`tvf.win`, as Level & distortion's `fit` above (each step's `fit` says how), with `"Window"` as it is through `tvf.win`.

The run is a `tvf` run: `steps` as usual, in the order heard, `f` the frequency measured; each step's `gain` is its
fundamental against the step nearest `tvf.ref` Hz (an analysis setting), `phase` is null, `dbv` is 0, `level` (the
run's) is null, and there is no floor trace. `outside {heardS, fit, ended ("quiet", "time", "full", "cancelled"), cut (steps finished where the tone ended inside a look rather than after a whole look of it: the next tone, or silence, is never read into a step), raised
(the ranges it moved up to), dropped, lost, ref {hz, dbv {L, R}}}`. Checks say how it ended, a range that went up, a
tone that clipped, and a window (Hann, Hamming, Bartlett, Rectangular, Flat top) whose skirts read the tones between
bins as noise: Resample (the default) reads them right, and Kaiser 14 when a window must be used; Blackman-Harris's −92 dB sidelobes outlast the notch (−113 against −151 dB for Hann through the leakage-widened notch at 128k). The settings that set the analyzer's own tones
(`level`, `drive`, `emph`, `regulate`, `approach`, `dwell`, `settle`, `settleFloor` (a reading under it isn't held to the settling tolerance), `floor`, `fftMode`, `nest`, and the points) don't apply to
such a run.

`POST /api/v1/tvf/testfile` `{path?}` writes a WAV file of the sweep's own points below 0.45 × `tvf.fileRate`: a second
of silence, then each tone `tvf.fileTone` s (10 ms raised-cosine ends) followed by `tvf.fileGap` s of silence, at
`tvf.fileLevel` dBFS (the sine's peak), `tvf.fileBits` 16 or 24, both channels, triangular dither of one step; in the
project's recordings folder without a path. Returns `{path, bytes, rate, bits, tones, frequencies, seconds, toneS,
gapS, dbfs, needS, short}`: `needS` is how long a tone must last for this sweep's FFT size and averages at the
analyzer's rate, and `short` whether `fileTone` is less. `400 no_tones` when no point is below the file's top.

### Switching transients (`pop`)

nothing plays; the analyzer listens for `pop.duration` seconds on the fixed input
range `pop.range` (no Auto: the default is +42 dBV) while the person at the bench switches the device. Results:
`duration`, `inputRange`, `overloaded`, and per channel `found` (something stood ten times clear of the quietest
quarter second; `waited` `{waitedS, settled, capped}`: the wait before listening, at least the unit's own settling on the range, then until the inputs stopped moving, 20 s at most), `peakV` (the largest excursion, signed, volts: the largest sample, which the limit grades), `peakAV`, `peakADbv` (the A-weighted 20 Hz to 20 kHz peak, volts and dBV: how click-and-pop figures are quoted),
`truePeakV` (the same between the samples, band-limited: a switch's edge sharper than the inputs' band rings over it
there), `peakPos`, `peakNeg`, `atS` (when), `startS`,
`widthMs` (from the first sample to the last over a tenth of the peak, round the peak), `energyJ` (into the load named
on the Project page, over that time; null with none), `quietRms`, `quietDbv`, `restV` (the analyzer's resting level
on that input, the quietest quarter second's mean, volts: taken off the recording before anything is read, the graph
included, since a steady level can't come from the device through AC-coupled inputs). When the input range has just
changed, listening starts 8 s after the change on +18 dBV and below, 3 s on +24 dBV and up (the inputs drift
meanwhile; the job's progress says so). `graph` holds
the whole recording as an
envelope (`dt`, `n`, `L`/`R` `{min, max}` per slice) and `zoom {t0, dt, peakS, L, R}`: 50 ms before the larger channel's
peak to 250 ms after, in volts. Verdict: the largest |peak| against `limits.pop` (volts). Stopped early, what was
recorded is saved.

**Lost frames.** Since 0.67.0 the results also say what is missing from the recording:

| Field | What |
|---|---|
| `lost` | The number of entries in `losses`; 0 if no loss was found. It is a number here. In a recording of the inputs (`POST /api/v1/capture`), `lost` is the list itself |
| `losses` | The places where frames are missing or may be missing, in the order of the recording. The entries have the same fields as those of a recording's `lost`: `frame`, `frames`, `cause`, `estimated`, `filled`, `withinFrames`, `placeWithinFrames`. See [What `lost` shows](#what-lost-shows) |
| `lostFrames` | The sum of `frames` over all entries in `losses`, counted and estimated. An entry whose `frames` is `null` adds nothing, so the true number can be larger |
| `behindMs` | The longest delay with which the app read a transfer, in milliseconds. It is always given, even if nothing was lost. See below for what it does not show |
| `queuedMs` | The length of the queue of transfers to the analyzer, in milliseconds. It is 800, or less if the computer could not queue as many transfers as the app asked for |
| `stopFailed` | The reason why the analyzer's stream could not be stopped after the recording. The field is there only in that case. The recording is not affected, and `checks` has a warning |

- **Counted losses** (`cause` `"short"` or `"writer"`) have silence of the same length in their place, so the times after
  them are right. The analysis leaves this silence out: no pop is found in it, and the resting level and the quietest
  quarter second are not taken from it. `"writer"` means here that the part of the app that collects the recording fell
  behind by more than 64 MB (43 s at 192 kHz).
- **Estimated losses** (`"stream"` or `"unsettled"`) are listed only. The audio is left as it arrived. Everything after such
  a loss can therefore be too early in the recording by the length of the loss. This affects `atS`, `startS` and the times
  in `graph`. `duration` can be too short by the same length. The app cannot tell a loss from a lasting delay (see
  [What `lost` shows](#what-lost-shows)).
- **A peak or a transient at an estimated loss.** Where frames were lost, the audio before and after the loss is joined. The
  join can be a step that was not in the signal. If there are estimated losses, each channel has `atJoin`, a list that can
  contain `"peakAV"`, `"truePeakV"` and `"duration"`. The list is empty if none of the three was found at a loss.
  - The loss can be up to `placeWithinFrames` before or after `frame` in a `"stream"` entry. In an `"unsettled"` entry it can
    be at `frame` or up to `placeWithinFrames` after it.
  - `"peakAV"` or `"truePeakV"` is in the list if that peak was found where the loss can be, or up to 256 frames before or
    after that. It may then come from the join and not from the device.
  - `"duration"` is the duration of the transient, `widthMs`. It is in the list if any part of the transient, from `startS`
    on, was found where the loss can be. `widthMs` may then be too short.

  The warning says so, and the results page marks these readings as not judged. `peakV` is a sample that was read, so it is
  never in the list.
- **No quiet stretch.** The resting level and the quietest quarter second need a quarter of a second of recording without
  inserted silence. If there is none, `restV`, `quietRms`, `quietDbv` and `found` are `null`, and the warning says so.
- If `lost` is not 0, `checks` has a warning. It says how much is missing, at how many places, and where the first one is.
  If there are estimated losses, it also says from what time on the times may be too early.
- Losses after the last frame of the recording are not counted. An estimated loss near the first or the last frame may lie
  inside or outside the recording. It is listed. Its `frame` is then a frame of the recording, and `placeWithinFrames` says
  how far from there the loss may be.
- `behindMs` is the largest delay in the recording. The delay of a transfer is measured from the time at which it was
  expected, which the app works out from the earliest arrivals of the last second. A loss in the analyzer also makes the
  later transfers late, so `behindMs` is then at least as long as the loss. The first five transfers of the stream are left
  out. `behindMs` does not show a delay that was there from the start. It also does not show a delay in the part of the app
  that collects the recording. If the queue of that part is full, there is a counted loss (`"writer"`).

`lost` is also saved in the run's `.npz` file, as before, but its meaning has changed. Before 0.67.0 it was the number of
blocks thrown away plus the number of times the stream to the analyzer ran dry. Now three blocks lost in a row are one
place, and blocks after the end of the recording do not count. The results of a run saved before 0.67.0 do not have these
fields.

A listening run keeps 0.8 s of transfers queued with the analyzer (0.2 s before 0.67.0), so that the app can be held up for
longer before the stream runs dry. It therefore takes about 0.6 s longer to end: a run that you stop ends within about two
seconds. If the computer cannot queue that many
transfers, the run goes on with those that were queued (`queuedMs`), if they last at least 0.2 s. **The longer queue is not
verified on a real analyzer.** It is also not known what a real analyzer does when the stream to it runs dry: it may pause,
drop frames or delay them.

The job's progress says "Starting: don't switch the device yet" until the recording has begun, and then "Listening: switch
the device now". If the connection to the analyzer is closed before the time is up, the run counts as stopped early.
`stopped` is `"cancelled"`, and what was recorded is saved. The job fails when the analyzer is unplugged. If less than half a
second was recorded, the job fails. It also fails if the stream is still running 9 s after the app asked it to stop. Nothing
else can use the analyzer until the stream ends. This is not the case that `stopFailed` reports. If you disconnect the
analyzer while the stream is still running, the app waits another 9 s for it. If the stream has still not ended, the log says
that the connection is still open, and the connection is closed when the stream ends or the app quits.

### Wow & flutter (`wf`)

How steadily a turntable or a tape transport turns, from a steady test tone (`wf.carrier`: 3150 Hz, IEC 386 / DIN
45507, or 3000 Hz, NAB / JIS). With `wf.source` `"Outside source"` nothing plays: the analyzer listens for
`wf.duration` seconds (7 to 120) while a test record or tape plays the tone. With `"The analyzer"` it plays the tone
itself at `wf.level` dBV, its frequency swinging ±`wf.depth` % at `wf.rate` Hz (0 for a steady tone), to check the
reading or the bench through a loopback. `wf.range` `"Auto"` is found from the peaks of what arrives. The recording
streams without a break; a lost block fails the job (state `failed`, with `error` saying so), since the speed can't be read across a gap.

The tone is found within ±20 % of `wf.carrier`, its instantaneous frequency read from its analytic signal (kept at
about 1 kHz, the first and last 0.3 s left out) and its departure from its mean, after a straight-line drift is taken
off, read as a fraction of it. The straight line is fitted together with a sine at each line the spectrum names (see
`lines`), so a part of a turn isn't read as drift; the lines are taken out before the bands are filtered on the record
mirrored end to end and put back as sines through each band's gain, each band's RMS holding a line's whole power
(`wowRms`, `flutterRms` and `driftRms` each the lines inside its band); the bands' first and last 0.5 s aren't counted. Results: `carrier`, `nominal` (the same: the speed error is read against the test
tone), `standard`, `how`, `plays`, `inputRange`, `overloaded`, and per channel (null where no tone stood 30 times above
the spectrum around it) `carrierHz`, `level` (dBV: the RMS of the band-passed analytic signal over the stretch read), `speedErrorPct` (over whole periods of the strongest slow line, to three decimals), `speedErrorTolPct` (what the wow's residue leaves uncertain; the analyzer's clock adds its own tens of ppm), `weightedPeakP95`, `weightedPeak2sd`, `weightedPeakMax`, `weightedPeakQp` (and the unweighted four: the peak as a 95th percentile, twice the SD, the highest, the quasi-peak meter's maximum; `wf.peak` picks which `weightedPeak`, `unweightedPeak` and the headline use, and `peakHow` names it: `"peak (2σ)"`, `"peak (2 × SD)"`, `"highest peak"` or `"quasi-peak"`), `flutterBand` (`wf.split`: 6 to 200 Hz, or to 100 Hz as AES6 ends flutter), `weightedPeak`, `weightedRms`, `weightedAvg` (the
NAB meter: the rectified mean scaled so a sine reads its RMS), `tone {from, to, of}` (the stretch, seconds, where the
tone was present and was read: within 6 dB of its usual level, the longest such run), `unweightedPeak`,
`unweightedRms` (0.3 to 200 Hz), `wowRms` (0.5 to 6 Hz), `flutterRms` (over `flutterBand`: 6 to 200 Hz, or 6 to 100 Hz with the AES6 split), `driftRms` (0.05 to 0.5 Hz),
`driftPct` (the straight line's rise over the run, fitted with the lines), `lines` (up to four `{hz, pct}`: the largest peaks of the speed's
spectrum through a flat-top window, 0.2 to 200 Hz, each over 0.0001 % and standing over the median of the bins round it (100 bins or a sixth of an octave either side, its own main lobe left out) as far as noise alone would once in 2000 channels read, so once in 1000 measurements: about 4.6 times on 30 s, 4.9 on 120 s, more where the median is of fewer bins), `seconds` and `reading`. Every figure is in %: a peak is the
statistic `wf.peak` picks (by default the two-sigma value, the size the departure stays under 95 % of the time). Weighted is through the wow-and-flutter
weighting, 0 dB at 4 Hz; its values are those commonly tabulated (`app/flutter.py` `WEIGHTING`). `wf.standard` picks
`reading`: `"IEC/DIN"` the weighted peak, `"NAB"` the weighted average, `"JIS"` the weighted average too (its meter is average-responding, calibrated in RMS), `"Unweighted"` the
unweighted peak. Checked against NAB (3 kHz) and DIN (3.15 kHz) calibration recordings swung at 4 Hz to read 0.1, 0.3
and 1.0 %: within 0.4 %.
`graph` per channel: `dt`, `weighted`, `unweighted` (the departure against time, %, at most about 2000 points) and
`spectrum {f, pct}`. Views (`wf.view`): `"Deviation"`, `"Spectrum"`. Verdict: `reading` against `limits.wf` (%).
`stopped` is `"cancelled"` for a run stopped early (null otherwise): what was recorded is saved and the job ends
cancelled, the run has no verdict (in its record, in `GET /results/wf` while it is on show and in `GET /runs/{id}/results`),
and a check says "Stopped early: 4.27 s of the 30 s asked were read (2.67 s counted); no verdict.", adding that AES6 asks
for 5 s or more of measuring time where fewer were counted. `asked` is the listen asked for (s; `wf.duration`, or null).
A tone that reads within 0.5 % of the other offered `wf.carrier` (3000 Hz with 3150 chosen, or the reverse) gets a `warn`
check naming that tone and saying to set Carrier frequency to it; any other speed error over 5 % gets a `warn` check too.

### Impulse & step response (`impulse`)

Since 0.72.0. Measures the impulse and step response of a DAC and its player, from one test file with a logarithmic sweep
between two marks. It runs on the test-file route alone (`dac.source` `"Test files"`), played by this computer or by the
person (`dac.player`), under the DAC hookup, with the analyzer's outputs silent. With `"Audio device"` it is refused,
400 `dac_source_needed`, because the file is played once from start to end, and an audio-device run repeats a short
signal. To play the file to the same device, use `"Test files"` with `dac.player` `"This computer"`. In DSD it is
refused: a run with 409 `dac_not_built`, as `nmod` and `jtest` are, and `POST /dac/testfiles` with 400 `bad_plan`. For a
player that converts PCM to DSD, set `dac.conversion`.

The calls, in order:

1. `PATCH /api/v1/settings` `{"dac": {"source": "Test files", "player": "I play them", "rate": 44100}, "impulse":
   {"window": 1.0, "sweeps": 4}}`.
2. `POST /api/v1/dac/testfiles` `{"measurements": ["impulse"], "path": "/full/path"}` writes the file and its
   manifest, for a player that needs it beforehand. A run writes its own where none was written.
3. The hookup (`GET /api/v1/hookup`, `POST /api/v1/hookup/confirm`), and a DAC check in the project.
4. `POST /api/v1/run` `{"measurement": "impulse"}`. The job stops (`state` `waiting`) for the file: start the player,
   then `POST /api/v1/jobs/{id}/continue`. The app waits up to 40 s for the file's first sound.
5. `GET /api/v1/results/impulse`.

| Setting | Values | Default | What it is |
|---|---|---|---|
| `impulse.window` | 0.001 to 15 s | 1 | the time measured before and after the peak |
| `impulse.start` | 5 to 200 Hz | 20 | the lowest frequency of the sweep, where it starts with `direction` `Up` and ends with `Down`; the highest is 0.4999 of the file's rate |
| `impulse.length` | 0, or 1 to 120 s | 0 | one sweep's length; 0 is automatic: 10 to 60 s, so that the second harmonic's echo falls outside a window of up to about 4.5 s |
| `impulse.sweeps` | 1, 2, 4, 8, 16 | 1 | sweeps in the file, averaged in time |
| `impulse.direction` | `Up`, `Down` | `Up` | whether the frequency rises or falls: distortion leaves its echoes before the peak with `Up` and after it with `Down` |
| `impulse.level` | −60 to −1 dBFS | −20 | the sweep's peak level in the file |
| `impulse.levels` | up to 12 levels, −160 to −3 dB | `-40, -60, -80, -100` | levels, relative to the peak, for the ringing times; an analysis setting, applied to the run shown without a new measurement |
| `impulse.view` | `Envelope`, `Envelope, linear time`, `Impulse`, `Step` | `Envelope` | the graph |

`dac.plan.impulse` in `GET /api/v1/state` gives the values that follow from the settings, or `{refused}` with the reason:

| Field | What it is |
|---|---|
| `sweepS`, `fileS` | the length of one sweep, and of the whole file with its header, s |
| `captureHz`, `mostSweeps` | the analyzer's sample rate, and the most sweep averages that fit in one recording at it with this window and sweep length (0: not even one) |
| `tooLong` | the message if the file does not fit in one recording; null if it fits |
| `secondEchoS` | the time from the peak to the second harmonic's echo, s |
| `parts` | 1 |

With the defaults the file lasts about 28 s, with a window of 15 s about 145 s. One recording holds about 160 s of the
signal at 192 kHz and about 75 s at 384 kHz. A run whose file does not fit fails before a file is made and before
anything plays, with `errorCode` `dac_file_too_long`; `POST /dac/testfiles` writes such a file, so read `tooLong` first.

The file is a 24-bit WAV with triangular dither whatever `dac.bits` and `dac.dither` say. After the header that every
test file has: 3 s in which nothing is read, the start mark (997 Hz for 1 s), a silence, the sweep, a silence, the sweep
and its silence again for each further average, the end mark, and a tail. A silence lasts twice the window plus 1.1 s. A
window shorter than 0.25 s counts as 0.25 s here, so a silence is never shorter than 1.6 s. Even if a filter rings for
the whole window, 1 s in the middle of the silence stays quiet, and the floor is measured there. With two or more
sweeps, each silence is up to 0.05 s longer, so that lines at multiples of 50 Hz, 60 Hz and 1 kHz do not add in phase.
The file's entry in `manifest.json` has `layout`: `{rate, windowS, startHz, stopHz, sweepS, sweeps, direction,
levelDbfs, marks: {hz, levelDbfs, start, end}, sweepAt, silences, quiet, seconds}`, each place `{startS, seconds}` from
the signal's first frame (after the header); `seconds` leaves the header out.

The figures are readings in `dac.results` (`response.impulse_step`), a channel each:

| Key | Unit | What it is |
|---|---|---|
| `stepOvershootPct`, `stepRiseUs`, `stepSagPct`, `ringKhz` | %, µs, %, kHz | the step figures, from the step response over the whole window. The settled level is measured after the envelope has fallen below −60 dB and stays there, so the figures can differ slightly from those of Frequency response |
| `ringBefore:<level>`, `ringAfter:<level>` | ms | the time from where the envelope first reaches the level to the peak, and from the peak to where it last reaches the level (`ringBefore:-60`, `ringAfter:-62.5`). `bound` `"<"`: not clearly longer than for a perfect wire, so it is an upper limit set by the measurement. The page shows it as "≤ 7.3 ms"; the card adds "the measurement's own limit". A dash's `reason` is `below the floor` (too close to it), `longer than the window`, `not given: the time would end at the echo of harmonic k` or `not given: a perfect wire also reaches the end of the window` |
| `envelopeFloor` | dB of the peak | the highest noise level in the window, measured in the recording's own silences. With two or more sweeps it also covers noise that differs between sweeps. With one sweep, it leaves out noise that appears only while the sweep plays |

The measurement covers the whole path: the player, the DAC, its analogue output and **the analyzer's own input filter**,
which is not taken out.

`dac.record.response` holds the same as numbers and what they rest on:

- `layout`, `windowMs`, `levelsDb`, `sweeps`, `direction`, `secondEchoMs`.
- `bandHz` `{from, fullTo, zeroFrom}`: the band of the response. It covers 1.3 times `impulse.start` to half the file's
  rate (`fullTo`), then rolls off to zero at 1.2 times half the rate (`zeroFrom`), or at 0.48 of the analyzer's sample
  rate if that is lower. DAC output just above half the rate is therefore included, but images at higher frequencies are
  not. Null if there are no results.
- `whole` and `found`: whether the recording is whole on every channel read, and what was found where it is not, or where
  a channel was not read (null where there is nothing to say).
- `marks`: the DAC's clock on the channel timed best: `ppm`, `startPpm`, `endPpm`, `apartS`, `offFrames` (how far the
  end mark is from where the start mark's rate puts it, in the file's frames), `offSigmaFrames`, `rmsV` of the two
  marks, `wanderPpm`, `ppmSigma`, and `silences[]` `{offFrames, sigmaFrames, said}`, for each silence: `offFrames`, how
  early or late the signal after it arrived; `sigmaFrames`, the standard deviation of that figure; and `said`: `whole`,
  `step` (early or late by more than the timing uncertainty) or `cannot tell`. Null if no channel's marks were timed.
- `own`: a perfect wire's step figures `{stepRiseUs, stepOvershootPct}`, from the sweep in the file taken through the
  same calculation with the same settings. Null if there are no results.
- `channels.{L,R}`: only the channels that were read. A channel that has no signal, whose marks were not found, or whose
  recording is not whole is left out, and its readings are dashes that say so; the other keeps its figures.

Each channel holds the step figures (each is null if the step does not settle in the window or no ringing is found),
`stepCode` with the same four keys (why a figure is null: `notSettled`, `noHighPass`, `noRinging`, or `distortion`, if
a harmonic's echo overlaps the step, with the harmonic in `stepOrder`), `stepTolerance` with the
same four keys (the run-to-run variation of each figure), `stepSettled`, `peakV` (the peak a single full-scale sample would give, V),
`inverted`, `delayUs`, `heardS`, `floorDb` (the higher of `floorSilencesDb` and `floorSweepsDb`; the second is null with
one sweep), `clearDb` (how far above the floor a level must be for a time to be given: 6 dB, or up to about 10 dB if noise in
another run could reach the level), `noiseDb` (the noise's RMS), `loweredDb` (by how much averaging lowered the
noise, as measured in the silences), `coupling` `{cornerHz, plain}` (the high-pass at the low end, left out of the
envelope), `weakBins` (how many frequencies the sweep hardly excites, which are not raised in full), and:

- `times[]`: `{levelDb, beforeMs, afterMs, beforeWhy, afterWhy, beforeCode, afterCode, beforeOrder, afterOrder,
  overFloorDb, ownBeforeMs, ownAfterMs, beforeAtMostMs, afterAtMostMs, beforeLessMs, beforeMoreMs, afterLessMs,
  afterMoreMs, beforeToleranceMs, afterToleranceMs}`. A time that is not given is null, and `…Code` then says why:
  `belowFloor`, `beyondWindow`, `distortion`, with the harmonic in `…Order`, or `analysisLimited`: the time is not
  clearly longer than a perfect wire's: no more than 1.25 times as long, or no further than the point where the wire is
  6 dB below the level. `…AtMostMs` holds the upper limit. `overFloorDb` is how far the level is above the floor.
  `…LessMs` and `…MoreMs` give the run-to-run variation, how much shorter and how much longer the time can be in another
  run, and `…ToleranceMs` the larger of the two. `own…` is the time for a perfect wire: the sweep in the file itself,
  through the same calculation.
- `echoes[]`: `{order, side, atMs, levelDb, inWindow, fromMs, toMs}`, for every order up to 20 at whose time the
  envelope is above the floor. The harmonic of that order leaves an echo of the response `atMs` `before` or `after` the
  peak (`side`), which covers `fromMs` to `toMs`. One sweep cannot tell an echo from ringing at the same time, so a
  ringing time that would end at an echo is not given.

**Filters that ring past the second harmonic's echo.** If a filter rings for longer than `secondEchoMs`, one run cannot
time both sides. Run with `direction` `Down` for the ringing before the peak, and with `Up` for the ringing after it.

The views in `graph.views` are `envelope` (its `x.mirror`: time is logarithmic either side of ± that many ms and linear
between them), `envelopeLinear`, `impulseResponse` and `stepResponse`; the two envelopes have `marks[]` (`{id, x, y,
name, title, sub, rows, note}`: the floor and each echo that reaches into the window) and, for each such echo, a series
`envelopeEcho<k>:<channel>` along the floor over the time it covers. The impulse and the step are given for 10 ms
on either side of the peak, or for the window if it is shorter. The envelope is the magnitude of the analytic signal, 0 dB
at the peak; at a time t from the peak it includes only frequencies above 5/t (t in s, result in Hz), and never those below 2.5 times
`impulse.start`. That is the only smoothing.

With `Down`, the echoes come after the peak and overlap the step. If one falls inside the window, `stepRiseUs`,
`stepOvershootPct` and `stepSagPct` are null. Measure them with `Up`.

**How far the figures repeat.** Between two runs with one filter, the envelope level at a ringing time differs by no
more than this (272 pairs of simulated recordings compared with each other, with white noise and with steady lines, with
one sweep and with four):

| Level above the floor | Two runs differ by up to |
|---|---|
| 40 dB | 0.1 dB |
| 30 dB | 0.2 dB |
| 20 dB | 0.5 dB |
| 10 dB | 1.6 dB |

`beforeLessMs` to `afterMoreMs` give the run-to-run variation of each time in ms, for a second run with the same filter,
settings, noise and timing accuracy. They are calculated from this run's noise, from the uncertainty of its clock and
from the envelope's own slope. `stepTolerance` is the same for the step figures: the step figures are recalculated with
the recording's own noise added and with random clock errors of the size of the clock's uncertainty. Compare a second
run with the first run's tolerance alone, not with the sum of the two.

**Whether the recording is whole** is the check `continuity`. Each sweep must arrive at the time given by the marks and
the other sweeps. It is also compared with the sweep in the file, to find parts that are silent, broken or shifted. A
dropout shorter than half a cycle of the sweep, or shorter than about 0.5 ms, may not be detected. In `dac.paths[]`, its
`word` and `reason`:

| Word, code | What it means | Figures |
|---|---|---|
| `confirmed` | no loss found. The message gives the smallest loss that would have been detected | given |
| `failed`, `slip` or `flagged` | samples lost or repeated within a sweep or between the marks, or a silent or broken stretch: `found` says where | none on that channel |
| `failed`, `timing-step` | the signal after a silence arrived early or late: samples were lost or repeated, or the DAC's clock shifted. The recording cannot show which | none on that channel |
| `cannot tell`, `timing-coarse` | because of noise or an unstable clock, the timing is not accurate enough to detect the loss of one sample (of the file or of the recording, whichever is shorter) | given |
| `cannot tell`, `ends-early` | the response of the only sweep ends well below half the file's rate, which can be caused by a filter or by a mute. Two or more sweeps (`impulse.sweeps`) tell the two apart | given |
| `cannot tell`, `mark-missing` | the start or end mark was not found: play the whole file, with nothing else playing | none |
| `cannot tell`, `mark-noisy` | a mark is too close to the noise to be timed: raise `impulse.level` | none |
| `cannot tell`, `no-tone-found` | no signal was detected on either input | none |
| `cannot tell`, `overloaded` | the analyzer's input was overloaded | none |
| `not shown`, `acquisition-lost-here` | part of the recording may be missing (`losses` in the result says where) | none |

In each of these the job ends `done`. If there are no figures, every reading is a dash with its reason, `channels` is
empty, and `bandHz`, `marks` and `own` are null if they could not be determined. The timing accuracy is calculated for
each run (`marks.silences[].sigmaFrames`): it depends on the noise and on the stability of the DAC's clock. Samples lost
in a silence are not detected if the same number is added before the next sweep. The response is not affected.

### Data logging (`trend`)

a data logger: the analyzer streams without a break for `trend.duration` seconds, its
tone (`signal` `Tone`: `freq`, `level`) playing throughout or nothing (`Listen`), and one block of `fft` frames is read
every `every` seconds (0: every block). Only the readings are saved, so `win`, `band` and `weight` are run settings here.
Results: `signal`, `freq`, `level`, `points`, `duration` (seconds measured), `asked`, `every`, `fft`, `inputRange`,
`stopped` (`cancelled` when it was stopped early: the readings so far are saved and the job ends cancelled),
`graph {t, L, R}` with `t` in seconds and per channel the series `level` (dBV, the band), `fund` (the tone, dBV),
`thdn`, `thd` (dB against the tone; null when listening, and on a channel the tone doesn't play, whose `listening` is true), `hz` (the largest tone's frequency, interpolated between
bins) and `dc` (volts); `fund` and `hz` are null on a channel the tone doesn't play (its largest bin would be the other
channel's crosstalk or its own noise), and kept with Listen; and per channel, for each of those, `{first, last, min, max, mean, span, drift, minAt, maxAt,
step, stepAt}` (`drift` last less first, `step` the largest jump between two readings and `stepAt` when, in seconds).
No verdict.

With `trend.by` `By hand` the readings are not timed: the job stops before each one (`state` `waiting`, `prompt {step:
"hand", note, reading, text}`, the outputs off) for something to be set at the bench, and `POST
/api/v1/jobs/{id}/continue` `{prompt, by, answer}` gives what it was set to and takes one reading (`needs` `answer`: an
empty one is refused, `400 answer_needed`); from the third reading on the prompt also offers `choices` `[{id: "finish",
label: "Finish: no more readings"}]` (`needs` `choice or answer`), and `choice: "finish"` ends the run, a reading typed
as "finish" being a reading. A cancel while it waits saves the readings so far; one while a reading's tone plays stops the tone there, drops that reading and saves the ones before it. `trend.what` names what is stepped
("Volume, o'clock"). The results then carry `hand {what, labels, numeric, rows: [{label, x, balance, L: {level, fund,
thdn, thd, hz, dc}, R: {...}}]}`, and `graph.t` holds each reading's place: the number typed, where every entry begins
with one and no two are the same (`numeric`), else 1, 2, 3. Either way `graph.balance` is the right input's level less
the left's, reading by reading, and `balance {worst, at, first, last}` sums it up (`trend.show` `Balance` graphs it).

### IMD (`imd`)

`imd.std` SMPTE (60 Hz + 7 kHz, 4:1: sidebands 7 kHz ± n × 60 Hz out to about ±750 Hz as Audio Precision's SMPTE reads them, n = 1..12, orders 2-13, or
n = 1..15 with a 50 Hz low tone, or 1..14 where the FFT size and rate put it a little above 50 Hz (50.17 or
52.73 Hz on the block's bins), against the 7 kHz tone; the result's `maxOrder` says which), DIN (250 Hz + 8 kHz, 4:1, likewise, orders 2 and 3) or CCIF (19 + 20 kHz, 1:1: d2 at 1 kHz, d3 at 18 and 21 kHz, against
both tones' RMS sum unless `imd.ccifRef` says otherwise). The level is the sine with the composite's peak (the ceiling is a peak). `imd.mode` `Single` (one level:
`level`, or `outV`/`outW` at the output) or `Sweep` (`from`/`to`, `fromV`/`toV` or `fromW`/`toW`, `step` dB, `stopAt` %:
the stop is on IMD, Multitone's TD+N, or NPR as IMD (−NPR), and as the level sweep's THD+N stop the first step may be over
it, and so may a step reading under the one before by half the level step (0.1 to 0.5 dB), or one where the last four
steps fall more than 0.4 dB a dB of level: a sweep that starts quietly reads the analyzer's noise. A step after one that
read a dash or was left out is neither the first nor falling, so over the limit it stops the sweep; and the input
stop, +29 dBV peak as a sine, and the load's rating or a divider's limit, held to the RMS of what plays (as measured
from the step before; a 1:1 pair is 3.01 dB under its level), `stopped` naming which). `outV`/`outW` and their sweep
ends are peak as a sine too: a 1:1 pair at `outW` 1 puts 0.5 W into the load. Products are read like harmonics (lobe power less the local noise) with a Blackman-Harris
window and count only where they stand clear of their floor by a gate (6 dB at the least) that rises with the tests the
measurement makes, every product, channel and step of a sweep counted together, set for noise alone to make a product in
no more than about 1 measurement in 1000 (measured on clean pairs, 1 to 8 in 10,000): on two channels at one level
about 8.9 dB for CCIF, 9.6 dB for four pairs and 10.3 dB for SMPTE's twelve, about 12 dB across a 21-step SMPTE sweep,
higher for a product with fewer than 32 clean bins beside it and never lower for one with more (the floor model
under-rates the scatter of a median of more bins: lowered there, the gate let noise through 1.3 to 2.6 times as often)
(each product's `seenDb` is its own gate, a channel's `seenDb` the largest used); the noise beside a product is the median of the clean bins either side of its
lobe (every tone, product and harmonic left out, the window widened until it holds enough), and a product lying on a
harmonic of either tone (m × f1 or m × f2, m to 10) is not read, since it is the tone's own harmonic (against frequency the upper
tone is moved a few bins off such a collision, or the point left out). With `imd.lowTone` `Off the mains`, SMPTE's low tone is 50 Hz on 60 Hz mains (60 on 50), and `offMains` gives the mains it was chosen for (60 or 50; `null` otherwise), which the summary names ("low tone 49.8 Hz, off the 60 Hz mains set under Hum"). A low tone read by sidebands (SMPTE, DIN, a Custom pair) within a lobe and a bin (2 Hz at the least) of the mains or a multiple of it up to 3 kHz is flagged in `checks`; otherwise, read by sidebands, any order whose offset
from the high tone ((order − 1) × f1) lies within a lobe and a bin of a multiple of the mains is named there (ripple
or hum on the high tone reads as IMD at it: on 50 Hz mains SMPTE's 6th and 11th orders, 300 and 600 Hz). Any product read that itself lies within a lobe and a bin of a multiple of the mains up to 3 kHz is named in `checks` too, line or no line (CCIF's d2, 1000.5 Hz, on the 20th multiple of 50 Hz mains: a buzz line there reads as d2). The Mains frequency setting is checked against the recording: where two or more of the other nominal's multiples 1 to 6 (50 Hz where Mains frequency is 60, 60 where it is 50), each two lobes or more from every tone, tone harmonic and product, stand clear of the noise beside them in a step's block (or in a generator-off block: a sweep's floor, the blocks after a multitone) and none of the set nominal's do, a check says the mains here reads the other. Results: `std`, `f1`, `f2` (bin-centred; for Multitone and NPR the lowest and highest bin played), `ratio`, `mode`, `level`,
`drive`, `loadOhms`, `overloaded` (any step's input clipped), `steps` (`{dbv, target, inputRange, overloaded, L, R}`, each channel `{imd, imdMax, productsRead, productsSeen, d2, d3, floor, bound, tone1,
tone2, level, volts, watts, seenDb, products: [{name, hz, order, dbc, dbv, floorDbc, seenDb}]}` in dB against the reference tone,
`null` under the floor, with `floor` the noise in the products' lobes summed, read beside them with the signal on, and `bound` what a reading
of nothing is under: each product's detection threshold (the net power at its own gate: its lobe noise × (10^(its `seenDb`/10) − 1)) summed as the reading is (the window shows `<` it); in an order with
one product seen the unseen partner adds its net power to the voltage sum. `imd` is the products seen, the least the IMD
can be; `imdMax` the most: every product under the noise at its detection threshold, summed as the reading is (AM only:
an order not counted at its own bound), `null` when every product was seen, the `bound` when none was; `productsSeen` of
`productsRead` counted. Where `imdMax` stands 0.5 dB or more over `imd`, the reading is a range: the window, the readings
and the summary give both ends (`-117.1 to -111.5 dB`, `0.0014 to 0.0027 %`) with how many products were under the noise,
a swept run's graph (in the window and a report) a faint line through each step's top beside the products seen, and the CSV's
step table `IMD at most dB` beside `IMD dB` (`imdMax`, else `imd`);
`noSignal` (each step's channel, and the channel: its last step's) is true where none of the signal played is on that input (an input not
connected): two tones, where either tone (DIM: the sine) fails to stand over its lobe's noise by the gate a product
must clear (`seenDb`, two tests); Multitone, where the tones' mean power per bin is under 10 times the odd bins'; NPR,
where at every notch the noise played beside it is under 2 times (3 dB over) the notch's own mean: the noise played can't
be told from what lies in its notches, no signal on this input or a device that fills them entirely. Every ratio is
then null (`imd`, `imdMax`, `d2`, `d3`, `orders`, `orderBounds`, `floor`, `bound`, `amfm`, the products' `dbc`, `dbv`
and `floorDbc`; Multitone's `imdHum`, `imdNoHum`, `td`, `even`, `odd`, `noise`, `segments`, `bands`, `gain1k`, `flatMin`,
`flatMax`, the tones' `gain` and `snr`; NPR's `npr` and each notch's `npr`; `floorOff`), the levels (`tone1`, `tone2`, the
tones' `dbv`, `rms`, `level`) stay; a `bad` check says `IN R: none of the signal played is on this input (is it
connected?): its readings are left out.` (in a sweep, `at 3 of 5 steps` where only some), the summary gives a dash for
that channel, the readings `— (no signal)` and the tiles `no signal`. `noSignalSteps` (per channel) counts such steps:
they are left out of `worst`, `best`, `worstMax`, `unseenBound`, `bestUnder` and `levelAt1pct`. Multitone's crosstalk
`{LR, RL}` way whose driven input holds none of the tones is `{noSignal: true}` with every figure null (`false` otherwise);
and, swept with
`imd.floor` On, `floorOff`: the noise where the products fall with the generator off, read after the sweep on each input
range used, against the step's reference; for Multitone the gaps and for NPR the fullest notch, read through Hann as that block isn't periodic), per channel the last step's readings plus `worst` (the largest `imd` read),
`worstMax` (the most any step can be: its `imdMax`, its `imd` where every product was seen, its `bound` where nothing
was; null where a step has none of them; the summary gives it beside the worst where it stands 0.5 dB or more over it),
`best` (the smallest `imd`, only where every step read one that is no range; else null), `bestUnder` (then the
smallest of the steps' tops as in `worstMax`: the best lies under it; null when `best` is a figure),
`unseenBound` (the largest `bound` among the steps read below the noise, null when none: every such step is under
it; kept beside `worstMax`, which takes it in), for NPR swept `worstAtMost` (true where the worst is a step whose worst
notch a hum line fills, `imdAtMost`: the worst IMD is then at most `worst`, the summary, readings and tile show it with
"<"), `worstSeen` (the largest `imd` of the steps that are no such bound, null with none: the worst is at least that)
and `bestAtMost` (true where any step is such a bound, since it may lie under every figure read: `best` null, `bestUnder` the least of the bounds and the figures), for Multitone swept `notGivenSteps` (how many steps' TD+N isn't given, `imdNotGiven`; 0 with none), and with one or more `notGivenWhy` (the first such step's code), `notGivenAt` (their levels, dBV) and `worstSeen` (the largest `imd` of the steps given, null with none: the worst is at least that), `worst`, `best`, `bestUnder`, `worstMax` and `unseenBound` then null (neither is known: such a step is no figure and no bound, and the steps left out are the quiet ones, where the hum is largest against the tones) and, swept, `levelAt1pct {dbv, volts, watts, between, refined}` (the output where IMD first rises through 1 %, refined by halving between the two steps either side to 0.1 dB, as the level sweep's marks are, in `refined` extra steps played between two levels already played and kept in `steps` in level order, each held to the sweep's own stops (none plays where the step above it put more than the load's rating or the inputs' limit allow, or where the steps either side lead to expect it would: the crossing is then the sweep's two steps); a step read below the noise counts as under 1 % where its `bound` is, and no line is drawn from it: there `dbv`, `volts` and `watts` are null and `between` gives the two steps' `[{dbv, volts, watts}, {dbv, volts, watts}]`, else `between` is null) or null, with `levelAt1pctWhy` `"over"` (no step under 1 %), `"never"` (none rose through it) or `"notGiven"` (a Multitone step whose TD+N isn't given lies under the step the rise was found at, or there is no rise: it may lie either side of 1 %); the raw meta carries `refined`; `graph.spectrum` at one level. Verdict: IMD (one level) or the worst IMD
(swept) against `limits.imd`: graded by `imdMax` (`worstMax`) where that is under the limit, by `imd` (`worst`) where
that is over it; where the limit lies between the two, that channel is not judged, the verdict's `unsure {L, R}` gives
the words, and with limits on a check says so. A sweep read all below the noise is not judged. NPR at one level where a
hum line fills the worst notch (`nprAtLeast`: the IMD, −NPR, at most its figure) passes where that figure already meets
the limit, and is otherwise not judged, with the words in `unsure` and the check, as above; an NPR sweep whose worst is
such a bound (`worstAtMost`) likewise, but that it fails where `worstSeen` is already over the limit. Multitone TD+N not given (`imdNotGiven`) is not judged, with the words in `unsure` and the check; a sweep with steps not given (`notGivenSteps`) fails where `worstSeen` is already over the limit and is otherwise not judged likewise. Where a sweep's channel is graded by `worstSeen` (that, or an NPR sweep's `worstAtMost` failing on it), its value is only what the worst is at least: the verdict's `lowerBound {L, R}` (true for such a channel; left out with none) says so, it has no `shown` entry, and the report's grade line and series table and the readings command print it as "at least −60.4 dB", the margin "by at least 9.6 dB" (said so wherever any graded channel is such a bound, even where the other channel's figure is the worse: the bound channel's worst may be higher still). A rule on `Worst IMD` (`moreLimits.rules`) reads the dash's "at least" figure the same way: its `max` fails where `worstSeen` is already over it, its `min` (with no `max`) passes where `worstSeen` already meets it, else the rule is not read; such a rule's entry in `more` has `bounds` and `least` true for that channel. A graded channel's
`values` entry is the figure it is graded by, which for a reading with products under the noise is no reading to print
alone: the verdict's `shown {L, R}` (where a channel's reading isn't its value) gives each graded channel's reading as the
readings show it, `[imd, imdMax]` (`[worst, worstMax]`) where those under the noise can add 0.5 dB or more, else `[imd]`;
the report's grade line and series table and the readings command say that, a range with its top rounded up.
`Multitone` (31 tones a third of an octave apart, 20 Hz to 20 kHz, or 61 or 121 with `imd.mtDensity` 6 or 12, each on a bin twice an odd number, Newman phases, crest factor
10 to 15 dB with the FFT size, rate and density) and `NPR` (pink noise with notches a sixth of an octave wide at 250 Hz, 1 and 4 kHz) repeat once per
block and are read with a rectangular window; results add `preRollS` (how long the signal played before the block read: 2.5 s, or the unit's own settling up to 8 s), `crestDb` (the crest factor as played) and, for Multitone, `tonesN` and `mtDensity` (the tones to an octave as played, 3 for a run from before the setting); `f1` and `f2` are then the lowest and highest tone as played. Per channel, `level` is the sine with the
output's own peak, the played tones (or noise) rebuilt from the block (a device's phase and response change the crest
factor: 0.8 dB through a one-pole all-pass at 1 kHz), and `rms` their RMS; DIM's `level` is read the same way, from the
square's harmonics and the sine.
Multitone: `imd` is TD+N (the gaps' mean power over the whole band, and the device's hum unless `imd.mtHum` leaves it
out, against the tones' total, dB; `imdHum` and `imdNoHum` give it both ways, and the results' `humInTdn` says which
`imd`, `noise`, `noiseDbv`, the stretches' `tdn` and `noise`, `snr` and `noiseOff` follow), `td` the products alone
(the even gap bins less the noise, summed over those bins, so td + noise = TD+N; null unless clear of the noise by the gate the stretches use, below), `even` and `odd`
the same for the gaps on multiples of 4 (even orders) and twice an odd number (odd orders), adding to `td`, `tones [{hz, dbv,
gain}]` (gain against what was played), `gain1k`, `flatMin`, `flatMax` (against the tone nearest 1 kHz), `rms` (dBV),
`notches [{hz, npr, densBeside, mainsBinsOut, bins, nearBins, humIn, humDbv, humHz, nprAtLeast, humUnknown, humOther, lineAlone}]` for NPR (per notch, the density played beside it; `bins` the bins its power is read from and `mainsBinsOut` those left out; see NPR below), `segments [{lo, hi, hz, tdn, td, even, odd, noise, hum}]` (distortion vs frequency: each stretch between neighbouring
tones, `hz` its geometric centre; `tdn` all its gap bins, `noise` the noise from its odd bins and its neighbours', `td`
the products less that noise summed over their bins, null unless their mean stands clear of the noise's where noise alone passes less than once in 1000 measurements, every stretch's td, even and odd and the band's on the channels read together (about 18 times the noise for a stretch with one product bin, never under 4 times; the noise from 16 odd bins at least, further neighbours' taken in as needed), `even` and `odd` td split by order (bins that
are multiples of 4, and twice an odd number; null when not clear or with no such bin); dB against the tones' total. `tdn` and `noise` are the mean per bin scaled
to the stretch's width, so the stretches' `tdn` add as powers to about `imd`; `td`, `even` and `odd` are summed over
the bins they occupy, not scaled, so the stretches' `td` add to about `td`; `bands [{hz, lo, hi, tone, tdn, td, even, odd, noise, hum}]`: each tone but the first and last over its band from the
tone before it (`lo`) to the tone after (`hi`), against that tone alone (`hz` the tone, `tone` its level in dBV): the
band and reference of IEC 60268-21's relative multi-tone distortion as Klippel's manual of it gives them, `tdn` that
figure (every gap bin in the band, summed as the mean per bin times the band's gap bins, with the hum as `imd.mtHum`
says), `td`, `even`, `odd` and `noise` read as a stretch's are but over the band and against the tone, gated across the
bands. The bands overlap and don't add up; against one of 31 equal tones a figure reads about 15 dB (10 log 31; 10 log of the count at another density) higher
than against their total, and a band is twice a stretch. `imd.mtRef` (a view setting, Multitone at one level): `All the
tones` (the default) draws `segments` in the Distortion vs frequency view, `Each tone` draws `bands` (with `tdn`
as a thin line), and the readings name the worst of whichever is shown. `hum {dbv, db, pm, lines [{hz, dbv}]}`:
the device's hum, taken out of every bin before the gaps are read (so `td`, `even` and `odd`, the band's and the
stretches', never hold it) and, with `imd.mtHum` `Included`, counted back in `imd`, `noise` and `noiseDbv` and in the
`tdn` and `noise` of the stretch each line lies in. Each multiple of
`noise.mains` up to 3 kHz whose odd bins stand clear of those round it (noise alone passes less than once in 1000
measurements, every multiple counted) is fitted by least squares with the rectangular window's exact kernel, its
frequency searched within 0.5 Hz times the multiple (on a grid of a quarter bin, the deepest dip then refined: the fit's cost has a dip about every 2 bins); `dbv` the lines' total (dBV, null when none stands clear), `db`
against the tones' total, `pm` the fit's own uncertainty of `dbv` (dB, two standard deviations: from the odd bins alone a
line's frequency and level go together), `lines` each line's fitted frequency and level. A line within a few hundredths
of a bin of an even bin falls almost wholly on it, and the odd bins hardly see it: where its own level is wider than 2 dB
either way (two standard deviations) its `dbv` is null and its power is taken as between nothing and twice what the bins
within 2 of it hold (the other lines taken off), the middle of that counted and its half-range added to `pm`. Where `pm`
would then be over 2 dB, `unread` is true: `dbv`, `db` and `pm` are null, and so are `noise` and `noiseDbv` with the hum
counted, and the `tdn` and `noise` of the stretch holding such a line; `imd` (with the hum) is then the gaps' mean power
as they are, the hum in them, and a check says so. The few bins beside a line
where the fit's variance is over 5 % of the noise's are left out of every figure; a stretch that loses product bins that way has `td` null, `even` or `odd` null where it lost bins of that kind, and `hum: true` (its products are summed over the bins they land on, so those on the bins left out would be lost). `humLeft [{hz, lo, hi}]`: lines that
still stand clear after the fit (the mains further off than the search): `hz` the multiple, `lo`, `hi` the stretches its
skirt reaches (64 bins either side), which are marked `hum: true` with `td`, `even` and `odd` null (and `tdn` and
`noise` null with the hum left out) and are left out of the band's `td`, `even` and `odd`; its skirt reaches further, so
`noise`, `noiseDbv` and `imdNoHum` are null (and `imd` with the hum left out), and `imdHum` (and `imd` with the hum
counted) is the gaps' mean power as they are, the line in them, unless such a line (or one whose level isn't known)
lies on or beside a tone's bin: found again within 64 bins of its multiple and fitted on the odd gap bins, where its
power on the tones' bins would leave TD+N more than 1 dB low, `imdHum` (and `imd` with the hum counted) is null and
`humOnTone` true (a -70 dBV line at 61.6 Hz on 32768 points, within half a bin of a tone, read TD+N 20 dB low). Where
TD+N isn't given so (the hum counted), or a line is left in with the hum left out, `imdNotGiven` is `"humOnTone"` or
`"humLeft"` (null otherwise): a third state beside a figure and below the noise, which the summary, the readings, the
tiles, the graph's cursor and the CSV (its step's IMD cells: `not given (…)`) say as not given with the reason, never
as below the noise; that line's `dbv` and the total are then null, and a check
says so. The graph's view `imd.view`
`Distortion against frequency`, `GET /api/v1/results/imd/plot.png?view=mtdist`);
NPR: `npr` (dB, the worst notch), `notches [{hz, npr, ...}]`, `rms`, and `imd` = −`npr` (so sweeps and limits read it as
distortion). A notch read from `bins` bins lies within 1.96 × 4.34 / √`bins` dB of its power 19 times in 20 (one rectangular block): the summary, readings, tiles and graph print a notch's `npr`, and the worst, to 0.1 dB where that is under 1 dB (73 bins or more), else to the whole dB; the results keep two decimals. With `noise.mains` set, the device's hum lines (a line isn't periodic in the block: its skirt fills a notch and reaches the others, from however far off: a -60 dBV line at 50 Hz read the 250 Hz notch 22 dB low) are fitted on the notches' own bins, which hold nothing played, by least squares with the rectangular window's exact kernel. The hum's own fundamental is found first, where some notch holds a line at all, within 1 % of `noise.mains`, on a grid fine enough for each notch's highest multiple in turn: one line on every multiple of a trial fundamental within a notch or one multiple beside it, fitted on the notches' bins, the trial that leaves least, used where those lines stand clear of what is left in a notch (else the nominal; a series on 50.15 Hz, its lines fitted on 50 Hz's multiples, read the 250 Hz notch 22 dB low). On the multiples of that fundamental: those in a notch found and their frequency refined as for Multitone's hum (below), and every other multiple up to 3 kHz (or four notch widths past the notch), in it or outside it, fitted at the multiple on that notch's bins and kept where the fit stands clear of what is left (noise alone passes less than once in 1000 measurements). A line in a notch is taken out of every bin; one outside it only out of that notch's bins, since across a notch the skirts of lines further off are nearly alike and one fitted there may stand for several. What the lines beyond a notch still leave across it is e^(iπk/n) times a function smooth there (its poles lie outside the notch): a polynomial in the bin of order up to 6, each order kept while it stands clear of what is left (and every order where lines beyond the notch were fitted on its bins, since they stand for the series beyond only roughly), is fitted on the notch's bins with the notch's own lines (their frequencies searched again within half a bin) and taken out of that notch. The degrees of freedom the fits take are counted bin by bin, each bin's share of them (the fit's leverage there), off the bins read: they fall mostly beside a line, where the fit is unsure and the bins aren't read (counted as whole bins, a hum series read the 250 Hz notch 1 to 1.5 dB low). A notch with a line taken out is read from all its bins but those where the fit is unsure (`mainsBinsOut` counts them); with none, the bins within 4 of a mains multiple are left out (`mainsBinsOut`, and `nearBins` the notch's bins within 4 of a multiple). Per notch, `humIn` true where a line was taken out of it or found beside it, or the skirts of those beyond were fitted and taken out, `humDbv` the level of the lines in it taken out (dBV; null where none, or only lines outside it, whose fitted level isn't theirs). Where a line still stands (its bins within 4 of a multiple 10 dB over the rest, and clear of them where noise alone passes less than once in 1000 measurements, every notch and channel together, after that; a line the fit left; one sine anywhere in the notch, its frequency searched, standing clear of what is left by the same rate over four trials a bin, such as a line on no multiple; or the other mains' family standing clear in the notch, `humOther`), `nprAtLeast` is true, `humHz` names the multiple (or the line, or the other mains' multiple nearest the notch; `lineAlone` true where it is a line standing on its own, found where it stands, which the fits didn't take: the check, the readings' row, the notch tiles and the graph's notch mark call it a line, not hum, as do a sweep's Worst and Best IMD rows and tiles where any notch a line fills at any step holds one), and `npr` is a bound, read from the bins clear of the multiples with room for their noise (a reading from few bins can lie well under their power: 30 dB is added for one bin, 16 dB for two, under 1 dB for hundreds; the device's NPR lies under the bound less than once in 1000): the NPR is at least that, the hum filling the notch, not distortion; the summary, readings and tiles show it with ">" and a warn check names the line. The channel's `nprAtLeast` and, for sweeps, `imdAtMost` are true where the worst notch is such a bound (the IMD, −NPR, is then at most the figure). The channel's `humOtherMains` is the other nominal (60 for 50, 50 for 60) where its family of lines stands clear in a notch once the set mains' lines are out, two or more of its multiples standing clear on their own (one line near one of its multiples, a -80 dBV line at 1020 Hz with Mains 50, is no family), else null: Mains is set to the wrong one, its hum isn't taken out, the notches it fills are bounds, and a warn check says which mains the hum is on. `humUnknown` is true where fewer than 4 of a notch's bins lie clear of the multiples, but not none of them (250 Hz at 192 kHz on 32768 points: with 50 Hz mains every bin, with 60 Hz all but one): what lies near them can't be tested against the rest, all its bins are read (`mainsBinsOut` 0, unless a line was taken out) and a warn check says hum there can't be told from distortion and names an FFT size that leaves half the notch, and 4 bins, clear. The readings add a row naming, per channel, the notches a hum line was taken out of. `d2`, `d3`, `floor`, `tone1`, `tone2` are null for both.

### IMD, your own pair and the orders read

`imd.std` `Custom` plays `imd.f1` and `imd.f2` at `imd.ratio`:1,
read as `imd.kind` `Sidebands` (f2 ± n·f1, against f2) or `Difference` (k(f2 − f1), and (k+1)f1 − k·f2, (k+1)f2 − k·f1,
against a tone). `imd.maxOrder` (an analysis setting: `Standard`, `RP 120 (to 400 Hz)`, `4 pairs (orders 2–5)`, 2, 3,
5, 7, 9) sets how far up products are read:
`Standard` reads SMPTE to the 13th order (every pair to about ±750 Hz from the low tone as played, as Audio Precision's
SMPTE reads them: the 15th or 16th with a 50 Hz low tone), DIN and
difference tones to the 3rd, and a pair of your own read by sidebands to the 5th; `4 pairs (orders 2–5)` reads orders
2 to 5. `RP 120 (to 400 Hz)` reads SMPTE's pairs to about ±400 Hz, the 10 to 400 Hz SMPTE RP 120-2005 (clause 3)
gives its meter: the 7th order at 60 Hz, the 8th or 9th with a 50 Hz low tone; for any other standard it reads as
`Standard`. Each step and channel
carries `orders {"2": dB, "3": dB, ...}` beside `d2` and `d3`, and `orderBounds {"2": dB, ...}`: what each order is under
when nothing of it is seen (its products' detection thresholds, summed as the reading is; together they make `bound`),
so an order below the noise reads `<` its own bound (the window's tiles and the readings: one `<` an order).

A product is read only where it lies 9 bins of the FFT used (twice the window's lobe, and one) clear of both tones, of
every other product of the orders read, and of the tones' own harmonics (2nd to 10th), 9 bins clear of 0 Hz and under
0.45 × the rate. A difference that comes out below zero is the line at its positive frequency and is read there (600 Hz
+ 1.7 kHz: 2f1 − f2 is the line at 500 Hz); `products[].hz` is never negative. A pair is refused (an error naming the
FFT size that would separate it) when the lower tone (`Sidebands`) or the tones' spacing (`Difference`) is under 9 bins,
since the first products then sit inside a tone's own lobe; and, at one level or against level, when products of two
orders read fall on one line (10 + 15 kHz: f2 − f1 and 2f1 − f2 both at 5 kHz), the error naming the line and the order to
read up to instead. Only a pair of your own can trip either at the FFT sizes offered. Where an order's product lies on a
tone or a tone's harmonic, or out of the band (under 9 bins from 0 Hz, above 0.45 × the rate), and is left out (or, read again with more orders, on another product), `checks` warns that
the order is read from the rest (6.02 dB low added as voltages, 3.01 as powers, where the two are equal) or not read.

Read by sidebands (SMPTE, DIN, or `Custom` with `Sidebands`), each channel also carries `amfm {am, fm, orders}`: the
products split by their phases into an AM part (the high tone's level moving with the low tone) and an FM part (its
phase moving), after Cabot. Each order's pair f2 ± n·f1 is read without a window (the tones sit on bins), turned to the
high tone's phase; the lower sideband is the upper's conjugate for AM and its negative conjugate for FM, so
|u + conj l| is the order's AM depth and |u − conj l| its peak phase swing in radians. `am`, `fm`: dB against the high
tone, the orders with at least one product clear of the noise added as powers (a sideband alone, the other cancelled,
is AM and FM of equal size), null when no order has one;
`orders {"2": {am, fm, amBound, fmBound}, ...}` the same per order. Each part, per order and summed, is tested against
the noise in its own bins (the noise per bin from the median of the clean bins beside the sidebands; under noise alone
a part summed over r orders is chi-squared with 2r degrees of freedom), held to one false part in a thousand
measurements across both parts, the orders and the channels: a part under it is null, and `amBound` or `fmBound` gives
that threshold (dB against the high tone), which the tile and the readings show as "<" it. Otherwise the bound is null. Both are on the scale of `imd` summed as `Voltages`: a device with
only AM reads `am` equal to `imd`. Null for difference tones, DIM and the periodic tests.

Two conventions differ between analyzers, so both are analysis settings, stored with the run and named in its results
(`reference`, `summing`); a run can be read again under another.
- `imd.sum`: how an order's products add. `Voltages` (the default): an order's two products as voltages, the orders
  as powers. For sidebands that is the modulation depth SMPTE RP 120 describes, what QuantAsylum's application does
  from its release 1.198, and what a demodulating analyzer (Audio Precision) reads. `Powers`: every product as a power,
  3.01 dB lower for an equal pair (this app before November 2026, and so a run saved then, which is worked out again with
  it and says so: "Since 0.27.0"; QuantAsylum before 1.198). `AM only (RP120)`: each
  order's AM part from `amfm` (|u + conj l|, the FM part left out, as RP120's demodulator reads), the orders as powers;
  an order counts where its AM part stands over its `orderBounds` entry, which, like `bound`, is then the voltage sum
  of the products' thresholds (a pair added as phasors can reach it). Sidebands only: difference tones under it add as
  powers, and `summing` says so. DIM's nine products always add as powers.
- `imd.ccifRef`: what difference products are read against. `Both, RMS` (the default): √(V1² + V2²), as QuantAsylum's
  ITU test (two tones at −3.01 dBV count as 0 dBV). `Both tones`: V1 + V2, as Audio Precision's DFD (IEC 60268) and REW have it (3.01 dB
  lower). `One tone`: V1 (3.01 dB higher; this app's default before November 2026).

The results also say `kind` and `maxOrder`.

### Multitone crosstalk and SNR

with `imd.mtExtra` `On` (the default), a Multitone at one level is followed by the
multitone on the left output alone, on the right alone (both channels playing only), and a block with nothing playing.
The results add `crosstalk {LR, RL: {f, db, floor, bound, worst {db, hz, bound}, floorWorst}}` (the listening input at each tone
against the driven one, its bin's power less the noise round it, null unless its bin stands about 11.5 dB clear of that noise (the gate for noise alone to count a tone less than once in 1000 measurements, every tone both ways, from the bins round it); `bound` per tone, counted or
not, the most its leak can be: its bin's amplitude with one bin's noise (ten times the expected power) added in phase, rounded
up, since the noise can stand against a leak as well as with it; `worst` the largest of the readings 30 dB or more clear of the
noise (figures) and the other tones' bounds; `bound` true where that largest is a bound, which the leak at every tone is then
under, by some decibels near the noise, and `hz` then the tone that sets it, which is not always where the leak leads (where the
noise is higher there than at the leading tone); `floorWorst` the highest uncounted bound, what every tone is under when none
counts) and per channel `snrSine` (the SNR the sine of `level`, the output's peak, would have: `snr` plus `level` less `rms`) and `snr` (the tones' total over the noise in
the band with the generator off, dB), `noiseOff` (dBV) and `humOff` (dBV, null with none): the hum in that silent block
(the multiples of `noise.mains` that stand clear, as the noise measurement finds them), counted in `noiseOff` and so in
`snr` with `imd.mtHum` `Included`, taken out of them with `Left out`, as it is in the gaps with the tones playing.

- `imd.mtDensity` (Multitone): tones to an octave, `3` (the default: 31 tones, the signal played before the setting, bit
  for bit), `6` (61) or `12` (121), 20 Hz to 20 kHz. Three is the usual minimum for a sparse multitone (Klippel's manual
  for IEC 60268-21's multi-tone distortion: at least 3 to an octave, better 12). Every tone stays on a bin twice an odd
  number, equal in level, Newman phases; at the same level (a peak) each of more tones plays lower and the RMS follows
  the crest factor, which `crestDb` gives, and the load's rating and the ceilings are held to the signal as played.
  Neighbouring tones are 4 bins apart at the least: where the bins put a tone's target at or below the tone before (at
  48 kHz: never at 3, an FFT under 64k at 6, under 128k at 12) the lowest tones fall in equal steps of 4 bins, and a check says
  up to where and the FFT size that keeps the spacing. The
  gates on `td`, `even`, `odd` and the stretches count every stretch, so their false-alarm rate holds at any density. A
  run setting: stored in the run's plan, so a run is read again as it was played.
- `imd.mtHum` (Multitone): `Included` (the default) or `Left out`, whether the device's hum lines count in TD+N, the
  noise read with the tones playing and the SNR. Included, as THD+N counts everything but the tone inside its band and
  as other analyzers' multitone TD+N does: the figure to compare with them. Excluded: for hum from the bench (a ground
  loop, an unshielded jig) rather than the device, like a stated high-pass filter on a THD+N reading. An analysis
  setting: a run is read again under the other. In a sweep the steps read as it runs (its stop) follow it, as does the
  generator-off floor line (its hum lines fitted as in the reading, and counted or taken out as there). A limit's verdict on a Multitone names
  it in `qualifier` (`TD+N, hum included` or `TD+N, hum left out`).

### DIM (dynamic intermodulation)

`imd.std` `DIM30` or `DIM100` plays a 3.15 kHz square wave, rolled off by one pole at
30 or 100 kHz and built from its odd harmonics below 0.45 × the rate, with a 15 kHz sine a quarter of its size (4:1
peak to peak), and reads the nine products `|15 kHz − k × 3.15 kHz|`, k = 1..9 (0.75 to 13.35 kHz), summed, against the
15 kHz sine (after IEC 60268-3). It needs a sample rate of 96 kHz or more and refuses otherwise. `kind` reads `DIM`,
`reference` `the 15 kHz sine`; `tone1` is the square's fundamental, `tone2` the sine; `orders` (and `d2`, `d3`) hold them by
their true order, each summed as powers: `"2"` the five with k odd (the sine against one of the square's odd harmonics,
second order), `"3"` the four with k even (the sine against two of them, third order); `products` lists all nine. At one level or against level, not against frequency.

### IMD against frequency

`imd.mode` `Frequency` holds the level (`level`, or `outV`/`outW`) and moves the
tones through `imd.fStart`..`imd.fStop` (`imd.fPts`): a difference pair keeps its spacing and steps its centre, a
sideband pair keeps its low tone and steps the upper one; points whose tones or products leave the band are left out,
and where a product of the orders read would lie on a tone, a tone's harmonic or another product (within 9 bins), the
upper tone is moved by whole bins (20 at most) until none does, or the point is left out.
Each step then carries `f` (where it is drawn), `f1`, `f2`; the results' `mode` is `Frequency`, the channels add
`worstAt`, and the noise-floor trace (`floorOff`) is read where each step's own products fall. Two tones only.

A swept pair (`Sweep` or `Frequency`, two tones) proves each step held both its tones before it is kept, as a stepped
sweep's point does (see the stepped sweeps): either tone may be the strongest line, each must stand clear of the noise
where the gain so far says it should, and against frequency each must be near the level that gain leads to expect. A
step that fails is played again with 0.5 s more of the pair ahead of the block, and kept as a stepped sweep's point is
(the second block holds both tones, or both blocks read them alike); `retaken` lists those kept (dBV for `Sweep`, the
frequency a step is drawn at for `Frequency`) and `missing: [{f, dbv, why}]` those left out (`f` the frequency drawn
at, or the upper tone in a level sweep; `target` too where the level is set at the output). A multitone, NPR and DIM's square aren't a pair of tones to
prove, and `Single` isn't a sweep: their lists stay empty.

### Averaging

`thd.avgType` and `noise.avgType` `Exponential` weight the blocks (1 − 1/N)^age, N = `avg`: a running
average; live mode then keeps 4 N blocks. `averages` in the results stays the number of blocks used.

Level & distortion's and Noise & hum's results carry `overlapPct`, `effectiveAverages` and `blocksAveraged`: the
overlap of the blocks the noise readings' power average was taken from (percent of a block), the effective number of
averages (how many independent blocks would scatter as little: Welch's count from the window's own overlap
correlation, `qa403.measure.effective_averages_of`, weighted as an exponential average weighs its blocks) and the
blocks it holds. Live blocks at the Faster hop overlap (at 32,768 points and 48 kHz, 12,000 frames apart: 63.4 %);
a run's blocks are each their own capture, `overlapPct` 0 and `effectiveAverages` the number set (less, with
Exponential). The noise statistics (floors, gates, the density's median) use that number. Where neighbouring blocks
of a record overlap unevenly (live blocks with some dropped: starts 0, h, h + N, h + 2N), the two results also carry
`overlapRangePct`, [least, most], the percent the closest and the farthest neighbours overlap by; it is absent
wherever the blocks are evenly spaced. The readings then print the overlap as that range, "0–87.5 %: 2.84 averages
in effect, of 4 blocks", not "0 %, each block its own capture". The noise method of
Frequency response carries the same per channel, `channels.{L,R}.{averages, overlapPct, effectiveAverages}`: its
Hann blocks overlap by half (2 blocks are 1.946 in effect), its periodic noise's periods none. The readings print
them in the row "Blocks' overlap, and the averages in effect". There is no overlap setting.

### The window's costs and its leakage

Level & distortion's and Noise & hum's results carry `windowCosts {window, n, mainLobeBins, enbwBins, betweenBinsDb,
highestSideLobeDb, sideLobeAtBins, worstInBinDb}`: what the window the readings were read through costs at the
transform length the run used (in Level & distortion that is Hann where the window chosen leaks too far, as each
channel's `noiseWindow` says; the result's `window` stays the one chosen),
computed from the window as applied (`qa403.measure.window_costs`): the main lobe's width between its first minima,
the noise bandwidth, what a tone half-way between two bins reads against one on a bin, the peak sidelobe level and
where it is (bins from the tone), and the largest departure anywhere within half a bin.

Per channel `leakLimited` is null, or the leakage message: `{readings, window, toneHz, leakDbc, floorDbc, per,
marginDb, each, text}`. The largest tone (Level & distortion: the fundamental at its fitted frequency; Noise & hum: the
strongest peak in the band, where one stands clear of the noise) leaks into the bins a reading takes through the
window it was read through, at that spectrum's length, the tone's mirror image at minus its frequency with it and, where
one block was read, its fitted phase; where that leak stands over the floor read in those bins less `marginDb` (10 dB),
the reading is "limited by the window's leakage". A reading that sums its bins (`thdn`, `hiss`) is tested on the leak
summed over them against the floor summed over them (`per: "band"`); the others bin by bin (`per: "bin"`): a harmonic
over the bins it was summed over against the floor read beside it, a density point over its third of an octave.
Noise & hum's hiss is tested only where the tone is a mains line it leaves out: a tone in the hiss is in it whole,
leakage and all. `readings` names them: `thdn`, `H2` to `H20`, `density:100`, `density:1000`, `density:10000` and
Noise & hum's `hiss`; `each` gives every one's `{leakDbc, floorDbc, per}` and `leakDbc`, `floorDbc`, `per` the most
limited one's (the largest leak over its floor): dB under the tone, a bin or summed over the reading's bins.
Each listed harmonic carries `leakLimited` too, true or false. It is a flag: no reading changes. The readings print it
in the row "Limited by the window's leakage".

### Verdicts

`{metric, limit, values {L, R}, pass, perChannel, atLeast, under}` against `settings.limits` (`under`: the band, weighting, averaging and detector the figure was made under, and `qualifier`, those in words to show beside the metric: a limit is comparable only under the same; `atLeast`: true where the limit is the least the figure may be, as for SNR, false where it is the most): THD+N at most
(`thd`), deviation from 1 kHz within ± (`fr`), noise at most (`noise`), worst THD+N (`tvf`), worst THD+N from −20 to
0 dBV (`tvl`; over the whole sweep when no step lies there; set at the output, every step short of one that stopped
it; `metric` names which), a square's overshoot at most (`wave`; a triangle
has none), IMD at most (`imd`), worst crosstalk at most (`xtalk`), the largest peak at most (`pop`), wow and flutter at
most as `wf.standard` quotes it (`wf`), none for the others. A Level & distortion or Noise & hum run whose input clipped
(`overloaded` true) has no verdict (`null`, never a pass, a sequence step on it neither passed nor failed) and no limit on
its readings is read (`state` `not read`): its figures are the analyzer's clipped input, not the device's. A played
channel that read nothing (`noSignal` true on it: an input not connected) is not judged: `unsure {L, R}` gives the words
("R: nothing came back on it, so R is not judged."), and a pass on the other channel is that channel's only ("PASS on L",
as for an IMD or Crosstalk channel not judged); with none read, there is no verdict. An IMD sweep goes by
its steps: a channel with none of the signal on it at some steps only (`noSignalSteps`) fails where the steps read are
already over the limit (its value then in `lowerBound`), and is otherwise not judged ("R: none of the signal played was
on this input at 1 of 5 steps, so the sweep's worst isn't known and R is not judged."), never passed on the steps read
alone; "nothing came back" is said only where no step read. Verdicts are always worked out (but for a sequence step that leaves its limit to the project
while `limits.on` was false when the run started: it has none), and each carries `limitsOn`: whether `limits.on` was true when it was
graded. The window shows a verdict on the graph's head and the tiles while `limits.on` is true, and the runs list, the
film strip and a report's tally of runs leave out a verdict whose `limitsOn` is false; a film-strip card and a report as
measured keep a verdict graded with limits on after they are turned off. A sequence step graded with `limitsOn` false (one
taking the project's limit while limits are off as the run starts) has no verdict in its sequence run: its `pass` is `null`, its run's
`passed` and `failed`, its card and its line in a report count it neither way, and its `onFail: stop` doesn't stop there.
A response's verdict (`fr`) also has `within {L, R}`: each channel's `{lo, hi}`, the frequencies out to which, either
side of the reference, it stays within the limit, each `{hz, beyond}` (`beyond` true when it is still inside at the
sweep's end, `hz` then the sweep's end); `null` for a channel where no such band can be read (one already outside
the limit beside the reference). With `fr.ref` `Right input` the verdict judges the device alone: `values`,
`perChannel` and `within` have only `L`, read of L over R (the graph's `rel` series); channel R, the reference itself
against the generator, isn't judged. A response's limit curve (`curve` below) is held against L over R the same way.

### A device's input impedance

`zout.side` `Input` turns the two-pass measurement to the DUT input: one pass direct, a stop (`prompt {step:
"series", rs}`, the outputs off) for a resistor of `zout.rs` ohms to be put in series with each generator leg that
plays, then the same pass again. Read at the device's output, the fall gives the input's impedance: `(Rs·r)/(1 − r)`
less the analyzer's own 100 Ω a leg, `r` the second pass over the first, at each frequency. The result has `side`
`input`, `rs`, `rsTotal` (both legs of a balanced connection), `sourceOhms`, `ends {lo, hi}` (the series' first and last
tones as set, as for the output: 25 Hz and 16 kHz for `ISO`), and per channel `zLo` and `zHi` (|Z| at those two tones:
the readings and the window name them for `ends`), `z20`, `z1k`, `z20k` (`null` where no tone lies within 5 % of it),
`worst` (here the lowest) and `worstAt`, `rp` and `cpPf` (the best-fitting resistance with a capacitance across it,
ohms and picofarads) and `change1k`; `graph` as for the output (`mag`, `phase`, `r`, `x`). A fall under 0.05 dB or over
26 dB brings a check saying the resistor is the wrong size, or was never put in. The page is titled Output & input
impedance; `side` `Output` (the default) is the measurement between two loads, as before.

### The response into a loudspeaker

- `zout.spk`: `Off`, `Simulated 8 Ω`, `Simulated 4 Ω` (a generic two-way) or `Imported` (the project's own). With one
  chosen, an Output impedance result also carries `speaker {name, refHz, which, covered}`, per channel `spk {min,
  minAt, max, maxAt, span, dividerSpan}` and `graph.L|R.spk` and `spkDivider` (dB against its value at `refHz`) with
  `graph.spkZ` (the loudspeaker's |Z| at the sweep's frequencies): the response the measured output impedance gives
  into that loudspeaker, Zs ÷ (Zs + Zout). `refHz` is 1 kHz, or the nearest frequency both the sweep and an imported
  curve reach when 1 kHz lies outside either (a `warn` check then names it, and the readings, the tile, the graph and
  the report say "against" that frequency). An imported curve is known only between its first and last points: tones
  more than 5 % beyond them are left out (null in `graph.L|R.spk`, `spkDivider` and `graph.spkZ`, and out of `min`,
  `max`, `span` and `dividerSpan`), and a `warn` check names the range the curve covers and how many tones lie
  outside it; with none inside it there is no prediction (`speaker` null). `covered` is `[first, last]` Hz of the
  tones predicted (every tone for a simulated loudspeaker). No loudspeaker is connected; it is worked out, and worked
  out again when the choice changes (`zout.show` `Into a loudspeaker` graphs it).
- `GET /api/v1/speaker`: `{speaker: {name, points: [[Hz, ohms, degrees]]} | null}`. `PUT /api/v1/speaker` sets the
  project's own from `{points}`, `{path}` (a ZMA-style text file: frequency, ohms, degrees on each line) or `{run}` (an
  Impedance run of this project), with `{name?}`; 400 `bad_curve` when it isn't one. `DELETE` removes it.

### Limits on any reading, and limit curves

Each measurement has one limit of its own (`settings.limits`). A project can hold more, beside its settings:

- `GET /api/v1/limits`: `{rules, curves}`.
- `PUT /api/v1/limits/rules` `{rules: [{meas, reading, channel?, min?, max?, margin?}]}` replaces the rules. `reading` is
  a reading's name as the readings table gives it (`GET /api/v1/results/{m}/readings`: "Gain", "Output at 1 % THD+N",
  "|Z| at 1 kHz"); a Noise & hum rule naming the bare "SNR" (saved from before that row was named with its reference,
  "SNR re 6 dBV") grades the row "SNR re …" whatever its reference, never the one re rated output (a rule saved under a row's name before 0.24.0, "SNR against 6 dBV", "Channel match, R−L", reads the same row by its name today); `channel` `LR` (default), `L` or `R`; `min` and `max` in the reading's own unit, either or both;
  `margin`: a reading that passes by less than this is marginal. 400 `bad_limit` says what is wrong. Since 0.31.0 a
  rule (here, in `PATCH`, and in a setup or template's `moreLimits` alike; a preset saves a measurement's own limit
  alone, and a sequence's step its own `limit`, never rules) may hold two more members, to name its row more
  exactly than its name does: `under`, the names of the rows a
  sub-row sits under, outermost first (the sub-row's own name without the spaces it is indented by: `{reading: "sample
  peak", under: ["Peak, true (between samples)"]}`), and `nth`, which of the rows of its name under the same rows it is,
  from 0, counted in the order the readings table gives the rows, where a result shows that name more than once under
  the same rows (Maximum output's "re rated output" under "Gain there" and under "Dynamic headroom" has `under` each).
  A rule with either reads that row alone, by the raw value behind it: a row with none (the burst's "re rated output",
  a converter's rows) is not read for such a rule, never judged on its rounded text. A rule without them reads as
  before: the row of its name at the top level, the last of them where a result shows that name more than once; a rule
  saved naming a sub-row ("  sample peak", its spaces taken off when saved) reads nothing, as it always has. `PUT` still
  replaces the whole list (a program that wants one edit uses `PATCH`). `GET /api/v1/results/{m}/readings` gives
  `places`, one per row as the rows are shown: the `{reading, under?, nth?}` a rule holds for that row, worked out
  from the rows grading reads (the page's units and external gain aside); null for a row grading never finds (a level
  "in V" row under it), a person's typed words, or a sub-row or repeated name with no raw value behind it. A verdict, the
  presentation's `grade.rules` and the report name a rule with `under` or `nth` by its place, as the window's list does
  ("Peak, true (between samples) · sample peak", "THD+N at 1 kHz · 2").
- `PATCH /api/v1/limits/rules` `{index?, was?, rule?}` (since 0.31.0) makes one edit to the rules as they stand: `{rule}`
  adds it; `{index, was, rule}` changes the rule that was `was` (as you last read it) into `rule`, at `index` where it
  still stands there, else wherever it alone stands now; `rule` null removes it. Where no rule is `was` any more
  (changed or removed meanwhile), 409 `limit_changed` and nothing changes, so two quick edits never lose the first.
  Only an explicit `rule: null` removes: an edit with `was` and no `rule` member is 400 `bad_limit`, as is a `was`
  whose `under` is not a list. Two exactly equal rules are the same rule: an edit of one of them may be made to either.
  `project` (optional): the path of the project the edit was made in, as the state names it; where another project is
  open by the time it arrives, 409 `project_changed` and nothing changes (the window sends it with every edit). An edit
  that names none is made in the project open. The Python client's `edit_limit_rule` sends `rule` only where it is
  given (an explicit `None` removes).
  A change of the rules or a curve is written into the project before it is made: one the file can't take is 500
  `not_saved`, nothing changed.
  The answer is `GET /api/v1/limits`'s. The window makes every change to a limit on a reading this way.
- `PUT /api/v1/limits/curve/{m}` (`fr` or `tvf`) `{name?, points: [[Hz, lowest, highest], ...]}` (or `{path}` to a text file of such
  lines: Hz, lowest, highest, separated by spaces, tabs, commas or semicolons, a dash for an open side; A file written with decimal commas (`31,5;-39,4`: no decimal point in the file, the fields separated by semicolons, tabs or spaces) is read as such; cells in double quotes are read (a quoted number with a comma inside it is refused, as for the correction curve); a file with decimal points on some lines and decimal commas on others (as for the correction curve, where it shows; a decimal comma that keeps a comma-separated line's number of fields is read as a separator, as there), or a line holding more numbers than three, is refused, naming the line, rather than read as other numbers (400 `bad_limit`)) sets a curve the frequency
  response must stay between, in dB against its gain at the reference frequency, straight lines between points on a
  log frequency scale. For `tvf` only the highest counts: the most THD+N may be, frequency by frequency. `DELETE` removes it;
  a `PUT` with neither a points list nor a path is 400 `bad_limit`, and the curve set stays. A change to the rules or a
  curve raises `state.stamps` of each measurement on show whose verdict it can change.
- A `verdict` then carries, beside the measurement's own (`metric`, `limit`, `values`): `own` (the measurement's own
  limit alone: true, false, or null without one), `more` (each rule: `{meas, reading, channel, min, max, margin, values
  {L|R}, unit, passes {L|R}, marginal {L|R}, by {L|R}, bounds {L|R}, ok, state}`, state `pass`, `marginal`, `fail` or
  `not read`; `ok` true when every channel read passes, `null` when nothing was read; `bounds` true for a channel whose
  reading was a bound that settles the rule: under the noise, `< −95 dB`, an at-most rule, or `> 48.9 dB` (an NPR a hum
  line fills) an at-least one; a bound on the other side of its rule, or under a rule with both ends, settles nothing and
  that channel isn't read for it; a rule grades only the channels the
  measurement's own limit grades, those that played (every channel for noise, pop and wow & flutter; `L` alone for a
  response read against the right input), so a channel that did not play is left out of `values` and fails nothing), `curve` (`{name, pass, channels {L|R:
  {pass, by, at, points, covered {from, to}, whole, ungraded?, used?, usedAt?}}, from, to, whole, ungraded?}`: the least
  room left inside the curve, dB, negative when outside, and where; `from` and `to` the curve's first and last
  frequencies; `covered` the first and last frequencies of the run graded against it (a stepped sweep's steps are
  graded, and `at` and `covered` given, at the frequencies they were set to: the step set at 20 Hz, played 17.6 Hz
  bin-centred, is held to the curve at 20 Hz); `ungraded` (a stepped sweep's curve, each channel and the curve as a
  whole) the set frequencies inside the curve's span whose THD+N is a dash (too few FFT bins up, or nothing read):
  not judged, so the channel and the curve are not read in full (`pass` null) and the window, the graph's head, a
  report and the CLI's verdict lines name them (`not judged at 20 Hz: no THD+N reading there`); a channel whose every
  step inside the span is a dash is listed with `points` 0 and `by`, `at` and `covered` null, so a curve set over steps
  that all read a dash is not read in full rather than left out of the verdict; `whole` true when the run's points graded against the curve reach both of its ends, to within the run's
  own point spacing there, at least a sixth of an octave and at most a third, so a third-octave sweep from 25 Hz reaches
  a curve from 20 Hz, and a sweep of 200 Hz and 5 kHz alone, or one step an octave from 31.5 Hz, does not. A channel outside the curve anywhere it was graded has `pass` false;
  one inside it everywhere graded has `pass` true only when `whole` and no step of it is `ungraded`, else `null`: not
  read in full, the run never measured the rest of the curve. The curve's `pass`: false when a channel's is, else `null`
  when one isn't read in full, else true) and `marginal`; `pass` is all of them together, and a curve not read in full is no pass: a 500 Hz to 5 kHz sweep
  against a curve from 20 Hz to 20 kHz has `pass` false and its curve `pass` null, and the window says `covered 532.7 Hz
  to 4.78 kHz of 20 Hz to 20 kHz` and `not read in full` (a report: `FAIL: the limit curve, not read in full: covered
  533 Hz to 4.78 kHz of 20 Hz to 20 kHz`). A response's curve (`fr`) is a tolerance about the reference, 0 dB: `used` is the largest share of it the
  response uses, and `usedAt` where. Where a point's band is plainly about the reference (centred on it, ±0.5; closed
  at it on one side, +0 / −1; or open on one side) the share is measured toward the side the response lies on, from
  the reference, so under +0 / −1 dB −0.6 dB is 0.6 used and a reading at the reference uses none, whichever side is
  closed; open sides use none. Where the band holds the reference off-centre with both lines away from it (+0.5 / −3 dB
  as a specification states it, or ±0.5 dB about a good unit's response as "From this run" makes one: [−0.9, +0.1]
  where it read −0.4 dB) the curve doesn't say its nominal, and the share is the smaller of the one from the reference
  and the one from the band's centre (the distance over the half-width): a flat unit under +0.5 / −3 dB uses none of
  it, a unit 0.3 dB under the good one of the run-made curve 0.6, one 0.08 dB from its lower line 0.84. A side under
  0.2 dB from the reference has no marginal band: a reading on it uses none of the band there. A line within 0.01 dB of
  the reference is at it. A point whose lines don't hold the reference (a stopband, a lifted window), a band about the
  reference narrower than 0.2 dB on the reading's side, and a reading that isn't a number aren't measured (`used` null
  when no point is). A report grades a pass with more than 0.75 used
  as marginal. `marginalOff: true` (with `marginal` false, and each rule's `state` pass where it would read marginal) on
  the verdict of a sequence step marked `marginal: false`. With no rule or curve for a measurement its verdict is as before.
  A rule whose reading a run doesn't have fails nothing and passes nothing: on a measurement with no limit of its own
  (the signal generator, output impedance, maximum output, CMRR, impedance, a trend), a run none of whose rules was read
  and with no curve has no verdict (`null`), as with no limit at all, and is not judged in the runs list, the log or a
  report; the window marks such a rule `not read`. They travel with a setup file and are saved with each run's settings.

## Live mode

Level & distortion and Noise & hum can run live: the analyzer streams without a break, the generator plays
continuously, and every block is analysed as a run would be, averaged over the last `avg` blocks.

- `POST /api/v1/live/start` `{measurement: "thd"|"noise"}`; needs the hookup for a tone. Block size is the
  measurement's `fft`. With `dac.source` `"Audio device"` or `"Test files"` live mode isn't offered yet: `409
  dac_live_not_offered`, before anything plays (and live already running stops when such a source is chosen).
- `GET /api/v1/live/latest?after=SEQ` → `{latest: results | null}`: the newest result if its `live.seq` is above
  `SEQ`. Each result is a full `thd` or `noise` result plus `live {seq, index, averaged, of, segment}` and `verdict`.
  After a stop, the view held (below), its `live` with `stopped: true`, `at` and `why`.
- `POST /api/v1/live/keep`: save the current average as a run (film strip, on show), analysed as a single run is:
  `extDb` (the path's gain before IN L and IN R) and the block's `graph.spectrogram` included. After a stop, it saves
  the view held instead (below); with neither, `409 nothing_live`.
- A setting changed while live acts at once: `liveSettle` from the next change at the outputs; `fft`, `wave`,
  `liveHop`, `round` and the analyzer's settings restart the stream.
- `POST /api/v1/live/stop`.

To record what the inputs hear in one piece, use `POST /api/v1/capture` (below). `POST /api/v1/live/record` writes
only the blocks that live mode analyses, one after another.

**Freeze on stop.** When live ends for any reason (`/live/stop`, `/outputs/off`, the hookup withdrawn or lapsing, a
settings change that stops it, the sample rate or the analyzer changing, connecting or disconnecting, an error), the
stream stops and the outputs fall silent as before, and its last view is held: state's `live` is `null` (nothing
streams; `analyzer.outputOn` and the quit question don't count it), and state's `liveFrozen` is `{measurement, id, seq,
at, why, canKeep}`: the session's number, the `seq` of its last result, when it stopped (local time, ISO), and why in
the app's words (`"Stopped"` for `/live/stop`; else the reason the app gave, such as `the hookup was withdrawn`, `the
outputs were turned off` or the PATCH reply's `liveStopped`; a session that had failed gives its `live.error`).
`GET /live/latest` returns that last result and verdict as they were: a settings change doesn't analyse or grade it
again (`changes` for its measurement lists every change since it stopped under `run`, and `POST /settings/revert`
`{kind: "run"}` puts them back). `POST /live/keep` stores it as a run exactly as Save while live does, analysed with
the settings it stopped with, puts it on show and lets the view go. The view also goes when a job, a sequence, a path or
relock measurement or live starts, when a run of its measurement is opened (`POST /runs/{id}/open`), when the project
is closed or another opened, and at quitting. A session stopped before it analysed a block holds nothing.
- `POST /api/v1/outputs/off`: silence the analyzer, whatever is playing. A running job is cancelled (the outputs
  disarmed at once, as `POST /api/v1/jobs/{id}/cancel` does too: a stream fades out there and then, and nothing more
  is played, but a single recording already under way plays out to its end, as long as its settings make it: 65536
  frames are 1.4 s at 48 kHz, Level & distortion at `fft` 1048576 with 4 averages is one recording of 87 s, a
  Frequency response by noise up to about three minutes; the job ends `cancelled` when it has, a
  Repeat `done`), live stops, and so does the tone kept between runs (`analyzer.idle` `Keep playing`). That tone also
  stops when `analyzer.idle` goes back to `Off`, when Level & distortion's signal, frequency or level changes, and when
  the hookup lapses or is withdrawn. A relock being measured (`POST /analyzer/relock`) stops too, that call answering 409 `relock_stopped`. Returns `{job, live, idle, relock, outputOn}`: what it stopped (`relock` true when it stopped the relock's tone) and what still plays: a recording under way plays out, and `outputOn` names it (`measuring · <title>`) until it has ended. Safe to call when nothing
  plays.

While live, settings act at once: a new level ramps over 10 ms, a new frequency fades out and back in, a range change
pauses the stream for a moment, an analysis setting is applied to the next result (or at once, under a new `seq`).
A new `fft`, `liveHop`, signal (`thd.wave`) or Round to FFT bin (`thd.round`) restarts live, so the tone plays on a bin or
exactly as typed as the settings say; a tone played as typed falls between bins and is read by resampling it
(`thd.fit`), as a single run reads it, each block of the average resampled once (at the largest FFT sizes live then
updates less often than on a bin). The average restarts whenever the tone or the range changes. A change of wiring, channels, what's connected or its load
stops live, as does any other change the hookup check covers (the attenuator after the outputs, the gain before the
inputs, a raised ceiling); and live never starts a tone without the hookup confirmed for the settings it restarts with
(a listen-only Level & distortion turned to a sine, say). A change that connects the analyzer again (`analyzer.rate`,
`analyzer.demo`, `analyzer.demoDevice`) stops live too, and it isn't started again at the new rate: start it again.
`liveStopped` in the PATCH reply says why, and so do the state's `error` (`Continuous mode stopped: …`; before 0.43.0 `Live stopped: …`) and the log. State's `live`
has `blocks`, `dropped` and `underruns`.

Set at the output, live probes first (single acquisitions, a second or two) and then streams at the level it found:
state's `live.probing` says what it is doing until then, and `live.drive` is the probe's record once streaming. A new
target, frequency or `drive` probes again; a failed probe stops live with `live.error` and the outputs silent.

## Recording the inputs in one piece

Since 0.63.0. `POST /api/v1/capture` `{seconds, range?, fill?}` records both inputs to a WAV file in one piece while the
analyzer only listens. Every frame that the analyzer delivers is written to the file. Nothing is analysed during the
recording, so analysis cannot cause gaps.

- `seconds`: 0.5 to 600.
- `range`: the input range for the recording, in dBV (0, 6, 12, 18, 24, 30, 36 or 42). If you leave it out, the current
  input range is used (`inputRange` in `GET /status`). The range is fixed for the whole recording and put back afterwards.
- `fill`: `true` to write zeros also for losses that are only estimated from the arrival times of the transfers. The
  default is `false`. See [What `lost` shows](#what-lost-shows).

**When it may start.** The conditions are the same as for live mode when it only listens. A project must be open (409
`no_project`), and the analyzer must be connected (409 `not_connected`) at the sample rate set in `analyzer.rate` (409
`rate_mismatch`). No job, test sequence or relock measurement may be running (409 `busy`), and `dac.source` must not be a
digital source (409 `dac_live_not_offered`). No hookup confirmation is needed, because nothing plays. Live mode and the
tone kept between runs stop first, as they do for a run, and the outputs are sent only zeros. After the recording, as
after a Noise & hum run, the tone kept between runs does not start again until the next Level & distortion run. The
settings and the hookup's confirmation are not changed.

**The answer** (202) describes the current state of the recording. `GET /state` has the same object in its `capture`
field, during the recording and afterwards:

| Field | What |
|---|---|
| `path` | The file, in the project's `recordings/`, named `<date>_<time>_inputs.wav` (with `-2`, `-3` and so on before `.wav` if that name is taken); `null` if it ended with nothing recorded |
| `seconds`, `of` | The seconds written so far, and the seconds requested |
| `done` | True once the file is closed |
| `closing` | True from the end of the recording until the file is closed, while the last data is written to the disk |
| `why` | If it ended before `of`, the cause (`"Stopped"` for a stop); else `null` |
| `warning` | What went wrong after the last frame (for example, the input range could not be put back), or `null` |
| `lost` | The places where frames are missing or may be missing, in the order of the file; `[]` if none were found. See [What `lost` shows](#what-lost-shows) |
| `lostBefore` | The same for losses found before frame 0. `frame` is negative, counted back from frame 0. The file has no zeros for these losses. If `frame` plus `placeWithinFrames` is above 0, the first frames of the file (up to that number) can be from before the loss |
| `startedAt` | The computer's clock time of frame 0: ISO 8601 in UTC, with milliseconds; `null` until frame 0 has arrived |
| `frames`, `rate`, `inputRange` | The frames written, the sample rate, and the input range in dBV |
| `job` | The id of its job |

The file has the form that `POST /live/record` writes: two channels, 32-bit float, 1.0 = 1 V at the device, at the
analyzer's sample rate, 384 kHz included where that is offered. Frame 0 is recorded a little after the call: after 43 ms
of lead-in and, if the input range changed, after the time for the inputs to settle (`settleS`). After a change of sample
rate, the recording first waits for the clock to settle, as a run does.

**It runs as a job** (`kind` `"capture"`). Other jobs, live mode, and changes of the analyzer or the project are refused
with 409 `busy` until it ends. `POST /api/v1/capture/stop` ends the recording and answers once the file is closed. If this
takes more than 10 s, the answer has `done` false and `closing` true, and `GET /state` shows the same until the file is
closed. If nothing is recording, the answer is 409 `not_recording`. `POST /jobs/{id}/cancel`, `POST /outputs/off`, Stop in
the window and withdrawal of the hookup also end the recording. In every case, what was recorded is saved.

**An input past its limit ends it.** The limit is the same as for a run (40 V peak, item 3 of the rules). Every sample
from both inputs is checked, including those before frame 0 and after the last frame. If a sample exceeds the limit, the
recording ends and the hookup is withdrawn. The file has everything recorded before that block, and `why` gives the
reading. If the reading came after the last frame, the file is complete and `warning` gives the reading. If an input
exceeds the limit again before the hookup is confirmed, the log and the window's warning (`alerts.inputLimit`) report it
again. Live mode that only listens does not check this limit. On ranges below +30 dBV the inputs clip before they read
that much.

**If something fails**, the file is closed and what was recorded can be read. The input range is put back.

- If the disk is full, the file has every complete frame that fitted, and `why` says that the file could not be written.
  The length in the file's header is updated with every write.
- If you quit the app, it waits up to 10 s for the file to be written. If the file is not complete by then, the part
  already written can still be read.
- If the input range cannot be put back or the analyzer's stream cannot be stopped, `warning` says so and the job is
  `failed`. The app then treats the analyzer as not connected and withdraws the hookup, as when the analyzer is unplugged.
  Connect the analyzer again to restart it.

### What `lost` shows

Frame n was taken n / `rate` seconds after frame 0, except where an entry in `lost` changes that. An entry has these
fields:

| Field | What |
|---|---|
| `frame` | The place in the file |
| `frames` | The number of frames that are missing or may be missing; `null` if the app cannot tell |
| `cause` | `"short"`, `"writer"`, `"stream"` or `"unsettled"` |
| `estimated` | False if the missing frames were counted. True if the entry is based only on when the transfers arrived |
| `filled` | True if the file has zeros of the same length at `frame`. False if no zeros were written |
| `withinFrames` | The uncertainty of `frames`, in frames: 0 if the frames were counted, `null` for `"unsettled"` |
| `placeWithinFrames` | The uncertainty of `frame`, in frames: 0 if the frames were counted |

**Counted losses.** The file always has zeros in place of these frames, so the time after them is still right.

- `"short"`: a transfer from the analyzer came back short. `frames` is the number of frames missing from it. The app
  assumes that the next transfer begins where a complete one would have ended. This has not been verified on a real
  analyzer.
- `"writer"`: the disk fell behind by more than 64 MB (43 s at 192 kHz). The blocks left out are counted.

**Estimated losses.** The arrival times suggest these. No count confirms them.

- `"stream"`: from `frame` on, every transfer arrived late by the same amount, for the rest of the recording or for at least
  5 s. `frames` is that amount, in frames. There are two possible reasons. The analyzer may have lost that many frames. Or
  nothing was lost, and the computer has been noticing the transfers late since then. The arrival times are the same in
  both cases.
- `"unsettled"`: the transfers arrived late, but never by a steady amount. The arrival times therefore show nothing about
  this part of the recording, and `frames` is `null`. The part begins at `frame` and is `placeWithinFrames` frames long.

By default, no zeros are written for an estimated loss, and the audio is saved as it arrived (`filled` false). If you send
`"fill": true`, zeros are written at `frame` for each `"stream"` entry (`filled` true), unless its `frames` is `null`. What
this means for the audio after `frame` depends on whether frames were really lost:

| | Frames were lost | Nothing was lost |
|---|---|---|
| `filled` false | It is in the file `frames` earlier than its time | Its time is right |
| `filled` true | Its time is right to within `withinFrames` frames | It is in the file `frames` later than its time |

If there are several such entries, these differences add up. `withinFrames` is only the uncertainty of the length. It does
not say which of the two cases is true.

`placeWithinFrames` is needed because a loss can be anywhere within a transfer. The loss is at most that many frames before
or after `frame`. The value is never less than one transfer of 2048 frames (11 ms at 192 kHz), and it is larger if the
computer was busy at that moment or if several transfers just before `frame` came back short. Audio this close to `frame` (or to either end of the zeros) can be from before or after the loss. If
several losses follow each other within a few transfers, they can share one entry. `frames` is then their total length, and
`placeWithinFrames` covers all of them.

**How the arrival times are used.** The analyzer has no counter of its samples that the app can read. The app therefore
notes when each transfer arrives. A transfer cannot arrive before its frames have been sampled, so the earliest arrival
times lie on a straight line. A busy computer makes some transfers late, but usually only for a short time. If every
transfer after a certain point is late by the same amount for 5 s, or until the recording ends, the app reports that amount
as the length of a loss. `withinFrames` is calculated from the scatter of the arrival times. Losses shorter than about 1 ms
are not found. If the arrival times are widely scattered, the shortest loss that can be found is longer. If the lateness
does not become steady within 10 s (5.5 s at 384 kHz), the entry is `"unsettled"`.

**This is not verified on a real analyzer.** One loss has been measured on a real analyzer: 9216 frames in a row were
missing from a recording at 192 kHz. That is four and a half transfers, so counting transfers would not have shown it. What
the analyzer does when the stream to it runs dry (pause, drop frames or delay them) is not known. If it only delays them,
the app reports a loss where nothing is missing. On the simulated analyzer, a pause of 9216 frames at 192 kHz is found with
its exact length.

Also:

- The stream to the analyzer can run dry if the computer is busy for more than about 0.2 s. If no transfer is late
  afterwards, `lost` has a `"stream"` entry with `frames` `null`, and no zeros are written. Up to `withinFrames` frames may
  be missing there.
- If later transfers arrive earlier than a reported loss allows, part of that loss was only a delay. Zeros that were
  written stay in the file, and `withinFrames` is raised to at least the length of that part.
- If the transfers in the last 0.25 s of a recording are late, but not by a steady amount, this is taken as a delay and is
  not reported.
- Frames that the analyzer drops cannot be seen if the transfers after them still arrive on time.
- A failed transfer or an unplugged analyzer ends the recording. The file has everything recorded before it, and `why`
  gives the cause. There is no entry in `lost`.

If the timing matters, record a steady tone together with the signal, and check that the phase of the tone does not jump.

**How accurate `startedAt` is.** The app takes the time at which the transfer containing frame 0 arrived, and subtracts the
duration from frame 0 to the end of that transfer. The arrival time is the moment at which the computer is notified that
the transfer is complete. `startedAt` therefore includes the delay of the analyzer's converter and its buffer, the time over
USB, and the time until the computer notices the transfer. It can be late by the sum of these delays, and by more if the
computer was busy at that moment. The delays have not been measured. An error of the computer's own clock is not included.
Over a long recording, the analyzer's clock also drifts relative to the computer's, by 0.06 ms per minute for each part per
million of difference. If you need exact times, record a timing signal.

## Runs on file, overlays, plots and reports

- `GET /api/v1/runs`: the project's runs, oldest first: `{runs: [{id, meas, created, summary, verdict (true/false/null),
  limitsOn, passOn?, wiring, dut, device, name?, note?, flags?, live?, repeat?, sequence?, nest?, load?, recipe?, importedFrom?}]}`
  (`passOn`: the channels a pass covers, where its verdict passes some only, an IMD or Crosstalk channel not judged: its card reads "PASS on R"; `sequence`: the id of the `POST /sequence` job that took it; `nest`: which value of a nested sweep; `load`: the load
  a sequence's step had connected; `recipe {id, run, step, pass?, level?, marginal?}`: the sequence, its sequence run and
  step, in a run at every level the pass and its entry in words, and `marginal: false` for a step graded pass or fail
  only; `limitsOn`: whether limits were on when the run was saved, and `verdict` is null when they were off, since a
  verdict then is neither shown nor counted). `summary` and `verdict` are as measured: written when the run was saved,
  with the analysis settings and limits of that time, and not brought up to date. `GET /results/{m}` gives the run on
  show as the page shows it now, analysed and graded with today's; the window's film strip and navigator take the run on
  show's figure and verdict from it, and say no verdict where neither is in force (`changes[m]` has `applied` items,
  `limits` or `extras`).
- `GET /api/v1/runs/{id}`: the run's record: the settings it was taken with, its results then, its verdict, `created`
  (local time) and `createdUtc`, and `analyzer {serial, firmware, demo, rate, calibrated, telemetry,
  loopbackDelayFrames, adcPeakV}` as it was when the run was measured (re-analysis and reports use these, not whatever is
  connected later; `adcPeakV {range: [L, R]}`, the volts at each input of the ADC's full count on each range by the
  unit's calibration, where an export's range form puts 1.0; runs saved before it was recorded have none), and
  `appVersion`, the version of the program that made it (absent from records saved before records named it).
- `GET /api/v1/runs/{id}/results`: the same run analysed with the current analysis settings (what an overlay draws).
- `POST /api/v1/runs/{id}/analyse` `{settings?, keep?}`: the run recalculated from its saved recording, with no
  analyzer or audio device opened and nothing played, with its own settings as saved in its record (not the page's
  of the moment). `settings` (`{group: {key: value}}`) gives other values to settings of the analysis and view kinds
  only (weighting, band, window, notch, limits, the dac group's `bandEdge`, `notchQ` and clock gate); a setting that
  says what was captured (the run kind: rate, level, signal, range, channel) is 400 `capture_setting`, in words that
  say the capture can't be changed after the fact, a label (`session.device`...) 400 `label_setting`, an unknown one
  400 `no_such_setting`, a value that doesn't fit 400 `invalid_setting`; a run of a measurement this version of the
  program doesn't analyse is 409 `no_such_measurement`. It returns `{runId, measurement, title,
  created, settings (those used), changed [{setting, from, to}], results, verdict, versions {record, program, same},
  assumed [{setting, value, words}], exact, sameAsKept, compared, differences, differenceCount, keptAs, kept?,
  resampler?}`. With its own settings and the same version, `sameAsKept` is true and the stored numbers are equal,
  digit for digit; `differences` lists where they are not (the first 20 paths) and `differenceCount` how many. Across
  versions the figures may differ because the analysis changed: `versions` names the record's and the program's. An
  older record lacking a setting newer code reads is analysed with its default, listed in `assumed`; so is a value the
  recording's notes lack (`meta.reach`, `meta.system`...), which the analysis then takes as its default. Exact is the saved
  record (the run's `.json` with its `.npz`), not a WAV export, which is 32-bit float and rounds (`exact` says so).
  A DAC run is analysed with the system it was played on as saved in its capture, and says which `resampler` read it
  (`compiled` or `NumPy reference`); which made its figures is saved in its record (`resampler`), and when this machine has
  the other one, the two agreeing to rounding and not bit for bit, `assumed` says so and the figures are compared to
  within a millionth (`compared` is `to rounding`, else `exactly`).
  `keep: true` stores the result as a new run (`keptAs`, `kept` its line in `GET /runs`) whose record names
  `reanalysedFrom {id, created, appVersion}`, `versions` and what was `changed` (and `ofSequence`, true, where a sequence's step
  made the recording, since 0.66.0); its recording is a byte-for-byte copy and the original's two files are never written. The
  settings of a run with `ofSequence` can't be applied to a page. A setting that the original run did not save is not saved
  with the copy either; it is listed in `assumed`. When the project was closed or opened again while the run was being
  analysed, nothing is saved: 409 `project_changed`; when the run went to the trash meanwhile, nothing is saved and no run number is used: 409
  `no_such_run`. `?graph=0` leaves the graph's arrays out of `results`. The client's
  `analyse_run(rid, settings, keep)` and the command `run-analyse RUN [--set group.key=value ...] [--keep]` call it.
  The same from the shell, with the app not running and no analyzer:
  `python -m app.reanalyse PROJECT_FOLDER rNNNN [--set group.key=value ...] [--keep] [--json]` (or a run's `.npz` in
  place of the folder and the run, read on its own with the record beside it); it prints the result, or the refusal
  with a non-zero exit status, and with `--keep` refuses while the project is open in a running Timbrescope.
- `POST /api/v1/runs/{id}/open` `{settings?, wait?}` (`wait: false`: answered at once, as `GET /results/{m}?wait=0`): put it on show (its page opens in the window), as "Opening a run" below
  says: `settings` `page` (the default, as with no body) keeps the page's settings as they stand; `run` first puts the page's
  analysis settings of its measurement to the run's own, as `POST /settings/revert` `{measurement, kind: "applied"}`
  does (one step for Undo), so the run shows as it was graded when saved. The limits are the project's either way
  (`changes.limits` says when they differ from the run's). `run` is refused while a measurement runs or the relock is being measured
  (409 `busy`); another value is 400 `bad_request`.
  Since 0.66.0 `run` is refused, 409 `run_of_sequence`, with nothing changed, for a run that a test sequence's step made: its
  settings are the step's. That is a run whose record has `recipe`, `importedFrom.recipe` or `ofSequence` (a recalculation, or a run
  imported since 0.66.0), and a recalculation of one that an earlier version saved. It opens with `page`, as it was measured and graded.
  The window opens a step's run from the sequence's results in this way, and no setting on the page changes.
  **Opening a run** (since 0.11.0): opening a run never analyses its recording on a page built on its presentation
  (Level & distortion, the three stepped sweeps and, since 0.12.0, Noise & hum, IMD and Data
  logging): it shows what the run stored, as measured (`analysis: "as
  measured"`), whatever changed since; changed analysis settings are then said as "Not applied", not "Applied". A
  digital run of another page is shown from its record where it was made by this version and nothing it reads (its
  page's own reads, the dac group's analysis fields, the mains frequency) has changed. Its recording is analysed on
  opening, as before, under the lock, only where that cannot hold: an analogue run of a page not built on its
  presentation; a digital run of such a page made by an earlier version, or whose reads changed; a run whose record
  holds no results, on a page not built on its presentation. Level & distortion's spectrum drawn again for a changed
  frequency axis (its readings the stored ones) and a DAC tone's spectrum from its raw capture are read off the
  window's path since the saved-runs build (see below). Since 0.14.0 every page a digital run can be on is built on its
  presentation (the DAC check page last), so no digital run is analysed on opening. Noise & hum, IMD and
  Data logging (and since 0.13.0 the four pages only a DAC plays, since 0.14.0 the DAC check, since 0.15.0
  Frequency response, Output & input impedance, Impedance and CMRR) read nothing of a
  recording on opening (since the 0.12.0 fix round): their stored spectrum stands on the axis it was made for, also
  where an older run saved no axis (`drawnAgain` false), a DAC's IMD draws no tone's spectrum from its
  capture, and a run of any page built on its presentation whose record holds no results is shown as that, `results`
  null and `noResults` true, its recording read only by "Recalculate"; so is an overlay of one asked
  `?analysis=measured` (a report or a picture asked for reads it then). Opening a run of the page live listening is on
  stops live (`live` in the log): what is on show is the run opened. A stored grade is saved with its rule: Noise &
  hum's run graded by the other rule (`noise.grade`) or against another reference (`snrRef`) than today's keeps its
  own grade when the limits move (`gradedNow` false). "Recalculate" (`POST /api/v1/results/{m}/analysis {mode: "analysed again"}`) always analyses the
  recording, never returns the stored results, and releases the controller's lock while it works (the window and the
  API answer meanwhile; the state's `analysing` names the page's run being read); the reply says `"analysed again"`
  only when it was, and where it can't be read the run stays shown as measured and `readFailed` says why (409
  `no_recording` where its recording is gone). Since the saved-runs build its recording is read off the window's
  path: see [Reading a run's recording](#reading-a-runs-recording-off-the-windows-path) for what changed (a second
  request no longer 409 `busy`; `wait: false`). `DELETE /api/v1/runs/{id}` moves it
  and its recordings to the project's trash (`trash/`); `GET /api/v1/trash` lists it, `POST /api/v1/trash/{id}/restore`
  puts a run back, `DELETE /api/v1/trash` deletes them for good. `state.trash` lists the last 60.
- `analyzer.outRange`: `Auto` (the smallest output range that fits each signal, −12 dBV when silent) or −12, −2, 8, 18
  to pin one; a signal that doesn't fit a pinned range is refused (`AboveCeiling`). Like `analyzer.settle` and
  `analyzer.relock`, it goes to the analyzer at once between measurements (live included, which starts again on it);
  changed while a job runs or the relock is measured, the measurement plays on as its record says and the change
  takes effect when it ends (the next measurement of a `/sequence` job or a sequence, and the next pass of a Repeat, take it up).
- `path.pad` (dB, 0 to 60): an attenuator between each output and the device, fitted at the device's end of the lead.
  Every level, the ceiling and every reading stay the device's; the analyzer plays that much more (through 40 dB,
  −66 dBV at the device is −26 dBV at the outputs), so what its outputs add of their own, hum and noise, comes down
  with the signal. The figure is taken at its word: a loopback through the pad reads a gain of 0.00 dB when it is
  exact. The device can be given `+17.5 dBV − pad` at most unbalanced, 6 dB more balanced (`400 above_output`; the
  Maximum output search stops there). Changing it withdraws the hookup's confirmation, and the checks then name the
  attenuator: with a figure set and no pad in the lead the device would get all of it. Not with the impedance jig,
  nor for an input's impedance (`400 pad_in_the_way`).
- `path.extL`, `path.extR` (dB): the gain of whatever sits between the device and each input (a 10:1 probe −20, a
  preamp +20). Recordings are divided by it, so every level, gain, power and limit is the device's, on every
  measurement; the input range and the 40 V input limit still follow what the analyzer itself sees. The hookup check
  names it.
- Weightings (`weight` on `thd`, `noise`, `tvf`, `tvl`): `None`, `A`, `C`, `468`, `ARM`, `RIAA` (the playback curve,
  0 dB at 1 kHz), `RIAA inv`, `User`, `CCIR-RMS` (the ARM curve under AES17-2020's name, 5.2.7); `weightUser` `On` applies the project's curve on top of a standard one.
- `PUT /api/v1/weighting` `{name?, points: [[Hz, dB], ...]}` or `{path}` (a text file, two columns) sets the project's
  own weighting curve, used where a weighting setting is `User` or `weightUser` is `On` (Level & distortion, Noise & hum,
  the stepped sweeps, Maximum output, Data logging); the runs on show that use it are worked out again (their `stamps` go up);
  `{points: null}` removes it; a body with neither a points list nor a path, or points that aren't 2 to 2000 finite
  `[Hz, dB]` pairs, from 1 Hz to 200 kHz with gains within ±120 dB and one gain per frequency (what an index column or Hz read as dB give), is 400 `bad_curve` and the curve set stays. A frequency written with kHz or a k after it (`1 kHz`, `1k`) is read in Hz, and `Hz`, `Hertz`, `dB`, `dBr`, `dBA`, `dB(A)`, `dB SPL`, `deg`, `degrees` and `°` after the numbers are passed over; a line led by a number but holding other words (`48 kHz 24 bit`, `1 kHz = 0 dB`, `20 -50.5 lower limit`) may be a title or a point with a note, which can't be told apart, and is 400 `bad_curve`, naming the line: start a title or a note with `#` (a note after `#` on a point's line is passed over). A file written with decimal commas (`31,5;-39,4`: no decimal point in the file, the fields separated by semicolons, tabs or spaces) is read as such; cells in double quotes are read (a quoted number with a comma inside it, `"-1,25"`, is refused: a decimal comma and a thousands separator can't be told apart), and a quoted line that isn't a number (a calibration file's note) is skipped; a file with decimal points on some lines and decimal commas on others (a comma between digits on a line that also has a semicolon, a tab or a space between fields, or a comma-separated line with another number of fields than the file's others), or a line with another count of numbers than the curve takes, is refused, naming the line, rather than read as other numbers (400 `bad_curve`). In a comma-separated file, a decimal comma on a line that keeps the file's number of fields can't be told from a separator and is read as one (`31,5` among `20,-1.25` lines is 31 Hz, +5 dB): write every number with a decimal point. It is held in `settings.userWeighting`, saved with each
  run and carried by setups.
- LTspice: `POST /api/v1/references` `{path}` (or `{text}`), `name?` imports an AC analysis exported as text (polar dB
  and degrees, or Cartesian; `.step` runs; UTF-16 or 8-bit) → `{id, name, source, made, shown, traces: [{name, step,
  points}]}`; `state.references` lists them. `GET /api/v1/references/{id}` returns the curves (`traces: [{name, step,
  f, gain, phase}]`), `PUT` `{shown?, name?}` shows, hides or renames, `DELETE` removes. The window draws those shown
  dashed on Frequency response's gain and phase. The path may also be the simulation's own `.raw` file (binary or
  ASCII, 8-bit or UTF-16 header, fast access, stepped: steps are named `step 1`…): it holds every node and current, so
  `traces: ["V(out)", ...]` names the ones to take (without it `V(out)`, or failing that the first six voltages); the
  response's `available` lists what the file holds, and `kind` is `ac`.
  A transient (a `.raw`, or a text export whose first column is `time`) is read for its distortion instead, `kind`
  `tran`: `f0?` gives the fundamental (found from the waveform otherwise) and `cycles?` how many of the last whole
  cycles to analyse (those in the second half of the run otherwise); they are resampled evenly, 1024 points a cycle,
  and each harmonic read from its own FFT bin. The index entry's traces are `[{name, step, points, f0, cycles, dbv,
  thd, thdPct}]`; `GET /api/v1/references/{id}` adds `vrms`, `dc`, `harmonics: [{n, hz, dbc, dbv, phase}]` (H2 to H20;
  phase as the measured harmonics have it: against the fundamental, as sines) and `wave {dt, v}` (the last two cycles).
  The window shows a ticked transient on Level & distortion: dashed ticks on the spectrum at each harmonic, at its dBc
  under the measured tone, and a Simulated column in the harmonics table.
- Setups: `GET /api/v1/setup` is the open project's setup, `{format: "qa403-setup", version, app, made, from,
  settings}`: every setting but the unit's identity (`session.name`, `serial`, `operator`, `notes`; `analyzer.demo`)
  and what belongs to this computer (`dac.device`, and `gen.file` where it is a path on this computer; a template,
  saved on this computer, keeps `gen.file`).
  Since 0.59.0, a setup, an exported file and a template also have `noiseLimitAs`, `{limit, level}`. It records
  whether the noise limit was set as a level in dBV (`level` true) or an S/N in dB (`level` false). It can differ from
  their `noise.grade`. `POST /setup` and a new project from a template use it with the limit. If it is missing, as in
  a file or template from an earlier version, `noise.grade` decides which of the two the limit is, as before. While a sequence runs,
  they have the project's settings, not a step's.
  Since 0.56.0, the file that `POST /setup/export` writes (the window's Export all project settings) also leaves out the whole
  `session` group, the Project page's details of the device: `dut`, `kind`, `device`, `model`, `tubes`, `load`, `loadWatts`,
  `loadTol`, `rated`, `ratedUnit`, `ratedLoad`, `ceiling` and `rs`. It leaves out `analyzer.demoDevice` too, the simulated device
  of demo mode. `POST /setup {path}` (the window's Import all project settings) never changes any of these, even if a file
  written by an earlier version holds them. `GET /setup`, and `POST /setup` with `{setup}` or `{template}`, handle them as
  before, except that a new `analyzer.demoDevice` no longer fills in the Project page's empty fields or changes the wiring.
  Since 0.56.0, `POST /setup` treats `{path}`, `{setup}` and `{template}` alike:
  - The hookup confirmation ends and `rev` increases, even if no setting changes. The hookup must be confirmed again before
    anything plays.
  - The request is refused (409 `busy`) and changes nothing while a measurement or a sequence runs, in continuous
    mode, while the sample-rate settling time is measured and while a report is written.
  - It never turns on `zout.openOk` (Open-circuit measurement). `ignored` says so.
  - `project` (the folder of the project it is meant for) and `who` (its identity) are optional, both as `project` in `GET /state`
    gives them. If another project is open, or none, the request is refused (409 `project_changed`). The window sends both.
    A request with `{path}` and neither of them is for the project that is open when it arrives. If another project is opened while
    the file is read, the request is refused in the same way.
  - The answer also has `settings` and `changes`, as `PATCH /settings` gives them.
  - `also` in the answer names the curves and limits that changed, as the window names them: `weighting curve`, `path calibration`,
    `correction curve`, `limit curve of Frequency response` and `limits on other readings`, for example. They are saved beside the
    settings, and `changed` does not count them.
  Messages and the log say "project settings" where they said "template" (400 `not_a_setup`, for example), except those of the
  `/templates` routes. A message that names a button of the window gives the name without an ellipsis ("Characterise", "Your
  own").
  `POST /api/v1/setup` applies one, `{setup}`, `{path}` (a `.qa403setup.json` file) or `{template}`, each setting
  checked on its own → `{applied, changed, also, ignored: ["group.key: why", ...], settings, changes}`. What it carries beside the settings
  (`userWeighting`, `frCorrection` with its `cal` and `curve`, `moreLimits`) passes the same checks as `PUT /weighting`,
  `PUT /fr/curve` and the limit routes: one refused is listed in `ignored` (`"userWeighting: why"`,
  `"frCorrection.curve: why"`, `"limits on readings: why"`) and what was in force stays (`null` is no curve and
  leaves it as it stands; any other value that isn't an object is refused and listed); the limits on readings and
  limit curves are checked one by one: a limit curve refused (`"limits on readings: the limit curve of Frequency
  response: why"`) leaves the one in force for that page and the setup's other curves are applied; the limits on
  readings go as one list, so one refused (`"limits on readings: Limit 2: why"`) leaves the list in force as it is,
  none of the setup's applied (`ignored` says so too), as does a list of more than 60 (`ignored` says that it holds
  more than a list can). One that changes what is in
  force works the runs on show it touches out again (their `stamps` go up) and moves `rev`, even when no setting
  changed (for the weighting curve, every run on show that takes it, as its weighting `User` or through `weightUser`
  `On`, as `PUT /weighting` does). A project file whose curves fail those checks opens without them (at start-up too, as `openLastAtStart` opens it) (a limit on a reading or a limit curve
  that fails is left out on its own, the others kept), and the log and `error` say what was left out (`error` after
  the analyzer has followed the project's sample rate, and kept through a Connect that succeeds, as the launch's own; where an error of the analyzer's is on show, the log alone).
  `POST /api/v1/setup/export {path}`
  writes the file (no `path`, or a blank one: 400 `bad_path`, nothing written). The Project page's fields (the `session`
  group) are not in the file. Templates (saved in the app's settings folder): `GET /api/v1/templates`, `POST /api/v1/templates
  {name}` (from the open project), `DELETE /api/v1/templates/{name}`, and `POST /api/v1/projects` takes `template`
  (checked before the project is made); `state.templates` lists them. The window does not use templates since 0.56.0. Those it
  saved before are still stored, and these routes read, apply and delete them.
- `POST /api/v1/project/export {path, serial?}` → `{path, bytes, serialIncluded}`: the open project, runs, trash and reports, as a zip whose one
  top folder is the project's, less any diagnostics bundle written into its reports (`/diagnostics/bundle`, made for
  one request for help); a saved capture whose raw header names the folder an earlier test-file run wrote its files to
  goes in without that folder (the saved file is left as it is; one that names it and can't be read through is left
  out of the archive), here and in `/runs/export`; in either archive the
  project file, the run records (and `/runs/export`'s `runs.json`) leave out the Generator's file (`gen.file`) where it
  is a path on this computer, and carry this computer's home folder as `~` and the name its user signs in under as `(this computer's user)`
  only where the program records it (a Continue that named no one: its words, its `by`, and a sequence's hookup
  confirmed by that Continue), in the project's log and its older logs alike; keys and settings are never rewritten;
  the files saved in the project are left as they are; no `path`, or a blank one, is refused (400 `bad_path`).
  The project file is written and the project's files taken as one state of the project: the project file read and
  the files listed with the program held, the other files read after without holding anything up (and taken again
  if one changed meanwhile). The archive is then written without holding anything else up (Stop, Generator off,
  withdrawing the hookup and the state answer meanwhile), beside its destination and moved into place, so two archives
  to one place never write over each other and a failed one leaves no part-written file there; a run moved to the
  trash or back, the trash emptied or the project deleted meanwhile waits for the archive, as it does for
  `/runs/export`, and is refused, 409 `project_changed`, nothing done, if another project was opened while it waited.
  `serial`, here and in `/runs/export`: `true`, the default, gives the full
  copy, as before; `false` puts `(the unit's serial, left out)` in place of the analyzer's serial wherever the program
  records it (the analyzer's record `{serial, firmware, ...}` in run records, the captures' notes and `runs.json`, and
  the log's `Connected: QA403 <serial> at` lines in the project file and its older logs), and every other serial the
  program knows (of four characters or more) wherever it appears in a text value of those files, `runs.json` and the
  captures' notes (a project's or device's name, say; keys untouched), so those files always go and the archive
  imports; it leaves out any other file (not the program's own JSON) that still holds a serial the program knows
  (searched for as bytes) and, for `/project/export`, the reports folder,
  whose reports name the analyzer by its serial. Any other value is 400 `bad_request`. `serialIncluded` in the reply
  says which was written (the client's `export_project(path, serial=True)` and `export_runs(run_ids, path,
  serial=True)`). `POST /api/v1/projects/import {path, folder?}` unpacks one into the projects folder (a
  name of its own if taken; paths that would land outside are refused) and opens it. The archive is checked before a
  project is added to that folder. It must hold one folder with a project file that this version can open (400 `bad_archive`). A
  refused archive leaves nothing behind.
- `POST /api/v1/dialog` `{kind: folder|open|save|project, types?, name?, start?}`: a native dialog in the window (a folder, a
  file to open, where to save one, or a project to import: its folder or its `.zip`).
- Runs between projects: `POST /api/v1/runs/export` `{runIds, path, serial?}` → `{path, bytes, runs, serialIncluded}` writes those runs,
  records and recordings, to one archive (`.qa403runs.zip` is added unless the path ends in `.zip`).
  `POST /api/v1/runs/import` `{path, runIds?}` → `{from, imported: [{id, from, measurement}]}` copies runs into the open
  project from such an archive, from a project's export (`/project/export`'s zip) or straight from a project folder
  (`Name.qa403`): all of them, or the ones named by the source's numbers. Each copy gets this project's next number,
  keeps its date, settings, results, note, name, notes on its graph (`annotations`) and recordings, and carries `importedFrom {project, id}` in its record
  and in the runs list (a step of a sequence's run there takes its `recipe` with it as `importedFrom.recipe`: its sequence
  run is the source's, not one of this project's; since 0.66.0 its record also has `ofSequence`, true, as has that of a recalculation of such
  a run, so its settings can't be applied to a page here either). In a report its page says "Imported from Project A, its r0001 (measured
  there)" under its title, its line in the summary ends "· imported from Project A, its r0001", and its CSV has an
  `imported from` row; nothing on show changes, and the source isn't touched. `{path, list: true}` only lists what a
  source holds: `{path, from, runs: [{id, meas, created, summary, name, note, verdict, device}]}`. Everything is read
  and checked before anything is written; only files named `runs/rNNNN.json|npz` are read from a source.
- Suspect runs: a run's record and its entry in the runs list carry `flags: [{level: "bad"|"warn", code, text}]` when
  something says its numbers may not be the device's (absent otherwise): every `bad` or `warn` check of its analysis
  (`clipped`, `unsettled`, `stopped`, `loopback`, `missing` (a stepped sweep's points left out), `no-signal` (crosstalk: a driven input that
  heard no tone), `check`), and for a tone `no-signal` (a played channel under −80 dBV), `imbalance` (the channels more than 1 dB apart) and `near-clip` (a peak within 1 dB of the input range's
  limit). `GET /api/v1/runs?suspect=1` lists only those. The flags never change a verdict.
- A run's data: `GET /api/v1/runs/{id}/data.csv` downloads what a report's CSV holds for it: its details and notices,
  every reading as the window's "All results" gives it, its page's tables, every reading at full precision (a number,
  its unit and its bound each in a column, for every run), its checks and their evidence (since 0.20.0, in the page's
  words: see "Since 0.20.0" under Results), then every point of its graphs (the client's `run_csv`). `?analysis=now` (the default, as a report's) gives
  the run as the window shows it, recalculated with the analysis settings and limits in force; `?analysis=measured`
  as it was made; its `analysis` row says which. The details name the size the run was read with by its setting
  (`FFT size` (a stepped sweep's too, `FFT size per step` before 0.25.0), a sweep's `Sweep length`, a block's `FFT size`; none where none applies, as a stepped
  response; a frequency sweep with `tvf.fftMode` `Adaptive` gives the range of its steps' own sizes, `adaptive, 8192
  to 131072`, and every stepped sweep's table has each step's `FFT size` as its last column), the band by its setting
  and its edges as read (`Custom, 400 Hz to 8 kHz`), and the weighting with the user's curve by its name when
  `weightUser` is on (`None, with the user curve "my curve"`). IMD's levels are those of the sine with
  the same peak, and its columns say so (`generator level dBV (equivalent sine)`, `L level dBV, peak as a sine`,
  `L volts, peak as a sine`, `L watts, peak as a sine`; a multitone's true power is several times less). A frequency
  sweep from an outside source leaves `generator level dBV` empty (nothing played) and heads each tone's level
  against the reference tone `L level against the tone at 1 kHz dB` in place of `L gain dB`. A response's say what its gain is against (`gain against`: the gain at `fr.normHz`, 0 dB there, which its
  gain columns' heading names, `L gain dB against 1 kHz`, or the generator), naming what the analysis took out of it
  first (the loopback calibration, a correction curve, the RIAA curve: read against the curve, the column is how far
  the device departs from it, and a `phase` row says the curve's phase is out of the phase too, and so its group
  delay out of the group delay columns, which come from that phase; a correction curve on one input alone names it)
  and whether the analyzer's delay is in its phase and delays (`analyzer delay`). With `fr.ref` `Right input` a
  `reference` row says `the right input: L over R`, the device's own columns come first (`L over R gain dB`,
  `L over R phase deg`, `L over R group delay us`: `graph.rel`) and each input's columns are headed `(against the
  generator)`. With `GET /api/v1/runs/{id}` (the record: settings,
  results with their graph arrays, verdict, flags), `/plot.png` and `/audio.wav`, everything the window shows of a run
  can be fetched by a script.
- A run's recording: `GET /api/v1/runs/{id}/audio.wav` downloads it as a WAV file: IN L and IN R, 32-bit float at the
  run's rate, 1.0 for 1 V at the device, as the readings are (any gain before the inputs, `path.extL`/`extR`, taken
  out: behind a −20 dB divider 1.0 is 0.1 V at the analyzer's input; `?normalise=1` or `true`, any case: 1.0 for the recording's peak; `0`, `false` or left out keeps the volts, and any other value is 400 `bad_query`), the blocks or steps
  of a run one after another. `?part=`: `main` (the default), or another pair the run saved (a `thd` run's `n` noise
  and `d` generator-off passes and `xL`/`xR` crosstalk passes, a sweep's `f` floor blocks, a response's `sweeps`...).
  A measurement with no `main` gives its first: crosstalk has `L` and `R` (the channel driven), output impedance `1`
  and `2` (each load), common-mode rejection its two passes. A part is offered only under a plain one-piece name (a
  letter or digit, then letters, digits, `_`, `.`, `:`, `+`, `@`, `-`; a DAC run's parts are named so, `toggle:12:`,
  and so are a two-range run's second-range and repeated captures, `t1@up:` and `t1@again:`): a
  pair saved under any other name (a run imported from an archive keeps that archive's names) is not listed in `parts`,
  and asking for it, or for a part the run hasn't, is 400 `bad_part`, also on a run that offers none.
  `POST /api/v1/runs/{id}/audio` `{path?, part?, normalise?, scale?, serial?}` → `{path, bytes, rate, frames, seconds, part, parts,
  peakV, fullScaleV, extDb, scale, voltsAtOne, inputRange, unitLabel, serialIncluded, unitLabelKept, unitLabelWords, notesPath}` writes it (`extDb`: the gain before IN L, IN R taken out, dB) (into the project's `recordings/` without a path; a
  `path` is a full path, from `/` or `~`, else 400 `bad_path`); `parts` lists what the run has. `normalise` is JSON
  `true` or `false`, or left out (volts): any other value, the string `"false"` among them, is 400 `bad_request` and
  nothing is written. A
  run that saves readings, not a recording (`trend`), answers 409 `no_recording`. A recording too long for one WAV file
  (over 4 GiB with its notes) answers 409 `too_long`, for the download and the POST alike, saying how many bytes it
  would take; nothing is written.
  The WAV carries its own notes (a LIST/INFO chunk after the data: `ICMT` the notes as `Key: value` lines, `INAM`, `ISFT`
  the software), and the POST writes the same notes to a `.txt` of the same name beside it (`notesPath`; a `.txt` of
  that name that isn't an export's notes is never written over: 409 `notes_in_the_way`, before anything is written; a
  `.txt` is an export's notes only while it is a plain file, not a link, and the WAV beside it carries it word for word,
  so notes edited by hand or left without their WAV are kept; without a `path`, a file in `recordings/` under the WAV's
  name that isn't an export's WAV, or is a link, is not written over either: 409 `wav_in_the_way`; a name found free is
  taken only while it still is; a folder at the WAV's or the notes' name is refused with 400 `bad_path` before anything
  is written or moved; the files are written, and any they replace set aside, in a folder made new for the export
  beside them, removed once empty; where the WAV and its notes can't both be put in place, what was there before is
  put back, and a file that can't be put back is kept where it was set aside, the 400 `bad_path` saying which and
  where): `Volts at 1.0`
  (written so it reads back exactly), the input range, the rate, the measurement, run and part, and `Unit`, a random
  label the app gives each analyzer the first time it sees it (saved with its serial only in the app's settings,
  `units.json` in its config folder; never made from the serial). An export never fails for its label: when the
  label can't be saved (`units.json` can't be written or opened) the file carries one made for that export alone, its
  `Unit` line says so, and `unitLabelKept` is false; a `units.json` that can't be read as the table (or holds a label not of the app's own
form, `U-` and eight characters, or one that is another unit's serial) is never taken as
  empty and written over: it is set aside as `units.unreadable.json` (then `-2`, `-3` ...), where its labels remain, and
  `unitLabelWords` (and the log) say so. The serial number is written only with `serial: true` on the POST (anything
  else is no) or `?serial=1` or `?serial=true` (any case) on the GET, each time; any other value of `?serial` (`no`,
  `0`, `false`, `yes`, ` 1` with a space ...) is refused, 400 `bad_query`, rather than guessed at, and the client
  refuses it likewise; neither file holds a host name, user name or path. `scale`: `volts` (the
  default, the form above) or `range`, 1.0 for the most the input range records, at the device: the highest range the
  run used, the ADC's full count there by the unit's calibration as the run recorded it (`analyzer.adcPeakV`; for a run
  saved without it, the range's clip point, the unit's own where a DAC run saved the characterisation, with 1 dB to
  spare), through the gain before each input (`extDb`: as the recording records it, else from the run's own
  `path.extL`, `extR`), the larger channel's; the factor back to volts in `voltsAtOne` and the
  notes (`?scale=range` on the GET; 400 `bad_scale` for another scale or with `normalise`; 409 `no_range` for a run
  with no range recorded); a range export is named `..._range.wav`. The data stays at byte 44 as before. The WAV is
  not the record: 32-bit float rounds, and only the run saved in the project analyses again to its figures exactly.
- `PUT /api/v1/runs/{id}/name` `{name}`: a run's own name beside its number (one line, 60 characters; empty removes
  it), in its record, the runs list, overlays' labels, the report and its CSV. The number stays the run's identity.
- Presets: one measurement's settings and its limit under a name, saved with the app rather than a
  project. `GET /api/v1/presets` → `{presets: {measurement: [{name, made, settings, limit}]}}` (also in the state);
  `GET /api/v1/presets/{m}`; `PUT /api/v1/presets/{m}` `{name, settings?, limit?}` saves one, replacing one of that name (40
  per measurement). If `settings` is left out, the settings in force are saved; if given, they are checked as a patch would be
  and not applied. If `limit` is left out, the limit in force is saved; if given, it is checked by itself, with or without
  `settings` (since 0.66.0). `POST /api/v1/presets/{m}/apply` `{name}` → `{changed, ignored}` puts it in force (what no longer
  fits the app is listed in `ignored`, not applied); `DELETE /api/v1/presets/{m}/{name}`.
- `PUT /api/v1/runs/{id}/note` `{note}`: a run's note (free text, 2000 characters; empty removes it), in its record,
  the runs list, the report and its CSV.
- `PUT /api/v1/overlays/{m}` `{runIds: [...]}`: draw up to four earlier runs of the same measurement on its graph.
- `GET /api/v1/results/{m}/plot.png` and `GET /api/v1/runs/{id}/plot.png`: a PNG (matplotlib) with the app's mark, the
  logo and its name, inside the plot directly under the legend, as wide as the legend's entries (no smaller than the
  tick labels, no taller than one and a half legend rows; with no legend, in its upper left corner; in the bottom
  margin where the plot is an image: the spectrogram), as `POST /export/png` draws it
  (a report's graphs carry it above their top right corner; a view that writes words in its plot, such as a DAC's
  checks drawn as text, keeps it in the margin too). An axis whose kind its painter declares is ticked as the window
  ticks that kind, here, in a saved picture and in a report: a log frequency axis at 1, 2 and 5 of each decade (20, 50,
  100, 200, 500, 1k, 2k, 5k, 10k, 20k) with minor lines between, never powers of ten; a linear frequency axis as 5k;
  a percentage on its dB scale at 1, 2 and 5 of each decade; degrees signed, every 45° over a whole turn. The window's
  PNG button sends its own axes (`axes` of `POST /export/png`: each axis's range and ticks in the plot's data
  coordinates), so its picture says exactly what the window's graph says; an axis drawn in a unit the window's can't be
  put into keeps the picture's own. `?view=` (thd:
  `spectrum`, `bands`, `waveform`, `residual`, `xy`, `transfer`, `envelope`, `spectrogram`; gen: `spectrum`, `bands`,
  `waveform`, `residual`, `xy`, `transfer`, `envelope`, `spectrogram`, `recovery`; noise: `spectrum`, `bands`,
  `waveform`, `hum`, `spectrogram`, `envelope`; fr: `gain`, `phase`, `bode`, `gd`, `pd`, `impulse`, `step`,
  `harmonics`, `nyquist`, `nichols`, `coherence`, `spectrogram`; tvf: `thdn`, `level`, `gain`, `phase`, `snr`,
  `harmonics`, `evenodd`, `thdnorm`, `hnorm`; tvl: `thdn`, `output`, `gain`, `harmonics`, `evenodd`, `noisemod`, `linearity`, `noise` (`thdn` with `tvl.dist` `dBV` draws
  THD+N and THD as levels in dBV with the generator-off floor, as the window does; `output` is the tone alone with a dashed
  slope-1 line through each channel's `gainRef`); zout:
  `impedance`, `df`, `phase`, `rx`, `spk`; wave: `period`, `rise`, `fall`; imd: `imd`, `mtdist`; xtalk: `xtalk`; imp:
  `impedance`, `phase`, `rx`; maxout: `search`, `burst`; wf: `deviation`, `spectrum`; trend: `level`, `thdn`, `thd`,
  `hz`, `dc`, `balance` (trend's `balance` and `balanceOf` are from the tone's own level with a tone, the band level with Listen, null with one channel; each series' statistics carry `energyMean` beside `mean` and `belowFloor`, the readings with nothing above the floor, whose series value is null; a THD series every reading of which is below the floor has statistics of null but for `belowFloor`; an interval's THD, the worst of its blocks, is gated over them all, so noise alone gives a figure in no more than 0.1 % of readings); cmrr: `cmrr` (with `cmrr.method` `IEC 60268-3, 10 Ω imbalance` the run has four passes, the app stopping for a 10 Ω resistor in the + leg, then the − leg; `cmrr` per step is then the lower of the two imbalance passes, `graph.cmrrBalanced`, `cmrrPlus`, `cmrrMinus` each pass's own, and the result carries `method`); pop: `pop`, `whole`; dac: `checks`, `levels`, `spectrum`, `clock`; nmod: `sigmod`,
  `noisemod`; oob: `spectrum`, `images`, `filter`, `impulse`, `peaks`; lowlevel: `waveform`, `staircase`, `offsets`, `autocorr`,
  `spectrum`; jtest: `spectrum`, `sidebands`, `skirt`; impulse: `envelope`, `envelopeLinear`, `impulseResponse`, `stepResponse` (a view a DAC run holds nothing for says so on the picture);
  without it, the view the run's settings show), `&width=&height=` in pixels, `&theme=light|dark`.
- `PUT /api/v1/runs/{id}/annotations` `{annotations: [{view, x, y, text}]}`: replace a run's notes on its graph (at
  most 40; `view` is the label its page's view setting holds, such as `Gain` or `Spectrum`, `""` on pages with one
  view and on IMD's spectrum (`Distortion against frequency` for a multitone's second view); `x`, `y` in that view's own units). They come back in `GET /results/{m}` as `annotations`, in the run's
  record, on its PNGs and in the report.
- `POST /api/v1/export/png` `{runId? | measurement?, view?, theme: light|dark|bw, width?, height?, overlays?, zoom?, title?, stamp?}`
  → `{path, bytes, overlays?: {drawn, leftOut: [{id, why}], cut?: [{id, why}]}}` (see [Overlays and exported pictures](#overlays-and-exported-pictures)):
  the graph saved in the project's `reports/graphs/` folder, with its notes, as
  `<run>_<measurement>_<view>_<theme>.png`, with `_with_<run>_<run>` naming the overlays drawn on it and `_without_<run>_<run>` those asked for but left out (so a picture whose overlays were all left out doesn't take the plain export's name); `bw` is black and white with the right
  channel dashed. `view` is a PNG view name or the setting's label; one that is neither is refused (400 `bad_view`,
  naming the views taken), never drawn as another view. A report's views are refused the same way.
- `GET /api/v1/runs/{id}/steps/{i}`: one step (from 0) of a stepped sweep (`tvf`, `tvl`) as recorded: `{i, n, f, dbv,
  inputRange, overloaded, window, fundamentalHz, spectrum, waveform}`, the spectrum as `graph.spectrum` and the
  waveform triggered on the tone with each channel's residual, as Level & distortion's.
- `POST /api/v1/report` `{format: "pdf"|"csv"|"both", runIds? | scope?: "shown"|"latest"|"all" | recipeRun?: "q0003" |
  series?: "j0004", sections?, views?, analysis?: "now"|"measured", marginDb?, theme?: "light"|"bw", title?}` → `{dir,
  files, runs, recipeRuns, pages, grades, views, analysis}`: a PDF and/or a CSV per run (with `series_summary.csv` beside them for a report that covers a series,
  below), in a new folder under the project's `reports/` (never written over: two in the same second get `-2`). While it is written its project stays open (opening, making, importing, copying or closing a project answers
  409 `busy`), so the report and its line in the log are that project's. The runs: `runIds`, or `scope` (the runs on show, the
  default; the latest of each measurement, the newest by when it was made, an imported run by its own date; every run), or `recipeRun` (one sequence run's: its steps' runs, a nested
  sweep's every value among them), or `series` (a run at every level in turn: the job id its rounds were saved under,
  each sequence run's `job`; every round's runs). One of them only: two give 400 `bad_request`. A run moved to the trash
  since is left out of a sequence run's or a series' report. An empty `runIds` is refused with 409 `nothing_to_report` (leave it
  out for the runs on show), and one that isn't a list of run ids with 400 `bad_request`; a sequence run or series that
  saved no runs (a round that couldn't run, say) with 409 `nothing_to_report` saying how it ended; an id the project
  doesn't have with 404 `no_such_recipe_run` or `no_such_series`, as is the job of a sequence run on its own given as
  `series` (the message names the sequence run to give as `recipeRun`); and a job id that a project from before job ids
  were saved across launches used for two series with 409 `ambiguous_series` (name one of their sequence runs instead).
  `analysis`: what each run's figures, verdict, settings and graph are. `now` (the default for `runIds` and `scope`):
  as the window shows the run, recalculated from its recording with the analysis settings, view and limits in force
  when the report is made (the run on show is the window's own; any other as opening it or laying it over the graph
  would show it, `GET /runs/{id}/results`); `measured`: as the run was made and graded. A report of a `recipeRun` or a
  `series` is always as measured (each step's results and verdict as it was measured; `analysis` `now` with them
  gives 400 `bad_analysis`). Each run's page says which, under its title ("Analysed again on 18 Nov 2026 14:02 with the
  analysis settings and limits then in force, as the window shows it", "As measured: analysed and graded on …"), as do
  the cover or summary and its CSV's `analysis` row; a run that can't be recalculated is given as measured and says
  why. The response's `analysis` is the one used.
  A report can't be made while a sequence runs (409 `busy`, since 0.66.0). Wait for the end of the run with
  `GET /jobs/{id}/wait`.
  The PDF groups the runs under their sequence run: the first page of a sequence run's runs is headed by it (the sequence,
  its round of how many and its level, its id, when it started and how it ended), each run's page is titled by its
  step, with the measurement and the step's place ("step 1 of “…”, round 2 of 3 at 1 W (q0003)") on the line under
  it; a series gets a page of its own listing every round, those that saved no runs too (a round that couldn't run,
  with its reason). A series opens with a table (with `sections.summary`, a page or more before its rounds, and in the
  contents as "…: each step at each level"): each step of the sequence down, each round across, headed by its level,
  "round 2 · q0004" and how it went; in each cell the step's figure there and its grade (`PASS`, `MARGINAL`, `FAIL`,
  `not graded` for a step marked not graded, `no limit` where nothing grades it, nothing where a limit had no reading
  to grade, as an IMD under the noise; a grade that came from a rule or the limit curve names it, `FAIL (the limit
  curve)`, `FAIL (also Gain)` where the figure shown failed too, `MARGINAL (the limit curve, 83 % used)`, `MARGINAL
  (Gain inside its margin)`; a run moved
  to the trash since, `PASS or MARGINAL` or `FAIL`, all its step saved). The figure is the one its limit
  grades, the worse channel's (THD+N, the S/N against its reference, the response's deviation, `<` a bound under the
  noise), worked out the same way for a step not graded; an ungraded level sweep to a distortion stop gives its output at
  1 % THD+N; a measurement with no limit of its own, its summary's lead (maximum output, output impedance). A step's
  name puts "each level" where the round's level words were ("Gain and distortion at each level"); under it, the
  figure's name. A step that doesn't follow the level reads, in the other rounds, where it ran ("ran once, in round 1",
  "ran once, after the rounds", from the step's `round` and `after`), or that it couldn't run there ("couldn't run, in
  round 1": the round that was to run it couldn't), or, in a series still going, "runs once, after the rounds"; its own
  cell, for a step run after the rounds, says "once, after the rounds" under its figure (it wasn't at that round's
  level). One that couldn't run reads "couldn't run" (why, under the table), one a stopped round never reached "not
  run", one a round in progress hasn't reached "not yet run"; a round that couldn't run says so in its column's head and
  each of its cells. Five rounds to a page; more go on the next ("(rounds 6 to 7)", "(round 6)"), the steps named
  again, and why a step couldn't run is under the band of rounds that holds it. It is made from every run of the series
  still in the project, those the report doesn't print too. `series_summary.csv` is the same table, each series of the
  report in turn: a `series` row, then `step, name, figure` and per round `round 1, 1 W: reading`, `…: grade` and
  `…: run` (the run's id), then each round with its level, sequence run and outcome, then the steps that couldn't run
  with why; its signs are plain ASCII ("-111.8 dB", "20-20k", straight quotes), as each run's CSV writes them. The summary lists the sequence runs the same way, each with its runs under it, counts them ("Sequence
  runs: 4", each round one, as the Test sequences page counts them) and each series' rounds as the Test sequences card counts them
  ("3 rounds, 1 ran through, 1 done (2 of 3 ran), 1 couldn't run through": a round that went on past a step that
  couldn't run is done, its steps that ran counted with the others' of its kind, and says which step and why; couldn't
  run through is a round where not one step could). How a sequence run ended reads as a state, never a verdict: "ran
  through", "couldn't run", "stopped at a step that failed its limit", "cancelled", and for one that went on past steps
  that couldn't run "done, 6 of 8 ran" (the steps of its own that ran) with each reason after "Couldn't run:", marked ⚠
  (amber in colour) wherever it heads its runs; `passed` and `failed` count verdicts. Then the runs not from a sequence, together; `recipeRuns` in the response lists the
  sequence runs the report names (with `recipeRun`, that one alone: its series' other rounds aren't listed). A sequence run
  no longer in the project (up to 200 recent sequence runs remain; older ones are removed) is named from its runs' records,
  as is one not among those saved for any other reason, each saying which. A run's CSV starts with the sequence it was a step of:
  `recipe`, `recipe run`, `recipe step` (`1, Gain and distortion at 1 W`), `recipe round` (`2 of 3`, a round of a
  series) and `recipe levels` (its levels in words). `sections` turns parts of the PDF on or off: `cover` (the
  session, the device, the analyzer; the device under test and the operator are the reported runs' own, as saved in each
  run's record, not the Project page's as it stands: runs of more than one device give "several:" and each, in run
  order; each run's page and its CSV's `device under test` row name that run's), `summary` (the runs and their verdicts), and per run `graph`, `readings` (those
  that don't fit continue on a page of their own), `checks`, `settings` (the Generator's file, `gen.file`, by its name alone, never the folders it lies in), `notes` (the run's note and the notes on its
  graph), `record` (off by default, since 0.20.0: each run's full record, every reading procedure by procedure with what
  several share and the evidence of its confirmed checks, chosen alone or with the others; without it, where it leaves
  something out, one line says what and that the run's CSV holds it, which it does whatever is chosen), and `log` (the project's log; off by default: a Continue recorded under the name this computer's user
  signs in under is printed without that name, the names taken from the project's older logs as well as its file, and a file the program wrote by its name alone, `…/name`; what the
  person typed after `Noted:` is printed as typed; the log itself is unchanged). More sections: `grades` (on by default: every run with a limit graded
  `pass`, `marginal` or `fail`, the worst first; the same list comes back as `grades: [{runId, measurement, metric, limit,
  unit, values, grade, byDb, used, curveUsed, curveBy, curveAt, tight, marginalOff, inMargin, atLeast}]`; `curveBy` and `curveAt`
  are the limit curve's least room in dB (negative: how far outside) and where, the worse channel's, and a run that
  passes its own limit but fails a rule or the curve has its grade line say what failed ("FAIL: the limit curve by
  0.80 dB at 20 kHz; 4 % of its own tolerance used"). `byDb` is the room left on the worse
  channel: dB under an absolute limit; a percentage or a voltage (`wave`, `pop`, `wf`) against its limit as a ratio, in
  dB; a ± tolerance in dB (`fr`) as the dB of it left; a limit the reading must reach (`atLeast`, the SNR against a
  reference) as the dB the worse channel is over it. Marginal: a ± tolerance in dB with more than three quarters of it
  used (`used`, the share, over 0.75), or a response's limit curve with more than three quarters of its tolerance used
  (`curveUsed`, the curve's `used` on the worse channel: measured toward the side the response lies on, so a one-sided
  +0 / −1 dB curve counts toward its −1 dB side and a flat response at the reference uses none of it; a band off-centre
  on the reference, the smaller share, above); any other limit
  passed by less than `marginDb`, 3 dB unless given; and, as the page grades it, a limit on a reading passed inside
  its own `margin` (the verdict's `marginal`: those rules listed in `inMargin`, and named in the grade's line, "MARGINAL:
  Gain inside its margin; its own limit passed by 15.0 dB", and in a series table's cell, `MARGINAL (Gain inside its
  margin)`). Never marginal, pass or fail only: a ± tolerance tighter than
  0.2 dB (`tight` true: its marginal band would lie inside the analyzer's own flatness; a curve's side that narrow isn't
  measured either), and a run whose sequence step is marked `marginal: false` (`marginalOff` true); the grade's line says
  why where a pass would otherwise have read marginal), `contents` (a contents page; pages are numbered either way, and `pages` is the count),
  `harmonics` (for `thd` and `gen` runs: bars against the tone and the table) and `combined` (the report's runs of one
  measurement on one chart: the newest as itself, up to four before it laid on it). What was typed at a sequence's step
  (the run's `answers`) is printed under the run's title, and is the `answers` row of its CSV. `views`: which graphs a run gets:
  `"shown"` (the default: the view its settings show, which with `analysis` `now` is the view the window shows for its
  measurement, and as measured the view it was made with), `"all"` (every view the measurement has, the others two to a
  page after the run's own), a list of views (wherever they apply), or `{measurement: [views]}` (by the plot's name,
  as `plot.png?view=` takes, or the setting's label); the response's `views` says what each run got. A view a run has
  no data for says so in its place. `theme` `bw`: black and white, the right channel dashed. `GET /api/v1/files?path=` downloads one; `POST /api/v1/reveal {path}` shows it in the Finder (400 `bad_request` without a path).
- A report's `grades` entries also carry `failed` (the limits on readings that failed, by the reading's name, and
  `the limit curve` when it did), `more` (how many limits on readings were graded) and `morePassed` (how many of them
  passed); `byDb` is `null` for a run with no limit of the measurement's own.
- `GET /api/v1/files?path=` takes the file's absolute path, as a report's `files` and an export's `path` give it: the
  app resolves a relative one against its own folder, not the script's. The client's `download()` makes a relative
  path absolute from the script's current folder (and expands `~`) before it asks.

## Projects and the log

A project is everything about one device or investigation: its fields (name, what's connected, device details), its
settings and limits, its runs and their raw recordings, its reports and its event log. It is a folder named
`<Name>.qa403`, by default in the projects folder (`~/Documents/Timbrescope`), or wherever the `location` says:
`project.json`, `runs/` (per run a JSON record and an `.npz` of the raw recordings) and `reports/`. Everything is
written as it happens: there is no Save, only Save As. A continuous reading is saved only by `POST /live/keep` (Save in the
window). Folders from before projects (a `session.json`) still open.

The app starts on the **Projects** page, with no project open, unless `--project PATH` is given or the
preference `openLastAtStart` is on (off by default). The analyzer connects without a project, and settings can be
changed, but measuring, live mode, reports and runs need one: they answer 409 `no_project` until a project is open.

- `GET /api/v1/project` → `{project}`: the open project `{id, name, path, who, created, fields, runs}` (`fields`: its
  `session` settings, every one of them; `runs`: how many it holds; `who`, since 0.56.0: its identity, see `known` below), or `null`.
- `GET /api/v1/projects` → `{folder, projects, recent, known, prefs}`: the projects in the projects folder (`[{id, path, name,
  who, created, opened, runs, error?}]`; one that can't be read, or is from a newer version, is listed with an `error`), the ten
  opened most recently (`[{path, name, opened, exists}]`) and the preferences. Since 0.56.0, `opened` is when a project
  was last opened, or `null` if its own log does not say, and `known` is what the window's Browse / Open Recent Project lists: the projects in the
  projects folder and any other on the recent list whose folder exists, each as in `projects`, most recently opened first.
  `who` is the project's identity, a string that does not change when the project is saved. A new project with the same name in
  the same folder has a different identity. It is `null` if the project file can't be read. A folder whose `project.json`
  belongs to another program is not listed. A folder is this app's if its name ends in `.qa403`, or if its project file has
  the `version`, the `created` date and the lists `runs` and `log` that every version writes into a new project.
- `POST /api/v1/projects` `{name, fields?, path?, location? | folder?, template?, shown?}` → `{project, ignored?}`: make one and open it.
  `fields` are the project's own settings, the `session` group, the Project page's: `dut` (`"none"`, `"device"` or
  `"jig"`: nothing, a device, or the impedance jig), `kind` (a sequence's id, or empty), `device`, `model`, `serial`,
  `tubes`, `load`, `loadWatts`, `loadTol`, `rated`, `ratedUnit`, `ceiling`, `rs`, `operator`, `notes`, checked as
  `PATCH /settings` checks them (400 `invalid_setting`, its message naming the setting). The project's name is not one of
  them: `name` in `fields` is refused (400 `bad_request`). Those left out start at a
  new project's values. The other settings are described below. `ratedUnit` is `W`, `mW` or
  `V`: here, unless sent, it follows `kind` (a rating sent without its unit is read in the kind's: `{kind:
  "line-solid", rated: 2}` is 2 V); later, while no rating is given (`rated` 0), it follows `kind` whenever that changes,
  unless sent with it: `W` for a power amplifier's sequence, `mW` for a headphone amplifier's, `V` for a line or phono stage's. `location` is the project's own
  folder (`.qa403` is added); `folder` is the folder to put it in, named after the project; with neither, the
  projects folder. A place already taken gives 409 `project_exists`. The hookup must be confirmed again.
  `shown` (since 0.56.0) says what the window's form showed when it asked for the wiring: `{kind, dac, changed?}`, the id of
  the sequence (empty in Manual mode), whether the question was about a DAC's outputs, and the sequence's `changed` or `made`.
  If that sequence is now for another kind of device, the answer is 409 `sequence_changed` and nothing is made. A sequence
  that was changed and is still for the same kind of device is accepted. A script can leave `shown` out.
  Since 0.55.0, whether the window or a script makes the project:
  - `path` is the project's wiring: `{mode: "Unbalanced"}`, `{mode: "Balanced"}`, or `{mode: "Mixed", out, in}` with each
    end `Unbalanced` or `Balanced`. It sets `path.mode`, `path.out` and `path.in`. In a project for a DAC, `out` is the DAC's
    own output, and `dac.output` is set to match. Use `out` and `in` only with `Mixed`. Anything else is refused (400
    `bad_request` or `invalid_setting`) and nothing is made. The window always asks for the wiring, and sends no `template`, `location` or `folder` (since 0.56.0). If a script leaves `path` out, the
    project has the default wiring (since 0.59.0): `path.mode` is `Balanced` and `dac.output` is `Unbalanced`.
  - Signal source depends on the device of the Test sequence (`fields.kind`). For a DAC, `dac.source` is `Test files`,
    `dac.player` is `This computer` and `dac.device` is empty (no playback device is chosen). For every other sequence and
    for Manual mode, `dac.source` is `Analyzer outputs` and `tvf.source` is `The analyzer`. A later change of
    `session.kind` does not change the source.
  - Since 0.59.0, every other setting starts at its default, the `default` that `GET /schema` gives (the limits: see
    below), whatever project was open before and whatever the settings in force are. This includes the generator level of
    each page and the settings of the `analyzer` group: a connected analyzer that runs
    at another sample rate is connected again at 48 kHz, as when a project is opened. It also includes the settings
    that describe the device or its connection to the analyzer. A script has to send them for each project: External
    attenuation (`path.pad`), Probe / preamp gain and the divider's rating (`path.extL`, `path.extR`, `path.extMaxV`), the
    dBrG reference (`path.genUnit`, `path.genRef`), the DUT gain and the typed
    dBr reference (`thd.extGain`, `thd.dbrRef`, `thd.dbrVal`, `gen.extGain`, `gen.dbrRef`, `gen.dbrVal`, `noise.extGain`),
    the SNR reference and the input termination of Noise & hum (`noise.snrRef`, `noise.input`, `noise.inputOhms`),
    `fr.cal` and `fr.corr`, the shunt capacitance (`imp.cin`, `zout.cin`) and the permission to measure with no load
    (`zout.openOk`). With an attenuator fitted and no External attenuation set, the level at the device is lower by that
    amount. Nothing is saved beside the
    settings: no weighting curve (`userWeighting`), path calibration or correction curve (`frCorrection`), limit curves or limits on other
    readings (`moreLimits`), and no loudspeaker (`GET /speaker`). Only `analyzer.demo` does not change, because it
    selects the analyzer that the app uses. In earlier versions, most settings started with the values in force. Send
    the settings that a script needs after the project is created, with `PATCH /settings`.
  - The limits are turned off (`limits.on` is false). Each limit starts at the default for the Test sequence, and Noise &
    hum is judged by the level (`noise.grade`).
  - The settings of a `template` replace all of these, including Signal source. A template with complete wiring also
    replaces `path`. If it has no `dac.output`, a DAC's own output follows the output end of that wiring. An
    `analyzer.demoDevice` in the template does not change the wiring or the Project page's fields. If the template
    has only part of a wiring (`path.mode` `Mixed` without both ends, for example) and you send `path`, only the wiring
    you send is used. `path.mode`, `path.out`, `path.in` and `dac.output` in the template are ignored. An
    imported loudspeaker is not part of a template, so a `zout.spk` of `Imported` in a template is not used. Since
    0.59.0, a template never turns on `zout.openOk` (Open-circuit measurement), in a new project or an open one.
    `ignored` says so.
  - Since 0.59.0, the project is saved with the template's settings before the analyzer follows it, and the analyzer
    is reconnected at most once. If it can't be connected, the project is still created and opened with every setting,
    and `status.error` gives the reason, as it does when a project is opened.
  - A setting of the template that cannot be used here is left out. This is the case for 384 kHz on an analyzer that does not
    offer it, and for a setting or a choice that this version does not have.
  - The other settings of the template are checked together with the rest of the new project. If they fit, all of them are
    used. If they do not, the template's wiring, Signal source and sample rates are used first. The template's other
    settings are then tried one after another, and each one that does not fit is left out. For example, with `dac.capture` at
    192 kHz instead of 384 kHz, a `dac.bandEdge` of 90 kHz is left out. A setting that is left out starts as it would
    without the template. A template never prevents a project from being made.
  - With a `template`, each setting that was left out is listed in `ignored` in the answer, `["group.key: why", ...]` as in
    `POST /setup`. The list is empty if every setting was used. The project's log has the same list.
  - If a default conflicts with a setting from this request, or from a template whose settings fit together, it
    changes to the nearest value that fits. If the template's settings are tried one after another (see above), only
    its wiring, Signal source and sample rates can change a default. Any other template setting is left out if it does
    not fit the defaults or the settings already used. This applies to every rule by which `PATCH /settings` refuses
    one setting because of another:
    - if the template gives one end of a sweep or of a custom band and the other end does not fit it, the other end starts just
      beside it: one step of its third figure away, or 0.1 dB for a level in dBV. With `tvl.to` at −60 dBV, `tvl.from`,
      −40 dBV by default, becomes −60.1 dBV. The tones of Intermodulation do the same. `gen.on` and `gen.period` do so in
      whole cycles. `maxout.startLevel` and `maxout.top` become equal;
    - a level, a power or a voltage that is played, or that is reached at the device's output, starts no higher than
      its default. If no such value fits, the template's setting is left out. With `tvl.drive` at `Output watts`, a
      `tvl.fromW` of 20 W is left out, because `tvl.toW` is 10 W by default;
    - the analyzer's sample rate is raised if the template has a frequency above what 48 kHz allows, and an FFT size if a
      custom band holds none of its bins.

    A generator signal, a mode or a Level control (`drive`) never changes to make frequencies or levels fit.

    A setting that was given is never changed. It is used as given, or it is left out and listed in `ignored`.
- `POST /api/v1/projects/open` `{path}` → `{project}` (404 `no_such_project`, 409 `session_unreadable`, 409
  `project_in_use` when another running process holds the project). Since 0.54.0, `{reopen: id}` instead of `path` opens
  the project that the state's `reopen` offers. 409 `project_open` if a project is already open, 409 `offer_gone` if the
  offer is no longer valid, 400 `bad_request` if both `path` and `reopen` are sent. The project's
  settings come with it, the `analyzer` group's included: while connected, the analyzer is connected again at the
  project's `analyzer.rate` (and, in demo mode, its `analyzer.demoDevice`) when that differs from the one in use, and
  otherwise takes the project's `analyzer.outRange`, `analyzer.settle` and `analyzer.relock` at once. If it can't be
  opened at that rate the project still opens, the analyzer is left disconnected and `status.error` says why.
  A setting that is missing from the project file starts at its default. If a value in the file has the wrong type, or a run has no
  `meas`, the project is refused (409 `session_unreadable`) and the open project stays open. If opening fails later for any
  other reason, the hookup must be confirmed again, and the project that was open either stays open or is closed.
- `PATCH /api/v1/project` `{name?, dut?, device?, load?, ...}` → `{project}`: edit its fields, any of those
  `POST /projects` takes, as `PATCH /settings` `{session: {...}}` would (the folder keeps its name; while a sequence
  runs, its rating, the rating's unit and load, the load and `dut` are held: 409 `busy`, see `PATCH /settings`).
- `POST /api/v1/project/save-as` `{name?, location? | folder?, includeRuns?: true}` → `{project}`: copy it and continue in the
  copy; the original is left as it was. Without its runs the copy is a template for the next unit of the same design:
  no runs, log, trash or sequence runs, and the levels each sequence is to run at saved, as are the reference curves
  (`/references`, the design's simulations), their files with them.
- `POST /api/v1/project/close` `{reopen?: false, project?}` → `{closed: true}`: close the project and show the Projects
  page (the window's Projects button, in the top bar and the Go menu, and Close project). Refused 409 `busy` while a
  measurement runs or a report is written. Its settings and saved runs are not affected. Its hookup confirmation, Undo and
  Redo history and graph overlays are cleared. Any unsaved continuous reading is lost. With no project open, nothing
  changes.

  Since 0.54.0, it answers when the outputs have stopped. Continuous mode and the tone between runs are stopped first, and
  a block already sent to the analyzer plays to its end before the project closes. If that takes more than a few seconds,
  the project stays open (409 `still_playing`).

  Since 0.54.0, `project` is the folder of the project to close (the state's `project.path`). If another project is open,
  nothing is closed (409 `project_changed`). `reopen: true`, which needs `project` (else 400
  `bad_request`), shows the Analyzer page instead and has it offer the project again: the state's `reopen` then holds
  it. It is what the window's Close the project and characterise sends before it opens the characterisation sheet,
  since the window characterises the analyzer only with no project open. A script does not need to close the project.
  `POST /analyzer/characterise` still runs with a project open, never above the project's Generator level limit. Closing
  without `reopen` offers nothing.
- `DELETE /api/v1/project` `{confirm: its name}`: close it
  and move its folder, runs and all, to the Trash (400 `confirm_name` if the name doesn't match). Before 0.56.0 the folder
  was erased. If it can't be moved, the project is closed, nothing is deleted and the answer is 500 `not_deleted`. Since
  0.56.0, a project whose folder or project file is a link (409 `not_a_project`) or has another project inside it (409 `holds_a_project`) is
  not deleted and stays open.
- `DELETE /api/v1/projects` `{projects: [{path, confirm: its name, who?}]}` → `{deleted: [path], failed: [{path, name, code, say}]}`
  (since 0.56.0): move projects that are not open to the Trash, runs and all. Use the `path`, the name and the
  `who` from `known`. A project that can't be deleted is in `failed`, and the others are still deleted. `code` is one of:
  - `no_such_project`: it is not in `known`;
  - `project_open`, `project_in_use`: it is open here, or in another running program;
  - `project_changed`: `who` is not the identity of the project that is there now. A `who` of `null` matches no project. If you
    leave `who` out, the identity is not checked;
  - `confirm_name`: the name is not its name;
  - `not_a_project`: it is a link, or a folder whose project file is a link, belongs to another program or can't be opened by
    this version;
  - `holds_a_project`: another project is inside its folder;
  - `not_deleted`: it could not be moved.

  No other program can open a project between these checks and the move. The whole request is refused, 409 `busy`, while a
  measurement runs, in continuous mode, or while a report is written.
- `DELETE /api/v1/projects/recent` `{path}`: take one off the recent list; nothing on disk is touched. The path as the
  list gives it, or one that comes to the same place; 404 `no_such_project` when none on the list is there (nothing is
  taken off).
- `PATCH /api/v1/prefs` `{openLastAtStart?: bool, followRuns?: bool, resultLayout?, checkForRelease?: bool}`. `followRuns` (on unless turned off; in the window
  under Scripts and the API on the Analyzer page): the window goes to whatever starts running. The state carries the
  preferences as `prefs`.
  Saved preferences that can't be read are kept as `prefs.unreadable.json` in the app's own folder (then
  `prefs.unreadable-2.json` and so on). The defaults are used, with `checkForRelease` off, and the app's log says so.
  `resultLayout` (Result layout in the window, under the button Cards): the layout of the results on every measurement
  page, `"columns"` (Stacked columns, the default) or `"ledger"` (Ledger, one result per row). Any other value is
  refused with 400 `bad_request`. It applies to every measurement page. With `"columns"`, Level & distortion shows its
  live cards in continuous mode and before its first run. The app saves the setting, so it survives a restart, and a
  script can read and set it with no window open. It changes no result, report or export.
  `checkForRelease` (Check at startup in the window, under New releases on the Analyzer page; on unless turned off): when the
  app opens with its window, it asks `api.github.com` once, in the background, for the latest release. It sends its own name and
  version and nothing else, follows no redirect, and gives up after 5 seconds in all. The state's `newRelease` then names a newer one,
  never a draft or a pre-release. GitHub is not asked with `--headless`, or if the preference can't be read. The app
  downloads and installs nothing. A change takes effect the next time the app is opened.
- `POST /api/v1/dialog` `{start?, kind?, types?, name?}` → `{path}` (`null` if cancelled; for `project`, `{path, folder}`, with `folder` true if it is a folder): ask the person at the window to
  choose a folder (`kind` `folder`, the default), a file to open (`open`), where to save one (`save`) or, since 0.56.0, a project's folder or
  its `.zip` (`project`). Only with a window (409 `no_window` when headless): from a script, give paths.
- `GET /api/v1/log?after=N`: the open project's events (connections, hookup confirmations with who and how, runs,
  live, reports, errors with a short trace), each `{n, at, kind, text, ...}`; with no project open, the app's own
  (the latest 200 saved, numbered on from the app's start).
  The project file holds at most 500 entries, the latest; older ones are moved, a line of JSON each, to `log.old.jsonl` beside it
  (turned over at 2 MB into `log.old.1.jsonl`…, four files in all), and `?all=1` returns them too, oldest first. The
  app's own log across projects is the file `~/.timbrescope/events.log` (one line an event, with the project's name and a mark of its folder, `[name] #xxxxxxxx`, so that two projects
  of one name in different places are told apart; the app's own lines `[-]`; turned over at about 1 MB, three old files saved). Each run of the app begins there with a line naming its process
  id, port, mode (demo or hardware) and projects folder, and ends with `Stopping: <why>` (the window closed, Quit, the
  Mac logging out, restarting or shutting down, a signal, or `POST /api/v1/quit` with the caller's User-Agent) and
  `Stopped (exit N)`. A crash Python can't catch
  leaves the threads' traces in `~/.timbrescope/crash.log`. A project's log line reaches its file within about two
  seconds, with the lines that follow it (sooner when a run is saved, the project is closed or changed, or the app
  quits): the file is written once for a burst of lines, not whole at every line. `~/.timbrescope/app.log`, what the app prints when Timbrescope.app starts
  it (between a start line and an exit line with the exit code), is turned over at the same size when the app starts. The diagnostics bundle carries the last 3000 lines of each (of `events.log`, the open project's lines and the app's own).

## The window and the API, page for page

The window has no way into the app but this API, so nothing it shows is out of a script's reach. The table says, for
each page, how to start what it measures and where its data comes back. `tests/test_api_audit.py` holds the app to
it: it runs every measurement over HTTP on the simulated analyzer and fetches each item below, checks that every route
has a method in the Python client, that every address the window's code calls is a route, and that every click the
window answers is listed with the route it comes to (or as a draft that a named route sends, or as looks only): a
click added without its route fails the test.

Every measurement is started the same way and gives its data the same way:

| In the window | Through the API |
| --- | --- |
| Its settings, panel by panel | `PATCH /api/v1/settings` `{measurement: {...}}`; `GET /api/v1/schema` lists every setting, its choices and limits |
| Run (Once, on the pages that go live) | `POST /api/v1/run` `{measurement}` → a job; `GET /api/v1/jobs/{id}/wait` |
| A run that stops to ask (a load swap, a rewiring, a sequence's question) | the job is `waiting` with `prompt`; `POST /api/v1/jobs/{id}/continue` |
| Stop | `POST /api/v1/jobs/{id}/cancel` (a sweep saves the steps it made) |
| The tiles and the tables under the graph | `GET /api/v1/results/{m}` (`results.channels`, `steps`, `harmonics`, `at`…); `/readings` for them as rows of text |
| The graph, every view of it | the arrays in `results.graph`; `GET /api/v1/results/{m}/plot.png?view=`; `POST /api/v1/export/png` (overlays, zoom, title, stamp) |
| Zooming into a spectrum | `GET /api/v1/results/{m}/spectrum?fmin=&fmax=` |
| A step's own spectrum and waveform (the sweeps) | `GET /api/v1/runs/{id}/steps/{i}` |
| The film strip: a run on file | `GET /api/v1/runs`, `GET /api/v1/runs/{id}` (settings, results, verdict, flags), `/results` (recalculated), `/plot.png` |
| Data (CSV) | `GET /api/v1/runs/{id}/data.csv`, or `POST /api/v1/report` `{format: "csv"}` |
| WAV | `GET /api/v1/runs/{id}/audio.wav`, `POST /api/v1/runs/{id}/audio` |
| Overlay, note, name, notes on the graph, delete, restore | `PUT /api/v1/overlays/{m}`, `PUT /api/v1/runs/{id}/note`, `/name`, `/annotations`, `DELETE /api/v1/runs/{id}`, `POST /api/v1/trash/{id}/restore` |
| Limits and PASS/FAIL | `limits.*` in the settings; `verdict` beside every result |
| More limits: a limit on any reading, a limit curve typed, imported or drawn on the graph | `PUT /api/v1/limits/rules`; `PATCH /api/v1/limits/rules` (one edit); `PUT`/`DELETE /api/v1/limits/curve/{fr\|tvf}` (`{points: [[Hz, lowest, highest]]}` or `{path}`); `GET /api/v1/limits` |
| Undo, redo, a card's Reset card, the Reset under a setting, the Undo on a changed setting's row and Undo all | `POST /api/v1/settings/undo`, `/redo`, `/defaults` `{keys}`, `/revert` (`{group, key}`; `{kind: "all"}`) |
| A spectrum on a linear frequency axis | the setting `fscale` (`thd`, `noise`); the columns of `graph.spectrum` follow it (`lin`) |
| The harmonics as bars over their table | `results.channels.{L,R}.harmonics` (`dbc`, `floorDbc`, `phase` per harmonic) |
| Runs side by side under the graph, and as a file | `GET /api/v1/compare/{m}`, `POST /api/v1/compare/{m}/save`; in a report, `sections.combined` (the runs of one measurement on one chart, their readings side by side after it) |
| Report | `POST /api/v1/report` (every choice of the sheet is a field of the body) |
| The warnings that stay up (clipped, lost data, a glitch, the input range raised, the inputs past their limit) | `alerts` in the state; `POST /api/v1/alerts/clear` |
| The Guide's topics | `GET /api/v1/help` |

What differs from page to page:

| Page | `{m}` | Besides the above |
| --- | --- | --- |
| Level & distortion | `thd` | live: `POST /api/v1/live/start`, `GET /api/v1/live/latest`, `/live/keep`, `/live/record`, `/live/peak/reset`, `/live/stop`; a simulated transient beside it: `POST /api/v1/references` |
| Frequency response | `fr` | calibration and correction: `/api/v1/fr/calibration`, `/fr/curve`, `/fr/correction`; simulations: `/api/v1/references`; repeat: `POST /api/v1/repeat` |
| Noise & hum | `noise` | live, as Level & distortion |
| Frequency sweep, Level sweep | `tvf`, `tvl` | nested runs come back as several `runIds` of one job; repeat; tones from an outside source and a test file of them: `tvf.source`, `POST /api/v1/tvf/testfile` |
| Crosstalk sweep | `xtalk` | repeat |
| Output & input impedance | `zout` | stops for the load swap, or (`zout.side` `Input`) for the series resistors: continue the job; into a loudspeaker: `/api/v1/speaker` |
| CMRR | `cmrr` | stops for the rewiring: continue the job |
| Square & triangle response | `wave` | repeat |
| IMD | `imd` | repeat |
| Maximum output | `maxout` | repeat |
| Data logging | `trend` | readings, not a recording: no WAV |
| Switching transients | `pop` | listens only |
| Wow & flutter | `wf` | listens only, unless `wf.source` is `"The analyzer"` |
| Signal generator | `gen` | a file to play is the setting `gen.file`; repeat |
| Impedance | `imp` | needs `session.dut` `"jig"`; repeat |
| The DAC's own (device and path, noise modulation, out of band, low-level signals, J-test & jitter, impulse & step response) | `dac`, `nmod`, `oob`, `lowlevel`, `jtest`, `impulse` | need `dac.source` `"Audio device"` or `"Test files"` (`impulse`: `"Test files"` alone); the analyzer's outputs play nothing |
| Several measurements as one job (no button: a script's shorthand) | | `POST /api/v1/sequence` `{measurements}` |
| A sweep drawing itself while it runs | | `GET /api/v1/jobs/{id}/points` |
| Test sequences | | `GET`/`POST /api/v1/recipes`, `/recipes/{id}` (`GET`, `PUT`, `DELETE`), `/copy`, `/run`, `/export`, `/levels`; `POST /api/v1/recipes/check`, `/recipes/load-preset`, `/recipes/import`; `GET /api/v1/recipe-runs`; the analyzer's baseline: `/api/v1/baseline` |
| Analyzer, Signal path, Project | | `/api/v1/connect`, `/status`, `/calibration`, `/hookup`, `/generator-reference`, `/weighting`, `/project`, `/projects`, `/setup`, `/templates`, `/presets`, `/runs/export`, `/runs/import`, `/log`, `/diagnostics/bundle`, `/parts`, `/prefs`; what to do when the analyzer is unplugged: `analyzer.reconnect` |

How the window looks is the window's own, not the app's: the appearance and layout, the date form, folded panels,
which tiles show, the order a table is sorted in, the graph's height and zoom, which channel's trace is hidden,
cursors and pins. A script can ask the window for every one of them and read back how it looks: see the next section.
What a script can't do is answer a native file dialog (`POST /api/v1/dialog` opens one in the window for whoever sits
at the Mac; a script passes the path instead) or type into a form the person has half filled in.

## The window shows what a script does

The window is one more client of this API: it follows the state and fetches what its page needs. So with the window
open, whatever a script does shows there as it happens, without a click:

| A script | The window |
| --- | --- |
| changes a setting, undoes one, applies a setup | the field in its panel, the "Next run" box at the head of the settings, and the changed rows and the card that counts them follow |
| confirms or withdraws the hookup | the hookup chip, and Check in the bar |
| starts a run, a repeat, a `/sequence` job, a sequence | goes to the measurement's page (each one's in turn), shows the progress line step by step and Stop in the bar, and draws a sweep's curve point by point as it is measured; when it ends, the tiles, the graph, the verdict and a new card in the film strip |
| a job waits for the bench | the waiting banner with what to do, and Continue (either side may answer) |
| starts live mode, changes a level while live, saves, stops | goes to the page and reads live, block after block |
| puts a run on show, lays runs over the graph, names, notes, deletes or restores one, writes notes on its graph | the page, the graph and the film strip follow |
| chooses a graph's view (`{m}.view`, `{m}.show`…), a limit, a limit curve, a correction or weighting curve | the graph and the verdict are redrawn |
| shows a page (`PUT /api/v1/view`), opens, renames or closes a project, changes a preference | the same in the window |

Going to the page of what runs is the one thing done for a script's sake. `show: false` with the call leaves the
window where it is; the preference `followRuns` (`PATCH /api/v1/prefs`, or Scripts and the API on the window's
Analyzer page) turns it off for every call that doesn't say `show: true`. The window's own sequences leave `show` to the
preference: with it on, the window goes to the Test sequences page as the sequence starts and stays there, its table
following each step (since 0.52.0; before, it went to each step's page as it ran and ended on the last step's); turned
off, whoever started one there stays where they were.

### Asking the window, and reading how it looks

`POST /api/v1/window` `{command, args?, timeout?}` asks the window to do something of its own. The reply is `{n,
command, done, reason, window}`: `done` is true once the window has done it; false, with `reason`, when no window
answered within `timeout` seconds (3 unless given, 30 at most; the app is headless, or the window is still loading)
or the command had nothing to do just now (no zoom to take back, an `x` off the graph, a page that has no such
button). 400 `bad_command` for a command that doesn't exist. `window` is how the window looks afterwards (`null`
when none answered), and the command `looks` asks for that alone.

| Command | `args` | What it does |
| --- | --- | --- |
| `looks` | | nothing: the reply's `window` is the point |
| `theme-dark`, `theme-light`, `theme-auto`, `theme-toggle` | | the appearance |
| `layout-A`, `layout-B`, `layout-C`, `layout-D`, `layout-next` | | how a measurement's page is arranged: the settings on the right (`A`), on the left (`B`), above (`C`), or on the right with the graph ahead of the cards (`D`, Graph first); `layout-next` goes round the four |
| `guide`, `explain`, `topic-KEY`, `topic-close` | | the Guide, the numbered tour, one topic (keys as in `GET /api/v1/help`) |
| `page-PAGE`, `find` | | a page; the cursor in the list's search box. `page-projects` (since 0.54.0) presses the top bar's Projects: with a project open, it closes the project |
| `run`, `once`, `repeat`, `stop`, `check`, `undo`, `redo`, `run-older`, `run-newer` | | press the window's own buttons (Run there opens the hookup sheet for the person when the hookup isn't confirmed); `run` runs as the page is set (once, or until stopped when Continuous is pressed beside it), `once` runs once and `repeat` runs until stopped whatever Continuous says (`repeat` only where the page can repeat) |
| `run-mode` | `on` (true or false; left out, it flips) | Continuous beside Run, on the pages that can run both ways |
| `mono-toggle` | | traces told apart by line, not colour |
| `zoom` | `{x0, x1, y0?, y1?}` | the graph on show, in its own units (Hz and dB on a spectrum); `zoom-back`, `zoom-reset` undo it |
| `cursor` | `{x}` | the cursor at `x`: the reply's `window.cursor` has what it reads; `cursor-clear` |
| `pin` | `{x}` | a reading pinned at `x` (on a spectrum with snap on, at the nearest peak); four at most; `pin-remove` `{n}`, `pins-clear` |
| `marker` | `{id}` | a marker's card (`tone`, `H2`, `H3` …: `window.graph.markers` lists them); `marker-close` |
| `channel` | `{channel: "L"\|"R", shown?}` | a channel's trace shown or hidden (left out: flipped) |
| `snap` | `{on?}` | whether the cursor snaps to peaks |
| `plot-height` | `{px}` | the graph's height, 200 to 1600 |
| `stimulus` | `{stimulus}` | on a page drawn from its presentation (Level & distortion), the graph's tone or level, by its code (`t60`) |
| `graph-view` | `{view}` | the same page's graph view, by the presentation's id (a DAC run: `spectrum`, `density`, `checks`, ...) |
| `fitted` | `{on?}` | a DAC run's spectrum: its fitted tones as stems over it, or not |
| `dates` | `{format: "Auto"\|"ISO"\|"Day first"\|"Month first"}` | how dates are written |
| `descriptions` | `{on?}` | Show descriptions: the one-line explanations under the settings and under the cards' titles, on every page (left out: flipped) |
| `fold` | `{panel: "thd:Generator", folded?}` | a settings panel folded or opened, by page and title |
| `tile` | `{tile, shown?}` | a reading's tile on the page on show (`window.tiles` lists the keys); `tiles-all` brings all back. On a page drawn from its presentation (Level & distortion, the stepped sweeps) a card by its figure id (`window.tiles` lists them) or by the tile key it had before (`gainspread`, `best`, `at0` …: every card of that key) |
| `sort` | `{table, column, descending?}` | a table by one of its columns (`steps-tvf` and `steps-tvl` by `x`, `i` (as played), `Lthdn` …, or a heading as the window names it, `THD+N L`; `harm`; `spurs`; `marks`); a step table's note column doesn't sort |

`window`: `{page, layout, theme, appearance, dates, mono, channels {L, R}, snap, guide, topic, explain, descriptions,
folded: [...], tiles: [...] (a presentation page's: its cards' figure ids), tilesOff: [...], sort (a step table's: `{"steps-tvf": {column,
descending}}`, its column by index), plotHeight, find, graph: {kind, title, view, xUnit, yUnit, x: [lo, hi], y: [lo,
hi], log, zoomed, markers: [...], marker}, cursor: {x, readings: [...]}, pins: [{x, readings}]}`. `layout` is `A`, `B`,
`C` or `D` (Graph first), as the commands above set it. `plotHeight` is the height drawn: with the graph first it
can be less than the height stored (`plot-height`). `readings` are the lines the window shows beside the cursor, as
text. These are the window's own: they are not saved with the project,
and another window (or none) has others. For numbers to compute with, use the results (`GET /results/{m}`,
`/spectrum`): the cursor reads the same arrays.

```python
c.open_run("r0007")                                   # the run on show, its page up
w = c.window("cursor", x=1000)["window"]              # None if no window is open
print(w["cursor"]["readings"])                        # ['995.9 Hz', 'L −12.0 dBV', 'R −12.0 dBV'] (snapped to the tone's bin)
c.window("pin", x=3000); c.window("zoom", x0=500, x1=5000)
```

`scripts/window_follows_api.py` checks all of this against the real window (kept off screen) on the simulated
analyzer: it drives the app over HTTP and reads the window's own page after each step; `--shots DIR` saves pictures;
`--hw` does the listening part on the QA403, and `--hw --tones "who confirmed the hookup"` all of it.

## The window: pages, self-test, quitting

- `GET /api/v1/view`, `PUT /api/v1/view` `{page}`: show a page in the window, for example to show the person a
  result.

  Since 0.54.0, with no project open, the window shows one of two pages, given by `view.page` here and in
  `GET /state`: `projects`, the Projects page, or `analyzer`, the Analyzer page. The Analyzer page then leaves out what a project saves: the sample rate, the settling times, the generator's safety settings, automatic
  reconnection and the demo device. (The settings themselves can still be changed over the API, as before.) With no project open the
  simulated analyzer of demo mode is a bare loopback, whatever `analyzer.demoDevice` says; a project that is opened gets
  its own device back. `PUT` either
  one to show it. The window shows the same page after a reload. When the app starts, or a project is closed or deleted, it shows
  `projects` (`analyzer` for a project closed with `reopen`, above). `PUT` of a project's own page with no project open is
  accepted as before. That page is shown when a project is next opened, and the answer gives the page shown now. With a project open, `PUT` `projects` is refused, 409
  `project_open`: showing the Projects page means closing the project, `POST /project/close`.
- `POST /api/v1/window/front` (no body) → `{window, front}`: bring the window to the front: the app shown again if it
  was hidden (Cmd-H), the window back from the Dock if it was minimised, put in front of other apps' windows, and the
  app made active (macOS may decline to make an app active while another is in use; the window is in front all the
  same). `front` is true once the window has done it, false when it couldn't within 3 s (it then does it as soon as
  it can). An app with a window answers `window: true` from the moment its API answers, while it is still starting
  (the analyzer connecting, the window not yet open): its window is brought forward once it is open, and `front` is
  true if that is within the 3 s. Headless there is no window to show: `{window: false, front: false}`, and the same
  for a self-test's hidden window. This is what opening Timbrescope.app while the app runs asks for (see
  [Starting the app](#starting-the-app)).
- `POST /api/v1/selftest`, `GET /api/v1/selftest`: the window's self-test reports here (`--smoke`).
- `POST /api/v1/quit`: the app leaves the analyzer at rest, closes the window and exits. Every way of ending the app
  goes through the same shutdown: this call, closing the window, Quit (the menu, Cmd-Q, the Dock), a logout, restart or
  shut-down of the Mac (which the app lets go on), Ctrl-C, SIGTERM and SIGHUP (left alone when the app was started to
  ignore it, as under `nohup`). From its first moment nothing new starts (a start is refused with 409 `busy`, "The app
  is quitting: …"). A running job is cancelled (its log line says the app was quitting) and its outputs silenced at
  once, a job waiting at the bench is woken to end, and the relock measurement is stopped; live and the tone kept
  between runs stop at that first moment, and a run ending under Generator on starts no tone; they are waited for, up
  to 10 s. The outputs go silent and are disarmed, the analyzer stops streaming and is let go, and `events.log` says why
  the app stopped and with what exit code. One still running after the wait (live's reader among them) keeps the
  analyzer and the DAC (the log says so): they are let go at the process's end, never under it. A report being
  written into the open project, and an archive of it being written (`/project/export`, `/runs/export`), are waited
  for with the rest; once nothing still runs and no report or archive is still being written, the open project is let
  go (no longer held in use), and one still writing at the end of the wait keeps it held. With the window, a signal sent while one of its native dialogs (choosing a file or a folder) is
  open is acted on when the dialog closes.
- Asking before quitting: `GET /api/v1/quit/ask`, `POST /api/v1/quit/answer` `{answer}`. With the window, the red
  button, Cmd-W and Quit (the menu, Cmd-Q, the Dock) ask first while a job runs or waits at the bench, live mode plays,
  or the tone kept between runs plays (as `outputOn` says: not once live or the tone has ended by itself, on an error
  or a lost analyzer). The close is called off, the window comes to the front and the state's
  `quitAsk` becomes `{n, question}`, the question being "A measurement is running. Quit anyway? The outputs go silent
  and the run is saved as cancelled." (for a job) or "A tone is playing. Quit anyway? The outputs go silent." (live
  mode or the tone). The window puts it with two buttons, Quit and Keep running, and sends the answer: `{answer:
  "quit"}` quits as `POST /api/v1/quit` does (`{quitting: true}`; the log says Quit was chosen in the window, and the
  job is saved `cancelled`), `{answer: "keep"}` takes the question away (`quitAsk` back to `null`; `{quitting: false}`)
  and nothing stops; any other answer is 400 `bad_request`. Closing or quitting again while the question is out goes
  ahead without asking again. The question follows what plays: when the run ends or the tone stops before it is
  answered, `quitAsk` goes back to `null`; when a run ends with the tone kept on, its words become the tone's.
  `GET /api/v1/quit/ask` says whether quitting now would ask, `{ask, question, asked}`
  (`question` null when nothing would stop; `asked` the question out now, or `null`). Nothing else asks:
  `POST /api/v1/quit`, the signals, a logout, restart or shut-down, and the headless app quit at once.

- The API can't uninstall the app. Use Uninstall Timbrescope in the Timbrescope menu
  ([README](../README.md#remove-it)). While it is under way, every request but `GET /api/v1` is refused with 409 `busy`.

## Errors

Errors are JSON with an HTTP status: `{"error": {"code": "...", "message": "...", ...}}`. The message is written to be
shown to a person.

| Status | Code | When |
|---|---|---|
| 400 | `invalid_setting` | a setting's value is out of range, of the wrong type, or inconsistent (`group`, `key` say which) |
| 400 | `above_ceiling` | the measurement would play above the ceiling at the device (0 dBV for a level given at the generator) |
| 400 | `above_output` | with an attenuator after the outputs (`path.pad`), the level asks more of the analyzer's outputs than they give; the message says the most the device can be given |
| 400 | `pad_in_the_way` | the input's impedance (`zout.side` `Input`) is read from the analyzer's own outputs: not through an attenuator |
| 400 | `drive_unmet` | a level set at the output can't be: watts with no load named, or more than 40 V peak on the inputs; or Crosstalk with one channel playing |
| 400 | `imp_setup` | impedance needs the jig named on the Project page, its resistor, and unbalanced wiring |
| 409 | `jig_connected` | the Project page says the impedance jig is connected: only Impedance plays into it |
| 400 | `zout_setup` | output impedance can't run as set: no device, the same load twice, or no load without `zout.openOk` |
| 400 | `not_in_sequence` | `zout`, `cmrr` and `imp` stop for the bench to be changed: none can be in a `/sequence` job; `zout` and `cmrr` run on their own or in a saved test sequence, `imp` on its own |
| 400 | `empty_sequence` | `POST /sequence` without its list of measurements |
| 400 | `bad_command` | `POST /window` with a command the window doesn't have |
| 409 | `not_waiting` | continue was sent to a job that isn't waiting |
| 409 | `prompt_changed` | continue named a prompt (`prompt`, its `prompt.n`) that isn't the one up: one answered already, so the job asks something else now, or a number the job never showed (the message says which, and quotes the prompt up); nothing was carried on |
| 400 | `hookup_incomplete` | the confirmation didn't confirm every check |
| 409 | `hookup_changed` | the `key` of the hookup confirmation is no longer valid: the hookup changed after the checks were read, or they were read in another project or before this one was opened. The message says which. Nothing is recorded |
| 409 | `plan_changed` | the `plan` sent with a sequence's run is out of date: the sequence, or what it plays, has changed since `GET /hookup?recipe=<id>`. Nothing plays, and the hookup's confirmation ends |
| 400 | `bad_request` | a body field the call doesn't take (`fields` names them, `allowed` lists what it takes: see [Conventions](#conventions)); or a field's value of the wrong kind; or a hookup confirmation without a usable `by` or without its `key` (a job's Continue without one is not refused: it is recorded as the project's operator, else this computer's user); or a job's Continue without the `prompt` it answers |
| 400 | `bad_json`, `bad_query`, `bad_request`, `bad_format`, `bad_page`, `bad_measurement`, `wrong_measurement`, `not_live` | the request itself |
| 401 | `unauthorised` | no token, or the wrong one |
| 403 | `bad_host`, `bad_origin` | not a local request |
| 404 | `not_found`, `no_such_run`, `no_such_job`, `no_such_project`, `no_such_file`, `nothing_on_show` | |
| 405 | `method_not_allowed` | |
| 409 | `hookup_not_confirmed` | a tone needs the hookup confirmed |
| 409 | `not_connected`, `analyzer_not_found`, `analyzer_busy` | the analyzer isn't there or is held elsewhere |
| 409 | `other_analyzer` | `POST /api/v1/analyzer/relock`: a different analyzer answered after the rate changed, or a serial number can't be read |
| 409 | `rate_mismatch` | a run, sequence, live start or recording while the analyzer runs at a sample rate other than `analyzer.rate`: connect again (`POST /api/v1/connect`) first |
| 409 | `busy` | a job is running or waiting, or the relock is being measured (while a test sequence runs, also every request that writes, but for the few under [Settings while a sequence runs](#settings-while-a-sequence-runs)); a report being written holds its project open (opening, making, importing, copying or closing a project); the app is quitting (every start refused from the first moment of shutdown) |
| 409 | `settings_not_back` | the settings from before a sequence's run could not be put back: nothing plays, no connection is made and no setting is changed until they are (`POST /settings/put-back`), or the project is opened again |
| 409 | `nothing_to_put_back` | `POST /settings/put-back` with the settings from before the sequence in force |
| 409 | `run_of_sequence` | `POST /settings/revert`, or `POST /runs/{id}/open` with `settings: "run"`, of a run that a sequence's step made: its settings are the step's, and can't be applied to the page |
| 409 | `not_live` | `POST /live/record`, or resetting the peak hold, with live mode off |
| 409 | `not_recording` | `POST /live/record/stop` or `POST /capture/stop` with nothing recording |
| 409 | `nothing_live`, `nothing_on_show`, `nothing_to_report` | |
| 409 | `session_unreadable` | the project's file can't be read, was changed or damaged, or is from a newer version |
| 409 | `project_in_use` | the project is held by another running process (another Timbrescope, or a command saving a run in it) |
| 409 | `project_changed` | a run recalculated through the programming interface was to be saved, but the project was closed or opened again during the analysis: nothing was saved; or a run moved to the trash or back, the trash emptied or the project deleted after waiting for an archive being written, while another project was opened: nothing was done |
| 409 | `no_such_run` | a run recalculated through the programming interface was to be saved, but it went to the trash during the analysis: nothing was saved, and no run number was used |
| 409 | `no_project` | measuring, live, runs and reports need an open project |
| 409 | `project_exists` | a new project or a copy would go where something already is |
| 409 | `recipe_exists` | a sequence of yours already has that name, or the file that name makes already holds one, or a file of that name is in the folder but can't be read: `id`, `name`, `file`, `by` (`name`, `id` or `file`) and, for an unreadable file, `error` say which; send `ifExists: "replace"` to write over it |
| 409 | `builtin_recipe` | a built-in sequence can't be changed or deleted; and its name is refused on `POST /recipes` with `ifExists` `refuse` or `replace`, and on `PUT` when the name changes to one |
| 400 | `bad_level` | a level or choice the sequence doesn't have, or a value of one's own out of range or not offered (and a generator reference's level that isn't a number); `every` on a sequence with no levels, or naming a level with one entry |
| 400 | `bad_recipe` | a sequence that isn't sound (saved, imported, exported or run): `step` (counting from 0, null when it isn't one step's) and `field` say where |
| 404 | `no_recipe` | no sequence of that id |
| 409 | `level_unmet` | a sequence's step needs what the Project page doesn't give (the load, the rated output) or a gain no step before it measures: `step` says which (from 0) |
| 409 | `step_unfit` | a sequence's step, worked out against the project before anything is asked, doesn't fit (a value out of range, an input level above the ceiling, more than the inputs or the load take, a preset that isn't there, a level token with no effect as the page stands): `step` says which |
| 400 | `bad_file` | an imported file that can't be read, isn't a file, isn't a sequence file, is over 1 MB, or is from a newer version; a sequence import's `path` that isn't a full path as text |
| 400 | `bad_path` | a file the app was asked to write (a sequence saved or exported, a runs export, a report) couldn't be written there, or no path was given; a sequence export's `path` that isn't a full path as text, or is a folder |
| 409 | `no_window` | a dialog was asked for with no window (headless) |
| 409 | `too_long` | a run's recording too long for one WAV file (over 4 GiB with its notes), downloaded or written: nothing is written |
| 400 | `confirm_name`, `bad_location` | deleting needs the project's name; a location that can't be written |
| 413 | `too_large` | a body over 2 MB |
| 500 | `internal`, `analysis_failed` | a bug: the message says what failed |
| 501 | `not_supported` | (reveal off macOS) |
| 502 | `analyzer_error`, `live_failed` | the analyzer failed; the outputs are silent |
| 400 | `dac_source_needed` | a DAC's own measurement (`dac`, `nmod`, `oob`, `lowlevel`, `jtest`, `impulse`) with the analyzer's outputs as the source: set `dac.source` to `"Audio device"` or `"Test files"` (`impulse`: `"Test files"` alone) |
| 409 | `dac_hookup_not_confirmed` | something would play to the DAC without the DAC hookup confirmed |
| 409 | `dac_not_checked` | a DAC measurement with no DAC check in the project for the device and format in force (run `POST /dac/check`, or `dac` first in the same job), or its latest DAC check failed a path check other than word length |
| 409 | `dac_path_not_exact` | the audio device didn't read back as set: `condition` says which (`rate`, `format`, `volume`, `sole_use`, `transport`) |
| 409 | `dac_device_busy`, `dac_device_gone` | the audio device is held by another program or session, or isn't attached |
| 400 | `dac_format_not_offered` | the device doesn't take the format asked (DSD to a device without DoP; DSD test files with `dac.player` `"This computer"`, whose player plays PCM only with a real DAC) |
| 409 | `dop_not_locked` | the DAC didn't lock to a DoP stream |
| 409 | `dac_not_built` | the computer's audio output on a real analyzer (not built yet: use test files), or a DSD form not built yet |
| 409 | `dac_source_set`, `dac_live_not_offered` | with a digital source: a measurement that plays from the analyzer's outputs; live mode |
| 409 | `dac_file_not_heard`, `dac_no_person` | (test files, inside a job: the job fails with these words) nothing heard from the DAC in the run's first parts (a part not heard otherwise is left out, said in `checks`); with `dac.player` `"I play them"`, nobody to ask to play the files |
| 409 | `dac_file_too_long` | (`impulse`, inside a job: the job fails with these words and this `errorCode`, since 0.72.0) the test file lasts longer than one recording holds at the analyzer's sample rate; no file was made and nothing played (`dac.plan.impulse` in the state says it before a run: `tooLong`, `mostSweeps`) |
| 409 | `dac_older_test_files` | (test files played by hand, inside a job: the job fails with these words and this `errorCode`, since 0.52.0) a part was played from a set written for the player with other settings: the run stops there, nothing of the part is saved and nothing more is asked for or played; a sequence ends there, no later step running |
| 409 | `dac_peak_over_limit` | (a DAC run, inside a job: the job fails with these words) a part would put past 40.46 V peak (40 V and 0.1 dB) on an analyzer input, worked out from the DAC's full scale before it plays (rule 3), though a test file may already have started when its pilot is judged; the whole job ends |
| 409 | `dac_refused` | the DAC's path refused with a reason that has no code of its own above: the message gives it, `condition` the refusal behind it |
| 400 | `bad_part` | `POST /api/v1/runs/{id}/audio`, `GET .../audio.wav`: a `part` the run doesn't offer (see `parts`), or one whose name no file can take; `POST /api/v1/path/measure`: a `what` other than `pad` or `divider` |
| 400 | `bad_plan` | `POST /dac/testfiles`: the files of a measurement can't be planned under the `dac` settings in force, such as `impulse` in DSD (the message names the measurement and why) |
| 409 | `files_in_the_way` | `POST /dac/testfiles`: the folder holds a file that isn't this app's own earlier set (a `manifest.json` of someone else's, a file it lists that isn't one of the set's or has changed, or a file under a name the new set would take): the message names it; nothing removed or written |
| 400 | `bad_signal` | `POST /dac/signal`: a description that can't be made (over full scale, an unknown kind, a field missing) |
| 409 | `pad_in_the_way` | measuring the input's impedance with a part in the loop |
| 400 | `confirm_needed` | characterising the analyzer without its own sheet's confirmation |
| 409 | `level_above_ceiling` | characterising the analyzer at a level above the open project's Generator level limit |
| 409 | `unit_unknown` | characterising an analyzer whose serial can't be read |
| 409 | `still_playing` | the characterisation sheet was not opened, or the project was not closed, because the outputs had not stopped within a few seconds |
| 409 | `sequence_changed` | the wiring of a new project was chosen for a sequence that is now for another kind of device (since 0.56.0) |
| 409 | `outside_project` | the folder `runs` or `trash` of the project is a link to another folder, so nothing in it is moved or deleted (since 0.56.0) |
| 409 | `not_a_project`, `holds_a_project` | the open project is not deleted: its folder or its project file is a link, its project file belongs to another program, or another project is inside its folder (since 0.56.0) |
| 409 | `project_changed` | the request names one project to close (since 0.54.0) or to import settings into (since 0.56.0), but another is open |
| 409 | `offer_gone` | the offer in the state's `reopen` is no longer valid (since 0.54.0) |

Every other code is named where its call is described, and all of them, with their statuses, are listed in
[api-reference.md](api-reference.md#errors), generated from the code. The client adds two of its own, with status 0:
`no_app` (the app was never started: no `api.json`) and `unreachable` (it isn't running now).

## Worked examples

### Is the app there?

```sh
.venv/bin/python -m app.client status       # exits 1 with code no_app (never started) or unreachable (not running now)
.venv/bin/python -m app --headless &        # start it without a window (or ask the person to open it)
```

### A project to measure in

The app starts with no project open. Open the one the person is working on, or make one:

```sh
.venv/bin/python -m app.client projects                  # the projects folder, the recent list
.venv/bin/python -m app.client open-project "$HOME/Documents/Timbrescope/Line stage.qa403"
.venv/bin/python -m app.client new-project "Line stage, unit 2"    # or a fresh one, in the projects folder
```

### A measurement, from settings to readings

```sh
.venv/bin/python -m app.client set thd.freq=1000 thd.level=-6 thd.fft=131072 path.mode=Balanced path.chan=Both
.venv/bin/python -m app.client hookup | tee /tmp/hookup.json      # read out these checks; ask the person at the bench
# only after they have confirmed the wiring, in their own words. The key is the one that came with those checks: take it
# from that answer, never type it by hand
KEY=$(.venv/bin/python -c 'import json; print(json.load(open("/tmp/hookup.json"))["key"])')
.venv/bin/python -m app.client confirm --by "Sam, in chat: balanced stereo loopback" --key "$KEY"
.venv/bin/python -m app.client run thd --wait
.venv/bin/python -m app.client readings thd
.venv/bin/python -m app.client plot thd --view spectrum --out /tmp/thd.png    # then look at the PNG
```

### Let the person watch

With the window open nothing more is needed: each run brings its page up there, running and then with its results.
To point at something afterwards:

```python
c.open_run("r0007")                              # that run on show, its page up
c.set(thd={"view": "Spectrum"})                  # the view of its graph
c.overlays("thd", ["r0003"])                     # an earlier run laid over it
c.window("zoom", x0=40, x1=400)                  # the mains hum region, in the window's graph
c.window("topic-hum")                            # and the Guide open at what it means
```

### Try analysis settings on one acquisition

```python
from app.client import Client
c = Client()
c.run("thd", wait=True)
for w in ("Hann", "Blackman-Harris", "Flat top"):
    c.set(thd={"win": w})
    r = c.results("thd", graph=False)["results"]
    print(w, r["channels"]["L"]["thdn"], r["channels"]["R"]["thdn"])
```

### A testing iteration after a code change

**These steps are for the person at the bench, with their own app.** `POST /api/v1/quit` ends the running app without
asking, and `python -m app --headless` connects to an analyzer that is attached. For work without hardware, start
`python -m app --demo --headless` instead. Never quit an app that you did not start.

1. Quit your own app (`POST /api/v1/quit`, or quit the window), and restart it with the new code
   (`python -m app --headless`).
2. Run the tests of what you changed and `python -m app --smoke` (demo, no hardware: its shards at once, about a
   minute). [testing.md](testing.md) says which check a change needs.
3. On the bench, with the hookup the person has confirmed: `python scripts/app_api_check.py --by "<who, how>"
   --out <folder>` runs the main measurements through the API and writes `summary.txt`, `results.json` and PNGs. Compare
   the summary with an earlier one (for example `captures/2026-11-10_app_api_hw`). Choose a folder outside the
   repository: recordings and pictures from a real analyzer are not committed.
4. `python -m app --smoke-hw` checks the window on the QA403 with the outputs off.

### Output impedance, with the load swap

```python
c.set(session={"dut": "device", "device": "Power amplifier", "load": 8}, zout={"load2": 4, "pts": "ISO"})
print(c.hookup()["checks"])                      # read out to the person
c.confirm_hookup(by="Sam, in chat: amp on the 8 ohm load, outputs to IN L and IN R")   # those checks, as read
job = c.run("zout")
while c.job(job["id"])["state"] == "running":
    time.sleep(0.5)
shown = c.job(job["id"])["prompt"]
print(shown["text"])                             # tell the person; wait for them to say it's done
c.continue_job(job["id"], by="Sam, in chat: 4 ohm load on", prompt=shown["n"])
c.wait(job["id"])
print(c.readings("zout")["rows"])
# the hookup has lapsed: the 4 ohm load is still on. Put the 8 ohm back, and confirm again before anything else.
```

### Leave the bench as you found it

Stop live mode, let jobs finish or cancel them, withdraw the hookup confirmation if the person won't be watching
(`POST /api/v1/hookup/revoke`), and leave `analyzer.idle` at `"Off"`. Quitting the app puts the analyzer at rest.

## The Python client and the command line

`app/client.py` has a `Client` with a method per endpoint, each with a line saying what it does (`help(Client)`
prints them all). It finds the app through `~/.timbrescope/api.json`, raises `ClientError` (`status`, `code`,
`message`, `body`) when the app refuses, and works from this repository's folder with its `.venv`.

| For | Methods |
|---|---|
| The app and the analyzer | `index`, `state`, `status`, `connect`, `disconnect`, `calibration`, `help`, `selftest`, `selftest_report`, `selftest_hold_reads`, `quit`, `quit_ask`, `quit_answer`, `diagnostics_bundle` |
| Settings | `schema`, `settings`, `windows`, `set`, `undo`, `redo`, `put_settings_back`, `set_defaults`, `revert`, `presets`, `save_preset`, `apply_preset`, `delete_preset`, `setup`, `apply_setup`, `export_setup`, `templates`, `save_template`, `delete_template`, `set_prefs` |
| The hookup and the outputs | `hookup`, `confirm_hookup`, `revoke_hookup`, `outputs_off`, `clear_alerts` |
| Running | `run`, `repeat`, `sequence`, `job`, `job_points`, `wait`, `cancel`, `continue_job` |
| Test sequences and the baseline | `recipes`, `recipe`, `recipe_folder`, `save_recipe`, `check_recipe`, `load_step_preset`, `import_recipe`, `export_recipe`, `copy_recipe`, `delete_recipe`, `run_recipe`, `recipe_runs`, `recipe_levels`, `set_recipe_levels`, `recipe_steps`, `set_recipe_steps`, `abort_step`, `skip_rest`, `baseline`, `forget_baseline`, `measure_relock`, `measure_path` |
| Live mode | `live_start`, `live_stop`, `live_latest`, `live_keep`, `live_peak_reset`, `live_record`, `live_record_stop` |
| Recording the inputs in one piece | `capture`, `capture_stop` |
| Results | `results`, `results_analysis`, `readings`, `spectrum`, `plot`, `compare`, `save_compare`, `step_preview`, `run_stretch`, `run_residual`, `export_run_residual` |
| Runs on file | `runs`, `run_record`, `run_results`, `analyse_run`, `open_run`, `delete_run`, `restore_run`, `trash`, `empty_trash`, `set_run_name`, `set_note`, `set_annotations`, `overlays`, `run_csv`, `run_audio`, `export_run_audio`, `export_png`, `export_runs`, `runs_in`, `import_runs` |
| Limits, curves and references | `limits`, `set_limit_rules`, `edit_limit_rule`, `set_limit_curve`, `delete_limit_curve`, `fr_correction`, `store_fr_calibration`, `clear_fr_calibration`, `set_fr_curve`, `set_weighting`, `set_generator_reference`, `speaker`, `set_speaker`, `delete_speaker`, `parts`, `set_parts`, `import_ltspice`, `reference`, `show_reference`, `delete_reference`, `tvf_testfile` |
| Projects and reports | `projects`, `project`, `new_project`, `open_project`, `close_project`, `edit_project`, `save_project_as`, `delete_project`, `delete_projects`, `export_project`, `import_project`, `forget_recent`, `log`, `report`, `download`, `reveal`, `dialog` |
| The DAC | `audio_devices`, `dac`, `dac_check`, `dac_release`, `dac_dismiss`, `dac_testfiles`, `dac_signal`, `characterise`, `characterise_prepare`, `characterisation`, `check384`, `check384_csv`, `check384_export`, `run_check384` |
| The window | `view`, `window`, `window_front` |

From the shell, `python -m app.client --help` lists the commands with what each does, and `python -m app.client
COMMAND --help` its arguments. In short:

```
state | status | connect [--demo] [--rate R] | disconnect | schema | settings | windows N [--rate R] [--name W]
set group.key=value ...          values are JSON where they parse (numbers, null, true) or text; a text setting
                                 (session.model=300, session.operator=1e3) takes the value as typed, as text
undo | redo | revert M run|applied|all|group.key
hookup | confirm --by "who, how" --key KEY | revoke | outputs-off
run M [--wait] [--no-show] | repeat M | sequence M [M ...] [--wait] [--no-show]
recipes | recipe ID [--level NAME=CHOICE ...] [--wait] [--no-show] | recipe-import PATH [--replace] | recipe-export ID PATH
job ID | points ID [--after N] | wait ID | cancel ID | continue ID --prompt N [--by "who, how"] [--answer TEXT]
live start thd|noise | live latest | live keep | live stop
capture SECONDS [--range N] [--fill] [--wait] | capture-stop
results M [--graph] | readings M | run-results RUN | run-analyse RUN [--set g.k=v ...] [--keep] | plot [M] [--run RUN] [--view V] --out FILE [--theme T]
runs | open RUN | view [--page P] | window COMMAND [key=value ...] | front | report [pdf|csv|both] | log [--after N]
projects | project | new-project NAME [--location P] | open-project PATH | close-project | selftest | quit
audio-devices | dac | dac-check [--wait] [--no-show] | dac-release | dac-dismiss [--device ID]
dac-testfiles [--path DIR] [--measurement M ...] | dac-signal kind=sine rate=48000 bits=24 level=-1
characterise [--by "who"] [--step KEY ...] [--baseline unbalanced|balanced] [--wiring unbalanced|balanced] [--check384] --confirm [--key KEY] [--level 0|10|16.5] | characterisation
```

Each prints JSON (readings prints a table, then the run's grade, PASS, MARGINAL or FAIL, and what decided it: the
measurement's own limit, each limit on another reading with its state, the limit curve held or broken, and each limit not
read; nothing when the run has no verdict, or its verdict was graded with the limits off (`limitsOn` false); `results` leaves the graph's arrays out unless `--graph`) and exits 1 on an
error, with `{"error": {status, code, message}}`.
