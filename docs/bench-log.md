# Bench log

The passes made on a real QA403: what was run, what it showed, what it found. This is a record, newest first, kept
by hand. All passes are on one unit, on loopbacks (cables only, each output
to its own input) and, on 13 November 2026, a phono stage, so the analyzer's figures are that unit's own.

The summaries are in `captures/`, by date, except those of 22 November 2026, which are kept outside the repository. Four
folders of 13 and 14 November in `captures/` have a summary there and no entry here
([captures/README.md](../captures/README.md)). The scripts are in `scripts/`; how each asks for the hookup's confirmation
is in [testing.md](testing.md#checks-on-a-real-analyzer).

What a loopback cannot show is listed in the README under "Checked on the simulated analyzer only".

## 22 November 2026: four loopback sessions for measuring DACs

Before any DAC was on the bench: what the analyzer itself can vouch for, so that the DAC measurements could be
designed round it. One unit in unbalanced loopback, nothing above 0 dBV at the inputs, driven by scripts outside the
app; their summaries are kept outside the repository. The figures are that unit's: the app measures its own unit's
when the analyzer is characterised, and never takes these as given.

- **Loopback characterisation, and 384 kHz capture.** Noise by input range, 20 Hz to 20 kHz unweighted: −116.0 /
  −116.3 dBV on 0 dBV, −112.1 / −112.9 on +6, −107.5 / −108.3 on +12, −102.0 / −102.8 on +18, then from +24 dBV,
  where the attenuator comes in with a noise of its own, about −82 dBV on +24 and +30, rising to −80 and −77 dBV on
  +36 and +42; white, and the same at 48, 96, 192 and 384 kHz. So for a DAC of 2 V at full scale read on the 0 dBV
  range the analyzer's noise equals the DAC's at a dynamic range of 122 dB, and the three-times rule verifies up to about 112.5 dB (for 4 V, 128 and 118.5 dB). The first harmonic
  figures, the skirt round a 20 kHz tone, and the loopback response at 192 kHz capture: −0.011 dB at 10 kHz, −0.041
  at 20 kHz, −0.16 at 40 kHz, −0.62 at 80 kHz. Capture at 384 kHz works: noise as at the other rates in the audio
  band, −111 dBV from 20 to 86 kHz and −110 dBV from 86 to 173 kHz, no line more than 5 dB over the floor above 20 kHz,
  the top octave no mirror of the one below, no lost blocks in 22 s. Its response above 86 kHz, its level calibration
  and its rejection above 192 kHz were not measured: that needs an outside source.
- **First follow-up.** The energy beside a tone (about −110 dBc within 120 Hz, read without a window) is a slow wander
  of the gain, about 7 parts in a million over half a second, plus a part in phase that comes and goes; whether it is
  the input's or the generator's is not known. A Hann window and a guard of ±12 Hz confine it, and THD+N then repeats
  to 0.02 dB over half a minute and 0.1 dB over minutes. And the grid of tone levels against ranges for the harmonics.
- **Second follow-up, and the rate by arrival times.** Every rate setting is nominal: timed by the arrival of each
  block, with the line fitted to the earliest arrivals (a block can be late, never early), every setting read 8.6 to
  9.2 parts in a million from the computer's clock; a plain fit through all the arrivals fails, and timing a whole
  call reads up to 1 % low. After a change of rate the timing between the generator and the input moves in steps of
  20.35 ns (one period of 49.152 MHz) at lengthening intervals: a reading with a guard is right from 46.5 s at 48 kHz,
  30 s at 96 kHz and 19 s at 192 kHz. Much of the loopback third harmonic near the generator's full scale is the generator's own.
  The input has a low-level term of its own, and a second harmonic that rises as the frequency falls (−128 dBc at
  200 Hz, −108 at 20 Hz, on the 0 dBV range at −2 dBV).
- **Third follow-up.** The steps after a rate change repeat exactly for a given rate, which points at the generator's
  converter: if so, a DAC measurement needn't wait at all, and a real DAC will decide. The low-level term is on the
  0 dBV range too, about −138 dBV in all whatever the tone's level from −20 to −38 dBV. The low-frequency second
  harmonic is each input's own, and not a gain that follows the signal: in the modulation distortion test of AES17-2020
  (41 Hz with 7993 Hz) the sidebands 41 Hz either side of the high tone, the ones the standard counts, read −123 to
  −131 dBc, the loopback baseline for that test.
- Not settled by any of them: how the +12 and +18 dBV ranges behave with 2 to 5 V on an input (nothing above 1 V was
  read), and anything about a real DAC. Those are the first work once one is on the bench.

## 13 November 2026: the 60 Hz line through the phono stage

The bench of the night before, the generator's leads on the stage's inputs, nothing playing
(`captures/2026-11-13_phono_hum_earth`). Nothing on it is earthed: the computer and the stage's supply have two-pin
plugs, and the analyzer is isolated from the computer.

- Nothing earthed: 60 Hz at −60.2 / −60.6 dBV at the stage's output, the channels alike.
- An earth wire on one of the analyzer's shells: −48.2 / −50.9 dBV, and 180 Hz up from −80 to −52 / −57 dBV.
- The earth wire on the stage's ground post instead: −54.5 / −47.9 dBV.
- So the line follows where current can flow in the grounds and is least with everything floating: it is not made
  in the analyzer's output stage alone, as the log below had it. The leakage of unearthed supplies returning through
  the signal grounds fits what was read; which supply leads is not known, nor why a wire between the stage and the
  analyzer changed nothing the night before, nor what the −122 dBV line of a cable-only loopback is.

## 12 November 2026, late: a phono stage

A moving-magnet phono stage, unbalanced: the analyzer's OUT L+ and OUT R+ to its inputs, its outputs to IN L+ and
IN R+, the IN− sockets terminated; 47 kΩ and 47 pF, the low-frequency filter off (`captures/2026-11-12_phono_hw`).

- Before anything for phono was built: a flat log sweep at −70 dBV with the RIAA curve subtracted by a script read
  the gain at 1 kHz as 44.38 dB in both channels and the stage within −0.10 / +0.17 dB (left) and −0.11 / +0.19 dB
  (right) of the curve from 20 Hz to 20 kHz.
- It found a fault: a level set at the stage's output was refused. The probe's first tone, 50 µV in, came out 23 dB
  above a 60 Hz line, and the probe, judging the whole band, called it mostly noise. The probe now judges from just
  under its tone upward; the same request then set 0.5 V to within 0.004 dB, the gain read as 44.354 / 44.355 dB.
- With the generator shaped by the inverse RIAA curve and the response read against the RIAA curve (both built that
  evening): within −0.07 / +0.19 dB (left) and −0.09 / +0.21 dB (right), the two ways agreeing within 0.03 dB.
- The recipe Phono stage, moving magnet, without its first step (noise with the inputs shorted: nobody fitted the
  plugs): at 5 mV, THD −106.8 / −110.9 dB and THD+N −63.3 / −63.5 dB, 98 % of that hum; distortion across the band
  no worse than −63.0 dB THD+N; 1 % THD at 11.6 V out, 70.8 mV in, 23 dB over the nominal 5 mV; crosstalk −89.5 /
  −88.1 dB at 1 kHz. Every graded step passed.
- The hum: a line at 60 Hz, −65 dBV at the output and alike in both channels, with the generator connected and
  silent. That points at the leads and the grounds, not the stage. Not chased that evening.
- Later that evening, the first step by hand, with 50 Ω terminators on the stage's inputs: noise −88.3 / −88.2 dBV
  unweighted and −92.1 / −92.2 dBV A-weighted (about 0.15 µV referred to the input; 90 dB under the output for
  5 mV), the hum 5 % and 1 % of it. So the 60 Hz line was coming in with the generator. Other leads: the same
  −65.0 dBV. A wire from the stage's ground post to the analyzer's shell: −64.8 dBV, no change, so not current in the
  shields. Then OUT L+ straight to IN L+ with the stage left in the right channel: a 60 Hz line at −122 dBV in the
  loopback beside −65 dBV through the stage, whose gain at 60 Hz is 60.5 dB. The analyzer's output, taken one leg
  alone, carries about half a microvolt of mains hum (`docs/protocol.md`); balanced loopbacks cancel it. Moved from
  the computer's port to a powered hub, it read the same (−122.1 dBV, and −64.9 dBV through the stage).
- That move was the first real unplugging the app has met: it logged the analyzer lost, looked for it, and was
  connected again by itself 14 seconds later, the hookup's confirmation withdrawn as it should be.
- Last that night, a built-in recipe from start to finish: Phono stage, solid-state, moving coil, at 0.5 mV, the
  stage's gain switches moved since the runs above. Its two stops were answered in the window by the person at the
  bench (the terminators fitted, then the generator's leads back), and the six steps took five minutes with them.
  Noise with the inputs on 50 Ω: −90.0 / −90.2 dBV A-weighted. Gain 49.24 / 49.25 dB; within −0.09 / +0.19 dB (left)
  and −0.10 / +0.21 dB (right) of the curve. THD −93 dB in the left channel, under the noise in the right; THD+N
  −42.6 / −42.8 dB, 99 % of it the generator's 60 Hz line again (half a microvolt beside half a millivolt, where
  the stage has 16 dB more gain than at 1 kHz). 1 % THD at 11.6 V out, 40 mV in, 38 dB over the nominal level.
  Crosstalk −80.4 / −79.5 dB at 1 kHz, rising to −65.6 / −59.0 dB at 20 Hz. All five graded steps passed.
- That run found a fault in the harmonics read from the response sweep: "Worst THD from the sweep −18.3 dB at
  30 Hz". It was the 60 Hz line, sitting where 30 Hz's second harmonic is looked for (and −23 dB at 20 Hz, its
  third). Three things were wrong and are fixed. The noise a harmonic is held against was taken from a shorter
  stretch than the harmonic's own window, so a steady line, and plain noise at the bottom of the band, read higher
  in the window than in the noise. The harmonics were read against the response after the RIAA curve had been taken
  out of it, not against what the stage put out. And a harmonic made while the shaped sweep played at one level was
  deconvolved by the level an octave or more higher. The same recording now reads no harmonic it can vouch for
  (the stepped tones put the stage's THD 12 dB under the sweep's floor at that level), with the floor at 30 Hz
  showing the line. The sweep played again on the stage with the fix in read the same: gain and RIAA accuracy
  as before to 0.005 dB, no THD claimed, the floor 46 dB higher at 30 Hz than at 1 kHz.
