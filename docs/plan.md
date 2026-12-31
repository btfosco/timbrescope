# Plan and timeline

Last updated: 30 December 2026, at version 0.76.0.

This page says what is planned, in which order, and roughly when. [backlog.md](backlog.md) holds the detail of
every open item; this page holds the order and the dates. The maintainer brings it up to date with every commit to
`main`: a released row moves to "Released since this plan began", and the dates after it move with it.

The dates are estimates, not promises. They assume the present pace of about one release a day, and they are
deliberately generous for the large features. Version numbers are provisional: a release takes the next number
when it goes out, so a number here can change.

## The releases, in order

| Version | What it brings | Estimate | Needs from the owner |
|---|---|---|---|
| 0.77.0 | An installer: a disk image with Timbrescope as an app of its own, with Python and everything else it needs inside, so that Homebrew and a checkout are no longer needed. Apple silicon. Not signed or notarized for now: the README gives the steps to open it. With it: a notice at opening when a newer release is on GitHub, with a link to it (the app downloads and installs nothing), and an Uninstall command that moves the app and what it saved for itself to the Trash. | 6 January | Nothing |
| 0.78.0 | DSD: a stream over its peak limit says so on the result. The DSD cross-check reworked, with the stored profiles made again. | 8 January | Nothing |
| 0.79.0 | The DAC check and the hookup confirmation keyed on the device that is named. Later runs show the path words of the last check. | 10 January | Nothing |
| 0.80.0 | Reports, CSV files and archives without the analyzer's serial number unless it is asked for. Safer writing of exports. Corrections to the help. | 12 January | Nothing |
| 0.81.0 | The 62 points of the DAC review that are still open (145 were listed on 25 November; the others are closed), and eleven small items tabled with them. [backlog.md](backlog.md), item 8, lists each one. With them, six small changes adopted on the advisers' agreement ([backlog.md](backlog.md), "Open questions"). | 16 January | A decision on two points of the rate check, where the cure makes the check pass more easily |
| 0.82.0 | Feature: analyse a WAV file made elsewhere. | 19 January | Nothing |
| 0.83.0 | Feature: long synchronous averaging, with damaged blocks left out. | 22 January | Nothing |
| 0.84.0 | Feature: support for a notch filter ahead of the analyzer (a tuning aid, and the notch's measured response divided out). The analyzer released when the app is idle. | 26 January | A bench check before the analyzer is released when idle |
| 0.85.0 | Features: ideal-filter overlays (measured less ideal), and mains removal as a measurement choice. | 30 January | Nothing |
| 0.86.0 to 0.88.0 | Large feature: the live oscilloscope with an oscilloscope's functions: trigger modes (normal, single, glitch, pulse width, window, dropout, runt), hysteresis, persistence, a math channel, a reference trace and an amplitude histogram. | 13 February | A look at pictures of the design |
| 0.89.0 | Feature: generator extras (dither, duty cycle, export of the generator's signal). | 16 February | Nothing |
| 0.90.0 | Audit findings: the 12 jobs that were fixed in part (3 high, 7 medium, 2 low), and the 21 medium findings left of the third pass. | 20 February | The go-ahead to resume the audit fixes; answers to its 8 open questions |
| 0.91.0 to 0.93.0 | Audit findings: the 99 jobs never started (2 medium, 97 low), in three groups by area. 39 of them get a new plan first. | 1 March | Nothing |
| 0.94.0 | The live cards of Level & distortion in the default layout. What was left over from the Ledger layout. | 3 March | A look at pictures |
| 0.95.0 to 0.97.0 | The small items carried from earlier releases (about 400 lines in the backlog), sorted first, then in three releases: the window, the DAC measurements, reports and scripts. The six items "known and not cured" go with them. With the window's release, the names pass: about 160 names that two advisers reviewed on 30 December 2026 are renamed ([backlog.md](backlog.md), "Open questions"). | 14 March | Decisions on the lines that are the owner's |
| 0.98.0 | Audit findings: the 55 low findings left of the third pass, and the candidates from other analyzers' manuals and from the standards that are still open. | 20 March | Nothing |
| 0.99.0 | A fresh audit of everything changed since November, the DAC code included, and its fixes. | Early April | Nothing |
| 0.100.0 | Large feature: potentiometer tracking. How well the two halves of a stereo volume control follow each other as it is turned, with a tolerance and a verdict. | Mid April | Nothing |
| 0.101.0 to 0.103.0 | Large feature: dockable panels. Settings panels that pin beside the graph or move to a window of their own. | Mid May | A look at pictures of the design |
| 0.104.0 | Each analyzer input judged by its own Probe / preamp gain. | End of May | Nothing |
| 0.105.0 | Large feature: cross-correlation averaging for a DAC itself. | June | The characterisation figure it waits for |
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
- **The carried small items** have not been read against today's code. A good share may already be cured, which
  would shorten those rows. The DAC review points were read on 30 December 2026: 62 of the 145 are still open.
- **The audit findings** were written against November's code. Each is run again on today's code before it is
  fixed or closed, and the scripts that drive the fixes must first be moved to the present way of running tests.
- **The installer**: a disk image is built for macOS 13.3 and later, and its app starts and measures in demo mode
  without its window. A read of its Uninstall command found faults that are being cured before it is released. It
  has not been opened on a screen yet, and it has to be tried on a Mac that has never had Timbrescope and on an older
  macOS. Signing and notarizing it is left for later.
- **Anything that needs the bench** moves with bench time, not with this timeline.

## Released since this plan began

The plan began at 0.74.0.

| Version | Released | What it brought |
|---|---|---|
| 0.75.0 | 29 December 2026 | The start page, the dialogs and the Guide in the common layout and wording. DSDIFF chunk size, and readings near the analyzer's own noise. |
| 0.76.0 | 30 December 2026 | Loop gain: margins read on the right branch, a Loop inversion setting, and what a sweep cannot show said on the result. The relock tone and the path tone checked against what is connected. |
