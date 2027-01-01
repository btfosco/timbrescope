# Changes

Changes to Timbrescope, newest first: what changed, why, and how far readings move. Changes to the window and the
settings are listed too, and say so where they leave every reading as it was.

This is a record: the maintainer adds an entry at each release. An older entry describes the program as it was then, so
something in it can have changed since. To find when something changed, search for its name in the window or in the
code. To read about one release, search for `## Version`.

## Version 0.79.0, 1 January 2027: DSD512 and DSD1024 test signals and test files

**DSD512 and DSD1024.** File playback now writes and analyzes DSD test files (DSF and DSDIFF) at 22.5792 and 24.576
MHz (DSD512) and at 45.1584 and 49.152 MHz (DSD1024). Both DSD modulators, Low noise and High level, are available at
each rate. You play the files to the DAC with your own player (Playback mode: Manual). The format list of a test
sequence takes the new rates too.

**What the program does not send.** DSD1024 is not sent over DoP, because it would need a PCM rate of 2.8224 or 3.072
MHz. In the DSD rate list it is marked "(File playback only)" when an audio device is the signal source. DSD to an
audio device of this computer is still refused at every rate, because the program can't know whether a DAC decodes
DoP.

**A fourth simulated DAC.** Demo mode has a new simulated DAC, "DSD512-capable DAC", which takes DSD over DoP up to
DSD512. The simulated "DSD-capable DAC" still takes DSD up to DSD128. With Playback mode set to Automatic, the demo
now plays DSD test files through a simulated DAC that takes DSD.

**Runs of DSD test files no longer name DoP.** The program writes the files, and the player decides how the DSD
reaches the DAC. So these runs no longer say "over DoP" in the window, in the report or in the CSV, at any DSD rate.
With File playback the setting DSD transport is not shown. The project's folder for these files has a new name without
"over DoP". Files in a folder with the old name are still found. Runs saved by earlier versions are shown in the new
words, and their files are not changed.

**One name for one check.** The check of the decoded DSD tone is now called "DSD decoding" everywhere. It was "DoP
decoding". Its reading is now "DSD lock: the decoded tone's THD+N". It was "DoP lock: the decoded tone's THD+N". A
limit that was saved under the old name still finds its reading.

**The progress line names the test signal that is being made.** Each signal is made before it plays. At DSD1024 this
can take minutes, and Stop now also works while a signal is being made.

**Corrections.**

- In the record of a DAC run, the DSD rates of the 48 kHz family have their right names: 3.072 MHz is DSD64, not
  DSD70.
- A run that uses an earlier set of DSD test files is now analyzed against the exact signals in those files, even
  after a restart. If a signal can't be reproduced exactly, its part is left out and the run says so.
- Timbrescope never plays a DSD file to an audio device as if it were PCM. It refuses the file.
- The Guide topic on the DSD modulator's checks now says that the checks were made once for each modulator and DSD
  rate, not in each run. It also names the checks that are still open.
- A recalculated DAC check in which a part could not be read as it was played no longer counts as a check, unless it
  failed. Before, it could clear an earlier failed check, and measurements of that DAC were allowed again. The refusal
  names the run that does not count.
- A set of DSD test files that is written while an audio device is chosen no longer holds a PCM file.
- The sequence "DAC: DSD" now says how DSD gets to a real DAC: as test files, with your own player.
- Long DSD signals need much less memory. Ten seconds at DSD256 needed 6 GB and now need 1.5 GB.

No reading, verdict or limit has changed at DSD64 to DSD256 or in PCM. The hookup confirmation has not changed.

**For programs that use the API.**

- `dac.dsdRate` and the formats of a sequence take 22579200, 24576000, 45158400 and 49152000.
- For a run of DSD test files, `dac.format.words`, `results.dac.format` and `results.dac.record.format` no longer end
  in " over DoP", and `results.dac.record.transport` is "The player's choice". This also holds for runs saved by
  earlier versions.
- `dac.transport` is not used with test files.
- Field names and the key `dop` have not changed. In a run's raw `results`, the reading's `label` still starts with
  "DoP lock:".
- A saved DAC check in DSD with test files no longer counts if its record does not say how it was played. Every
  version since 0.2.0 saves that information.

**Known limits.**

- A ten-second signal at DSD1024 takes minutes and several GB of memory to make. Stop takes effect within the signal
  in a run, but not in `POST /api/v1/dac/testfiles` or in a recalculation through the API.
- `POST /api/v1/dac/testfiles` answers only when the whole set is written, and gives no progress.
- A DAC check that is recalculated from an older recording, with every part read, still counts as the newest check,
  even if a later check failed. This will change in a later version.
- Above DSD256 the check of the modulator's idle tone is inconclusive, because the tone is under the noise of the
  signal.
- High level at DSD1024 (45.1584 MHz) failed the check for patterns in the modulator's error: 0.0216 against a limit
  of 0.0212. White noise goes over that limit in about 7 of 1000 records, and this modulator did so with 2 of 1000
  other dither sequences.

**Checked.** Built and tested on the simulated analyzer only: no analyzer was used and no sound was played. The work
was examined before release, and the corrections that led to are part of this entry. The new text in the window, the
help and the documents was proofread together with this entry, and the corrections were made. The whole check then ran
on the release's content on two computers: 14,656 tests passed, 8 were skipped as expected, and all 14 parts of the
window's self-test passed. Of these tests, 80 browser tests failed in the first pass, in which two test browsers
stopped responding. All of them passed when their seven files were run again on the same content.

## Version 0.78.0, 31 December 2026: DSD results say when a test signal passes the Scarlet Book's peak limit

**DSD test signals over the peak modulation limit.** The Scarlet Book limits how strongly a DSD stream may be
modulated: 20/28 of full modulation over any 28 consecutive bits. Near the highest level, some of the program's own
test signals pass that limit, because the modulator's noise adds to the tone. Until now only the run's record said so.
Now every reading made with such a signal says that the signal is over the limit, and gives the largest value found,
such as 24/28 of full modulation. In the level sweep, the row in the table says so in its Note, with each channel's
value where they differ. The cards Lowest THD+N and THD+N at the highest level say so too, and so do their rows in All
results and in the report. This affects the stepped level sweep: the steps from +3 dB SA-CD upward at DSD64, from +2
dB SA-CD upward at DSD128 and from +1 dB SA-CD upward at DSD256. It also affects the maximum input level found from
those steps. The signals are still played unchanged, and no reading has changed. Signals within the limit add nothing
to a result.

**What "<" means on a DSD harmonic that is not judged.** When a harmonic is under the noise and the test signal's own
level at that frequency could not be read, the result shows "<" and "not judged". The explanation said that no bound
was given, which contradicted the "<". It now says that the "<" applies to the level read, and is not a bound on the
DAC's own harmonic. The figures are the same.

**The timing check no longer mistakes a DSD stream's own noise for a slip.** The check looks for lost or repeated
frames by timing a tone block by block. On a quiet tone it was misled by the strong noise that every DSD stream has
above the audio band, and could say that a sound recording had a slip. The program then refused the DSD sweeps. The
demo's DSD-capable DAC failed its own check in this way. In DSD recordings, everything above the audio band is now
filtered out before the tone is timed. In trials with simulated signals the check still found every lost or repeated
frame, and its limits are the same. PCM recordings are timed as before.

**A borrowed clock fit is named.** Where a recording had no clock fit of its own, the notes said that the fit came
from "another part". They now name that recording. The note at Clock drift over the run names the recordings that the
drift was calculated from. Timing scatter about the fit now has the same note as Clock offset. This also applies to
PCM runs.

**The output at 0 dB SA-CD.** Its notes now describe the signal that was used to read the output. If the output comes
from an earlier run, the notes no longer describe a tone from this run.

**For programs that use the API.**

- `departures` on a DSD reading can have an entry that starts with `the Scarlet Book's limit on peak modulation:`. In
  the run's record it is under `departures.other`.
- The figures are in `record.dsd.<signal>.streamFigures`: `peakModulation`, `peakModulationWhole` and
  `limitsOk.peakModulation`. A DSD procedure's `streams` now has `peakModulationWhole` too.
- The run's record has `sacdVTestSignal` where the output at 0 dB SA-CD was read with a stream over the limit, so that
  later runs relative to it say so too. The block check's result has `bandLimitHz` for a DSD recording.
- On a level sweep's page in `present`, the figures `lowestThdn` and `topThdn` have `testSignal` if a reading in them
  was made with a signal over the limit.
- No field was removed, and saved runs open as before. They show the new departure only after you select Recalculate.

**Known limits.**

- The check that looks for a repeating pattern in the error of the program's DSD modulators is unchanged. It still
  misses a single strong tone, even one as strong as all the noise together. None of the twelve stored modulator
  profiles has such a tone. A rework of this check is planned for a later release.
- On a DSD level or frequency sweep, the timing check can still say "cannot tell" for some quiet recordings that are
  sound.

**Checked.** Built and tested on the simulated analyzer only: no analyzer was used and no sound was played. The work
was examined before release, and the corrections that led to are part of this entry. The new text in the window, the
help and the documents was proofread together with this entry, and the corrections were made. The whole check then ran
on the release's content on two computers: 14,299 tests passed, none failed, 8 were skipped as expected, and all 14
parts of the window's self-test passed.

## Version 0.77.0, 30 December 2026: a disk image to install from, a notice of new releases, and Uninstall Timbrescope

Timbrescope can now be installed like any other Mac app: open a disk image and drag the app to Applications. Homebrew,
Python and the Terminal are no longer needed. The app says when a newer release is out, and the installed app can
remove itself. Running from a checkout works as before. No measurement, limit, default or reading has changed.

**The disk image**

- `Timbrescope-<version>-arm64.dmg` is for Macs with Apple silicon and macOS 13.3 or later. The app holds all it
  needs: its own Python, the packages, the USB library and the compiled library for the DAC measurements. The licences
  of these parts are in the app, and NOTICE.md lists them.
- The app gives the same results as a checkout on macOS 14 or later. In both, NumPy uses Apple's Accelerate. On the
  captures compared, every digit was the same.
- Opening the app while it runs brings its window to the front. Its output is saved in `~/.timbrescope/app.log`. If
  the app can't start, a message gives the cause.
- If the app can't use its compiled library, the window says that DAC measurements are calculated much more slowly.
  The results are the same, apart from rounding.

**How to install it**

- Download the image from the Releases page, open it, and drag Timbrescope onto Applications. The README has all the
  steps, under Install.
- **The app is not signed by a developer that Apple has identified, and it is not notarized.** macOS therefore does
  not open it the first time. In System Settings, under Privacy & Security, choose Open Anyway beside the line about
  Timbrescope.
- To update, quit Timbrescope and do the same with the newer image. Your projects and settings stay.

**New releases**

- When Timbrescope opens its window, it asks GitHub once which release is the latest. If it is newer than yours, a
  message in the window links to it. The app never downloads or installs anything.
- The request contains only the app's name and version. It times out after 5 seconds, and the app does not wait for
  it. Drafts and pre-releases are not offered.
- This is on unless you turn it off: on the Analyzer page, under New releases, set Check at startup to Off. With
  `--headless`, or if the setting can't be read, GitHub is not asked. This applies to a checkout too.

**Uninstall Timbrescope**

- The installed app has this command in the Timbrescope menu. A message lists the full path of everything that will be
  moved to the Trash or will stay. With Keep my settings selected (the default), only the app and its temporary files
  are moved.
- Your projects are never touched. Nothing is deleted until you empty the Trash.
- Timbrescope checks everything first. If it can't be uninstalled, nothing is moved, and a message says why and what
  to do. Examples are a running measurement, an audio device that is still held, another copy of Timbrescope that is
  running, or a project in one of the folders.
- Only items listed in the message are moved. The app and the settings folder are moved only if they were not replaced
  after you chose Uninstall. The settings folder stays if it contains a file that Timbrescope did not create. In the
  `recipes` folder, this applies to any file that is not a sequence.
- Scripts and API requests can't uninstall the app.

**Also changed, in a checkout too**

- The app now opens even if its preferences file is damaged. A copy of the damaged file is saved as
  `prefs.unreadable.json`, the defaults are used, and Check at startup is off until you turn it on again. If that copy
  can't be made, the damaged file is left alone. Changes to preferences are then refused, and the message says why.
- If the app can't use its projects folder, a message says so. If macOS blocks access to the Documents folder, the
  message says where to allow it.
- `scripts/make_app.py` replaces only a Timbrescope.app that it made itself. Before, it would have deleted an
  installed app in the same folder.

**For API users**

- The state has new fields: `newRelease` (`{version, url, have}` or `null`), `app.installed`, and `app.slow` (a
  message or `null`).
- The preferences have the new field `checkForRelease`, which `PATCH /api/v1/prefs` and `set_prefs` in the Python
  client can change. It takes effect at the next start.
- While the installed app is being uninstalled, every request but `GET /api/v1` is refused with 409 `busy`.
- On a Mac without Python, the installed app can run the client:
  `/Applications/Timbrescope.app/Contents/MacOS/Timbrescope -m app.client status`.

**Building the image.** `scripts/make_installer.py` builds it from a clean checkout, and `scripts/check_installer.py`
takes the app out of the finished image, starts it without a window and measures with it. docs/testing.md has every
step. The image comes with a build record that names the commit and each part, with its version and checksum.

**Known limits**

- There is no image for Macs with an Intel processor.
- The image is built for macOS 13.3, but it has been started only on macOS 27.
- The installed app has been tried only in demo mode, on the Mac that built it. It has not been tried on a Mac that
  never had Timbrescope, with a QA403, or with an audio device.
- Its window has not been checked by a person yet, and nobody has chosen Uninstall Timbrescope from its menu.
  Uninstalling has been tested only with a test home folder and a test Trash folder.
- An installed app and a checkout on the same Mac use the same settings, in `~/.timbrescope`. If you clear Keep my
  settings when you uninstall, the checkout loses them too.
- macOS may write a few small files again as the app quits: the app's preferences file and some nearly empty window
  folders. They hold none of your work, and you can move them to the Trash yourself.

**Checked.** Built and tested on the simulated analyzer only: no analyzer was used and no sound was played. The work
was examined before release, and the corrections that led to are part of this entry. The new text in the window, the
help and the documents was proofread together with this entry, and the corrections were made. The whole check then ran
on the release's content on two computers: 14,204 tests passed, 8 were skipped as expected, and all 14 parts of the
window's self-test passed. Three more tests failed because the explanation under Check at startup was longer than the
window allows: it was shortened, and they passed when run again.

## Version 0.76.0, 30 December 2026: corrected loop gain margins, and level checks before the relock and path tones

Some phase and gain margins of a feedback loop were wrong. They are now corrected. Where a margin can't be found, the
app gives the reason. There is one new setting, Loop inversion. Measuring the relock and measuring the path are
refused if their tone could be too high for what is connected. No existing default or limit has changed, and no
measurement plays anything different.

**Loop gain: is the inversion in the measurement?**

- An injection measurement includes the loop's inversion. A broken loop usually doesn't. The app must know which,
  because every margin depends on it. Before, it could decide wrongly: a phase margin of 27° was shown as 153°, and
  one of −69°, for a loop that oscillates, as 111°.
- An injection wired as the Guide says is now known to include the inversion.
- For a broken loop, the app compares the phase with the phase expected from the slope of the gain, over the whole
  band.
- If it can't tell, it gives no margins and says "inversion unknown: set Loop inversion". The new setting, under Loop
  gain, is Automatic, In the measurement or Not in the measurement. It is shown while Loop gain is On. The Guide's
  topic Loop gain says how to choose from the circuit.
- The card's Detail, the readings and the pictures say how it was decided: from the hookup, from the setting, or
  automatic.

**Loop gain: negative margins and conditionally stable loops**

- The app now applies the Nyquist criterion over the whole sweep. A loop that would oscillate has a negative phase
  margin, and its gain margin shows how far the gain must fall.
- For a conditionally stable loop, which oscillates if its gain falls, the app now shows how far the gain can fall:
  the maximum gain drop.
- The phase margin is the smallest of all crossovers in the sweep, with its frequency and the number of crossovers.
- If the sweep ends above 0 dB after a crossover, only an upper limit is given, such as "≤ 86°". If that upper limit
  is already below your limit, the result fails. Otherwise it is not judged.
- The largest loop gain is now looked for in the whole sweep. Before, it was looked for between 100 Hz and 10 kHz
  only, so a loop that oscillates could be shown as stable. For example, a loop gain of 64 (36 dB) with three poles at
  20 Hz has a phase margin of −47°, and its gain must fall by 18 dB.

**Loop gain: assumptions and limits**

- The card's Detail, the readings, the CSV and the API say what a sweep can't show: extra turns of 360° below its
  start, an inversion that Automatic can get wrong for a loop with a right-half-plane zero, and the phase between two
  points if there are fewer than 6 per octave.
- If the feedback is positive at the largest loop gain, the margins are negative or not given, and the app says "check
  Loop inversion".
- If a delay alone shifts the phase by more than 180° at the largest loop gain, and the sweep doesn't start low enough
  to show how many turns of 360° came before, the margins are not given: "360° turns unknown with a 0.78 ms delay:
  start the sweep lower".
- A stepped sweep says that a resonance narrower than the spacing of its tones doesn't show, and names the tones that
  have no reading.

**Loop gain: read before the smoothing**

- The margins and the closest approach are read on 1/96 octave bands and between the points, before the graph's
  smoothing. For example, a loop with a resonance at 9 kHz was shown with a margin of 85°. The true margin, at the
  resonance, is 23°.
- If a tone clipped, if a point isn't clear of the noise, or if the phase changes by more than 90° from one point to
  the next, a margin that depends on it is not given, and the app shows the reason. The same applies to a tone that
  was left out, and to a resonance too sharp for the spacing of the tones.
- A limit is held against an upper limit such as "≤ 86°" as it is, not rounded, and the CSV gives the number.

**On the graph**

- The line over the graph and the markers now say what the cards say. A margin that isn't known has no marker, and the
  line gives the reason.
- A negative margin is shown as negative, with "the loop would oscillate: its gain must fall by 18.1 dB".
- If a loop also oscillates when its gain falls, the marker Max drop shows where. If the drop can't be read, the line
  and the cards say so.
- The card of a marker calls a margin or a distance comfortable only if no margin of the loop is negative and none is
  missing for a reason that the app names.
- The smallest of several crossovers is named as such. "Beyond the sweep" now means only that the loop gain was still
  above 0 dB at the sweep's end. If it never crossed 0 dB, the line says "no crossover (gain under 0 dB)".
- While the inversion is unknown, the graph says that the phase is drawn as measured.

**Peaking** is the change in the loop's own noise and distortion where the loop comes closest to −1. It is not the
peak of the amplifier's response, and its hover line no longer says so.

**How far readings move.** A loop with one crossover on each side, and with its inversion found correctly, keeps its
figures. In simulated loops that were not, phase margins moved from 153° to 27°, 115° to 65°, 175° to 5° and 111° to
−69°. Saved runs keep their figures and words until they are recalculated.

**Measuring the relock.** `POST /api/v1/analyzer/relock` plays 1 kHz at −10 dBV. Before, the app played this tone
whatever was connected. A 30 dB amplifier could have put about 12 W into its load (10 V RMS across 8 Ω).

- The app now refuses if the Project page says that a device or the impedance jig is connected, or if the level is
  more than the divider before the inputs is rated for or than the inputs take. It checks this again just before the
  tone and before every reading.
- If you change a setting while it plays, and the tone is then too high, the outputs turn off before the setting is in
  force.
- The app also refuses if the sample rate is 384 kHz, if the serial number can't be read, or if a different analyzer
  answers after the rate changes.
- The characterisation's timing is unchanged.

**Measuring the path.** Measuring the attenuator or the divider plays 1 kHz at −20 dBV (0.1 V). The app now refuses if
the divider before an input in use is rated for less than 0.1 V, or if a gain entered there would put more than 40 V
peak on the inputs. On the impedance jig that is IN L, whatever Generator channels says. Enter the figure on the
Signal path page instead.

**Known limits**

- An all-pass, or a zero in the right half plane, whose phase shift lies entirely below the start of the sweep looks
  exactly like an inversion. Automatic can then be wrong for a broken loop, so set Loop inversion yourself.
- A stepped sweep at 12 tones an octave can be too coarse for a narrow resonance. The margin is then not given.
- A crossover outside the sweep isn't seen, and the phase at the largest gain is assumed to be within 180° of the
  loop's true phase.
- If the two inputs of an injection are swapped, the loop gain is shown upside down, and the margins from above the
  band are listed as below the band.
- The margins were checked against exact calculations for 7000 random loops. In the 2769 whose crossovers and passes
  of ±180° lie inside the sweep, no loop was classed wrongly as stable or unstable. For the others, the assumptions
  and limits are given, or the margin is not.

**For scripts.** The new setting is `fr.loopInversion` (`auto`, `included`, `excluded`). A loop's result has new
fields, among them `inversionFrom`, `assumed`, `conditional`, `gmFall`, `pmAtMost`, `unresolved`, `positiveFeedback`
and `delayTurnsMs`. A margin that can't be found is `null`, also where it had a figure before. Measuring the relock or
the path can be refused with a new code. They are in docs/api.md.

**Checked.** Built and tested on the simulated analyzer only: no analyzer was used and no sound was played. The work
was examined before release, and the corrections that led to are part of this entry. The new text in the window, the
help and the documents was proofread together with this entry, and the corrections were made. The whole check then ran
on the release's content on two computers: 14,010 tests passed, 8 were skipped as expected, and all 14 parts of the
window's self-test passed. Three more tests, which compare what a sequence saves with a record made on 0.51.0, did not
allow for the new Loop inversion setting: they were corrected and passed when run again.

## Version 0.75.0, 29 December 2026: a clearer start page and dialogs, a plainer Guide, and DAC corrections

**The start page**

- The page has one filled button, Create the project. Characterise, in the card under it, is a plain button. While a
  characterisation waits for you, the button that continues it is filled instead. If that button is not on the page
  (the saved figures are not loaded yet, or the analyzer is disconnected), Create the project stays filled.
- Step 2 has segmented buttons instead of radio buttons: Manual mode or Test sequence, then Use an existing sequence
  or Create a custom sequence. With the keyboard, the arrows move between them, and Space or Return chooses.

**The dialogs**

- Make a report: each setting has its name at the left and its choices at the right, with a line under them that
  describes the selected choice. Runs has the choices Shown, Newest, All and Selected. When you open the dialog from a
  sequence run, Runs is a pulldown that also lists that run and its series. The parts of the PDF are under In the PDF.
  The report itself has not changed.
- Export runs and Import runs: plainer sentences, and the button says how many runs it imports ("Import 17 runs").
- Characterisation results: the table of missing results is called "Not measured".
- Characterise this analyzer, opened with no analyzer connected: Close is the filled button.
- The sequence editor's questions have a filled button: Change the name, or Save the sequence. Overwrite it is a plain
  button with red text. The buttons, their order, and the one that Return presses have not changed. The questions no
  longer give file names.
- In Make a report and in step 2 of the start page, a screen reader reads the description of the selected choice
  together with the control.

**Continuous mode**

- If continuous mode cannot calculate its readings while its tone still plays, the message at the top of the page now
  says so, and says to click Stop. Before, it said that continuous mode had stopped.

**The Guide**

- The search now lists every topic that it finds. Before, it listed 40 at most. The button All is now called All
  topics, and it also works while there is something in the search box. It is highlighted only while the list shows
  every topic. If several topics have the same title, such as Generator frequency, the list opens the one for the
  current page.
- That also works after you have used the sequence editor.
- Tables with two columns, such as Words used here, use the whole width of the panel.
- The topics about the window, projects, files, runs, the API and the bench handbook are rewritten in plainer
  sentences.
- The Guide gives the names of folders, not their paths.

Corrected in the Guide:

- The button that saves a recording is Save recording as WAV.
- The marks on a run's card are "! with caveats" and "✗ check failed".
- The list at the left shows up to four sequences.
- The verdict in the list at the left is the one saved with the run or, after Regrade against current limits, the new
  one.
- The keys for Undo and Redo are listed.
- 384 kHz is listed among the sample rates.
- The Guide says which errors turn the analyzer's outputs off and which do not. After an error, check also that no
  player and no stream to a DAC is still playing into the device: the pill shows the analyzer's outputs only.
- Esc does not stop a run. Use ⌘. or Stop.
- The Guide says what Return does in a dialog, in a text field and in the sequence editor.
- After Regrade against current limits, the run's card and a report made with As shown have the new verdict.

Corrected in the bench handbook:

- The Guide now says never to disconnect the protective earth of mains-powered equipment to remove hum. Its advice on
  grounds is about signal grounds only.
- The Guide now says to measure a device's DC offset with a multimeter before you connect it, because the analyzer
  does not show DC.
- The Guide now says which loads and powers the amplifier sequences use, and which measurements the built-in sequences
  leave out.
- Output impedance: the solid-state sequence uses the project's load and then half of it, and the valve sequence the
  project's load and then twice its value.
- Power bandwidth: the Guide says which frequencies are measured with each measurement bandwidth. The sequences
  measure up to 5 kHz.

**DAC test files and DAC results**

**DSDIFF test files.** The compression type chunk ('CMPR') now gives its size as 19 bytes, as DSDIFF 1.5 requires. The
pad byte after the chunk is not counted. Previously the size was 20, which a strict player or file checker may refuse.
The DSD data, the length of the file and every other chunk are unchanged. Timbrescope still reads files written by
earlier versions. If your player accepts your existing test files, you do not need to write them again.

**Readings below the analyzer's own noise or distortion.** In the two-ranges check and in low-level noise modulation,
the text about a reading limited by the analyzer could say "Only −3 dB over" or "only −0.3 dB clear". It now says "3
dB below" or "level with", as SINAD and the noise readings already did. Readings, bounds and verdicts are unchanged.

**The noise figure used for a clearance.** In low-level noise modulation, the levels can be measured on input ranges
whose own noise differs. Previously, the text gave the smallest clearance with the highest noise figure of these
ranges, even if that figure belonged to a different range. It now gives the analyzer's noise on the range used for
that reading, and says which reading it is. The note beside each reading and the summary say so too when the ranges'
noise differs. In the two-ranges check, when the analyzer's own distortion in loopback is not known, the text now
names only the difference between ranges.

**Plainer sentences in low-level noise modulation.** The text about a reading's clearance, the headline's text and the
summary are shorter sentences that say what they mean. No figure in them has changed.

**Timing a weak part during a run.** If a part's signal is too weak to time the DAC's clock, the app can use the
timing from an earlier part. Previously, during a run, the app could use the timing from an earlier part whose
recording had a slip or a glitch. The analysis that gives the results already ignored such a part. The recording step
now ignores it too. Results are unchanged.

**How far readings move.** No reading, limit or verdict in the app moves. The analyzer's noise figure saved with a
low-level noise modulation result changes if the levels were measured on input ranges with different noise. The app
plays the same signals as before.

**Programs that read the files or the API.** A DSDIFF file written by this version differs from the same file written
by 0.74.0 in one byte, so its checksum differs too. Test-file folders written earlier keep their own checksums and
stay valid. No field of the API or of a saved run is added or removed. In the cases described above, a standing's text
changes for the two-ranges check and for low-level noise modulation, and so does the summary of low-level noise
modulation. A standing's `ownDb` also changes for low-level noise modulation if the noise of the input ranges differs.

**Checked.** Built and tested on the simulated analyzer only: no analyzer was used and no sound was played. The work
was examined before release, and the corrections that led to are part of this entry. The new text in the window, the
help and the documents was proofread together with this entry, and the corrections were made. The whole check then ran
on the release's content on two computers: 13,773 tests passed, 8 were skipped as expected, and all 14 parts of the
window's self-test passed.

## Version 0.74.0, 29 December 2026: two layouts for the results, Stacked columns and Ledger

**What changed.** Every measurement page can now show its results in one of two layouts. Stacked columns is the layout
you know and stays the default. Ledger gives each result one row, with the left and right figures side by side. No
measurement, setting, default or limit has changed, and neither has the hookup confirmation.

**To choose.** Click Cards at the results, then choose Stacked columns or Ledger at Result layout. The choice applies
to every measurement page, and the app remembers it after a restart. Stacked columns suits the usual six to nine
results and a wide page. Ledger suits many results. For Level & distortion in continuous mode, see below.

**The ledger.**

- The columns are Result, Left / Both, Right and Status, and the link Detail ends each row. They are in the same place
  in every row and do not move when a live figure gets longer or shorter.
- Each figure is under the heading of its channel. One figure for both channels can span both columns. If only the
  right channel has a figure, it is under Right. Figures that belong to no single channel, such as the two directions
  of crosstalk on Level & distortion, are side by side from the left. If a page shows something other than left and
  right, the headings change to match: "L over R" and "R, the reference", or the two crosstalk directions.
- The second figure, such as the volts beside the dBV, follows the first in small type. Notes are directly under the
  figures.
- A result that fails its limit has a red bar at its left, FAIL in the Status column, and the limit in red under its
  figures.
- If the results area is narrower than 760 px, the name, the status and Detail are on one line, with the figures under
  them. This happens in a window 1280 px wide with the settings beside the results, and in most windows with the Guide
  open.
- The rows are in the order of the cards. With Cards open, each row has its Shown / Hidden button, and a result hidden
  in one layout is hidden in the other.
- For a run, both layouts show the same text, figures, units, notes and links.

**Level & distortion in continuous mode.** With Stacked columns, the page is unchanged in continuous mode, in the view
held after Stop and before the first run. It shows its live cards as before, with Distortion unit, Show all and the
supplementary cards. The only addition is Result layout, under Cards. One thing differs: if a limit was changed just
before Stop, the held view now shows the verdict made with the limits at Stop, which Save uses too. With Ledger, the
page shows the results of a run as rows, each with its Detail. Distortion is in dB and percent, and the Distortion
unit setting has no effect. The supplementary live cards are not shown. In the ledger, a view held after Stop keeps
its figures, units and external gain, even if you change the settings afterwards. Save uses the same values.

**In both layouts.** In a result's name and in the signal beside it, a figure and its unit now stay on one line
("Noise spectral density at 1 kHz"). Previously, a narrow page could split them. The two directions of crosstalk are
always in the same order, L→R first. A note that applies to one channel now names the channel ("L: almost all of it
noise"). If the channels' figures differ, the note gives both ("L: +61, R: +60 dB over the noise round it"). A level
in volts or watts that is far below the other channel's keeps its own unit. For example, 10 µV beside 1 V is shown as
"10.000 µV". Previously it could be shown as "0.0000 V". A result that could not be judged against its limit now shows
"Not judged" once, not twice. The buttons under the results wrap to a second line if the page is too narrow.

**Keyboard and screen readers.** Cards moves the keyboard focus to the selected layout, and Done moves it back to
Cards. A screen reader reads the marks L→R, R→L and R−L in words, such as "Left driven, heard on the right".

**For scripts.** `GET /api/v1/state` gives the layout in `prefs.resultLayout` (`"columns"` or `"ledger"`), and `PATCH
/api/v1/prefs` sets it. Any other value is refused with 400 `bad_request`. A live result of Level & distortion (`GET
/api/v1/live/latest`) now has `present`, as Noise & hum already had. `present.drawnWith` holds the page settings used
to make it. Before the first run on an analogue project, `GET /api/v1/results/thd` now lists the page's cards in
`planned`, with `source` `"analogue"`. A figure's `said` has a new key, `cardReason`, only where the card's own note
already says part of the reason.

**Also in this release.**

- The self-test options now need a self-test. Previously, `python -m app --smoke-serial` opened the ordinary app,
  which connects to an analyzer if one is plugged in. It now ends at once with a usage error that asks for `--smoke
  --smoke-serial`. `--smoke-serial` with `--smoke-hw` is refused too; previously it was ignored. `--smoke-timeout` and
  `--smoke-report` without a self-test are refused in the same way.
- The installed package now has the app's version number (previously 0.0.1), a description of the whole app, and the
  app's icon. It requires Python 3.12 or later. The app already needed 3.12, but the package accepted 3.9.
- The hardware scripts `hw_check.py`, `live_check.py`, `loopback_sweeps.py` and `stepped_check.py` save in
  `~/timbrescope-checks/` when no folder is given. Previously they saved in `captures/` in the current folder, which
  is usually inside the repository. Importing one of these scripts no longer starts it or opens the analyzer. The
  scripts work as before when you run them.
- If the analyzer is not the expected one, the driver's error (`OtherUnit`) now says that only the stop command was
  sent to it. Previously the error said that nothing was sent. The driver's behaviour is unchanged.
- `qa403.__version__` is gone. It always said 0.0.1. The version is `app.APP_VERSION`, or the installed package's
  metadata.

**Documents.** The repository's documents have been updated for readers who are new to the code. `README.md` lists
every measurement page and says what has been tested on hardware. `CONTRIBUTING.md` gives the terms, the house rules,
what to run before proposing a change and what a change must show to be accepted. `docs/README.md` says which document
answers which question, `docs/architecture.md` describes how the program is built, and `docs/testing.md` gives the
tests from the quick check to the release check. `NOTICE.md` lists the packages the program needs, and
`docs/protocol.md` names the source of each statement about the analyzer. `scripts/`, `tests/`, `captures/` and
`mockup/` each have a README.

**Known limits.**

- In Ledger, Level & distortion in continuous mode gives distortion in dB and percent, ignores the Distortion unit
  setting and does not show the supplementary live cards.
- In a window 1280 px wide with the settings beside the results, the ledger uses its narrow form, with the figures
  under the name.
- In the ledger at 1440 px, a long name in the Result column takes two lines.
- With Cards open on a page that shows at most eight cards, you can set a ninth card to Shown, but it disappears when
  you click Done.
- In Ledger, a view of Level & distortion held after Stop keeps the settings it stopped with in its rows and in
  Detail, but the graph follows the settings as they are now. After a change of external gain or of the level unit,
  the two differ.
- In Ledger, turning Limits off after stopping on a failure removes the verdict from the held rows, while Checks still
  reports it.
- In Ledger, Detail and All results of a held view show the Band and Weighting menus, which change the settings as
  they are now.
- If the analyzer limits both channels, a note may give only the left channel's figure.
- In a window 1024 px wide with the Guide open, the text of the Checks line overlaps the link "Show checks".
- A screen reader reads the ledger as a list of named groups, not as a table.

**Checked.** Built and tested on the simulated analyzer only: no analyzer was used and no sound was played. The work
was examined before release, and the corrections that led to are part of this entry. The new text in the window, the
help and the documents was proofread together with this entry, and the corrections were made. The whole check then ran
on the release's content on two computers: 13,671 tests passed, 2 failed, 8 were skipped as expected, 1 more was
skipped, and all 14 parts of the window's self-test passed. The two that failed were tests that still expected an
earlier arrangement: one expected cards on Level & distortion before a run in Stacked columns, where the page has its
tiles as before, and one looked in the README for a link that is now in the list of the documents. Both tests were
corrected and passed when run again. (Corrected on 29 December 2026: this paragraph first said that 9 tests were
skipped as expected. Eight are on the list of expected skips. The ninth was a test of a DAC page's cards. It was also
run for an analogue page, where it skipped itself. It now runs for the DAC page only.)

## Version 0.73.0, 28 December 2026: result cards in stacks, and modified settings marked on the four DAC test pages

**What changed.** On every measurement page, each result card is only as tall as its contents, with no gap below a
short card. Noise modulation, Out-of-band tests, Low-level signals and J-test & jitter now follow the layout of the
other measurement pages: a setting that is not at its default has a blue row, and the line under its control names the
default and offers a reset ("Default Both · Reset"). When the settings are below the results (in a narrow window, or
with the Guide open), the cards of settings on these pages stand in two stacks. No setting, default, limit or
measurement has changed, and neither has the hookup confirmation.

**Result cards.**

- The cards stand in stacks side by side, as many as fit. The stacks start on one line and may end at different
  heights. Previously, a card such as "Hum, every mains line" on Noise & hum was much taller than its neighbours and
  left a gap under them.
- The order of the cards is the same: the first row reads as before, and Tab goes through the cards in that order.
- A channel's second figure, such as the peak-to-peak value beside the RMS value, is on the channel's line. It goes
  under that line only where the card is too narrow for both.
- A note on the figures ("15 % of the noise") is always between the figures and the last line of the card. Previously,
  it was under the last line.
- In a window about 1280 px wide, four cards are in one row, as before, or two by two if a figure would not fit in its
  card.
- Detail is always beside the status of its card ("not judged"). Previously, it could move below the status.
- Nothing is left out: every figure, unit, note and Detail is still on its card.

**Buttons for two to four choices.** The words of a button are always inside it. A button with a long label, such as
"Resampled or converted" under Player conversion, is now wider than its neighbour, so the label fits on one line where
possible. Previously, the label took two lines in a narrow column, and the second line could fall below the button
after the window was resized.

**The four DAC test pages, when the settings are below the results.** Signal source is alone in the left stack, and
every other card is at the right. The closed line of settings that a run does not use is at the right as well, so no
card changes sides when you choose DSD or another Test.

**A closed line of unused settings, on every measurement page.**

- The settings under "Not used with DSD", "Settings a DAC run does not take" and "Not used on a DAC project" no longer
  have a blue row, a default or a reset. Previously, some pages marked them and offered a reset, although no run of
  the project uses them.
- "Not used by the DAC check" on DAC: device and path is the exception: Generator level and Sequence formats are set
  there for other runs, and they are still marked.
- With DSD, the line now begins with "Not used with DSD" on Noise modulation, Out-of-band tests, Low-level signals,
  J-test & jitter and Impulse & step response. Previously, its words differed from page to page.

**DSD on Noise modulation, J-test & jitter and Impulse & step response.** These pages do not support DSD. If DSD is
selected, the warning and the button to the DAC page now stay in view, even when the Signal source card is folded.
Previously, both were inside a closed line.

**The line under Format, on the pages that a DAC can play.** It now says which settings come from which page in two
sentences, for example "Uses FFT size and Window from this page. All other settings come from the DAC page."

**J-test & jitter.** The help of Word length says what 24 bits and 16 bits are for, and what a 16-bit stream plays.

**Low-level signals.**

- While Test is Tone on an offset or All, a warning under DC offset mode says that a DC-coupled DAC passes the offset
  to its output, and asks you to check that the connected equipment can accept DC. It stays in view when the card is
  folded. The help of DC offset mode and of DC offset begins with the same caution.
- The page now shows the same volts for an offset as the run and its result. They are calculated from the maximum
  input and output levels measured by the DAC check, or from Rated full-scale output if there are none. Previously,
  the page used the measured gain. Its figure could differ from the run's (353 mV instead of 356 mV), and it could
  show volts when the run gave none.
- While a change to a setting is being applied, the volts and the line about a lowered offset are hidden.
- An offset very near full scale leaves no room for the tone, so the run lowers it. A line under DC offset now shows
  the lowered offset, and the volts are for that offset. The runs themselves have not changed.
- In the sequence editor, the volts of an offset near full scale are shown as a maximum ("At most 2.14 V DC"). A step
  that plays DSD has no offset, so it shows neither volts nor the warning.
- The unit of DC offset, "of full scale", is on one line. Previously, it was on two lines and partly cut off.
- Each of the two offset settings has a help text of its own, and so does each choice of DC offset mode and of
  Low-level tone frequency.
- The line under Format now names only the settings that the selected test uses.
- The help for Low-level tone frequency is corrected. Near 1 kHz avoids the harmonics of both 50 Hz and 60 Hz mains,
  up to the fifth, whatever Mains frequency is set on Noise & hum.

**For programs.** In `GET /state`, `dac.plan` has a new entry, `lowlevel`. For each offset it gives the value
requested (`asked`), the value the run plays (`played`), whether it was lowered (`lowered`), the volts at the DAC's
output (`volts`) and their source (`from`: `levels` or `maker`).

**Known limits.**

- The Test card and the setting in it have the same name.
- When the settings are above the results, the Signal source card scrolls, so you may have to scroll to see the DSD
  warning.

**Checked.** Built and tested on the simulated analyzer only: no analyzer was used and no sound was played. The work
was examined before release, and the corrections that led to are part of this entry. The new text in the window, the
help and the documents was proofread together with this entry, and the corrections were made. The whole check then ran
on the release's content on two computers: 13,510 tests passed, none failed, 8 were skipped as expected, and all 14
parts of the window's self-test passed.

## Version 0.72.0, 28 December 2026: Impulse & step response of a DAC from a test file

**What this release is.** A new DAC measurement. One test file, played on this computer or on any player, gives the
impulse and step response of the player, the DAC and the analyzer's input: how long the filter rings before and after
the peak, and how far a step overshoots. Existing measurements give the same results as before.

**What a person meets**

- **A new page, Impulse & step response, among the DAC tests.** Choose File playback as Signal source. The program
  writes one 24-bit file at the project's sample rate, with a logarithmic sweep between two marks. You can play it on
  any player or on this computer. The DAC and the analyzer need no common clock: the clock difference is measured from
  the marks and the sweeps, and corrected.
- **Ringing times, before and after the peak, at each level you list** (−40, −60, −80 and −100 dB unless you change
  them; you can change the list after the measurement). The table shows how far each level is above the noise floor
  and how much the time can vary from run to run. A level less than 6 dB above the floor is shown as "below the
  floor". So is a level up to about 10 dB above it if noise in another run could reach that level. A time that is not
  clearly longer than a perfect wire's with the same settings is shown as an upper limit, "≤ 7.3 ms".
- **Sweep direction, Up or Down.** Harmonic distortion leaves echoes before the peak with Up and after it with Down.
  One sweep cannot tell an echo from ringing at the same time, so a ringing time that would end at an echo is not
  given. The table names the harmonic. If the filter rings past the second harmonic's echo (its time is shown under
  the setting), measure the ringing before the peak with Down and the ringing after the peak with Up. If an echo falls
  after the peak and inside the window, overshoot, rise time and sag are not given. Measure them with Up.
- **Overshoot, rise time, sag and ringing frequency**, measured from the step response over the whole time window, so
  that they are correct even for a filter that rings for seconds. The figures for a perfect wire are shown beside
  them.
- **The envelope as a graph**, from 1 ms to 15 s on either side of the peak, with a logarithmic or linear time axis.
  The floor and the echoes are marked. The impulse and step responses are graphs of their own.
- **The settings show how long the test file lasts and how many sweeps fit in one recording.** With the analyzer at
  192 kHz and a time window of 1 s, the file lasts 28 s and up to 8 sweeps fit. With 15 s it lasts 145 s and only one
  fits.
- **The floor is measured in the silences and, with two or more sweeps, between the sweeps too.** Two or more sweeps
  therefore include noise that appears only while the sweep plays. With one sweep that noise is not included, and a
  note says so.
- **If part of the file is lost, repeated or silent on the way, the result says which part** and gives no figures. If
  the signal after a silence arrives early or late, either samples were lost or repeated in the silence, or the DAC's
  clock shifted. The result says that the recording cannot show which. With one sweep, a response that ends well below
  half the sample rate can be caused by a filter or by a mute. Stream continuity is then "inconclusive", and the
  results are still given. Two or more sweeps tell the two apart. A missing mark, a mark too close to the noise, an
  overloaded input or a possibly incomplete recording is also reported. If one input has no signal, the results of the
  other are still given. A deep notch, a resonance, or images just above half the sample rate can cancel the sweep for
  a moment. This is not reported as a dropout.
- The Guide has a section on it: how to do it, what the figures mean, and how far they repeat.

**What a script meets**

- A measurement `impulse` with the settings group `impulse`: `window`, `levels`, `sweeps`, `direction`, `start`,
  `level`, `length`, `view`. `POST /api/v1/dac/testfiles` takes it. The figures are in `dac.results` and
  `dac.record.response`, each with its tolerance. A time that is not given has a code: `belowFloor`, `beyondWindow`,
  `distortion` or `analysisLimited` (with the upper limit in `beforeAtMostMs` or `afterAtMostMs`). For a step figure,
  the code is in `stepCode`. See `docs/api.md`, "Impulse & step response".
- `dac.plan.impulse` in `GET /api/v1/state` gives, before a run, the length of the sweep and of the file, the largest
  number of sweeps that fit, the reason if the file does not fit, and the time of the second harmonic's echo.
- With `dac.source` `"Audio device"`, and with the analyzer's outputs, it is refused with `dac_source_needed`; in DSD
  with `dac_not_built`. A file too long for one recording ends the job with `errorCode` `dac_file_too_long`, before
  the file is made.
- The check `continuity` has the reasons `mark-missing`, `mark-noisy`, `timing-coarse`, `timing-step` and `ends-early`
  besides those that other DAC measurements give.

**Known limits**

- It is built and tested on simulated players, DACs and analyzers. No real player, DAC or analyzer has been used.
- A mute at the same place in every sweep looks like a filter that ends there. With one sweep, a mute that starts when
  the sweep is above about 0.44 of the sample rate is not detected.
- A dropout within a sweep may not be detected if it is shorter than half a cycle of the sweep (3 ms at 170 Hz), if it
  is shorter than about 0.5 ms at higher frequencies, or if it falls above the device's passband.
- A steady tone in the silences raises the floor to the level of the tone, because the floor is the highest noise
  level, not the typical one.
- The response covers the band up to half the file's sample rate and rolls off to zero at 1.2 times half the sample
  rate. Images at higher frequencies are not included.
- The analyzer's own input filter is part of what is measured. It is not taken out.
- The envelope leaves out everything below 2.5 times the start frequency (50 Hz at the default setting), so that the
  slow decay of a coupling capacitor is not taken for filter ringing.
- Samples lost in a silence are not detected if the same number is added before the next sweep. The response is not
  affected.
- A device that rings for a long time at 997 Hz, the frequency of the marks, can be mistaken for a loss of samples.
- The delay between pressing play and the sound is not measured.
- One recording holds about 160 s at 192 kHz and about 75 s at 384 kHz.
- With File playback and an acquisition length of 0.25 s, the DAC check wrongly reports a failure of "DAC runs at the
  rate sent". Use 0.5 s or more. This fault was already in earlier releases.

**Checked.** Built and tested on simulated records and the simulated analyzer only: no analyzer was used and no sound
was played. The work was examined before release, and the corrections that led to are part of this entry. The new text
in the window, the help and the documents was proofread together with this entry, and the corrections were made. The
whole check then ran on the release's content on two computers: 13,388 tests passed, none failed, 8 were skipped as
expected, and all 14 parts of the window's self-test passed.

## Version 0.71.0, 28 December 2026: with a converting player, a small period difference no longer fails the DAC check

**What changed.**

- **Stream continuity with Player conversion set to "Resampled or converted".** The check compares each period of a
  record with the next. Until now any difference over its threshold failed the check, however small, and later DAC
  measurements were then refused. The check now estimates how large a slip could have caused the difference:
  - **The cause can be a slip of 100 ns or more:** the check fails, as before. The smallest piece in which a player
    sends a stream today lasts 0.33 µs, so a lost or repeated piece is always larger than 100 ns.
  - **The DC offset changed between the two periods:** the record stays confirmed. Its row shows the change, for
    example "the DC offset changes by 127 µV between two periods, at either 2.49 ms or 1 s into the record (R)". The
    check also looks for a slip beside the change. If it finds a slip that could be 100 ns or more, the check fails.
    If the noise could hide such a slip, the record is inconclusive.
  - **Anything else,** such as a short burst of noise: the record is inconclusive, and later measurements are not
    refused. The row shows where the difference is and how large a slip could be there.
- **A new search for a lasting shift, also with a converting player only.** After a slip, the rest of the record is
  early or late. The check looks for such a step in the timing of every record of one steady tone. The check fails if
  the step is 100 ns or more. It also fails for a smaller step if single blocks of the record stand out. Any other
  smaller step makes the record inconclusive, because a clock can shift that much without losing a sample. If a record
  has two such steps, the larger one decides.
- **An abrupt step of the DC offset, with a converting player only.** Previously, the search for splices mistook such
  a step for a splice, and the check failed. The step is now noted in the record's row, and a splice beside it still
  fails.
- **Records that can't show a slip of 100 ns, with a converting player only.** A record is confirmed only if it could
  have shown a slip of 100 ns. If not, it is inconclusive, and its row gives the smallest slip it could show and the
  reason.
- **Two possible places for a disturbance.** A record of only two periods shows that they differ, but not which of
  them is disturbed. The sentence then names both places.
- With Player conversion set to "None", nothing changes: any such difference fails the check, and the messages are the
  same.

**Why.** Issue #7. With a player that converts PCM to DSD, a DAC check failed although nothing was wrong. The DC
offset of the recording was 0.13 mV lower at the start of a record than one second later. A second failure, with
another modulator, had the same cause.

**New fields for scripts.** A record with such a difference has new figures: the slip that fits the difference best,
the largest possible slip, the change of the DC offset, the verdict, and the result of the test for a lasting shift.
The reason `small-departure` marks a record that is inconclusive because of it, and the reason `slip-unseen` marks a
record that could not have shown a slip of 100 ns. The fields are in docs/api.md, under the DAC check's stream
continuity.

**How far readings move.** No reading moves. Three verdicts do, all of Stream continuity with a converting player:

- A record that failed only because its periods differ is now confirmed if the DC offset explains the difference and
  the noise could not hide a slip of 100 ns beside the change. Otherwise, if no slip of 100 ns or more and no lasting
  shift is found, the record is inconclusive.
- A record with a lasting shift of 100 ns or more now fails even if no single period stood out. Previously, a slip in
  the middle of a record of two periods could be missed. With a smaller shift such a record is now inconclusive
  instead of confirmed.
- A record that could not have shown a slip of 100 ns is now inconclusive instead of confirmed. In simulated runs,
  every record of the level ladder stayed confirmed. In complete runs of the DAC check, with 19 to 28 records, 4 to 6
  records changed from confirmed to inconclusive: the quietest bit-toggle tones and the low-level noise and
  word-length records. The result of the whole check was inconclusive both before and after this change.

**Known limits.**

- These are the results of simulated trials with the noise of real recordings and fixed random seeds, at 0 to −20
  dBFS, with the slip in the middle nine tenths of the record:
  - No slip: none of 5,000 records failed.
  - Slip of 105 ns or 709 ns: all 1,000 records of each failed.
  - Slip of 22 ns or 50 ns: failed or inconclusive, never confirmed.
- At −60 dBFS, a slip of 105 ns is inconclusive. A slip of 709 ns still fails.
- The size of a lasting shift can be wrong by whole cycles of the tone. The search needs one steady tone and a long
  enough record: about 0.3 s for tones from 100 Hz up, and longer for lower tones (about 1.4 s at 20 Hz). If a record
  whose periods differ can't be searched, its row says why.
- In trials, the estimate of the largest possible slip was up to 1.7 ns too small, so a slip just over 100 ns can
  still be inconclusive.
- In a record whose period is shorter than two cycles of its lowest tone, a slip of 100 ns or more at a flagged place
  is harder to rule out. If it can't be ruled out, the check fails, and the row gives the short period as the reason.
- Slips near the start or end of a record are more likely to be missed. In the first or last 2 ms, a slip of 105 ns
  was missed in a quarter to two thirds of the trials. In the first or last millisecond, a slip of 709 ns was missed
  in 3 to 8 % of the trials.
- An abrupt step of the DC offset in the first or last cycle of the tone still fails the check as a splice.
- Two opposite shifts less than about 30 ms apart can make the record inconclusive instead of failed.

**Checked.** Built and tested on simulated records and the simulated analyzer only: no analyzer was used and no sound
was played. The new check was also run on the three recordings of issue #7: all three are confirmed with Player
conversion set to "Resampled or converted", and with "None" their verdicts are as in 0.70.0. A test holds the check
with "None" to the results it gave in 0.70.0. The work was examined twice before release, and each examination led to
corrections that are part of this entry. The new text in the window, the help and the documents was proofread together
with this entry, and the corrections were made. The whole check then ran on the release's content on two computers:
12,922 tests passed, none failed, 8 were skipped as expected, and all 13 parts of the window's self-test passed.

## Version 0.70.0, 27 December 2026: cards in two stacks on four pages

**What changed.** The cards of the Project, Signal path and Analyzer pages now stand in two stacks, as in the sequence
editor. A tall card no longer leaves a gap beside it, and a card is wide enough for a label at the left of its
control. In a window too narrow for two cards side by side, there is one stack. No setting, default, limit or
measurement has changed, and neither has the hookup confirmation.

**Project.** Project, Save a copy, Runs between projects, Settings & sharing and Other projects are at the left.
Device under test and Hookup checks are at the right.

**Signal path.** Wiring covers both ends of the path, so its card is above both stacks. Generator outputs, Generator
reference and Device under test are at the left. Analyzer inputs and Pin assignments are at the right.

**Analyzer.** Analyzer characterisation, Connection and Front panel are at the left. All other cards are at the right.
The page has the same two stacks with no project open.

**DAC: device and path.**

- The cards are in two stacks only when the settings are below the results: in a narrow window, or with the Guide
  open. Beside the results, or in the strip above them, the settings are one stack, as on every other measurement
  page. In two stacks, Signal source, Format and Acquisition are at the left, and Next run is above both.
- A setting that is not at its default has a blue row, and the line under its control names the default and offers a
  reset: "Default 1.4 s · Reset". For what you enter about the DAC, such as Warm-up time, the line is "Default empty ·
  Reset".
- Some defaults do not work with your other settings. For example, the default PCM sample rate is too low for a sweep
  that stops at 30 kHz. The line then has no Reset and says what to change, even if that setting is on another page:
  "Default 48 kHz · To reset, lower Stop frequency on the Stepped frequency sweep page to below 23520 Hz". Reset card
  still resets the other settings of the card. Previously, the app refused the whole reset.
- The hover text of Reset card, and the message after the reset, name each setting that is not reset and give the
  reason. On Output & input impedance, this applies to Second load when its default is the same as the first load.
- If you reset Room temperature right after you typed a value in °F, the typed value no longer comes back into the
  box.

**Help for single rows.** On the Project and Analyzer pages, Created, Projects folder, Version, Script and sequence
runs and Date format now have their own help text. Previously, each opened a general text on another subject. The help
for Firmware, USB supply and Temperature now gives the normal values. The help for the front-panel lights now covers
all three lights in its first paragraph. The texts no longer name files or addresses that only a programmer needs. In
demo mode, USB link shows "Not used in demo mode".

**Other corrections.**

- The Analyzer page with no project open always begins with the line about what a project saves. Previously, if you
  closed a project from a measurement's page, the calibration table could appear above that line.
- Under Divider voltage rating, the line for a path without a divider now says when the rating is used. Version shows
  only the version number.

**Known limits.**

- The Project, Signal path and Analyzer pages have no Reset card, so a setting there has no blue row when it is not at
  its default.
- On the Project page, the right stack is short when Loopback or Impedance jig is chosen, which leaves empty space
  below it. Cards do not move to the other stack to fill the space. In a narrow window with one stack, Device under
  test and Hookup checks come after Other projects.
- On DAC: device and path, everything that you enter about the DAC counts as changed from its default, so a fully
  described DAC has many blue rows.
- If you press Reset card right after you change a setting, before the app has answered, the app can still refuse the
  reset, or the message can give a reason that no longer applies.
- The line "To reset, lower Stop frequency …" does not say when you must lower Start frequency first.

**Checked.** Built and tested on the simulated analyzer only: no analyzer was used and no sound was played. The work
was examined twice before release, and each examination led to corrections that are part of this entry. The lines that
name what stands in the way of a default are held to the app's own settings check by a test that walks hand-made and
random states and fails when that check gains a rule that the window does not know. The new text in the window, the
help and the documents was proofread together with this entry, and 46 sentences were corrected. The whole check then
ran on the release's content with two workers: 12,574 tests passed, none failed, and all 13 parts of the window's
self-test passed.

## Version 0.69.0, 26 December 2026: recordings with lost frames are repeated or reported

**What changed.** Sweeps, single tones, noise and the captures of a DAC run are made of separate recordings. If the
app was held up for a moment during a recording, frames could be missing, and the app did not notice. The recording
had its full length, and there was no error. Now the app notices, and repeats the recording.

- **Every recording keeps 0.2 s of transfers queued with the analyzer, at every sample rate.** Before, it was five
  transfers: 0.2 s at 48 kHz, but 107 ms at 96 kHz and 53 ms at 192 kHz. A shorter hold-up now does no harm.
- **The app notes when it sends each transfer and when its data arrives.** Frames may be missing if the analyzer had
  nothing left to play when the next transfer was sent, or if every later transfer arrived late by the same amount.
  This also works when the hold-up comes right at the start of a recording, and when the analyzer's clock and the
  computer's differ by up to 200 parts per million over the longest recording the app makes. If the send times and the
  arrival times contradict each other, a gap is possible but not certain. The app then also repeats the recording, and
  gives the most that may be missing.
- **Such a recording is repeated once.** The second one plays the same signal at the same level, after the same
  checks. The first one is thrown away. If the second one is complete, the run is an ordinary run. The heading of "All
  results" then says "1 recording repeated after lost frames".
- **The first recording is looked at before the second one plays.** There is no second recording if the first one
  overloaded, or if it would have made the run stop or change the level. For example, a stepped sweep that stops at a
  THD+N of 1 % stops there, even if frames are missing from that step. The same applies to the short readings that set
  a level at the device's output. A reading is not repeated if it shows that the device clips or that the level needed
  is above the ceiling.
- **If part of the second recording may be missing too, the run goes on with it, and the results page says so:** "Part
  of a recording may be missing: up to 62 ms at 0.17 s (1 kHz, −10 dBV). Run the measurement again. Closing other
  programs may help." The results are shown, but the run is not judged against limits.

**DAC measurements.** A PCM signal that the app plays to an audio device keeps playing, so its capture can also be
repeated. A test file, a signal between two pilots and a DSD signal play only once. Their captures are not repeated,
and the run goes on with a warning. The checks that need a whole recording are then "not judged" for that capture.
Stream continuity is one of them: a gap in the capture is no longer reported as a dropout of the DAC or its stream.

**Not repeated.** Some recordings start right after a change and measure what happens then: the attenuator's release
on Level & distortion, the settling of the input ranges on Noise & hum, the sample-rate settling time and, in the
analyzer's characterisation, the settling after a change of sample rate and the polarity check. A second recording
would start too late. Two kinds of recording follow each other without a pause, so they are not repeated either: the
readings of a sweep step with settling on, and the pairs that compare two input ranges. In a sweep step, a reading
that may have a gap is left out, even if it is the first. In a pair, the gap is noted.

**Characterising the analyzer** also repeats a recording. If the second one may also have a gap, a note on that step
says so. A baseline read from such a recording is saved and flagged.

**The 384 kHz check** is not judged if one of its recordings may have a gap. It then neither passes nor fails, 384 kHz
stays unavailable, and the page says to run that part again. A part that passed before with the same firmware still
counts. The part with a DAC uses levels from the DAC check. If a recording in that check had a gap, this part is not
judged either, and the page says to run "DAC: device and path" again first.

**The sample-rate settling time and the gain measured on the Signal path page** are not taken from a recording that
may have a gap. Nothing is saved, and a message says so.

**A DAC path check** is not judged either if it takes its full scale or its reference from such a recording, even if
its own signal is complete. A gap in a recording that the check did not use does not count. If a later run uses the
levels of a DAC check that had a gap, its notes say so.

**"Limit not judged"** no longer has "(graded against the limits saved with the run)" after it, on the page, in the
report and in the CSV: nothing was graded.

**Why.** Issue #11. In a test on a simulated device at 192 kHz, a hold-up of 100 ms lost 12056 frames of a recording
that looked complete. In a DAC check, that could look like a fault of the DAC.

**How far readings move.** Readings do not change in a run without lost frames. Its recordings are the same as before,
bit for bit.

**What programs read now.** Every new run has `acquisitions` in its results: `{"repeated": 0, "withLosses": 0}` for a
clean run. A recording that was not used in the end, for example because it was replaced by one on another input
range, does not count in either. If `withLosses` is not 0, `losses` lists the places, each with the recording it is in
(`acquisition`), `checks` has a warning (`id` `"run.losses"`), and `verdict` is `null`. If a limit is set, `ungraded`
gives the reason. Runs saved by an earlier version do not have these fields. The 384 kHz check has a new `case` and
part `state`, `notJudged`, and a new verdict, `not judged`. `POST /analyzer/relock` and `POST /path/measure` can
answer 409 `recording_lost`.

**Known limits.**

- Tested on the simulated analyzer only. Two things are new for a real analyzer. Below 384 kHz, up to 19 transfers are
  queued in each direction (before: 5), whether the recording plays or only records. The same signal can be played
  twice in a row, if the first recording had a gap. After a stop, the app waits up to 2 s for the transfers it
  cancelled, as before. New: it then tells the analyzer to stop and waits up to 0.5 s more. If some transfers are
  still missing, the app plays and records nothing more on that connection. Disconnect the analyzer, then connect it
  again.
- What a real analyzer does when it has nothing left to play is not known: it may drop frames or pause. Both were
  simulated. If it pauses, nothing is missing, but the app cannot tell, so it still repeats the recording.
- A transfer counts as late if it was sent more than 0.25 ms after the one before it must have ended. The times are
  not known more precisely, so a shorter gap is not reported.
- It is not known how evenly the first transfers of a real analyzer arrive. A steady delay that starts within the
  first five transfers does not count as a loss if every transfer was sent in time and one of these is true: the delay
  is shorter than half a transfer plus 1 ms (about 6 ms at 192 kHz), or it starts in the part of the recording that is
  thrown away, even if it continues into the part that is used.
- Transfers that arrive late just before the end of a recording do not count if every transfer was sent in time.
- A loss of less than about 1 ms is found only if the analyzer had nothing left to play when the next transfer was
  sent.
- A gap in a part that is not used, such as the wait for the inputs to settle, is not reported. Nor is a gap in a DAC
  capture that was replaced by one on another range or with quieter pilots.

**Checked.** Built and tested on the simulated analyzer only: no analyzer was used and no sound was played. The work
was examined three times before release, and each examination led to corrections that are part of this entry. Each of
the last seven corrections came with a test that failed before it. The work was then moved onto 0.68.0. There, the
recordings of a run without lost frames were compared with those of 0.68.0 at 48, 96, 192 and 384 kHz and were the
same, bit for bit, and ten DAC runs with 32 path checks gave the same results apart from the new `acquisitions` field.
The new text in the window, the help and the documents was proofread together with this entry, and 66 sentences were
corrected. The whole check then ran on the release's content with two workers while other work kept the computer busy:
12,510 tests passed, none failed, and all 13 parts of the window's self-test passed.

## Version 0.68.0, 26 December 2026: DAC measurements corrected: comparisons, input ranges, path checks, the clock

**What this release is.** Corrections to the DAC measurements, found by examining each of them against AES17 and
against the others. Most make a reading or a check claim less where it claimed too much: a figure is "verified" only
against what the analyzer itself contributes at the device, a check is "confirmed" only on what was measured, and a
name from AES17 is used only for a signal played at that clause's level. What is listed is measured from 0.65.0. The
hookup confirmation is unchanged.

**What changed for a person measuring a DAC**

**What a reading is compared with**

- **If you set an attenuator, a divider or a preamplifier in the signal path, the analyzer's own noise and distortion
  are now referred to the device, as the readings are.** With a 20 dB attenuator, the analyzer's own noise referred to
  the device is 20 dB higher. Before, the app used the noise at the inputs, so it showed "verified" too easily. This
  applies to every DAC reading that is compared with the analyzer's own: noise, dynamic range, THD+N and its
  harmonics, SINAD, SNR, modulation distortion, mains hum, out-of-band noise and the DSD readings. With a
  preamplifier, the app uses the analyzer's noise at the inputs, because the preamplifier's own noise is not known.
- **Out-of-band noise (AES17-2020, 6.4.3) is now compared with the analyzer's own noise.** The characterisation now
  also measures the analyzer's noise above the audio band. It uses the shorted-input recordings that it already makes,
  so there are no extra steps. Out-of-band noise three times (9.54 dB) or more above it is "verified". Less than that,
  it is "limited by the analyzer" and shown with "<". A characterisation made before this release is still valid.
  Until you run its shorted-input step again, only out-of-band noise is "not judged", and the page says why.
- **Dynamic range is now also compared with the analyzer's own distortion**, as THD+N already was. What remains when
  the −60 dB tone is removed includes the analyzer's harmonics as well as its noise. Before, a figure that came only
  from the analyzer could be "verified". This applies to every dynamic range: AES17, A-weighted, unweighted and DSD.
  If one of those harmonics is not characterised at that level, the reading is "not judged".
- **Ultrasonic noise relative to the input range's clip point (DSD) is now calculated at the analyzer's input.** With
  a 20 dB preamplifier it was 20 dB too low.
- **The analyzer's own distortion is taken more cautiously.** Between two characterised levels, the app now uses the
  larger of the two figures instead of interpolating. If a harmonic was not measured at a characterised level, it is
  "not known" at that level.
- **Levels measured on two input ranges are now corrected for the characterised step between those ranges before they
  are compared.** This applies to the maximum output level (L2); dynamic range; THD+N against output level;
  out-of-band noise and mains hum relative to L2; the shortfall at 3 dB over the maximum input level; the output level
  and gain compared with the last DAC check; a DSD tone or sub-LSB tone compared with a level or gain from that check.
  The output level check shows the correction. If that step is not characterised, or the DAC check was made with an
  earlier version that did not save its input range, the reading says so and the check shows "cannot tell" instead of
  "confirmed". Run the DAC check again to save the range.

**Signal path checks**

- **DoP decoding is confirmed only if PCM full scale was measured**, either with this run's full-scale PCM tone or as
  the DAC check's maximum output level when the maximum input level is full scale. If full scale is calculated from
  the gain at a low level or taken from the maker's figure, the DSD-to-PCM offset is still shown, marked as estimated
  or entered, and the check shows "cannot tell". The reason is that a DAC's output at full scale can be lower than its
  gain predicts.
- **The DoP decoding and DoP lock checks now use every recording of a DSD tone**, including the one on the next input
  range and the repeat. Before, a DAC that briefly lost lock in one of those recordings passed.
- **Each channel is compared with its own level.** If full scale, gain or maximum output level is known for only one
  channel, the other channel shows a dash in the checks, on the cards and in the volts beside dBFS and dB SA-CD. If
  the gain is known for only one channel and the run saved one maximum output level for both, the other channel's
  volts are worked out from that level. In the report, the full-scale row then gives each channel's figure and where
  it comes from. A sub-LSB tone is no longer called clean if its level can't be checked.
- **The bit toggle no longer counts a USB line as a bit.** At 48 and 96 kHz the toggled tone is at a multiple of the
  USB frame rate. Before, a USB line there as strong as the lowest bit was counted as that bit. The check now shows
  "cannot tell". If the count is only a lower limit, it is shown as "at least", with the count for each channel. If
  the toggles were played on one channel, the count is for that channel only.
- **The rate check claims less.** The check still fails if there is a line stronger than the test tone's image at a
  frequency that is not an image frequency of any standard rate. But the check no longer calls this proof of
  resampling, because it could be another signal. (Since 0.62.0 this was so only if no image was detected.) If the
  expected image is not found and the line taken for an image is at a multiple of the USB frame rate, the check adds
  that it may be a USB frame-rate line. "Confirmed" refers to the sample rate of the signal through the path, not to
  the converter's own clock.
- **Stream continuity now lists what it did not check**: the ends of a recording that the block check did not read,
  and the recordings left out of a failed check. It also says that it can't detect a clock that moved between two
  pilot tones and came back. DSD recordings are checked for a slip of one DoP frame (16 DSD samples). For a DSD
  recording or a very short one, the smallest detectable slip was given as far too small. It is now the smallest slip
  that the check actually detects in that recording, or no figure if there is none.
- **The compression sweep of the Out-of-band tests checks the output level** against the last DAC check, as the level
  sweep does.
- **DoP decoding now says what it found**: more noise than in the DSD stream, more distortion but no more noise,
  figures lower than the stream's own, or that the stream's own figures are not known. If there is more noise, it also
  shows the noise floor measured with the silent DSD signals.
- **With Player conversion set to Resampled or converted**, the checks that are reported but not judged (sample rate,
  word length, DoP) give the same reasons and text as in 0.62.0. Only a level in them can change, because it is now
  corrected for the input range of the tone. The other changes in this list also apply: stream continuity, output
  level, and the noise and distortion readings.

**The clock**

- **A USB line beside the test tone no longer times the DAC's clock.** Noise at the USB frame rates (1 kHz and 8 kHz)
  follows the computer's clock and can be up to 100 ppm off in either direction. If there is a line there, the app
  uses the test tone for timing only if its level or frequency identifies it clearly. Otherwise it records the signal
  again between two pilot tones, uses those for timing, and the run says why.
- **A wideband signal between pilot tones** (the headroom sequence) is now rejected if samples were lost or repeated
  between the pilot tones, or if the part to be analysed would overlap one of them. The run gives the reason.

**Names and levels**

- **A measurement carries the name of an AES17 clause only if its signal was played within 0.01 dB of the level in
  that clause.** This is AES17's accuracy for a digital generator. The limit was 0.5 dB before. It applies to every
  clause that sets a level, to each channel, and to every reading of gain stability. If the level is not known, the
  name is not used. The app plays these signals at their exact levels.
- **Gain non-linearity and low-level noise modulation now use the levels that were sent, not the nominal levels of the
  steps.** Before, a step sent 0.2 dB too low appeared as 0.2 dB of non-linearity on a linear DAC. The app's own
  signals are sent at their nominal levels, so their figures do not change.
- **A sweep now says so if it ends more than 0.05 % short of the band edge.** This is AES17's accuracy for the
  frequency of a generator. The limit was 1 % before.
- **The highest usable DSD level is the lower of the two limits**, THD+N and compression. If a level in the search
  could not be read, the search stops there and the result is "at least" the last level that was read.
- **The DAC check now shows the level at which it actually measured the gain.** If the −20 dBFS tone could not be
  read, the gain comes from the lowest step of the level ladder. The DAC check saves that level and the input range
  with the gain, and later runs use them.
- **For a reading shown as a dash, the run's notes list only the departures from AES17 in the signal that was
  played**, such as a signal without dither or at the wrong level. Its other departures are no longer listed.

**Other readings**

- **Tone on an offset (Low-level tests)**: The clock's limit for its distortion and noise is now calculated at the
  frequency of the tone. Before, they could be shown as dashes even if the DAC's clock was good.
- **Weighted noise and dynamic range from a short recording** now apply the correct weighting to a line at 20 Hz or a
  mains line.
- **The check by two methods** now measures a 20 Hz line in full in recordings of about 2.7 s or more. Shorter
  recordings still use the earlier filter. If the two methods then differ only because of a line under 40 Hz, the
  check shows "cannot tell" and recommends a longer Acquisition length.
- **The DAC page's Graph setting has a new choice, Compression.** It shows how far the output is below what the gain
  predicts, at each step of the level ladder. Before, this curve was on the THD+N graph of the ladder.
- **Jitter from sidebands and the DAC's own noise no longer accept all-zero codes as digital zero.** Digital zero must
  have dither.

**How far readings move**

- If Probe / preamp gain is 0 dB, both channels work and every range step is characterised, THD+N, noise, dynamic
  range and level do not change when they are "verified", that is 9.54 dB or more above the analyzer's own. A "<"
  limit that comes from the analyzer's own distortion can rise by up to about 2 dB.
- With an attenuator, the margin to the analyzer's own noise is smaller by the attenuator's loss. For example, a 25 dB
  margin becomes 5 dB with a 20 dB attenuator. Distortion is compared with the analyzer's own at the level that the
  tone has at its input.
- A clock offset measured with a tone near a USB line could be wrong by up to about 900 ppm. It is now correct, or it
  is measured with the pilot tones.
- Weighted noise changes only if there is a line at the bottom of the band. The level of that line can fall by up to
  1.5 dB with A-weighting.
- The highest usable DSD level can only fall. Every other check either gives the same answer or a stricter one, with
  one exception. If two DAC checks used different input ranges and their levels differed by exactly the characterised
  step between those ranges, the check failed before. It is now confirmed, because the DAC gave the same level.
  Conversely, a DAC turned down by exactly that step was confirmed before and now fails.
- The verdict on a dynamic range changes only if the analyzer's own distortion is within 9.54 dB of it or is not
  characterised at that level. A dynamic range shown as "> …" is lower than before, because the analyzer's harmonics
  are now included: 0.15 dB lower in a simulated run.

**For programs that read the API or saved runs**

- The record now has `gainSource` `{part, levelDbfs, inputRange}` and `gainBasisRange` beside the gain. `dacLevels`
  has the same two fields and `l2BasisRange`. In a level check, a channel's `earlierOk` and `gainOk` can be null.
- `dac.view` can be `Compression`. In a `dac` run `ladderShortfall:L` and `:R` are in the view `compression`. Runs
  saved with the earlier view names still open.
- Reason codes: `line-unexplained` (rate), `low-line-short-record` (two methods), `range-step-unknown`,
  `range-not-saved`, `dop-level-estimated`, `decode-distorted`, `decode-differs`, `decode-own-unknown`,
  `tone-level-unknown`.
- DoP and sub-LSB tone: `rangeWhy`, the reason code if a saved level could not be corrected for the tone's input
  range. DoP figures: `channels.<ch>.fullScaleMeasured`, `floors`, `lockLookedAtFurther`; the offset's procedure saves
  `record.pcmFullScale`. Sub-LSB tone: `way` can be `level not known`. Bit toggle: `channelsPlayed`, the bound `">"`.
  Rate: `unexplained` (true too if the `reason` is 0.62.0's `image-filtered`), and `usbLineHz` on a failed check.
  Continuity: `unreadS`. The overall `makerOk` and `earlierOk` are null if one channel was not compared.
- On a DSD recording `periods.<ch>.oneFrameTimes` is for one DoP frame, `oneDsdSampleTimes` for one DSD sample, and
  `periods.<ch>.smallestSlipS` can be null.
- The characterisation's `figures` have `highNoiseDbv`; the out-of-band procedure's record has `ownDbv` by channel.
- With `dac.conversion` `Resampled or converted`: `lockLookedAtFurther` is empty, and "Bits in use" is a dash, not a
  lower bound.
- An `oob` run can carry a `path.level` result. If a reading is withdrawn, its departures are no longer in the reading
  or in `record.departures`. Departures in the signal that was played can be in `record.notes`.
- A run saved earlier keeps its stored results until it is analysed again.

**Known limits**

- The analyzer's distortion was characterised with nothing connected before its inputs. If Probe / preamp gain is not
  0 dB and the characterisation has no distortion figure to judge against at the tone's level at the device, the
  figure at the tone's level at the input is shown but not used to judge the reading. A loud tone with an attenuator
  is the usual case.
- On the test-file route DoP decoding can be confirmed only after a DAC check whose maximum input level is full scale.
- DAC checks made before this release did not save the input range their gain was measured on, so the first DAC check
  made with this version can't confirm the output level. The second one can.
- If PCM full scale is measured in the same run as the DSD tone, the two are compared without a correction, even if
  they were measured on different input ranges.
- A line at a multiple of 8 kHz that is stronger than the lines beside it prevents a "confirmed" rate check, even if
  it is a USB line.
- A DAC whose clock is more than 100 ppm off, playing a lone tone close to 8 kHz at a level not yet known, is timed
  with the pilot tones.
- The block check and the pilot tone check remove USB lines only at exactly 1 kHz and 8 kHz.
- To see Compression against frequency in Out-of-band tests, choose it under More.
- If Player conversion is set to Resampled or converted, a brief loss of lock in the second recording of a DSD tone
  (one range up, or on the first range again) does not fail the DoP check, as in 0.62.0. If tones were played on one
  channel at a time only, a dead channel makes the rate check inconclusive.

**Checked.** Built and tested on the simulated analyzer and simulated DACs only: no analyzer was used and no sound was
played. The corrections were built in five parts. Each part and then the whole were examined several times before
release, and each examination led to corrections that are part of this entry. The work was then moved onto 0.65.0 and
onto 0.67.0. The new text in the window, the help and the documents was proofread together with this entry, and 187
sentences were corrected. Three tests failed afterwards. Two of them expected one channel's level to be used for the
other, which this release ends. The third showed that the report's full-scale row gave one figure for both channels,
and that is corrected. The whole check ran on the release's content with two workers while other work kept the
computer busy: 12,352 tests passed, 1 failed, and 12 of the 13 parts of the window's self-test passed. The failed test
is about a characterisation that meets another analyzer after a reconnection. Run alone, it passed six times out of
six, and the failed part of the self-test passed too; this release does not change the code that either of them tests.
The test guards a safety rule, so the backlog has an item to find out why it can fail on a busy computer. The whole
check was not repeated.

## Version 0.67.0, 25 December 2026: a listening run keeps up with the analyzer, and says what it lost

**What changed.** Switching transients listens to the inputs for the time you set. If the computer was busy, parts of
the recording could be missing, and nothing on the results page said so. The run now keeps up through longer hold-ups,
and if something is missing all the same, the results page says how much, at how many places and where the first one
is.

- **The app reads the analyzer in a thread that does nothing else.** What it reads goes into a queue (up to 64 MB, 43
  s at 192 kHz) for a second thread, which turns it into volts. A listening run never throws a block away because the
  app was slow to collect it. Before, 0.34 s of delay at 192 kHz was enough to lose one.
- **A listening run keeps 0.8 s of transfers queued with the analyzer** (0.2 s before). If the whole app is held up
  for less than that, the stream does not run dry. If the computer cannot queue that many, the run goes on with fewer,
  but never with less than the 0.2 s that every stream has.
- **"Switch the device now" appears once the recording has begun.** It used to appear before the stream was open, so a
  pop in the first moments was not recorded. Until the recording begins, the line now says "Starting: don't switch the
  device yet".
- **The app switches between its own threads faster while a stream is open.** On the simulated analyzer, a second
  thread that computed without a pause used to cause hundreds of gaps. It now causes none.
- The threads that read the stream ask macOS for a higher quality of service. App Nap is off during a listening run or
  a recording of the inputs. Nothing is installed for this.

**What the results page says.** If frames are missing, a warning appears, for example: "Part of the recording may be
missing: 48 ms at 0.76 s. Times after 0.76 s may be 48 ms too early. Run the measurement again. Closing other programs
may help." The warning about lost blocks has been in the app since 14 November, but because of a mistake it never
appeared.

**Losses that the app can count** (a transfer that came back short, or the queue full) have silence of the same length
in their place, so the times after them are right. The analysis leaves the silence out: no pop is found in it, and the
resting level and the quietest quarter second are not taken from it. Before, a short transfer ended the run with an
error.

**Losses that only the arrival times suggest** are listed, and the audio is left as it arrived, as in a recording of
the inputs. The times after such a loss may be too early by its length, and the warning says from what time on. The
app cannot tell whether frames were lost or the computer only noticed the transfers late.

**Peaks and transients at an estimated loss.** Where frames were lost and nothing was put in, the audio is joined, and
the join can be a step that was not in the signal. If the A-weighted peak or the largest peak between the samples was
found there, the warning says that it may come from the gap, and the results page marks that reading as not judged.
The largest peak is a sample that was read, so it is not affected. If part of the transient may be missing, the
transient duration is also marked as not judged, and the warning says that it may be too short.

**If too much is missing.** If every stretch between the inserted silence is shorter than a quarter of a second, the
resting level and the quietest quarter second are not stated, and the page does not say whether there was a pop.

**A run that is cut short.** If the connection to the analyzer is closed before the time is up, the run is saved as
stopped early, with the warning "Stopped early: what was recorded is saved." Before, it was saved as if it were
complete. If the stream does not end at all, the run fails with a message, and nothing else can use the analyzer until
the stream ends. If the recording is complete but the stream could not be stopped cleanly afterwards, the run is saved
with a warning.

**Closing the connection.** If the analyzer is disconnected while a stream is still running, the app now ends the
stream first. If the stream does not end, the app no longer closes the connection under it. The connection stays open
until the stream ends or the app quits, and the log says so.

**Why.** On a real analyzer, listening runs at 192 kHz lost frames while the computer was busy, and one gap was 9216
frames long (issue #10). The only sign was a number in the run's `.npz` file. It counted some losses several times and
others not at all, and it included losses after the end of the recording.

**How far readings move.** In a run that lost nothing, no reading moves. In a run with inserted silence, peaks, times
and levels are measured on the rest of the recording. The readings of saved runs do not change.

**What programs read now.** In the results of `pop`:

- `lost` is the number of places where frames are missing or may be missing. It is still a number, and still in the
  run's `.npz` file, but its meaning has changed: three blocks lost in a row are 1, not 3, and blocks after the end of
  the recording do not count. In a recording of the inputs (`POST /capture`), `lost` is the list itself.
- `losses` is that list, with the same fields as a recording's `lost`.
- `lostFrames` is the sum of the frames missing at these places, counted and estimated. Places where the number is not
  known add nothing.
- `behindMs` is the longest delay with which the app read a transfer, in milliseconds. It is always given, even for a
  run that lost nothing. The first five transfers of the stream are left out.
- `queuedMs` is the length of the queue of transfers to the analyzer, in milliseconds. It is 800, or less if the
  computer could not queue as many transfers.
- `atJoin`, for each channel of a run with an estimated loss, lists the peaks that may come from the gap (`"peakAV"`,
  `"truePeakV"`), and `"duration"` if the transient duration may be too short.
- `stopFailed` gives the reason why the stream could not be stopped after the recording. It is there only in that
  case.
- `restV`, `quietRms`, `quietDbv` and `found` are `null` if too much of the recording is missing to state them.

The results of runs saved by an earlier version do not have the new fields. The job's progress is now reported at most
four times a second. Before, it was reported for every block, 23 times a second at 192 kHz.

**Other pages.** Continuous mode, Data logging, Wow & flutter and a sweep from an outside source also read in a thread
of their own when they only listen. They still keep 0.2 s queued, and a slow computer still costs them blocks, as
before. In the driver, setting a tone on a session that has only listened now always starts a new stream. The app
never does this. The 384 kHz check now counts how often the stream ran dry only up to the last block that it uses. If
the app's own processing fails while a page listens, the page now shows that error at once. Before, it waited and then
reported that no block came in time. If the stream runs dry in continuous mode, the average now starts again with the
first block that reaches past the interruption. Before, it could start again a few blocks too early, and the average
then held blocks from both sides of it.

**Recordings of the inputs.** If transfers came back short just before an estimated loss, `placeWithinFrames` now
covers them too, because the loss may be in one of them.

**Known limits.**

- Tested on the simulated analyzer only. These things are new for a real one: the longer queue (19, 38 and 75
  transfers in each direction at 48, 96 and 192 kHz, where it was 5, 10 and 19), a timeout of 1.6 s for each of these
  transfers (it was 1 s), a stream that goes on with fewer transfers if the computer refuses more, the wait for each
  input transfer before the next pair is queued, a connection that stays open if the stream does not end, and the
  higher quality of service of the threads that talk to it.
- What a real analyzer does when the stream to it runs dry is not known: it may drop frames, pause or delay them.
  Dropping and pausing were both simulated. If it pauses, no frame is missing, but the arrival times look the same, so
  the app still says that part of the recording may be missing.
- If transfers do not come back when the stream is closed, the app reports it, but does nothing to recover the
  connection.
- It is not known what held the app up when the computer was not busy. Load from other programs alone did not cause a
  loss in the tests.
- A hold-up longer than 0.8 s still loses frames. They are then listed as an estimated loss.
- A listening run takes about 0.6 s longer to end, because the queued transfers are played out (as silence).
- Sweeps and the captures of the DAC check use a different path and are not changed (issue #11).

**Not verified on a real analyzer.** This applies to the new points under Known limits. It is also not verified that
`behindMs` stays near 0 in a clean run, or that the losses seen at the bench are gone.

**Checked.** Built and tested on the simulated analyzer and on a modelled device that loses or delays what is read too
late: no analyzer was used and no sound was played. The change was examined three times before release. The first
examination led to these corrections: stopping and failing no longer wait for room in a queue; a loss at the very
start or end of the recording is listed; a transfer that the computer refuses is taken back, and a longer queue that
is refused becomes a shorter one; one event is listed once; a length that is only a bound is called "up to"; and a
peak found at a gap is marked. The second led to these: the shorter queue never holds a pair too many; an unplugged
analyzer is reported as unplugged; the connection is not closed under a stream that is still open; a loss inside the
last transfer is listed; and a transient with a gap in it is marked. The new text in the window, the Guide and the
documents was proofread, together with the other paragraphs of this entry, and 64 sentences were corrected. The whole
check ran on the release: 12,000 tests passed, 5 failed, and all 13 parts of the window's self-test passed. Two of the
five were faults in new text: the explanation of the check "Every block of the listening kept" had six sentences where
a check's explanation has at most three, and the API guide used a phrase that is the retired name of a setting. Both
were corrected. The other three depend on timing and failed on the busy computer. The five files and seven more that
read the corrected words were then run by themselves: 850 tests passed, and one walk through a page ran out of time on
the busy computer and passed when run alone. The whole check was not repeated after that change to three sentences.

## Version 0.66.0, 25 December 2026: after a test sequence, every page has the settings it had before

**What changed.** When the run of a test sequence ends, every setting is as it was when the run started: the settings
of the measurement pages, the DAC page, the Signal path page, the load on the Project page and the analyzer's sample
rate. This is so however the run ends: passed, failed, stopped by you or by a failed step, ended by an error or by the
input limit, or because the analyzer or the playback device was lost. Before, each page held the settings of the last
step that used it.

**The results stay on the pages as measured.** Where a page's settings differ from those of the run it shows, the
settings column says so on each setting, as after a change by hand: "This run 2000 Hz → next run 440 Hz". Run on the
page measures with the page's settings. The list can be long, because each step starts from the app's defaults: every
setting that you had changed from its default can differ from the run's.

**A project whose run was cut off** opens with the settings from before the run. A step's settings are never saved in
the project's file.

**A run made by a sequence shows its settings and offers no way to apply them to the page.** Such a run can differ
from its page in many settings, and undoing only some of them would give a mix that neither the run nor the page used.
So its rows have no Undo, there is no Undo all, and a line at the top of the settings column says why: "This run was
made by a test sequence. Its settings can’t be applied to the page." To repeat the run, run the sequence again or
enter the values that the rows show. The same applies to a run recalculated from a sequence's run and to one imported
from another project. For any other run, Undo on a row and Undo all work as before.

**A step's name in the sequence's results** opens its run as it was measured, and changes nothing on the page. Before,
it also put the run's analysis settings on the page.

**While a sequence runs, settings, limits and saved data are locked.** From the start of a run until the pages have
their settings back, pauses included, a change of a setting or a limit is refused with "A test sequence is running.
Settings can be changed when it has ended." The setting stays as it is. The same applies to a preset, the parts list,
a weighting curve, a calibration, a loudspeaker impedance and a template. Another run can't be started or opened, and
runs can't be deleted, restored or imported. Nothing can be exported: reports, graphs, recordings, sweep tones, DAC
test files, settings or diagnostics. Before, you could make a report of the sequence so far. Each refusal says what
can be done when the sequence has ended. It applies in the window and to programs. A step that waits for you therefore
runs with the values that were checked before the run started: its limits, the preset that it names, the rating of the
load that it asks for, the maximum input level that the DAC check found, and the file that it plays. An export that
has not finished when the run starts is refused too, and an existing file of the same name is left as it was.

**What you can still do during a run:** choose the verdict that a page shows, change how a graph is shown, the name
and the notes of a run, and the project's name, model, serial number, valves, operator and notes. The DUT name can't
be changed, because the hookup was confirmed with it. Before, changing it ended the run. Idle output can be set to
Generator off, but not to Generator on, because the last step's tone would keep playing after the run. Stop, Outputs
off and the answers to the run's prompts work as before.

**A step's load has its own tolerance.** A load that a step connects has the tolerance of the Project page if the page
named that load when the run started, and otherwise the default of 5 %. Before, it had the tolerance of the load used
by the step before.

**A noise limit applies only to its own metric.** The noise limit is for noise level (dBV) or for SNR (dB). If you
change Noise limit metric, runs on the Noise & hum page are Not judged. The Limits card shows the limit with its own
metric, and the reason. Before, a limit of −100 dBV was taken as an SNR of at least −100 dB, which every run passes.
The new rule applies everywhere: to a run on the page, a sequence's step, a regraded or recalculated run, the report
and the CSV. The metric is replaced together with the figure: a preset or template with a limit of −100 dBV replaces
an SNR limit of −100 dB.

**If something fails as a run ends**, the settings from before the run are still put back, the hookup confirmation is
withdrawn, and no tone plays. If the project's file can't be written, the message says so. If the settings can't be
put back, the pages still have the sequence's settings, and a message at the top of the window gives the cause. Until
the settings are back, you can't measure, play a tone, use Listen, connect the analyzer or change a setting. The
project's file has the settings from before the run. "Put the settings back" tries again. Closing the project and
opening it again brings them back too.

**If a sequence for a DAC can't start**, the sample rate stays as it was.

**The tone between runs** after a sequence (Idle output set to Generator on) has the level of the sequence's last run.

**Reset on a noise limit** sets both the default limit and its metric (noise level or SNR).

**384 kHz not available.** If the settings from before the run, or those of a project that you open, ask for 384 kHz
and the connected analyzer does not offer it, the page shows 192 kHz. A sweep's stop frequency that is too high for
192 kHz is lowered, and the log lists the change.

**Undo and Redo** are as they were before the run: the run adds nothing to them, and Undo takes back the last change
you made before it. Before, a run removed every setting it touched from the history. A limit that a step set stays as
the step set it.

**The note "Set by the sequence …"** appears only while the sequence runs.

**What does not change.** Each step runs with the same settings as before, asks for the same things and saves the same
records. The two exceptions are described above: the tolerance of a step's load, and noise limits for the other
metric. The limits stay as the run leaves them: if a step has a limit of its own, that limit is the project's after
the run, and Limits is on. The hookup confirmation works as before: if a run stopped to ask you anything, the
confirmation is withdrawn when it ends. The confirmation is also withdrawn if it does not cover the settings that are
put back. The checks before a run, the Generator level limit and the input-limit stop are as before.

**Why.** The owner chose this in issue #6 on 23 December 2026: after a run, every page is put back as it was before
the run, the results stay shown as measured, and how a run leaves the limits does not change.

**How far readings move.** No reading of a given setting moves. A measurement that you run on a page after a sequence
now uses the settings that the page had before the sequence. Before, it used those of the last step on that page. A
Noise & hum run whose limit is for the other metric is now Not judged; before, it got a Pass or Fail. Verdicts saved
with earlier runs do not change. The uncertainty of a power measured into a load that a step connected can differ,
because that load now has its own tolerance.

**What programs read now.**

- `GET /settings` gives the steps' settings while a sequence runs, as before, and the settings from before the run
  once the job has ended.
- **A script that writes while a sequence runs now gets 409 `busy`**, with nothing changed. It should wait for the run
  to end (`GET /api/v1/jobs/{id}/wait`) and then send the request again. This applies to every request that writes,
  including exports. The exceptions are listed in the API guide under "Settings while a sequence runs". A setting sent
  with the value it already has is refused too.
- `recipeSet` in the state has the settings of the steps while the sequence runs. After the run it has the group
  `limits` at most. An item of `changes` has `recipe` only while the sequence runs.
- `POST /settings/revert` no longer answers 409 `set_by_recipe`. For a run that a sequence's step made, it is refused,
  409 `run_of_sequence`, and so is `POST /runs/{id}/open` with `settings: "run"`. Nothing is changed. The `changes` of
  a measurement have `bySequence`, true, while such a run is on show. A program that wants the run's settings can read
  them in the run's record and send those that it chooses with `PATCH /settings`.
- The state has `settingsNotBack`, `{why, text}` or null. While it is set, runs, `POST /connect` and changes of
  settings are refused, 409 `settings_not_back`. `POST /settings/put-back` tries again.
- After a sequence run the hookup's key is the project's again, as before the run. A key read before the run is valid
  if nothing that the checks name has changed and the project has not been opened again. A key read while a step had
  another load or other wiring on the page is refused, 409 `hookup_changed`.
- `POST /settings/undo` after a run steps through the changes from before the run.
- `Keep playing` (`analyzer.idle`) follows a sequence only if the Level & distortion page has the tone of the last
  step.
- The state has `noiseLimitAs`, `{limit, level}`: what the noise limit was set as. A run saved while the limit is for
  the other metric has `limits.noise` null and `limits.noiseFor` in its settings, and its results have the reason in
  `ungraded`. A step has it in `notJudged`.
- `GET /setup` gives the project's settings while a sequence runs, not a step's.
- A recalculation saved as a run (`keep`) no longer holds a default for a setting that the first run did not save,
  also when it is made from an earlier recalculation. Its `assumed` lists those settings, as before. `ofSequence` is
  true in its record if a sequence's step made the recording, and in that of such a run imported from another project.
- A preset of Noise & hum saved while the noise limit is for the other metric has no limit. A `limit` sent with `PUT
  /presets/{measurement}` is now taken without `settings` too, and is refused if it isn't a valid limit. Before, it
  was left out, and the preset got the limit in force.

**Known limits.**

- A sequence for a DAC switches the analyzer to the DAC's capture rate. If the Analyzer page had another rate, the
  analyzer is now connected again at that rate when the run ends, and the next DAC run switches it once more. If it
  can't be connected again, the error line says so.
- After a run that connected another load, the Project page names the load from before the run, while the step's load
  is still on the device. The hookup confirmation is withdrawn, as before: connect the load that the page shows, then
  confirm.
- The limit that a Noise & hum step sets stays, but the page's Noise limit metric is put back. If the two are for
  different metrics, runs on the page are Not judged until you enter a limit for the page's metric.
- A project saved before 0.59.0 may not say which metric its noise limit was entered for. The limit is then taken as
  one for the metric that the page has when the project is opened, as before.
- The frequency scale (Log or Linear) of a spectrum is locked during a run too, because the saved spectrum is made for
  it.
- A recalculation saved by version 0.65.0 or earlier does not record that the original run was made by a sequence, so
  the app looks at the original run. If that run is no longer in the project or its trash, or if version 0.65.0 or
  earlier imported the recalculation from another project, Undo is offered as for any other run.

**Checked.** Built and tested on the simulated analyzer and simulated DACs only: no analyzer was used and no sound was
played. The change was examined several times before release, and each examination led to corrections that are part of
this entry: every request that writes is refused during a run, not only a change of a setting; a noise limit and its
metric go together everywhere; a run made by a sequence shows its settings and can't be applied to a page; and
settings that can't be put back stop every run until they are. The build was then moved onto 0.65.0. Five of its tests
no longer fitted the hookup confirmation of 0.64.0, whose key ends in the project's mark, and were corrected; no fault
was found in the app. The new text in the window, the Guide and the documents was proofread, together with the other
paragraphs of this entry, and 82 sentences were corrected. The whole check ran on the release: 11,883 tests passed, 5
failed, and all 13 parts of the window's self-test passed. Two of the five depend on timing and failed on the busy
computer. Two were tests whose stand-ins no longer fitted the app: a controller built without a project lacked what
the noise limit's metric is read from, and the build label's test allowed exactly seven digits where git needed eight
for this commit; both tests were corrected. The fifth runs the build label's test. The five files were then run by
themselves (218 passed). The whole check was not repeated after that change to two tests.

## Version 0.65.0, 25 December 2026: fifteen more pages have the layout and wording of Level & distortion

**What changed.** Fifteen more measurement pages now have the layout and wording of Level & distortion. A setting that
is not at its default has a blue row, and the line under its control names the default and offers a reset: "Default 5
ms · Reset". Choices have short names, and the line under the control gives the details of the selected one. Each
setting has an (i) that says what the setting is and what to choose, and the longer explanations are still in the
Guide, under More. Each card has one short sentence that says what it is for, and settings that belong together are in
one card.

A setting that was changed since the run on show is still amber. A setting that is both is amber and has both lines. A
setting that only affects how a result is shown, such as Frequency scale, has no blue row, because Reset card does not
reset it. Warnings and refusals on these pages are in plain English and give their cause.

**Frequency response, Stepped frequency sweep, Stepped level sweep, Maximum output and Impedance.**

- Averages, and Sweep averages on Frequency response, offer "None" instead of "1: none" and "1: no averaging".
  Settling tolerance on the two stepped sweeps has the short choices of the sequence editor.
- The button that deletes a saved path calibration is now called "Remove the calibration".
- With a DAC as the signal source of a Stepped level sweep, the line Levels is now in the Signal source card. Before,
  it had a card of its own.
- The title of the Impedance jig card no longer repeats the resistance that its first row gives. "No jig" is still
  shown in red if no jig is chosen.

**Square & triangle response, Data logging, Switching transients, Signal generator and Wow & flutter.**

- The settings for how a result is shown are in a card called Display on Data logging, Switching transients, Signal
  generator and Wow & flutter.
- Signal generator: the lines under the fields now say what is played. A burst has whole cycles only ("Plays 2 cycles
  in 5"). A warning says so if a square, triangle or sawtooth wave plays nothing because its frequency is too close to
  half the sample rate, or if a second tone above half the sample rate folds back to a lower frequency. What is played
  has not changed.
- Signal generator: if you choose another file, the line that shows the change names both files without their paths.
  Two files of the same name are shown with the folders that differ ("A/tone.wav → B/tone.wav").
- Signal generator: the app refuses the default Burst period while Burst length is as long or longer. The line then
  names the default without a Reset link, and Reset card resets both.
- Data logging: the time of one block is now shown under Logging interval instead of in the name of the choice Every
  block.
- Switching transients: Analyzer input connections is now in the Acquisition card, beside the input range.
- Wow & flutter: the input range is now in a card called Analyzer input, which also says how the inputs are connected.

**Noise & hum, IMD, Crosstalk sweep, CMRR and Output & input impedance.**

- If a default does not fit the other end of a pair, such as Start and Stop frequency, the line has no Reset and says
  what to change first: "Default 7000 Hz · Change Lower tone frequency first". Reset card resets both ends. The
  default Second load of 4 Ω has no Reset while the first load is also 4 Ω, because a run needs two different loads.
  Reset card then leaves Second load as it is.
- Noise & hum: with the averaging type Cross-correlation, the time for a result has a line of its own under Averages.
- IMD: FFT size, Maximum IMD order and IMD reference have shorter choices, such as "64k", "Standard: 13th" and "Both
  tones, RMS". The line under each control gives the rest: the block length, the bin width and the window; how far
  from the high tone the sidebands are counted; and the formula of the reference.
- IMD: if Maximum IMD order is set to SMPTE RP 120 and you then choose another IMD type, a warning says which orders
  are counted.
- Crosstalk sweep: with a DAC as the source, Undriven DUT input is now a row of the Sweep card. Before, it was in a
  card of its own, hidden among the settings that a DAC run does not use. It says that this channel always carries
  dither, even if Dither is Off.
- CMRR: the three lines that say how to wire each pass are shorter. The Guide and the dialog that opens during the run
  give the details, as before.

**Corrected on the way.**

- Reset stored a default that belonged to other settings. On Stepped level sweep with the level set at the DUT output,
  it filled the level list with levels in dBV, which are not valid for a list in volts or watts. On Stepped frequency
  sweep from an external source with Resample to FFT bin Off, it selected the window for Resample to FFT bin On. It
  now selects Kaiser 14.
- The default of a level against the generator reference was shown with too few digits: "10.0" for 10.04 dBrG. It now
  has as many digits as it needs.
- On Signal generator and Data logging, a WAV file, noise and Off (listen only) have no frequency setting. A frequency
  that was too high for a tone could therefore stay set without being shown, and the app then refused to reset
  Waveform, Generator signal or the card. The reset now includes the frequency, and the line says so: "Default Sine at
  1000 Hz · Reset". The sequence editor does the same.
- Signal generator: the times of a burst were calculated from the cycles entered and not from the whole cycles that
  play. For a second tone above half the sample rate, the line under the field gave a frequency that cannot play.
- Data logging: the time of one block in the line "This run …" was calculated from the present FFT size, not from that
  of the run. The Guide also said that each logged sample is taken from one block. That is true only with Trigger mode
  Manual. In a timed log, every block is analysed, and a logged sample combines the blocks of its interval.
- Square & triangle response: the texts gave 2.83 V peak to peak as the highest level that can be entered, which the
  app refuses. The highest is 2.828 V.
- IMD: the Guide now says that a level set at the DUT output sets one generator level for both channels, from the
  channel with more gain. If a level sweep would have more than 400 steps, or its load is missing, the page says so.
  Before, it said only "Check the levels."
- Several other explanations did not match what the program does, among them those of Start generator level on Maximum
  output, Reference frequency, Noise-floor trace, and Start and Stop frequency of a log sweep.

**Why.** The layout and wording rules of 22 December 2026 now apply to fifteen more pages.

**How far readings move.** No reading changes. What a run plays and measures, the default values, the limits, what the
app refuses and the hookup confirmation are the same.

**What programs read now.** `POST /api/v1/settings/defaults` resets `tvl.list` and `tvf.win` to the defaults that
match the settings that they depend on (`defaultWhen` in `GET /api/v1/schema`). Before, it always used the `default`
of the schema. The default is found and stored in one step, so no change by another program can come between the two.
No key, value or route is new, and the names of the choices in the window are not the values that a program sends.

**Known limits.**

- On the sweep pages, if the default of a start or stop value lies beyond the other end of the range, the line still
  offers Reset. The app then refuses it and gives the cause. For example, Start generator level on Maximum output
  cannot be reset to −30 dBV while Stop generator level is −40 dBV. Reset card resets both.
- In a DAC project, Signal source on Wow & flutter has a single choice, External source.
- A few texts under the controls still take two or three lines, because they explain in full what a run does
  automatically or why a choice is not available.

**Checked.** Built and tested on the simulated analyzer and simulated DACs only: no analyzer was used and no sound was
played. The pages were built in three groups. Each group was examined before release, and what was found was
corrected: most of it is listed above under "Corrected on the way". The new text in the window, the Guide and the
documents was proofread, together with the other paragraphs of this entry, and 124 sentences were corrected. The build
was then moved onto 0.64.0 without a conflict. The whole check ran on the release: 11,685 tests passed, 2 failed, and
all 13 parts of the window's self-test passed. The two were one test in two projects. It did not allow the list of
changed settings to write "64k points" where a control names the size alone, as IMD's now does. The test was corrected
and its file run again (4 passed). The whole check was not repeated after that change to a test.

## Version 0.64.0, 25 December 2026: a hookup confirmation is for one project; the sheet describes the steps that run

**What changed.** Two changes to the hookup confirmation that the owner decided on 23 December 2026 (issue #6,
questions 4 and 5), and what followed from them. No sentence that you tick has changed.

**A hookup confirmation counts only for the project in which the checks were read, and only while that project stays
open.** Before, the confirmation was tied to the wiring and the checks but not to the project. A script could read the
checks in one project, open another with the same wiring but different levels, and confirm the second project with the
key from the first. The key from `GET /hookup` now ends in a random mark. A new mark is made each time a project is
opened or closed. It says nothing about the project and is never saved. A key read in another project, or before the
project was closed or opened again, is refused (`409 hookup_changed`). The message gives the reason, and nothing is
recorded. The analyzer characterisation's own sheet is tied to the open project in the same way. In the window,
opening, making, copying or closing a project already ended the confirmation. When a confirmation is refused, the
window now shows the app's reason. If a project is deleted and made again in the same place, a sheet that was open for
the first one now closes.

**Before a sequence, the hookup sheet describes only the steps that will run.** Before, it described every step,
including those that were turned off. If step 1 set Signal source to Audio device or File playback and was turned off,
the sheet said that the DAC played the later steps and the analyzer's outputs played nothing. In fact those steps
played from the analyzer's outputs. The description now comes from the same check that the run makes before anything
plays. It says:

- what plays each step, and in which round if that differs;
- the highest level at the outputs;
- which steps raise the level gradually;
- each stop for a load or a change of wiring, in order.

If a step names a preset, the preset's settings are included. The checks to tick, and what the confirmation requires,
are unchanged.

**A sequence can be confirmed only when its description is on the sheet.** Confirm and run is disabled until the app
has worked out what the sequence plays. If the app can't, the sheet says why and offers Retry. If anything that
affects the run changes after the description was shown, the run is refused and the sheet opens again. This covers the
steps' settings and instructions, the length of a rest, a limit that stops the run, and the analyzer's sample rate. If
the text under Before it starts changes while the sheet is open, the sheet shows the new text and you must tick Done
again. If the run leaves out a step, its switch is not shown, and changing that switch does not count as a change.

**Confirm and run waits for a settings change that is still on its way.** Before, on every hookup sheet, if that
change failed, the hookup was still confirmed and the run still started. Now nothing is confirmed or started. The
message gives the reason, and a sequence's sheet also shows it and offers Retry. The same happens if the app does not
answer the change within 30 seconds. After that, Confirm and run works again, as does closing the project. If the app
does not answer the request for the description within 30 seconds, the sheet says so and offers Retry. Stop, pressed
while Confirm and run is waiting or while Run is still reading the hookup, starts nothing.

**The sheet says when the sequence can't run to the end with this hookup.** Before, if a step played from the
analyzer's outputs in a project set up for a DAC, or the other way round, you found out only when the run was refused
or stopped at that step. The same happened in a project set up for a DAC when a Noise & hum step had Signal source set
to Generator and the run then stopped for the splitter, an instruction, a load or the wiring, or came to a later step
that plays through the DAC. The sheet now names the step and says what to do, and Confirm and run is disabled. It does
the same if the run would certainly be refused for another reason, such as a level that needs a load when none is
entered on the Project page.

**How far readings move.** No reading changes.

**What programs read now.**

- `GET /hookup`: `key` ends in `|project <mark>`, or in `|no project <mark>` if no project is open. The key in the
  project's log has no mark.
- After a script opens, reopens, makes, copies or imports a project, it must read `GET /hookup` again and have the
  checks confirmed again, even if the wiring is the same. The same goes for `GET /analyzer/characterisation`. A key
  saved from an earlier version is refused.
- `GET /hookup?recipe=<id>` (with `levels` as JSON, `every` and `only`, as `POST /recipes/{id}/run` takes them) adds
  `recipe`. It says what each step that will run plays and how loud, and what the run stops for. It also has `before`
  (the text of Before it starts), `blocked` (why the run can't finish) and `plan`. If you send `plan` with the run and
  the sequence has changed since that description was read, the run is refused (`409 plan_changed`). Without `plan`,
  the run works as before. In the Python client, `hookup(recipe=…, levels=…, every=…, only=…)` reads it and
  `run_recipe(…, plan=…)` sends it. On the command line, use `python -m app.client hookup --recipe ID`.
- `GET /recipes/{id}` also takes `levels` as JSON, as well as `pick.<level>`. In JSON, a choice named "1" and a value
  of 1 are different.

**Known limits.**

- The sheet does not say whether the DAC has been checked. If it has not, the run is still refused, and the message
  names the DAC page.
- If the hookup is already confirmed, the sheet shows only Before it starts, if the sequence has such a text, and no
  description. If that text changes while it is shown, the sheet does not update. A sequence that can't run through
  with this hookup is then refused, or stops at the step, as before.
- If a run stops because a step changed Signal source, the project keeps that step's Signal source, as before.

**Checked.** Built and tested on the simulated analyzer and simulated DACs only: no analyzer was used and no sound was
played. The sentences that you tick were compared word for word with those of 0.60.0 before and after every change,
and are the same. The change was examined three times before release. The first examination led to these corrections:
the project's mark in the key is made at random each time a project is opened, so that two projects can never have the
same one; the analyzer characterisation's own sheet is tied to the open project too; the mark is not written to the
project's file; Confirm and run waits for the description of exactly the run that is sent; what the sheet says of
rounds, rests, levels, loads and presets comes from the run's own check; and the sheet says when a sequence can't run
to the end with this hookup. The second led to these: the run is also refused if a step's instruction, the length of a
rest or the analyzer's sample rate changed after the description was shown; a run of some steps again is not refused
because of a switch of a step that it leaves out; and the loads are listed in the order in which the run asks for
them. The third, after the build was moved onto 0.60.0, led to these: Confirm and run waits for a settings change that
is still on its way, and confirms nothing if that change failed; Stop pressed meanwhile starts nothing; and the sheet
names the step that ends the confirmation part-way. The build was then moved onto 0.63.0, whose sentence for a player
that converts the test files is unchanged, and the tests of the hookup confirmation and of that sentence were run
again (435 passed). The new text in the window, the Guide and the documents was proofread, together with the other
paragraphs of this entry, and 100 sentences were corrected. The whole check ran on the release on a busy computer:
11,594 tests passed, 1 failed, and all 13 parts of the window's self-test passed; 4 tests had not run when the check's
two-hour limit ended it. The test that failed expected the key to end without the project's mark, and was corrected.
Its file and the file with the 4 unfinished tests were then run by themselves (66 passed). The whole check was not
repeated after that change to a test.

## Version 0.63.0, 25 December 2026: a recording of the inputs in one piece

**What changed.** A script can now record both inputs in one piece while the analyzer only listens. It sends `POST
/api/v1/capture` with the number of seconds (0.5 to 600) and, optionally, the input range. Every frame that the
analyzer delivers is written to a WAV file in the project's recordings folder: two channels, 32-bit float, 1.0 = 1 V
at the device, at the analyzer's sample rate. From the command line it is `python -m app.client capture 30 --range 6
--wait`. The answer and the state give the file, how much has been written, the computer's clock time of the first
frame (`startedAt`) and the places where frames are missing or may be missing (`lost`). The window shows "Recording
the inputs" with the seconds recorded so far and a Stop button. At the end it shows the file's location.

**Losses that the app can count.** If a transfer from the analyzer comes back short, or the disk falls too far behind,
the app knows how many frames are missing. The file has zeros of the same length in their place, so the time after
them is still right.

**Losses that counting transfers does not find.** On a real analyzer, a user found 9216 frames (48 ms at 192 kHz)
missing at one place in a recording. That is four and a half transfers, so counting transfers does not show it. The
recorder notes when each transfer arrives. If every transfer after a certain point arrives late by the same amount,
and the delay lasts, the app reports a possible loss of that length. It lists it in `lost` with `"cause": "stream"`,
`"estimated": true`, `withinFrames` (the uncertainty of the length in frames) and `placeWithinFrames` (the uncertainty
of the place). The arrival times cannot show whether frames were lost or the computer has been noticing the transfers
late since then. The audio is therefore saved as it arrived. A script that wants zeros for estimated losses too sends
`fill` `true` (`--fill` on the command line).

**Why.** The recorder of continuous mode (`POST /live/record`) writes only the blocks that continuous mode analyses.
With long blocks and many updates, most blocks are not analysed. The file then consists of blocks from different
times, and nothing marks where they are joined. A recording of 8 s could take 49 s. A user who played a test stream
through a DAC from another player could not analyse it from such a file (issue #9).

**The recorder of continuous mode** still writes the same blocks, but its answer now has `pieces`, the number of
separate stretches in the file (1 means one piece). A recording now has a time limit: twice the time requested, plus
10 s, plus the time that the first block can take. If it is not complete by then, it ends, what was recorded is saved,
and `why` gives the cause. Before, a recording could go on for minutes. If continuous mode fails or the disk is full,
the file is now closed at once with its true length. Before, it stayed open until continuous mode was stopped. Two
recordings started in the same second now have two files. Before, the second one replaced the first.

**How far readings move.** None moves. No measurement plays or measures anything differently.

**What programs read now.** New: `POST /api/v1/capture` and `POST /api/v1/capture/stop`; `capture` in `GET
/api/v1/state`; jobs of `kind` `"capture"`; `pieces` and `why` in `live.recording` and in the answers of
`/live/record` and `/live/record/stop`. `capture` has `path`, `seconds`, `of`, `done`, `closing`, `why`, `warning`,
`lost` (`frame`, `frames`, `cause`, `estimated`, `filled`, `withinFrames`, `placeWithinFrames`), `lostBefore`,
`startedAt`, `frames`, `rate`, `inputRange` and `job`. `/capture/stop` answers with the existing error code
`not_recording` if nothing is recording. New in the client: `capture()` and `capture_stop()`.

**Known limits.**

- Tested on the simulated analyzer only. The stream is opened and run in the same way as in continuous mode when it
  only listens.
- Finding a loss from the arrival times, and estimating its length, have not been verified on a real analyzer. What
  the analyzer does when the stream to it runs dry (pause, drop frames or delay them) is not known. This has to be
  tested at the bench with a steady tone.
- An estimated loss may be only a delay in the computer, with nothing lost. The arrival times are the same in both
  cases.
- The place of an estimated loss is known to one transfer (2048 frames) at best.
- Losses shorter than about 1 ms are not found. Frames that the analyzer drops while the later transfers still arrive
  on time cannot be seen either, because it has no counter that the app can read.
- The app assumes that the transfer after a short one begins where a complete one would have ended. This has not been
  verified on a real analyzer.
- `startedAt` can be late by the delays of the converter, USB and the computer. These delays have not been measured.
- If an input exceeds 40 V peak at any time during the recording, the recording ends and the hookup is withdrawn, as
  in a run. Continuous mode that only listens still does not check this limit.
- If the input range cannot be put back or the stream cannot be stopped, the app treats the analyzer as not connected
  until it is connected again.
- The tone that plays between runs stops for the recording. As after a Noise & hum run, it does not start again
  afterwards.

**Checked.** Built and tested on the simulated analyzer only: no analyzer was used and no sound was played. The
simulated stream was made to lose frames between transfers, to deliver a transfer short, to arrive late for a while
and then catch up, to stay late by a steady amount, and to arrive in a backlog at the start; the disk was made to fill
and to fall behind. A loss of 9216 frames at 192 kHz, as the user found, is reported at the right transfer with its
length. The change was examined before release, and that led to these corrections: an estimated loss is reported and
the audio is left as it arrived, unless zeros are asked for; the place of a loss has its own uncertainty; a stretch
whose timing does not settle is reported as such within 10 s, so that nothing is held without limit; a short transfer
before the first frame is counted where it belongs; and a file that already exists is never overwritten or removed.
The tests of the recorder were then set against 36 deliberate faults in the code, and one test was tightened as a
result. Every sentence that the change adds or alters was proofread. The whole check ran on the release: 11,489 tests
passed and 4 failed, and all 13 parts of the window's self-test passed. One of the four was a test of an earlier fix
whose stand-in for a run lacked a field that closing the app now reads; the stand-in was given the field. The other
three depend on timing and failed while the computer was busy. The four test files were then run again by themselves
(76 passed). The whole check was not repeated after this change to one test.

## Version 0.62.0, 24 December 2026: a converting player can be stated, and the DAC check judges what it still can

**What changed.** A player that converts the test files before the DAC can now be stated, and the DAC check then
judges what it still can.

- **Player conversion**, a new setting on DAC: device and path, under Playback mode, shown when you play the test
  files yourself (File playback, Manual). None is the default. Choose Resampled or converted for a player that changes
  every file before the DAC: one that oversamples, converts the sample rate, or turns PCM into DSD. Many network
  players do this whatever their settings. Until now, the DAC check failed with such a player, and every later DAC
  measurement was refused.
- With Resampled or converted, the DAC check no longer fails a player for what it is meant to do. The sample rate is
  reported ("The player resamples the files, as set under Player conversion: …") and not judged. The word-length
  checks (bit toggle, sub-LSB tone, word-length reduction) and the DoP check report the levels, lines and noise they
  measured, and draw no conclusion about what the DAC received. Stream continuity is still judged: frames lost or
  played twice, a gap or a drop in level fail the check. A disturbed block is marked inconclusive only if the player
  itself can explain it. This is so in two cases: the other lines and the noise in that record can cause a shift in
  level and timing of that size, or the block is the record's first or last and is off by less than one frame and only
  slightly in level, because the player's filter is still settling there. The check states how large a shift those
  lines and the noise can cause.
- The hookup sheet has its own sentence for such a player, so you confirm the hookup again after you change the
  setting. You also run the DAC check again: a check made with one choice is not valid for the other, and the message
  that refuses the run gives this reason.
- In a test sequence, Player conversion is the project's: a step cannot set it, because one player on the bench feeds
  every step. The sequence editor shows it under From project, in a DAC check step too, when you play the files
  yourself and Player conversion is not None.
- Every run with this setting shows this line above its cards: "Measured through a converting player: the readings are
  of the player and the DAC together." The line and the setting are also in the run's record, the report and the CSV,
  including those of sweeps. Every reading named after a clause of AES17 lists the conversion as a departure.
- The response and the 3 dB point of a DSD filter are withheld with a converting player. They are worked out from the
  noise in the DSD files, but the noise that reaches the filter then comes from the player.
- With Player conversion set to None, a rate check that finds no image no longer calls another line "the image". It
  states that no image was detected, gives the level of the strongest other line, and states that this line is not at
  the image frequency of any PCM sample rate. If a line may be an image, the check gives its frequency. If neither the
  rate-check tone nor the reference came through (a muted DAC, or files played at the wrong speed), the check states
  that first.
- A block that the block check flags for its level is now described as "a block that differs from its neighbours",
  instead of "frames lost or zeroed" or "a slip or a gap".

**Why.** A user at the bench measures a network player that converts every file to DSD before the DAC (issue #7). Such
a player removes the image of the rate-check tone on purpose, and its modulator adds tones of its own to the weakest
records, so the DAC check failed and every DAC measurement was refused, with nothing the user could put right.

**How far readings move.** No reading changes. With Player conversion set to None, every check gives the same result
as before, and only the wording described above is new. With Resampled or converted, the figures are also the same,
except that the DSD filter's are withheld, and the checks named above are reported instead of judged. With Resampled
or converted, a low-level reading from a record with a flagged block that the player can explain is now given with a
note. Before, it was withheld if the block's timing was off, because the block was taken for a slip.

**What programs read now.**

- `dac.conversion`: `None` or `Resampled or converted`. The hookup's key has `|converts` after the player when it
  applies.
- `dac.conversion` is in `steps.notInSteps` of `GET /api/v1/schema`: a sequence that sets it in a step is refused (400
  `bad_recipe`).
- The checks that are reported but not judged have the word `not shown` and the `reason` `player-converts`, and
  `figures.converting` is true.
- `continuity`: `reasons` can contain `player-tones`; `figures.playerTones` lists those records.
- `figures.parts`: each record tested has `blockMoves` (the limits in dB and seconds, the levels of the tone, of the
  lines beside it and of the strongest other line, and the noise).
- `record.broken` and `record.glitches`: each has `flags`, with `kind`, `block`, `levelDb` and `stepS`, with either
  setting.
- New values of `reason`: `dsd-hiss` (a DSD tone failed), `image-filtered` (the rate check saw no image) and
  `nothing-through`.
- The CSV of every run with `dac.conversion` set to `Resampled or converted` has the lines `Player conversion` and
  `measured through`.
- A run's record has `playback.conversion` when it is set, and its presentation has a `pageNote`.

**Known limits.**

- The program does not detect that a player converts the files. A failed rate check suggests the setting, and you
  choose it.
- With a converting player, the word length and the sample rate that the DAC receives are not known.
- If the player adds strong lines close to the test tone, the check cannot tell a real disturbance of the same size or
  smaller from their effect. The same applies to a disturbance of less than one frame at the very start or end of a
  record.
- An idle tone that comes and goes within a record can still fail Stream continuity. Only the block check allows for
  the player's own tones; the check that compares each period with the next, and the check of the samples themselves,
  do not.
- If the player never played a file and the file is left out of the run, the DAC check is still valid, as in 0.61.0.
- Two DACs measured with Manual playback in one project share one DAC check, as in 0.61.0.
- A step can set Playback mode to Manual in a project that has Automatic. That step then uses the Player conversion
  that the project last saved, and shows it under From project. To change it, set Playback mode to Manual on the DAC
  page first.

**Checked.** Built and tested on the simulated analyzer and a simulated converting player only: no analyzer was used
and no sound was played. The hookup sheet's other sentences were compared with those of 0.61.0 in 1,152 combinations
of source, player, volume and device, and are the same. The change was examined before release, and that led to these
corrections: a flagged block reads inconclusive only where the record's own lines and noise can explain its level
change and time step, or in a record's first or last block with a step below one frame, so that a real slip, a repeat
or a gap still fails at any level; a check that is not judged gives what was read and no diagnosis of the DAC's input;
every reading named after a clause states the conversion as a departure; the rate check says that neither tone came
through before anything else; and a sweep's CSV names the conversion. The rule for a flagged block was then set
against a user's own seven flags from a real DAC, which all read inconclusive on the simulated player, while a slip of
100 frames, a repeat, a drop of 6 dB and a slip of one frame in a clear record still fail. With Player conversion at
None, no check gave another result in any test. Every sentence that the change adds or alters was then proofread, and
where other code recognises a sentence by its words, a test holds both the words of 0.61.0 and the new ones. The whole
check ran before the last correction: 11,370 tests passed and 6 failed, all for one reason (Player conversion was
missing from the lists of what a sequence step may set), and all 13 parts of the window's self-test passed. The
correction makes Player conversion the project's alone in a sequence. After it, the six tests, every test file that
names these lists or the setting, and the tests of the window's words were run again (1,174 passed), then the quick
suite (119 passed) and the self-test's parts for sequences, the window and the DAC (all passed). The whole check was
not repeated after this correction.

## Version 0.61.0, 24 December 2026: the characterisation measures the noise common to the analyzer's two inputs

**What changed.** The analyzer's characterisation now also measures the correlated input noise: the noise that is
common to both inputs. It is on the Analyzer characterisation card, with a line for each sample rate. For each input
range, Characterisation results shows the figure in percent and in dB below the inputs' noise, its level in dBV, and
the mains lines separately.

**Why.** Cross-correlation averaging on Noise & hum removes only the noise that is not correlated between the inputs.
Noise correlated in the same polarity stays in the figure. Noise correlated in opposite polarity is subtracted, so the
figure can be lower than the device's true noise. How much of a QA403's input noise is correlated, and in which
polarity, had never been measured. The owner chose this as the first step on 23 December 2026 (issue #6, question 8):
the figure from a real analyzer decides whether cross-correlation is built for DAC measurements.

**How it is measured.** It uses the recordings that the characterisation already makes with the inputs shorted. Each
recording holds both inputs, sampled at the same time. The cross-spectrum from 20 Hz to 20 kHz is averaged over seven
blocks of 0.34 s that overlap by half. The figure is a correlation coefficient: the power that remains after the
averaging, divided by the geometric mean of the two inputs' noise powers.

- A measured figure is given with its uncertainty and its sign, for example "−4.1 ± 0.6 %". "+" means the same
  polarity, and "−" means opposite polarity. A figure counts as measured only if it is at least five standard
  deviations from zero, and further where the uncertainty itself rests on little data.
- A figure too small to measure is given as a bound, for example "< 1.8 %". The bound holds for either polarity.
- In at least 99 of 100 simulated recordings, the true value was below the bound, or within about three standard
  deviations of a measured figure.
- One standard deviation is typically 0.5 % at 48, 96 and 192 kHz on the simulated analyzer (0.6 % A-weighted, 0.7 %
  CCIR-RMS). It can be up to about twice as large if the noise varied more during the recording, for example because
  both inputs picked up a burst. In white noise, a correlation of 3 % is measured in about three out of four
  recordings, and one of 5 % in 96 out of 100. The other recordings give a bound.
- Lines are not noise, and those that stand above the noise are excluded. The mains frequency is found in the
  recording, and only its multiples that stand out are excluded and given separately. If another line carries a large
  part of what the inputs have in common, the card names it.
- Noise that is on both inputs a quarter cycle (90°) apart is not in the figure, because cross-correlation averages it
  out. The card shows it separately, as "In quadrature".
- An input range has no figure, and the card gives the cause, if an input overloaded, part of the recording is
  missing, mains hum or another line is more than 15 dB above the noise on either input, noise or drift below 20 Hz
  was too strong to exclude, the DC offset jumped, or the noise changed during the recording.

**How far readings move.** None moves. The characterisation makes the same recordings and takes the same time. Its
other figures, its limits, whether it is current or out of date, and every DAC result judged against it are the same.
The cross-correlated figures on Noise & hum are not corrected for the correlated noise.

**What programs read now.** Each record that `GET /api/v1/analyzer/characterisation` returns has
`figures.sharedNoise`, by range and rate, with the signed estimate and its interval whether or not the window shows a
bound. The answer has a new field, `sharedNoise`, with the card's line and its notes for each wiring and rate. Each
readout has a `sharedNoise` field too. A characterisation saved by an earlier version has no such figures. The window
then says "Not measured: this characterisation was made with a version before 0.61.0. Characterise again." Such a
record is still valid.

**Known limits.**

- It has been tested on the simulated analyzer only. The first figures for a real QA403 come from the next
  characterisation of one.
- It covers only the noise that is there with the inputs shorted. A connected source can add correlated noise that is
  not in the figure: the inputs' own current noise through the source's impedance, and hum picked up by the cables.
- Correlated noise of opposite polarity at different frequencies cancels in the figure. The saved spectrum, by third
  octaves, shows where it is.
- Noise that is on both inputs for most of the recording, but not all of it, can still be shown as measured. The
  figure is then the average over the recording.
- Correlated noise within a few hertz of a line is excluded with the line. The card names the line and gives its level
  if it carries a large part of what the inputs have in common.
- A line that is too weak to stand out still counts as noise. In white noise, that is a line at 1 kHz with less than
  about 0.1 % of the noise power.

**Checked.** Built and tested on the simulated analyzer only: no analyzer was used and no sound was played. The change
was examined three times before release. The first examination led to these corrections: the uncertainty is the larger
of two estimates and allows for few degrees of freedom, so that uncorrelated noise does not read as measured; an
offset that is still settling, mains lines off their nominal frequency, hum on one input alone and lines that are not
from the mains no longer read as correlated noise; noise a quarter cycle apart is shown separately; and the figure is
called by its usual name, correlated input noise, and shown as a signed figure. The second led to these: the degrees
of freedom are worked out for the figure that is tested; a burst common to both inputs raises the uncertainty; a step
of the DC offset is refused; and the confidence that the help states is the one that 37,799 simulated recordings bear
out. The new text in the window, the Guide and the documents was proofread last, together with the other paragraphs of
this entry, and 63 sentences were corrected. Every older figure of the characterisation was compared with 0.59.0's and
is equal to it. The whole check ran on the release: 11,315 tests passed and one failed, and all 13 parts of the
window’s self-test passed. The one that failed is a test of timing on the sweep pages that is known to fail now and
then when the computer is busy; its file was run again alone and all 11 of its tests passed.

## Version 0.60.0, 24 December 2026: the sequence editor in two columns; a mark on each setting not at its default

**What changed.** The sequence editor has a new arrangement:

- **Its header** has the title and a tag: Draft if the sequence has never been saved, Unsaved if it has changes that
  are not saved. The file path is gone. A saved sequence has the link Reveal in Finder instead.
- **The step's header is one row**: which step it is, its measurement, its name, the arrows that move it, Duplicate
  and Remove.
- **Before the step runs is one line** while nothing is set there. It opens by itself when something is set there or
  an entry is wrong. Each field has a short description, and its (i) gives the details.
- **Pass or fail is a note beside Measurement settings** while the step has no limit of its own. The note says whether
  the project's limit applies, Limits is off in the project, or the step is never graded. It shows the value of the
  project's limit only if the run is certain to use it. A step's own limit also applies to later steps of the same
  measurement that have no limit of their own. Add a limit opens a bar with Limit check, Limit and On failure, and
  changes nothing until you use it.
- **The cards stand in two columns**: what is played and its format at the left; the acquisition, the analysis and
  most other cards at the right. For some measurements, one to three other cards, such as Analyzer input, are also at
  the left, to make the columns more equal in height. There are no gaps between the cards, and no card changes column
  while the editor is open. Labels are at the left of their controls, except where a control needs the full width of
  the card.
- **What comes from the project** is shown in two ways. A setting that a step can't change is a line in the card From
  project. A setting that a step may change is a pulldown whose first entry is the project's value, such as Project ·
  48 kHz. Once the step has its own value, the line under the control says Set in this step, and Use project removes
  that value. If an earlier step of the sequence sets the value, the entry names that step.
- **Show descriptions** is at the head of the step's settings too.
- **A step that runs with a DAC shows one Generator level**, the one in dBFS. The one in dBV is for the analyzer's
  outputs, which play nothing in such a step. If the step states it, no reset removes it, and the card From project
  says so.
- **A step that can run either way shows the settings for both.** A step without its own Signal source uses the one
  that another step sets. If that step is turned off, the source can be different, so the step may run through the DAC
  or through the analyzer's outputs. A line at the top of the step says so, and each card says when it is used.
- **A level set relative to a measured level shows a figure only if the run is certain to play it.** A sequence file
  can set a DAC's level as 20 dB under its maximum input level. The editor showed this as −20 dBFS, and Make it a
  plain value saved −20 dBFS, even when the maximum was −6 dBFS and the run played −26 dBFS. It now shows −26 dBFS if
  the project's last DAC check found that maximum. If an earlier step measures that maximum, the field shows a dash
  and the reason, and Make it a plain value lets you enter a figure. The same applies to an output level that depends
  on a gain measured by a step.
- **The project's values follow the project** while the editor is open.

**A setting that is not at its default has a blue row**, with the line "Default 1.4 s · Reset" under the control. The
line shows the value that Reset restores, even if that value depends on another setting. For a frequency sweep from an
outside source with Resample to FFT bin Off, the default window is Kaiser 14. For a level sweep with Custom list at
the device's output, the default list is in volts or watts. The sequence editor has this in every step, instead of the
tag Not the default and the ×. Level & distortion has it too, for the settings that Reset card resets. The other pages
will get it when they are rearranged.

**A setting changed since the run shown is amber**, on every page. Before, it was amber if it needed a new run and
blue if it was already applied. Its tag, its line and its Undo have not changed. A setting that is also not at its
default has an amber row with both lines.

**The resets have one family of names**: Reset for one setting, Reset card (Defaults before), Reset step (Back to
defaults before) and Reset all. Reset step also resets the DAC's settings that the step shows. Modified settings also
lists every setting that a step sets instead of using the project's value, with the project's value beside it. For a
step's own limit it shows what Reset all restores: the project's limit. In the Guide, the topic on Undo is now titled
Undo, Redo and Reset.

**New names in the sequence editor:** Instruction, Instruction drawing, Instruction shown, Result of the step before,
Manual reading, Position in a run at all levels, On failure, Level location, Level entries, Add level choices, Preview
entry, "Your own" entry and Default sequence level.

**Smaller things on other pages.** Changes to the settings now reach the app one at a time, in the order you make
them. Before, if you clicked Reset and entered a new value at once, the Reset could be applied last and overwrite the
new value. A run, a saved preset, an export, and a new, opened or closed project wait for the changes made before
them. If one of those changes fails, or if the app does not answer it within 30 s, the request that waits is not sent.
A message gives the reason, for example "The run was not started because an earlier settings change failed." Stop also
cancels a run that is still waiting. Reset all resets only the settings that were listed at the first click. The line
that says why a choice is greyed out is now a warning only if that choice is the one in use. For example, under
Averages on Noise & hum, Level & distortion and Signal generator, it is a warning if the averages selected are too
many for one run at the FFT size selected. A warning appears if the DAC does not list the PCM rate that carries the
selected DSD rate. The chips Attenuator out and Range automatic are gone from Analyzer input; Attenuator in stays. A
project with one run says 1 run under its title. Buttons side by side now have different widths if equal widths would
break a name over three lines.

**What does not change.** What a sequence holds, what is saved in its file, what a step runs with and what it
measures, with two exceptions. Reset step also resets the DAC's settings that the step shows. In 0.59.0 it did not. If
a level sweep step has Sweep levels set to Custom and its level set at the device's output, but states no list, it
runs from 0.01 to 1 V or from 0.01 to 10 W. In 0.59.0, the default list was in dBV and the run was refused. Any other
edit gives the same file as in 0.59.0. The hookup confirmation and every limit are the same. Every warning and refusal
of 0.59.0 has the same words, except the ones named above.

**Why.** The owner asked on 22 December 2026 for an editor without gaps between its cards and without long texts, in
which one look always has one meaning. The rules are in `docs/ui-rules.md`. The other pages follow this one.

**How far readings move.** No reading changes.

**What programs read now.** `GET /api/v1/schema` has `defaultWhen`, the defaults that depend on another setting. In
the answer of `POST /api/v1/recipes/check`, each step has `projectLimit`, and its `setup` has `may` (whether the step
may play the generator, and whether it may play through a DAC). `preview` is `null`, with the reason in `why`, if the
run may play a different level. `default` and `aside` under `changes.fromDefaults` give the value that the step has
without its own: `"PCM sample rate: 48 kHz (Project: 96 kHz)"`, `"Limit: −80 dB (Default: project limit)"`. A setting
that a step may take from the project is listed there whatever its value, and so is a limit of the step's own. In the
answer of `POST /api/v1/recipes/check`, the words of a changed field (`main`, `aside` and `text` under
`changes.fromOriginal`) use the new names: "Instruction shown: Only right after the step before", "On failure: Stop
the sequence", "Level location, “X”: Device input". The keys and the values are the same. `help.json` has twelve new
topics whose names start with `step_`, and `terms.json` has new `rows` and one new entry under `cards`.

**Known limits.** A step that runs with a DAC still shows the measurement's other settings that such a run does not
use, such as Generator frequency. The two columns of cards are seldom the same height, because each card always stays
on the same side. Settling tolerance has short choices in the editor (Within 0.1 dB) and still has the long ones on
the sweep pages. On Level & distortion, a setting that only affects how a result is shown, such as Frequency scale,
has no mark, because Reset card does not reset it.

**Checked.** Built and tested on the simulated analyzer and simulated DACs only: no analyzer was used and no sound was
played. The change was examined three times before release. The first examination led to these corrections: the editor
hides no level that a run may play; Reset step and Modified settings cover exactly what is saved and what runs; and
the sequence check says which of the project's limits grades a step. The second led to these: a step that can run
through the DAC or from the analyzer's outputs shows the settings for both; a level set relative to a measured level
shows no figure that the run may not play; Reset all resets only what its first click listed; and changes to the
settings reach the app in the order they were made. The third, on that last correction, led to these: Stop cancels a
run that is still waiting; a request that waits behind a change that failed is not sent; and a run or a change of
project waits its turn behind the changes made before it. The new text in the window, the Guide and the documents was
proofread last, together with the other paragraphs of this entry, and 94 sentences were corrected. The whole check ran
on the release: 11,242 tests passed, none failed, and all 13 parts of the window's self-test passed.

## Version 0.59.0, 23 December 2026: a new project starts with the default settings

**What changed.** A new project starts with the default settings of every page. Before, it started with most of the
settings of the last project: the measurement settings and generator level of each page, the limits (if the test
sequence was the same), the settings of the Analyzer page (sample rate, settling times, generator output range, idle
output), and the last project's weighting curve, limit curves and limits on other readings.

Creating the project sets only:

- its name, and the details of the device if a script sends them;
- its test sequence, with the limits of that sequence. Limits are off, as before;
- the wiring;
- Signal source, according to the kind of device. For a DAC it is File playback, and the DAC's own output follows the
  wiring.

The Projects page now says: "Enter the device's details on the Project page afterwards. The project starts with the
default settings."

**A project that you open again has the settings it was left with**, even after Timbrescope is quit or ends
unexpectedly. Four cases where this failed are corrected:

- A project saved by an early version has no record of whether its noise limit is a level or a signal-to-noise ratio.
  Timbrescope works this out when the project is opened, but did not save the result. If you then changed the Noise
  limit metric and opened the project again, a limit of −110 dBV could be taken as a signal-to-noise ratio.
- A sample rate that a script chose with `POST /connect` was not saved if the analyzer could not be connected. The
  project then opened again at its previous rate. The new rate is now saved. If the analyzer cannot be connected and
  the project file cannot be written, the message says so and the rate does not change.
- If a project's DAC tests captured at 384 kHz while the Analyzer page was at a lower rate, the setting 384 kHz sample
  rate was Off when the project was opened again. It now stays On if the analyzer has passed its own 384 kHz check
  with its current firmware. On any other analyzer, 384 kHz is still not offered.
- If you named your own test sequence "Headphone", "Phono MM" or "Phono MC", a project that used it opened in Manual
  mode. It now keeps its sequence.

**Nothing carries over from the last project to the next one.** Three more cases are corrected:

- If a DAC test had played to a playback device, Timbrescope still held the device after you created, opened, closed
  or deleted a project. It now gives the device back at once and restores its settings. If a setting cannot be
  restored, the message stays visible in the next project. If Timbrescope cannot confirm that playback has stopped, it
  now still tries to restore the device's settings and to give up sole use of it. This also applies when you release
  the device yourself.
- If you deleted a project and created another one with the same name, a DAC check of the deleted project could be
  used for the new one. A DAC test could then run although the new project's own check had failed.
- If a new project could not be opened after it was created, the settings changed to the defaults although no project
  was open. They now stay as they were.

**A new project from a template** (only a script can create one):

- A template and an exported settings file now record whether the noise limit was set as a level or as a
  signal-to-noise ratio. Before, a limit of 90 dB set as a signal-to-noise ratio could become +90 dBV, a limit that
  every measurement passes.
- A template no longer turns on Open-circuit measurement in a new project, just as it does not in an open project.
- The analyzer is reconnected at most once, at the template's sample rate. Before, it could be connected twice. If the
  second connection failed, the script got an error, and the project was open without the template's weighting curve.

**What does not change.** The default of every setting and every limit is the same, and the Generator level limit of a
new project is still 0 dBV. You still confirm the hookup before the first run of a new project. The 384 kHz check that
an analyzer has passed stays valid, and demo mode stays as it was. The settings of a template still replace the
defaults. With no project open, the analyzer keeps the sample rate and the settling times of the project that was
closed.

**Why.** The owner asked for it on 23 December 2026: a new project starts with default settings, and a project that is
opened again has the settings it was left with.

**How far readings move.** No result at a given setting moves. But a new project starts with different settings than
in 0.58.1, so a measurement made in a new project without changing any setting can give a different result. For
example, Level & distortion plays 1 kHz at 0 dBV with no weighting, where 0.58.1 played the frequency and level of the
last project. If that level was lower, the new project plays louder until you set it. A connected analyzer that runs
at another sample rate is connected again at 48 kHz when the project is created. Saved runs do not change.

**What programs read now.** `POST /projects` answers as before, and the project starts with the `default` of each
setting in `GET /schema`. The exceptions are listed in `docs/api.md`. Without `path`, the wiring is the default
(`path.mode` `Balanced`, `dac.output` `Unbalanced`), not the wiring in force. A script that relied on settings sent
before the project was created must now send them afterwards, with `PATCH /settings`, or use a `template`. This
includes a sample rate chosen with `POST /connect` or with `--rate`.

With a `template`, `ignored` can now hold "Open-circuit measurement was not turned on, because it depends on the
device". If the analyzer cannot be connected at the template's sample rate, `POST /projects` still answers with the
project, and `status.error` gives the reason. Before, it answered with an error although the project had been created.
`name` in `fields` is refused (400 `bad_request`). Before, it caused an internal error. `GET /setup`, exported
settings files and templates have a new member, `noiseLimitAs`. If a request changes `demo` and asks for 384 kHz, the
384 kHz setting is saved only once the newly connected analyzer is known to have passed its 384 kHz check. If the
project file cannot be written at that point, `status.error` and `notes` in the answer to `PATCH /settings` say that
the 384 kHz setting is not saved. After `POST /projects` with a `template`, there is nothing to undo. Before, Undo
offered to reverse the template's settings.

**Known limits.** A test sequence leaves the settings of its last steps on the measurement pages. If you open the
project again afterwards, it has those settings. If 384 kHz is not offered for the analyzer connected, a project saved
at that rate opens at 192 kHz, as before. A template or settings file saved by an earlier version does not record
whether its noise limit is a level or a signal-to-noise ratio. As before, Timbrescope decides by the file's Noise
limit metric. If a DAC check could not be completed, tests of that DAC are refused in every project until you run the
check again or quit Timbrescope. Opening a project does not change demo mode. A single Noise & hum run still applies
the noise limit according to the Noise limit metric of the page, even if the limit was set as the other quantity. A
test sequence step gives no verdict in that case. This will be corrected in a later version. If the file of a new
project cannot be written, its empty folder remains. You cannot use the same name until you remove the folder.

**Checked.** Built and tested on the simulated analyzer and simulated DACs only: no analyzer was used and no sound was
played. The change was examined twice before release. The first examination led to these corrections: a held playback
device is given back on every change of project, not only when a project is closed; what the app remembers about a
playback device, and the notice about an unfinished run, belong to their project and no longer follow you into the
next one; a template, an exported setup and `GET /setup` record whether the noise limit is a level or a
signal-to-noise ratio; a template that asks for a setting a new project cannot take says so instead of failing; a
failed save while connecting is reported; 384 kHz capture comes back only on an analyzer whose check passed; and a
project's own "Headphone" sequence is left alone. The second led to these: the app still tries to close a playback
device that will not stop, which restores its settings and lets other programs use it again; a noise limit written as
text in a template is compared as the number it is; if the project file cannot be written while connecting, the
message says that the 384 kHz setting is not saved; and the log line about a device given back is no longer lost when
the same folder is opened again. The new text in the window, the Guide and the documents was proofread last, together
with the other paragraphs of this entry, and 56 sentences were corrected. The whole check ran twice: on the first
build, where 11,114 tests passed and none failed, and on the release, where 11,172 tests passed, none failed, and all
13 parts of the window's self-test passed.

## Version 0.58.1, 23 December 2026: the buttons of the Projects page look like buttons

On the Projects page, Browse / Open Recent Project in step 1 and the three wiring buttons in step 3 (Unbalanced (RCA),
Balanced (XLR) and Mixed) had the fill of the card behind them. In the dark appearance they were black, and Browse /
Open Recent Project looked like the Name box beside it. They now have a grey fill of their own in both appearances.
The chosen wiring button is blue, as before, and so is Create the project.

**What does not change.** What the buttons do, their names and their places. The buttons of the other pages.

**Why.** The owner reported on 23 December 2026 that these buttons were not the colour of a button.

**How far readings move.** No reading moves.

**What programs read now.** Nothing changes.

**Checked.** Built and tested on the simulated analyzer only: no analyzer was used and no sound was played. The page
was drawn in the dark and the light appearance before and after the change and the pictures were compared. The tests
of the Projects page and the accessibility tests of every page passed (74 tests), and so did the short check of the
whole program (119 tests). The whole check was not run again for a change of two colours.

## Version 0.58.0, 23 December 2026: shorter text under every setting, Show descriptions, and one layout for every row

**What changed.** The text under a setting now has three separate parts:

- **An explanation**, one short sentence of at most 60 characters that says what the setting does.
- **A figure worked out for the present values**, with the result first: "Plays 1000.12 Hz · THD counts H2 to H10".
- **A warning (⚠) or a refusal (✗)**, with its cause. The sign is new: before, only the colour told them apart from
  the rest.

What a setting can do to the device, to the analyzer or to a reading is a warning while the value that does it is
chosen: for example that the Rectangular window leaks, that Inverse RIAA plays 20 dB more at 20 kHz than the level
set, or that the attenuator you entered must be fitted.

The figures and the warnings are always shown whole. Before, a long text was folded behind More after its first
sentence. Several warnings that stood in plain grey are now marked as warnings, for example that nothing over ±40 V
may be connected to the inputs, that a load has no power rating, or that a setting is not used by the next run.

**Show descriptions** is a new switch. It is above the settings on every measurement page, and at the right above the
cards on Project, Signal path and Analyzer. Turn it off to hide the explanations. The figures and warnings stay. It is
on by default, applies to every page and every project, and is remembered.

**The (i) opens a popover beside itself.** It holds the name of the setting, its explanation, what to know before you
change it, and a line for each choice where the choices need one. More opens the whole topic in the Guide, or in the
same box while a dialog is open. Click the (i), or press Return or Space on it. Resting the pointer on an (i) for a
moment opens it too. It closes with Esc, with a click elsewhere or with a second click on the (i), and the keyboard
goes back to the (i). The popover closes when a dialog opens. The hookup sheet has none: an (i) there opens its text
in the sheet, as before. Before, a click opened the topic at the side of the window or at the foot of the dialog, and
the pointer showed one line.

**Each card has one sentence under its title** that says what the card is for. Show descriptions hides it with the
explanations.

**The Guide** holds what the longer texts said. A topic that serves several settings has a paragraph for each of them,
and several titles now carry the name of their setting (Analyzer input range, Playback device, Generator signal, Start
and Stop frequency).

Rows that held nothing but a fixed text are gone, because the card's sentence or the Guide says the same: Simulated
harmonics, Simulated response, Sweep data, Both passes, Procedure, Stored, Driven channel, Runs, All project settings,
Whole project, Result check, Range change to 0 dBV, Glitch detection, WAV recording and Panels. Signal path
configuration is no longer repeated under Analyzer input where the same page has the setting itself.

**Two to four choices are segmented buttons, five or more are a pulldown**, everywhere. The nine input ranges, the
nine weightings, the IMD types, the views of Frequency response under Graph and the level units are pulldowns now.
Settings with two to four choices that were pulldowns, such as Generator signal, Fundamental, Input termination and
Settling tolerance, are segmented buttons, and so are the sequence editor's own choices, such as Limit check, On a
fail and Runs with. Five settings have a number of choices that depends on other settings, so they can appear in
either form: Second graph pane on Level & distortion and on Signal generator, Graph on Data logging and on Output &
input impedance, and Maximum IMD order. Playback device, Test sequence and two choices of a sequence's level do too,
with the number of devices, sequences, units and entries. The tabs over a graph stay.

A click on the choice that is already selected does nothing, as before with a pulldown. In the sequence editor, if the
step takes the value from the project, the click saves that value in the step, as before. A pulldown whose stored
value is not among its choices any more, such as Coherence under Graph once the method is Stepped sine, shows that
value greyed out until another is chosen. A choice that cannot be made says why under the control, for example 384 kHz
before its check has passed.

**The label is at the left of its control in a card that is at least 350 px wide**, and the lines under a control are
under the control. In a narrower card the label is above the control, as before. The settings column of a measurement
page is narrower than that, so its labels stay above their controls in this version. A control that needs more room
takes the whole width of the card.

**Number fields are at most 200 px wide**, with the unit inside the box. All figures in the window have digits of one
width.

**Files and folders are shown by their names, not by their paths.** Location, Copy saved to and Projects folder have a
link, Reveal in Finder, in place of the path. The button Show in Finder on the Project page is gone, as the link does
the same, and the messages after a save say Reveal in Finder too. The header of the sequence editor still shows a
path.

**Timbrescope.app asks for macOS 13.3 or later.** It said 12, but the window already needed the web view of macOS
13.3.

**The texts of four settings are corrected**, because what 0.57.0 said there was false. The text of Synchronous
averaging said that THD+N comes out lower than the device's true figure. It does not: THD+N, SNR and the noise results
use the power average. The text now says which results the time average is used for, and that with Round to FFT bin
Off the spectra are averaged by power instead. Load power rating and Divider voltage rating now say that a level set
at the generator shows in red after the run when it exceeds the rating by more than 0.1 dB. On Noise & hum, with the
ITU-R 468 weighting and the Average detector, the warning under Weighting now says "as an average", where 0.57.0 said
RMS.

**What does not change.** The hookup confirmation: its sheets, down to each element's place and look, its tick
sentences, which ticks show, and when it is asked for. Every warning and refusal under the settings and the ones that
Check gives, in the words of 0.57.0 but for the corrections above. Every limit and every refusal of a run. The
settings, their names and their choices. The sequence editor's own texts. A choice that is greyed out still says why.
The cards of a step have the new texts and follow the switch, the Format and Acquisition cards of a step that runs
with a DAC included.

**Why.** The owner asked on 22 December 2026 for shorter texts, for help that opens where it is asked for, for one
switch that hides the explanations, and for rows that look the same on every page. The rules are written down in
`docs/ui-rules.md`, and tests check that the window follows them. This version is the shared code that every page
draws with. The sequence editor and Level & distortion get their new arrangement in the next version, and the other
pages after that.

**How far readings move.** None moves.

**What programs read now.** `POST /api/v1/window` takes the command `descriptions` with `{on?}`, and the window's
`looks` include `descriptions`. The file `terms.json` has new parts: `choiceLines`, `cards` and `rows`. In `help.json`
a topic can have `settings`: `{"group.key": paragraph}`, and `risks`, in the same form: what to know before the
setting is changed. `POST /api/v1/reveal` without a path is refused (400 `bad_request`); before, it took the folder
that the program runs in.

**Known limits.** At 1440 px the cards of Project, Signal path and Analyzer are narrower than 350 px, so their labels
are still above the controls until those pages have two columns. The path of a WAVE file on Signal generator is still
the field's own text, and a few hover texts give a project's folder. The popover for IMD type gives SMPTE's low tone
as 60 Hz, even when SMPTE low tone is set to Away from mains; the frequency played is shown under that setting. The
sequence editor's left column and its step boxes still have no (i). Three faults that 0.57.0 has too are not cured:
after an Undo of Signal source, a refusal that answers an earlier choice can show again; a playback device that was
just detached can still be chosen while another field of the DAC's settings is being typed in (the run is then
refused); and removing the first saved load while the list of loads is open makes the list apply the entry that took
its place.

**Checked.** Built and tested on the simulated analyzer and simulated DACs only: no analyzer was used and no sound was
played. The change was examined twice before release. The first examination led to these corrections: a click on the
choice that is already selected sends nothing; a late answer to an earlier choice cannot replace a later one; the
keyboard stays on a setting that changes between buttons and a pulldown; every text that 0.57.0 can draw under a
control was compared with this version's, and 99 that had been shortened or moved were put back as warnings in their
rows; what can harm the device or the analyzer comes first in the popover; the hookup sheet is as it was, and any
dialog closes an open popover; and the cause of a greyed-out choice is under the control in both forms. The second led
to these: a click is judged against the choice last asked for, so a quick 48, 96, 48 kHz ends at 48 kHz; in the
sequence editor a click on a value that the step takes from the project saves it in the step, as before; a pulldown
whose stored value is no longer offered lets every other value be chosen; and the warnings and refusals are in
0.57.0's words again. A test now compares each of 0.57.0's 171 warning and refusal texts with this version's, word for
word but for the corrections named above. The window was also drawn in 9,042 states in both versions: for each of the
3,384 warnings and refusals that 0.57.0 draws, this version draws one in the same row. The hookup sheet was drawn in
314 states, and none differs from 0.57.0. The new text in the window, the Guide and the documents was proofread last,
together with the other paragraphs of this entry, and 104 sentences were corrected. The whole check then ran on the
branch: 11,037 tests passed and 3 failed, and all 13 parts of the window's self-test passed. The three that failed
depend on timing and have failed now and then in the checks of earlier versions. Run alone afterwards, two of them
passed both times, and the third passed 11 times of 12 here and 10 times of 10 on 0.57.0.

## Version 0.57.0, 23 December 2026: a sequence step uses the app's defaults and its own settings; presets fill a step

**What changed.** Every step of every sequence runs with the app's default settings for its measurement, then the
settings that the sequence gives it. Before, a step took the settings it did not give from the measurement's page.
This was so in all 17 built-in sequences and in every sequence that did not say otherwise. The sequence editor no
longer has the choice "Settings this step does not set", the button "Take the page's settings" or the tag "The
page's". A new step shows the app's defaults. A setting that is not the default is tagged "Not the default", and ×
resets it. The same function sets a step up for the check before a run, for the run and for the editor, so the three
always agree.

**What comes from the project.** Mains frequency, Path calibration and Correction curve are the project's in every
step. A sequence never resets them and cannot set them. The editor shows these three, Playback device and Sequence
formats as text, tagged "The project's". A step can set the DAC's format, rate and connection. The steps after it then
use them too, and the settings are tagged "Set by step 1" there.

**Steps that run with a DAC.** The other settings of the DAC page (Generator level, Dither, Digital zero, DSD
modulator, Modulator dither, Random seed, Three-tone frequencies, Acquisition length, Settling time, Signal path
checks, Upper band-edge frequency, Notch Q and the two clock settings) start at the app's defaults in every such step,
not only in a DAC check. The editor shows them in the step.

**Presets load their values.** The pulldown is now named "Load Level & distortion presets", "Load Frequency response
presets" and so on, by the step's measurement, and lists only that measurement's presets. Choosing one replaces the
step's settings with the preset's values. You see them at once and can change them. The sequence saves the values, not
the preset's name, so changing or deleting the preset later does not change the sequence. The step's limit stays as it
was, unless a Noise & hum step goes from a noise level to an SNR, or back. The limit is then removed, and the editor
says so. The same happens if you change Noise limit metric yourself, reset it, or use Back to defaults or Reset all.
If you change the step before the preset has loaded, the preset is not loaded, and the editor says so.

**Sequences from an earlier version.** A file that names a preset still runs with it, and is refused before anything
plays if the preset does not exist or does not fit. Opened in the editor, the preset's values are loaded into the
step. "Changes on saving" lists what the saved steps will do differently, such as using the project's limit instead of
the preset's. The list is shown again when you save. A step that the app can't compare is listed too, with the reason,
and an import of such a file opens in the editor instead of being saved. A missing preset stops Save until you open
the step and load another preset or choose "Continue without the preset".

**Quick check starts quietly.** Its first two steps play at a level that you choose on its card: 100 mV (the default),
1 V, or a level of your own. Before, they played the level set on each measurement's page, 1 V by default.

**The Changes panel is shorter.** "Away from the app's defaults" is now "Modified settings". Each step is a heading,
each setting a line under it, and the default is shown beside it in grey: "Generator frequency: 2000 Hz (Default: 1000
Hz)". "Reset all" resets every listed setting and nothing else. It needs a second click. A step's SNR limit is always
on the list.

**What does not change.** What describes the device, the hookup and the analyzer comes from the project, as before:
the wiring, External attenuation, Probe / preamp gain, the device and its load, the Generator level limit, the sample
rate, the limits, and the DAC and its connection. The file chosen on the Signal generator page is still the one a File
step plays. A step does not change how a page shows a result. The hookup confirmation, the DAC check, the input-limit
stop and the checks before a run are as before. After a run, each page still holds the settings of the last step that
used it.

**Why.** The owner asked on 22 December 2026 that a step use the settings chosen in the sequence editor and nothing
else.

**How far readings move.** Quick check's readings move for everyone, because its first two steps now play 100 mV
unless you choose another level on its card. No reading of the other 16 built-in sequences moves on a project whose
measurement pages are at the app's defaults: their settings, step by step, are compared with those of 0.55.0. (In DAC:
quick look, each step now sets Signal path checks itself. Before, the DAC check set it for the steps after it.)
Readings can move for a sequence run on a project whose pages were changed from the defaults, and for a sequence of
your own that relied on a page. The built-in sequences set their own levels, ranges and bandwidths. These are the main
settings that they took from the pages before:

- DUT gain (input-referred), THD+N notch, Window, Averaging type and Maximum harmonic order (Level & distortion)
- Input termination, Detector and Window (Noise & hum); Smoothing (Frequency response)
- Averages, Measurement bandwidth, Weighting and settling of the stepped sweeps
- In a DAC sequence: Dither, Digital zero, Settling time, Acquisition length, Upper band-edge frequency and Generator
  level of the DAC page, in every step

**Changes in the API.** `GET`, `POST` and `PUT` of a sequence, the check, the change summary, exports and copies no
longer hold a step's `base` or `preset`. Both are still read. `base` is not used. `preset` is saved as the preset's
values. If the preset does not exist, saving, importing or exporting is 400 `bad_recipe` with the `step`, and the
check gives it as its `problem`. For a file in the sequence folder that names a preset, `GET` still gives the name
until the sequence is saved again.

- A step that states `noise.mains`, `fr.cal`, `fr.corr` or `fr.corrOn` is 400 `bad_recipe`, as `dac.device` and
  `dac.formats` were. A stored file that states one is listed and opened. Its run is 409 `step_unfit` if the project
  has another value.
- The sequence check's answer has each step's `setup` (what it runs with) and `older` (what saving a sequence from an
  earlier version changes). `POST /recipes/load-preset` is new. An export's answer has `changes` if saving a preset's
  values in a step changed anything. `GET /schema` has `steps` (what a step leaves to the project, and what it cannot
  state).
- The change summary's `text` is short and names neither the step nor its measurement: "Generator frequency: 2000 Hz
  (Default: 1000 Hz)". `main` and `aside` are its two parts. It has no entries of `kind` `preset` or `page`, and a
  setting stated at its default is the same as one not stated.
- The answers of `POST` and `PUT` of a sequence, of a copy and of an import have `older` (`{changes, missing}`) for a
  sequence that named a preset. A step that can't be compared completely is in `changes`, with an item "Could not be
  compared" and the reason.
- A choice in another spelling (`"audio device"`, `"8192"` for 8192) is saved, used and returned in the program's own
  spelling. Before, `"audio device"` as a step's `dac.source` passed the check, but parts of the program did not treat
  the step as one that runs with a DAC.
- A level that follows the sequence's level needs its Level control in the same step: without it, saving is refused
  (before, it depended on the page). A stored file like that is still listed. You can open it, preview it and tick its
  steps, but you can't run or save it.
- A step with no level stated plays the app's default, 0 dBV, even after a step at the sequence's level. Before, a run
  at every level was refused for such a sequence.

**Known limits.** What was on a measurement's page before a sequence ran is not put back, and Undo does not bring it
back. Since each step now resets its page, this can happen for more settings than before. A later release will put the
pages back after a run. DUT gain (input-referred) is set in the step. It is 0 dB if the step does not set it. A step
can change settings on another page. If it sets a source, a rate or a connection that does not suit another page's
settings, those settings change and the step runs. Before, the step was refused. These settings can change:

- Start frequency and Stop frequency of the Stepped frequency sweep, if they are above the band of the new rate
- Start frequency and Stop frequency of Crosstalk, in the same way
- Averaging type of Noise & hum: Cross-correlation becomes Power if the step takes its signal from a DAC

No level on another page is raised.

**Checked.** Built and tested on the simulated analyzer and simulated DACs only: no analyzer was used and no sound was
played. The change was examined twice before release. The first examination led to these corrections: one function
sets a step up for the check before a run, for the run and for the editor's preview, so all three use the same
settings; an older step that names a preset is set up the same way, and is refused before anything plays if it cannot
be; before every step that runs with a DAC, the DAC page's measurement settings are put at the defaults; converting an
older step lists what saving will change; loading a preset that changes what a Noise & hum limit is graded on removes
the limit and says so; and Quick check starts at 100 mV. The second led to these: settling another page never raises a
level; a choice is read the same however it is spelled; a step's limit is removed whenever what it is graded on
changes; Reset all changes only what the list shows; a late answer from the app never overwrites newer edits in the
editor; and an older step that cannot be compared is listed as such and opens in the editor. The new text in the
window, the help and the documents was proofread last (76 sentences were corrected), and so was this entry. The whole
check then ran on the branch: 10,988 tests passed and 1 failed, and all 13 parts of the window's self-test passed. The
test that failed found a real fault: in the Sequence editor of a project with a DAC, two different fields were both
named "Generator level". A screen reader now reads the DAC's field there as "Generator level, dBFS"; what the window
shows is the same. That test and the tests of the editor, of the names of settings and of the window's text then
passed.

## Version 0.56.0, 22 December 2026: a new project in four steps; one window to open, delete and import projects

This version has four changes. The Projects page creates a project in four numbered steps. One window, Browse / Open
Recent Project, opens, deletes and imports projects. Templates in the window are replaced by Export all project
settings and Import all project settings. No button, link or menu item ends in "…".

**What changed: a new project in four steps.** The Projects page asks four numbered questions in order.

- **1. Project.** Enter a name, or click Browse / Open Recent Project to open an existing project. If a project with
  that name already exists, the page says so as you type.
- **2. How do you want to measure?** Choose Manual mode or Test sequence. With Test sequence, either choose Use an
  existing sequence and pick one from the list, or choose Create a custom sequence and click Create a sequence. The
  sequence that you save in the editor is then selected.
- **3. How is the signal path wired?** Choose Unbalanced (RCA), Balanced (XLR) or Mixed. Nothing is selected in
  advance.
- **4. Create the project.** This button was named Make the project.

A step is greyed and its controls are disabled until the steps before it are complete. The step to complete next is
highlighted, and one line says what it needs. If you change an earlier step, your later answers remain. The exception
is the wiring. It is cleared when you change from a Test sequence for a DAC to anything else, or back, because the
question is then about different connectors. It is also cleared when a project is opened or closed.

The page no longer shows where the project is saved, and the Another folder button is removed. A project created in
the window is saved in the projects folder. The line that started a project from a template is removed. You can use
the arrow keys to choose in step 2. The (i) button of a greyed step still opens its help, and a screen reader
announces what the next step needs.

**What changed: one window for projects.** Browse / Open Recent Project is on the Projects page and on the Project
page. It opens a window that lists every project the app knows, the most recently opened first.

- **Open.** Tick one project and click Open.
- **Delete.** Tick one or more projects and click Delete, then click again to confirm. The projects are moved to the
  Trash with their runs.
- **Import.** Click Import to open the file dialog. Choose a project folder to open it where it is. Choose a .zip that
  this app exported to unpack it into the projects folder and open it.

The window replaces the pulldown of recent projects and the buttons Open, Remove from recent, Open another and Import
a project (.zip).

Delete moves only the projects that you ticked. If the list, the ticks or the open project change before the second
click, Delete asks again. Delete never moves the following:

- a project that was replaced by another with the same name
- a symbolic link
- a folder whose project file is a link, or was not made by this app
- a project whose project file cannot be read
- a project that has another project inside its folder

The window stays open and names each project that was not deleted, with the cause. Delete on the Project page now also
moves the project to the Trash. In earlier versions it erased the folder.

A .zip is checked before it becomes a project. An archive that does not contain a project, or that was exported by a
newer version, is refused. Nothing from it is saved. A damaged project file is refused before anything is unpacked
into the projects folder. If opening or importing a project fails part of the way, no project is left half open, and
you must confirm the hookup again before anything plays. Emptying the run trash can no longer delete files outside the
project's folder. In earlier versions, this was possible if the project file had been altered.

**What changed: all project settings.** The panel Templates and sharing on the Project page is now Settings & sharing.
It has two buttons. Export all project settings writes one file with the settings of all measurement pages, the signal
path (wiring, External attenuation, Probe / preamp gain) and the limits. Import all project settings loads such a file
into the open project. The file does not contain the fields of the Project page, such as the DUT name, the load, the
rated output, the Test sequence and the Generator level limit, and an import never changes them. This also applies to
files written by earlier versions. In the window, you can no longer save a template or start a project from one.

After an import you must confirm the hookup again before anything plays. An import never turns on Open-circuit
measurement. Settings cannot be imported while a measurement is running, continuous mode included, because the
settings would change during the measurement. An import is refused if a different project has been opened since you
started it. When the import is complete, a window shows the wiring, External attenuation and Probe / preamp gain that
are now set. It lists each page whose level is set at the device's output, with its target, and names the curves and
limits that changed.

**What changed: no "…" on labels.** No button, link, menu item, heading or pulldown entry ends in "…". For example,
Characterise… is now Characterise, and Export runs… is now Export runs. Status lines such as "Measuring…" are
unchanged.

**What does not change.** You are still asked for the wiring, and nothing is selected for you. The hookup
confirmations, the DAC check before a DAC run and every refusal of a run are unchanged. The Analyzer characterisation
card and On startup have not moved. Templates that are already saved are not removed, and programs can still use them.

**Why.** The four steps, the single window for projects, the name "all project settings" and labels without "…" were
requested on 22 December 2026.

**How far readings move.** No reading moves. After an import, levels in watts are calculated for the load of the open
project. In earlier versions, the load in the file replaced the load of the project.

**What programs read now.** `POST /api/v1/projects` takes `location`, `folder` and `template` as before. The optional
`shown` `{kind, dac, changed?}` gives the sequence and the wiring question that the form showed. If the sequence is
now for another kind of device, the answer is 409 `sequence_changed`. `DELETE /api/v1/projects` `{projects: [{path,
confirm, who?}]}` is new. It deletes projects that are not open and answers `{deleted, failed}`. `who` identifies a
project, and it is new in `GET /api/v1/projects` and in the state's `project`. A `who` sent as `null` matches no
project. `GET /api/v1/projects` also gains `known`, and `opened` for each project. `DELETE /api/v1/project` now moves
the folder to the Trash. A folder that cannot be moved gives 500 `not_deleted`. A link gives 409 `not_a_project`, and
a project with another inside gives 409 `holds_a_project`. Moving a run to the trash, restoring it or emptying the
trash gives 409 `outside_project` if the project's `runs` or `trash` folder is a link. `POST /api/v1/dialog` takes
`kind: "project"`, and its answer then also has `folder`. The file written by `POST /api/v1/setup/export` no longer
has the `session` group or `analyzer.demoDevice`, and `POST /api/v1/setup` ignores both. In each of its forms
(`{path}`, `{setup}`, `{template}`), `POST /api/v1/setup` never turns on `zout.openOk`, always ends the hookup
confirmation, and is refused (409 `busy`) while a measurement runs, in continuous mode, or while a report is written.
Its optional `project` and `who` name the project it is meant for (409 `project_changed`). Without them, it is meant
for the project that is open when the request starts. Its answer also has `settings`, `changes` and `also`, the curves
and limits that changed. `GET /api/v1/setup`, the `/templates` routes and the `template` field of `POST
/api/v1/projects` work as before. Messages and the log say "project settings" where they said "template". The Python
client gains `delete_projects()`.

**Known limits.** The Import file dialog, the Mac's Trash and a screen reader were not tested by hand. The automatic
tests use substitutes for them. A .zip made by the Finder is refused if it contains a `__MACOSX` folder. A project
outside the projects folder is no longer listed after ten other projects have been opened. To list it again, open it
with Import. If another program replaces a project's folder at the moment of the move, Delete can move the wrong
folder. A project whose `runs` folder or log is a link to a place outside the project still writes new runs and log
lines there.

**Checked.** Built and tested on the simulated analyzer only: no analyzer was used, and no test reaches this
computer's own Trash. The change was examined twice before release. The first examination led to these corrections:
Delete moves only the projects that were ticked and shown when you confirmed; the wiring answer is used only for the
question that was asked; step 2 works with the arrow keys; an import of settings changes neither the device's details
nor the demo device, and goes only into the project it was started for; and a project archive cannot write or delete
outside its own folder. The second led to these: a folder whose project file is a link is not deleted; a project whose
file cannot be read is not deleted from the window; a damaged archive or project is refused before anything is
installed; and every project that an earlier version opens still opens. A test then opened 1,077 variants of a project
file, and none stopped the app. The new text in the window, the help and the documents was proofread last (84
sentences were corrected), and so was this entry. The whole check then ran on the branch: 10,855 tests passed and 2
failed, and all 13 parts of the window's self-test passed. One test that failed expected a sentence that proofreading
had reworded. It now expects the new sentence. The other depends on timing. Both then passed three times in a row with
every other test in their files. The file dialog of Import, the move to the Trash and the screen reader were tested
with stand-ins, not on the screen.

## Version 0.55.0, 22 December 2026: a tone above a change of input range is judged; a new project asks for its wiring

This version does four things. A DAC tone just above a change of input range is now judged. A new project asks how it
is wired and no longer copies the last project's attenuator, gains and DAC settings. The Test sequence "Check the
analyzer" is renamed "Analyzer baseline". About 130 sentences in the window, the help, the README and the API document
are reworded.

**What changed: a DAC tone just above a change of input range.** A DAC run captures each tone on the lowest input
range that holds its peak with 1 dB to spare. Until now it used the range's clip point as measured on the unit. If a
unit clips more than 0.5 dB above a range's name, a tone just above the change of range stayed on the lower range. The
characterisation measures no harmonics that close to the top of a range. The tone's harmonics were therefore "not
judged", even though the level chosen on the Characterise… sheet covered the tone. On the simulated analyzer, this
happened to the −0.5 dBFS tone of a 2 V DAC (5.52 dBV).

When a run chooses a range, it now takes the clip point as the measured value or 0.5 dB above the range's name,
whichever is lower. This applies to each range for which the characterisation measured a harmonic 0.5 dB below the
name. Such a tone is captured on the next range up and is judged.

- The ranges change at −0.5 and 5.5 dBV (0.94 and 1.88 V RMS). With balanced inputs they also change at 11.5 dBV (3.76
  V RMS).
- With unbalanced inputs nothing changes on the +12 dBV range, because no harmonic is measured that near its top.
- From +18 dBV up nothing changes.
- The level limit for the pilot tones that time a DAC's clock is now the same as for the signal between them, or 1 dB
  below the calibrated full scale if that is lower. A pilot is never louder than before.
- The Characterise… sheet's help no longer says that a tone up to 0.3 dB above a change of range is "not judged".

You do not need to repeat a saved characterisation. Only the way a run uses it has changed.

**What changed: a new project.** Until now a new project copied nearly every setting of the last one, including its
wiring, its Signal source, its attenuator and its DAC settings. The form on the Projects page now asks for what it
needs, and the rest starts at the defaults.

- **Wiring.** You must now choose the Signal path configuration, and nothing is selected in advance. The choices are
  Unbalanced (RCA), Balanced (XLR), and Mixed, which has a separate choice for each end. For a DAC the question is how
  the DAC's outputs reach the analyzer's inputs. If you click Make the project without an answer, the form says
  "Choose how the signal path is wired first."
- **Signal source.** A project with a Test sequence for a DAC starts with File playback, played by this computer, with
  no playback device chosen. Every other project, Manual mode included, starts with Generator. One line under the form
  shows which. Changing the Test sequence later does not change the Signal source.
- **Settings that start at their defaults.** External attenuation, Probe / preamp gain, Divider voltage rating, the
  dBrG reference, DUT gain, the dBr and SNR references, Input termination, the DAC settings, the path calibration and
  correction curve, the loudspeaker's impedance, Shunt capacitance and Open-circuit measurement. These describe the
  last device or what was connected between it and the analyzer. If an attenuation were copied and no attenuator were
  fitted, the device would receive a signal louder by that amount.
- **Settings that are still copied.** The measurement settings of each page, the sample rate and the generator
  channels.
- **A copied setting that does not fit.** It starts at the nearest value that fits. For example, a new project for a
  DAC starts at a sample rate of 48 kHz, so a sweep that stopped at 40 kHz stops at 23.5 kHz, and Cross-correlation
  becomes Power. A copied level, power or voltage never starts louder than it was, unless it is at its default. If the
  only level that fits is louder than both the copied level and its default, the project is refused and nothing is
  created.
- **Templates.** A template's settings replace all of the above, and the form shows the template's wiring. If a
  template holds only part of a wiring, the form asks, and your answer is used. The template is first checked as a
  whole, together with the settings the new project starts with. If the whole template does not fit, its settings are
  applied one at a time, as in earlier versions, and any setting that does not fit is left out. A template saved with
  384 kHz capture therefore still makes a project on an analyzer that does not offer it. The log names every setting
  that was left out. A demo device in a template no longer changes the wiring.
- One click of Make the project makes one project. The form is empty afterwards.

**What changed: names and words.**

- The Test sequence "Check the analyzer" is now "Analyzer baseline", everywhere it is named. It saves the analyzer's
  own noise on every input range and its distortion at 0 dBV, and analogue readings are judged against these figures.
  Projects and scripts are not affected, because the sequence's id is unchanged. A run or a copy of the sequence saved
  earlier keeps the old name.
- On the Characterise… sheet the heading above the three levels is "Level". It was "How loud it may play".
- In the Create a sequence window the field "Settings the step leaves alone" is now "Settings this step does not set".
  Its choices are "Reset to the app's defaults" and, for a Noise & hum step, "Leave as set on the Noise & hum page".
  The choice names the page of the step's own measurement. The Cancel button, when you have made changes, says "Click
  again to discard changes".
- Proofreading led to 92 reworded sentences from 0.54.0 and 38 from this version. The rewording changes no figures,
  setting names or refusal codes.

**One fault fixed in the window.** The sheet opened by Close the project and characterise… could for a moment show
levels greyed by the Generator level limit of the project just closed. The sheet now uses what the app reads after the
project has closed. Start could not act on the old levels, because the server checks the confirmation.

**What does not change.** The characterisation's procedure, its tones and what it saves are unchanged. The voltages
shown, the stop at the input limit and the peak check before a DAC plays use the measured clip points as before.
Balanced is still the default wiring of the settings, and Unbalanced is never selected for you. The hookup
confirmations, the DAC check before a DAC run and the refusal to play with no playback device chosen are unchanged. A
new project's Generator level limit starts at 0 dBV.

**Why.** The band above a change of range was a known limit of 0.54.0. The wiring question, and a Signal source that
depends on the kind of device, were requested on 29 and 30 November 2026. Not copying the last project's attenuation,
gains and DAC settings is a provisional choice, and it can be reversed.

**How far readings move.** Readings change only for a DAC tone whose level is between 0.5 dB below a range's name and
1 dB below its measured clip point, and only on a unit that clips more than 0.5 dB above the name. On the simulated
analyzer these are tones from −0.50 to −0.42 dBV, from 5.50 to 5.57 dBV and, with balanced inputs, from 11.50 to 11.57
dBV. Such a tone is captured one range higher, where the analyzer's noise is about 3 to 4 dB higher. For the −0.5 dBFS
tone of the simulated 2 V DAC, on an analyzer with no distortion of its own:

| Reading (left) | 0.54.0, on +6 dBV | 0.55.0, on +12 dBV |
|---|---|---|
| Noise beside the tone | −110.5 dBV | −107.7 dBV |
| THD+N | −116.0 dB, limited by the analyzer | −113.2 dB, limited by the analyzer |
| H2 | −149.5 dBc, not judged | at most −146.0 dBc |
| H3 | −149.3 dBc, not judged | at most −144.1 dBc |
| ENOB | 18.9 bits | 18.5 bits |

The −1 dBFS reading of a 1, 2 or 4 V DAC does not move. No analogue reading moves. A new project that used to copy an
attenuation, a gain or a reference now plays and shows its levels without it.

**What programs read now.** `POST /api/v1/projects` takes an optional `path`, `{mode}` or `{mode: "Mixed", out, in}`.
If `path` is left out, the wiring in force is copied as before. A request that gives `out` or `in` with a mode other
than Mixed is refused (400 `bad_request`). A script's project also gets its Signal source from the Test sequence and
starts the settings listed above at their defaults, so a script that relied on a copied setting must now set it. With
a `template`, the answer gains `ignored`, a list of the template's settings that were not used, each with its reason.
`templates` in the state and in `GET /api/v1/templates` gains `path`, `source` and `dacOutput`. `sheet.levelNotes` in
`GET /api/v1/analyzer/characterisation` has three sentences for each wiring (it had four). The built-in sequence with
id `analyzer` has the name `Analyzer baseline`. The labels and messages that were reworded have their new text. No key
is renamed. The Python client's `new_project()` takes `path`.

**Known limits.** The highest DAC output shown for a level does not hold on an analyzer whose inputs clip at a range's
name or below it. No such unit is known: those measured clip 0.37 to 0.76 dB above the name. Earlier versions have the
same limit. Applying a template to an open project still checks its settings one after another, and a demo device in
it can still change the wiring there. A tone within about 0.04 dB of the voltage shown for a level can be captured one
range higher, because the range is chosen from the measured peak, which includes noise.

**Checked.** Built and tested on the simulated analyzer and simulated DACs only: no analyzer was used. The change was
examined three times before release. The first examination led to these corrections: the lower clip point is used only
for a range whose characterisation measured a harmonic 0.5 dB below the range's name; the pilot tones use the same
limit as the signal; a copied setting that does not fit starts at the nearest value that fits; and the sheet opened
after a project closes no longer shows that project's levels. The second led to these: a pilot tone is never louder
than before; a setting that must change is changed by the smallest amount; the settings of a new project are checked
and saved together; and a demo device no longer fills in a new project. The third led to the rule for templates
described above. A test then made projects from 400 random templates, and none was refused. Other tests make a
characterisation on simulated units that clip 0.02 to 1.4 dB above each range's name, at each level and wiring. The
new text in the window, the help and the documents was proofread last, and so was this entry. The whole check then ran
on the branch: 10,697 tests passed and 1 failed, and 12 of the 13 parts of the window's self-test passed. The part
that failed waited for a sentence that proofreading had reworded. The self-test now waits for the new sentence, and
that part passed. The test that failed depends on timing and passes when it is run alone. Both then passed together
with every test that reads the self-test (492 tests).

## Version 0.54.1, 22 December 2026: the Characterise… sheet gives each level one line, the DAC output it covers

The Characterise… sheet said too much beside each level. Each level now has one line:

- 0 dBV: "DAC outputs up to 0.94 V RMS."
- +10 dBV: "DAC outputs up to 3.16 V RMS."
- +16.5 dBV: "DAC outputs up to 3.16 V RMS." with unbalanced inputs, and "DAC outputs up to 6.30 V RMS." with balanced
  inputs.

The text above the three levels explains the lines: "Choose a level. Each one shows the highest DAC output at which
THD+N and harmonics are judged." With balanced inputs it adds: "Balanced outputs are measured across the pair."

The sheet no longer shows the four notes under the levels. The help for the analyzer's characterisation now covers
those points. It also lists the clip points measured at each level.

**What does not change.** The three levels, their figures, the checks to confirm, and everything that the procedure
plays and saves.

**Why.** The longer sentences were hard to read.

**How far readings move.** No reading moves.

**What programs read now.** In `GET /api/v1/analyzer/characterisation`, each `words` under `sheet.levels[].covers` is
the new line. `sheet.levelNotes` is unchanged.

**Checked.** Built and tested on the simulated analyzer only: no analyzer was used. The tests of the sheet, of the
documents and of the window's words passed (189 tests, and 70 again after the last corrections), and the sanity suite
passed (119 tests). The new text was proofread before release, and eight sentences were corrected. The whole check was
not run again for this change of wording.

## Version 0.54.0, 22 December 2026: the analyzer has a place of its own; Characterise… asks how loud it may play

This version does three things. The sheet of Characterise… no longer chooses a level for you. The analyzer has a page
that needs no project, and the top bar always says where you are. Inside a project, one button closes the project and
opens the sheet, and says everything it does.

**What changed: the Characterise… sheet.** Characterise… measures the analyzer on a loopback, up to 0, +10 or +16.5
dBV. Until now 0 dBV was already chosen when the sheet opened. A person with an ordinary 2 V DAC could therefore run
the whole procedure and then find the DAC's harmonics "not judged", because 0 dBV does not cover a 2 V output. Now no
level is chosen, and Start waits, saying "Choose how loud it may play first." The checks to confirm appear when a
level is chosen, and they clear when it changes, as before. They also clear, with the level, in the very step that
ends the choice: when the part for DAC measurements is unticked, or when the level is no longer offered.

Each level says what it covers. All three levels' sentences are in view at once, for the wiring that the sheet is for.
The voltages are the RMS level of the DAC's test tone, not the DAC's full-scale output:

- 0 dBV: THD+N and harmonics are judged for tones up to 0.94 V, with either wiring. No clip points are measured.
- +10 dBV: up to 3.16 V, with either wiring. The clip points of the 0 and +6 dBV input ranges are measured too.
- +16.5 dBV: up to 3.16 V with unbalanced inputs and 6.30 V with balanced inputs. The clip points of the 0, +6 and +12
  dBV input ranges are measured too.

For example: "THD+N and harmonics are judged for tones up to 3.16 V RMS, which covers a DAC with a 2 V or 2.5 V
output. Also measured: the clip points of the 0 and +6 dBV input ranges." The program works the figures out from the
points that the procedure plays, with the code that judges a DAC run. Four sentences under the levels say what they
leave out:

- "For a tone louder than a level covers, harmonics are “not judged” and THD+N is “not judged” or “limited by the
  analyzer”."
- "On some analyzers the same is true of a tone up to 0.3 dB above 0.94 V or 1.88 V RMS, where a DAC run changes input
  range." With balanced inputs, 3.76 V too.
- "The harmonics of a tone below 1.58 mV RMS, such as a DAC's −90 dBFS step, are “not judged” at any level."
- "The figures are for both channels at the same level. Where one channel is louder, it sets the input range for both,
  and the quieter channel can then be “not judged” below these figures."

The level is asked for only where it matters. The part for DAC measurements is the only one that plays above 0 dBV.
When it is not ticked, the choice is off ("The ticked parts play nothing above 0 dBV.") and the run needs the same
confirmation as before at 0 dBV. When the part is ticked again, the level is asked for again.

The sheet says that the cabling is checked: "Each cabling used for DAC measurements is first checked with a quiet tone
(−8 dBV): nothing plays above 0 dBV until the check has passed." The check itself is that of versions 0.51.0 and
0.52.0. Where the check cannot be made, the step now fails and says so; it used to go on unchecked.

If the open project's Generator level limit drops below the level chosen, the sheet drops the choice and asks again.
It used to go back to 0 dBV by itself.

**What changed: the analyzer's own place.** Until now the window showed the welcome screen whenever no project was
open, so a click on the analyzer chip did nothing that you could see. The only way back to the list of projects was a
button on the Project page. The two places now have one name each, the Projects page and the Analyzer page; "welcome
screen" is no longer said anywhere.

- With a project open, the bar has Projects beside the project's name. It closes the project and shows the Projects
  page, exactly as Close project does. While a measurement runs or a report is being written it is off, and pointing
  at it says why, in the words of the refusal. Close project and New project…, on the Project page, are then off too.
- With no project open, the bar shows two places, Projects and Analyzer, and marks the one that is shown. This
  replaces "No project open" in the bar. The analyzer chip opens the Analyzer page whether or not a project is open.
  The Go menu has Projects too.
- With no project open, the Analyzer page shows Analyzer characterisation, Connection, the 384 kHz check, Demo mode,
  Diagnostics, Scripts and the API, Appearance, Front panel and the calibration. The settings that a project saves are
  left out, and one line says so: "The sample rate, the settling times, the generator's safety settings, automatic
  reconnection and the demo device belong to a project. Open a project to set them."
- Part 2 of the 384 kHz check plays through a DAC. With no project open a line stands in place of its Run button:
  "Part 2 plays through a DAC. It needs a project with the DAC's hookup confirmed and a DAC check. Open a project to
  run it." Part 1 plays nothing and runs without a project.
- A job that runs with no project open (the characterisation, part 1 of the 384 kHz check) can be stopped from the bar
  and with Stop in the Measure menu. Meanwhile the bar shows whether the generator is on, as it does inside a project.
- The serial number is no longer in the bar or its hover. The chip shows the model, the state and the sample rate. The
  serial number is on the Analyzer page, in Connection.
- The place shown is still there after the window is loaded again.
- In demo mode the simulated analyzer is a bare loopback while no project is open. The demo device of the last project
  no longer stays on it. A project that you open gets its own device back.
- No sheet stays up over a project that it was not opened for. If another window or a script opens or closes a
  project, the characterisation's sheet and a hookup sheet close. A hookup sheet whose project was closed and opened
  again stays, with its checks cleared. One line says why, for example "The sheet closed because a project was
  opened."
- Closing a project first waits for settings that are still being saved, and it ends only once nothing plays. If that
  takes longer than 15 seconds, the project stays open and the window says so. A close from the window names the
  project that it was pressed for: if another window has opened a different project meanwhile, nothing is closed.

In a narrow window (1280 points) the bar makes room for Projects by dropping the app's name beside its mark.

**What changed: characterising from inside a project.** Until now Characterise… opened its sheet inside a project too,
so it was not clear whether the figures belonged to the project or to the analyzer. The analyzer is now characterised
with no project open, and a project's Analyzer page takes you there with one button.

- With a project open, the Analyzer characterisation section shows the saved states as before. In place of
  Characterise… and its choice of wiring it has the button Close the project and characterise…. A numbered list under
  the button is always in view. It says that the outputs go silent and the project closes, with its settings and saved
  runs saved; that its hookup confirmation, its Undo and Redo history and its graph overlays are cleared, and a
  continuous reading that was not saved is lost; that the sheet opens, set to the project's input wiring, and asks how
  loud the analyzer may play; and that Reopen on the Analyzer page opens the project again afterwards.
- The sheet is the one that Characterise… opens with no project open. It starts at the project's input wiring, with no
  level chosen. In a project whose outputs and inputs are wired differently, the inputs' wiring counts.
- The button is off, with the reason under it, when no analyzer is connected, and while a measurement runs or a report
  is being written. If the close is refused, nothing else happens.
- Afterwards the Analyzer page says, for a project named Line stage, "You closed Line stage to characterise the
  analyzer." with the button Reopen Line stage. It stays there if you cancel the sheet, when the characterisation
  ends, fails or is stopped, and after the window is loaded again. It is off while the characterisation runs, and says
  why. It stays until you open a project or quit Timbrescope. It also goes if the folder of the project is moved,
  renamed or deleted.
- The button and Reopen act only on the project that they name. If another window has opened a different project
  meanwhile, nothing is closed or opened, and the window says so.
- Reopen opens the project as the Projects page does, on its Analyzer page. Each page then shows its latest run. The
  hookup is confirmed again before anything plays.
- The hovers of Projects in the top bar and of Close project now say what closing does, in the words of the list. They
  said "Everything is saved.", or only named the screen that follows.

**What does not change.** Every step of the characterisation, its prompts, its tones and what it saves. The three
levels, the checks to confirm at each, and the greying of a level above an open project's Generator level limit. The
hookup confirmations and every refusal. Closing a project still ends its hookup confirmation. The list of projects and
the form for a new one. A script can still characterise the analyzer with a project open, never above that project's
Generator level limit, and a script that names no level still plays to 0 dBV.

**Why.** These were decided on 29 and 30 November 2026: characterising the analyzer is a task of its own, outside
projects; the analyzer gets a place that is reached from the top bar, and the bar always shows where you are; the
person chooses the level, and each level says what it covers. The condition set for the one button was that it "should
be clear to the user that pressing one button will carry out multiple actions which include closing the current
project, whose state can be restored afterwards."

**How far readings move.** No reading moves.

**What programs read now.** In `GET /api/v1/analyzer/characterisation`, `sheet.level` is null (it was 0). New beside
it: `sheet.defaultLevel` (0, what a request without `level` plays to), `sheet.levelFor`, `sheet.levelOff`,
`sheet.levelNotes` (the four sentences, for each input wiring), `sheet.cablingCheck` and, beside `sheet`,
`projectChange`. Each of `sheet.levels` gains `vrms` and `covers` `{unbalanced, balanced}`, each `{judgedToDbv,
judgedToV, clipRanges, quieterSteps, words}`. `POST /api/v1/analyzer/characterise` is unchanged.

With no project open, `view.page` in `GET /api/v1/state` and `GET /api/v1/view` is `projects` or `analyzer` (it was
the page of the last project). `PUT /api/v1/view` takes `projects`, and refuses it with a project open (409
`project_open`). A project's own page is still accepted with none open: it is the page shown when a project is next
opened. `POST /api/v1/window` takes `page-projects`; with a project open it closes the project. New in the state:
`closeRefused`, why a project cannot be closed now (`{code, say}`), or null; `projectChange`, a number that goes up
each time a project is opened, made, copied, closed or deleted; and `reopen`, the project offered (`{id, name, path,
wiring, refused}`), or null. The revision now also moves when a report starts and ends.

`POST /api/v1/project/close` takes an optional `project`, the folder of the project that is meant, and an optional
`reopen`, which needs `project`. With another project open it answers 409 `project_changed`, and nothing is closed.
With `reopen` true the Analyzer page is shown instead of the Projects page, and the project is offered to be opened
again. The route answers once nothing plays, or 409 `still_playing` with the project still open. `POST
/api/v1/projects/open` takes `{reopen: id}` in place of `path` (409 `project_open` or `offer_gone`). The Python
client's `close_project()` takes `reopen` and `project`, and `open_project()` takes `reopen`. No key is renamed.
`docs/api.md` lists every field.

**Known limits.** On a unit whose clip point is measured more than 0.5 dB over a range's name, a tone just above the
place where a DAC run would otherwise change range is still "not judged". The gap is as wide as the clip point is over
the name, less 0.5 dB: 0.07 dB on the simulated analyzer (on the +6 dBV range, 5.50 to 5.57 dBV), and at most 0.26 dB
with the converter corrections of the unit that `docs/protocol.md` describes. A 2 V DAC's −0.5 dBFS tone, 5.52 dBV,
can fall there. It was so before this version; the sheet now says it, and the cure is a change of its own. The Reopen
offer is not saved: it does not survive quitting the app.

**Checked.** Built and tested on the simulated analyzer only: no analyzer was used. The change was examined twice
before release. The first examination led to these corrections: a confirmation ends in the very step that ends its
choice; no sheet stays up over a project that it was not opened for; the button and Reopen act only on the project
that they name; in demo mode a closed project's device no longer stays on the analyzer; the sentences about what a
level covers give the test tone's level and say what stays "not judged"; a close ends only once nothing plays; and two
ways past the check of the cabling were closed. The second examination led to these: a check box answers only for the
level that it was drawn for; a button that was drawn for a project or an offer that has since changed does nothing;
every close from the window names its project; the sheet says that the figures are for both channels at the same
level. Four points were examined and left, all as they were before this version or in demo mode only: a request that
was already on its way when another window changed the project is answered for the project then open; a project's
folder replaced by another project at the very moment of a close or an open; a second close pressed while the first
still waits for silence; a simulated DAC that plays through this computer stays attached after its project closes. A
test reads what the simulated analyzer is given to play in each kind of run, with both wirings, and finds nothing
above 0 dBV before the cabling has been checked in that run. Another judges a simulated DAC against the record of each
level, with both wirings, at tones on both sides of each level's limit. The whole check then ran on the branch: 10,488
tests passed and 2 failed, and all 13 parts of the window's self-test passed. One failure was a test of the 384 kHz
choice: it drew the sample-rate bar with no project open, where this version no longer shows the bar, and it now opens
a project first. The other depends on timing and passes when it is run alone. Both files then passed with their
neighbours (63 tests).

## Version 0.53.0, 21 December 2026: Characterise… times the wait that Measured uses after a change of sample rate

**What changed.** After a change of sample rate the analyzer's clock needs time to settle, and the program waits
before it measures. With Sample-rate settling time set to Measured, it waits 1.5 times the time that this analyzer's
clock took, and at least 45 s. Until now only a script could time the clock (`POST /api/v1/analyzer/relock`), so for
everyone else Measured waited 45 s. Now the option Sample-rate settling time in Characterise… times the clock too, at
48, 96 and 192 kHz.

How the clock is timed. After each rate's 87-second record, the program changes the rate away, holds it there for 10 s
with the outputs silent, and changes it back. It then plays a 1 kHz tone at −10 dBV on OUT L of the loopback that the
step already uses, and measures THD+N on IN L about once a second. Time is counted from the change of rate itself. A
reading counts only if it shows the tone: its fundamental within 3 dB of the level expected, with no overload. THD+N
is steady when every reading over at least 10 s lies within 0.5 dB, and the means of the earlier and the later half of
that span differ by less than 0.25 dB. The clock's time is the time of the first reading of that span. The program
gives up 120 s after the change. The tone plays on the generator's automatic output range, whatever range the Analyzer
page pins. The script's route times the clock by the same code.

Which figure Measured uses. One figure serves each rate: the longest time ever timed at that rate on this analyzer,
with either wiring. A later timing that is shorter, or that does not hold steady, never replaces it: it is saved
beside it as the latest attempt, and the window says so. If the tone does not arrive, nothing is saved. The new wait
is in force at once.

No reading starts on an unsettled clock. After the timing, the program waits 1.5 times the new figure, and never less
than it waited before, counted from the last change of rate, before it measures anything else.

What the window says. The line under Sample-rate settling time on the Analyzer page gives the wait in force and where
it comes from, for example:

- "63 s: 1.5 times the 42 s that this analyzer's clock took to settle at 96 kHz, timed on 21 Dec."
- "45 s, the minimum: this analyzer's clock has not been timed at 96 kHz. To time it, run Characterise… with
  Sample-rate settling time ticked."
- "45 s, the minimum: at 384 kHz the analyzer captures only, so no tone can time its clock."

Each rate's line at the end of the run says what was found: "The clock took 42 s to settle after a change to 96 kHz.
Measured now waits 63 s." If THD+N did not hold steady, or the tone did not arrive, the line says that instead. The
sheet's line for the option gives its time, about 9 minutes, and says what it times.

How the timing ends early. Stop, Outputs off or a withdrawn hookup ends the run, and nothing is saved for this part.
An input past its limit ends the run as it ends any step. A lost analyzer ends it as a lost analyzer does. In demo
mode the readings run and no clock time is saved, because the simulated analyzer has no clock to settle.

The script's route. `POST /api/v1/analyzer/relock` now stops if the hookup confirmation that it started under lapses
or is replaced. It puts the driver's wait back however it ends. With an attenuator or a Probe / preamp gain declared,
it expects the tone at the level that they give. The analyzer's record cannot be deleted while a characterisation or
this timing runs.

**What does not change.** The option's older figure (when the sampling phase of a recorded tone stops stepping after a
change of rate) is measured and saved as before; no run uses it. The option is still off by default. Every other step
of the characterisation, its prompts, its levels and its records. The 45 s minimum, the factor of 1.5 and the fixed
choices of the setting. A wait is never shorter than it was in version 0.52.0.

**Why.** Measured should wait by this analyzer's own clock without a script. The owner was asked on 20 December which
figure Measured should use; this is the choice proposed then.

**How far readings move.** No reading moves. After a characterisation with the option ticked, Measured waits longer
than 45 s at a rate where this analyzer's clock takes more than 30 s to settle. The option takes about 9 minutes; it
took about 5. The script's route takes about 15 s longer.

**What programs read now.** `GET /state` carries `analyzer.rateWait` `{seconds, setting, rate, source, relockS,
relockAt, gaveUpAt}` while an analyzer is connected: the wait in force at the rate in use and where it comes from
(`demo`, `fixed`, `none`, `timed`, `gaveUp`, `capture`, `untimed`). A characterisation job's `endingRates` end with
the clock's sentence. The analyzer's saved record gains `relock`, `relockReadings` and `relockAt` from the
characterisation, as from the script's route, and the latest attempt where it was not used. `POST
/api/v1/analyzer/relock` answers 409 `no_tone`, `input_limit` or `not_connected` where nothing was saved. `DELETE
/api/v1/baseline` answers 409 `busy` while a characterisation or the timing runs. No key is renamed. `docs/api.md`
lists every field.

**Checked.** Built and tested on the simulated analyzer only, which has no clock to settle: no analyzer was used, and
the first timing on a real analyzer is the owner's. The change was examined twice before release. The first
examination led to these corrections: no later reading of the procedure starts on an unsettled clock; a timing that
fails or is shorter never shortens a wait; the timing plays on the automatic output range; "steady" is stricter (10 s
within 0.5 dB, with no drift, and the tone present); nothing is saved after a stop or an input-limit trip. The second
examination led to these: a repeat on the same wiring never replaces a longer figure; the script's route stops when
its hookup confirmation lapses and always puts the driver's wait back; the analyzer's record cannot be deleted during
a run; the script's route allows for a declared attenuator. One point was examined and left: the rule for "steady"
would never pass on a unit whose THD+N scatters by 0.5 dB or more between readings; the wait then stays as it was, and
the bench trial will show whether a real unit does this. The whole check then ran on the branch: 10,361 tests passed
and 2 failed, and all 13 parts of the window's self-test passed. One failure was the generated API reference, one line
out of date; it was regenerated. The other was a test of the characterisation card that allows 120 s between two
stops: this version makes that run about 35 s longer, and under the check's load it ran out of time. Its limit is now
300 s, and it passed three times when run alone. After that commit the two test files and the documentation tests (73
tests) passed; the whole check was not run a second time.

## Version 0.52.0, 21 December 2026: a test sequence followed step by step; one rule for grading; small faults cured

**What changed.** Three things. The Test sequences page now follows a sequence step by step and lets you choose which
steps run. One rule now grades every reading against its limit, on every page. And eleven small faults found since
version 0.48.0 are cured.

**1. The Test sequences page while a sequence runs**

A status for each step. The table of steps has a Status column. Each status is one word with a colour, never the
colour alone:

- Not run yet, Running, Waiting for you.
- Passed, Failed, and "Passed, marginal" (inside its margin, in amber).
- Not judged: the step ran under a limit that could not judge it. The cause stands beside it.
- Measured: the step ran with no limit in force.
- Rested: a timed rest ran its time.
- Couldn’t run, Skipped, Aborted, Turned off.

The table, the list on the left, the top bar, the end summary and the API use the same words. The help lists each word
once.

A tick for each step. Untick a step to leave it out of the next run. Its status is then Turned off. If another step
uses the result of the step that you untick, that step is unticked too, and a notice says why ("Step 2 uses the gain
that step 1 measures, so it is turned off too."), with Undo. Later steps still ask for the load and the wiring that
they need. The ticks are saved with the project, and a sequence's own file is never changed. You change the ticks
between runs, not during a run. Steps… on a sequence's card shows its steps with their ticks.

Abort this step. While a step measures or waits for you, Abort this step ends that step alone, and the sequence goes
on with the next step. The program first makes sure that the outputs are silent. If it cannot, the sequence ends and
names the output that could not be stopped. If you play the test files yourself, the run asks you to stop your player
before it goes on. A sweep is saved as far as it got, marked incomplete, with no verdict, and no later step takes a
gain from it. A step that uses the aborted step's result is skipped and says why. If you abort a step at a bench
prompt (a load, a wiring, shorting plugs, a splitter), nothing is taken as done: the next step asks for each of these
again before anything plays. Once a step's measurement has ended, Abort is refused and the step is saved as it is.

Abort never hides a fault. A trip of the analyzer's input limit, a lost hookup, a lost analyzer or any other fault
that arrives with an Abort still ends the whole sequence, and the sequence then never shows Done. Stop the sequence
ends the whole run, as Stop always did.

The page opens when a sequence starts. A sequence started from the window or from a script brings up the Test
sequences page and stays on it. Before, the window went to each step's own page. A click on a step's name opens its
whole result.

Live status. The list on the left, the top bar and the progress line name the running step and its status, for example
"step 5 of 9, Distortion against level: Running". A step's number is its row number in the table. Rests and steps
turned off are counted, so every number agrees with the table.

A new run starts afresh. Every row of a new run starts at Not run yet, with no message from the run before. Earlier
runs stay in Run history.

The result is a headline. A step's row shows the one or two figures that the step is for, for example "THD+N −113.0 /
−112.9 dB · gain 0.0 / 0.0 dB". Its whole result is on its page.

Run again what failed. When a run has ended, "Run steps 2 and 5 again" runs the steps that failed, could not run or
were aborted, together with the steps that they depend on. It opens the same Run sheet and makes the same checks as a
whole run. It is not offered if the sequence was edited after the run, and the page says so.

An end summary. A line above the table says why a run ended early ("Stopped at step 3: you stopped the sequence.") and
counts every row once by its status ("9 steps: 4 passed, 3 measured, 1 aborted, 1 rested").

A timed rest. A step can be a timed rest: the outputs stay silent, a countdown runs, and the sequence then goes on by
itself. Skip this rest goes on at once. A Stop, a lost analyzer or a withdrawn hookup ends a rest at once. A rest
lasts 2 minutes unless you set another time, from 5 seconds to 1 hour, and the sequence editor offers it under Add a
step. The two power amplifier sequences now rest for 2 minutes before Power bandwidth, where they asked you to let a
hot amplifier rest.

**2. How a reading is graded**

One rule now grades every reading against a limit: the page's own limit, the limits on other readings and Three-tone's
totals. The Guide topic "How a reading is graded" states it in one place.

The figure as measured, not as printed. A reading is graded on its unrounded figure. A DAC reading of −100.6 dB,
printed as −101 dB, now fails a limit of at most −101 dB; it passed before. A DAC time is graded in ns, the unit of
its limit. Level & distortion grades THD+N, THD, SNR, SINAD and ENOB as measured: −79.9996 dB fails a limit of at most
−80 dB. Where a printed figure seems to sit on its limit, the card gives more decimals ("Limit check: THD+N, at most
−113.0 dB · graded L −112.999 dB, R −112.98 dB"). Some readings of other pages are still saved only as printed. Such a
reading is not judged when the limit lies within its rounding.

A range or a bound is judged whole. A reading shown as a range (−81.0 to −78.0 dB) passes only if the whole range
passes, and fails only if the whole range fails. If the limit lies inside the range, the reading is not judged, and
the cause says so ("IMD on L: the limit lies inside the range −81.0 to −78.0 dB"). This changes Three-tone, which
failed such a range in versions 0.49.0 to 0.51.0. A "<" bound under an "at most" limit passes. Above that limit it is
not judged. At or under an "at least" limit it fails.

Under the noise. A two-tone IMD under the noise (SMPTE, DIN, CCIF, Custom) is printed as "<" the level at which a
product would be seen, rounded up, and it is graded at that level. Before, the products table and the spectrum's
markers gave the noise itself, about 10 dB lower.

Both channels or no pass. A limit on both channels never passes on one channel's figure. A fail on either channel is a
fail. Otherwise, if a channel that the run measured has no figure, the run is Not judged, with the cause: "Limit not
judged: THD+N has no figure on R." Before, it showed a pass on the other channel. A channel that the run did not
measure plays no part.

A step with several levels. In a test sequence, a step that measures at several levels fails if any level fails.
Otherwise it is not judged if any level is not judged. It passes only if every level passes. A result that was cut
short is never graded.

One run, one account. The window, the API, the report and the CSV give a run the same verdict and the same cause. Each
says which limits the verdict was graded against: the limits saved with the run, or today's limits after Regrade
against current limits. A report or a CSV made while the page shows today's grading now carries today's verdict. The
list on the left and the run's card follow the page. A run's CSV has a new row, `verdict`.

**3. Small faults cured**

Old test files after a DAC setting changed. When you play the test files yourself, a set written before you changed
Generator level carries the same track numbers as the new set, so the run could take an old file for a new one. Each
signal's level is now compared with the pilot tone of its own file. The comparison is made only for a tone between 50
Hz and 5 kHz, and it takes the DAC's response as flat between the pilot tone and that tone. If an old file played, the
run stops, and so does a whole test sequence. Nothing of that signal is saved and nothing more is asked for: "The test
file played for two tones, 60 Hz and 7 kHz was written with other settings (−1 dBFS where the setting gives −7 dBFS).
The run was stopped. Write the test files again and play the new ones. Stop your player now." Sometimes the run cannot
tell: the two levels are less than 3 dB apart, the tone is far from the pilot, the pilot clipped, the file is DSD, or
only dither or word length changed. The checks then say so with the cause, and the readings stand.

The Spectrum view of a DAC's Intermodulation page. It drew three stems on a narrow scale. It now draws the measured
spectrum of each pair and of the multitone, with the axes, cursors and zoom of the analogue page. A pair's two tones
are marked, and so is each product that stands clear of the noise.

The unbalanced characterisation checks its cabling. As the balanced one does since 0.51.0, it now checks the cabling
before each step's readings, so a wrong cabling is found before minutes of tones are played into it. The sentences are
the same for both wirings: "No tone reached IN L. Check its cable.", "IN L is 3.2 dB low. Check its cable.", "IN R is
inverted. Check its cable and any adapter on it.", then "Nothing was saved for this step. Put the cables right, then
continue." An input that the check's tone overloads now fails the check ("An input is overloaded by the check's tone:
take out anything but the cables between the outputs and the inputs."). Before, a gain stage left in the loopback
passed. In demo mode the simulated bench of a characterisation has no attenuator, whatever the project declares.

Six points of the analogue pages.

- Level & distortion: cards hidden with Cards… stay hidden after a run, and the band and weighting menus of THD+N
  stay.
- Stepped frequency sweep: Spacing is off, with its cause, when an ISO list of frequencies is chosen.
- Output & input impedance and the Signal path page give one figure for the analyzer's input impedance.
- CMRR: the badge says Waiting for you while it waits for the rewiring, and the count is of the points measured.
- Data logging: Recalculate is off, with its cause, because these runs save readings and no recording.
- Signal generator: one progress bar, and one duration with one name.

The self-test. Three-tone has a step of its own on the analogue page and on a DAC's page.

**What does not change.** Every measurement, signal, setting and stored figure. A sequence run with every step ticked
saves the same runs with the same figures as 0.51.0. The Run sheet, the hookup confirmation, the stops at the bench,
every refusal that ends a sequence, and every ceiling. A run saved before this version shows the verdict that it was
saved with until you regrade it. Sequence files of earlier versions run every step, as before. With the cabling
check's own records left out, the unbalanced characterisation's stored record compares unchanged.

**Why.** The owner asked on 28 November for a page that shows where a sequence stands, lets steps be left out, lets
one step be ended without the run being lost, and rests a power amplifier by itself. It is item 5 of the agreed list.
Three-tone was built with stricter grading than the older readings had, and the older readings are now brought to the
same rule. The small faults were listed with versions 0.48.0 to 0.51.0.

**How far readings move.** No reading moves. A two-tone IMD order under the noise is printed up to 0.1 dB higher
(rounded up, not to the nearest), and a product under the noise about 10 dB higher in the products table (its
threshold, not the noise). In the power amplifier sequences, every step from Power bandwidth on is one step later,
because of the rest. Verdicts move only as described under 2. With the cabling check on, the simulated unbalanced
characterisation draws its noise afresh, because the check's records come first. Its figures then differ from the
stored ones only within that noise: gains by at most 0.025 dB, and the largest difference is 1.28 dB, on a third
harmonic 28 dB above the noise.

**What programs read now.** Sequences: each step carries `status`, `why`, `headline` and, where they apply,
`marginal`, `aborted`, `enabled`, `incomplete` and `ungraded`. A job carries `recipe.only`, `recipe.endedWhy`,
`progress.recipe.step`, `steps` and `status`, and `progress.rest` during a rest. `GET` and `PUT
/api/v1/recipes/{id}/steps` read and save the steps turned off. `POST /api/v1/recipes/{id}/run` takes `only`. `POST
/api/v1/jobs/{id}/abort-step` and `/skip-rest` are new. A step can be `{"meas": "rest", "seconds": 120}` and can
declare `usesPrevious`. New errors: 409 `all_steps_off`, `step_changed`, `not_running`, `not_resting`, `busy`.
Grading: `verdict` is null with `ungraded {L, R}` where a run is not judged (before, `verdict.pass` was true with
`verdict.unsure`). `GET /results/{m}` carries `gradedAgainst` (`saved` or `today`). A Level & distortion channel
carries `exact`, its figures as measured. DAC runs: `record.olderFiles`, the check `part.olderFiles` and the error
`dac_older_test_files`. A failed job carries its refusal's code as `errorCode`. No key is renamed. `docs/api.md` lists
every field.

**Checked.** Built and tested on the simulated analyzer and simulated DACs: no analyzer and no DAC was used, and the
first run of each part on real equipment is the owner's. The change was examined twice before release. The first
examination led to these corrections, among others: Abort this step no longer hides an input-limit trip or any other
fault; a bench instruction stays owed until you confirm it; the outputs are checked silent before the next step or a
rest; a range that its limit cuts is not judged, on every page; an old set of test files stops the run; the unbalanced
cabling check comes before the readings. The second examination led to these: a stop that failed is never taken for
silence; after an abort, the load and the wiring are each asked for again; an old set of test files ends a whole
sequence; a reading that is withheld is never graded; a narrow range is graded as a range; a step with several levels
passes only if every level passes; a result that was cut short is graded nowhere. The whole check then ran on the
branch: 10,293 tests passed and 13 failed, and all 13 parts of the window's self-test passed. Twelve of the 13
failures were of four kinds, each cured in one more commit: the key order of a new field in four built-in sequence
files; one reason sentence that used a phrase its guard forbids; and three tests whose expectations had not followed
the change (a help sentence, the self-test's list of DAC runs, and a digest that now leaves out the figures kept as
measured: the stored figures compare unchanged). The thirteenth is a layout test known to fail now and then, and it
passed when run again. After that commit, the test files concerned and the guard files (988 tests) and the sanity
suite passed; the whole check was not run a second time.

## Version 0.51.0, 21 December 2026: balanced inputs characterised for DAC runs; a DAC run works out the peak first

**What changed.** Two things. The analyzer can now be characterised for DAC measurements with balanced inputs, so a
DAC run with balanced inputs is judged against the analyzer's own figures. And a DAC run now works out, before each
signal plays, the peak voltage that the signal will put on the analyzer's inputs, and refuses the signal if that peak
would exceed the limit.

**1. The characterisation for balanced inputs**

Before, a DAC run with balanced inputs ran, but every result was marked "not judged". Now you choose Balanced inputs
under Characterise on the Analyzer page and press Characterise…. The sheet offers "For DAC measurements, balanced
inputs", with the baseline for analogue measurements and the same options as for unbalanced inputs.

What it measures. Every figure that the unbalanced procedure measures, by the same method, at 48, 96 and 192 kHz in
one run. With all four inputs shorted: each input range's noise and the power-line figure. On the balanced loopback
(OUT L+ to IN L+, OUT L− to IN L−, and the same for R): the harmonics of 997 Hz, the low-frequency second harmonic,
the modulation distortion, the range steps and how well they repeat, the close-in skirt and each input's clip point.
With the cables swapped left for right at the inputs: the difference between the two inputs. When ticked: the
sample-rate settling time, and the polarity with a dry cell on IN+. Part 1 of the 384 kHz check is measured on the
shorted inputs, as in an unbalanced run. The balanced baseline is measured on the same loopback in the same run.

Levels. The balanced outputs play half the voltage on each leg, in opposite polarity, so the input pair sees the level
asked for. Every tone reaches the inputs at the same level as in the unbalanced procedure, and each output leg plays 6
dB less than the unbalanced procedure's one leg. No tone across the inputs is louder than the unbalanced procedure's
loudest, +16.5 dBV. Because each leg plays less, the balanced procedure can also measure a few points near the tops of
the +12 and +18 dBV ranges that the unbalanced generator cannot play cleanly. So with balanced inputs THD+N at full
level is judged for a DAC output up to about +16 dBV (6.3 V RMS) when +16.5 dBV is chosen on the sheet, against about
+10 dBV (3.2 V RMS) with unbalanced inputs.

The cabling is checked. Before the balanced loopback is measured, and again before the swap is measured, the left
output pair and then the right output pair play alone at −8 dBV. The procedure checks that each tone arrives on the
right input, at the right level and in the right polarity, and that the other input stays quiet. If it finds a fault,
it saves nothing for that step, says what it found (for example "IN L reads 6 dB low: one of its two cables is off or
on the wrong connector") and asks for the cabling again. The same check runs before the settling-time part when that
part runs alone.

One record for each wiring. A run with balanced inputs is judged against the balanced record only, and a run with
unbalanced inputs against the unbalanced record only. The Analyzer page shows each wiring's own state for each sample
rate. The sheet's ticks and its estimate of the time come from the wiring you chose.

A note on unbalanced DAC outputs. An unbalanced DAC output connected to balanced inputs puts half its voltage on both
legs in common, which the balanced loopback does not. In such a run the analyzer's own second harmonic may be a little
higher than the record says. The help says so.

**2. A DAC run works out the peak before a signal plays**

Before, a DAC run was stopped only after the first record whose peak exceeded the limit. With test files that you play
yourself, your player then played on into the inputs until you stopped it.

What it does now. Before each signal plays, on every route (an audio device, test files that this computer plays, test
files that you play), the run multiplies the DAC's full-scale voltage by the signal's peak relative to full scale. If
the result is past 40.46 V peak (40 V and 0.1 dB, the point at which a record is stopped), the signal is not played
and the whole job ends, a test sequence included. Before the first signal plays, every signal of the run is judged, so
you are never asked to play half a set of files.

Which full-scale voltage. On each input, the larger of two figures: the maximum output that the DAC check measured,
and the figure that this run has measured so far (an earlier signal, or a test file's pilot tone). The pilot tone is
counted on both inputs, and each input's Probe / preamp gain is applied. The pilot tone's figure comes from the
pilot's own line at 997 Hz, so ultrasonic noise beside it does not raise the figure. A pilot tone that clips the input
range gives a lower bound for the full scale, but only when it clips on both polarities in most of its cycles; a
single transient gives none, and the run goes on as before. Where the run knows no figure yet (no saved DAC check, or
a DSD run before a pilot tone has been measured), nothing is refused on that ground, as before.

When a file has already started. A test file's own pilot tone can only be measured once the file is playing. If that
pilot shows a higher voltage than the DAC check did, this computer's player is stopped at once; if you play the files,
the run tells you to stop your player now. The inputs may then already have had more than the limit on them, so the
hookup confirmation is withdrawn and the input-limit warning is raised, exactly as after the existing stop.

A DAC check belongs to its input wiring. A check made with unbalanced inputs on one leg of a balanced DAC measures
half the voltage that balanced inputs then see. So a run with balanced inputs no longer uses a DAC check made with
unbalanced inputs, or the reverse: the DAC page says "Not checked as set up now" and the run asks you to run the DAC
check again. A check saved before this version counts as made with unbalanced inputs. A newer DAC check that failed,
with either wiring, still refuses the run, as before.

After a clipped record. Before, a signal that clipped the +24 dBV range or a lower one could hide a peak past the
limit from the stop. Now the next record after such a clip is always taken on a range that shows the limit (+30 dBV or
higher). Where the run's own next record is already on such a range, that record serves, at the moment the run would
have taken it. Otherwise a short record on +30 dBV comes first, and the wait for the input to settle starts again
after it. A signal that the audio-device route plays once between two pilot tones has ended when its record ends, so
no such record follows it, and a run that is not refused takes the same records as in 0.50.0.

The words. The refusal says the same thing in the window, the job, the log and the API (new error code
`dac_peak_over_limit`). For example: "The 997 Hz tone at −1 dBFS would put 45.2 V peak on IN L. The limit is 40 V
peak. The figure comes from the DAC's full-scale voltage as the DAC check of 21 Dec 2026, 14:05 measured it. Nothing
played. Lower the DAC's output level, or put an attenuator after the DAC and enter its loss under Probe / preamp gain
on the Signal path page. Then run the DAC check again."

**What does not change.** For unbalanced inputs: the characterisation's steps, prompts, levels and saved records, and
the judging of every DAC result, compared figure for figure with version 0.50.0 on a fixed simulated unit. The stop
after a record past the limit, on every route. The limit itself and every ceiling. The hookup confirmation of a
measurement run. A run that the prediction passes and that clips nowhere plays, measures and is stored exactly as
before.

**Why.** The owner has balanced cables now and wants DAC runs with balanced inputs judged. The check before a signal
plays was proposed with version 0.50.0, when the gap was found: a DAC with a large output could put more than the
limit on the inputs before anything stopped it.

**How far readings move.** No existing reading moves. A DAC run with balanced inputs, which was marked "not judged",
is judged once balanced inputs are characterised.

**What programs read now.** `POST /api/v1/analyzer/characterise` takes `wiring` ("unbalanced", the default, or
"balanced"); a balanced run's prompts have the steps `loopback-balanced`, `rate-wait-balanced` and `swap-balanced`.
`GET /api/v1/analyzer/characterisation` gives balanced inputs real states where it gave `notBuilt`. A DAC run's job
can end with `409 dac_peak_over_limit`. A saved DAC check records the input wiring. The command line's `characterise`
takes `--wiring`. `docs/api.md`, under "Since 0.51.0", has the details.

**Checked.** Built and tested on the simulated analyzer and simulated DACs: no analyzer and no DAC was used, and the
first run of each part on real equipment is the owner's. The change was examined twice before release. The first
examination found the balanced levels and the records right, and led to these corrections: a refusal that comes after
a file has started now withdraws the hookup confirmation and raises the warning, as the stop does; the pilot tone is
counted on both inputs; a pilot tone that clipped the input range no longer switches the prediction off; the larger of
the two full-scale figures is used; a DAC check belongs to its input wiring; the balanced cabling is checked before a
record is saved; the sheet's ticks come from the wiring chosen. The second examination led to these: the extra record
after a clip never delays a record that already shows the limit; the wait for the input to settle starts again after
that extra record; a newer DAC check that failed is not undone by an older pass made with the other wiring; a clipped
pilot tone gives a bound only when it truly clipped, and each input is learned on its own; the pilot tone's figure is
taken from its own line; two DSD figures were put right; the settling-time part, run alone, checks the balanced
cabling first and times only a tone that is there; and several sentences were made true. The whole check then found
one more fault, which was corrected: the extra record also followed a signal that had already ended (one played once
between two pilot tones), where it read only silence and changed the records of a run that is not refused. The whole
check ran on this version's code: 10,177 tests passed and one failed during the full run. It is a timing-dependent
test of the window that this change does not touch (a setting put back during a sweep's analysis), and it passed when
its file was run again alone. All 13 parts of the window's self-test passed.

## Version 0.50.0, 20 December 2026: three-tone intermodulation for a DAC project

**What changed.** A DAC project's Intermodulation run now plays the Three-tone signal that version 0.49.0 added for
analogue devices. It is one more fixed signal in a PCM run's set, played last, after the multitone.

The signal. Three equal sine tones whose peaks meet at −1 dBFS before dither, so each tone is at −10.54 dBFS and the
signal cannot clip. The pairs follow the same level rule. A new setting on the DAC page, Three-tone frequencies,
chooses the tones. The default is 9, 10.05 and 20 kHz, the analogue page's tones, from the in-band test that Robert
Cordell proposed in 1981; four of its low products fall on multiples of 50 Hz, so on 50 Hz mains they are marked. The
other choice is 8.6, 9.725 and 19.313 kHz: every tone is below 0.45 of a 44.1 kHz rate, and the low products (137,
988, 1125 and 2113 Hz) are at least 12 Hz from every multiple of 50 Hz and of 60 Hz. Each tone moves to a bin of the
signal's loop, by a few thousandths of a per cent, and the page gives the frequencies as played.

How it is read. The analogue page's own code reads it, on the DAC's own clock: the same 22 products of second and
third order, with the same exclusions (on a tone, on a tone's harmonic, beside another product, outside the band) and
the same four totals: Three-tone IMD, Second-order IMD, Third-order IMD and Triple beat. The reference is the RMS sum
of the three tones as measured, so a filter that lowers the upper tone lowers the reference with it. Each tone's level
is shown in dBFS where the run found the DAC's full scale on every channel, and in dBV where it did not. The cards,
the table, the spectrum and its markers all use that one scale. Products are counted up to the highest frequency the
capture can read, as for the other pairs on the page. For a 44.1 or 48 kHz file this includes the sum products above
half the DAC's rate; the products table says so. A product on an image of a tone is excluded, as one on a harmonic is.
A product on a mains multiple is read, counted and marked, and the run warns with the check Products clear of the
mains.

How it is shown. As the analogue Three-tone result is: four cards, each tone's level, and the products table with its
note. All ten cards of the page now show at once. A new view, Three-tone spectrum, draws the capture of the three
tones with each tone and product marked. Limits, the readings table, the CSV and the report take the new readings as
they take the pairs'. A limit grades a total shown as a range by its upper end, and every total by its unrounded
figure, as on the analogue page. A total whose range has no upper end is not judged against a maximum. Where a run
withholds the Three-tone readings, for example because the DAC's clock was steered during the run, the products table
and the markers give no figures either, and they say why.

Test files. A set of test files written before this version has no three-tone file. A run still plays that set and
reads everything else; the line under the cards, Not measured in this run, names Three-tone IMD and says to write the
test files again. Nothing forces new files. If Three-tone frequencies is changed after the test files were written and
the old files are then played by hand, the run gives no Three-tone figures and names no tone that was not played: it
says that the files hold the other set, and to write the test files again or to put the setting back. The run decides
this on each channel, at the frequencies its own clock gives. It says so only where the other set's three tones stand
out in the capture and the setting's three do not; in every other case it says that a tone was not found.

Help. The Three-tone help topic now says who Cordell is, names his paper and says what the test is for. The hints say
"the default tones" where they used the bare surname.

What does not change. Every other result of a DAC's Intermodulation run is the same as before, on the audio-device
route and the test-file route, including when the three tones are the loudest signal in the set. The new signal never
times the run's clock. A test-file run in which the earlier files were not heard is refused as before, before the new
file plays. The check that compares the two ways of timing the clock leaves the three tones out, as it leaves out the
multitone. The AES17 multitone stays as it was, and a DAC has no typed number of multitone tones. A DSD run has no
Three-tone: it plays AES17's two pairs alone, and the page says so. A stored run made before this version shows as it
did. The views Spectrum and Products, pair by pair, show what they showed. The inputs' protection treats the new
signal as it treats the pairs: the three peaks are added.

Two smaller changes. The warning of an analogue Three-tone run about a product on a mains multiple is now named as the
check Products clear of the mains; before, it showed as a note saved with the run. The check of a stream's continuity
in a DAC run now covers the record of the three tones too, and its words name it.

**Why.** The owner measures DACs above all, and 0.49.0 had Three-tone for analogue devices only. The second set of
tones exists because the published set puts its upper tone at 20 kHz, in the roll-off of a slow filter at 44.1 kHz,
and puts four products on multiples of 50 Hz.

**How far readings move.** No existing reading moves. Against a simulated DAC with a known polynomial nonlinearity,
every product and total agreed with an independent calculation within 0.003 dB, for both sets of tones.

**What programs read now.** New setting: `dac.threeTones`. The settings saved with every run, preset and template now
include it. A DAC's Intermodulation result gains the procedure `spectra.three_tone` with the readings `threeImd`,
`threeD2`, `threeD3`, `threeBeat` and `threeTone1` to `threeTone3`, and its record holds the products as an analogue
Three-tone result gives them. The page's presentation gains the cards, the table `products3`, `cardsMost` and the view
`three`. The run's checks can gain the warning `three.mains`. A set of test files written earlier gives `notInSet`,
and files that hold the other set of tones give `record.playedOther`. `POST /api/v1/export/png` takes the stimulus
`threetone` with the view `three`. `POST /api/v1/dac/testfiles` with `imd` now writes the `threetone` file last. No
existing key, value or CSV column changes. `docs/api.md`, under "Since 0.50.0", has the details.

**Checked.** Built and tested on the simulated analyzer and a simulated DAC: no analyzer and no DAC was used. The
products' levels were compared with an independent calculation for a DAC with known second- and third-order curvature,
for both sets of tones. The change was examined twice before release. The first examination found the signal, its
level and the analysis right, and led to these corrections: the check that compares two ways of timing the clock had
gained a line, and the run's clock could be timed on the new signal, either of which could change an existing result;
the detection threshold now counts both inputs; a total shown as a range is graded by its upper end; old test files
played after the setting changed are named as such instead of being read as noise; the second set of tones was
replaced by one that is clear of both 50 Hz and 60 Hz mains multiples; all four cards show; the spectrum view was
added. The second examination, after those corrections, led to these: every level of the signal is on one scale
(before, a tone's volts could be worked out against a different full scale from its dBFS figure); where a run
withholds the readings, the products table and the markers withhold their figures too; the picture export of the new
view works; the new signal never times the run's clock, and a test-file run that was refused before is refused still;
the decision that old files hold the other set is made on each channel, at the frequencies the run's clock gives, and
only when it is clear; a range without an upper end is not judged against a maximum; and four sentences were made
true. The whole check ran on this version's code: 10,074 tests passed and two failed during the full run. Both are
timing-dependent tests of the window that this change does not touch (the top bar's layout, and a setting put back
during a sweep's analysis), and both passed when their files were run again alone. All 13 parts of the window's
self-test passed.

## Version 0.49.0, 20 December 2026: three-tone intermodulation, and a multitone with a number of tones you type

**What changed.** Two additions to the Intermodulation page, for an analogue device driven by the analyzer's
generator. A DAC project's Intermodulation page is unchanged in this version; the same two things for a DAC come next.

Three-tone. A new IMD type plays three sine tones at once: by default 9 kHz, 10.05 kHz and 20 kHz, from R. Cordell's
in-band test (1981), whose main products fall near 1 kHz. You type the lower, middle and upper tone's frequencies, and
can set the middle and upper tones in dB against the lower one. The three tones' peaks add up to the peak of a sine at
the level you set, as for the page's other signals. The tones are typed in rising order, at least 9 FFT bins apart,
the lowest at 20 Hz or more and the highest below 0.45 of the sample rate; otherwise the run is refused before it
plays.

The products. Each second- and third-order product has a row of its own: its formula ("f3 − f2 − f1", where f1, f2 and
f3 are the lower, middle and upper tone), its group, its frequency, and its level in dB against the reference and in
dBV. A product that lands on a tone, on a harmonic of a tone, beside another second- or third-order product, or
outside the band cannot be read on its own: its row says why, and it is excluded from the totals. A product on a
multiple of the mains frequency is read and counted, as CCIF's 1 kHz product is; its row is marked and the run warns
that hum there would add to it. A product under the noise is shown as below the level at which it would have been
seen.

The results. Four cards: Three-tone IMD (every product read on its own), Second-order IMD, Third-order IMD (the triple
beats included) and Triple beat (f1 ± f2 ± f3 alone), in dB and per cent for each channel, with each tone's level
beside them. The totals add by power. The IMD limit grades Three-tone IMD, and a limit on a reading can grade any of
the four. The reference is the three tones together (their RMS sum, the default) or the loudest tone as played, chosen
under IMD reference. Maximum IMD order offers orders 2 and 3, or the second order alone.

Modes. Three-tone runs at one level or as a level sweep. The sweep shows the four totals, a Triple beat column in its
table and a triple-beat line on its graph, and its CSV has columns for the upper tone and the triple beat. A frequency
sweep is not offered, because three tones have no rule for moving across the band together.

Multitone. The new setting Multitone spacing has two choices: Tones per octave (as before, and the default) and Number
of tones. With Number of tones you type how many, from 2 to the most that fit: one in ten of the bins a tone may use,
which is 341 at 48 kHz on 32k points. More than that would leave too few gaps between the tones to read the
distortion. The tones are logarithmically spaced over the same band and placed by the same rules as before. If you ask
for more than fit, the run is refused before anything plays, and the refusal gives the most that fit and says that a
larger FFT size fits more. A preset, a template or a test-sequence step saved before this version that holds a
multitone still plays Tones per octave.

**Why.** The owner asked for three-tone intermodulation and for a number of multitone tones set freely, with Tones per
octave left as it is.

**How far readings move.** Not at all for anything that existed. Tones per octave plays, reads and stores what it did,
bit for bit, and every other IMD type is unchanged. The inputs' protection and the Generator level limit treat the new
signals as they treat every signal of several tones.

**What programs read now.** New settings `imd.tf1`, `imd.tf2`, `imd.tf3`, `imd.tl2`, `imd.tl3`, `imd.mtSpacing` and
`imd.mtCount`, and "Three-tone" as a value of `imd.std`; the settings saved with a run, a preset and a template
include the new keys. A three-tone result has `f3`, `tones3` and `refTone`, and for each channel `totals`, `beat`,
`tone3` and `refDb`; each product row also has `formula`, `cls`, `coeff`, `on`, `why`, `mains`, `hum` and `boundDbc`.
A typed multitone's result has `mtCount`; no other result gains a key. No existing key, value or CSV column changes. A
run refused before it plays answers `POST /api/v1/run` with 202 as before, and the job then fails with the refusal's
words (docs/api.md, "Since 0.49.0").

**Checked.** Built and tested on the simulated analyzer: no analyzer and no DAC was used. The products' levels were
compared with an independent calculation for a device with known second- and third-order curvature, with equal and
unequal tones: every product and total agreed within 0.1 dB. The change was examined twice before release. The first
examination found the 22 products and their sums right, and led to these corrections: products on mains multiples are
counted and marked (they had been left out, which removed the default tones' two main products on 50 Hz mains);
products that fall together are found in every case; the largest number of tones came down from 3411 to 341 at 48 kHz
on 32k points, because odd-order distortion could not be read with every place taken; a level sweep gained the triple
beat. The second examination, after those corrections, found no wrong figure and no existing IMD type changed. Four
small points from it were corrected: the lower tone cannot be typed under 20 Hz, a product just above the last mains
multiple read is marked, a multitone saved earlier is recognised however its type is written, and four sentences. The
whole check ran on this version's code: 9,974 tests passed and one failed, because its record of the settings' schema
did not yet name the new IMD type. That record was brought up to date and the test passes. All 13 parts of the
window's self-test passed.

## Version 0.48.0, 20 December 2026: the analogue measurement pages, for a first-time reader

**What changed.** Words and names, on the sixteen analogue measurement pages. Sixteen readers who had never seen the
program read pictures of the window, and this version rewrites what they found unclear, untrue or contradictory there.
It is the last of these wording builds.

Names. Thirteen results and views have the names decided on 19 December 2026: THD+N breakdown, Parallel capacitance
(Cp), Fitted signal and residual, Multitone TD, Wideband residual, Transient duration, Ramp asymmetry, Measured
carrier frequency, Sidebands, AM component, FM component, DC span and Settling time (1 %). "External gain" is called
by the setting's name, DUT gain, in graph notes, cards, reports and the CSV. The help names the Generator level limit
where it said "the ceiling".

Level & distortion. Crosstalk has an (i) of its own. SNR method's hover and (i) cover both choices. Next run, the
page's line and the hookup sheet's line give the frequency as it plays after Round to FFT bin ("1000.12 Hz"). Next run
says "unweighted" when nothing weights the reading, and "through your curve" when only a user curve does. The THD+N
(i) names Measurement bandwidth and Weighting. The group of harmonics is explained, and Gain and Gain matching say
"phase" beside their angle.

Noise & hum. The spectrum's and the spurs' (i) say what a page with no tone shows. The mains hint says which lines the
hum card counts: "the multiples of 60 Hz, up to 3 kHz, that stand clear of the noise". Input termination says
"terminated" and "a noise reading".

The sweeps. Best THD+N's (i) gives the card's own rule: the second and third harmonics both in the band. Worst THD+N's
(i) says that a level sweep's card is taken over the levels the limit grades. Crosstalk sweep's row for the undriven
input says "Left on the analyzer's silent output, 100 Ω a leg", which is how the run is wired and what the page's (i)
already said; it had said "Shorted or terminated at the device". The Guide's first step says to wire it as the Hookup
section shows.

Output & input impedance. A load of 0 is shown as "not entered" where Open-circuit measurement is Off, since the run
is then refused, and as "no load" only where a pass with none is allowed. The empty graph says "The next run plays up
to 15 tones." and where its end results are given. Impedance measured's hover and (i) cover both choices.

The other pages. CMRR's time pill says "≈ 27.1 s + rewiring". Square & triangle response's Level control has an (i) in
peak to peak. IMD names the low tone's choice as its button does ("Away from mains"). Maximum output's Start and Stop
generator level have an (i) of their own, and its search line says "3 dB steps, then halving to 0.1 dB where the
target was crossed". Signal generator's level, phase and duration each have their own hover and (i). Switching
transients says that it listens to the end of a whole block. Wow & flutter's run line says "listened for 3150 Hz". The
Impedance page gives its level at OUT L, before the series resistor, and Next run names the one output it plays.

Two small corrections came with the words. A limit saved on a row under a renamed result still finds its row. The
window now moves a tone onto the same FFT bin as the analyzer plays, when the tone lies exactly half way between two
bins too; before, the frequency shown in a hint could differ from the one played in that case.

**Why.** The owner, 16 to 19 December 2026: "No reader should see conflicting info.", and the window should be
"crystal clear to someone who knows his way around an audio analyzer, with enough help for someone who is less savvy."

**How far readings move.** Not at all. No reading, stored figure, verdict, CSV column, file form or rule changes. The
hookup sheets' tick sentences, leads and keys, and the refusals' conditions and figures, are unchanged. No cabling
changes. Runs saved earlier show the new names; what they stored is not rewritten.

**What programs read now.** The names of the thirteen results and views in presentations and in the CSV's text column;
the CSV's readings at full precision keep each row's former key. "DUT gain" where notes and labels said "external
gain". The words of a few help topics, and six new topics, which the settings' schema now names as the `topic` of
eight settings (docs/api.md, "Since 0.48.0"). No route, member, key, code or stored value changed.

**Checked.** Built and tested on the simulated analyzer: no analyzer and no DAC was used. The whole check ran on this
version's code: 9,903 tests passed and five failed, each because its expectation still held a name that this version
changes. Those five were moved to the new names and pass, and all 13 parts of the window's self-test passed. The
change was examined once for anything other than words: no tick sentence, lead, refusal or stored form was found
changed. Seventeen points were corrected before release: renames that were not carried through everywhere, among them
the saved limit above, and new sentences that were not exactly true of the program.

## Version 0.47.0, 20 December 2026: the Analyzer page, for a first-time reader

**What changed.** Words only, on the Analyzer page: the connection, the sample rate, the characterisation card and its
sheet, the 384 kHz check, and the two results dialogs. Sixteen readers who had never seen the program read pictures of
the window, and this version rewrites what they found unclear, untrue or contradictory there.

Connection. With no analyzer connected, the two buttons say what they open: "Connect the QA403" and "Connect in demo
mode". Their hovers say that the first turns Demo mode off and the second turns it on. The panel's badge says "Not
connected", as the top bar does.

Sample rate. Each rate says how far its measurements reach: "Measurements reach 21.6 kHz: the audio band." (43.2, 86.4
and 172.8 kHz for the others). Sample-rate settling time set to Measured now says what it waits: "Waits 45 s. Once a
script has timed this unit's own settling, it waits 1.5 × that time at the rate in use, at least 45 s." In demo mode
it says "Not used in demo mode: the simulated analyzer settles at once.", which is what the program does. The
front-panel lights' (i) has a hover of its own.

The characterisation card. The 384 kHz line says where each part of the check runs: part 1 is a tick in Characterise…,
part 2 runs from the 384 kHz check on the Analyzer page. Once both parts have passed it says that 384 kHz can be
chosen in the sample-rate bar, and that DAC results captured there are not judged. A rate that is out of date says
that DAC results at that rate are not judged until it is characterised again. Balanced inputs for DAC measurements say
that their results are shown but not judged. A flagged baseline says that its noise or distortion failed its limit or
a healthy analyzer's figures, and that analogue results are still set against it. What a characterisation did not
measure says how to add it: "Not measured: levels above 0 dBV, and channel polarity. In Characterise…, choose a louder
level and tick Polarity to measure them." The line of what would be replaced begins "As first ticked, Characterise…
replaces:", since the sheet's ticks can still change it. The card says that a project can be made without the
characterisation, but that DAC results are judged only against it. The baseline's (i) says how Characterise… and the
Check the analyzer sequence share it: either replaces what was saved for that rate and wiring.

The sheet. Its time line says "Every part but the 384 kHz check is saved for each of 48, 96 and 192 kHz", and, where
no wait follows a change of rate, says so, with the cause where it is demo mode or Sample-rate settling time set to
Don't wait. A wait under a minute is given in seconds. A level above the project's limit is named with the limit:
"+10.0 dBV and +16.5 dBV are above this project's Generator level limit, 0 dBV." The baseline's wiring switch has a
visible label. The polarity option is "Polarity, with a 1.5 V dry cell", and says that polarity becomes absolute once
both inputs pass. The settling-time option says that it saves its times with the characterisation. Start and Cancel
stay in view while the sheet scrolls, as Close and Export CSV… do in the two results dialogs.

The 384 kHz check. Its panel and its results say "384 kHz · capture only can be chosen in the sample-rate bar" or "is
greyed out in the sample-rate bar", as the bar says it. Each part's button names its part: "Run part 1", "Run part 2
again". Differences say "minus", and the help says they are worked out before rounding. The largest line's hint reads
"Largest line, 20 kHz to 192 kHz, re the range's full scale.", its help says that with nothing standing out it is the
noise's highest point, and its column is headed "Frequency and range"; the true rate is called a coarse guard, with
its column headed "Uncertainty".

Characterisation results. The channel difference says "(L−R)" for its level and its phase. The gain step is "the next
range up minus this range, for the same tone, the mean of the channels measured". Range steps above the level played
are listed as "tried with a quieter tone instead". The figures the tables do not show are named under "Not read, and
why". The generator's own limit reads "Nothing: the generator cannot play these tones cleanly or loudly enough.", with
what stands in: the nearest harmonics measured, as context only, and for a clip point not reached its starting value.

**Why.** The owner, 16 to 19 December 2026: "No reader should see conflicting info.", and the window should be
"crystal clear to someone who knows his way around an audio analyzer, with enough help for someone who is less savvy."

**How far readings move.** Not at all. No reading, stored figure, verdict, CSV column, file form or rule changes. The
hookup sheets' tick sentences and leads, and the cabling each step asks for, are unchanged. The characterisation's
ending, which the log keeps, is unchanged.

**What programs read now.** The words of the characterisation's `GET /api/v1/analyzer/characterisation` (a flagged
baseline, the skipped line, the not-read table, the sheet's levels and options), of `GET /api/v1/analyzer/check384`
(part 1's hint, the figure hints, one line of what is not measured and the CSV row that repeats it, the passed case's
why). A part of the 384 kHz check saved earlier keeps its own copy of the earlier line, which nothing reads: the
window and the CSV give today's list. The words of a few help topics changed too. No route, member, key, code or
stored value changed (docs/api.md, "Since 0.47.0").

**Checked.** Built and tested on the simulated analyzer: no analyzer and no DAC was used. The whole check passed on
this version's code: 9,906 tests, none failed, and all 13 parts of the window's self-test. The change was examined
once for anything other than words: no tick sentence, cabling step, rule or stored form was found changed, and ten new
sentences that were not exactly true of the program were corrected before release.

## Version 0.46.0, 20 December 2026: the parts the measurement pages share, for a first-time reader

**What changed.** Words only, in the parts every measurement page shares: Continuous mode, the run history, the load
fields, Limits, the report dialog, the generator and input panels, and Test sequences. Sixteen readers who had never
seen the program read pictures of the window, and this version rewrites what they found unclear, untrue or
contradictory in those parts.

Continuous mode. The warning about lost data counts the times data was lost, gives both causes (the Mac fell behind
the analyzer, or the stream to its outputs had a gap) and says what follows: "Lost blocks are left out of the average,
and a gap in the output stream starts the average again. Runs made with Continuous off are not affected." The Run
history's (i) says that a run made with Run is saved, that a page which runs again and again until stopped saves its
last pass by itself, and that a continuous reading is saved only when you press Save.

Run history and comparing runs. Runs side by side names its runs and says which is subtracted from which: "2 runs:
r0003 laid over the graph, then this run, r0004, each as it was measured · change: r0004 minus r0003". Its (i) now
says what the window does: the table shows each run as measured while the page shows its run as measured, and
recalculated after Recalculate. An overlay of the run that the page now shows says "now shown". Recalculate's hover
reads "Analyse its recording again with today's settings and limits". All measurements has a hover.

Load fields. The load's power rating and the divider's voltage rating say "above" and "exceed" where they said
"beyond" and "pass", in short sentences: "A level set at the output above 4.00 V RMS is refused. A sweep stops before
a step that would exceed it, or right after one that does." The tolerance reads "±5 % on the load makes the output
power uncertain by ±0.21 dB." Remove's hover says that it takes the load off the saved list.

Limits. Under each page's limit a line says which way passes: "A run passes at or below this." Limits on other
readings says "Any result of this measurement can be given a minimum, a maximum or both." and "The run fails if any
limit fails." The navigator's Pass or Fail says in its hover whose verdict it is.

Report. The choices say what the program has done since 0.44.0: "As the window shows them now" gives a run as measured
unless its page shows it recalculated. The runs to choose are "The run each page shows" and "The newest run of each
measurement", and a sequence run is named by its sequence. The cover names the project, "marginal" is explained as a
pass close to its limit, the full record says what it adds, and the graphs of a run with several tones say which runs
have them.

Generator and input panels. The Signal source (i) explains all four choices. In a loopback project, Level control says
that the level is the one that reaches the analyzer's inputs through the cables. The input range's note calls its
level "the signal expected at the inputs". On Maximum output, a swept IMD and the Stepped level sweep, the Generator
output line begins "Up to".

Test sequences. A sequence's tally counts the steps that ran without a grade: "1 passed, 0 failed, 1 not graded". The
cards name the figure a level is held to where they said "the ceiling": 0 dBV for a level set at the device's input,
and "the Generator level limit (0 dBV)" for one set at its output. A sequence that cannot run in this project says
what to set: "Needs a device: set Test configuration to DUT on the Project page". In the navigator, a sequence's hover
says that a click opens it and plays nothing. On that page the top bar's Run says that each sequence has its own Run.
In the sequence editor the step name has a label above its box, the Limit line says which way passes, "Before it
starts" says that its text is shown with a Done tick when you press Run, and an empty load box shows "No change".

**Why.** The owner, 16 to 19 December 2026: "No reader should see conflicting info.", and the window should be
"crystal clear to someone who knows his way around an audio analyzer, with enough help for someone who is less savvy."

**How far readings move.** Not at all. No reading, stored figure, verdict, CSV column, file form or rule changes. The
saved fixtures' presentation and CSV did not move. The hookup check's tick sentences are unchanged.

**What programs read now.** The words of six help topics from `GET /api/v1/help`: Run history, Runs side by side,
Reports, Limits on other readings, Signal source and The most a divider takes. No route, member, key, code or stored
value changed (docs/api.md, "Since 0.46.0").

**Checked.** Built and tested on the simulated analyzer: no analyzer and no DAC was used. The whole check passed on
this version's code: 9,905 tests, of which one that depends on timing failed in the run and passed when run again by
itself, and all 13 parts of the window's self-test. The change was examined once for anything other than words: no
control, rule or test was found changed, and eight new sentences that were not exactly true of the program were
corrected before release.

## Version 0.45.0, 19 December 2026: a quiet first reading on the pages that play with no probe

**What changed.** Four pages play at the generator level you enter without measuring the device's gain first: Signal
generator, Data logging with its tone, Wow & flutter with the analyzer as the source, and the Impedance page. Until
now nothing told Timbrescope, before that level played, how much of the signal would reach either input, so an input
could be driven past its limit (±40 V peak, DC included) before the analyzer's own stop reacted. These four pages now
take a quiet first reading. Timbrescope first takes a short silent reading of what is already on each input. Then the
same signal plays 40 dB lower, with both inputs on their top range, and Timbrescope works out from what each input
reads how much it would get at the full level. If either input would get more than 40 V peak, or a reading cannot be
used, the run is refused and nothing louder is played.

The figure is a prediction, and it rests on three assumptions. The device behaves linearly between the quiet level and
the full level. Nothing else reaches the inputs at or right beside the signal's frequencies. The device answers within
118 ms. Outside these assumptions the analyzer's own stop, which silences the outputs once an input reads past 40 V,
is still the protection.

How the figure is made. For a sine, two tones or an AM tone, each tone is measured and scaled up by the rise in level,
the tones are added as if their peaks met, and hum or noise on the input is counted once at its own peak. These
signals are read for at least two of their slowest cycles, and for longer while the reading is unclear or still
changing. The start and the end of the signal are checked too: if the device answers the signal starting or stopping
with more than its steady level, the figure is based on that larger answer. Every other signal is played once in full
at the lower level. Where its tones can be picked out, as for a square wave, most FM tones or a WAVE file of a few
tones, they are scaled up together and hum is still counted once. Where they cannot, as for noise, a burst, most music
files and the impedance sweep, the recording is judged by its own peak, scaled up, with what the silent reading found
added, because hum or noise can cancel part of a crest. Peaks between samples are counted. The figure is in volts at
the analyzer's inputs, so an entered Probe / preamp gain plays no part in it.

What a refusal says: "The Signal generator at 0 dBV would put about 56.6 V peak on IN R. The limit is 40 V peak. Lower
the level, or fit a divider before IN R and enter its gain as Probe / preamp gain on the Signal path page. Nothing
louder than the quiet first reading was played." A reading that is missing, cut short, not finite, or made at another
sample rate or input range counts as unknown, never as safe: "Timbrescope could not measure the level at IN R, so it
cannot tell how much the test signal would put on that input. Nothing louder than the quiet first reading was played."
If the quiet first reading itself overloads an input, the message says so.

What stays as it was. Anything the run would have refused before playing is still refused first, with nothing played:
the ceiling, an output range that cannot play the level, a loop too short to play, and Data logging's limit from the
entered gains and the load's power rating. The quiet first reading plays nothing where the run plays nothing (Data
logging's Listen, an outside source, a DAC as the source). It needs a confirmed hookup as the run does, never plays
above the level asked for, and leaves no trace in what the run saves. In Data logging's Manual trigger mode each
reading has its own quiet first reading; a reading it refuses ends the run as Stop would at that moment, so the
readings before it are saved with the reason.

Not covered, and so left to the analyzer's own stop: live mode at a generator level; the first block of a sweep or
search set at the generator; a foreign signal at or within about a bin of a test frequency; a device that distorts
strongly; two outputs whose signals cancel at one input; DC; a device that answers later than 118 ms. The figure
relies on the analyzer's calibration between its ranges, and its own error is within the 0.1 dB tolerance of the
analyzer's stop. A part of a file's signal more than 100 dB below its strongest part is not counted on its own. At the
start and end of a steady signal, hum or noise that hides a crest can hide a larger answer than the check on the start
and end allows for.

What it costs. A start takes longer: about 1.1 s for a steady tone, about 1.6 s for noise, about 3.7 s for the
impedance sweep or a long square wave, and a WAVE file's own length for a file. Tones whose frequencies are
harmonically related are charged as if their peaks met, as 0.42.0's check charges them. A signal judged by its peak
has hum and noise scaled up with it, so about 0.2 V of hum alone refuses such a run, and a burst that puts 36 V on an
input with 30 mV of hum is refused at 42.1 V.

Run's hover, the Guide's steps and the hint under the generator level on each of the four pages say that a quiet first
reading comes first. "Quiet first reading" is on the list of names, and the help has a topic of that name.

**Why.** The owner decided it on 19 December: 0.42.0 left these four pages with no check of either input before they
play.

**How far readings move.** No reading moves. A run in which both inputs stay within the limit plays exactly what
0.44.0 played, on the same ranges, after the quiet first reading, and nothing measured, judged or saved changes. With
the check switched off in a test, each page plays what 0.44.0 played, buffer for buffer. Refused now, where 0.44.0
played until the analyzer's stop: a run in which either input would get more than 40 V peak. On the simulated analyzer
an input at 39.6 V peak plays and one at 40.4 V peak is refused, on each of the four pages.

**What programs read now.** The words of a refused job's `error`; a progress line while the quiet first reading plays;
`hand.held` on a Data logging run by hand that the check ended (docs/api.md, "Since 0.45.0"). No route or setting
changes.

**Checked.** Everything ran on the simulated analyzer; no real analyzer has taken a quiet first reading yet. The whole
check passed on this version's code: 9,904 tests, none failed, and all 13 parts of the window's self-test. The check
was examined twice against its rules, once after the build and once after its corrections, and each point raised was
cured with a test that failed before its cure, with the cases' own figures in volts. With the check switched off, what
the four pages play was compared with a recording made from 0.44.0's code, buffer for buffer, and is the same.

## Version 0.44.0, 19 December 2026: five agreed changes to how the window behaves

**What changed.** Five changes the owner agreed on 18 and 19 December, each small and separate.

384 kHz is a choice in the sample-rate bar. The Analyzer page's rate bar has a fourth choice, "384 kHz · capture
only", on a line of its own under the other three. It replaces the separate Off/On switch. The choice is always shown.
Until both parts of this analyzer's 384 kHz check have passed it is greyed out, and a sentence under the bar says why,
with "Go to the 384 kHz check" beside it. When 384 kHz may be used has not changed: the choice can be made in exactly
the cases in which the switch could be turned on, and the analyzer still never plays at that rate. Choosing 48, 96 or
192 kHz now turns 384 kHz capture off with the rate. Undo, Redo and Put back to 384 kHz turn it on with the rate, and
are refused where the choice is greyed out. A project saved at 384 kHz opens with 384 kHz chosen. A project saved by
an earlier version with the switch on at a lower rate opens at that lower rate.

"Characterise…" starts at the project's own wiring. The choice between Unbalanced inputs and Balanced inputs starts at
the open project's input wiring, as Signal path sets it, and at Unbalanced inputs when no project is open. A choice
you make stays until the window is closed. Nothing else about the characterisation has changed.

A run's verdict is the one saved with it. A run's page, its graph, its Limits card, its card in the run history, the
navigator, its CSV and a report show the Pass or Fail the run was given when it was measured, whatever the limits are
now. A run saved with Limits off shows no Pass or Fail anywhere, also after Limits are turned on. A limit or curve set
since then says "not in its saved verdict". To see a run against today's limits, press "Regrade against current
limits" on its page. The page and the graph then say "Graded against today's limits", and "Show the saved verdict"
brings the saved one back. A regrade is never saved. It ends when you open another run, recalculate, or change the
project. Where a Noise & hum run was graded by another rule than today's, the regrade is refused and says that
Recalculate is needed. Recalculate still analyses a run again under today's settings and limits, and says so. A
sequence's stored step verdicts are untouched.

The two DAC sequences ask for the warm-up time. "DAC: AES17" and "DAC: DSD" open with the warm-up step. Beside its
Done tick there is a "Warm-up time" box, in minutes, while the setting is not entered, and the time with "Change" once
it is. The entry is saved as you make it. It is optional: left empty, the sequence runs and its results carry the note
that they depart from AES17 there. The program never fills it in.

A DAC page shows the DAC's own cards before its first run. On a project whose signal source is a DAC, Level &
distortion, Noise & hum, Intermodulation, Data logging and the four pages only a DAC plays show, before their first
run, the cards a DAC run of that page gives, empty and marked "Not run yet" or "Not run yet · the DAC check comes
first". Level & distortion also shows the DAC run's graph views, greyed until there is a run. An analogue project's
pages are unchanged.

The hookup sheet. If you press Cancel in the moment after Confirm, while the confirmation is still being sent, nothing
starts. Earlier versions could start the run all the same. The ticks, the sentences beside them, when the sheet
appears and what a run needs are unchanged.

**Why.** Each of these was a question a first-time reader's pass left open: a rate that was offered by a switch beside
the bar, a characterisation that began at a wiring the project does not use, a run whose Pass or Fail could differ
between its page and its card, two sequences that asked for a warm-up and recorded none, and DAC pages that showed an
amplifier's cards until their first run.

**How far readings move.** No reading, stored figure or file form changes, and nothing stored is rewritten. What a
saved run shows can differ in two ways. A run whose limits were changed after it was measured shows its saved Pass or
Fail until you ask for a regrade; 0.43.0 graded the run on show against today's limits. A report "as the window shows
each run" gives a run that is not on show as measured, with its saved verdict; 0.43.0 recalculated it under today's
settings and limits. A run recalculated by request is said so, in its line and in the report's tally.

**What programs read now.** See "Since 0.44.0" in docs/api.md. A change of `analyzer.rate` to 48000, 96000 or 192000
that leaves `analyzer.capture384` out sets it "Off"; a rate of 384000 with capture off is refused as before. `POST
/results/{m}/analysis` takes `regrade` with `run`, the run it is for: 400 without `run`, 409 `not_on_show` for a run
that is not on show, 409 `regrade_needs_recalculate` where the saved grade is of another kind. `gradedNow` is true
only after a regrade. A run shown as measured gives its saved verdict, with `gradedWith` for the curve it was graded
against. `GET /results/{m}/readings` carries `analysis` and `gradedNow`; `GET /runs/{id}/results` carries `analysis`;
a report's grades carry `basis`. A run's CSV is as measured by default. `GET /results/{m}` on a DAC project before a
first run carries `planned`. The two built-in DAC sequences carry `beforeAsks`.

**Checked.** Everything ran on the simulated analyzer. The whole check passed on this version's code: 9,742 tests,
none failed, and all 13 parts of the window's self-test. The changes were examined twice against the five requests,
once after the build and once after its corrections, and each point raised was cured with a test that failed before
its cure. The refusal of 384 kHz was compared with 0.43.0's and is the same. Not checked on hardware: the 384 kHz
choice on an analyzer whose check has passed, and the two DAC sequences with a real DAC.

## Version 0.43.0, 19 December 2026: the wording and names the owner decided

**What changed.** This version puts in a set of sentences and names that the owner decided, some himself and some on
the advice of two outside engineers. No reading, stored figure, verdict, CSV column, file form or rule changes.

The hookup check. A loopback project no longer asks you to tick sentences about a device. Its first tick says "this
project is a loopback check, no device", and one tick lists the cables as the hookup drawing shows them; for a
balanced loopback it reads "OUT L+ to IN L+, OUT L- to IN L-, OUT R+ to IN R+, OUT R- to IN R-: four cables, each
output leg to the input leg of the same name." Unbalanced and one-channel loopbacks also name the outputs left
unconnected and the 50 ohm terminators. For a balanced device the tick reads "The device's outputs go across IN L+ and
IN L−, and IN R+ and IN R−: hot (+) to IN+, cold (−, or return if unbalanced) to IN−, with no terminators on connected
inputs." The tick about unused inputs reads "Any unused input pair is terminated on both legs; nothing but the device
is connected to an output.", and the Signal path panel says the same. For a DAC: "Nothing else is on the DAC's
outputs: no amplifier, loudspeakers or headphones (only the analyzer's inputs)."; its volume tick names only the
computer's volume when the DAC is set to "No volume control". Which ticks a hookup shows, the lead, the key that
identifies a confirmed hookup and what a run needs are unchanged; a loopback has one tick fewer because two became
one.

Names. Live mode is called Continuous wherever you read it: the window, the Guide and the help. The setting "Live
settling time" is "Continuous mode settling time", and the analyzer indicator says "Connected". "Template" is the
whole project's settings (Save template, Export template…, Import template…); "Preset" is one measurement page's
settings under a name. A reading that belongs to both channels together is marked "Both" (it was "LR"). "Burst
squashed by" is "Burst compression", and "The two peaks" is "Peak asymmetry". The DAC check "Word-length reduction"
keeps its name, and its good outcome reads "No rounding detected · confirmed" (with the width where it is known).
"Lowest THD+N" stays as it is.

The help's examples no longer use a loudspeaker's distance, acoustic Doppler, loudspeaker crossovers, rooms or hearing
aids; they use filters, DACs and amplifiers. NOTICE.md says how audio is played to a device (Core Audio, no
third-party package). The README and docs/testing.md give the release check's measured time, about 50 minutes.

**Why.** The owner's answers of 18 and 19 December 2026 to the open questions, and the advice he delegated: one name
for one thing, hookup sentences that are true for the hookup shown, and industry terms kept.

**How far readings move.** Not at all. Every saved fixture's presentation and CSV was compared with 0.42.0's: only
words differ, and no number, flag or column moved. Sentences that earlier versions stored in runs and logs are shown
in today's words; nothing stored is rewritten, and nothing you typed (a name, a note, a file name) is reworded.
Recalculating an older run does not report a difference for a changed word.

**What programs read now.** The text of the hookup's `checks`, and one tick fewer for a loopback; the words of
messages, alerts, log lines and card names that said "live", "LR" or the two old result names; the CSV still answers
to the old name of "Burst compression". No route, member, code or stored value was renamed: the API keeps `live`, and
the export file is still `setup.qa403setup.json` (docs/api.md, "Since 0.43.0").

**Checked.** The whole check ran on the release's code before its last change, which touches tests only: 9702 tests
passed and 13 of 13 self-test shards; six failed. Five of them still expected the earlier words (a card's channel mark
"LR", and a one-channel loopback's hookup sentences) and were brought to this version's; the sixth is a timing test
that is known to fail now and then. Their four files were then run again and passed (115 tests). The hookup check's
tick sentences were compared one by one with the wording decided. Built and tested on the simulated analyzer: no
analyzer and no device was used.

## Version 0.42.0, 18 December 2026: the idle input is checked before a level is raised

**What changed.** When you set a level at the device's output and only one channel plays, Timbrescope used to raise
the drive by looking at the playing channel's input alone (except on Square & triangle response, which 0.41.0 cured).
An input that was not playing but received more signal than the playing one could be driven past the input limit (±40
V peak, DC included) before the driver's own stop reacted. Examples are a bridged or split output, a path with more
gain to that input, or a preamp before it. On the simulated analyzer, Level & distortion at 20 V RMS with IN R wired
across both legs of the left output put 56.6 V peak on IN R.

Timbrescope now checks the idle input before it plays any level louder than the last one. The check applies to the
probe's next step, to setting the level and trimming it (Level & distortion, Frequency response, Stepped frequency
sweep, Crosstalk sweep, Output & input impedance and live mode), to each move of the Careful approach, to the loudest
end of an inverse-RIAA sweep, to every acquisition of a Stepped level sweep, to every step of IMD, to each trial of
the Maximum output searches, and to the second pass of Output & input impedance before the load is changed. If the
next level would exceed the limit, the run is refused, or a sweep or search ends at the level it reached and saves
what it measured. The message names the input and gives the figure, for example: "20 V RMS at the device's output
would put about 56.6 V peak on IN R. The limit is 40 V peak. OUT R is off, but the signal still reaches IN R."

The check is a prediction, and it rests on two assumptions. The first is that the device's path to the idle input
behaves the same at the next level as at the last one. The second is that nothing else is connected to that input at
or right beside the test signal's frequencies. Within those assumptions the predicted figure is never below the true
peak: it scales the test signal's part by the rise in level, takes every tone of a multi-tone signal as if all peaks
coincided, judges bursts and other non-steady signals by the recording's own peak, estimates peaks between samples,
and adds everything else on that input once. Outside those assumptions the driver's stop remains the protection, as
before.

A reading that cannot be used (empty, truncated or not finite) counts as unknown: the level is not raised, and the
message names the input. A run that this check cuts short is saved without a verdict, and a test sequence set to stop
at a failed step stops there.

Nothing is relaxed. The existing checks and the quiet probe are exactly as in 0.41.0, and with the new check switched
off a run plays the same levels on the same ranges as 0.41.0.

**Why.** Found when 0.41.0's input protection was examined before release, and shown on the simulated analyzer.

**How far readings move.** No reading moves. A run in which both inputs stay within the limit plays as in 0.41.0; the
stored and presented fixture tables are unchanged. Refused or ended now where 0.41.0 played until the driver's stop: a
run in which the idle input would exceed 40 V peak. With IN R bridged, a 1 dB move plays until IN R reads 35.7 V and
the next move is refused; at 12 V RMS (33.9 V on IN R) everything plays as before.

**Not covered.** In these cases the driver's stop is still the only protection: a foreign signal at or within about a
bin of a test frequency, which can hide part of the test signal; a path whose gain to the idle input changes with
frequency (an inverse-RIAA sweep beyond its 1 kHz gain, the later steps of a Stepped frequency sweep, the first block
of IMD, the next frequency of a Maximum output search) or that distorts strongly; measurements that play at a
generator level without a probe (Signal generator, Data logging, Wow & flutter, the impedance jig, live mode at a
generator level); two outputs whose signals cancel at one input; DC. The check can also stop a safe run early:
multi-tone signals stop sooner because their peaks are assumed to coincide, and with a very large rise from the quiet
probe (80 dB) about 4 mV of hum beside the test frequency is enough to refuse a level. A safe run with unequal Probe /
preamp gains is still refused by the existing pre-check; that needs a build of its own.

**What programs read now.** The words of a refused job's `error` and of `live.error`; a sweep's `stopped`, with
`heldShort` true where this check ended it; Maximum output's `stops` entry "unplayed" with the input and figure; no
verdict on a run cut short (docs/api.md, "Since 0.42.0"). `qa403/` is unchanged.

**Checked.** The whole check ran on the release's code: 9703 tests passed and 13 of 13 self-test shards; one test
failed, a timing test of the stepped sweeps' page that is known to fail now and then, and its file passed when run
again on its own. The change was examined three times before release, and each fault found was cured with a test that
fails without the cure. Built and tested on the simulated analyzer: no analyzer and no device was used.

## Version 0.41.0, 18 December 2026: the inputs' protection with a gain before them, and no trip of the line unsaid

**What changed.** Faults in how the program applies its line at the analyzer's inputs (±40 V peak, DC included) were
cured. Every refusal, warning and automatic range that this version touches takes the exact figure at the analyzer's
inputs, each input with its own Probe / preamp gain. It is stricter than 0.40.0 behind a preamp, and behind a divider
it no longer refuses voltages the inputs take.

Square & triangle response with a Probe / preamp gain entered: the flat top's peak held against the 40 V line and used
to pick the automatic input range is worked out at the analyzer's inputs. With the device's gain not yet known it was
taken in volts at the device, too small by a preamp's gain and too large by a divider's: a +10 or +20 dB preamp let a
30 V flat top through as 9.5 V. With the gain known the range counted the gain before the inputs twice, and only the
playing channels were held to the line; on this page an input that does not play but is fed is now held to it by what
came back to it in the probe, and a return that cannot be established refuses the run. The refusal before anything
plays, the settings' check, the run's own check and the window's box hold one rule and one figure.

The overshoot allowance of that page is said as what it is, 30 % of a square's step (1.6 times the flat top, so a
square is refused above 25 V flat top at the inputs, as before; the words gave twice that share). A triangle has no
step and no allowance: its own peak is held to 40 V, and its automatic range follows that peak.

The window's own figure for the peak at the inputs left out the gain before them: with +10 dB before both inputs and
10 V RMS asked for it showed 14.14 V and said nothing where a run is refused at 44.72 V. It is now the application's
calculation, and a test holds the two together over a grid of levels, ranges and gains on five kinds of page. The
input range's hint works from the level at the inputs; a sequence step is checked into the load it or an earlier step
connects.

No trip of the line goes unsaid. A tone kept playing between runs that read past the limit silenced the outputs and
nothing more: no warning, no log line, the hookup still confirmed. Neither was a trip said that came at the moment
live mode was stopped, one latched when the analyzer was let go or reconnected, one in the 384 kHz check's part with a
DAC, or one in a DAC run whose feed could not be put back; and a hookup confirmation given before a trip was said
cleared it silently. Each now gives what a run's stop gives: the warning, one log line, the hookup confirmation
withdrawn; nothing plays until the hookup is confirmed anew, and a confirmation over a trip not yet said is refused
once (409 `input_limit`) and given again.

A DAC run's input range from its pilot puts each input's gain back (behind a +20 dB preamp it was 20 dB low).

**Why.** Found while 0.40.0's wording of the input limit was being checked against the code. The owner, 18 December
2026, of the levels an entered divider makes safe: "Obviously don't refuse voltages that are fine."

**How far readings move.** A run with no gain entered measures as before, and the stored presentations and CSVs are
byte for byte as in 0.40.0, with one exception: a triangle on Square & triangle response now gets a lower automatic
input range (+6, +18 and +30 dBV at 1.4, 5 and 20 V peak, where 0.40.0 picked +12, +24 and +36), so its noise floor is
lower. With a gain entered, automatic ranges are exact: lower where 0.40.0 counted a preamp twice, higher behind a
divider; a DAC run's pilot range is higher behind a preamp.

**What it now allows that 0.40.0 refused or flagged** (each the true voltage at the inputs). Square & triangle
response behind a divider: 1 Vpp into a device with 50 dB of gain and −20 dB before the inputs is 158 V at the device
and 15.8 V at the inputs; it was refused and now plays (the line is 25 V flat top at the inputs, where it was 25 V at
the device). A triangle up to 40 V peak at the inputs, where it was held to 25 V. In the window, a level set at the
output behind a divider is no longer flagged where the inputs take it (50 V RMS behind −20 dB is 7.07 V at the
inputs), and the range hint no longer says "it will clip" for a level that is 6 dB under the range at the inputs.
**Stricter than 0.40.0:** every preamp case; a DUT output voltage from 50 Vpp is refused before anything plays (the
probe played first); on Square & triangle response an input that does not play but takes more than the one that does.

**What programs read now.** `409 input_limit` from POST /hookup/confirm; the `inputLimit` alert on the new paths;
`live.error` and `liveFrozen.why` after a trip; a 384 kHz check that trips ends as a failed job; Square & triangle
response's refusals' words and `inputRange`; a DAC record's `ranges` behind a gain; the help topics `range`,
`hb_safety` and `wave_level` (docs/api.md, "Since 0.41.0"). `qa403/` is unchanged.

**Not cured here.** Outside Square & triangle response, a level set at the device's output with one channel playing is
still judged by the playing channel's return alone: an input that does not play but is fed more can pass the line
before the driver's own stop reacts (shown on the simulated analyzer: 20 V RMS asked for at the left output, the right
input wired across both legs, 56.6 V at that input). It is the next build.

**Checked.** The whole check ran on the release's code: 9578 tests passed and 13 of 13 self-test shards; one test
failed, a timing test of the stepped sweeps' page that is known to fail now and then, and its file passed when run
again on its own. The change was examined twice before release, and each fault found was cured with a test that fails
without the cure. Built and tested on the simulated analyzer: no analyzer and no DAC was used.

## Version 0.40.0, 18 December 2026: the window's frame and the parts every page shares, for a first-time reader

**What changed.** The analyzer's input limit is said one way everywhere. Where the window instructs (the Guide, Signal
path, the hints, the README, docs/): "Connect nothing over ±40 V (peak, DC included) to the analyzer, except through a
divider rated for it." In the hookup sheets, where the person affirms it, the clause reads "nothing over ±40 V (peak,
DC included) reaches the analyzer except through a divider rated for it"; the sheets change in that clause only. The
help says what the program does and does not do: the limit is the person's to keep, and the program's stop is a last
resort, not a protection. It reads only what a run that plays, or a DAC run, captures; on the ranges below +30 dBV the
input clips first, so it cannot see an excess there; it never sees DC or a voltage common to both input legs; with a
DAC's files played by the person it cannot stop their player. Then the QA403's own limits once, as the hardware's (40
V RMS, ±40 V DC, ±56 V of peak and DC together). The "±50 V" of earlier versions is gone, and a test holds every text,
message and script string to the one statement. The input range's warning shows from +30 dBV (it showed from +36).

The output ceiling says whose outputs and keeps its figure: "The analyzer's outputs play no signal past 1.414 V peak
at the device (the peak of a 0.0 dBV sine)". On a DAC project the Guide says instead that a DAC plays up to its own
full scale. The hookup sheet no longer adds a line of its own that guessed the run's maximum (a sweep could go past
it): the gate's own lead states the ceiling, once.

The status bar names its two figures as what they are, always: "input range +42 dBV · output range −12 dBV" (it said
"in … · out …", and "armed"), with the hover "The ranges set now; a run sets those its page states". Whether the
generator plays is the top bar's pill alone. On a DAC project the rate reads "48 kHz (192 kHz for DAC runs)". To keep
the bar on one line its right-hand group reads "API 127.0.0.1:port · version · build".

The hookup's state has one name, "Hookup confirmed": the bar, the page header and the Project page's row. The header's
button says "Clear confirmation", its hover "Withdraw it: the next run that plays asks for the hookup again". The
Graph's (i) opens the graph's help on every page (it opened the result cards').

Output & input impedance and Impedance say before Run what their next run would be refused for, by the refusal's own
rule (a device or load not named, equal loads, the jig, its wiring or resistor, a drive that cannot be met, an
attenuator in the way), in the run line and the empty graph, with the way to where it is put right ("Open the Project
page", "Open Signal path"). A refused Run says the same as a message of the page, which goes once the cause is put
right or another project opens. When a run may start is unchanged.

Stop and Cancel say what they do and where the outcome is told: "Stops the run; the page then says what was saved."
After a stopped run the page where Stop was pressed says which runs were saved, by id, or "Stopped. No run was saved."
(for a sequence: "The sequence's record is saved, with its answers.").

Smaller: Load power rating and Divider voltage rating are empty boxes with a grey "not entered" (the stored 0
unchanged); a saved template is offered on the welcome screen under "Start from", and without one a new project starts
from the last project's settings, said the same in the hover, the (i) and the welcome; the welcome's Name box looks
like one to type in and a missing name is said beside it; a new project's line ends "next: wire it as Signal path
shows, then open a measurement on the left and press Run"; Pin assignments call IN− the device's "− (cold; its common
if unbalanced)"; Noise & hum's wiring row speaks of the inputs alone; External attenuation's sign is shown by example;
"Use the Level & distortion run's level" is greyed with its reason; FFT overlap's (i) names its choices as the buttons
do; the result check's delay and tolerance each have their unit; the report dialog's buttons stay in view; the button
in an empty graph that leads to a prerequisite can be pressed (0.39.0's sat where it took no click). No industry term
was renamed.

**Why.** The owner, 16 and 17 December 2026: "you're still struggling mightily with creating intuitive messages and
controls in the app"; "things should be crystal clear to someone who knows his way around an audio analyzer, with
enough help for someone who is less savvy"; "No reader should see conflicting info." The pictures of the whole window
were read by sixteen first-time readers; this version takes the frame, the hookup and signal path, and the parts every
measurement page shares.

**How far readings move.** Not at all: no figure, verdict, stored field, CSV column or file form changes, and nothing
the program enforces (no limit, no ceiling, no rule of when a run may start).

**What programs read now.** The hookup checks' input-limit clause (GET /hookup, the state, the confirmation and its
log line); a member `needs` in GET /state and in every settings reply (what Output & input impedance's and Impedance's
next run would be refused for: `code`, `say`, `to`); `to` on the refusals `drive_unmet`, `zout_setup`, `imp_setup` and
`pad_in_the_way`; the words of two run messages and of the help (docs/api.md, "Since 0.40.0"). No member, route or
stored value was renamed.

**Checked.** The whole check ran on the release's code before one last change, which touches the self-test only: 9512
tests passed, none failed, and 12 of 13 self-test shards. The thirteenth failed because its hookup step still waited
for a line of the hookup sheet that this version removes; its wait was changed to the gate's own lead, and that shard
and the tests around it were run again and passed (228 tests). The pictures of the changed screens were read twice by
readers who had never seen the program. Built and tested on the simulated analyzer: no analyzer and no DAC was used.

## Version 0.39.0, 17 December 2026: the Mac-to-DAC path for a first-time reader; test conditions in the hookup check

**What changed.** The DAC's "Check the hookup" sheet has a part "Test conditions" under its ticks: the four conditions
whose absence adds a departure note to a DAC's results (the DAC's power supply, its warm-up time, the room
temperature, and DUT de-emphasis from DUT specifications). One already entered is shown as its value with "Change"
beside it; one not entered is shown as its box. They are the DAC page's own settings, each saved as its box is left.
The part is optional and gates nothing: the ticks and their sentences, the key of the hookup confirmed, when the sheet
appears and what a run needs are as before. Confirm first waits for an entry still being saved (the sheet takes no
input meanwhile and checks every tick again after); an entry the program refuses keeps the sheet open with the reason
beside its box; Cancel and Escape drop an entry still being typed and keep those already saved. While any of the four
is not entered, "Next run" on every page a DAC run starts from names them, with "Test conditions…" and "DUT
specifications…" leading to where each is set.

The DAC's warm-up time starts as not entered (it started at 5 minutes), as the room temperature does: until one is
entered a DAC run records "not entered" and its results carry AES17's departure note for a warm-up not stated, shown
with where to enter it. A value entered is shown "30 min, as entered, not timed". AES17's 5 minutes stay the hint's
figure. A project saved before keeps the value it holds; a new project takes the settings in force when it is made.

The room temperature can be typed in °C or °F, by a choice at the box's right end. A value typed in °F is checked in
°F (32 to 140 °F), turned into °C when the program has taken it, and is °C from then on, with the line "72 °F entered:
22.2 °C" under the box; 32 °F is refused with its reason, since 0 °C stands for not entered. The hints give AES17's 23
± 5 °C as 64.4 to 82.4 °F.

A field of the person's left empty says "not entered" everywhere (the DAC page, what a run played, the record, the
report), where "not given", "not stated" and two other wordings stood; the choices "Not stated" and "Not asked" are
"Not entered". A number box for something not entered is empty with a grey "not entered" in it, not "0" (Warm-up time,
Room temperature, Mains voltage, Rated full-scale output, DUT input word length); the stored value is unchanged, and
typing 0 or clearing the box both mean not entered.

The window's words on the path from this computer to a DAC were read from pictures by people who had never seen the
program, three times, and what they could not follow or found contradicted was said again. A DAC measurement page says
before Run that the DAC check comes first (its line, Next run, the empty graph and the first card, with "Open DAC:
device and path"), and a run refused for want of it says so on the page, not in a passing notice. The DAC check's line
says first whether measurements can go ahead, by the rule the program itself decides with, and claims no more than the
checks found. With Generator chosen the DAC page says one thing in its line, the navigator, the hover and Next run:
the measurements play from the analyzer and the page is not in use. The balanced-inputs banner says that the DAC can
be measured as wired, its results shown but not judged, and how to have them judged (inputs unbalanced on Signal path,
rewired as the hookup check then draws, the analyzer characterised), with "Open Signal path". The not-judged notice
offers "Characterise the analyzer…" only where that would give the figures. The two ways a DAC is played, Audio device
and File playback, say how they differ, and the route is named by the setting's words everywhere ("File playback,
automatic", "Audio device"). A result the analyzer limits says which way the DAC's own figure lies only where the
reading carries a bound ("DAC's own ≤ this, only 4.5 dB clear"), and says that no bound can be given where it carries
none. Noise modulation's largest change, where it is no larger than what steady noise alone shows, is given without
">" and with "within steady noise, analyzer noise may hide changes", per channel and wherever the reading is shown;
the stored reading and the CSV are untouched. The stepped sweeps and Data logging on a DAC page state the plan the DAC
run will play, taken from the plan (its tones, first to last; the samples, their spacing and the whole time), and a
control a DAC run does not take says "Not used by a DAC run". The Low-level waveform's axis says which LSB it is in
("LSB at 24 bits"). A check or a result no longer "reads" a thing ("not measured by the DAC check; Level & distortion
measures it"). The status bar says whose rate each is ("48 kHz (192 kHz for DAC runs)"). A list of frequencies typed
as its hint says ("20, 100, 1k") is taken as typed; it was refused. No industry term was renamed.

**Why.** The owner, 17 December 2026: "Is it obvious for the user before starting a DAC run where to enter the warmup
time?", "When starting a DAC run, can the user get a pop up window to enter any missing info before it starts?", "And
for each piece of info already entered, it should state the entered value and provide a change button", "Not entered
is actually more intuitive than not given (everywhere)", "For temperatures, the user should have an option to select F
or C", and of the window's text: "things should be crystal clear to someone who knows his way around an audio
analyzer, with enough help for someone who is less savvy" and "No reader should see conflicting info."

**How far readings move.** No figure, verdict, standing, CSV column or file form moves: every saved fixture's
presentation and CSV were compared with the last version's, and they differ by words alone. One change alters what a
new result carries: a DAC run made while the warm-up time is not entered carries one more note of a departure from
AES17, until a warm-up is entered. Runs already saved are untouched; the words they stored for a condition not stated
are shown in today's words, and nothing a person typed is reworded.

**What programs read now.** `dac.warmupMin` defaults to 0. A run refused with 409 `dac_not_checked` carries `say` and
`page` beside its unchanged `message`. A sweep's `plan` gains `firstHz` and `lastHz`. In a presentation, `whyWhole`
holds a reason's full sentence where the card shows a short one; where a field was not entered, `shownFormat.run` is
null and the reason says so. The words of labels, of the DAC check's line, of limited and not-judged results changed
(the DAC hookup's own sentences did not); a program matching on those words must follow. No member, route or stored
value was renamed (docs/api.md, "Since 0.39.0", lists each change).

**Checked.** The whole check ran on the release's code: 9494 tests passed, none failed, and 13 of 13 self-test shards.
A first whole check had failed nine tests; they were cured (among them three sentences of the DAC hookup check,
reworded along the way and put back exactly as they were) and the check was then run again in full. The pictures of
the changed screens were read three times by readers who had never seen the program. Built and tested on the simulated
analyzer: no analyzer and no DAC was used.

## Version 0.38.0, 17 December 2026: saved, not kept; the characterisation card said for a newcomer

**What changed.** Wherever the program tells a person that it stores something, or offers to, it says "save": a run is
saved (not kept), live mode's button beside Stop is Save (it was Keep; its hover says it adds what is shown, its
average, to the run history), the line under a stopped live view says "not saved yet: Save adds it to the run
history", the parts list's button is Save and its notice "Added to saved loads: …", the baseline is "saved", and the
readings so far are "saved" when a run stops early. The place the runs are listed stays the run history; one run in it
is a saved run. "Keep" stays in its other senses: Keep running (the quit question), Keep playing, a step that keeps
its last try. The check "Note kept with the run" is "Note saved with the run". The same words are in the Guide, the
list of names, the checks, the errors and refusals, the project's log, the report, the interface's descriptions, the
command line's help, the bench scripts, the README and docs/api.md. The sentences the program itself stored before
this version in a run, a record or the project's log ("the readings so far are kept", "Kept from live", "Baseline kept
for this analyzer …") are shown in today's words, in the window and in the report alike; nothing stored is rewritten,
and nothing a person typed (a reading's label, a note, a sequence's or a project's name) is ever reworded.

The Analyzer characterisation card was read from its pictures alone by readers who had never seen the program, and
what they could not follow was said again. The 384 kHz check's two parts are named wherever they appear: "Part 1 of 2
(nothing playing)" and "Part 2 of 2 (with a DAC)". The card's 384 kHz line, once both have passed, reads "Check passed
<date>" and under it "384 kHz is offered as a capture rate. The analyzer does not play at this rate, so it cannot be
characterised at it."; with only the first done, "Part 2 not run" with "Part 1 of 2 (nothing playing) passed <date>.
Part 2 needs a DAC attached and set up." and the button "Run part 2 (with a DAC)"; failed, the figure says against
what ("+2.31 dB against 192 kHz, limit ±1 dB"). The sample-rate card says "384 kHz becomes selectable once both parts
of this analyzer's 384 kHz check have passed." The card's two buttons say what each opens, each next to what it shows:
"View characterisation results" under the 48, 96 and 192 kHz lines, "View 384 kHz check results" inside the 384 kHz
line, their dialogs titled the same; "readout" is gone from the words. The card's first line is "This analyzer's own
noise and distortion, which results are compared with."; its note is "At 48, 96 and 192 kHz, not measured: levels
above 0 dBV; channel polarity. Both are options in Characterise…."; the unit's label is explained as "this unit's name
in exported files, in place of its serial number". In "Characterisation results" each tab shows its own rate's noise
(the noise an earlier version saved for a rate with no tab stays in the table, said), the columns are "THD L, dBc",
"Below the range's top" and "Gain step to the next range", and a note under the table gives each dash its cause. A
run's ending uses the card's words ("48 kHz: saved for analogue measurements and for DAC measurements (unbalanced
inputs).") and says of the 384 kHz check what is true of its second part; an input found inverted is said as such. The
banner for a DAC captured at 384 kHz is one sentence that says where the setting is: "DAC capture rate is 384 kHz
(DAC: device and path): the analyzer cannot be characterised at that rate, so DAC results are not judged against its
own noise and distortion." A result is "marked not judged", never "reads" it. The characterisation's pieces are
"steps"; "part" means only one of the 384 kHz check's two.

**Why.** The owner, 16 December 2026, shown the card's "kept", "not kept": "What does it mean kept vs not kept. Would
saved be a better word here?", then "Saved instead of kept. Period." Of the 384 kHz line of 0.37.0 he said he did not
understand it ("checked" read as characterised, "where they need the loopback" and "it can't be made there"
unintelligible, "not judged" with no reason); of the buttons "Show the figures" and "View the readout": "what the heck
is the difference?"; and of the whole: "you're still struggling mightily with creating intuitive messages and controls
in the app." From this version on, the pictures of every release that changes the window are read by someone who knows
nothing of the build before it goes out.

**How far readings move.** Not at all. Every saved fixture's presentation, CSV and flags were made by 0.37.0 and by
this version and compared: no figure, flag level, order, column or structure moved; the only differences are keep→save
words and the check's name "Note saved with the run". A run saved by 0.37.0 and recalculated with its own settings
compares the same as saved: the program's own sentences are read in today's words on both sides, and everything else,
a typed label among it, is compared as stored.

**What programs read now.** The words of `ending`, `endingRates`, `message`, `words`, `why`, `summary`, a check's
`text` and the log's lines that said a thing was kept say it was saved, and the characterisation's ending lines
changed their form; a program matching on those words must follow. No member, route or value was renamed: `kept`,
`keptAs`, `sameAsKept`, `canKeep`, `unitLabelKept`, `readout`, `readouts`, `POST /api/v1/live/keep`, the `keep`
request member and answer, `--keep`, `live keep`, and the stored values `Keep playing`, `Keep the last` and `Keep the
median try` stay (docs/api.md, "Since 0.38.0").

**Checked.** The whole check ran on the release's code before its last cures, which touch tests only: 9439 tests
passed and 13 of 13 self-test shards; 5 failed. Four of them were tests that still asserted the earlier words ("kept",
and a guard phrase the report breaks across two lines), brought to this version's; the fifth is a timing test that
passes when run again. Their files and the words guards were then run again and passed (124 and 51 tests). The
pictures of the changed screens were read twice by readers who had never seen the program. Built and tested on the
simulated analyzer: no analyzer and no DAC was used.

## Version 0.37.0, 16 December 2026: the analyzer's characterisation at every sample rate in one run

**What changed.** One run of the analyzer's characterisation (the Analyzer characterisation card's "Characterise…")
now reads every ticked part at each sample rate the analyzer both plays and captures at, 48, 96 and 192 kHz: the
baseline for analogue measurements (what Check the analyzer saves) and the characterisation for DAC measurements
alike. The bench is asked for each hookup once, and everything that hookup serves is read at every rate before the
next stop: the shorted inputs (each range's noise at the three rates, and the 384 kHz check with nothing playing where
its tick is on: after the noise, or first where the run starts at 192 kHz), the unbalanced loopback (at each rate its
loopback readings, the straight reading for the swap and the unbalanced baseline), the swap, the balanced loopback
(its baseline at each rate) and the cell (the polarity, read once and saved into every rate's record). With the
unbalanced parts, the unbalanced baseline and the 384 kHz part ticked the run changes rate nine times from 48, 96 or
192 kHz, the way back included. It waits out the analyzer's settling after each change itself, with the seconds left
on its line and Cancel honoured within a second, and the outputs are armed only while a part that plays is read.
Before it is started the sheet says how long the whole run takes: the parts' own times, the number of changes of rate
from the rate the analyzer is at, and their waits. No setting can be changed while the run runs or waits, as while the
384 kHz check runs.

The analyzer goes back to the rate it started at when the run ends, is cancelled or fails. Where that rate can't be
had nothing is forced: the settings show the rate the analyzer is at and the ending says so. An analyzer lost inside
the run ends it as failed, with the settings at the rate the run started at. Each part is saved per rate as it
completes, each rate's noise and wait as it is read: a rate the analyzer could not be put at, or a stop part way,
leaves every record saved before as it was, and the ending says per rate, one line each, what was saved, what was read
but not saved, and what was not read, with why. A run never writes a rate of its own into the project's settings.

The 384 kHz part is read by the 384 kHz check's own code: its readings, its limits, what it writes to the analyzer and
when, and the gate on the 384 kHz sample rate are as they were. The analyzer never plays at 384 kHz, so no loopback is
made there; the check's part with a DAC is run from the card's 384 kHz line once a DAC is set up. The 384 kHz check
keeps its own card.

The card shows, per input wiring and per kind (analogue measurements, DAC measurements), one line per rate:
"Characterised <date>", "Not characterised", "Not supported in this version", or a flagged or out-of-date state with
its reason. A rate reads "Characterised" for DAC measurements only where its record holds the shorted inputs' noise,
the loopback and the swap. The DAC kind's 384 kHz line gives the capture check's state ("Capture checked <date>",
"Needs a DAC attached and set up" with the button that runs it, "Failed <date>" with the figure, its signed value and
its limit, "Not checked") and says that DAC results captured at 384 kHz read "not judged" where they need the
loopback. The sentences that had one rate stand for another ("speaks for 192 kHz", "Characterised at 96 kHz, not at 48
kHz") are gone. The banner names the rate DAC measurements capture at and its state there; a saved DAC result's notice
speaks of the rate that result was captured at. The line above the button says, rate by rate, what a run with the
ticks chosen would write over, each part with its own date, in one line where every rate's would be the same.

**Why.** The owner, 16 December 2026: "Have char run at all possible rates is the way to go. Under the hood, you can
keep track of characterized rates and, for example, keep 384k grayed out if it failed. Of course these char results
should be transparent and obvious to the user."; and "Don't mix 192 and 384. Way too confusing for users." Until now
one run wrote one rate and the card showed the rate in use, so a person who characterised at 48 kHz found DAC results
captured at 192 kHz "not judged".

**How far readings move.** Not at all. Every stored figure of a rate's record, and both baselines at that rate, are
what a run of 0.36.0 made at that rate alone saves (shown on the simulated analyzer, value for value, but dates and
times). A DAC run is judged, as before, against the record of the rate it captured at and no other; at 384 kHz there
is none, so what needs the analyzer's loopback reads "not judged". Records saved by earlier versions are read as they
are: a unit characterised at one rate reads "Characterised <date>" there and "Not characterised" at the others. With
no characterisation run made, every saved fixture's presentation, CSV and flags read as 0.36.0 read them.

**What programs read now.** `POST /api/v1/analyzer/characterise` reads every rate in one job and takes `check384`
(left out: false; the window's sheet sends true while its tick is on; the command line's `--check384`). While a
characterisation runs or waits, a change of settings (a setting, undo or redo, a setting put back, a preset, a setup)
is answered `409 busy`: a program that changed a setting at one of the job's stops must now do so before or after it.
The job's result gains `endingLead`, `endingRates` (one line per rate) and `readouts`; the words of `ending` changed
("saved" where they said "kept"); `kept` gains `byRate`, `baselines`, `check384` and `anySaved`, and `backTo` is given
where the analyzer did not end at the rate it started at. `GET /api/v1/analyzer/characterisation` adds `charRates`,
`chars` (per wiring and kind, one entry per rate, each from that rate's own record), `check384`, `dacJudged`,
`readouts` and `sheet.plans`; `cardRate`, `wirings`, `baseline`, `baselines` and `readout` are still given at the rate
in use (docs/api.md, "Since 0.37.0").

**Checked.** The whole check ran on the release's code before its last small cures: 9408 tests passed and 13 of 13
self-test shards; 11 failed. Seven of them were one fault, cured: the run's time plan raised where a single sample
rate is configured (only tests configure that). Three were tests still written for the earlier rules (outputs armed
across a change of rate, the banner's earlier data, a source line now over two lines), brought to this version's. One
depends on timing under load and passes run again alone and with its file. After the cures the failing files and the
characterisation's own were run again (179 and 224 passed) and the sanity suite passed; the whole check was not run a
second time. Built and tested on the simulated analyzer: no analyzer and no DAC was used.

## Version 0.36.0, 16 December 2026: cross-correlation averaging on Noise & hum

**What changed.** Averaging type on Noise & hum gains a third choice, Cross-correlation, offered when Averages is
above 1 and the analyzer's own inputs read (with a DAC as the signal source it is refused, with the reason; Level &
distortion does not offer it). One device output is fed to both inputs by a splitter: each run with the choice stops
once at the bench to have that done (two steps, Continue or Cancel) and is marked as made with the splitter only when
continued. In a Test sequence the steps with the choice that follow one another stop once, and the sequence stops
again before its next step without it, for the splitter to be taken out. The project's hookup and every other page are
as before. The run is an ordinary run of both inputs: every figure, card, row, CSV column, report line, limit, overlay
and live update is what Power gives. Added beside three of them: the noise (as the page reads it with the RMS
detector, its band and weighting), SNR against the page's reference, and the noise density at 1 kHz, each read again
from the cross-spectrum of the two inputs (the mean of L·conj(R) over the blocks) as the sum of its real part over
exactly the bins, weighting and referral of the ordinary figure. That sum is unbiased for what the two inputs share,
with its stated spread, √(κ_w Σ g²(Paa·Pbb + Re C²)/(2·N_eff)), κ_w the window's own factor for a band sum. Where it
stands five standard deviations clear it is shown as a measurement with "±" the larger side of its one-sigma in dB;
else as an upper bound "<" (for SNR a lower bound, ">"), from three standard deviations over it. A figure is not made
where its sum holds fewer than 100 bins times averages (a narrow band, the density with few averages), and is withheld
where an input overloaded or the ordinary figure was not made. Each is named after its ordinary figure with
"(cross-correlated)", under the mark L×R; beside an SNR read with the quasi-peak or average meter the added one says
its noise is the RMS one. The spectrum adds the cross-spectrum's magnitude as one more trace, with the residual the
inputs' own noise alone would leave dashed beside it; no figure is read from it. The check "One signal on both inputs"
says whether the signal agrees with the splitter (a shared part standing clear, in phase), contradicts it (levels
apart, a shared part reversed, out of phase or a quarter turn apart: the added figures withheld, the ordinary ones
standing), or has nothing to go by (nothing shared stands clear of the inputs' own noise, as with a quiet device: the
figures shown, resting on the splitter acknowledged). Live mode shows the ordinary average and says the added figures
are read when the run is made. A saved run recalculated with the choice has the added figures only where it was made
with the splitter acknowledged.

**Why.** The owner, 15 December 2026, from another program's feature list: "Then, yes, add X-Corr …". The noise the
analyzer's two inputs do not share limits the noise figures of the quietest devices; cross-correlation takes it down
without touching what they share. Two earlier builds of it were not released: one that put the cross-spectrum's
magnitude in the place of the power average (its band figures carry a bias that grows with every bin), and one that
added figures on Level & distortion too (THD, THD+N and SNR there are not plain sums over the spectrum, so the added
figures were not the counterparts of the ones beside them) and carried the splitter in the project's hookup (which
reached other pages and sequences).

**How far readings move.** No reading moves, with the choice or without it: every saved fixture's presentation, CSV
and flags read as 0.35.0 read them, and a run made with the choice has ordinary figures equal to the same blocks
analysed with Power. The added figures read under the ordinary ones by up to the noise the two inputs do not share,
never by what they share (a common reference or supply, crosstalk between the inputs, the splitter's and the cables'
own noise, hum both pick up, the analyzer's distortion). Over seeded trials at the edge of what is allowed (100 bins
times averages) under one bound in a hundred falls short of the truth; how much of a real analyzer's noise its two
inputs share has not been measured: everything here ran on the simulated analyzer.

**What programs read now.** `noise.avgType` takes "Cross-correlation" (`thd.avgType` and `gen.avgType` do not; nor
does it with a DAC as the signal source). A run with it waits once with a job prompt of `step` "splitter", answered by
`POST /api/v1/jobs/{id}/continue`; a Test sequence then waits before its next step without it with `step` "restore",
`restore` "splitter". The result gains `xcorr` (`splitter`, `shown`, `restsOnHookup`, `withheld`, `check`, and
`figures` `noise`, `snr`, `density`, each with `value`, `sigma`, `bound`, `dof`, `withheld`), the check `xcorr.same`
first in `checks`, and the spectrum graph `Xmx`, `Xmn`, `Xav`, `Xres`; the readings, the CSV and the report gain the
row "Cross-correlation" and one row per added figure (docs/api.md, "Since 0.36.0").

**Checked.** The whole check ran on the release's code: 9376 tests passed and 13 of 13 self-test shards; 1 failed, a
timing test that passes when run again alone. Built and tested on the simulated analyzer: no analyzer and no DAC was
used.

## Version 0.35.0, 16 December 2026: the Analyzer characterisation card made plain

**What changed.** The card "Analyzer characterisation" (the Analyzer page, and its form on the Welcome page) shows
what is characterised and when, one item per row, grouped by input wiring: for analogue measurements (the baseline)
and for DAC measurements (the characterisation), each for the analyzer sample rate in use and saying which, in the
owner's words: "Characterised 12 Dec 2026", "Not characterised" (it can be made now), or "Not supported in this
version" (the DAC characterisation for balanced inputs, which this version cannot make), greyed and set apart. A rate
counts as characterised for DAC measurements only where its own record holds the loopback's figures; a record of the
noise alone (copied from another rate's run) is "Not characterised", and says so. The DAC row also answers for the
rate DAC measurements capture at (192 kHz unless changed), whose record a DAC run is judged against, and says what to
do where it is missing there; at a capture rate of 384 kHz it says that no record is ever made there, so those results
read "not judged". While the analyzer captures at 384 kHz the card speaks for 192 kHz, where the procedure plays. One
choice, Characterise: Unbalanced inputs | Balanced inputs (the first with something missing, to start; kept for its
unit), a line naming the saved parts the default ticks would write over at that rate (and in the sheet, the ticks as
they are), and one button, Characterise…, which opens the existing procedure with that wiring's parts ticked; beside
it, on the sheet and at the ending, that each part is saved by itself as it is completed. With a DAC as the signal
source the card says what can still be read before the button is pressed, and waits where nothing can. The banner at
the ending says first what the run itself wrote, part by part at its own rates, for which unit, and where a write
failed part way, the rates it reached and that what was saved before stands. The buttons "Keep one", "Check again",
"Characterise now" and "Make it again" are gone; the card, its sheet, its (i)s and the API's words for these states
say "characterised" or "saved" where they said "kept", except the reasons an out-of-date standing gives (a DAC run's
note quotes them) and the ending's own sentence, which keep their words. Every day the Analyzer page shows (this card,
its sheet, the 384 kHz check's card and figures) follows the window's date setting. A baseline saved now keeps the
sample-rate settling wait timed at that rate and wiring.

**Why.** The owner, on 16 December 2026: "This wording is awkward to me. What does it mean kept vs not kept. … I
should be able to have a balanced and unbalanced char saved, shouldn't I?" and "Maybe just show what is characterized
and when. … warn if they will be overwriting an older saved characterization. Then simply press a characterize
button"; "Not saved" beside "Not available yet" read alike. The first build claimed three rates for figures held at
one, and a timed settling wait was lost without a word whenever a baseline was saved over it.

**How far readings move.** No reading moves, and nothing measured or judged changes. One thing stored changes: a
baseline written at a rate and wiring keeps the `relock`, `relockReadings` and `relockAt` that timing the settling
wait had put in that entry, so the wait after a rate change ("Measured") stays this unit's own instead of falling back
to 45 s. A characterisation and both baselines made on the simulated analyzer by 0.34.0 and by this version, with a
wait timed first, are equal in every stored figure but those three, their dates, the clock-timed settling of the
inputs and the unit's drawn label (the last three differ between two runs of 0.34.0 too).

**What programs read now.** `GET /api/v1/analyzer/characterisation`: new `cardRate` (in every answer) and
`dacCapture`; in each of `wirings` `why`, `steps` and `savedRates`; in each baseline `savedRates`; in each of `others`
`baselines`; the words of these states reworded, a current standing's words naming the rate its loopback is held at
(docs/api.md, "Since 0.35.0"); `state` unchanged. A characterisation job's result `kept`: `partRates`, `rates` (what
the run wrote), `unitLabel` and `notSaved`; where every part was saved as it finished, a failed last rewrite no longer
stops the job. The `ending` words are unchanged but where a part was written at some rates only, or that last rewrite
failed.

**Checked.** The whole check ran on the release's code: 9347 tests passed and 13 of 13 self-test shards; 1 failed, a
timing test that passes when run again alone. Built and tested on the simulated analyzer: no analyzer and no DAC was
used.

## Version 0.34.0, 16 December 2026: the 384 kHz sample rate, offered once the analyzer's own check has passed

**What changed.** The 384 kHz sample rate (capture only) was built and greyed out for every analyzer. It is now
offered for the analyzer connected once that analyzer's own 384 kHz check has passed in both its parts, with the
firmware it runs now, and is greyed out, saying why, while the check was never run on it, failed, or was made with
other firmware.

- **The 384 kHz check**, on the Analyzer page, kept for the unit beside its characterisation, not for a project. Two
  parts, each run on its own, each with its prompt. **Nothing playing**, the inputs shorted: each input range's noise
  at 384 kHz against 192 kHz (to 20 kHz and to 80 kHz, within 1 dB), the largest line from 20 to 192 kHz (at most
  −100 dB re the range's full scale), 20 s captured with no block lost or short, and the true rate from when the
  blocks arrived (within 1000 ppm, a coarse guard). **With a DAC** this computer plays to, by the DAC routes there
  are: a 997 Hz tone read at 192 and then at 384 kHz (level within 0.3 dB, frequency within 100 ppm, THD+N to 20 kHz
  within 1 dB), a 19.1 kHz tone for the level alone, and the left channel played alone, so that channels swapped at
  384 kHz fail; both of the DAC's channels connected, in a PCM format. Before they are compared, every tone must be
  found at 192 kHz, at about the level the DAC's check gives, clear of the rest; a tone heard at 192 kHz and not at
  384 kHz (a DAC muted meanwhile) is a failure, kept: run it again. The analyzer never plays at 384 kHz; the tones
  come from the DAC, never at a default level. While a part runs, the settings can't be changed.
- **Its results**: each figure with its limit and verdict, a table per figure, failed rows first; a part that is read
  and fails keeps its figures; a part that could not be read (stopped, unplugged, no tone from the DAC, an overload)
  keeps nothing, and what was kept before stands. The results, their CSV (Export CSV…) and the Guide end with what
  was not measured: the response from 86 to 173 kHz, the level calibration beyond the two tones, the rejection above
  192 kHz, the inputs' polarity at 384 kHz.
- **Greyed out, the control says which case**: "Not checked on this analyzer", "Its 384 kHz check failed on <date>",
  "Checked with other firmware", or which part is not run yet, with the way to the check beside it and the reason in
  its (i). With no analyzer connected it says so. Another analyzer has its own check; the simulated analyzer's never
  stands for a real one.
- **What was kept with it.** An analyzer is always opened at 192 kHz or below first; 384 kHz follows only for a unit
  identified as one whose check passed. A project left at 384 kHz on such a unit is at 384 kHz again after a relaunch
  or a reconnection; on any other it opens at 192 kHz and the log says why. An analyzer lost each time it is opened
  at 384 kHz is tried twice, then connected at 192 kHz, and the log says so. A setup, preset or sequence that asks for
  384 kHz where it is not offered lists it as not applied or is refused, in the new words. Nothing measures at 384 kHz
  where it is not offered. A run made at 384 kHz keeps the date of the check it rested on.

**How far readings move.** No reading of any run at 48, 96 or 192 kHz moves, and nothing stored is rewritten. The
characterisation measures what it did, at the three rates that play, even when started at 384 kHz.

**What programs read now.** New: `GET /api/v1/analyzer/check384` (availability, its case and words, each part's
figures, the tolerances and what is not measured), `GET /api/v1/analyzer/check384.csv`,
`POST /api/v1/analyzer/check384/export`, `POST /api/v1/analyzer/check384` `{part: quiet | dac}` (a job of kind
`check384`), `capture384` in `GET /state` beside `capture384Available`, and `analyzer.check384` `{checkedAt, case}` in
the record of a run made at 384 kHz. The refusal `409 not_available` (and a 400 for `dac.capture` 384000) says which
case, carries `case`, and is judged on the value as taken; `POST /connect` with `rate` 384000 where it is not offered
is `409 not_available`. `docs/api.md` has the "Since 0.34.0" note.

**Checked.** The whole check ran on the release's code: 9309 tests passed and 13 of 13 self-test shards; 3 failed. One
was a wording guard (two help sentences of DAC work said the check "has passed"; reworded), two were timing tests that
pass when run again. The guards and those tests then passed (258). Built and tested on the simulated analyzer: no
analyzer and no DAC was used.

## Version 0.33.0, 16 December 2026: what served acoustics only is taken out

**What changed.** Timbrescope measures electronics: amplifiers, line stages, phono stages and DACs. What only says
something about a loudspeaker, a microphone or a room is taken out, as the Waterfall and Burst decay views were in
0.32.0. Every figure that remains is worked out as before.

- **A loudspeaker driver's parameters are taken out of the Impedance page.** The Driver cards (fs, Qts, Re, Zmax, Vas
  and the rest), the Driver panel's three settings (Added mass, Effective cone area (Sd), DC resistance (Re)), their
  rows in All results, the report and the CSV, their three checks, and the pairing of a run with an added mass with
  the run before it are gone. The Re typed bore only on the driver's figures and checks. The Impedance page itself
  stays whole: a part's impedance against frequency, a loudspeaker among the parts, as the load an amplifier sees. Its
  demo device, the Loudspeaker driver on the jig, stays and no longer takes a mass; an Impedance run of it can still
  be Output impedance's imported loudspeaker load. A run of a loudspeaker now leads with |Z| at 1 kHz, and an
  Impedance run's summary no longer has the driver's words.
- **The Impulse gate of Frequency response is taken out**, with its Gate length: it left a room's reflections out of
  a loudspeaker's response. A log sweep that would have been gated is now read from its whole impulse response: the
  bass below 1/gate and the later arrivals are in.
- **Examples from electronics.** Where the Guide gave a measurement microphone, a room or a house curve as the example
  of a correction curve, a user weighting or a smoothing, it now gives a probe, an attenuator or an anti-RIAA network.
  The features are as they were; `.frd` and `.cal` files are still read.
- **What was kept with them.** A project that holds the five settings taken out opens without them and is saved
  without them the next time it is saved or closed; run records are never rewritten. A preset or setup that holds
  them applies the rest and lists them as not applied; a preset's row says In use where the rest matches. A sequence
  with the gate's two settings in a step runs without them (Impedance is never a step of a sequence). A card hidden
  once and since taken out no longer counts as hidden. A limit kept on a Driver row judges nothing, as a limit on any
  row a run lacks; it is listed and can be removed. A grade a run kept with such a limit is read the same way: the
  limit "not read", the pass worked out from the limits that remain (none left: no verdict); the record is unchanged.
- **A kept run says what it was measured under.** A run measured with the gate on, or with a mass on the cone, says
  so ("gated 5 ms when measured", "10 g on the cone when measured") where it is shown as measured: its run line, the
  graph's words, its entry in the legend where it is laid under another run (in the window, the PNG and the report),
  the report's settings and its list of runs drawn together, and the PNG's title. Runs side by side that differ in
  such a condition (held to the gate's length and the mass, not their rounded words) say so in their CSV and in a
  new line under the table's head, which names whatever differs between the runs, analysis settings too. A
  recalculation kept as a run of a run with a mass keeps that mass and says it.
- **A kept run of a driver, and one that was gated.** The record keeps the driver's parameters, its checks and the
  summary. The summary as kept, the driver's words in it, is what a run not on show says in the history and what a
  program reads in its results; the run on show says its first card's headline in its place. The driver's checks
  are read nowhere: not among its checks, notices, report or CSV, nor in the history's caveat or the suspect filter.
  Recalculated, such a run is read without what was taken out, and beside "Recalculated under today's settings" the
  page says so ("Its 5 ms impulse gate was taken out: read whole now"), the reason in its hint; while the new
  figures are on their way the navigator shows no verdict rather than the one kept.

**How far readings move.** Every figure that remains is computed as before: a log sweep with the gate off and every
part's impedance read as in 0.32.0. A kept run analysed again with its own settings is the same as kept, but for a run
that read a driver (its summary loses the driver's words; one that said why it read none differs by that alone) or was
measured with the gate on (its curve is now read from the whole impulse response). A kept run of a driver shows no
Driver cards, rows or checks; its other cards come first.

**What programs read now.** Taken out: the settings `imp.re`, `imp.sd`, `imp.mass`, `fr.gate` and `fr.gateMs`, the
results' `ts` (Impedance) and `gate` (Frequency response), the checks `ts.resolution`, `ts.inductance`, `ts.re_low`,
seven help topics, and the recalculation's `pairedWith` and a kept recalculation's `freeAir`. Naming one of the
settings is refused as anything unknown is: `PATCH /settings` 400 `invalid_setting`, `PUT /presets/{m}` 400
`bad_settings`, `POST /runs/{id}/analyse` 400 `no_such_setting`, `POST /settings/defaults` 400 `invalid_setting`.
New: `measuredUnder` on a run's results, `takenOut` on a recalculation (and a page shown recalculated), a preset's
`retired`, and a comparison's `differs` naming a condition its runs differ in. The Impedance `present` leads with
`z1k`, `r1k`, `x1k`, `zMin`. `docs/api.md` has the "Since 0.33.0" note.

**Checked.** The whole suite and the window's self-test, on the simulated analyzer, on the release's own head: 9,252
tests passed and none failed; the self-test passed (13 parts of 13). Every presentation and flag set of the kept
runs in the test set equals 0.32.0's; their CSVs differ only by the driver's rows taken out (69 lines of two kept
Impedance runs). No analyzer and no DAC was used.

## Version 0.32.0, 15 December 2026: the spectrogram in colour; the waterfall and burst decay taken out

**What changed.** The spectrogram is drawn in colour with a colour bar, on every page that has one, and Frequency
response gains one of its log sweep. Two views of Frequency response are taken out. No reading of any run moves: the
spectrogram's look is a view setting, nothing is measured or analysed again for it, and a kept run reads and judges as
it did.

- **The spectrogram in colour.** Every spectrogram (Level & distortion, the Signal generator, Noise & hum, and now
  Frequency response) has a colour bar beside it with its levels in dBV. Its look has four settings, five when a top
  is typed, under Display (under Analysis on the Signal generator page): Spectrogram colour map (Rainbow, the default:
  violet through blue, green and yellow to red; or Violet to yellow, the colours earlier versions drew, even in
  lightness and suited to colour-blind readers), Spectrogram range (how many dB the colours span below the top: 60 to
  200 dB, 150 dB by default; earlier versions drew 90 dB), Spectrogram top of scale (the loudest cell rounded up to
  10 dB, as before, or a level typed, −180 to +55 dBV, to compare runs on one scale), and Spectrogram orientation
  (time across and frequency up, the default, or frequency across and time up, as earlier versions drew it). A cell
  quieter than the range is drawn in the lowest colour and a louder one in the highest; the colours never reach under
  −200 dBV, the lowest a cell holds. Monochrome draws it in greys, bar and all.
- **The lowest bands are left empty.** Bands under two bins of the spectrogram's FFT are not resolved by it: they were
  filled from the nearest bin and showed bright stripes of leakage. They are now drawn empty, set no colour, give no
  reading, and the words under the graph say from which frequency ("below 47 Hz: not resolved at this FFT size"); a
  larger FFT size shows lower. Runs kept earlier are drawn so too.
- **The window, the PNG and the report draw alike.** The same channel (IN L, or IN R with IN L switched off; a
  report made from the window takes the channels it shows), the same colours, span and orientation: every report draws
  each run's spectrogram with the look the window shows today, however it is asked for. A zoom or a note on a
  spectrogram stays on the same frequency and time whichever way round it is drawn, a note made by an earlier version
  too. Changing only what is shown while live runs (the look, the view) analyses nothing again.
- **A log sweep's spectrogram.** Frequency response, with the log sweep, has a Spectrogram view worked out from the
  sweep's recording: the sweep is a line rising across the picture and each harmonic the device adds is a fainter
  line above it. Its Spectrogram FFT size is under Analysis. A run kept by an earlier version gets it when
  recalculated, from its recording, and is still the same as kept; a stepped or noise response says it needs the log
  sweep. Each new log sweep run keeps about 220 kB more for it. Where a long sweep's frames lie further apart than
  their length, the words under the graph say how much between them is not shown.
- **The waterfall and burst decay are taken out.** The Waterfall (CSD) and Burst decay views of Frequency response,
  and their four settings, are gone: they are views for loudspeakers and headphones, and this is not a tool for
  acoustics; Impulse and Step show ringing in electronics. A project kept with them opens on the Gain view, saved
  without them the next time it is saved or closed, as any setting the program no longer has; a preset or setup that
  holds them applies the rest as it did, leaves the view on show as it is and lists them as not applied; a sequence
  runs without them. A kept run keeps them in its record, unread.

**How far readings move.** No figure moves: every presentation, CSV and flag set of the kept runs in the test set
reads as in 0.31.0, and a run of 0.31.0 analysed again is the same as kept. What looks different on a kept run: its
spectrogram is drawn with the new look (Rainbow, 150 dB, time across, a colour bar, the bands under two FFT bins
empty) until the settings say otherwise, and where it is analysed again the settings of a spectrogram's look are no
longer listed among what was assumed. A new log sweep's result has `graph.spectrogram` and no `graph.csd` or
`graph.burst`.

**What programs read now.** Five view settings on `thd`, `gen`, `noise` and `fr`: `sgColours` (`Rainbow` or
`Violet to yellow`), `sgRange` (60, 90, 120, 150, 180 or 200), `sgTop` (`Peak` or `Typed`), `sgTopLevel` (dBV, −180
to +55) and `sgAxes` (`Time across` or `Frequency across`). `fr.view` has `Spectrogram` (`spectrogram` for
`?view=`), `fr.sgFrame` is its FFT size, and a log sweep's result has `graph.spectrogram`. `/plot.png`,
`POST /export/png` and the report draw spectrograms with the new default look. Taken out: the views `Waterfall` and
`Burst decay`, the settings `fr.csdSpan`, `fr.csdWin`, `fr.csdSlices` and `fr.burstPeriods`, and a result's
`graph.csd` and `graph.burst`. Naming one is refused as anything unknown is: `PATCH /settings` 400
`invalid_setting`, `PUT /presets/fr` 400 `bad_settings`, `POST /runs/{id}/analyse` 400 `invalid_setting` or
`no_such_setting`, `?view=waterfall` or `burst` 400 `bad_view`; a sequence sent with them is taken without them.
`docs/api.md` has the "Since 0.32.0" note.

**Checked.** The whole suite and the window's self-test, on the simulated analyzer: 9,244 tests passed and 4 failed;
the self-test passed (13 parts of 13). Of the 4, two held a list of what the settings were and had not been told of
the four settings and two views taken out, one ran the window's code in a host that could not decode a spectrogram (a
log sweep's result now holds one); these were cured in the tests alone, the program's code unchanged, and run again
with their neighbours (194 tests, and 40 on the release's own head: all passed). The fourth fails now and then and
passed three times alone (on the backlog). Every presentation, CSV and flag set of the kept runs equals 0.31.0's. No
analyzer and no DAC was used.

## Version 0.31.0, 15 December 2026: carried items: limits, a converter run's plan before Run, settings edges

**What changed.** Small faults written down by earlier versions, each one that made the program do or show something
wrong, are put right. No reading of a kept run moves: kept runs and kept limits read and judge as they did. Nothing
was renamed.

- **Limits on other readings.** Quick edits of one limit no longer lose one another: edits wait their turn, each is
  made on top of the one before, and an edit made against a limit changed elsewhere meanwhile is refused with a
  message and the editor shows the limit as it is (two exactly equal limits are the same limit: an edit of one may
  be made to either); an edit made in a project that is no longer open is refused, and what is being typed in another
  box is kept. A limit can now be put on a sub-row ("sample peak" under "Peak, true (between samples)") where
  the program keeps the exact figure behind it, and judges that figure alone; the editor shows such a row's whole
  name. A limit kept by an earlier version judges what it judged. "Add a limit" with every result that has a figure
  already limited adds nothing and says so. A change of the limits that can't be saved in the project is not made.
- **A step's limit of 0** is a limit: a sequence's step with `limit: 0` was run with no limit at all. A limit of
  `true` in a sequence file is refused (it was taken as 1).
- **Test sequences.** A sequence file replaced by another of the same size and time is read again (it served the old
  defaults until restart). A new project of another Test sequence, made while Noise & hum is judged by SNR, is
  judged by the noise level with its sequence's default where that sequence gives no SNR figure (it kept the open
  project's SNR limit). A sequence step's warnings follow its run to the Trash and back, and a step of several runs
  reads every one of them, not only the last.
- **A run's flags.** A new run keeps the flags past the first six, so when one of the six is later read as nothing to
  worry about, the next takes its place. A run kept before shows as it did.
- **A converter run before Run.** A DAC sweep's Sweep points hint gives the number of tones that will play, and Data
  logging from a DAC the logged samples and their spacing, both worked out by the program's own planner. A plan Run
  would refuse says so before Run, in the same words, and only that marks the row red: a valid narrow span is no
  longer marked, and the sweep's line in the page list no longer says "0 frequencies" for it. The time beside a
  converter sweep comes from the same plan (none is shown where there is no plan), and the Crosstalk sweep's line
  counts what it plays. A converter sweep now makes one pass: extra levels the analogue sweep left listed in the
  settings made it play the whole run once per level.
- **A converter run's record.** Analysed again, it is given only the DAC answers it kept (it showed "Not asked" or
  "not given" for answers it never had), and a recalculation kept as a run keeps no more of them. A format not asked
  reads "Not asked" in the As played comparison and the report, as the record says it.
- **Settings.** Maximum output's Stop generator level may equal the Start one in the window, as the program always
  allowed. A preset name typed with two spaces is taken as the program keeps it, so the window says when saving
  replaces a preset of that name. A settings change, Undo and Redo among them, that can't be saved in the project is
  refused before any of it is made (the analyzer and live mode untouched; an Undo step stays to be tried again).
  A field typed in and put back unchanged no longer refuses a later edit after another project is opened.
  An analogue Intermodulation page's Next run names its tones with their ratio and level.

**How far readings move.** No figure moves: every presentation, CSV and flag set of the kept runs in the test set
reads as in 0.30.0. Two wordings differ where a kept run has them: a converter check whose format was not asked shows
"Not asked" in its As played comparison and report (was "— (not asked)"), and a converter run recalculated shows
fewer DAC answers where its own settings never held them.

**What programs read now.** A limit rule may hold `under` (the rows its row sits under) and `nth` (which of several
rows of one name) beside `reading`. `PATCH /limits/rules` makes one edit: `{rule}` adds one, `{index, was, rule}`
changes the rule that was `was`, an explicit `rule: null` removes it and a `rule` left out is 400; `project` names
the project the edit was made in (409 `project_changed` where another is open); 409 `limit_changed` where the rule
was changed meanwhile; 500 `not_saved` where the project can't take it. `PUT /limits/rules` still replaces the whole
list. `client.edit_limit_rule` makes the one edit. `GET /results/{m}/readings` has `places`: where a rule finds each
row, null for a row no rule can judge. `GET /dac` and the state's `dac` have `plan` (`{points, parts}` for a sweep,
`{samples, spacingS, parts}` for Data logging, or `{refused}`), and `PATCH /settings`' answer has `dacPlan`. A new
run's record keeps its flags past the first six as `flagsMore`. `PATCH /settings` is 500 `not_saved`, nothing of it
made, where the project can't be written. A sequence step's `limit: 0` is a limit and `limit: true` is 400
`bad_recipe`. A converter check's `present.asPlayed` row for a format not asked has `run` "Not asked" and `why`
null. A recalculated converter run's `answers`, and its CSV's record rows, hold only what it kept. `docs/api.md` has
the "Since 0.31.0" note.

**Checked.** The whole suite and the window's self-test, on the simulated analyzer: 9,199 tests passed and 8 failed;
the self-test passed (13 parts of 13). Of the 8, five watched the planner to prove that nothing plays before a
hookup is confirmed and saw the new plan before Run (it builds specifications only: it now goes by an entry of its
own, and a test proves it opens and plays nothing); one looked for a line of source that had changed; two fail now
and then and passed when run again (on the backlog). The cured files and their neighbours were then run again
(785 tests, and 138 on the release's own head: all passed). Every presentation, CSV and flag set of the kept runs
equals 0.30.0's. No analyzer and no DAC was used.

## Version 0.30.0, 15 December 2026: the program plays to the DAC itself, with sole use of it

**What changed.** With test files played by this computer, the program no longer hands each file to the Mac's own
player and whatever output the Mac has selected. It plays to a device you choose, takes sole use of it, sets the
device's rate to each file's and reads it back, so the Mac has no reason to convert the rate, and nothing else
plays to the DAC during a run. Audio MIDI Setup is no longer needed. It has not yet been tried on a real DAC.

- **Playback device.** Under Signal source, with File playback and Playback mode Automatic (or with Audio device),
  Playback device lists this computer's audio outputs; one that another program holds or is playing through is
  marked. Nothing is chosen for you: a run to no device, or to one that is not attached, is refused.
- **What the program sets.** It takes sole use of the device, sets its sample rate to each file's and a 24-bit
  integer format and reads both back before the file plays, unmutes the device and sets its volume to full (0 dB),
  and hands the samples over as 32-bit floating point, which carries 24-bit codes exactly. Whether the codes reach
  the DAC bit for bit (with no software volume or processing after the program) is not yet confirmed: the window
  says so, and an analogue trial can show the rate and about 20 bits, not the lowest bits.
- **Loudspeakers.** An output the Mac reports as its own loudspeakers is refused. A display or receiver on HDMI or
  DisplayPort, or a headphone output, is offered with one more hookup check: whatever it drives plays the test
  signals at full level. If such an output changes during a run (headphones pulled), the play stops at once.
- **The hookup check names the device** by its name and connection and says what the program will set. Changing the
  device, or the way the files are played, asks for the check again and stops a run that is preparing or playing.
- **The program puts back what it set, and says at once what it could not**, however a run ends: finished,
  stopped, an error, the device unplugged, the app quit or killed (a guard process does it), or the computer
  restarted (at the next start). A setting you changed yourself meanwhile is left as you set it. What could not be
  put back is shown in a banner with what to do in Audio MIDI Setup. The Mac's default output is never changed by
  the program; if macOS moves it while a device is held, a banner says so.
- **A play that runs short, overloads or is handed a buffer layout it was not started for is played again**,
  within the usual five tries, then left out and recorded. A device that changes during a run (its rate, format,
  output, sole use, or unplugged) stops the run. A device with more than one output stream is refused.
- **Audio device as the Signal source works on a real analyzer** with this computer's devices, held for the
  session as the demo's simulated DACs are, and given back by Release. DSD is not played on this route yet.
- **If this computer's audio devices can't be reached**, the program says why and does not fall back to the Mac's
  own player; Manual playback still works.
- **The record of a run** played this way has the rows "Played to" (the device) and "Read back before the files
  played" (each rate, format, sole use and volume read back).

**How far readings move.** Not at all for analogue runs, simulated converter runs and runs kept earlier: every
presentation, CSV and flag set of the kept runs is the same as in 0.29.0. A converter run played by this computer
on a real analyzer is now played at the file's own rate, which the Mac's player did not guarantee.

**What programs read now.** `GET /audio/devices` lists the Mac's devices, each with `default`, `inUse`,
`heldElsewhere`, `speakers`, `drives`, `source` and `sourceCode`; `GET /dac` has `computerPlays` (`"device"`,
`"system"`, `"failed"` with `audioWords`, `"simulated"`); `dac.device` also applies to File playback played by this
computer; the DAC hookup's key has `|to <device id>` and may end `|drives`; a refusal's `condition` may be
`in_use`, `speakers`, `source` or `format`; confirming a DAC hookup with no playback device chosen is refused 409
`dac_device_gone`; two alerts, `dacNotPutBack` and `dacOutputMoved`; a run's record has `playback.playedTo` and
`playback.readBack`, and fills `playback.transport` and `playback.soleUse`; a direct stream's status has `faults`,
`error` and `overloadsCounted`. `TIMBRESCOPE_AUDIO_LAYER=off` starts the app without the computer's audio devices.
`docs/api.md` has the "Since 0.30.0" note. Nothing stored by 0.29.0 is rewritten.

**Checked.** The whole suite (9,153 tests passed, none failed) and the window's self-test (13 parts of 13), on the
simulated analyzer and on a stand-in for the Mac's audio layer that plays through the program's own native
callback. On one real device, an HDMI output without volume or mute controls, with digital silence only: sole use
taken and given up, a second process refused meanwhile; another rate and format set, steady in 0.71 s, and put
back; five seconds of zeros with no underrun or fault; the program's own open, play and close with every frame
delivered; a holder killed and the guard putting the device back in 0.33 s. Setting volume and mute and putting
them back has run on the stand-in only. No real DAC and no real analyzer was used: the first trial with a DAC is
the owner's (`docs/backlog.md`, "Left from 0.30.0"). Two rounds of fixes followed outside readings of the first
build, which chose the first device where none was chosen, fell back to the Mac's own player without saying so,
passed a play with a dropout as clean and could stop putting back at the first error; all are cured and tested.

## Version 0.29.0, 15 December 2026: the words around the names, and the guards that keep them

**What changed.** No name changes and none is coined. Four releases brought the names to the industry's terms; this
one brings the sentences around them along, closes the holes the guards had, and gives a converter sweep's record
the answers typed about the DAC.

- **The prose says what the names say.** The Guide, every (i), the settings' hints and the window's own sentences now
  say **result** for a figure a measurement gives, **acquisition** for one recording analysed, **logged sample** for
  one point of Data logging, and **measurement** where they said "page" and meant one. A live meter keeps its
  reading. Every title, heading and label keeps its name, "reading" in it or not ("Readings by hand", "Limits on
  other readings", the settling choices "Until two readings agree …"): those names wait for a decision.
- **Retired names in sentences.** Sentences that still used a retired name now use today's: Mains frequency, Spot
  frequencies, Playback mode (Manual), DUT gain (input-referred), TPDF dither, Start frequency and Stop frequency,
  Analyzer sample rate.
- **A converter run's hints say what a DAC run does.** A sweep's points: AES17's octave or third-octave points, or
  your list sorted, none above the band edge, with a low and a top tone and 997 Hz added where none is near; DSD
  plays its own points. Data logging from a DAC says it takes at most 120 logged samples and that a time too long
  for them is refused when Run is pressed (and that it is not made from DSD); it is no longer held to the analogue
  limits. The next run's line says "acquisitions of 1.4 s or longer", since an averaged part and the −60 dB tone
  record longer. The planned counts are not shown before Run yet (`docs/backlog.md`, "Left from 0.29.0").
- **A converter sweep's record.** All results gives the DAC's typed answers (what it shows, its filter, mode and
  firmware, its volume, the rate and format it shows) in "The record", as a single-level run does; the report's
  record of the setup gives Computer earthing and the DUT filter, mode and firmware, as typed. A run kept earlier
  shows what it kept: an answer it never kept has no row, and a format not asked reads "Not asked" (it read
  "— (not given)"). The row of the DAC's input word length is named DUT input word length, as the setting has been
  since 0.24.0. A typed answer reaches the CSV as typed, a minus sign included (it could come out as a hyphen).
- **The hint bubble** has the theme's own colours, like the window's other floating messages (it was the theme's
  colours inverted).
- **The guards.** The names test reads every state the window opens (not only each page as saved), holds a
  qualified result to a listed qualifier with the names it may follow, holds a graph's title as drawn and a
  converter record's row names to the list, and takes its retired phrases from the list; a new test holds every
  title, heading and label to its name. The names found and not yet decided are listed, shown as they are. The
  browser tests wait for the window's state rather than a fixed time.

**How far readings move.** Not at all: no figure, bound, standing or verdict changes.

**What programs read now.** A converter sweep's presentation has one more record section, "The record", with the
answer rows and their `typed` places; its CSV has those rows. On every converter page an answer the run never kept
has no row, "Not asked" reads so, and the record's row `DUT input word length` replaces "The DAC's input word
length" (a limit rule kept under the earlier name judges the row under today's name, and a verdict's
`more[].reading` names it as the table does now). The list of names (`/ui/terms.json`) has three more parts:
`retiredPhrases`, `qualifiers` and `unlisted`. A new run stores two sentences by today's names: a converter sweep's
plan note ("… the page's Start frequency and Stop frequency (…) do not narrow it.") and a sequence step's refusal
("Choose Manual under Playback mode …"). Every other key, id and value is as in 0.28.0, the CSV's `table` values
included; some strings of prose differ. `docs/api.md` has the "Since 0.29.0" notes.

**Checked.** The whole suite and the window's self-test, on the simulated analyzer only. Every presentation, CSV
and flag set of the kept runs was compared with 0.28.0's: the keys, names, figures, standings and order are equal
but for what is listed above.

## Version 0.28.0, 14 December 2026: the window with a screen reader and the keyboard alone

**What changed.** The window can be used with a screen reader and by the keyboard alone: a person who cannot see it
can find a page, set a measurement up, run it, and hear its results, its checks and its notices. A sighted person sees
no change but a focus ring where one was missing and, on a measurement's page, a "Skip to the results" link shown only
while the keyboard is on it.

- **Where things are.** The page's title is the one top heading; each settings panel, the next run, the graph, the
  checks, the cards' tables and Run history are headings under it, so a screen reader can jump between them. The top
  bar, the list of pages (the page on show marked), the results, the settings and the status line are each a region
  of their own.
- **Order.** Tab goes through the page in the order it shows things in every arrangement: with the settings on the
  right, with the graph first, and with the settings under the results (the Guide open at 1280 wide), the results come
  before the settings; on the left and above, the settings first. A graph's markers come from the start of its axis.
- **Settings.** Each field says its name, its unit, its hint, how it changed since the run on show and why a value
  was refused. A group of choices is a set of radio buttons and one stop: the arrows move within it, Return or Space
  chooses, and Tab comes back to the choice made. A radio button or a pulldown changed from the keyboard shows what it
  changes at once and keeps the keyboard. A panel's Defaults, a notice's Evidence and a run card's buttons say what
  they are of. A field typed into while a script opened another project changes nothing in that project, and a
  redraw never writes over what is typed in a field.
- **Results.** A card is read as one thing: its name and place, each channel's figure (L and R said as Left and
  Right), its standing, then its Detail. Every table has a name and header cells; a word that has a hover line says
  the line when the keyboard is on it. Each graph is one picture named by its title and described by the lines under
  it; its views are tabs; its readings are in the tables beside it.
- **While you are not looking.** A screen reader is told when a run starts, ends (with its title line), stops, fails
  or waits for you (its whole question), when live readings start and stop, when an error or a warning that stays
  comes up (once a run), what the line at the foot says (Saved, Undone, Done again), and when the analyzer connects or
  is lost: one at a time, in order, never each step of a run's progress.
- **Dialogs and menus.** A dialog (the report, the hookup check, the quit question, the sequence editor, the runs'
  export, the characterisation's) takes the keyboard as it opens, on its first field or its main button, never on one
  that quits, overwrites or deletes (Keep running, Change the name), keeps it while it is open, with the window behind
  it out of reach, closes with Esc and gives the keyboard back to what opened it. The quit question is always drawn
  over the rest, the sequence editor and a dialog typed into among them, and what was typed is there after it. An
  (i) in a dialog opens its words in the dialog; Esc closes the innermost first.
  The graph's menus are menus of items and stay open while the graph is drawn again. After the window is drawn again
  the keyboard stays on the control it was on, or, where that control is gone (a deleted note), on the next one or the
  heading of what held it, never on another control.
- **Guide.** A new topic, "Keyboard and screen readers", in the Guide's Handbook.

**How far readings move.** Not at all. Nothing is measured, judged, stored or written differently.

**What programs read now.** Nothing changes: no key, id, path, setting, stored value, presentation field, CSV or
report changes, and `docs/api.md` has no "Since 0.28.0".

**Checked.** The whole suite and the window's self-test, on the simulated analyzer only. The window was checked in
Chrome, by its accessibility tree and by real key presses. It was not tried with VoiceOver running, nor in the app's
own window (`docs/backlog.md`, "Left from 0.28.0"): how each name, description and announcement is spoken, and
whether the app's web view keeps the headings, the arrows and the dialogs' keyboard as Chrome does.

## Version 0.27.0, 14 December 2026: an old IMD run read as it was made, a quiet range check, limits by kind of device

**What changed.** Three things you decided on 11 December, and two repairs left from 0.26.0.

- **An Intermodulation run kept before its IMD summation method was kept with it** (runs made before 11 November
  2026) is worked out again as it was made: every product added as a power (**Powers**; a difference-tone run read
  against both tones added an order's two products as voltages, **Voltages**, and is worked out so). It was worked
  out with today's setting, 3 dB higher. Recalculate, an overlay, runs side by side, the report, the CSV and the
  command line's re-analysis all give the figures the run stored (the re-analysis uses another value only where you
  ask for one). Wherever the run lists its settings it says
  **Powers (inferred)**, and pointing at it says why: the run's line under the title, the IMD card's Detail, the
  report's settings table and the CSV's details. Opening such a run does not change today's setting: where it
  differs, the settings column says "This run Powers (inferred) → next run Voltages", a change for the next run, and
  its Undo puts Powers back. Runs side by side compare it with the value it was made with. A run that kept its
  setting is as it was.
- **Same harmonics on two input ranges, where no harmonic stood above the noise on either range**, is a quiet
  outcome: listed among the checks as **noted**, "nothing above the noise", with no notice, not counted as
  inconclusive, and no "with caveats" on the run in Run history, on the DAC check page, in the report or in a
  sequence's step. A tone or a channel with nothing to compare beside ones that were confirmed leaves the check
  confirmed. The program reads it from what the check kept: where a harmonic stood over the noise one range up, or
  the record cannot show it, the check is as before. Every other outcome of the check is as before. A run kept by an
  earlier version is shown the same way; its file is not changed.
- **Limits stay off by default, and their defaults are the project's Test sequence's**: the figures its steps judge
  by. A valve line stage's are THD+N −46 dB, response ±0.5 dB, the frequency sweep's THD+N −40 dB and crosstalk
  −50 dB. Noise & hum's belongs to its metric: judged by the noise level, the sequence's level figure or −110 dBV;
  judged by the SNR, the sequence's SNR figure, else none. In Manual mode, and where a sequence gives no figure, the
  defaults are today's. A new project starts with its sequence's defaults; one of the same sequence as the project
  open keeps that project's limits, and a template's limits win. Changing the Test sequence changes no limit: under
  a page's limit, a limit away from its default says "Default for Line stage, valve: −46.0 dB" with **Defaults**
  beside it, and you choose. A project you made before keeps exactly the limits it had.
- Changing one of your limits on other readings no longer rewrites the others under today's names of their rows, and
  Add a limit no longer adds a second limit to a row that has one under its earlier name.
- An IMD sweep's sentence that a channel is not judged ("… and R is not judged.", "… not graded." in an older run)
  is shown as the not-judged check, **Graded against the IMD limit**, "not judged", as the other such sentences are;
  it was shown as a note kept with the run, counted as inconclusive.

**How far readings move.** Only an Intermodulation run kept before 11 November 2026, worked out again: back to the
figures it stored (3.01 dB lower than 0.26.0 worked it out, for an equal pair of products). Nothing else moves, and no
kept run's verdict changes.

**What programs read now.** No key, id, path, stored value or CSV key changes. New: `present.inferred` and the
`inferred` fields of a change in `changes`, `defaultsNow` in `GET /schema`, `limitDefaults` in the state. The
two-ranges check's quiet outcome is `noted` in `present`, and `GET /runs` lists a run's kept flags without it. A new
converter run keeps that check's line in its checks as `ok`. `docs/api.md` ("Since 0.27.0") lists them.

**Checked.** The whole suite and the window's self-test, on the simulated analyzer only. Not in this release
(`docs/backlog.md`, "Left from 0.27.0"): a CCIF run made before the tone reference was kept reads 3.01 dB lower when
analysed again; a sequence run still leaves its steps' limits in the project and turns limits on; the quiet outcome
is tested against the noise kept for the pair of ranges, the record keeping none per range.

## Version 0.26.0, 14 December 2026: the last results and four names take the owner's names (part 4)

**What changed.** Part 4 of the names (`docs/terminology.md`, decided by the owner on 13 December): the results and
words found while part 2 was built, and four names left from part 1. Nothing is measured, judged or stored
differently.

- One thing, one name: the DAC pages say **the maximum output level** where they said "the full-level output", as its
  card already did; the two results named after it are **Mains hum re maximum output level** and **Out-of-band noise
  re maximum output level**.
- A DSD run's levels are **Maximum input level (DSD)** and **Maximum output level (DSD)** (were "Highest usable
  level" and "Output at the highest usable level"), and the DAC check's row **Maximum input level (DSD), for later
  runs**.
- A converter's stepped frequency sweep shows **Frequency response flatness**, as the analogue page does, with the
  frequency it was read against under the figure: "re 997 Hz" on PCM, a DSD run's own 1 kHz tone (was "Response,
  largest departure from 997 Hz"), a run kept by an earlier version too; where a channel has no reading, the card
  says why instead.
- **Noise spectral density** at a spot frequency (was "Noise density"), on Noise & hum, the Signal generator and
  Level & distortion.
- Data logging's ten statistics are the **RMS level**'s: RMS level, mean · first · last · lowest · highest ·
  standard deviation · first to last · lowest to highest · highest less lowest · largest jump (the readings' row
  "Level, span" is RMS level, highest less lowest, as its card).
- IMD's **Level (equivalent sine)** (was "Level, peak as a sine"); Square & triangle response's **Peak-to-peak
  level**; Frequency response's **Lower ±1 dB point** and **Upper ±1 dB point** (were "±1 dB, low end" and "high
  end"); a converter's repeat card **Repeatability**; Maximum output's **Maximum output re rated output**.
- The explanations under a card's (i): the Signal generator's distortion card is **THD, THD+N and SNR**, Frequency
  response's flatness card **Frequency response flatness**, each as its card is named.
- Where your limit cannot judge a figure, the window says **Not judged** (was "Not graded"), and so do its words:
  "Pass on R, L not judged", "so L is not judged", a sweep's "1 point left out, not judged". A step you set not to be
  graded still says Limit checking disabled.
- A job of several measurements that only a script can start is a **batch**: "Batch started", "Batch 1 of 3", "one
  of a batch" (a test sequence keeps its name).
- The sheet where you make or change a sequence is the **Sequence editor**.
- A sweep's notice "Harmonics outside the band" names the setting **Measurement bandwidth**.

A run saved by an earlier version is shown under the new names; a limit you set on a renamed row keeps judging it.
Nothing it stored is rewritten: words an earlier run kept ("not graded") stay as it kept them. Labels you typed for
Data logging's readings by hand are never renamed, and no word you typed or named ("Tap L2", "sweep re L2.wav") is
read out as the maximum output level.

**How far readings move.** Not at all. A new run keeps today's words where it keeps the program's words: "not judged"
in its verdict and summary, and a DSD run's notes say the maximum output level and the maximum input level (DSD).

**What programs read now.** No key, id, path, setting or stored value changes, and the CSV's readings at full
precision keep each row's key. Text that changed: the names of the results above in `present`, the row names of
`GET /results/{m}/readings`, the CSV and runs side by side ("RMS level, first", "Peak-to-peak level", "Lower ±1 dB
point", "Noise spectral density at 1 kHz, tone on"), the words "not judged", the log's "Batch started", a run's "one
of a batch". A limit rule under a row's earlier name is read as today's row. `docs/api.md` ("Since 0.26.0") lists
them.

## Version 0.25.0, 14 December 2026: settings, panels and choices take the industry's names (part 3)

**What changed.** Part 3 of the names (`docs/terminology.md`, decided by the owner on 13 December): 160 settings,
their choices, the settings panels, the read-only rows and the column heads that parts 1 and 2 did not reach now
carry the industry's names, each with its plain hint under the field. Nothing is measured, judged or stored
differently.

- Whose side a thing is on is said: the DAC page's "Its volume control", "Its de-emphasis", "Its power supply" and
  "Its volume setting" are **DUT volume control**, **DUT de-emphasis**, **DUT power supply** and **DUT volume
  setting**; "Output used" is **DUT output configuration**; "Rated output" is **DUT rated output**; "Output level"
  and "Output power" (Level control set at the output) are **DUT output voltage (RMS)** and **DUT output power**;
  "Frequency" in the Generator panel is **Generator frequency**; "Output range" is **Generator output range**.
- Sentences become names: "What are you testing?" is **Test sequence** (its empty choice **Manual mode**); "THD
  counts" is **THD harmonic selection** (Resolved harmonics, All harmonic bins); "Read the tone by" is **Resample to
  FFT bin** (On, Off); "Hold each level for" is **Dwell time**; "If the analyzer is unplugged" is **Automatic
  reconnection**; "Show limits" is **Limit check**; "Graph shows" and "Show" are **Graph**; "The impedance of" is
  **Impedance measured**; "Units" is **Level unit**, "THD and THD+N in" and "Distortion in" are **Distortion unit**;
  "Stop when THD+N exceeds" is **THD+N stop threshold**; and many more, listed in `docs/terminology.md`.
- Panels: **Analyzer input**, **Bandwidth & weighting**, **Generator**, **Acquisition**, **DUT specifications**,
  **Test conditions**, **DUT display**, **Device under test**, **Hookup checks**, **Analyzer characterisation**,
  **Pin assignments**, **Display**, **Results**, **Sampling**.
- Pages: "Square & triangle" is **Square & triangle response**, "Out of band" **Out-of-band tests**, "J-test and
  jitter" **J-test & jitter**; the menu's "DAC" is **DAC: device and path**, as the page is titled.
- Choices are named for what they are: Level control's **DUT output voltage** and **DUT output power**, the stimulus
  **Log sweep** and **Stepped sine**, Idle output's **Generator off** and **Generator on**, FFT overlap's **Auto (up
  to 87.5 %)** and **None**, the demo devices without their articles, the window **Rectangular** (wherever a window
  is named: the graph's line, the next run's line, the CSV's details).
- The harmonics table's heads are **Order**, **L dBc**, **L dBV** and **L phase (°)** (the sort arrow beside the
  name, not in it); the spectral lines' **L · above noise floor, dB**.
- A measurement's own limit is named for what it judges: **THD+N limit**, **Response tolerance (±)**, **Overshoot
  limit**, **IMD limit**, **Crosstalk limit**, **Transient peak limit**; Noise & hum's is **Noise limit**, or **SNR
  limit** with the line "SNR re … dBV: at least this." where it judges the SNR; the level sweep's says the span it
  is judged on in the line under it (every step, where the level is set at the output). Undo says "SNR limit" too.
- A panel you folded stays folded under its new name, and a script that folds one by its former title still folds
  it.

Four names needed the program to work a little differently:

- The DAC's filter, mode and firmware were one typed field; they are three, **DUT filter**, **DUT mode** and **DUT
  firmware**, in the DUT display panel. A project of an earlier version that holds text in the one field shows it
  under the three, as typed ("Typed before as one field: …"), with **Clear** beside it; until cleared it goes into
  every run beside the three, and a run shows it as it kept it.
- What you type of the DAC (the three fields, the one field, its volume) is your words everywhere: given as typed,
  never read as a figure by a limit, never differenced between runs, never counted among a run's results. 0.24.0
  read "What the DAC shows and how it is set" as a figure where it held one.
- **Computer earthing** has four choices: Mains, earth pin · Mains, no earth pin · On battery · Not stated. A run
  that stored "Earthed" is shown as "Mains, earth pin"; "Mains, no earth pin" is new.
- **Analyzer input settling measurement** and **Analyzer attenuator release measurement** are shown Off · On.

A run or project saved by an earlier version is shown under the new names; nothing it stored is rewritten, and your
own words are never changed.

**How far readings move.** Not at all. A new DAC run also records the three new fields beside the one it kept
before.

**What programs read now.** No key, id or stored value changes, but three new keys (`dac.shownFilter`,
`dac.shownMode`, `dac.shownFirmware`) and one new stored choice of `dac.computer` (`Mains, no earth pin`). Text that
changed: a setting's `label` in `GET /schema`, the page titles of `wave`, `oob` and `jtest` (and the CSV's `run` line
that names them), the CSV's details of a stepped sweep's FFT size (`FFT size`, was `FFT size per step`), and the
messages that name a renamed setting. New: `labelsNow` in `GET /schema` (the noise limit named for what it judges
now); `typed` on a record section of `present.record` (the positions of its rows of typed words) and on such a row of
runs side by side. A limit rule on a row of typed words is refused when added (400) and one already kept is not read.
A panel's former title still folds it. `docs/api.md` ("Since 0.25.0") lists them.

**Checked.** The whole suite and the window's self-test, on the simulated analyzer only. Not in this release
(`docs/backlog.md`, "Left from 0.25.0"): the twelve results and four names decided on 13 December that this part did
not reach; a converter sweep's record and the report's settings table still leave out what you typed of the DAC and
Computer earthing.

## Version 0.24.0, 13 December 2026: results, checks, graphs and views take the industry's names (part 2)

**What changed.** Part 2 of the names decided on 12 December (`docs/terminology.md`): the results and their cards,
the checks, the graphs and their views, and what part 1 left, now carry the industry's names where it has one, each
with its plain hint. Nothing is measured, judged or stored differently.

- Results and cards: "Maximum usable level" is **Maximum input level**, "Output at the maximum usable level"
  **Maximum output level**, the DAC check's "Full-scale output" (worked out from the gain) **Extrapolated full-scale
  output**; "Level" on Level & distortion and the Signal generator is **RMS level**; "Channel match" **Gain
  matching**; "Phase between the channels" **Interchannel phase**; "Input for it" **DUT input sensitivity**; "Largest
  departure from 1 kHz" **Frequency response flatness**; "−3 dB, low end" and "high end" **Lower** and **Upper −3 dB
  cutoff**; "Delay, outputs to inputs" **Round-trip delay**; "Closest to −1" **Modulus margin**; "Above the audio
  band" **Out-of-band noise**; "Other peaks" **Spurs**; "Noise through a weighting" **Weighted noise**; "A driver's
  parameters" **Thiele–Small parameters**; Noise & hum's "SNR against 6 dBV" **SNR re 6 dBV**; Square & triangle's
  "Blocks averaged" **Averages**. A converter's: **THD+N level**, **Noise spectral density**, **Intersample peaks
  (ISP)**, **Sample peak**, **Aliased harmonics**, **THD+N range**, **Multitone TD+N**, **Difference-frequency
  distortion**, and in its crosstalk **⅓-octave crosstalk** and **Selective crosstalk**.
- Checks, each named for the thing tested, never with a leading "No": **Active word length (bit toggle)**, **Sub-LSB
  tone**, **Word-length reduction**, **Monotonicity**, **Channel identification**, **Stream continuity**, **DoP
  decoding**, **Bit-perfect**, **Power vs synchronous averaging**, **Frequency stability**, **Stimulus rise time**,
  **Gain compression**, **Zero-data auto-mute**, **Spectral leakage below noise**, **Out-of-band energy**,
  **De-emphasis** (was "No de-emphasis applied") and **Tone found** (was "No tone found"). A check named for the fault
  it looks for (Gain compression, Word-length reduction, Zero-data auto-mute, Out-of-band energy, De-emphasis) says
  what it found between its name and its verdict, in its table, the checks line, its notice, the report and the CSV:
  "Word-length reduction: no rounding to 16 bits shown · confirmed", "De-emphasis: none found · confirmed". Verdict
  words, hover lines and (i) paragraphs are otherwise as they were.
- Graphs and views: a graph's name says "vs", never "against" ("Crosstalk vs frequency", "THD+N vs input level");
  the views **Transfer characteristic**, **Deviation from linear phase**, **RTA (octave spectrum)**, **Spectral
  density**, **Waterfall (CSD)**, **Impulse response**, **THD+N vs output level**, **THD+N level**, **Multitone TD+N
  vs frequency**, **Step response**; the line under a graph's title that names its axes says "vs" too; the settings
  **X-axis** (was "Drawn against") and **Frequency scale** (was "Spectrum's frequency axis").
- Tables and states: the views **All results** (was "Every reading") and **Sweep data** ("Every step"); the column
  heads **Result**, **Status**, **Measurement** and **Type / parameter**; a window's **ENBW** and **peak sidelobe
  level**; a figure under the noise is **below noise floor**.
- A run saved by an earlier version is shown under the new names, in its history, comparisons and graphs' tooltips
  too; nothing it stored is rewritten, and your own words (notes, names of runs, devices and files) are never
  changed. A sentence an earlier run kept under a former name of the opposite sense ("confirmed: Gain held up to the
  target") stays as the run kept it. A limit you set on a result under its earlier name keeps judging the same
  result, is reported under the new one, and the limits editor saves it back under the new one.

**How far readings move.** Not at all. A new run stores what 0.23.0 stored (a converter's view titles, its test
signals' names, its labels and summaries), with three sentences that name a renamed check: a failed check in the run's
flags reads "Channel identification failed" (it read "Left and right not swapped failed"), a converter run's sentence
of its path checks names them so, a check named for a fault with its finding ("In this run, confirmed: De-emphasis
(none found) …"), and a DSD check's note says "the maximum input level".

**What programs read now.** No key, id, path, setting value or CSV header key changes; a result is still found by
its `id` (`present.figures[].id`), a check by its `family`, a view by its `id`, a setting by its key. A failed
check's notice keeps the `id` 0.23.0 gave it ("failed:" and the check's name then). The CSV's readings at full
precision keep each row's `key` as it was ("Channel match, R−L", "Level", a sub-row's "the largest sample") and its
stored `standing` ("below the noise"), the column beside the key giving today's name. Text that changed: a result's,
a check's and a view's `name` in `present` (a check named for a fault has a new field beside its name and verdict,
`finding`, in `present.checkTable.run[]`), `present.record[].title`, a check's summary and evidence, the column
heads ("Result", "Status", "Measurement", "Type / parameter"), a level sweep's `steps.unit` ("dB from the maximum
input level"); the row names of `GET /results/{m}/readings`, of the CSV's readings block and of runs side by side
(`GET /compare` and its CSV): "Gain matching, R−L", "Gain matching, R−L, at 1 kHz", "Interchannel phase, R−L,
largest", "RMS level", "SNR re 6 dBV", "SNR re rated output, …", "Out-of-band noise, 20 to 24 kHz", "Lower −3 dB
cutoff", "Round-trip delay", "Modulus margin", "DUT input sensitivity", "  sample peak", "below noise floor"; the
CSV's step table is titled "Sweep data"; a converter's series labels and view titles as shown say "vs"; a setting's
`label` in `GET /schema` for `tvl.xAxis` and `thd.fscale`, `noise.fscale`, `gen.fscale`; the built-in sequences'
descriptions and step names ("Noise and hum, as SNR re {level}", "THD+N vs input level and gain non-linearity"). A
limit rule sent or kept with a row's earlier name is read as today's row, and `verdict.more[].reading` gives today's
name. `docs/api.md` ("Since 0.24.0") lists them.

## Version 0.23.0, 13 December 2026: the settings, pages and states take the industry's names (part 1 of 2)

**What changed.** The window's settings, their choices, four pages and the words for a run's states now carry the
industry's names where it has one (`docs/terminology.md`: Audio Precision's, the standards', the other analyzers'),
each with its plain explanation kept beside it as the hint under the field. Results and their cards, the checks,
the graphs' names and the column heads follow in part 2 and are shown as before.

- The settings used most: "Each reading lasts" (DAC page) is **Acquisition length**, with the hint "The stretch of
  recording analysed for one result. The tone plays longer."; "Level at its input" is **Generator level**; "Set the
  level by" is **Level control**; "From" and "To" are **Start frequency** and **Stop frequency**; "Steps" is **Sweep
  points**; "Band", "Band from" and "Band to" are **Measurement bandwidth**, **High-pass** and **Low-pass**; "Block"
  is **FFT size**; "Dwell at each tone" is **Dwell time**; "Signal from", "Where the signal comes from" and "The
  tones come from" are one **Signal source**, and "Who plays the files" is **Playback mode**; "External gain" is
  **DUT gain (input-referred)**.
- Some more: "Wait for the input to settle" is **Settling time**, "Settling" **Settling tolerance**, "Capture rate"
  **Analyzer sample rate**, "Round to the FFT" **Round to FFT bin**, "Harmonics counted" **Maximum harmonic order**,
  "Channels that play" **Generator channels**, "Generator shaped by" **Generator EQ**, "Also at these levels"
  **Nested sweep levels**, "A reading every" **Logging interval**, "Listen for" **Acquisition length**, "Mains"
  **Mains frequency**, "Gain before IN L" **Probe / preamp gain (L)**, "Attenuator after the outputs" **External
  attenuation**. Every analogue page's input range is **Analyzer input range (dBV)**.
- A choice keeps what it stores and is shown by its name: the weighting "468" is shown as ITU-R 468, "ARM" as
  CCIR-ARM, "RIAA inv" as Inverse RIAA, "Triangular" dither as TPDF dither, "Outside source" as External source,
  "Test files" as File playback, "This computer" and "I play them" as Automatic and Manual.
- Every renamed setting has a line under its field: the row's own, which says what the setting does now, or where a
  row has none, the list's plain hint (twelve words at most). The Guide's topics, the report's record of a run's
  setup, the CSV's details and the documents use the same names.
- Pages: "Readings over time" is **Data logging**, "Intermodulation" **IMD**, "Common-mode rejection" **CMRR**, and
  "Recipes" **Test sequences**. A recipe is a **sequence** wherever it is written for a person (the creator, its
  messages, the log, the report), and saved setups are **Presets**.
- States and buttons: "Until stopped" beside Run is **Continuous** ("Keeps measuring until stopped; off takes a single
  run."); the bar's "Output off" and "Output on" are **Generator off** and **Generator on**; "Analyse again now" is
  **Recalculate**, and a run analysed again is "recalculated"; a sequence step's "Graded" is **Limit check**, with
  **Limit checking enabled** or **disabled**.
- On the Stepped frequency sweep there is one **Signal source** row with four choices: Generator, Audio device, File
  playback and External source (it was two rows). Each choice sets the project's source and the sweep's together;
  the row shows what the run on show had, and its Undo puts both back. A custom number of Sweep points and a list of
  Levels are typed inside their own rows.
- The names are kept in one list (`app/ui/terms.json`) that the window, the program and the tests read. A test fails
  on a name the window shows that is not on the list, and another on a retired name where a person reads. Names the
  build met that the owner has not decided are on the list as "not yet decided" and shown as they were; their number
  may only go down.

Why: the owner's decision of 12 December, that a thing is named by the industry's word where it has one, and that
names are consistent across the tool and kept so.

**How far readings move.** Not at all: no reading, bound, standing or verdict changes. A run saved by an earlier
version is shown under the new names; nothing it stored is rewritten. One sentence a check stores names a setting
and so reads differently in a new run ("Round to FFT bin Off" for "Round to the FFT Off").

**What programs read now.** The key `dac.readS` is `dac.acquisitionS`. A script that still sends `dac.readS` keeps
working: it is taken as `dac.acquisitionS` and the reply's `notes` say so (defaults and the single revert take it
too; where both are sent the new one wins). A script that reads `dac.readS` from a reply must read
`dac.acquisitionS`. Newly saved settings carry the new key; files of earlier versions (projects, presets, setups,
templates, sequence files, run records, captures recalculated on their own) are read as before, and a record an
earlier version kept may keep the old key. A test file's manifest keeps its field `readS`. No other key, stored
value or choice has changed; paths, the page id `recipes`, the commands and the CSV's header keys are as they were.
Text that follows the window: a setting's `label` in `GET /schema`; the CSV's `run` line, which names the page by
its new title (Data logging, IMD, CMRR); the CSV's details of a weighting, a DAC run's route and player; the
built-in sequences' step "Intermodulation at {level}", now "IMD at {level}"; a DAC run's record, which names its
player row Playback mode. `docs/api.md` ("Since 0.23.0") lists them.

## Version 0.22.0, 12 December 2026: a reading from test files waits for the analyzer's input to settle

**What changed.**

- Through Test files with PCM played by This computer, each reading now starts at least "Wait for the input to
  settle" after its tone starts in the file and after the input range last changed: 2 s by default, 0 for no wait.
  It began 0.25 s after the tone started, and a reading on another range (a lower range, one range up, the first
  range again) about 0.3 s after the change. The time since a change is counted in the frames the analyzer has
  captured since it, and one deadline, held to the sample, serves every reading. The setting, until now the audio
  device's alone, is offered there.
- Each file is long enough for every reading the plan takes with the analyzer's wait for its relays in force and the
  wait before each, the player's largest start allowance included, so none is dropped for want of signal. With the
  wait, a reading that overloads has the part played again on the range up, as one that would run past the file's end
  always had.
  The manifest says what wait a file was written for (`settleS`); a set written for another wait is not played: the
  run writes its own. A record holds at most half a second of the wait; the rest is recorded and dropped a piece at
  a time, so Stop acts within it, and a reading too long for one record with that is refused before anything plays.
- Files you play yourself (I play them) are written and read as before, without the wait, and the setting is not
  offered for them: a copy of a set on another player can't be told from a newer set. DSD files are as before.
- A run keeps the wait it made in its record. A run kept before this version, or made with the wait at 0, is not said
  to have waited: the report leaves the setting out, and a changed setting reads "Not used by this run".
- A part too weak to time the DAC's clock by its own lines gave no figure through test files. Where this computer
  plays them, every PCM part not played between timing tones that has no line the clock fit can use at the capture
  rate, or whose strongest such line is too weak for its reading's length (its level, its frequency and the root of
  its seconds together), now has its file end with the closing timing tone, so the two tones time it where its own
  lines can't: Noise modulation's lower levels, Level & distortion's part 90 dB down, the gain linearity's lowest
  steps and the finest word-length toggles now give figures. A part that times itself (the part 60 dB down by its
  longer reading) keeps its file, and where a part with the tone times itself all the same, this computer stops the
  play once its readings are taken. Files you play are as before, and so are those parts there; a set written for
  this computer's playing is not used when you play.
- With the wait, a reading the file can no longer hold (a span that spent a long reading on a range its pilot showed
  wrong) has the part played again, never left out.
- Readings over time through test files keep their step: the wait between parts now counts what each record takes
  beyond its frames, and no longer ends past its due.

Why: the analyzer's AC-coupled input carries an offset that dies away after a tone starts or the range changes (about
1.7 mV, 0.25 s at the bench). Read as timing at 20 Hz it bent the record's own clock fit and the continuity check took
it for frames lost. 0.10.0 put the wait on the audio-device route, which a real analyzer refuses; the bench's runs
that showed the fault were made through test files, where nothing waited.

**How far readings move.** Through test files played by this computer with the default wait, every reading is taken
later in its file: readings move within their own noise, except the clock fit of a low tone's own record, no longer
bent by the settling (in simulation the 20 Hz fit's drift went from about −0.38 to within 0.005 ppm/s of the 1 kHz
record's, its ratio by about 0.4 ppm), and what is timed from it. A continuity check that failed for this cause now
does not, and the readings it withheld are given. The parts too weak to time themselves give figures where they gave
none. With
the setting at 0, files the person plays and DSD: nothing changes but those parts' files and figures, and the times of
readings over time through test files (each now no later than its step).

**What a run now costs in time.** In simulation, through test files played by this computer, wait 0 against 2 s:

| Run | Wait 0 | Wait 2 s |
|---|---|---|
| Crosstalk, 48 records | 4 min 16 s | 5 min 40 s |
| Converter check, quick | 1 min 17 s | 1 min 43 s |
| Converter check, every check | 3 min 46 s | 5 min 17 s |
| Noise modulation, low level | 1 min 45 s | 2 min 30 s |
| Level & distortion | 1 min 33 s | 2 min 22 s |

A part whose weak tone needs its closing timing tone takes about 5 s more, wait or no wait (the converter check with
every check took 3 min 12 s with the wait off before its weak parts had one). The files are longer than before by
more than the wait (each holds room for the relays' wait and every reading), which costs disk, not run time.

**What programs read now.** A test file's manifest entry gains `settleS` where it was written for a wait; a run's
DAC record gains `settleS` where it waited. A capture from test files with a wait carries
`settle {limitS, leadS, signalS, rangeS, sinceS}` in the run's raw record; with 0 there is none, as before. The
schema's `dac.settleS` is relevant for `source == "Test files"` with PCM and `player == "This computer"` too. More
files carry `closingPilotAt`.

## Version 0.21.0, 12 December 2026: the graph first, the next run's path with the settings

**What changed.**

- A fourth arrangement, "Graph first", beside settings on the right, on the left and above (Layout in the top bar,
  the View menu, ⌘⇧L going round the four). The settings stand as with the settings on the right; on each
  measurement's page the graph comes straight after the title and the run's notices, ahead of the cards, their
  buttons, the checks line, the tables and the history strip. It is moved in the page itself, so the keyboard and a
  screen reader meet it there too, and a control that had the keyboard keeps it when the arrangement changes. A
  card's Detail and Every reading open under the graph, where the cards are. Where the graph has nothing to draw
  (no run yet, a run kept without results or with no graph) the page stands as with the settings on the right; a
  measurement of the page counts from the moment it starts. The DAC check page keeps its verdict and summary first.
- With the graph first, where the person has set no height, the plot is drawn as high as the window leaves it under
  its head, between 300 points and the height stored, so its axis is in the first screen. The height is reckoned in
  the draw that shows it and does not change while the page measures; a height the person drags is theirs.
- The line "Next run: …" left the title block for a box at the head of the settings column, headed Next run, above
  the card of changed settings: an item a row (what plays; the device's outputs; the analyzer's inputs; how it is
  captured or read), a second thing an item says (after a colon or ", then,") on a row of its own, its (i) kept. A
  DAC's outputs are named as the DAC's ("the DAC's unbalanced outputs"), never "its". A row is split, and begins
  with a capital, only at the program's own words; a name keeps its letters, a colon in it included. The title block
  is the page's title, the run's line and its flags; every graph stands 28 to 45 points higher in each arrangement;
  seven pages now show 300 points of the plot with the settings on the right.
- The cards' buttons (Cards…, Analyse again now, Every step, Every reading) no longer stand on the checks line:
  where the last row of cards is full they have a row of their own under the cards, at every width. From 1240 to
  1439 wide they still stand in the room a last row of cards leaves.

**How far readings move.** Not at all: no reading, bound, standing, verdict, stored record or file changes.

**What programs read now.** The window's arrangement has a fourth value: `POST /api/v1/window` takes the command
`layout-D`, `layout-next` goes round four, and the window's `layout` reads `D` with the graph first; its
`plotHeight` is the height drawn, a fitted one included. The Guide's texts (what `GET /api/v1/help` returns: the
arranging topic, the next run's topic, where the changed settings are counted, the keys and the tour) and the route
list's words for `POST /api/v1/window` (the endpoint index) changed. Nothing else: the presentation, the CSV and the
report are unchanged (the next run's path is the window's own words).

## Version 0.20.0, 12 December 2026: the report and the CSV say what the window says

**What changed.**

- The report (PDF) and the CSV say what the run's page in the window says. Each is made from the run's presentation,
  taken as the window takes it, and its words go through the window's own word passes (a twin in the program, held
  equal string for string): every name, standing, reason, notice, check and result is the window's, with no clause
  number, no code (L1, L2, K1, a part's code) and no file name; a part is named by the stimulus it played.
- A report of one run has no cover page. Its first page carries what the window's first screen carries: the report's
  own lines (project, device, analyzer, when and by which version), the run line, the notices, the DAC check page's
  verdict and table (then its cards and other notices, as the window orders them), the cards (each channel's
  figure, how it stands and why, the limit's grade), what was not measured, the checks one line each, and the first
  graph. Then come the other graphs, the figures no card gave, the page's tables and steps, the evidence of the checks
  not confirmed, the DAC as the run played it, and the record of the setup: one setting a row, by the name the
  settings panel gives it and each option in the panel's words ("Log sweep", "1/24 octave"). A report of several
  runs keeps its summary page, each run named by its lines from the history strip.
- A new report section, "The full record", off by default: every reading procedure by procedure and the evidence of
  the confirmed checks, chosen alone or with the others. Without it, where something is left out, one line says what
  and that the run's CSV holds it.
- A graph is headed as the window heads it: the view's name, then what is drawn against what; the left channel's
  trace comes first in its legend.
- Every table in the report is aligned: the head sits over its column, figures are right-aligned with L and R side by
  side, words wrap in their own column, and a figure is never parted from its unit. A table too wide for the page is
  split by columns, a row is kept whole on one page where it fits, the head is drawn again on the next page, and a
  heading is never left at a page's foot. A row taller than a page goes on over the next.
- One record a row: the evidence of each check, a sweep's steps and the page's own tables (Noise & hum's mains lines,
  the response's marks, the levels a maximum search tried) are in the report and the CSV as the window shows them. A
  note many rows share is said once, and a figure of both channels is written once.
- Figures are written as the window writes them: a level with its "+", nought unsigned, the minus sign "−", and the
  two channels of one reading to one place, in the report, on its graphs (axis, title, legend) and on a picture. A
  CSV keeps to plain signs for programs: "-" for a minus, and no figure starting with "+", the series summary too;
  what a person typed (a run's name, a note) stays as typed.
- An analogue Level & distortion run keeps its readings that no card stands for (output volts, fundamental, the peaks,
  the shares of THD+N, phase) in a table of their own.
- Pictures and the report: Spectrum and Bands are drawn in the page's units, less the external gain the run is drawn
  with, as the window's trace is. An overlay is drawn with its own run's external gain. A DAC sweep's overlays are
  drawn at the channel on show. The DAC check page's "Checks" graph draws the page's first view, as the window does.
- Shorter: on these runs the DAC check went from 14 pages to 4 (9 with the full record), the DAC Level & distortion
  run from 57 to 8 (47), the level sweep from 93 to 11 (19), the frequency sweep from 67 to 13, the crosstalk sweep
  from 34 to 4, and Noise & hum from 12 to 3 (10). The analogue runs keep their 2 or 3 pages.
- A report of two DAC runs with the runs together no longer runs on without end; making a report or a CSV no longer
  keeps the window waiting while it reads, analyses or presents a run.
- A run saved by an earlier version still makes a report and a CSV. Its run line says which version saved it, and
  whatever it never kept is said as the window says it.

**How far readings move.** Not at all. No reading, bound, standing or verdict is computed differently. The report and
the CSV write the same values in
the window's words. Every number in the CSV is the value it was, in its block, row and column.

**What programs read now.**

- The run's CSV (`GET /runs/{id}/data.csv` and a report's CSV). The detail rows keep their keys. Each of the run's
  notices is now a row `notice`.
- The readings table's head is now `reading, L, R, how it stands, table`. The first three columns are as before; the
  last two are new.
- Its rows are "Every reading" as the window opens it, named by the page's names. A program that found a row by its
  stored label should now use the page's name, or read the readings at full precision, whose `key` is unchanged. What
  many rows share is said once, in rows of their own (`table` "Applies to several readings").
- Text cells write figures as the window does, but with "-" for every minus sign and no leading "+" (also in names
  and notes). Each channel's figure is under its own head (a run of the right channel alone: under R).
- New blocks: the page's own tables (`table, <title>`, its head the next row, its notes after its rows), and the
  checks (`check, word, detail, at`), now for analogue runs too. Each check's evidence is a block `evidence, <name —
  result>`, one record a row, its notes after. The DAC checks no longer run their records together in one cell.
- Every run's CSV now has the block of readings at full precision, analogue runs included, with the DAC's head and
  columns: a row a reading and channel, the number as the run holds it, its unit and bound each in a column of its
  own, keyed by the presentation's figure id, a row for each channel the run holds a number for, each number in the
  unit it is held in whatever the Display settings. A spreadsheet or script can take every number as a number.
- A converter's sweep keeps in its CSV the run's own lines its readings always gave (mains frequency, clock offset,
  the word length the system reports), as rows of "The record".
- A DAC run's readings at full precision keep their columns, numbers and ids. Their words (label, reason, standing,
  named, departures, notes) are the page's.
- A series' label and its units are in the page's words ("dB from the maximum usable level"). The tone's spectrum is
  headed `the spectrum shown`.
- Runs side by side as a CSV: the same heads, with names and cells in the page's words.
- `POST /report` takes the section `record`; in its reply's `views` the DAC check page's "Checks" is named by the
  first view the window shows for it.
- The JSON is unchanged. docs/api.md, "Since 0.20.0", lists each change.

## Version 0.19.1, 11 December 2026: the window at 1280 wide

**What changed.**

- The window at 1280 by 800, a laptop's, laid out for that width. From 1240 to 1439 wide the list at the left and the
  settings column are a little narrower and the page's margins and gaps smaller, so the cards of a run take three a
  row where they took two, and four in one row where every figure fits its card whole (else two by two, as before;
  while the page measures, once two by two they stay so until it ends, so the graph never jumps).
- The settings stand beside the results only while the page's column holds both (940 points or wider). With the
  Guide open at 1280 they go under the results, settings on the right or on the left alike, where they had been
  squeezed beside a strip of results under 300 points wide: the DAC check page's summary no longer runs into itself
  with the Guide open. The same holds at 1440 with the Guide open.
- The page's title has Limits and Report… beside it on its own line; the run's line, its flags and the next run's
  line take the whole width under them. A card's Detail sits on the line of its standing, the reason under both.
  From 1240 to 1439 wide the cards' buttons stand in the room the last row of cards leaves, or at the right of the
  checks line where they fit whole there; Every step and Every reading keep together at the right.
- The graph's head: the line that says what the graph shows wraps beside its title, and the views share that line
  where they fit; the tone's line wraps beside the tone's choice. From 1240 to 1439 wide the line that counts and
  explains the traces stands under the plot.
- Every reading, the checks' evidence and a sweep's steps fit their column where their columns allow, at 1280 and at
  1440: a name or a reason wraps sooner, figures never. A table with more columns than the column holds (a frequency
  sweep's steps from the analyzer's generator) scrolls in its own box with its first column held at the left, in its
  row's colour and clear of the box's fade, a rule at its edge while the table is scrolled: at every width, 1440 too.
- The top bar keeps a short project name whole beside the window's own buttons; a panel's chip wraps in its head, so
  its Defaults and (i) stay inside the panel; the Project and Analyzer pages' panels keep to two or three across
  where the column is narrow; with the settings above, the fold of panels a run does not read is as wide as a panel.
- Every graph stands higher on its page at 1280 by 800. Four pages now show 300 points of the plot's height without
  scrolling (a DAC's Readings over time and Wow & flutter, Maximum output and Impedance); the others do not yet.
- No name, figure, card or setting is hidden, shortened or reworded, and no figure is set smaller: only gaps and
  paddings are. Measured in Chrome; the app's own web view has not been looked at 1280 wide.

**How far readings move.** Not at all: no reading, bound, standing, verdict, stored record or file changes.

**What programs read now.** As before: the API, the presentation, the CSV and the report are unchanged.

## Version 0.19.0, 11 December 2026: one way to write a figure; the small faults of graphs and tables

**What changed.**

- A level carries its sign everywhere the window writes one: a level in dBV, dBu, dBFS, dBr, dBW or dB SA-CD above
  nought is written "+7.730 dBV", below it "−10.0 dBV", nought "0" with no sign; a bound keeps its sign after the
  bound ("> +7.730 dBV"). Cards, tables, the run line and the line under it, notices, checks, Every reading, the
  settings' hints, the history strip, a graph's axis of levels, its cursor and its pins. Volts, watts, %, Ω, Hz, a
  density (dBV/√Hz), a step between levels and anything you typed or named carry none.
- One rounding rule in the program and the window: a tie goes to the even digit, a figure that rounds to nought has
  no sign ("0.000", never "−0.000" or "+0.000").
- The two channels of one reading are written to one place: brought to the larger's unit prefix and written at the
  finer of the places each was written at, never coarser, a bound rounded outward. "0.000007 %" beside "0.0000074 %"
  reads "0.0000070 %"; "> 0.741 W" beside "> 0.74 W" reads "> 0.740 W"; "−100 dB" (−100.4) beside "−99.6 dB" reads
  "−100.4 dB". A pair with a dash, a word or a nought in it is left as it is. The window's readability check now
  finds a pair written to two places.
- Limits, the runs side by side and the CSV read every figure as 0.18.0 wrote it: nothing that grades or
  compares reads the window's new writing, and a DAC crosstalk sweep's CSV has no columns for the new full-level view.
- The history strip names the run on show by its first two cards, a line each, as the page shows them (a card hidden
  with Cards… is not named, and with every card hidden the line the run stored); a long line drops the words after
  the unit first ("CCIR-RMS"), gives the two channels as "117 / 116 dB", then shortens the name by a fixed list
  ("Dyn. range"), never the figure, the whole line in its hover. What the run stored is unchanged; the other runs keep
  the line each stored.
- Level & distortion's level card follows the Display units (dBV, dBu, V, dBr, W), the level in dBV beside it; with
  no load named, watts give way to dBV; a clipped level stays a bound in every unit.
- A crosstalk margin "at least … dB above the analyzer's own" is rounded down once, from the margin itself, never
  over it; under the three-times rule's tenth it is given to the hundredth.
- Graphs of a DAC sweep: the cursor reads every trace (it stopped at six), in the legend's order, each figure one
  decimal finer than its axis as zoomed, or as the page's table writes that quantity; two measurements that coincide
  are both drawn and counted ("4 traces, 1 of them lying exactly under another"); a view of bounds says what its
  rings mean ("ringed: a bound; the true figure is at or below it").
- A DAC crosstalk sweep's readings at full level are drawn: the view "Crosstalk at 0 dBFS, at the tone".
- A crosstalk sweep's rows are decided in one place for the table, the graph and the picture (a picture of one
  direction too): a point of one direction pairs with the closest of the other within the sweep's spacing, two points
  of one direction are never one row; where the two were read apart, the row's hover gives both. "Heard no tone", "the
  hum beside it" and "read again" mark the one point they were made for, never its close neighbour.
- A note three or more neighbouring steps say is said once above the table ("12 steps from −70 dBFS down: …"), only
  over the rows that say it, "down" only where the levels fall through them, and back on its rows when the table is
  sorted otherwise. "Every step: …" only for what every row says; "read 2 times" says "every step but those left
  out" where a step was left out.
- A DAC's Every reading: a figure with no channel of its own (the gain matching, the stream's clock) is one cell
  across L and R, set left; the table says once under its head what such a cell is. One reading is written one way on
  the page: the mains lines, a harmonic under the noise and its note, a difference with its sign, a list of readings,
  a time of nought; a note said once for both channels says "(both channels)". A figure in a sentence (a check's
  words, a
  note) stays as that sentence wrote it.
- A one-channel maximum search's table of levels has no column for the channel not played; its title says which.
- Words: a DAC Level & distortion's FFT sizes give no time and its hint says what the size is for; the rows a DAC run
  does not read are left out of its page; a clipped run is never told a lower range would read less noise, nor offered
  a higher one it already has; an external gain not yet applied says "Once applied"; "On its row" names the row;
  "Analysed again once the measurement ends" fits on one line.

**How far readings move.** No reading, bound, standing, verdict or grade is computed otherwise, nothing a run stores
changes, and limits and
comparisons read what they read before. What is shown moves: a level's "+"; the digits of a pair (a decimal more,
from the value; never fewer); a tie rounded to the even digit in the window; Level & distortion's level card in
another unit when the Display units are not dBV; a crosstalk margin "at least", by 0.1 dB at most; the strip of the
run on
show; crosstalk rows where the directions were read a little apart.

**What programs read now.**

- `present` strings: every level above nought in a card's `text` and `alt`, a table's cells, the run line, notices,
  checks' words and `record` carries its "+" (`"2.917"` with unit dBV is now `"+2.917"`).
- A card's two channels' `text` share decimals and prefix (`"0.000007"` may read `"0.0000070"`); `value` unchanged.
  An analogue Level & distortion run's `level` figure is in today's `thd.units`, its `alt` in dBV.
- Added: `present.headline {text, parts, marks}`; a step table's `groups` (rows and `flags` unchanged); a crosstalk
  sweep's `steps.align` and `rowTips`; a DAC crosstalk view's `align`; a DAC sweep view's `places`; the view
  `crosstalk-full`; a record section's `once`; the crosstalk baseline's `aboveRaw` in `directions[]` and `channels[]`.
- `allRows` holds only a note every row says ("read N times" adds ", every step but those left out" where one was).
  A DAC record note shared by both channels is headed "(both channels)", no longer "(left)" (window only). A
  one-channel maximum search's `steps` has no columns for the channel
  not played. A DAC record's notes give a floor under the noise as its bound, and a note alike for both channels once.

## Version 0.18.0, 10 December 2026: the window never waits on a recording

**What changed.** Whatever needs a kept run's recording is read off the window's path (issue #5, item 4, carried
with steps 6 to 10): an analysis again under today's settings, a DAC tone's spectrum drawn from its raw capture, a
spectrum's columns for another axis, a zoomed stretch and a run laid over the graph analysed as the page is set. Each
is a read with an identity (the project, the run, what it is for, its settings), worked out with the program's lock
released, so the state, the other pages, the settings, Run history and Stop answer meanwhile. On a long DAC run (a
Level & distortion run of 28.8 MB, a frequency sweep of 35.5 MB) an analysis setting changed while the run is shown
analysed again held the whole window for 23.5 s and 21.7 s; it now answers in under 0.1 s.
- **Said in place.** "Analysing its recording again…" over the cards, "the earlier analysis is shown meanwhile", the
  run line "being analysed again", the setting it applies tagged "Being applied", and Show as measured to stop it;
  the graph says when it reads a tone's spectrum ("what the run kept is drawn meanwhile"), another axis or a zoomed
  stretch.
- **One read at a time, the newest wins.** A change while a run is analysed again waits for the one at work and
  takes the place of any still waiting: no pile of analyses, never an older result over a newer one. A unit changed
  meanwhile moves nothing of it. A read always ends. While a measurement captures, reads wait, and every place
  that names one says it waits for the measurement to finish; a live view holds none. The window never holds a
  request on a read: it is answered at once and asked again once the read has ended, and told why if it failed.
- **A failure said as what it is.** The earlier analysis stays, said "the earlier analysis is shown, without the
  last change", with why; the setting it could not apply is tagged "Not applied".
- **Never the run before, nor the run to come.** While another run is fetched or could not be, the limits box,
  Other peaks, the harmonics, the stretch, the steps, the settings column's hints and the graph's views show nothing;
  "Reading run r0002…" says which. The box "This page's limit" words its verdict as the card does ("PASS on L").
- **Overlays end drawn or say why not**, never drawn with an analysis fetched before a change; an earlier DAC sweep is
  laid on a DAC sweep at the level chosen; the runs side by side of DAC sweeps say a whole run's departures once.
- **External gain, one truth.** The gain a run's figures are drawn with is said with them everywhere (Level card,
  spectrum, Bands, headline, readings, picture), an overlay with its own; a run made before the setting is drawn at
  the analyzer's inputs and says so; one that kept no load says its watts use today's.
- Axis ticks carry the decimals their step needs ("−115.5", never three "−116"); a dBFS axis tops out near 0.

**How far readings move.** Nowhere: no reading, bound, standing, verdict or grade is computed otherwise, and a run
stores what 0.17.1 stores. What is shown can differ from 0.17.1: Level & distortion's Level card is less the external
gain the page draws with (0.17.1: at the analyzer's inputs, while the spectrum took today's gain off); a run shown as
measured is drawn with its own gain (0.17.1: today's), an overlay with its own; an earlier DAC sweep is drawn on a
DAC sweep (0.17.1: left out); a failed analysis again leaves the earlier analysis on show (0.17.1: as measured).

**What programs read now.** The same readings and records; `docs/api.md`, "Reading a run's recording", lists what a
0.17.1 script meets and what to do: the second "Analyse again now" joins the first (no 409 `busy`); `GET /results`
waits while the run is analysed again, "Analyse again now" included, then 503 `still_reading` after 600 s, and
`?wait=0` answers at once with `reading` (on overlays, zooms and the runs side by side: 409 `still_reading` or
`held_for_measurement` at once, then the kept result); every wait has one limit; the stamp moves twice; a failure is
`readFailed` and `readFailedKeys`, not the state's `error`; "Analyse again now" that can't read the recording is 409
`no_recording`; a zoom can be 409 `superseded` or `project_changed`; an overlay is graded with the limits of the
analysis it returns. New: `reading`, `readsLanded`, `analysing`, `analysisMode` in the state; `extGainShown` and
`measuredWith` in the results; `wait: false` on POST …/analysis and …/open; `?wait=0` on …/readings; `POST
/selftest/reads`. The client's own `timeout` (30 s by default) is shorter than an analysis again of a long DAC run:
give it a longer one.

## Version 0.17.1, 10 December 2026: the words guard over everything the window shows

**What changed.** The last step of the presentation rework (issue #5, item 4, step 10): a guard that reads, in the
window itself, every page in every state a run of it can leave, on an analogue project and on a DAC project by both
sources (test files played by this computer first, then the audio-device route, PCM and DSD), with the stops at the
bench, the Guide, the Report dialog, the Trash, the recipe creator and a recipe's progress, the limit curve editor,
the
live view and what the graph draws on its canvas; and, where they are made, the errors, refusals and toasts. It fails
on a clause or section number, a code or internal key (the program's own part names among them), a file name or path,
a figure or unit that can't be read (a unit in the wrong case or said twice, a hyphen for a minus) and a retired name.
What it found is said in words where it was said in codes. Nothing measured, judged or stored changes.

- **No clause numbers, codes or keys on the screen.** A DAC run's words name the standard's two levels as the window
  does everywhere ("relative to the maximum usable level", "the full-level output"), never L1 or L2; a setting's or a
  function's name and a design section after a reason are left out; a part named by what it is wherever its code stood
  ("the record of the signal modulation noise", "a PCM tone at full scale"), a tone's code by the level it played in
  the
  run's own figures (with a maximum usable level of −3 dBFS, "t1" is −4 dBFS; a run in the history: "1 dB under the
  maximum usable level"); a sample format in words ("48 kHz, 24-bit integer"); a band by its words ("20 Hz – 80 kHz").
- **A person's own words are never changed.** The list that takes clause numbers out of a run's stored words takes
  only the numbers earlier releases stored, and is never given a person's own words or a name the system gave: a
  project's, device's, DAC's, run's or recipe's name, a note, a file's name, what was said of the DAC, its firmware
  and
  filter keep "(5.1.3)" and "(4.2)" as typed. A frequency after "low-pass of" ("12.5 kHz") is kept whole. The program
  and the window take out the same numbers, held to one table of cases.
- **One name for one thing.** A check has the name its page gives it everywhere, Run history included ("No dropouts",
  "Bits in use, by toggling", "Output level vs maker and past runs"), and a flag names it once ("No dropouts failed:
  left: …"). A check the shorter set doesn't play is "not played" everywhere on the page, its row included. The value
  line says the
  choice's own label ("Rate, level and continuity"). Gain non-linearity has that name in its table and its views. A
  reading and the analyzer check's copy of it are said once. "Every reading" and "Hide every reading" open and close
  the
  readings wherever they are offered.
- **True where it stands.** A DSD run's levels are in dB SA-CD, with their sign ("+3.1 dB SA-CD"), never dBFS; a step
  is named once ("20 Hz, −1 dBFS", never "dBFS dBFS"). A band read to the capture's reach is named so on the page, in
  its hover and in Run history ("40 kHz to 86.4 kHz"; a run in the history not shown: "above 40 kHz"); the stream's
  own
  figure keeps its band. A run's history card says "the DAC" only of a run the DAC played, by the run's own record;
  the limit beside the graph takes its unit from the run's own verdict, in its hover too. A run's summary no longer
  says "Path checked for rate and word length only" beside what the run in fact checked. The characterisation's notice
  offers nothing for balanced inputs and says this version makes none for them. The Signal path page of a DAC project
  says the DAC's outputs go to the inputs and the analyzer's outputs only for the pages it plays. The next-run line
  and Set now say
  alike when no device is chosen. A clipped input is named as such in a run's checks, never "Note kept with the run".
- **A record in words.** A DAC run's record says its units and readings as written (dB, Hz, THD+N), a sample format
  and an intermodulation pair in words ("the pair of 19 kHz and 20 kHz", "the high-frequency pair"), a signal by its
  kind ("rate check", "low bits"); the other-peaks table scrolls sideways rather than squeeze a figure; a recipe's
  progress names a pair's tones rightly ("19-20k" is 19 and 20 kHz).
- **Last words put right.** The stream as sent through a band said with the band as read; the Signal path's pins on a
  DAC project say what a DAC run connects; a listening page on a DAC project hears "the DAC"; no "Characterise"
  offered
  for balanced inputs in a check's evidence either; a figure never cut by the words for the maximum usable level
  ("−20.0 dB from the maximum usable level"); a history card says its own run's levels; a DSD file to play is asked
  for in dB SA-CD.
- **No overclaims.** Switch-on pop's range says the inputs are rated for ±56 V; Impedance: "A meter's reading is
  closer"; the AES17 recipe "checks the path".
- **Words.** "This run" and "shown" for "on show", "card" for "tile" (the window, the Guide, toasts); a hover's
  "About …"
  keeps a name's capitals ("About THD+N"); "the level you set under At most, −10.0 dBV"; nested brackets one less
  deep;
  refusals and notes without clause numbers or setting names.
- **The window's readability check** also fails a bound with no figure ("≤ dBV", "> — dB"), a dash before a unit
  ("— dBV") and words cut by their column, from the window's own units; a column of signs or of units and a cell's
  decoration never count.

**How far readings move.** Nowhere: no reading, bound, interval, standing, verdict or grade moves, and a run stores
what 0.17.0 stores apart from the words below.

**What programs read now.** The same readings, bounds, standings, verdicts and stored records of past runs. Beside
words, a program reads these differently from 0.17.0:
- the runs list's entry of a run the DAC played carries `dac: true` (entries made before have none);
- every presentation carries `typed`, the run's own words a person typed or the system named (the window sets them
  aside, as the program does, so no rule changes them);
- a check the shorter set of path checks does not play has the word `not played` (`labelWord`), the cell "with the
  shorter set of checks";
- a DAC level sweep's `steps.unit` names what its `axis` holds: "dB from the maximum usable level" for PCM (the axis's
  figures as before), "dB SA-CD" for DSD; a DSD level step's name and level choices are in dB SA-CD, a level over full
  scale with its sign ("+3.1 dB SA-CD");
- Maximum output's `steps.note` keys only the signs its table holds (empty where none);
- `/readings` and the record's rows say a file header (every margin, where its signal starts, its pilot's edge), an
  earlier record's repeats (every reading, one with no figure as "—"), a record's keys (units in their case: dB, Hz,
  THD+N; "output at full scale" in dBV; a figure by channel with its unit), a signal's kind, a sample format and an
  intermodulation pair in words;
- view, card and check names worded anew (among them "Gain non-linearity", "Harmonics against level, in dBc",
  "Worst crosstalk", "Margin over loopback"), and the built-in recipes' step names (a run keeps the `recipe.stepName`
  it was made under; nothing finds a step by its name: a recipe runs, resumes and reports by its steps' order);
- an analysis that failed for want of part of its recording says so in its error, its detail in the app's log file;
  `nothing_on_show` says "is shown" (its code unchanged);
- the words new runs store in a few notes and refusals: no clause or section numbers (the pilots' timing, the
  low-level tone, the PCM full-scale tone, the highest usable level of DSD, the clock's scatter), no setting's code
  name, a band as the Band setting names it ("20 Hz – 80 kHz").

## Version 0.17.0, 9 December 2026: what changed since this run is said in the settings column

**What changed.** The notes beside a measurement's title about changed settings are gone ("Next run: Measure, Level
[Undo] (i)", "Applied: …", "Changed since: …"); the settings column says it instead, on every measurement page and in
every layout (issue #5, the rework asked for on 8 December). "This run" is the run whose results are on the page.

- **A card at the top of the column**, there only while settings differ from this run: "5 settings changed since this
  run", with Undo all (one setting: Undo; it puts each back as this run had it, one step for the top bar's Undo; its
  hover line says when the readings on the page go back too) and an (i). The line under it says where they are, adding
  up to the count: "4 marked on their rows (2 in folded sections) · 1 set on another page:". Pressing the count takes
  the keyboard to the next changed row's Undo, or to the head of the fold that holds it. With nothing changed, no run on
  the page, or live readings running, the card is not there. A recipe that set any of them is named in the card.
- **Each changed setting's row** is tinted, with a rule down its left edge and its tag (Next run; Applied: the readings
  on show use it, or draw it with today's value, as the units are drawn; Not applied: they do not yet, the run being
  shown as measured), and gives both values as its control
  writes them: "This run 1000 Hz → next run 2000 Hz", or "Was Hann → now Flat top" for one the readings already use or
  are to use; "Not recorded with this run → …" for a run made before the setting existed (its Undo puts back the
  default, and Undo all says so), "Not used by this run → …" for a setting this run did not read (a control's showing on
  one view of the graph is no sign of what the run read); a value whose unit hangs on another setting (a level sweep's
  own list in volts or watts) in the unit each side had; a live view held after Stop: "When it
  stopped 1000 Hz → next run 2000 Hz". Each has an Undo of that setting alone.
- **A folded panel** says in its head how many of its settings changed and of which kind ("1 for next run", "1
  applied", "1 not applied", "2 changed" for a mix); nothing is opened for you. A page not read on a DAC project counts
  its changed rows on the line that folds its panels.
- **A change the column has no row for** (the sample rate, the wiring, the gain before the inputs, the attenuator after
  the outputs, the output range, the load, a DAC's format, rate, level and its other settings) has a row of its own in
  the card, under the page it is set on (a link to it); a setting of the page's own whose control another choice hides,
  under "No control showing now"; one the window has no control for, under "Set by a recipe or a script". A row folded
  with panels a DAC run does not use stands in the card alone, under that fold's name; a change under a row's own fold
  (the DAC check's "Not read by the check") is counted on that fold, and the count goes to it.
- **An Undo does what it says.** Where putting a setting back moves another by the rules that tie settings together
  (Noise & hum's weighting and its detector), the other goes with it and the window says so; where that other is a
  recipe's, or what is put back is not valid with what stays (a sweep's start above its stop), nothing is put back and
  the row says why. Undo all leaves nothing behind (a setting hidden by another goes back with it); the load put back
  keeps the rating into the load it is into. After an Undo a field's refused text and its red mark go and the top bar's
  Undo says it at once, as after any change; a failure after the settings were written is said as any change's.
- The Guide's "Changed settings", "Settings", "The signal's path, in a line" and "Undo, Redo and Defaults" say what is
  now on the screen; the self-test's two steps about changed settings are made on the column.

**How far readings move.** Nowhere. No reading, bound, standing, check word or grade changes; what a run stores is as
0.16.0 stores it. Which settings count as changed, and the value a revert puts back, are as they were.

**What programs read now.** Each item of `changes` (in `PATCH /api/v1/settings`'s answer, the state and
`GET /api/v1/results/{m}`) carries `was` (the run's value, or the default where its record does not hold it),
`recorded` (false then), `used` (false where the run did not read the setting, judged with today's view settings) and,
for an applied one, `inReadings` (true on a run shown as measured for what every page draws in today's settings: its
units, THD's unit, a level's dBr reference and value).
`POST /api/v1/settings/revert` takes, beside `{measurement, kind: "run"|"applied"}`, `{measurement, kind: "all"}`
(every change but a recipe step's) and `{measurement, group, key}` (that one setting); it puts back only what `changes`
lists (nothing under live readings of that measurement), by kind to a fixed point (nothing left behind); its answer adds
`reverted`, `with` (a second setting that moved, from the settings before against after) and `history` (the top bar's
Undo and Redo); 409 `set_by_recipe` where a recipe's setting would move, 400 `invalid_setting` where what
is put back is not valid with what stays, 400 `bad_request` for a field that is not text or a kind beside a group and
key. The client's `revert` and the command line's `revert M all|group.key` follow. Nothing else changes.

## Version 0.16.0, 8 December 2026: Square & triangle, Maximum output, Switching transients, the Signal generator and Wow & flutter in the shared form

**What changed.** The last five pages still drawn from tiles take the shared form; with them every measurement page, twenty-one in all, is drawn from its run's presentation.

- **Square & triangle, Maximum output, Switching transients, the Signal generator and Wow & flutter take the shared
  form** (issue #5, item 4, step 9, its second half), as the four pages of 0.15.0 have it: the run's line, one line of
  flags, a notice only where there is something to do, at most four cards, a checks line that opens into a table, the
  graph, and "Every reading" in its compact form (a row's name opens its Detail; each second form of a figure, its volts
  beside its dBV and the like, said in that Detail). The tiles of these pages are gone; every figure they gave is on the
  page with the same decimals, bound, sign and unit.
  - Square & triangle: a square's cards are Overshoot (graded where a limit is set), Rise time (the stimulus's own
    edge, 47.07 µs, said under it), Tilt and Slew rate, or Ringing in its place where ringing was found; a triangle's
    Linearity error, Flat at the peaks, Slew rate and Rise against fall. The level, gain, polarity (an inversion and a
    delay of half a cycle read alike, said so), settling, undershoot, fall time, low corner and the stimulus's own
    figures are in Every reading.
  - Maximum output: Maximum output ("≤" at most where the gain fell first, ">" more than where a limit stopped the
    search, the bound kept in watts, volts and dBV alike) and Input for it (the level played there, never a bound);
    Burst output and Dynamic headroom in Burst mode; across frequency the half-power band, its low end beside its high,
    and the power bandwidth only where it differs. Each level the search played is a row; a burst's levels are counted
    apart. A bound is rounded away from what it bounds in every unit it is given in.
  - Switching transients: Largest peak (signed, when; graded), A-weighted peak, Lasts, and Energy into the load named
    (or the quietest quarter second). With no pop: the largest peak the limit graded, under the threshold, the quiet it
    stood in and how long it listened, on which range; the graph names it the largest peak, never a pop.
  - Wow & flutter: Wow & flutter named by the standard quoted (graded), the peak the other way (unweighted beside a
    weighted figure, weighted beside the unweighted one; under NAB and JIS said to be a peak), Speed error, and the
    largest line in the speed's spectrum; every other statistic, wow, flutter and drift apart, in Every reading.
  - Signal generator: what came back, read as Level & distortion reads it: its level (the RMS of everything in the band)
    in the page's Units with its dBr reference and External gain, as the tile drew it, THD and THD+N in its unit, SNR;
    for a burst, two tones or a noise, its level, wideband level and crest factor (two tones: the strongest line said
    apart), and a burst's recovery (with the level it settled to) and attack. A clipped run keeps every reading, the
    clipping added to each; its level is what it was at least, in both forms.
- Their after-run checks have plain names, hover lines and an (i) each (21 new families), each in the word the run
  stored, with its reason and, where there is something to do, what to do; a failed one is named by what it found.
- Where one channel fails a limit and the other passes or is not graded, the card names the failing channel and the
  limit to its own figures (by the page's own limit, with the limits on); a pass of some channels only is named by
  them ("PASS on L") on the card and in the run's line.
- A saved run of these pages opens as measured, its recording never read (the Signal generator's spectrum on another
  axis, or zoomed, drawn from its columns alone); one whose stored result is empty says so once.
- On a DAC project Square & triangle, Maximum output and the Signal generator are pages not read there, as Frequency
  response is: their line says why and where a DAC's nearest reading is made (Out of band, the DAC check, Level &
  distortion), with one button to that page; no Run, Until stopped, Check hookup, graph or Limits; their settings
  folded; a run asked for answers with the same line. Switching transients and Wow & flutter listen and are read there,
  each saying so in one line; Wow & flutter offers only a tone played to the converter there, and Switching transients'
  wiring speaks of the inputs alone.
- The report's "as shown" and a page's picture take these pages' stored results as measured, as the window shows them.

**How far readings move.** Nowhere. No reading, bound, standing, check word or grade is worked out again; what a run stores, the report's
figures and the CSV are as 0.15.0 made them. A limit's rule is said with its unit on these pages ("Pop, peak, at most 1
V"; "at most 0.1 %").

**What programs read now.** `GET /api/v1/results/{wave|maxout|pop|gen|wf}` carries `analysis`, `gradedNow`, `drawnAgain` and `present` (docs/api.md,
"Since 0.16.0"), and `POST /api/v1/results/{…}/analysis` sets the mode; an empty stored result answers `noResults` there
and on `GET /api/v1/runs/{id}/results?analysis=measured`. `GET /api/v1/results/gen/spectrum` of a run shown as measured
draws its columns alone. On a DAC project `POST /api/v1/run` of `wave`, `maxout` or `gen` answers 409 `dac_source_set`
with the page's own line ("Not read on a DAC project. …"). The checks of these pages, kept without an id, are named in
`present.checks` by the words their producers open them with (`wave.unheard:0`, `pop.none:0`, …); their stored records
are unchanged. Every other page, the report and the CSV say what 0.15.0 said.

## Version 0.15.0, 8 December 2026: Frequency response, Output & input impedance, Impedance and CMRR in the shared form

**What changed.** Frequency response, Output & input impedance, Impedance and Common-mode rejection, four of the pages only the
analyzer's generator plays, are drawn from their run's presentation, as the twelve pages before them: the run's line,
one line of flags, a notice only where there is something to do, up to four cards, the checks line that opens into a
table, the graph, and "Every reading" with a row a figure.

- Frequency response: the cards are the gain at 1 kHz (or L over R, read against the right input), the largest
  departure from the reference frequency, signed, and the −3 dB points at each end (with the loop gain on: the phase
  and gain margins above and below the band). The limit's PASS or FAIL stands on the departure, the reading it judges;
  where one channel fails and the other passes, the failing one says so. Every other figure the old tiles gave is a
  row of Every reading, one figure to a row: the response's lowest and highest, the ±1 dB points, where the response
  stays inside the limit (with the limit in force), the phase at 20 Hz and 20 kHz, the group delay at 20 Hz, the
  channel match and the phase between the channels (read against the right input too), the sweep's own THD at 1 kHz
  and its highest, the coherence and its lowest, the step response's rise, overshoot, ringing and sag, the delay, the
  averages in effect, the tones a stepped run read. The table under the graph, the response at your frequencies, is
  in Every reading now, in the order the frequencies were typed. The gain at 1 kHz is given to two places, as the run's
  own line and check give it.
- Output & input impedance: the cards are the output impedance at 1 kHz (from the two loads, said on it), the damping
  factor at 1 kHz (against the nominal load, said on it), the output impedance at its largest, and the level change at
  1 kHz, or into a loudspeaker the response's span (an input's: its impedance at 1 kHz, its resistance, the capacitance
  across it, its impedance at the sweep's top). The ends are named for the tones played ("at 26.4 Hz" for the series'
  25 Hz). A table a row a tone: |Z|, phase, damping factor and level change, its frequencies written as everywhere else
  ("16 kHz"). An input's graph offers no damping factor and nothing into a loudspeaker.
- Impedance: a driver's resonance, Qts, DC resistance and, in free air, its |Z| at resonance (with an added mass, Vas);
  a part with no resonance its |Z| at 1 kHz, its series resistance and reactance there, and its lowest |Z|, in MΩ where
  it reaches them. Each figure is the part's, never a channel's: no channel named in its run line, Detail or graph. A
  value typed (Re, Sd) says so and is never "measured". A resonance not found holds no card's place.
- CMRR: the lowest (with the band searched, and IEC's 10 Ω imbalance said on it where used), and at the mains, 1 kHz and
  10 kHz, as before; a table a row a tone with the two passes' gains (with IEC's method, each leg's and the balanced
  source's). The mains named is the one the run was made on, its analysis's too. A mark a left-out tone kept from being
  read says so, never "outside the sweep".
- Each check these pages keep is named, with a hover line, an (i) written from the code that makes it, a reason of its
  own for every result not confirmed and, where there is one, what to do: "Input clipped during the run", "Load
  swapped between the passes", "Input rewired for common mode", "Right input as the reference", and others. A notice
  says what was found and the first thing to do.
- Every reading: a row's name opens its figure's Detail, as a card's does, by the keyboard too; each figure with where it
  lies on its line ("0.24 at 5 kHz"); each channel's standing and reason named by its channel where the two differ.
- A run whose input clipped says so once, in its notice, and every measured figure stands as "clipped", its sign and
  reason kept: none is the device's. A run of one channel shows that channel alone, never a dash under the other's
  name. Read against the right input, the page says once that L is L over R and R the reference.
- A saved run of these pages opens as measured, at once: nothing of its recording is read until "Analyse again now". A
  run kept with an empty result says so once and offers that. An added-mass Impedance run keeps the free-air run it was
  paired with, and the changed-since note says when that pairing has moved, read without loading any recording. A
  setup bringing a response correction, and a loudspeaker curve imported or cleared, leave the run on show as
  measured, the change said beside it, until "Analyse again now" (before, each was worked out again at once), as for
  the other pages drawn from their presentation; the panel says the new curve is used from then, or the next run. A
  saved response's graph is drawn as the run was read: its loop gain, its reference (L over R), and the Coherence of a
  noise run, whatever is chosen today.
- On a DAC project each of the four pages says in one line why it is not read there and
  where it is. Frequency response names the Stepped frequency sweep, gives the latest sweep's response and opens that
  sweep on its Response view; the list says "Read in Stepped frequency sweep" under it, "Not read of a DAC" under the
  other three. Run, Until stopped and Check hookup are disabled there, the page's line their hover, and a run asked for
  by a recipe or a program is refused with that line; no graph and no Limits
  are offered; their settings are folded under one line, and the analyzer's characterisation banner is not
  shown.
- The headline sentence and "Typical figures" leave these pages (the run strip, the report and the Guide keep them).

**How far readings move.** No reading, bound, standing, verdict or grade moves: every figure is the run's stored reading. Some are printed as the
old tiles did not: a corner past the sweep's end is rounded away from what it bounds ("<10.7 Hz" and ">21.81 kHz",
where the old page printed "<10.6 Hz" and ">21.8 kHz"); a reading that shared a cell with another ("−0.644 / +0.000",
"7.26, lowest 4.01", "fs, f1 · f2") is now a figure of its own; one reading is printed one way on its page (the gain at
1 kHz +18.88 dB on its card, its check and its table; an input's impedance 46.24 kΩ on its card and in Every tone).

**What programs read now.** `GET /api/v1/results/{fr|zout|imp|cmrr}` carries `analysis`, `gradedNow`, `drawnAgain` and `present`; a run of these
pages whose stored result is empty answers `noResults`, the overlay route `?analysis=measured` alike. `present` for
these pages: Frequency response and Impedance `kind: "tables"` (Frequency response's table `marks`), Output & input
impedance and CMRR `kind: "sweep"` (`steps`, "Every tone"); Impedance's figures keyed `Part`, with `present.columns`;
Frequency response's limit on `departure`. Their checks kept without an id carry ids of their own in
`present.checks`, and their reasons keys of their own (`right-ref-missing`, `fr-stopped-early`, `cm-nothing-through`).
The state's `dac` block adds `response`, the latest DAC frequency sweep's response on a DAC project. Results,
stored records and the CSV's figures are unchanged; the API's `headline` is still given. A report "as shown", and the
name of a picture exported, now follow these pages' runs as the window shows them: their stored result, as measured,
unless "Analyse again now" was asked, as for the other pages drawn from their presentation. A new Impedance run's
wiring in the runs list names no channel.
`PUT /api/v1/speaker` with a curve now also chooses it (`zout.spk` becomes `Imported`), where the window made that
a second change. A start of one of these four pages on a DAC project answers 409 with the page's own line.

## Version 0.14.0, 8 December 2026: DAC: device and path in the shared form

**What changed.** The page every DAC session starts with is drawn from its run's presentation, as the other eleven
pages are. Its tiles, the DAC card and the path tiles are gone.

- The page opens with one line saying what the check found and what later runs can take from it, for example: "PCM
  48 kHz 24-bit, the rate-check tone's image where 48 kHz puts it; usable to 0 dBFS, giving 2 V; at least 20 of 24
  bits shown in use; left and right in order. 4 of 7 checks confirmed; 3 inconclusive." The line claims no more than
  the record under it: the image of the rate-check tone shows the rate sent, not the converter's own rate; the bits
  are "at least" so many where the check found no end; a maximum usable level known only as a bound reads "no step of
  the level ladder usable"; a maximum usable level is given only where the run gives one for both channels. A failure
  is named first by its fault ("Channels crossed", "A dropout at 997 Hz at −20 dBFS, left only"), and the rest of
  the line follows it.
- The summary table is open from the start, a row a check: what the check found, in figures from its own record, and
  its result with the reason beside it in a few words. The result is the word the run stored: "inconclusive" stays
  "inconclusive". The line counts every row, each result apart; checks the shorter set of path checks did not play
  are counted apart and are no fault of the DAC. Each row's evidence opens under it with "Evidence ▸", from the
  keyboard too, with what to do where there is something to do.
- Left and right are judged by the check's own 20 dB rule: ordinary crosstalk is not "both inputs"; "Channels
  crossed" is said only of channels that are both crossed; mixed channels, or one crossed channel, are named as what
  they are. Polarity on a PCM check (Level & distortion reads it), and the readings limited by the analyzer or by the
  test signal, counted by reading and by cause, are said under the table.
- The cards. PCM: the maximum usable level with its output in volts and dBu, the output there, the full-scale output
  from the gain, and the clock offset, against the analyzer's clock, of unknown accuracy. DSD: the output at
  0 dB SA-CD, the DSD-to-PCM offset, the clock offset and the polarity.
- "The DAC, as this run played it" shows what the run recorded beside what is set now and marks only what has
  changed; it now holds the room temperature and the de-emphasis. With no run on show it shows who plays the files,
  the DAC's own description, and what later runs take from the last check, with the run each came from.
- The graph offers the clock per block, the mains on digital zero, the level ladder and the timing per block.
- "Every reading": the mains lines once; each clock fit named by what it was fitted on and signed as the cards are;
  the record's words said as the page says them, with no module names, design sections, book pages or annex numbers;
  what the record keeps of each signal (description, level, input range, points, digest) in one table, a row a
  signal, folded and last. On a clean PCM check it is a fifth of its former length.
- A saved check opens as measured, at once. Before, the page analysed the recording again for about half a minute,
  said "analysing…" and drew "not run" tiles under a finished run. Now the recording is read only on "Analyse again
  now". A check kept with an empty result says so and offers "Analyse again now"; letting go of the run on show
  never leaves its page or its graph up.
- The history strip's card of a check says its verdict line; the older sentence "Path checked for rate and word
  length only" is gone from it.
- On this page the settings column folds what the check does not read (Recipes, the level outside the AES17 set, and
  the DSD file kind off the test-file route). The card chooser is "Cards…".
- On every page: a figure keeps its unit on one line in a check's own words, in the DAC's description and on the
  cards (dB(V/FS), min, °C and frames too); a design section's number before a figure and a book's annex at the end
  of a bracket are left out of the words.

**How far readings move.** Nothing measured moves: nothing is measured or judged differently, and a run stores what
0.13.0 stored; the stored record and the CSV are unchanged. Shown otherwise than the old page showed it:

- each channel's maximum usable level, output there and full-scale output, where the tiles gave one figure (the lower
  of the two, which later runs use); a channel's output is said at the level it was read at;
- a run of one channel, or an older record that keeps one, shows that channel alone; a channel's full-scale output
  comes from its own gain or its own output, never the other channel's;
- the compression at full scale only where the run read it (the old tile worked it out from the gain, which reads
  wrong where the output was read below full scale);
- on this page the standard's L1 and L2 are said as "the maximum usable level" and "the full-level output".

**What programs read now.** `GET /api/v1/results/dac` carries `analysis`, `gradedNow`, `drawnAgain` and `present`
(kind "tables"), and `POST /api/v1/results/dac/analysis` sets its mode; the result keys and the stored record are
unchanged. A check whose stored result is empty answers `noResults`, and so does its overlay as measured. `present`
adds `summary` (`line`, `rows` each with `reason` and `do`, `notes`), `asPlayed`, and on the record `whole` and
`fold`. Figure ids: `l1Dbfs`, `l2V`, `#fullScale`, `clockPpm`, `#drift`, `#sigma`, `gainDbVfs`, `compressionFs`,
`powerLine`, `powerLineReL2` (PCM); `sacdV`, `dsdOffsetDb`, `dsdPolarity`, `#l1sacd`, `#l2dsd` (DSD); one table,
`mains`. The reasons the page reads from a path check's own figures are new codes in `dac.names.REASONS`, each with
what to do. Every other page's presentation of the existing runs is what 0.13.0 gave. The report (PDF) "as shown" of
a check takes its stored results, as it does for the other pages; the record, the report and the CSV name the DSD
"lock and switching" check as before.

## Version 0.13.0, 7 December 2026: Noise modulation, Out of band, Low-level signals and J-test and jitter in the shared form

**What changed.** The four pages only a DAC run plays are drawn like the other pages: the run's line, one line of
flags, a notice only where there is something to do, at most four cards (one row, or two by two), a checks line that
opens into tables, the graph, and "Every reading". Their tiles are gone.

- Each card is a reading the run stored, named for what it reads, said where it was read and against what: the band,
  the tone, the line's frequency and its offset from the tone, the range searched or summed. Noise modulation: the
  loudest band of signal modulation noise against the tone. Out of band: the noise above the band, the image
  products, the largest image, and the stop band's least attenuation with the range searched and what limited it.
  Low-level signals: the tone with its waveform error, the staircase's smallest rise and largest step error, the
  strongest idle line over the noise there. J-test and jitter: the largest line beside the tone and its control's,
  the sidebands as jitter, and the skirt as jitter, RMS over the offsets summed. A DSD run: the noise above the band
  in bands named by their frequencies and the DSD filter's 3 dB point; the second and third harmonics at
  −60 dB SA-CD before their change between modulator profiles.
- What a page reads band by band, tone by tone or line by line is a table under "Every reading" and in a card's
  Detail: the signal-modulation bands, every level played, the images tone by tone, compression against frequency,
  peaks between samples, the staircase step by step, each offset, each idle-tone signal, every J-test line beside
  the tone with its control's, each sideband pair read as jitter (called jitter or not, and why not), the skirts. A
  table's row says how its reading stands; both channels of a card or a row are given to the same decimal place.
- What the run played and could give no figure for is said apart from what it never played ("Measured, no figure",
  "Not measured in this run"), with one reason said once. On Noise modulation by test files the reason is that the
  weak tones could not be timed on this route (see below).
- A saved run of these pages opens as measured, at once: nothing of its recording is read. A run kept with no
  result, or with an empty one, says so and offers "Analyse again now".
- The parts these pages play are named by what they are ("20 kHz at −1 dBFS", "the J-test", "9.998 kHz at
  −5 dBFS"). Design sections and check codes that stood in "Every reading" are said in words.
- The graph offers the run's own views by short names: those the Graph setting lists first, the rest under "More",
  "Clock" last. A view clicked on one run is that run's alone and gives way to a Graph chosen in the Display panel.
- With a DSD format chosen, Noise modulation and J-test and jitter say that the page has no DSD form; Out of band
  and Low-level signals fold the panels a DSD run does not use.
- On every page in the shared form: a card's (i) stands beside its name, also where the name is long; a figure that
  spans both channels says so to the keyboard as well; the settings column's panels are one width; "dB SA-CD",
  "dB FS peak" and "LSB" stay whole; while another run is being read, the run's line names that run and nothing of
  the run before is drawn; a check's long words are cut at a word, never inside one.
- The window asks again, up to five times, for a run whose reply came for a selection since left or could not be
  read, then says that the run could not be read. A page the window asked for is no longer taken back by an older
  state of the program.

Found and not cured here, because it is how the run is made and not how it is shown: with source "Test files", the
tones of low-level noise modulation below −40 dBFS are written without a closing timing tone and cannot be timed, so
that part of Noise modulation gives no figure on this route. The page says so.

**How far readings move.** Nothing measured moves: every figure is a reading the run stored, with its bound and its
standing; the stored record and the CSV are unchanged. Said otherwise than before:

- a margin over the analyzer's own, or under the test signal's own, is given to a tenth and rounded toward what it
  is measured from, each channel its own, the card giving the weaker channel's;
- two channels of one card read to the same place ("< −91.0 dB" beside "< −91.1 dB"), a bound rounded outward;
- a notice's count of the readings a faulty record touches, and "Every reading"'s count above its tables, count a
  reading once for each channel, as "Every reading" marks them (a DSD low-level run's dropout: 33 readings, where
  it said 18). This holds on every page of a DAC run: Level & distortion's notice said 18 readings where the same
  page counted 36 readings not judged, and now says 36;
- a jitter time is given in ps, ns or µs as the report gives it.

**What programs read now.** `nmod`, `oob`, `lowlevel` and `jtest` results carry `analysis`, `gradedNow`,
`drawnAgain` and `present` (kind "tables"), and `POST /api/v1/results/{nmod|oob|lowlevel|jtest}/analysis` sets their
mode; their result keys and the stored record are unchanged. A run of them whose stored result is empty answers
`noResults`, as one with none. `present` carries `judgesOwn` on these pages, `missing[].measured`, `views[].more`,
and on tables `allRows` (a note every row shares); the names in `present.stimuli` and `present.views` differ as
above; `recordShared[].count` counts a reading once for each channel. `results.appVersion` falls back to the run's
own record where the project's list keeps none. The report (PDF) "as shown" takes these pages' stored results, as it
does for the other seven pages. In the DAC record, "Input ranges" separates its parts with "; "; the DSD rates of a
project's earlier runs are two rows ("Output at 0 dB SA-CD, by DSD rate", "Figures at each DSD rate"), with each
bound's sign; a signal's row gives its parameters in words ("(offset 4190000 LSB)") and "undithered" where its notes
say so; a check's shortened words end at a word with "…".

## Version 0.12.0, 7 December 2026: Noise & hum, Intermodulation and Readings over time in the shared form

**What changed.** Noise & hum, Intermodulation and Readings over time are drawn like Level & distortion and the
sweep pages, for the analyzer's generator and for a DAC run alike: the run's line, one line of flags, a notice only
where there is something to do, at most six cards, the checks line, the graph. What a run reads as rows is a table
under "Every reading" and in a card's Detail: the mains hum line by line; each intermodulation product (on a DAC,
pair by pair); each gap of a multitone, each notch, each step of a sweep; each reading over time. Their tiles are
gone; every figure, bound, sign and reason the tiles gave is on a card, in its Detail or in "Every reading".

Noise & hum: the noise card follows the Display panel's units and is named by its weighting and detector, with how
far it stands above the analyzer's own where the analyzer's check kept a figure for the same reading (a dash and
the reason where it kept none: never a standing borrowed from another weighting or detector). With an external gain
typed the noise card is referred to the device's input, and every other level card says it is at the analyzer's
inputs. Every card names its weighting, so a weighted sum of the hum is never read beside an unweighted line as if
it were smaller. "Other peaks" leaves the mains lines to their own table.

Intermodulation: one card for each method the run read; a DAC's methods and pairs are named by their tones.
Readings over time: a run made by hand is read by the labels typed and what was stepped.

The after-run checks of these pages are named, each with a hover line and an (i); a notice says the fault and the
control that cures it. A stored grade is shown with the rule it was graded by, and a limit row shows a run's grade
only where that whole rule graded it.

A saved run of these pages opens as measured, at once, and nothing of its recording is read (a run that kept no
results says so and offers "Analyse again now"). On a converter project these pages fold the panels a DAC run does
not use. The card chooser is "Cards…". The sweep setting "Points" is "Steps", its choices and help with it.

**How far readings move.** Nothing measured moves: every figure is the run's stored reading, with its bound,
interval and standing as kept. Four things are said differently. A stored grade keeps its own rule: a Noise & hum
run graded by S/N, or against another reference, is no longer graded again by today's limit when it is opened. A
DAC page's count of readings not judged counts each reading of the record once, the same in the flags, the notice
and the checks. A reading under the noise stands "below what this reading can show", another bound "at most this"
or "at least this". On the graph, a bound is rounded away from what it bounds: a notch filled by a line at
87.46 dB is marked ">87" (it was "87", with ">87.5" in its popup), and a product under a floor of −80.6 dBc reads
"<−80" (it was "<−81").

**What programs read now.**

- `present` for `noise`, `imd` and `trend` (both sources): `kind: "tables"`, with `tables` and a figure's `table`,
  `rows`, `detail` and `note`; `present.grade.rule` (for noise it ends ", at the analyzer's inputs" when an
  external gain was typed); a cell's bound can be "≥". `docs/api.md` has the whole of it.
- `POST /api/v1/results/{noise|imd|trend}/analysis` sets their mode; their results carry `analysis`, `gradedNow`
  and `drawnAgain`; a run kept without results answers `noResults`, also from
  `GET /runs/{id}/results?analysis=measured`.
- `GET /api/v1/live/latest` gives Noise & hum's live result its `present`.
- The settings' labels "Points" and "Points per octave" are "Steps" and "Steps per octave" (keys and values
  unchanged); new Guide topics for the new checks and cards.
- A DAC's two digital-zero parts are named "digital zero, dither alone" and "all-zero codes" in its stimuli and
  record; a DAC page's notice and flag read "N readings of the record not judged"; a new run of a DAC's Noise &
  hum, Intermodulation or Readings over time keeps the flags its page shows.
- Stored records, the CSV, the readings and the report's figures are unchanged.

## Version 0.11.1, 6 December 2026: a setting changed for the next run keeps its own look

**What changed.** A menu whose setting was changed after the run on show ("Next run") was filled with the Run
button's blue under its dark words; its "Next run" tag was as tall as a button, and a changed field's figure was
bold. A style rule written for the Run button also reached everything marked for the next run, in every version
so far. That rule now reaches buttons only. A changed menu keeps the menu's own background and words: the change
shows as its amber border and bar, the amber label and the small "Next run" tag, just as "Applied" shows in blue.

**How far readings move.** Not at all.

## Version 0.11.0, 6 December 2026: the three sweep pages in the shared form; a DAC's crosstalk directions named

**What changed.** Frequency sweep, Level sweep and Crosstalk sweep are drawn like Level & distortion, for analogue
and DAC runs: cards, one notice a cause, named checks with a hover line and an (i), and every step a row of one
table, which sorts by its headings and can be picked by mouse or keyboard.

A DAC's crosstalk graph now draws each direction under its own name. Since DAC crosstalk came to this page its
legend had the two swapped: the blue trace labelled L→R was in fact R→L. The trace that was blue is now orange, and
L→R is blue, as on the analyzer's own sweep. The cards, the step table, "Every reading", a limit's channel menu and
"Runs side by side" name the direction too (L→R, heard on R; R→L, heard on L).

Opening a saved run never analyses its recording on these three pages and on Level & distortion: the run is shown
as measured, at once. "Analyse again now" reads the recording without freezing the window, and its result is
written only if nothing changed the page meanwhile. A run that kept no results stays on show and says so.

Crosstalk is judged against the analyzer's own loopback crosstalk by the baseline's rules, only at frequencies
where the analyzer was characterised. A margin over a bound of the analyzer's reads "at least".

**How far readings move.** No stored figure changes. Some are quoted differently: Best THD+N only at a step whose
second and third harmonics lie wholly in the band (the old figure stays in "Every reading"); crosstalk readings
near the floor to one decimal; bounds in whole dB, rounded outward; a level sweep's THD+N at 0, −10, −20 or −40 dBV
only from a step near that level.

**What programs read now.**

- The CSV and the report keep `reading, L, R` as before. A DAC crosstalk run's CSV gains one row above the blank
  line before the readings: `crosstalk readings`, "each is the channel that heard it: L is R→L (heard on L), R is
  L→R (heard on R)".
- A second "Analyse again now" for a page still at work answers 409 `busy`; the state gains `analysing`.
- A presentation's step table gains `allRows` (what is true of every row, said once) and `index`. A reply for a
  run that kept no results carries `noResults`.
- "Runs side by side" keeps its reading names, also in its CSV; a row of a DAC's crosstalk gains `shown`, the name
  with its directions.
- A new DAC sweep's flags in Run history are one a cause, where earlier versions kept one a tone. Their codes:
  `no-signal`, `missing`, `clipped`, `stopped`, `unsettled`, `loopback`, otherwise `check`.
- A limit on "L" of a crosstalk reading judges what it always did: L→R (driven L) on the analyzer's own sweep,
  R→L (heard on L) on a DAC. The menu now says so, on crosstalk readings only.
- `window("sort")` takes `x` or "Frequency", `i`, `in`, `Llevel`, `Rlevel`, `Lxtalk`, `Rxtalk`, and `Lgain` under
  "Gain" or "Response"; `tile` takes `xtalk` and `xtalk#2` to `xtalk#4`.
- A DAC's crosstalk cards are renamed "Crosstalk, worst" and "At the tone, worst", each with its level.
- A sweep's results gain `harmonic_out_of_band`, and a level sweep stopped during its noise floor the reason
  `floor-stopped`.

**Still analysed while the window waits.** An analogue run opened on a page not yet in the shared form; a DAC run
of such a page saved by an earlier version, or whose settings changed (about half a minute on the DAC check page);
Level & distortion's spectrum when the frequency axis changes; a setup that changes the response correction and
the band together.

## Version 0.10.0, 3 December 2026: a DAC reading waits for the analyzer's input to settle

**What changed.** When a converter is measured through a sound device, each reading's record now starts at least a
set time after the last thing that disturbed the analyzer's input: the played signal starting (a new level or rate
is a new signal), the input range changing (including "one range up", "read again" and a step up after an
overload), or the level wait last seeing the level still moving (a converter that unmutes after it is told to
play). The time is a new setting, "Wait for the input to settle": 2 s by default, 0 switches it off. Time already
spent counts, so a reading whose level took longer than that to steady waits no longer. Nothing is measured to
decide the wait and no record is taken twice; a record can start later than the setting by one acquisition's own
overhead.

Why: an AC-coupled input carries an offset that dies away after such a change. Saved bench records show about
1.7 mV with a time constant of 0.25 s at the start of 20 Hz records. Read as timing, that is a shift of the tone of
50 to 160 ns in the record's first blocks and one period differing from the next, which the continuity check took
for frames lost ("a slip") and failed; the record's own clock fit took it into its ratio and drift. The continuity
check, its thresholds and every detector are unchanged: the cure is that the settling is no longer in the record.

Records framed by pilots, and DSD streams, play once and do not wait. A capture's time is now fixed when it is
acquired, so the wait before a part's later captures no longer moves the time of its first.

**How far readings move.** The clock fit taken from a low tone's own record is no longer bent by a settling: by up to
about 0.5 ppm and 0.5 ppm/s on the bench at 20 Hz, so whatever is timed from a 20 to 40 Hz record can move by that
much. A continuity check that failed for this cause now does not, and the readings it withheld are given. Other
readings move only within their own noise, being read a little later. A part read on two ranges is timed at its
first record. Runs take longer: up to the setting for each tone start and each range change; in simulation about a
minute more on a 44-record crosstalk run and 15 to 20 s more on a converter check. A stored capture gains `settle`
(the setting, the time waited, the time since the last disturbance) and `acquiredS`. With the setting at 0, and on
the routes where it does not apply (test files, the analyzer's own outputs), nothing changes.

## Version 0.9.2, 2 December 2026: the whole window in a user's words

**What changed.** Words, explanations and tidiness on every page; no layout moved.

- No clause numbers, book pages or design references outside the Guide. They are taken out where the words are
  made; nothing rewrites the window after it is drawn, and a name or a note a user typed is shown as typed.
- Whether Run runs once or until stopped is a state: one toggle, "Until stopped", on the pages that can run both
  ways, and Run's hover line says what it will do. "Run once" from the menu, its key and the interface runs once
  whatever the toggle says.
- Renamed, the old names still found by the Guide's search: Check hookup, Run history, Monochrome, Snap to peaks,
  Clear, Clock wander limit, Clock error margin, Playback device, Residual as WAV, Recording as WAV, Tries, Typical
  figures, Compare windows.
- One name, hover line and (i) for each check on every page that shows it (the converter page names its checks as
  Level & distortion does), and a hover line for each setting, shown in the window's own hover box and reachable by
  keyboard. An (i) opens one paragraph, with the rest behind "More in the Guide".
- Sentences made true for the run and the route that show them: the highest intermodulation order found and its
  bound (a bound rounds outward); the converter page's account of the playback device and of what its path check
  covered; the stepped sweeps' notices; a recipe's line about a level over the ceiling; what Signal path says a page
  plays; a square wave's edge; a frequency response's flatness as its two figures.
- Less on show: rules of thumb behind "Typical figures"; long hints, log entries and recipe cards in a line with the
  rest folded; a failure, a refusal or a warning is never folded.
- The evidence of the "No dropouts" check shows one record a row (tone, the input range it was read on, channel,
  result, the slip it could show, what was found), failed first, in a box that scrolls.
- Tidiness: a figure stays with its unit and a unit keeps its case on every page; a table cell stays inside its
  column; a title keeps its (i); one number of decimals to a column. The window's readability check reports each of
  these on every page.

**How far readings move.** Not at all. No reading, bound, interval, standing, verdict, grade, setting value, recipe
id or interface key changes. Words stored with new runs and recipes change: the stepped sweeps' notices ("too low
for this FFT size", the steps with no THD or SNR, which rate reaches the band), the hum-on-mains notices, the square
wave's edge check, the frequency response's summary, noise modulation's "is not judged", the crosstalk and
intermodulation mains notes, the dither check's not-measured words, the capture-rate log line; the step names of
the recipe "DAC: AES17" (no clause numbers) and the display names of two recipes ("Headphone amplifier, 330 Ω and
33 Ω (SBAF)", "DAC: graphs for a review (SBAF)"). The interface gains the commands for running once, repeating and
setting the toggle, and lists the sweeps' graph views under their new titles (`docs/api.md`).

## Version 0.9.1, 2 December 2026: Level & distortion in a user's words; every check named and explained

**What changed.** Every check has a name that says what it does ("No dropouts", "Same harmonics on two input
ranges", "THD+N: FFT vs filters", "Tones plus noise equal the total"), a line of at most twelve words on hover or
keyboard focus, and its own (i), which opens its topic in the Guide; the earlier name still finds the topic. Each
name, line and paragraph was written from the code that makes the check. The (i) beside "Checks" opens a topic about
this run's checks.

Check names are display names and change with this release ("Continuity" is now "No dropouts"). The ids and what a
run stores are unchanged: a program matches on the id (`family`, `id`), never on the words.

The Checks line counts every failed check and names the first two and where they failed. Cells of the by-tone table
read cold ("below noise", "not timed"), each with a hover line, on at most two lines at 1280 wide.

A failed stream check's notice says what was seen in which record, the record named by its tone and the analyzer
input range it was read on ("0 dBFS on the +18 dBV range"), how many readings use that record and whether they are
withheld or kept and marked, then the first step. What to look at next names what played the signal, from the run's
own record: this computer's sound output, the device the files were played on, or the analyzer's own output. The
characterisation notice names the analyzer and the cause the run recorded. Only a run made before 0.9.0 is told that
analysing it again adds its checks' reasons.

A card limited by the analyzer says which of its figures limits it (its noise, its THD+N) where the kind of reading
settles that. The evidence tables are signed figures under plain headers, one number of decimals to a column, units
with their figures and in their own case; a table header takes the alignment of its column, and the window's
readability check now reports a header that does not, a unit that is re-cased, and on this page a unit alone on a
line. "Every reading" says a caveat shared by several readings once, above them.

**How far readings move.** Not at all. No reading, bound, interval, standing, verdict or grade changes, and a run
stores what 0.9.0 stored. The presentation that programs read keeps its existing keys and adds some beside them
(`hover`, `topic`, `tip`, `atNames`, `evidence.shown`, `recordShared`, `failedCount` and others: `docs/api.md`);
the display names and sentences in it are the new ones.

## Version 0.9.0, 2 December 2026: why a check is not confirmed, recorded beside it; Level & distortion made readable

**What changed.** Every check now records, beside its word and without changing it, why it is not "confirmed": a
short code for the check (`reason`) and one for each of its members, a channel, a tone, a record or a reading
(`reasons`). Where the members differ the check's own reason is "several". The window no longer says "cannot tell":
it says "not checked", "inconclusive", "limited by the analyzer", "limited by the test signal" or "failed", with the
reason in a few words. A run saved by an earlier version has no reasons and says "reason not recorded"; analysing it
again records them.

Level & distortion is rebuilt on this. Under the run's line it gives the run's worst fault and its first
reservation; then one notice for each failed check, one for the analyzer's characterisation, and one for any other
reason there is something to do about, each with its action. A card shows each channel's figure, the standing once,
and the reading's own qualification where it is short; the rest is in its Detail. The checks are one line of counts
that opens into a table of the whole run and a table by tone; nothing opens by itself. The same rows are in the
record, the CSV and the report.

Two checks write shorter words. The analyzer's-own-margin check, when not every figure is verified, gives counts by
standing ("Of 90 figures beside the analyzer's own, 0 verified; 36 not judged, 36 a bound, 18 limited by the
analyzer.") where it listed every figure; the figures are rows of its evidence. The continuity check, when it is
neither confirmed nor failed, gives counts of records where it wrote each record out; the records are rows.

**How far readings move.** No reading, bound, interval, standing, verdict or grade moves: a run analysed again gives
the same figures and the same verdict for every check. What differs in a stored run:

- Added: `reason` and `reasons` on checks; an `id` on the run's own checks; each continuity record's own doubts.
- Shorter: the `detail` of the two checks above, and with it the copies of those words in the run's list of checks,
  in a procedure's summary and in a flag's text. A run's flags are stored in the order found, as before; the window
  and the report rank a copy, what failed first.
- For programs: the presentation of a run is version 2. `problems` and `checkRows` are gone; `checkTable`,
  `notices` and `flags` take their place, and a check carries its label, its reason's words and what it guards
  (`docs/api.md`).

## Version 0.8.0, 30 November 2026: one margin against the analyzer's own on the DAC side too, and the range a verified harmonic can still lie in

**What changed.** A single harmonic from a DAC is now marked "limited by the analyzer" by the three-times rule
(9.54 dB), the margin that verifies it, instead of a second figure of 10 dB. The two-ranges check judges by it too,
so the analyzer's own check and the two-ranges check never disagree on the same figures.

Beside a verified single harmonic, measured against the analyzer's own harmonic of the same order at its level, the
program now gives the range the DAC's own harmonic lies in, while what adds to it as a vector totals more than a
tenth of the reading. What adds is the analyzer's harmonic, and for a DSD stream the stream's own line; for one
line, a tenth means less than 20 dB under the reading. The two add at a phase nobody knows, so a harmonic that
passes the rule by little is still uncertain by decibels. The range is printed in the record, the report, the page
and the tiles, for example "−101 dBc (verified; between −104 and −99 dBc)", each end rounded outward. It is also in
the CSV (columns "range low" and "range high", full precision) and in the interface (`vectorRange`). Modulation
distortion and the power-line products, which are not single harmonics, get no range; nor does a harmonic judged
against an analyzer's figure held from another tone.

The run's record of the two input ranges now takes "limited by the analyzer", "moved" and the difference between
ranges from the two-ranges check itself ("not judged" where the check did not judge a harmonic). A reading that is a
bound keeps no lower end in its stored interval or in its sentence. The help says which way the error goes.

**How far readings move.** No figure moves. What moves:

- A harmonic 9.54 to 10 dB over the analyzer's own loses the "limited by the analyzer" note it carried beside
  "verified". The two-ranges check says "confirmed" where only that sliver held it at "cannot tell".
- A verified single harmonic carries its range while what adds to it is more than a tenth of it, except the
  known-distortion check's own harmonic (which holds the injected one) and a harmonic the two-ranges check marks
  limited by the analyzer on that part and channel, which carry none; their standing word is unchanged. At the rule
  the DAC's own lies 3.52 dB under to 2.50 dB over the figure read; at a tenth, within about 1 dB. The standing
  stays verified.
- A DSD harmonic keeps its range while the stream's own line still adds that much, even when the analyzer's own is
  more than 20 dB under.
- The record's "limited by the analyzer", "moved" and the difference between ranges printed beside them are now the
  two-ranges check's own; they can change wherever the record's own noise estimate disagreed with the check's. They
  read "not judged" for harmonics the check did not judge, and are absent where the check did not run.
- A bound's stored interval has no lower end (null in the interface, empty in the CSV); the "<" figure is unchanged.
  A harmonic under its noise that stands as a bound says no lower end in its sentence either.
- A margin printed beside the rule is never on its wrong side (9.541 dB prints 9.53), noise modulation included.
- Runs side by side give the difference between two verified harmonics whose ranges differ.
- A run saved earlier opens as measured. "Analyse again now" on it shows the new ranges, notes, words, record
  verdicts and bound intervals, and the interface's comparison counts them as differences from what was kept.

## Version 0.7.0, 30 November 2026: Level & distortion shows a run as it was measured, and saved pictures look like the window

**What changed.** Level & distortion, from the analyzer's generator and from a DAC alike, now shows a run as it was
measured: its stored readings and its grade, never analysed again on opening. "Analyse again now" does that, and the
page says which of the two it shows. The page is built from shared pieces for both sources: cards (each card is the
tile the page drew before), a Detail panel, "Every reading" (every figure the run recorded: for a DAC run the
report's own tables, with the notes made when it was measured), the checks, a choice of tone, and one spectrum with
markers and zoom. A DAC run's spectrum is one tone per graph, drawn from its raw capture for display only; what the
run kept is drawn under its own name, "Remainder floor and fitted lines". Changing a display unit, opening a recipe
step with its own settings, changing the frequency axis or zooming never analyses a run again. A saved picture, a
report and its CSV take what the graph shows: the picture is the screen (view, tone, range, channels, overlays); a
report and its CSV take the view and tone on show and draw them whole, and the report dialog says so. A report
states how each run's figures were arrived at on that run's page, not on its cover.

Saved pictures: the Timbrescope mark now sits inside the plot, under the legend and sized to it (in the margin, as
before, on a spectrogram, a waterfall, a view that writes words in its plot, or where a tall legend leaves no room).
A saved picture, the interface's plot and a report's graphs label their axes as the window does (20, 50, 100 … 1k,
2k … 20k on a log frequency axis, never powers of ten; percent, degrees and linear frequency likewise), and the PNG
button draws the range the window shows.

**How far readings move.** No measured figure moves. What can differ from 0.6.0 for the same saved run:

- A reopened run shows its stored readings and grade. 0.6.0 analysed the recording again under the settings of the
  day, so a figure could differ from the one measured; that now happens only on "Analyse again now". Where the
  limits have changed since the run, its grade is given against today's limits from the stored readings, and said
  so.
- The standing against the analyzer's own is each channel's: a card or row marks only the channel it is true of.
  0.6.0 marked both from the smaller margin. No standing is given under a weighting or detector the analyzer's
  characterisation has no figure for; 0.6.0 gave the unweighted comparison.
- A DAC run whose figures cannot be judged against the analyzer's own (the analyzer not characterised) is headed
  "Read with a reservation"; every check made on the run is listed once, in its own words and for the channel and
  figure it concerns; the stream's continuity shows each pilot's row.
- A loopback is "confirmed" only where its delay was measured too; otherwise "noted".
- A THD bound shown in percent is rounded outward, so it never reads tighter than the bound in decibels.
- A reading that is both a bound and an interval says both in the record and the report; an interval open at the
  top reads "at least …". A reading no larger than the analyzer's own stays a bound alone, as before. A marker at a
  quieter tone quotes what the run recorded at that tone.
- Analysing a run saved by 0.6.0 again with nothing changed now says the result is the same as kept.
- The page's words carry no clause numbers and no internal codes.

## Version 0.6.0, 29 November 2026: one margin against the analyzer's own, the three-times rule

**What changed.** Every measurement now judges a reading against what the analyzer reads by itself by one margin,
the three-times rule (20 lg 3 = 9.54 dB, AES17 5.2.11), which the DAC measurements already used. A noise or THD+N
reading less than 9.54 dB above the analyzer's own is said to be partly the analyzer's; 6 dB did that before. A
crosstalk point is counted as partly the analyzer's within 9.54 dB of the analyzer's own loopback curve; 10 dB did
that before. The headline gives the margin to a tenth of a decibel (9.5 dB, where it would have said 10).

**How far readings move.** No figure moves: the analyzer's own, how far above it a reading stands, the device-alone
figure and every verdict against a limit are as they were. What moves is a standing:

- Noise and THD+N readings 6 to 9.54 dB above the analyzer's own are now marked: the "Above the analyzer's own" tile
  shows them as partly the analyzer's, the headline says "Only N.N dB above the analyzer's own: part of it is the
  analyzer's", and the interface's `own.close` is true.
- Crosstalk points 9.54 to 10 dB above the analyzer's own loopback curve are no longer counted as partly the
  analyzer's (or as could-be, against a loopback of bounds), which can clear `close` on a crosstalk result. Only the
  interface shows the crosstalk standing.
- The rule is judged on the margin itself, as the DAC measurements judge it, not on the margin rounded to a tenth
  of a decibel; the same holds for the 1 dB under which a reading cannot be told from the analyzer's own. The
  figure shown stays to a tenth and is never on the wrong side of the rule: a margin at the rule is shown as
  9.6 dB, never 9.5.
- A saved run is judged by the new margin when it is opened: the standing is worked out each time, never kept with
  a run.
- Unchanged: under 1 dB the reading cannot be told from the analyzer's own; the device-alone figure is still given
  from 1 to 10 dB above. The DAC measurements' own rule for a single harmonic against two input ranges (10 dB) is
  not changed here.

## Version 0.5.0, 29 November 2026: the hookup drawn from its own parts, and every stop at the bench as numbered steps

**What changed.** The hookup is now drawn from the same parts its checks are made from: the whole chain (for a DAC,
the computer or player, the digital link, the DAC and the analyzer's inputs), each conductor, each 50 Ω cap, a load,
a pad, a gain or divider before the inputs, and hot against return. It is shown on the hookup sheet, in the guide,
in a prompt and on the characterisation sheet, across a wide window and down a narrow one. Where a wiring cannot be
drawn truthfully (a loopback between balanced and unbalanced, the common-mode tee at a device, the sense wiring of a
load) the drawing says so and the words carry it. Every stop at the bench is now a heading, what to know first, one
thing to do a line, what is read next and about how long, with the bench drawn where it changes; the button is named
for what was done. A recipe step can say that its stop is a cable swap (`bench`), and the swap's steps are then made
from the pins themselves.

**How far readings move.** No figure of any measurement is computed differently, and the built-in recipes measure
exactly what they did. What is said, advised or confirmed differently:

- The second load of an output-impedance reading: the rating advised is now twice the most that load can take, where
  it was twice the least. Into a larger second load this is higher (4 Ω then 8 Ω at a level that puts 5 W into the
  8 Ω load: it can take up to 20 W, so 40 W is advised; 10 W was advised before). What the result rests on, the
  rating and how the inputs sense the output are now said before the swap, not after it.
- Common-mode rejection with an attenuator after the outputs: the prompt now says where the attenuator must be (one
  in each cable after the tee), the voltage the analyzer's output carries, and that an attenuator working only
  between the two legs does not lower this signal. The second imbalance pass says to move each resistor and connect
  the other leg straight again; it said to put one in before. The legs are named by what they are, with the XLR pin
  as an example.
- A DAC measured behind a gain or a divider at the analyzer's inputs: its hookup check now names that equipment, and
  a confirmation lapses when it changes, as an analogue hookup's always did. A hookup without such equipment keeps
  its confirmation.
- A loopback from unbalanced outputs into balanced inputs (or the reverse): its hookup check is now said pin by
  pin, with a 50 Ω cap on each IN− and the lead's shell as the return. It said "across IN+ and IN−, no
  terminators" before, which is the wording for a device.
- The characterisation's bench steps follow the parts actually chosen: a step no longer says to leave or take off
  something an earlier part would have fitted when that part was not run.
- A test signal asked for again says what happened to it (not heard; heard as another track; heard but overloaded),
  and that it plays DC, before the instruction to play.
- The time shown for common-mode rejection with the imbalance passes counts all four passes; the time at a recipe's
  stop is that of the step about to run.
- The file a person is asked to play is named by track number and a plain name; its place on the disk is in the live
  prompt and this computer's own log only.
- The analyzer's keep-alive can no longer write once a connection has begun to close.

**On the interface.** A prompt carries `head`, `caution`, `steps`, `after`, `notes`, `reads`, `next`, `drawing`,
`emphasis`, `continueLabel` and, for a played file, `file`. Its `text` is those parts flattened in that order, so
the words of every stop's `text` changed: it ends "Then it reads: …" and no longer ", then Continue". `GET /hookup`
and the state carry `drawing`. A recipe step may carry `bench` (`swap` or `swapBack`); a cable swap is a step of its
own, so `bench` is refused on a step that also changes the wiring or the load.

## Version 0.4.0, 29 November 2026: the analyzer's characterisation in the window, and what counts as a current one

**What changed.** The analyzer's characterisation (its own noise and distortion, which DAC readings are judged
against) is now started, guided and shown in the window: a card on the welcome screen, a section on Hardware →
Analyzer, and one sheet with tick boxes for what to read. It needs no project open. How loud it may play is chosen
on that sheet (0, +10 or +16.5 dBV at the device) and confirmed there, where it followed the project's ceiling before;
inside an open project a level above that project's ceiling is not offered. Each part is kept as soon as it is
finished, with its own date, firmware and level. A prompt that needs a choice or an answer no longer takes a plain
Continue for one. A recipe's notes for the start (warm-up, volume, tone controls) are shown once on the sheet Run
opens, not as stops after it.

**How far readings move.** No figure of any measurement is computed differently. What can change is whether a kept
characterisation is used, and so whether a DAC reading is judged:

- A characterisation counts as current only when it is whole (every input range, capture rate and channel; the
  harmonics on both inputs; the swap's level and both phase readings) and each of those parts was made with the
  firmware the analyzer runs now. One that is not current is no longer handed to a DAC run: the readings that lean on
  it say "not judged" and say why, where before any kept record was used. An optional part (the wait after a rate
  change, the polarity) made with another firmware is left out on its own. A unit whose firmware cannot be read has
  no current record.
- A characterisation kept by an earlier version did not record its firmware, so it reads "out of date" until it is
  made again. Until then DAC readings that lean on it say "not judged".
- A part run again replaces all of itself, including the figures it had kept for other capture rates and the
  loopback's close-in skirt; they are never shown under the new date.
- A Stop during a tone ends the run as a Stop between tones does: the reading or step cut short is dropped and the
  ones before it are kept.
- The built-in recipes measure exactly what they did: only where their opening notes are shown moved. The power
  amplifier recipes still stop to let the amplifier rest before Power bandwidth.

**On the interface.** `POST /analyzer/characterise` now always needs the sheet's own confirmation (fetch it from
`GET /analyzer/characterisation`); a request without it is refused with `confirm_needed`. A Continue that lacks the
answer its prompt needs is refused with `answer_needed`.

## Version 0.3.0, 28 November 2026: the program plays the DAC test files itself

**What changed.** On the test-file route the program now plays each file to this computer's sound output itself (a new
setting, `dac.player`: "This computer", the default, or "I play them" for a source the computer can't drive), starts
its record before the player, and changes the input range only after the file's header is read. On a real DAC the
old order lost files ("File N was not heard"): after hearing the pilot's onset the listener changed range, the
relays' wait (0.3 s, or 1.5 s unmeasured) ran while the DAC played on, and less than the 0.4 s of steady pilot the
header reader needs was left in the record. A play that is not heard is played again by the program, up to five
times, with a growing lead-in before the file (a DAC that mutes while it locks at the start of a stream swallows the
pilot otherwise); the lead-in that worked is kept for later parts and runs.

**How far readings move.** A file that is heard is analysed as before: no figure of a heard part moves. What can
change is which parts a run holds and what its verdicts say:

- A part still unheard after its plays is left out of the run, where the whole step failed before. A figure that
  needs that part is a dash, and the result names the part and why.
- A path check that reads a part left out says "cannot tell" and names the parts it did not see, where a run with
  every part present says "confirmed". Continuity names them across the whole run.
- L1 and L2: a level step left out is treated as a step that could not be read, never interpolated across; a DAC
  check that cannot establish them records none, and no later procedure of that check uses an earlier check's. The
  DSD highest-level search stops at a gap in the same way, the points above it still read.
- A DAC check that could not be made (nothing heard) now stands against its DAC and format: measurements after it
  are refused until a check is made, where they could pass on an older check before.
- Who plays the files is part of the hookup's and the DAC check's identity. A hookup confirmed or a check made before
  this version counts as "I play them": with the program playing, the hookup is confirmed and the check made again.
- With the program playing, a part is taken only from a header read whole with the file's own number; every reading
  after the header is placed on the acquisition's clock inside the settled signal, or the part is played again; the
  closing pilot is looked for in its own interval only (a part's own 997 Hz tone could be taken for it before).
- The limit on listening for a file counts real time (20 s; it was about 42 s, counted in probe frames).

## Version 0.2.0, 25 November 2026: DAC measurements

The first version with a number of its own: measurements of DACs (PCM and DSD, AES17-2020) were added, and every entry
below came with it. Earlier changes were not recorded here; the program before them is version 0.1.0 (tag `v0.1.0`).
From now on each release to `main` has a version heading here, over its entries, and a tag `v<version>`.

## Recorded on 29 December 2026: changes in version 0.2.0 missing from this record

The entries for version 0.2.0 leave out twelve changes to the analogue measurements and the programming interface, or
record them only in part. This entry adds them, described as they work in version 0.74.0. None of them changes how a
reading is calculated.

**Projects, saved runs and archives.**

- **Opening a project that is open in another program.** If another Timbrescope has the project open, or a command is
  saving a run in it, opening it is refused with 409 `project_in_use`. The project that you have open stays open. Close
  the project in the other program, or wait for the command to end, and then open it here. Version 0.1.0 did not check
  this.
- **Saving a recalculated run after the project was closed.** `POST /api/v1/runs/{id}/analyse` with `keep: true`
  recalculates a saved run and saves the result as a new run. If the project is closed during the analysis, nothing is
  saved, even if the project has been opened again. The answer is 409 `project_changed`. Open the project and send the
  request again. The entry "24 November 2026: the diagnostics bundle, live mode's Stop, keeping a run analysed again,
  and the audio export" describes a similar refusal, 409 `no_such_run`, for a run that is moved to the trash during
  the analysis.
- **Saving a recalculated run from the command line.** `python -m app.reanalyse PROJECT_FOLDER rNNNN --keep` marks the
  project as in use until it has finished. It saves nothing and exits with status 2 in three cases:
  - `project_in_use`: another program has the project open. Close it there, or save the run from the app.
  - `project_not_writable`: the project's folder can't be marked as in use, for example because it is read-only. Make
    the folder writable, or leave out `--keep` to print the result without saving it.
  - `session_unreadable`: the project file can't be read.
- **Trash and delete requests that wait for an archive.** Moving a run to the trash or back, emptying the trash and
  deleting a project wait while an archive is being written. The entry "24 November 2026: exporting a project or runs
  no longer holds up Stop or Outputs off, …" records this wait. If another project is opened during the wait, the
  request is refused with 409 `project_changed`, and nothing is moved or deleted. Send the request again if it is
  meant for the project that is open now.
- **Two archives with the same destination.** The archive of a project or of selected runs is written to a temporary
  file beside the destination and then moved into place. If two archives are written to the same path at the same
  time, neither is damaged, and the file that remains is the one that finished last. If the destination is a link, the
  archive replaces the link, and the file that the link points to is not changed. To replace that file, give its own
  path. Version 0.1.0 wrote directly to the destination. If the destination was a link, it overwrote the file that the
  link points to.

**Outputs and the hookup confirmation.**

- **Continue after a stop within a measurement.** The outputs are armed again only if they were armed before the stop,
  for the same channels and up to the same level. If they were off, for example in a run that only listens, they stay
  off. In version 0.1.0, Continue armed them even if they had been off.
- **Withdrawing the hookup confirmation as a measurement starts.** The app checks the confirmation and arms the
  outputs in one step, both at the start of a measurement and after Continue. If you withdraw the confirmation before
  this step, the measurement does not play. If you withdraw it after this step, the outputs are disarmed. To measure
  again, confirm the hookup and start the measurement again. In version 0.1.0, a withdrawal could come between the
  check and the arming, and the outputs were then armed without a confirmation.
- **Repeat.** Each pass uses a copy of the settings that is made when the pass begins. The confirmed hookup must now
  match this copy as well as the settings on the page. If you change the hookup settings just as a pass begins and
  confirm the new hookup, the pass with the old settings does not play. Repeat then ends with the message "The hookup
  changed or was withdrawn: confirm it and start Repeat again." The last complete pass is saved as a run. Version
  0.1.0 compared the confirmation with the page only.

**Running the app and scripts.**

- **Stopping the app when it runs without a window.** With `python -m app --headless`, Ctrl-C or a termination signal
  shuts the app down. In version 0.1.0, a signal that arrived at certain moments could make the app hang, and the
  analyzer was then not released.
- **NumPy 1.26.** The app accepts NumPy 1.26 and later. With NumPy 2.0 and later, the app uses the `out` argument of
  `numpy.fft.fft`. NumPy 1.26 does not have this argument, so the app now checks for it first. Without the check, the
  first analysis with the default Hann window would end with an error on NumPy 1.26. Version 0.1.0 did not use the
  argument and was not affected.
- **Marking a project as in use from a script.** `Session.hold()` in `app/store.py` marks a project as in use. Calling
  it again for the same session has no further effect, even from two threads at once. A single `release()` is then
  enough for another program to open the project, unless another session in the same process also holds it.
- **The Python client (`app/client.py`).** Three things are new:
  - `selftest_report(report)` sends a self-test result to `POST /api/v1/selftest`, as the window does.
  - `analyse_run(rid, settings, keep)` sends `keep` exactly as given. The app refuses any value other than true or
    false with 400 `bad_request`.
  - `export_project` and `export_runs` have the argument `serial`. With `serial=False`, the archive leaves out the
    analyzer's serial number, and a project's archive also leaves out its reports. The default, `True`, includes them.
    The entry "24 November 2026: the widened-notch check at the largest FFT sizes, …" describes the same option in the
    programming interface.

## 25 November 2026: quitting while an archive is written, the report's log page, what archives carry, the WAV download's normalise, the widened-notch check's suggestion, and prefixed figures in the window

**What changed.** Seven things.

- Quitting waited for a report being written into the open project, but not for an archive of it (`/project/export`,
  `/runs/export`), which reads the project's files while nothing else is held: the project was let go while the
  archive still read them, and the export was left unanswered. Quitting now waits for an archive within the same
  10 s, and one still writing when the wait ends keeps the project held.
- Report, the Project log page: the name this computer's user signs in under, which a Continue that named no one is
  recorded under and a later hookup line repeats ("confirmed by Continue (<name>)"), was known only from the project
  file's log. Once the Continue's line had moved to an older log, the name was printed. The names are now read from
  the older logs as well, as a shared archive reads them.
- The project's and the runs' archives: a Generator file under another account's home (`~name/...`) made the export
  end in an internal error where this computer has no such account, and one on a Windows share
  (`\\server\share\...`) went into the archive. Both are now left out as paths on a computer, by the rule a
  shared setup already used.
- The archives with `serial` false: a known analyzer serial typed into the project's own words (its name, the
  device's name, a capture's notes) went into `runs.json` and the captures' notes as it was, and a project file or run
  record holding one was left out of the archive whole, so the archive could not be imported. Every known serial (of
  four characters or more) is now put out of every text value of the program's JSON files, the older logs,
  `runs.json` and the captures' notes, keys untouched; those files always go, and only a file not of the program's
  own JSON that still holds a serial is left out.
- The WAV download (`GET /runs/{id}/audio.wav`): `?normalise=` was read leniently, so `False`, `no` or `off` gave a
  file scaled to its peak. Now `1` or `true` (any case) normalise, `0`, `false` (any case) or none keep the volts, and
  any other value is refused, 400 `bad_query`.
- Level & distortion, the check that THD+N's notch was widened, for a tone read by Resample through a window that
  does not leak (Kaiser 14, say): its closing "Hann keeps it at" gave Hann's lobe and a bin at the blocks' rate and
  length (±4.39 Hz at 32,768 points and 48 kHz), while a Hann reading of the same capture states the width on the
  resampled spectrum THD+N is read on (±4.43 Hz). It now gives that width.
- The window's figures with a prefix (m, µ, n, p: the impedance tiles' henries and farads, a pop's energy, a half
  cycle's time, the DAC's volts) were rounded with an exact tie taken up (1.125 V read 1.13 V while the API and the
  report wrote 1.12 V). They now round a tie to even, on every tile, analogue ones included, as the app's own words do.

**Why.** Quitting should not let a project go while something still reads it. A report is made to be passed on, and
so is an archive: neither should name this computer's user, and an archive made without the serial should still
import. An export should not take "False" for yes. The suggestion should name the notch Hann really gives. The window
should print a figure as the report does.

**How far readings move.** No reading moves. Only the widened-notch check's closing figure changes (±4.39 Hz to
±4.43 Hz in the case above), and the window's prefixed figures move by one in the last digit shown on an exact tie.

## 24 November 2026: the widened-notch check at the largest FFT sizes, a kept run analysed again after another project was opened, what archives carry, a shared File step, quitting while a report is written

**What changed.** Six things.

- Level & distortion, the check that THD+N's notch was widened for a leaking tone: the notch read is kept to
  0.001 Hz and was compared with the stated notch unrounded. Through Rectangle at 262,144 and 1,048,576 points, with
  the tone read by Resample, the lobe and a bin (0.3666 and 0.0916 Hz) are kept as 0.367 and 0.092 Hz, more than
  0.1 % over, so the check said the tone leaked ten times over the noise with nothing leaking. Both are now compared
  as kept, as the readings' "THD+N notch, either side" row already did. The same happened under the AES17-2020 notch
  to a tone on a bin through Hann, the default window, at 524,288 points and 48 kHz (1,048,576 at 96 kHz): its lobe
  and a bin, 0.2747 Hz, kept as 0.275 Hz.
- Impedance with an added mass, analysed again (`/runs/{id}/analyse`): a run whose record names no free-air run was
  paired by the rule as it stood when the analysis ran, so with another project opened meanwhile it took that
  project's free-air resonance. It is now paired in the project it was read from.
- The project's and the runs' archives (`/project/export`, `/runs/export`) take `serial`: left out or true, the
  archive is the full copy it was; false leaves the analyzer's serial number out (run records, captures' notes, the
  runs list and the log's connection lines), with any other file that still holds it and, for a project, its reports.
  The diagnostics bundle now puts the sign-in name out of the logs' entries only, an entry at a time, so a setting or
  another event that happened to hold the same words keeps them, and finds the names in the project's older logs too.
- A recipe's File step whose base is the app's defaults put the Generator's file back to empty each time it started,
  so a recipe written out to share, whose File step leaves the file out to play the one chosen on the Generator page
  where it runs, stopped with no file chosen. The defaults no longer clear the file chosen on this computer. A file
  under another account's home (`~name/...`) or on a Windows share (`\\server\share\...`) is now left out of a
  shared setup or recipe as a path on a computer; before, the first made the export fail and the second was kept.
- Quitting while a report is being written into the open project waits for it with the rest (up to the same 10 s),
  and a report still writing then keeps the project held, where before the project was let go under it.
- A run's recording asked for by a `part` on a run that offers no part to export is 400 `bad_part`, as documented;
  it was 409 `no_recording`.

**Why.** A check should not say a tone leaks where nothing does. A run analysed again is read with what its own project
holds. A copy sent to someone else need not name the unit. A shared File step is meant to play the file chosen where it
runs. A report should be finished before the project it writes into is let go.

**How far readings move.** No reading moves. The widened-notch check is no longer given for a clean tone through
Rectangle at 262,144 and 1,048,576 points, nor for a tone on a bin through Hann under the AES17-2020 notch at
524,288 points and 48 kHz or 1,048,576 at 96 kHz; a tone that leaks is still said to widen the notch. An added-mass run
analysed again after another project was opened reads the free-air resonance of its own project's run, as it did when
it was made.

## 24 November 2026: exporting a project or runs no longer holds up Stop or Outputs off, and a kept run analysed again with stored DAC values

**What changed.** Two things.

- The whole-project archive (`/project/export`) and the selected-runs archive (`/runs/export`) were written with the
  rest of the program held while every recording was compressed into them, so Outputs off, live Stop, withdrawing the
  hookup, cancelling a run and the state all waited for the export, with the tone still playing. The project's files
  are now taken as one state of the project, and the archive is written without holding anything else up. Moving a
  run to the trash or back, emptying the trash and deleting the project wait for an archive being written, so each
  archive is still one state of the project.
- A saved run analysed again (`/runs/{id}/analyse`) was checked against the limits a digital DAC source sets (an upper
  band-edge at most half a PCM stream's rate, a digital sweep's To under 0.49 of the DAC's rate) on the whole of its
  kept settings, so a run kept with DAC values those limits now refuse could not be analysed again with any change,
  analogue ones included. As for a change of settings, they are now checked only where the change names the DAC page
  or, for a To, that sweep.

**Why.** Stopping the outputs should never wait for an archive, and a value kept for the DAC page should not stop an
analogue run being analysed again.

**How far readings move.** No reading moves.

## 24 November 2026: the count of averages of a run taken in several records, and THD+N's stated notch for a tone read by Resample

**What changed.** Two things.

- Level & distortion, count of averages: a run of more than 2^22 frames (64 × 128k, 8 × 1M, 100 × 64k, 32 × 256k,
  16 × 512k, for example) is taken in several records, each starting at the same frames, and none of them writes
  which blocks it holds. Since the pairwise count of the entries below, the blocks at one start were taken as one block
  overlapping wholly, so such a run counted half its blocks: 64 × 128k read "0–100 %: 32 averages in effect, of 64
  blocks", and the median floors, the noise density and the harmonic, hum and spur tests were taken at 32. A block
  whose start is not after the one before it now begins a new record, and such a run reads "0 %: 64 averages, each
  block its own capture", as it did before 24 November. Live blocks, whose starts only rise, keep their count.
- Level & distortion, THD+N's notch with a tone read by Resample: the tone is analysed on a few hundred frames fewer, at
  its own rate, so its lobe and a bin are a little wider than the blocks'. The notch was compared with the blocks'
  width, so the check that THD+N's notch was widened for a leaking tone, and the readings' "THD+N notch, either side"
  row, were given where nothing leaked. The stated notch is now the lobe and a bin of the spectrum THD+N was read on.

**Why.** Each block of such a run is its own capture, and the count of averages is the number set; halving it was
not intended. A notch is widened only past the notch of the spectrum it is read on.

**How far readings move.**

- Count of averages: only for a run of more than 2^22 frames, which returns to the count it had before 24 November:
  64 × 128k from 32 back to 64 averages, overlap 0 %; the median floors, the noise density, the harmonic, hum and spur
  tests and how finely the density is printed move back with it (at 1M × 8 the median floors read about 0.18 dB high,
  taken at 4, and now read that much lower, taken at 8). A kept run analysed again returns to its kept figures.
- THD+N's stated notch: THD+N does not move; only the check and the row are no longer given where nothing leaked
  (AES17-2020 notch, Hann, 32,768 points, a 1000.37 Hz tone: ±4.43 Hz against a stated ±4.39 Hz; under the ±10 Hz notch,
  at 8192 points and fewer). `notchNominalHz` reads the resampled spectrum's width, 4.433 Hz in that case. A tone that
  really leaks is still said to widen the notch.

## 24 November 2026: settings refused on stored DAC values, the diagnostics bundle and shared archives, Connect switching demo mode, and the audio export's normalise

**What changed.** Four things.

- Settings: the limits a digital DAC source sets (an upper band-edge at most half a PCM stream's rate, a digital
  sweep's To under 0.49 of the DAC's rate) were checked on every change, so a project saved with values those limits
  now refuse (a 24 kHz band-edge at 44.1 kHz, accepted before them) refused every change on every page, analogue ones
  included, until the DAC page was put right. They are now checked only when a change names the DAC page, or for a
  To, that sweep; such a change is still refused.
- The diagnostics bundle picked the open project's lines of `events.log` by its name, so a project of the same name
  elsewhere brought its lines too; each line of `events.log` now carries a mark of the project's folder (`[name]
  #xxxxxxxx`), and the bundle keeps the open project's by it. Folders on this computer outside the home folder went out
  as they were; they now show as `(a folder, left out)`. Only the connected unit's serial and the last runs' were left
  out; every unit the program has seen now is. The name this computer's user signs in under was replaced wherever it
  stood as a word, keys and settings included, in the bundle and in the project and selected-runs archives, so a
  sign-in name that is also a word the program uses ("dac", "gen") rewrote settings and results; it is now replaced
  only where the program records it (a Continue that named no one, and a recipe's hookup confirmed by it), in a
  project's older logs too, and no key or setting is rewritten.
- Connect (`POST /connect`) that turned demo mode on or off left a DAC held in demo shown as held, and did not try the
  restore records waiting for a device, as the same switch on the Analyzer page does. Both are now done.
- The audio export (`POST /runs/{id}/audio`): `normalise` was read by truthiness, so `"false"` or `"0"` gave a
  normalised file. Any value other than `true`, `false` or none is now refused, 400 `bad_request`, nothing written.

**Why.** A value kept for the DAC page should not stop changes on the pages that don't read it. A bundle is for the
project in question, and what is passed on should name no folder, unit or person of this computer, without touching
the settings and results it carries. Switching demo mode should do the same whichever way it is asked for, and an
export should not take the string "false" for yes.

**How far readings move.** No reading moves.

## 24 November 2026: a recipe run that can't be kept, the report's log page, and the audio export's parts and put-back

**What changed.** Three things.

- A recipe run whose record couldn't be kept in the project (the project file not written) ended `done`. It now ends
  `failed`, its error saying "The recipe run couldn't be kept" and why, and the rest of its ending goes on: the hookup
  a bench change made stale is withdrawn and the job's end is signalled, where before both were skipped and a script
  waiting on the job waited out its time.
- Report, the Project log page: the name this computer's user signs in under was left out only in a Continue's own
  line, though the hookup a recipe's Continue confirms repeats it ("confirmed by Continue (<name>)"); a path in quotes
  kept its folders; a path in the middle of a sentence took the words after it, up to a later slash, for its folders;
  and any line holding " Noted: " printed what followed as typed, path and all. The names Continues were recorded under
  are now left out wherever they stand in brackets, a path's folders are taken only up to its last slash (its file's
  name and the words after it stay), and only a Continue's line has a typed answer.
- The audio export (`/runs/{id}/audio`): a recording's parts are named from the arrays its run keeps, and a run
  imported from an archive keeps that archive's names, so a name holding a folder or ".." was offered and went into
  the default file name, outside the recordings folder, and into the WAV's notes. Only a plain one-piece name is a part
  now (letters, digits, `_`, `.`, `:`, `+`, `@`, `-`): another is not listed, and asking for it is refused, 400 `bad_part`.
  Every part an analogue run keeps is named so. Where the WAV and its notes couldn't both be put in place, the files
  that stood there were put back with any failure ignored, and the answer said that what was there before was as it
  was; a file that can't be put back is now kept where it was set aside, and the answer says which and where.

**Why.** A run not kept has not ended as it should, and saying it is done hides that. A report is made to be passed on,
so it should not name the person or the folders of this computer, yet keep the words around a path. An export should
write only into the folder it names, and say so when it leaves a file other than where it was.

**How far readings move.** No reading moves.

## 24 November 2026: the tone between runs at quitting, the project at quitting, what an archive carries, the audio export's refusals, and a capture's progress

**What changed.** Five things.

- Quitting: a run that ended under Keep playing after quitting had begun still started the tone between runs, arming
  the outputs and playing, and left it playing where the wait ran out; and live and that tone were stopped only after
  the wait, so a settings change meanwhile could start live again. Now live and the tone stop at the first moment of
  quitting, the tone is never started once quitting has begun, nor after a run that a Stop reached after its last
  block, and live's reader still running after the wait keeps the analyzer as a running measurement does.
- Quitting left the open project held in use. Once nothing still runs, the project is now let go.
- The project archive (`/project/export`) and the selected-runs archive (`/runs/export`) copied the project file and
  the run records with the Generator's file as a path on this computer, and with this computer's home folder and the
  name its user signs in under (which a Continue that named no one is recorded under) in their text. In the archive's
  copies the Generator's file is now left out where it is such a path, the home folder shows as `~` and the user name
  as `(this computer's user)`. The files kept in the project are left as they are.
- The audio export: a recording too long for one WAV file is now answered 409 `too_long` with its plain words, for
  the download and the written export alike. A folder at the notes' name, or at the WAV's own name in the recordings
  folder, answered 409 `notes_in_the_way` or `wav_in_the_way`; it is now refused with 400 `bad_path` first, and a
  file that became a folder while the export was written is put back, not moved aside, and the export refused.
- A capture that began just as the per-second updates of the one before ended got none, so the progress shown stood
  still for that whole capture. It now gets them.

**Why.** Quitting should stop what plays at once and start nothing, and a Stop should leave nothing playing. A project
let go at quitting can be opened by the next process. An archive is made to be passed on, so it should carry nothing
that names this computer or its user. A refusal should name what is wrong in the words the API gives for it, and the
progress should move while a capture runs.

**How far readings move.** No reading moves.

## 24 November 2026: the diagnostics bundle, live mode's Stop, keeping a run analysed again, and the audio export

**What changed.** Four things.

- The diagnostics bundle copied the app's whole `events.log`, so another project's events went with it, and its logs,
  status, run records and request trace carried this computer's home folder, the name its user signs in under and the
  analyzer's serial. It now keeps the open project's lines of `events.log` and the app's own, shows the home folder as
  `~`, and leaves the user name and the serial out of every member.
- Live mode: a block read that failed as Stop ended the session held Stop up for the three seconds Stop gives the
  reader, and then published the stale failure: an "unplugged" withdrew the hookup and marked the analyzer lost. Such a
  failure now neither holds Stop up nor is said once its session has ended.
- A saved run analysed again and kept, whose source went to the trash during the analysis: the keep failed with an
  internal error after the run count had already moved on. It is now refused (409 `no_such_run`), nothing is kept and
  no run number is used.
- The audio export: a table of unit labels (`units.json`) holding a label not of the app's own form (the unit's serial
  kept as its own label, say) was taken as the table, so an export said to leave the serial out carried it as the
  unit's label, in the WAV and in its notes. Such a table is now set aside and a new one started, as one that can't be
  read is. A recording too long for a WAV's 32-bit sizes now fails before any sample is packed, not after.

**Why.** A bundle is made to be passed on, so it should carry the project in question and nothing that names the
person, the computer or the unit. Stop ends what it stops, and a failure it caused is not a lost analyzer. A run in
the trash is not there to be kept from. An export that leaves the serial out must leave it out wherever it would go.

**How far readings move.** No reading moves.

## 24 November 2026: the blocks' overlap under the graph for unevenly spaced live blocks

**What changed.** Noise, live, with some blocks dropped (starts 0, h, h + N, h + 2N, h an eighth of the block): the
line under the graph's title gave the blocks' overlap as "0 %: ... each block its own capture", where the tile and the
readings gave the range, "0–87.5 %: ... averages in effect, of 4 blocks". It now gives the range as they do. The noise
method of Frequency response prints a channel's range in its line the same way, where a channel carries one.

**Why.** The graph, the tile and the readings describe the same blocks and must say the same of them.

**How far readings move.** No reading moves; only the line under the graph's title.

## 24 November 2026: a recipe's load stops and the hookup, a job's ending, quitting, and the audio and project exports

**What changed.** Five things.

- A recipe's stop to connect a load, or to take one off: Continue confirmed the hookup for the page as it stood
  afterwards, whatever else had changed at the stop. An attenuator after the outputs changed while the job waited
  (which lets the confirmation lapse) was confirmed by that Continue, and a recipe started with no confirmation gained
  one, so on a page that only listened the step after the stop played through the new attenuator. The confirmation is
  now carried across the load change only where it still holds at the stop; otherwise none is made, the log says the
  load changed with no hookup confirmed, and a step that plays is refused for want of one.
- A job, a sequence, a recipe or a Repeat was said to have ended (done, cancelled, failed) before its ending was done:
  disarming after a failure, withdrawing the hookup where the bench was changed, keeping the recipe's run. Live, another
  run or a change of project could start in between. It is now said to have ended only once that is done, and a failed
  job disarms first.
- Quitting: the running job's outputs stayed armed until it noticed, a job waiting at the bench was not woken, the
  relock measurement was not stopped, and new runs could still start. Now nothing new starts once quitting begins; the
  job is silenced at once and woken, the relock stopped, and both are waited for. One still running after the wait keeps
  the analyzer, which is let go at the process's end rather than under it.
- A run's recording exported as a WAV: the WAV and its notes were staged, and the files they replace set aside, under
  fixed hidden names beside the destination, so a file of one's own under one of those names was written over or
  removed, and a folder at the WAV's name was moved aside and left hidden. Both are now done in a folder made new for
  the export beside the names, removed once empty, and a folder at the WAV's or the notes' name is refused before
  anything is written or moved.
- The whole-project archive (`/project/export`) and a saved run analysed again: the archive is now written as one state
  of the project (a run moved to the trash meanwhile waits for it; since the entry above, without holding up Stop or
  Outputs off), and a run analysed again is graded against the
  measurement's limits and the limits on readings as read together, never half of each where the setup changed during
  the analysis.

**Why.** Continue is the person's word that the load is as asked, never a confirmation of anything else that changed
while the job waited. Nothing should see a run ended, or start on the analyzer, while that run is still silencing its
outputs and putting the bench's record right, and quitting should stop what plays at once. An export should touch no
file but its own.

**How far readings move.** No reading moves.

## 24 November 2026: the THD+N tile's AES17-2020 notch, the tiles' CCIR-RMS, and what a report and a project archive carry

**What changed.** Four things.

- Level & distortion, THD+N tile and checks: the engine kept each channel's AES17-2020 notch in words (its Q, shape
  and the band removed, `notchWords`), but the tile's foot left them out unless the notch had been widened, and then
  gave only its width. It now prints them for each channel whose THD+N is given. Where the combined Q falls outside
  the 1.2 to 3 of AES17-2020 5.2.8, a warning in the checks now names the combined Q and the limit, and says THD+N and
  SNR depart from the standard's notch; before, only the notch's words said so.
- Weighting menu on the THD+N, Noise, THD+N vs frequency and THD+N vs level tiles: CCIR-RMS, one of the weightings
  the setting takes, was missing, so with it set no option was marked and the menu showed Unweighted beside a
  CCIR-RMS reading. It is now listed, and shown selected.
- Report, the settings line (on by default): a Generator run played from a file gave the file's whole path on this
  computer. It now names the signal, File, and the file by its name alone.
- Whole-project archive (`/project/export`): a diagnostics bundle written into the project's reports went with it. It
  is now left out.

**Why.** A reading taken through a notch outside the standard's limits must say so where the reading is shown, not
only in its details, and a menu must show the weighting in force. A report and a project archive are made to be
passed on; the folders of this computer are not the reader's business, and a diagnostics bundle is made for one
request for help.

**How far readings move.** No reading moves. A 20.5 Hz tone through Hann at 16384 points, 48 kHz, has its lobe
removed ±8.79 Hz: with the second-order notch of Q 3 the combined Q is 1.17, under the 1.2 the standard allows. Its
tile now prints "notch Q 3, second-order" with the combined Q, 1.17, and the checks carry a warning naming 1.17 and
1.2.

## 24 November 2026: the leakage message's sums and readings, the overlap of unevenly spaced blocks, and the AES17-2020 notch's Q and hum check

**What changed.** Six things.

- Leakage message, Level & distortion and Noise & hum: THD+N under a weighting (with any notch) or under the
  AES17-2020 notch, and the hiss under a weighting, were tested on unweighted sums of the tone's leak and of the floor.
  Each bin's leak and floor now go through the reading's own power gain there (the weighting under every notch, and
  the AES17-2020 notch's response). Under the one-octave notch the bins from
  f × (1 − 1/√2) up to f × √2, which the residual leaves out, were counted; the whole span it leaves out is now left
  out of the test.
- Leakage message, which readings it names: on an input the generator did not play into (Level & distortion), and for
  a file, noise or a signal that is not one steady tone (Generator page), THD+N, the harmonics and the density are
  withheld, but the message still named them. It now keeps only the readings that stand, and a message left with none
  is removed. Noise & hum made the message before a 50 Hz mains on a project left at 60 (or the reverse) withheld the
  hiss; it is now made after that, from the readings that stand and the bins the density is read from.
- Noise & hum's leakage message took the tallest bin as the tone; it now takes the line whose lobe holds the most
  power, its peak bin within that lobe.
- Overlap of the blocks averaged, Level & distortion and Noise & hum: live blocks starting at 0, h, h + N and h + 2N
  (h an eighth of a block N) took a whole block as the median step, so the overlap was printed as 0 % with the words
  "each block its own capture", where the first two overlap by 87.5 %. Where neighbouring blocks overlap unevenly the
  result now carries `overlapRangePct`, [least, most] percent, and the readings and the tile print that range.
- Level & distortion, AES17-2020 notch: the combined Q was held only to 1.2 from below. It is now held to both limits
  of AES17 5.2.8, 1.2 to 3, with a rounding tolerance: a Q of 1.2 on a narrow cut (computed 1.1999999999999997) was
  called a departure and now keeps the standard's name, and a combined Q over 3 departs and names the limit it passed.
  A cut widened over the tone's skirt was called the tone's lobe; it now reads as the band removed round the tone, with
  the lobe it was widened from. The hum check weighed only the mains multiple nearest the tone against the notch's
  response, and none where the tone sat in the band removed outright; each of the first six multiples is now held
  against it, and a frequency is suggested instead only where all six are clear.
- Window costs (`windowCosts`) at an odd length: the search for the highest side lobe stopped half a bin short of
  n/2, where |W| mirrors.

**Why.** A notch or a weighting takes most of a leak out of the reading it weights, so the leak must be judged after
it, and only on the bins the reading reads. A message about a reading that was withheld speaks of nothing on the
page. A line half a bin off peaks under its power. Blocks a whole step apart on the median can still hold a pair that
overlaps, and that pair is not its own capture. AES17 sets the notch's Q from above as well as from below, and hum at
a multiple the notch weights is read low whichever multiple it is.

**How far readings move.**

- Leakage message: the readings do not move; only the message does. A Hann tone 0.0008 bin off was said to leak
  -94.8 dBc into THD+N where the Q 3 notched residual holds -122.7 dBc of it, and is no longer flagged. Under the
  one-octave notch a louder 1351 Hz line beside a 1 kHz tone was said to leak -39.5 dBc where the bins THD+N reads
  hold -100.4 dBc. Through Rectangle a 60 Hz line on its bin at -20 dBV outranked a line 2 dB stronger half a bin off
  (which peaks 3.9 dB under its power), and the message was missed; it is now said.
- Overlap: no figure moves (the count in effect was already taken pair by pair); the words do. Those blocks print
  "0–87.5 %: 2.84 averages in effect, of 4 blocks". Evenly spaced blocks print as before and carry no
  `overlapRangePct`.
- AES17-2020 notch: THD+N does not move; only its words and the hum warning change. A 1 kHz tone between bins at
  32,768 points through Hann read "the tone's lobe ±189 Hz removed" for a lobe of ±4.39 Hz and now reads "±189 Hz
  round the tone removed (its lobe ±4.39 Hz, …)". A 330 Hz tone on 50 Hz mains weights the 300 Hz hum 6.07 dB down
  at Q 3, so THD+N reads that hum that much low, and this is now said; the frequency suggested instead (275 Hz for
  260 Hz) could itself weight a multiple 3 dB or more down, and is no longer offered.
- Window costs: only at an odd length, which Level & distortion's and Noise & hum's FFT sizes never are; asked of the
  windows route at an odd length, a window whose highest side lobe lies at n/2 moves. A symmetric 25-point Hann times
  1 + 0.8(−1)^j read its highest side lobe as -2.94 dB at 12.06 bins and now reads -1.94 dB at 12.5; a plain Hann,
  whose highest side lobe is its first, is unchanged.

## 24 November 2026: what a report's log page, a shared setup or recipe, and the bench scripts carry of this computer

**What changed.** Three things.

- Report, the optional log page: a Continue that named no one was printed with the name this computer's user signs in
  under, and every export, recording and test file with its absolute path. The log page now prints such a Continue as
  by this computer's user, without the name, and a file the program wrote by its name alone (`…/name`). What the
  person typed after `Noted:` is printed as typed. The project's own log is unchanged, so older entries are printed
  the same way.
- Exported setup, `GET /api/v1/setup` and exported recipe: the Generator's file stays in the settings after the
  signal goes back to Sine, and its absolute path travelled with them. Where it is a path on this computer it is now
  left out of the shared setup and of an exported recipe's steps (one saved before with the path included too); a
  template, kept on this computer, keeps it. A File step exported so plays the file chosen on the Generator page where
  the recipe is run. The recipe creator's Take the page's settings takes the file only while the page plays one.
- Bench scripts (`app_api_check`, `bench_pass`, `glitch_check`, and the drive, IMD and wave checks): the report,
  project and recording paths they write or print are given from the folder that holds the project (or by the
  project's folder name), where they named the home or temporary folder they ran in.

**Why.** A report, a setup or recipe file and a kept summary are made to be passed on; the name someone signs in
under and the folders of their computer are not the reader's business, and a path on one computer plays nothing on
another.

**How far readings move.** No reading moves. Only the log page's wording, what a shared setup or recipe holds, and
the paths in the bench scripts' summaries change; the measured figures are unchanged.

## 24 November 2026: what a WAV export writes over

**What changed.** Two things.

- WAV export, the notes beside the WAV: a `.txt` of the notes' name was taken for an earlier export's notes, and
  written over, whenever its first line began as the notes' do. It is now taken for one only while it is a plain file
  (not a link), every line of it has the notes' form, and the WAV beside it carries those notes word for word.
  Otherwise the export answers 409 `notes_in_the_way`, before anything is written.
- WAV export to the recordings folder (no path given): a file already under the WAV's name was written over whatever
  it was. It is now written over only when it is an earlier export's WAV (a plain file carrying an export's notes);
  otherwise the export answers 409 `wav_in_the_way`. A name found free is taken only while it still is.

**Why.** Notes edited by hand, or left behind without their WAV, are someone's own text, and a file in the recordings
folder that no export wrote is someone's own too; neither is the program's to replace.

**How far readings move.** No reading, sample or note moves. Some exports that wrote over such a file before are now
refused, and say which file is in the way.

## 24 November 2026: the AES17-2020 notch's departure and hum warning, the largest tone, odd lengths, and a floor's WAV

**What changed.** Six things.

- Level & distortion, AES17-2020 notch: what the notch removes outright (the tone's lobe and a bin) is part of its
  combined response, whose Q AES17 5.2.8 sets at 1.2 or more. Where that removal is wider than such a notch allows (a
  tone a few bins up: 20.5 Hz at 16,384 points through Hann, ±8.79 Hz removed, a combined Q of 1.17), the notch's
  words now say the reading departs from the standard's notch, and that a larger FFT narrows the lobe, instead of
  naming the standard's notch. The hum warning beside a tone near the mains took the ±10 Hz of the other notch; under
  the AES17-2020 notch it now takes the band really removed, and for a mains multiple past it that the notch still
  takes 3 dB or more off it says by how much the notch weights the hum there, rather than that the hum was taken out
  with the tone.
- Level & distortion's leakage message: the largest tone in the capture was its tallest single bin, looked for only
  outside THD+N's notch and a lobe more. Lines are now compared by the power of their lobes, and looked for wherever
  their lobe clears the fundamental's own lobe (or the spread it was summed over), inside THD+N's notch too.
- The count of averages the gates and median floors use took the effective count only when the median step between
  block starts was under a block. It now follows the effective count wherever any two blocks of a record overlap.
- Odd transform lengths (resampled and period-matched records): the tone's modelled leakage, each harmonic's spread
  test and the harmonics' skirts are taken at the record's own length, where they were taken one sample short; and the
  Equiripple window at an odd length is the symmetric design of that length, where it was a zero followed by the
  design one sample shorter.
- WAV export: a Noise run's floors on other ranges (parts `F<range>` and `S<range>`) were given the run's own input
  range, so their range-form samples, the WAV's notes and the text file beside it named and scaled them to the wrong
  range. They now take the range their part was recorded on, runs kept before included.
- WAV export: the WAV and its notes are now written beside their names and put in place together, one export at a
  time; a failure leaves the pair that was there as it was and says nothing was written.

**Why.** A notch wider than AES17 allows should not carry its name, and hum the notch only weights is not taken out.
A line half a bin off peaks lower than its power, and a stronger line inside the notch still leaks into the readings
the message is about. Blocks a whole step apart on the median can still hold a pair that overlaps. A window built
one sample short, or a zero before it, is not the window of the record it is applied to. A floor recorded on
another range is scaled to that range. A WAV left beside the notes of an earlier export could pair an anonymous WAV
with notes naming the serial.

**How far readings move.**

- AES17-2020 notch: THD+N does not move; only its words, and the hum warning, change. A tone at 125 Hz with hum at
  120 Hz is no longer said to have taken the hum out with it; it is said to be weighted about 12 dB down (THD+N reads
  it that much low). A tone far enough up that its lobe is narrow keeps the standard's name.
- Hum warning, every notch: its notch now follows the window THD+N is read through, Hann for Kaiser 5, Kaiser 7 and
  Bartlett, and for Rectangle and Hamming with a tone between bins read by Window. Kaiser 7 at 8192 points and 48 kHz,
  ±10 Hz notch, a tone at 70 Hz and 50 Hz mains: the notch was taken as ±23.4 Hz and the hum was said to be taken out
  with the tone; it is ±17.6 Hz, as THD+N removes, and the hum warning is not given (only the note that the tone's H2,
  140.6 Hz, falls on the mains' third multiple is said). Rectangle with Round to the FFT Off, read by
  Window, at 65 Hz: ±11.7 Hz and no warning before; ±17.6 Hz and a warning now.
- Leakage message: the readings do not move; the message is said where it was missed. A line half a bin off and 1 dB
  stronger than a fundamental on its bin (its tallest bin under the fundamental's through Hann) is now the tone
  tested, as is a stronger line 9 bins from a 1 kHz tone under the ±10 Hz notch, or 100 bins from it under One octave.
- Count of averages: only where blocks are dropped from a live record so that one pair overlaps among blocks a whole
  block apart. Starts 0, h, h + N and h + 2N (h an eighth of a block N) counted 4 and now count 3 (about 2.9 in
  effect); the median floors, the gates and how finely the density is printed move with it, as in the entry below.
  It also, without intent, halved the count of a Level & distortion run taken in several records; that is put right
  in the entry on the count of averages of a run taken in several records, above.
- Odd lengths: by rounding-level amounts. A lone tone's leakage model through Hamming at 7,895 points differed from
  the spectrum by up to about 8 × 10⁻⁶ of each bin, and now by under 10⁻⁸. The Equiripple at an odd length had its
  centre half a sample off, which turned every line's phase; what moves in a reading through it is the difference
  between the window of that length and the one a sample shorter, a rounding-level change no test gives a figure for.
- Floor's WAV: the samples of the range-form WAV scale by the difference between the run's range and the floor's
  (its full scale is that range's), and its notes and text file name that range. The readings do not move.
- Export pairing: no reading or sample moves.

## 24 November 2026: a kept run analysed again with CCIR-RMS is read RMS

**What changed.** A kept run analysed again with its weighting turned to CCIR-RMS (`POST /runs/{id}/analyse`, or
`python -m app.reanalyse` with `--set noise.weight=CCIR-RMS`) was read through the detector the run was made with,
average-responding or quasi-peak as well as RMS. It is now read RMS, as a fresh run with that weighting already was,
and the change of detector is listed with the other changes (`changed`). An average-responding or quasi-peak detector
named in the same change is refused (400 `invalid_setting`), as it is when the settings are changed.

**Why.** CCIR-RMS is the ARM curve read RMS (AES17-2020 5.2.7): a figure read through another meter is not comparable
and should not carry its name.

**How far readings move.** Only for a run made with the average-responding or the quasi-peak detector and analysed
again with CCIR-RMS; a fresh run, and a run made with the RMS detector, read as before. The noise reading moves from
that detector's figure to the RMS one: on random noise an average-responding meter reads about 1.05 dB under RMS, so
such a reading goes up by about that much; a quasi-peak one moves by the gap between the two meters on that noise.

## 24 November 2026: live blocks dropped, THD+N's make-up under the AES17-2020 and one-octave notches, and Noise & hum's leakage message

**What changed.** Four things.

- Live averaging: when blocks are dropped from a live record, their starts are no longer evenly spaced. The count of
  averages in effect (`effectiveAverages`) and the noise block statistics (`effective`, `independent`) laid one
  median hop over every block, so blocks far apart counted as neighbours. Each pair of blocks is now counted at its
  own separation within its record, under Power and Exponential averaging alike. Evenly spaced blocks give the same
  count as before, except a Level & distortion run taken in several records, whose count this halved without intent;
  that is put right in the entry on the count of averages of a run taken in several records, above.
- THD+N's make-up (how much of the residual is distortion, hum and noise): under the AES17-2020, second-order notch
  the residual weights every bin by the Q 3 response, but the make-up counted each hum line whole and capped it at the
  residual. A hum line, and what stands on the tone's lobe, now counts only as far as the notch passes it. A hum line
  inside the notch is taken out of the hum by its own weighted share, not by its unweighted power.
- THD+N's make-up under the one-octave notch: the residual leaves out everything from f/√2 to f × √2 round the tone,
  but the make-up left out only the mains lines within f × (1 − 1/√2) of it (293 Hz at 1 kHz, the notch's lower side),
  and counted the rest (a 1380 Hz line beside a 1 kHz tone) as hum. It now leaves out the lines the residual leaves
  out.
- Noise & hum's leakage message looked for the tone only in the band the noise is summed over, while the noise
  density is read at fixed frequencies whatever the band. It now takes the tallest bin between 10 Hz (or the window's
  lobe and a bin above DC, whichever is higher, but never above the band's own lower edge) and half the sample rate,
  the whole capture above that, where that peak stands clear of the noise beside it, whatever the band; each reading
  is tested on its own bins as before.

**Why.** Blocks dropped between others are not overlapping neighbours, and the count set the gates and the median
floors as if they were. The make-up should be made of what the reading holds: the AES17-2020 notch passes only part
of a line beside the tone, and the one-octave notch none of a line in the octave it takes out. The leakage message is for a tone that leaks into a reading, whichever band the noise is summed
over.

**How far readings move.**

- Live averaging: only when blocks have been dropped. Starts 0, h, 16h and 17h (h an eighth of the block) counted 1.47
  averages through Hann and now count 2.21 (1.38 and 2.27 rectangular), and the gates' count goes from 1 to 2. What
  that count sets moves with it: the step from a median to a mean (the noise density, the median floors, the floor
  under a hum line, the noise taken off each harmonic), the harmonic, hum and spur gates, and how finely the density is
  printed.
- THD+N's make-up: the THD+N reading does not move; only its make-up does. Under the AES17-2020 notch a 960 Hz line
  beside a 1 kHz tone read as 100 % of the residual and now reads its true share, about 18 % in the case tested. A
  line farther from the tone, which the notch passes almost whole, moves little. Under the other notches the make-up
  moves only where a hum line lies inside the notch and the band is weighted.
- THD+N's make-up under the one-octave notch: the THD+N reading does not move; only its make-up does. A 1380 Hz line
  beside a 1 kHz tone is no longer in the hum; a 1500 Hz line, past the octave and in the residual, still is.
- Leakage message: the readings do not move; the message is said where it was missed. With a 40 to 80 Hz band, the
  1 kHz density beside a 1000.37 Hz tone now carries the message, as it did with the full band. A tone captured above
  0.45 of the rate (22 kHz at 48 kHz, through Rectangle) is now the tone the message names, and at 4096 points through
  Hann, where the lobe past DC reaches 35 Hz, a 25 Hz tone is the tone judged, not its own skirt near 47 Hz.

## 24 November 2026: the AES17-2020 notch's width, the Hann fallback's averaging, and the leakage message

**What changed.** Four things in Level & distortion.

- The THD+N notch AES17-2020, second-order removed every bin within ±10 Hz of the tone before weighting the rest by
  the Q 3 response. It now removes only the tone's own lobe and a bin (still widened where the tone leaks, with the
  same check), and weights every other bin by the response. Its words give that width ("notch Q 3, second-order
  (AES17-2020), the tone's lobe ±4.39 Hz removed" through Hann at 48 kHz and 32,768 points), and the message that the
  notch was widened for a leaking tone measures from that width and closes with it. The ±10 Hz and octave notches are
  as they were.
- Through Kaiser 5, Kaiser 7 and Bartlett, on a tone that is not resampled, THD+N, the noise and the SNR are read
  through Hann instead. Under Exponential averaging that Hann spectrum was an equal power average of the blocks, with
  its count of averages taken for equal weights. It is now the exponential average, with the exponential weights and
  their effective count, the spectrum the harmonics were already read from. Power and synchronous averaging are as
  they were.
- The leakage message tested the fundamental selected; it now tests the largest tone in the capture. Where a line
  outside the fundamental's notch holds more in its lobe than the fundamental, its frequency is fitted from the
  window's shape and its leakage is the one tested, and the message names it.
- A tone read under 0.001 bin off its bin is still analysed as on its bin (no leakage modelled, the notch centred on
  the bin), but its frequency now carries the offset as read, and the leakage message tests the tone at that
  distance.

**Why.** The ±10 Hz removed what the stated Q 3 response passes: past the tone's lobe, a line within 10 Hz of it was
taken out whole instead of weighted. The equal Hann average did not weigh the blocks as the Exponential setting shown
says. The leakage message is meant for the tone that leaks most, which need not be the fundamental, and a tone
under 0.001 bin off still leaks past the notch through Hann.

**How far readings move.**

- AES17-2020 notch: only where the tone's lobe and a bin are narrower than 10 Hz (larger FFTs, narrower windows), and
  only by what lies between the lobe's edge and ±10 Hz, which now counts weighted. A line at -40 dBc at 29.30 Hz
  beside a 21.97 Hz tone (48 kHz, 65,536 points), which Q 3 passes 1.23 dB down, read THD+N -140.8 dB and now reads
  -41.23 dB. With nothing in that span THD+N moves only by the response-weighted noise of those few bins. THD is
  unchanged.
- Hann fallback under Exponential averaging: THD+N, the noise and the SNR now follow the newest blocks as the setting
  weighs them. With the residual in the newest of 16 blocks at Averages 4, that block counted 1/16 instead of 0.2525,
  and the residual read 6.06 dB low; it now reads as averaged. For a signal that stays the same over the blocks the
  readings move only by the scatter of the average, and the floors and gates read from that spectrum follow the
  exponential count.
- Leakage message: the readings do not move; the message is said where it was missed. A line 10 dB over the tone,
  8.5 bins above H2, leaks -67.35 dB a bin into H2's bins through Hann, and H2 (with Every harmonic bin) now carries
  the message. A tone at bin 171.0005 of 8,192 through Hann leaks -98.9 dBc past the notch into a -120 dBc residual,
  and THD+N now carries the message.
- The fundamental's frequency carried on from a tone between bins read by Window (the harmonics' frequencies and the
  other channel's reading with it) can now differ by the offset under 0.001 bin that was set to nought.

## 23 November 2026: one count of the averages in effect

**What changed.** Live listening at the Faster update rate averages blocks that overlap: at 48 kHz each block starts
12,000 samples after the last, so blocks of 32,768 points overlap by 63 % and blocks of 65,536 by 82 %, and from
131,072 points each starts an eighth of a block after the last (87.5 %). The noise
statistics count such an average as fewer averages than blocks. That count sets the step that turns a median into a
mean (the noise density, every median floor, the floor under a hum line and the spurs' floor, the noise taken off
each harmonic), the harmonic, hum and spur gates, and how finely the density is printed. Under Power averaging it was
1 + (N − 1) × hop / FFT, the blocks' worth of frames they hold; under Exponential averaging it was the count of an
exponential average of separate blocks, which leaves the overlap out. It is now the effective number of averages
from the window's own overlap correlation (Welch's count; under Exponential averaging each block weighed as the
average weighs it), rounded: the figure the result prints beside the readings and the DAC measurements use.

**Why.** The old count was wrong both ways, and the readings with it. Measured with white noise of a known density
(10 nV/√Hz, the density at 10 kHz, 400 runs of both channels each; Power: 8 blocks; Exponential: Averages 8 holding
32 blocks at 32,768 points, Averages 4 holding 16 at 65,536), the error of the density, before and now:

| Window, FFT | Power: count | Power: density error | Exponential: count | Exponential: density error |
|---|---|---|---|---|
| Hann, 32,768 | 4 → 6 | +0.11 → −0.02 dB | 15 → 11 | −0.08 → −0.04 dB |
| Hann, 65,536 | 2 → 3 | +0.25 → −0.00 dB | 7 → 3 | −0.36 → −0.08 dB |
| Blackman-Harris, 32,768 | 4 → 8 | +0.16 → −0.02 dB | 15 → 14 | −0.04 → −0.04 dB |
| Blackman-Harris, 65,536 | 2 → 4 | +0.37 → −0.01 dB | 7 → 4 | −0.25 → −0.09 dB |
| Flat top, 32,768 | 4 → 8 | +0.18 → −0.00 dB | 15 → 14 | −0.03 → −0.02 dB |
| Flat top, 65,536 | 2 → 7 | +0.51 → −0.03 dB | 7 → 6 | −0.11 → −0.07 dB |
| Kaiser 14, 32,768 | 4 → 8 | +0.17 → −0.02 dB | 15 → 14 | −0.04 → −0.03 dB |
| Kaiser 14, 65,536 | 2 → 5 | +0.39 → −0.06 dB | 7 → 4 | −0.23 → −0.08 dB |
| Equiripple, 32,768 | 4 → 8 | +0.18 → −0.01 dB | 15 → 14 | −0.04 → −0.03 dB |
| Equiripple, 65,536 | 2 → 5 | +0.44 → −0.01 dB | 7 → 5 | −0.18 → −0.10 dB |

Under Power averaging the old count was too few averages, so the medians were read as means too high (+0.11 to
+0.51 dB) and the gates were stricter than they say. Under Exponential averaging it was too many, so the readings
were low (−0.03 to −0.36 dB) and the gates let noise through: noise alone was reported as hum, where the stated rate
is 1 %, in 19.5 % of readings through Hann at 65,536 points, 4.1 % through Blackman-Harris and 2.9 % through Kaiser 14
at 65,536, and 1.0 % through Hann at 32,768; it is now 0.0 to 0.1 %. Noise alone counted as a harmonic of THD in
4.4 % of readings through Hann at 65,536 (1.0 % through Blackman-Harris and Kaiser 14 there); now at most 0.3 %. Under
Power averaging those rates were 0 % and are now 0.1 to 0.3 %. The effective number itself is right: measured from
how each averaged bin scatters over 1,000 runs, it equals Welch's figure in all 20 cases above (Hann at 32,768 points,
Power: 6.248 ± 0.007 against 6.248).

**How far readings move.** Only live readings at the Faster rate, through every window, Hann included. The noise
density, the THD floor and every median floor move by the difference of the two errors above: under Power averaging
down by 0.12 to 0.54 dB, most at 65,536 points through the flat top; under Exponential averaging up by 0.01 to
0.28 dB, most at 65,536 points through Hann. The hum, hiss, harmonic and spur decisions follow the count, so a hum
line, a hiss reading or a harmonic that stood near its gate can appear or go (a hiss reading appeared through
Blackman-Harris at 32,768 points on one recording). The readings that sum powers do not depend on the count: the
level, THD+N and the SNR's noise moved by 0.0006 dB or less; the hiss, whose bins under the mains lines' skirts are
filled from a median floor, by 0.013 dB or less, nearer the truth. The noise
readings' block statistics count overlapping blocks the same way: 8 blocks at 50 % overlap through Hann are 7.63
averages for a spectral bin, printed as 8 (it said 4); the band's noise readings can amount to fewer (8 rectangular
blocks at 87.5 % overlap: 1.97 for a bin, about 1.5 for the band). Runs, whose blocks are each their own capture, do not move, and live
listening with Live updates set otherwise than Faster, whose blocks do not overlap, does not either.

**What is still not exact.** A small error remains, always low: up to 0.06 dB under Power averaging (Kaiser 14 at
65,536 points) and up to 0.10 dB under Exponential averaging (the Equiripple at 65,536). The step that turns a median
into a mean, (1 − 1/9K)³ for K averages, assumes the bins' powers have a chi-squared shape. An average of overlapped
blocks has the variance of K separate ones but a longer upper tail (its third cumulant is 1.01 to 1.16 times a
chi-squared's under Power averaging and 1.32 to 1.44 times under Exponential averaging), so its median lies lower
under its mean than the formula says. Rounding the count to a whole number adds between −0.02 and +0.05 dB.

## 23 November 2026: the Equiripple window reaches 170 dB, and one definition of leakage

**What changed.** Three things, together.

- **The Equiripple window** (a Dolph-Chebyshev window, every side lobe 170 dB down) is now built as a zero followed by
  a symmetric design of one point fewer than the transform, at every transform length, even and odd. Its Chebyshev
  samples are computed in offsets from 1, so nothing is lost to rounding at long lengths, and no length is
  interpolated from a shorter one any more. Before, the window was the periodic form of a design one point longer
  than the transform: the end sample it dropped, 176 dB under the window's sum, added to every side lobe, and above
  131,072 points the window was interpolated from 131,072 points, which cut its spectrum off. It reached about 166 dB
  at 4,096 points, 165.3 dB at 65,536 and 163.7 dB at 1,048,576. It now reaches 170.0 dB at every length.
- **Leakage has one definition.** What a tone leaks into a bin some distance away through the window is now taken
  from the window's own transform at the transform length in use, everywhere: in the skirt of a tone taken off
  before noise is read beside it, in a line's level read between bins, in the hum and noise readings' masks, and in
  the message that says a reading is limited by the window's leakage. The transform is tabulated once for each
  window and length and kept (the least recently used tables are dropped first). The model used before treated the
  window as very long: closed forms for the simple windows, and tables at 1,024 or 4,096 points for the Kaiser
  windows and the Equiripple. It is retired.

- **One noise bandwidth.** The noise bandwidth that turns a bin's noise into a density, the spurs' per-bin floor into
  a tone's amplitude and the oscillation check's bin into its reference band is the window's own at the transform
  length in use (N Σw² / (Σw)², the figure the window's costs print). It was a figure for the window by name, which
  for the Kaiser windows and the Equiripple was taken at 4,096 points whatever the length.

**Why.** A window named for a figure should reach it, and the window selector now prints each window's highest side
lobe beside its name. A definition should exist once: with two, a reading through Kaiser 14 or the Equiripple could be
flagged as limited by leakage while the analysis beside it took off a skirt worked out differently, by up to 3.5 dB;
and the leakage message and the skirts took the noise bandwidth at the length in use while the density beside them
took the 4,096-point figure.

**How far readings move.** Through the Equiripple, bin by bin, only far under the analyzer's own noise and distortion:
every change in what a tone leaks into one bin is at 164 dB under the tone and below. Not so through the Kaiser
windows and Bartlett. For a tone on a bin at 65,536 points the largest change in one bin is 147 dB under the tone
through Kaiser 14, 97 dB through Kaiser 7, 86 dB through Kaiser 5 and 113 dB through Bartlett, near the tone, where
the window's own leakage is larger still (118, 61, 46 and 36 dB under the tone). Further out, the model used before
put no leakage at all at whole-bin offsets more than 128 bins from a tone on a bin through the Kaiser windows, where
the window's own transform leaks into every bin. Level & distortion takes every reading but the spectrum through Hann
for Kaiser 5 and 7 and Bartlett, and readings through them did not move (below); through Kaiser 14 it does not, and
its noise density moved (below). Summed over a band through the Equiripple the change is more than bin by bin. A tone
and its mirror image at the negative frequency leak equally into every bin through this window, so the leakage summed
over 20 Hz to 20 kHz swings by about 20 dB with the tone's starting phase, before and now. Its worst over the phase
rose by up to 3.6 dB, to about 126 dB under the tone at 65,536 points, which is about 10 dB under the analyzer's own
floor. Readings made through the Equiripple near that floor moved with it. Where a reading became a dash, the dash was
checked against the true leakage of a pure tone; none was found to be over-cautious. Unless said, the figures below
are from synthesized tones with white noise of known level, analysed 40 times with different noise and each time a
tone starting at a random phase, and from Level & distortion on the simulated analyzer.

- **The Equiripple, bin by bin.** The side lobes move by up to 6 dB, at 164 dB down and below. A tone on a bin leaks
  about 173 dB under itself into each bin, against 176 dB before (the old window's dropped sample partly cancelled its
  ripple at whole bins). Its main lobe is 12.94 bins wide at every length (12.91 to 12.98 before), and its noise
  bandwidth moved in the fourth digit (2.516106 to 2.517335 bins at 4,096 points, 2.516116 to 2.516193 at 65,536).
- **The Equiripple, over the band.** The old window's far side lobes fell away; the new one's stay 170 dB down to the
  band's end, as an equiripple window's do. Summed over 20 Hz to 20 kHz outside ±10 Hz of the tone, for tones at
  997.3, 1000 and 1234.567 Hz and one on a bin near 1 kHz, each at 64 starting phases:
  - the tone's own leakage, without its image, rose by 2 to 4 dB: from −138.4 to −138.7 dBc to −134.8 to −136.5 dBc at
    32,768 points, and from −135.5 to −135.7 dBc to −131.8 to −133.4 dBc at 65,536 points;
  - with its image, as a real signal leaks, the sum depends on the phase: at 32,768 points it ran from −151.4 to
    −132.6 dBc before and runs from −145.5 to −129.6 dBc now; at 65,536 points from −151.7 to −129.6 dBc before and
    from −144.0 to −126.0 dBc now (the most at 1234.567 Hz). The worst phase now against the worst before is −0.1 to
    +3.6 dB, as the frequency goes; at any one phase the change runs from −4.6 to +21.3 dB.

  The analysis's model of the sum now reads within 0.2 dB of the true sum at 65,536 points and within 1 dB at 32,768,
  at the 16 phases tried; before, it read up to 10 dB under the old window's true sum at some phases.
- **The Equiripple: THD+N and the SNR near the floor.** Where the leakage stands over what is left, THD+N and the SNR
  are a dash. With a −3 dBV tone (1 V peak) at 997.3 Hz, H2 at −140 dBc and the noise at −161 dBV (THD+N about −137
  dB) at 65,536 points, THD+N is now a dash in all 40 runs; before, 31 were a dash and the other 9 read 2.0 dB high on
  average (from 0.7 dB low to 7.3 dB high). The dash is right: the leakage summed over the band there is −126 to −137
  dBc as the phase goes, as large as the reading or larger. Higher up, with H2 at −120 dBc and the noise at −131 dBV
  (THD+N about −117 dB), THD+N at 997.3 Hz is now a dash in 8 runs of 40 (none before) and reads 0.10 dB high on
  average where read (0.01 dB before); at 1234.567 Hz it is a dash in 2 runs of 40 (none before) and reads 0.03 dB
  high on average (0.04 dB low before).
- **The Equiripple: the noise beside a tone.** At 32,768 points, beside a −3 dBV tone at 1000 or 997.3 Hz (H2 at −100
  dBc, the noise at −121 dBV), the noise reads +0.01 dB (1000 Hz) and −0.02 dB (997.3 Hz) from the truth on average,
  against −0.04 and −0.03 dB before, and the SNR moves with it. At 65,536 points, with the noise at −131 dBV, 128 dB
  under a −3 dBV tone and about as large as the tone's leakage summed over the band (−126 to −144 dBc as the phase
  goes), the noise and the SNR are more often a dash: at 1234.567 Hz in 37 of 40 runs (22 before), and in the 3 runs
  read the noise reads 1.05 dB high on average (before: 18 read, 0.94 dB high on average, from 0.15 dB low to 2.33 dB
  high); at 997.3 Hz in 33 of 40 (14 before), the 7 read 2.30 dB high on average (before: 26 read, 0.88 dB high). The
  SNR, the tone over that noise, reads as much low. Through
  this window a tone's leakage and its mirror image's are equally large in every bin, so how they add rests on the
  phase the analysis fits to the image from noisy bins; where the fitted phase puts the leakage well under what it is,
  it is neither taken off nor flagged, and the noise reads high (the SNR low). That was so before too, and it is not
  yet caught.
- **The Equiripple: the noise density in Level & distortion** (a 0 dBV tone at 1 kHz, hum at 50 and 150 Hz). Single
  readings at 100 Hz, 1 kHz and 10 kHz moved by −0.66 to +2.42 dB: a median over the few dozen bins of a third octave
  scatters that much when the bins left out round the lines change (−0.45 dB at 1 kHz at 32,768 points, and +0.35 dB
  at 100 Hz at 65,536, in the recordings first looked at). On average over 60 readings at 32,768 points they moved by
  +0.10, +0.03 and −0.04 dB, and over 40 at 65,536 by +0.32, +0.14 and −0.06 dB. Against Hann on the same recordings
  the Equiripple now reads +0.28 ± 0.12, +0.06 ± 0.04 and +0.04 ± 0.01 dB at 65,536 points (before −0.05, −0.08 and
  +0.10 dB): a third octave's bins may hold leakage up to a tenth of the noise and still be read, and the new window's
  leakage there is real. THD, THD+N, the SNR and the noise level in those runs moved by 0.004 dB or less.
- **The Equiripple: the mains.** In one recording the old window took a 59.4 Hz bin for the mains; the new one finds
  the 50 Hz line, as every other window does. The spurs at 50 and 150 Hz are now named mains × 1 and × 3, a warning
  says the mains reads 50 Hz, and THD+N's make-up says "hum with noise" where it gave hum and noise apart. A
  correction.
- **Kaiser 14.** At 65,536 points, for a tone half-way between bins the leakage taken off more than 128 bins from the
  tone changes by 0.3 dB at most. Nearer a bin it changes more: a tenth of a bin off, the model used before read it up
  to 13 dB high in some bins there, and a hundredth of a bin off from 17 dB low to 26 dB high. For a tone on a bin it put no
  leakage at all at whole-bin offsets more than 128 bins away, where the window's own transform leaks 157 dB under the
  tone and less into each bin (157 to 162 dB in the first 40 bins past 128). Every such change is at 157 dB under the
  tone and below, but at 65,536 points that is at the analyzer's own noise, not far under it. With a 0 dBV tone on a bin at 999.76 Hz on the simulated analyzer, Level & distortion's noise density
  at 1 kHz is now a dash; it read 16.7 and 17.6 nV/√Hz where Hann read 15.7 and 16.1 on the same recording. The dash
  is right: the leak of the tone and its image stands over a tenth of the noise in 293 and 297 (the two channels) of
  the 299 bins of that third octave outside the tone's lobe (1.4 and 1.8 dB over the noise at the median), and those
  bins read through Kaiser 14 stand 6.3 to 7.3 dB over Hann's noise, so no bins of plain noise are left. The figure
  before was 0.5 to 0.8 dB high, leakage read as noise in bins the old model left unmasked. At 32,768 points it was a
  dash before too.
- **Kaiser 7.** With H2 at −120 dBc beside a 0 dBV tone between bins (1234.567 Hz, 65,536 points), the tone's skirt
  over H2's lobe is −104 dBc, 16 dB over the harmonic. The bound on the two's cross term at H2 rose by 0.02 dB with
  the exact transform (0.08 dB at H3, 0.14 dB at H4), which turned THD into a dash in 1 run of 8 where it read
  −117.70 dB (the truth −117.26 dB). In other runs of the same case THD was already a dash or found no harmonic
  before: the reading sits on the edge of the rule.
- **The other windows.** The leakage taken off changes by hundredths of a dB at most (0.013 dB for the cosine-sum
  windows, 0.027 dB for Bartlett). Readings through Hann, Blackman-Harris, Rectangle, Hamming, Bartlett and Kaiser 5
  and 7 were identical on the simulated analyzer's recordings, and within 0.0000001 dB on synthesized tones; through
  the flat top a tone's offset is now read at the length in use, which moves its readings by 0.000006 dB at most.
- **The noise bandwidth at the length in use.** Through Kaiser 5, 7 and 14 and the Equiripple only, by 0.002 dB or
  less: Noise & hum's density offset through the Equiripple at 32,768 points is −5.665 dB, not −5.667 dB. Through the
  cosine-sum windows and Bartlett nothing moves. (The leakage message, a flag and not a reading, tests THD+N and the
  hiss on the leak and the floor summed over the bins they sum, and a harmonic over the bins it was summed over
  against the floor read beside it; the costs in a Level & distortion result are those of the window the readings were
  read through.)

**Saved results.** A run saved before this change and made through the Equiripple window will not re-analyse digit
for digit: its readings move by the amounts above. There is no setting to keep the old window: two versions of one
window would be worse than a documented change.