- Two readings were worded badly and are mended: crosstalk's summary said "at 0.0205 kHz" for 20.5 Hz, and the
  gain's note "at 999.8 Hz" for a 1 kHz tone moved onto its bin.
- The recipe once more, in a new project, for its pages to be read by the person at the bench. That project was
  left at its default wiring, balanced, with the stage on one leg of each output: it got half the level, so the gain
  read 6.02 dB low (43.22 dB), the hum stood 6 dB nearer the tone and THD+N missed its limit, and the overload
  search ran out of generator. Those figures are a wrong setup's and are not kept. What the reading of the pages
  found is: a crosstalk tile saying "under" with "−86 dB" far to its right; "THD from the sweep" breaking "under −74"
  over two lines with its note cut off; "Step response" showing "— µs" and "over 25.5 %" (a phono stage's own step
  never settles); notes cut off with an ellipsis on several tiles and down the side bar. Fixed across the window, not
  only where seen: a tile's figure is a number or a dash, "<" and the floor where a reading is below the noise with
  the reason beside it; text wraps and is never cut; a response read against the RIAA curve has its step read
  against it too; and the window's self-test now fails on any of these, on every page at a tile's narrowest.
- Not run: the valve phono recipes (there was no valve stage to run them on; they differ from these in their
  limits and a warm-up line), and a moving-coil level taken through an attenuator.

