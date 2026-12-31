# Plan and timeline

Last updated: 31 December 2026, at version 0.78.0.

This page says what is planned, in which order, and roughly when. [backlog.md](backlog.md) holds the detail of
every open item; this page holds the order and the dates. The maintainer brings it up to date with every commit to
`main`: a released row moves to "Released since this plan began", and the dates after it move with it.

The dates are estimates, not promises. They assume a release every two to four days, and they are
deliberately generous for the large features. Version numbers are provisional: a release takes the next number
when it goes out, so a number here can change.

## The releases, in order

| Version | What it brings | Estimate | Needs from the owner |
|---|---|---|---|
| 0.79.0 | DSD512 and DSD1024: the program's own DSD test signals and test files (DSF, DSDIFF) at 22.5792 and 24.576 MHz and at 45.1584 and 49.152 MHz, with modulator profiles for both rates. They reach a DAC as test files that a player plays, and they show in the demo. Through the Mac's own audio output the program plays no DSD to a real device at any rate today: DSD would travel there as DoP, and the program cannot know that a DAC decodes DoP, so it refuses. That stays as it is. DSD1024 could not travel as DoP in any case, because its carrier would be 2.8224 or 3.072 MHz. | 9 January | Nothing |
| 0.79.1 | The USB link to the analyzer, after a close look at it on 31 December 2026. The app drives the analyzer itself, from inside the app, and installs nothing into macOS; that the app is not signed by a developer does not limit this. What the look found is cured here: the installer's check loads the app's own USB library, which it never did; a failure to open the analyzer says which step failed and names every cause, not only another program; the threads that carry the samples survive an interrupted wait; a live reading is stopped before the link is closed when the analyzer is unplugged; a link that went stale over sleep and wake is opened again; macOS does not slow the app while any reading runs behind a covered window. | 13 January | A bench trial with the analyzer once it is installed: unplugging, sleep and wake, a covered window; and the built app opened once with a real analyzer, which has not been done yet |
| 0.80.0 | Native DSD sent by the app: the app sends its DSD test signals to the DAC by itself, without DoP. First to a network endpoint: the app becomes a sender for ZeeFlow v1, a public protocol that carries native DSD up to DSD1024 to a streamer, which hands it to the DAC. Today the app plays through the Mac's audio output or writes test files for a player, and has no route of its own to a streamer. The app cannot read a streamer's volume, so it plays only after the person confirms that the volume is fixed and does not attenuate, and the first tone is a quiet one. Over USB straight from the Mac it is not planned: macOS's own audio system has no DSD format, and an app could send DSD there only by taking the whole USB device away from macOS, as administrator or with a permission that Apple grants. | 23 January | A yes to the proposed words of the hookup confirmation for the new route; macOS's Local Network permission for the app; a bench trial with a streamer and the DAC |
| 0.81.0 | The DAC check and the hookup confirmation keyed on the device that is named. Later runs show the path words of the last check. The hookup is confirmed again when a different analyzer is connected or DUT volume control is changed. With IN R as the reference of a frequency response, the hookup describes that wiring. The impedance jig's terminators are stated in the same way everywhere. | 28 January | A yes to the words of one hookup sentence |
| 0.82.0 | Reports, CSV files and archives without the analyzer's serial number unless it is asked for. Safer writing of exports. Corrections to the help. | 30 January | Nothing |
| 0.83.0 | The DAC review, first part: the 24 measurement points and the 16 robustness points that are still open (145 points were listed on 25 November; 62 are open, the others are closed). [backlog.md](backlog.md), item 8, lists each one. | 1 February | A decision on two points of the rate check, where the cure makes the check pass more easily |
| 0.84.0 | The DAC review, second part: the 4 privacy points, the 13 interface points and the 5 points on tests that are still open, and eleven small items tabled with them ([backlog.md](backlog.md), item 8). With them, six small changes adopted on the advisers' agreement ([backlog.md](backlog.md), "Open questions"). | 5 February | Nothing |
| 0.85.0 | DSD: the check for a repeating pattern in the error of the program's own modulators, reworked so that one strong tone cannot hide, with the stored profiles made again. A first rework was built for 0.78.0 and not released: it read two tones closer than one bin as one tone. How to tell them apart is put to the advisers first. | 9 February | Nothing |
| 0.86.0 | Feature: analyse a WAV file made elsewhere. | 12 February | Nothing |
| 0.87.0 | Feature: long synchronous averaging, with damaged blocks left out. | 15 February | Nothing |
| 0.88.0 | Feature: support for a notch filter ahead of the analyzer (a tuning aid, and the notch's measured response divided out). The analyzer released when the app is idle. | 19 February | A bench check before the analyzer is released when idle |
| 0.89.0 | Features: ideal-filter overlays (measured less ideal), and mains removal as a measurement choice. | 23 February | Nothing |
| 0.90.0 to 0.92.0 | Large feature: the live oscilloscope with an oscilloscope's functions: trigger modes (normal, single, glitch, pulse width, window, dropout, runt), hysteresis, persistence, a math channel, a reference trace and an amplitude histogram. | 9 March | A look at pictures of the design |
| 0.93.0 | Feature: generator extras (dither, duty cycle, export of the generator's signal). | 12 March | Nothing |
| 0.94.0 | Audit findings: the 12 jobs that were fixed in part (3 high, 7 medium, 2 low), and the 21 medium findings left of the third pass. | 16 March | The go-ahead to resume the audit fixes; answers to its 8 open questions |
| 0.95.0 to 0.97.0 | Audit findings: the 99 jobs never started (2 medium, 97 low), in three groups by area. 39 of them get a new plan first. | 25 March | Nothing |
| 0.98.0 | The live cards of Level & distortion in the default layout. What was left over from the Ledger layout. | 27 March | A look at pictures |
| 0.99.0 to 0.101.0 | The small items carried from earlier releases (about 400 lines in the backlog), sorted first, then in three releases: the window, the DAC measurements, reports and scripts. The six items "known and not cured" go with them. With the window's release, the names pass: about 160 names that two advisers reviewed on 30 December 2026 are renamed, and every fact that the app states in more than one place is stated in the same way ([backlog.md](backlog.md), "Open questions"). | 7 April | Decisions on the lines that are the owner's |
| 0.102.0 | Audit findings: the 55 low findings left of the third pass, and the candidates from other analyzers' manuals and from the standards that are still open. | 13 April | Nothing |
| 0.103.0 | A fresh audit of everything changed since November, the DAC code included, and its fixes. | Late April | Nothing |
| 0.104.0 | Large feature: potentiometer tracking. How well the two halves of a stereo volume control follow each other as it is turned, with a tolerance and a verdict. | Early May | Nothing |
| 0.105.0 to 0.107.0 | Large feature: dockable panels. Settings panels that pin beside the graph or move to a window of their own. | Early June | A look at pictures of the design |
| 0.108.0 | Each analyzer input judged by its own Probe / preamp gain. | Mid June | Nothing |
| 0.109.0 | Large feature: cross-correlation averaging for a DAC itself. | July | The characterisation figure it waits for |
| 1.0.0 | The DAC feature declared acceptable. | After bench trials | When ready |

## Beside the releases

| What | When | Needs from the owner |
|---|---|---|
| The nine items that need the bench ([backlog.md](backlog.md), "Needs the bench"): the program playing to a real DAC itself, a crosstalk run on a real DAC, "File was not heard" timed, image attenuation and overload again, DSD runs, filter comparisons, the analyzer's own crosstalk in loopback, balanced (XLR) runs, and CMRR by the IEC method with output resistance and the impedance jig's values. | As bench time allows | Bench time, with a statement of the hookup each time |
| The open questions ([backlog.md](backlog.md), "Open questions"). Each has an assumption taken, so none of them stops the work. | When convenient | Answers |
| The DAC design specification brought up to date. It is not in this repository. | End of January | Nothing |
| QA401 support, by outside contribution. | The contributor's timing | A review and an approval for each pull request |
| The branch `cont`: merged in part, archived or deleted. | Before 1.0.0 | A decision |

## Not planned

Three ideas were considered and left out: generator pre-distortion (cancelling the playback chain's own harmonics),
blocks' overlap as a setting of its own, and FFT sizes beyond 1,048,576 points.

## Where the estimates are weakest

- **The live oscilloscope and the dockable panels** have no design yet. Each has three releases and several weeks.
- **The carried small items** have not been read against today's code. A good share may already be cured, which would
  shorten those rows. The DAC review points were read on 30 December 2026: 62 of the 145 are still open. They are
  planned as two releases of four days each, which is tight for 62 points; if the first part runs over, the dates
  after it move with it.
- **DSD512 and DSD1024** need eight new modulator profiles, and their stored tables take long runs: a DSD1024
  stream holds sixteen times the bits of a DSD64 one. The code was read for it on 31 December. The way the quiet
  modulator's loop is designed loses its precision at the new rates and needs another way of solving first, and
  whether that loop then runs stably at DSD1024 needs a trial. The tables take one to two days of machine time if
  nothing has to be redone. The date holds only if they start in the first days.
- **Native DSD sent by the app** was scoped on 31 December: a sender of a few hundred lines and changes in about
  25 files, with no long computing. A network endpoint cannot report the DAC's volume, mute or sole use, and the
  program refuses a network transport today. What it may do instead is the owner's decision, together with the
  words of the hookup confirmation. Those answers and the bench trial set the date more than the code does.
  While they are waited for, the release after it may go out first.
- **The DSD pattern check** was reworked once and not released, because it read two tones closer than one bin as
  one tone and could then give the wrong verdict. How to tell them apart is not solved, so its four days are a
  guess.
- **The audit findings** were written against November's code. Each is run again on today's code before it is
  fixed or closed, and the scripts that drive the fixes must first be moved to the present way of running tests.
- **The installer** is released, as a disk image on the Releases page. Its app has been started with its window on
  one Mac, in demo mode, and checked through its API. Nobody has yet looked at that window or chosen Uninstall
  Timbrescope from its menu, and it has to be tried on a Mac that has never had Timbrescope and on an older macOS.
  Signing and notarizing it is left for later.
- **Anything that needs the bench** moves with bench time, not with this timeline.

## Released since this plan began

The plan began at 0.74.0.

| Version | Released | What it brought |
|---|---|---|
| 0.75.0 | 29 December 2026 | The start page, the dialogs and the Guide in the common layout and wording. DSDIFF chunk size, and readings near the analyzer's own noise. |
| 0.76.0 | 30 December 2026 | Loop gain: margins read on the right branch, a Loop inversion setting, and what a sweep cannot show said on the result. The relock tone and the path tone checked against what is connected. |
| 0.77.0 | 30 December 2026 | An installer: a disk image with Timbrescope as an app of its own, for Apple silicon and macOS 13.3 or later, not signed or notarized. A notice at opening when a newer release is on GitHub, with a link to it. An Uninstall command in the installed app. |
| 0.78.0 | 31 December 2026 | DSD: every reading made with a test signal over the Scarlet Book's peak modulation limit says so, with the largest value found. The timing check of a DSD recording is no longer misled by the stream's noise above the audio band. What "<" means on a DSD harmonic that is not judged. The rework of the pattern check is not in it and has a release of its own. |