## 12 November 2026, evening

Balanced stereo loopback, cables untouched since the pass before.

- `captures/2026-11-12_evening_bench_pass_hw` (`scripts/bench_pass.py`, every section): everything that runs on a
  loopback, again, on the day's code, at 48, 96 and 192 kHz. No expectation unmet. New in it: each stepped
  measurement run with its points read over HTTP meanwhile (the stepped frequency sweep: 31 points for 31 steps, the
  gain as it was drawn within 0.0005 dB of the finished reading; the level sweep, the stepped response, crosstalk
  tone by tone, intermodulation against level, the Maximum output search and readings over time likewise); a log
  sweep has no points; the settings of the ticked measurements are refused and `POST /sequence` wants its list; a
  wrong sample rate is refused with the analyzer still held. (Its line "session is gone from the settings" means
  `session.loadList`; the script says so now.)
- `captures/2026-11-12_evening_app_api_hw` (`scripts/app_api_check.py --rates`): THD+N −107.4 / −107.3 dB at 1 kHz
  and 0 dBV, three runs within 0.3 dB; the analyzer's own noise −112.2 / −112.2 dBV; flat within ±0.015 dB (log
  sweep) and ±0.014 dB (stepped) from 20 Hz to 20 kHz; THD+N −107.6 / −107.5 dB at 96 kHz and −107.5 / −107.1 dB
  at 192 kHz.
- `captures/2026-11-12_evening_window_hw`: the window as a display for the API, this time with tones
  (`scripts/window_follows_api.py --hw --tones`, the real window kept off screen): 84 steps followed, none unmet.
  A run started over HTTP brought its page up; a sweep drew itself point by point; a list of measurements and a
  recipe took the window through their pages; live mode read live and followed a level change; runs, limits, curves
  and the project followed; and every look a script can ask for (a cursor and pins with their readings, a marker, a
  channel hidden, tiles, a panel folded, dates, the graph's height, a table sorted, the ranges typed under Axes) was
  done and read back. With it, the window's own self-test on the QA403 with the outputs off: 23 steps passed.
- Not run this evening, for want of anything but cables: see "Checked on the simulated analyzer only" in the README.

## 12 November 2026, early

Balanced stereo loopback.

- `captures/2026-11-12_bench_pass_hw` (the section "added" of `scripts/bench_pass.py`): the spectrum on a linear
  axis with the same readings as on the log one; undo, redo and defaults over the API; the app's mark on a saved
  picture; a report with two runs side by side; input impedance refused where there is no device.
- `captures/2026-11-12_window_follows_api`: the window as a display for the API, on the QA403 for what only listens
  (a noise run and live listening started over HTTP, the outputs off throughout): the window went to the page, read
  live, and showed −112.1 / −112.2 dBV.
- The menu bar's greying and marks were watched in the real window on a demo project, the items read back from the
  menu itself; nobody clicked them.

## 11 November 2026

Balanced stereo loopback (`captures/2026-11-11_*`).

- Everything that runs on a loopback ran on the QA403, at 48, 96 and 192 kHz, with every run's record, CSV, views,
  recording and a report fetched; and a project's raised ceiling was taken to +17.4 dBV (the +18 dBV output range).
- It found, and the fixes are in: distortion read from a short response sweep at the bottom of the band (the sweep's
  own ringing); the multitone and noise power ratio read before the inputs' coupling had settled; swept crosstalk
  reading an input still settling from the sweep before; a readings-over-time run exporting a 196-byte "recording".
  `scripts/bench_pass.py` repeats the pass and re-checks each of those.
- Built that day and checked where a loopback can show it (`_recipes_baseline_hw`, `_hum_hiss_hw`,
  `_shape_recovery_hw`, `_out_of_band_hw`): recipes and the baseline, hum and hiss, runs side by side, limits and a
  limit curve, readings by hand, polarity, peaks and the transfer curve, the recovery reading on a burst that isn't
  overloaded, what lies above the audio band at 96 and 192 kHz.

## 10 November 2026

Balanced stereo loopback (`captures/2026-11-10_app_api_hw` and the others of that date).

- The app end to end through its API: THD+N −107.5 / −107.4 dB at 1 kHz and 0 dBV, level within 0.011 dB, flatness
  −0.004 / +0.015 dB from 20 Hz to 20 kHz, the analyzer's own noise −112.1 / −112.3 dBV.
- The driver's checks: levels set at the output, square and triangle waves, intermodulation, crosstalk, the impulse
  response views, the analysis settings applied again to stored recordings, peaks and noise, live mode's overlap and
  its glitch catcher, the link check at each rate, settling after range and rate changes, the stepped sweeps.

## 9 November 2026

Unbalanced, then balanced stereo loopback (`captures/2026-11-09_*`).

- The driver against QuantAsylum's own application on the same analyzer and cables: level within 0.011 dB, THD+N
  within 0.1 dB, the noise floors the same. The third harmonic reads about 3 dB lower through this path than through
  the application; the arithmetic agrees on the application's own samples, so the difference is in the signal, and
  its cause is not known.
- Coming down into the 0 dBV input range from an attenuated one produced a burst on both inputs about a second
  later; going by way of +6 dBV avoids it, and the driver now does.
