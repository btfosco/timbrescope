# Backlog checklist

Where the work stands: what is released, what is open, in the agreed order. One line an item; the detail is in
issue #5 (the plan and a comment for every release) and issue #6 (the questions and their answers). This file is
updated with every release: an item is ticked in the commit that releases it.

Last updated: 1 January 2027, at version 0.79.0.

This is the maintainer's working list and a record: the maintainer edits it at each release. Contributors do not tick
items. To see what is open, search for `[ ]`; read the rest only for the history of an item. To propose work, open a
GitHub issue ([CONTRIBUTING.md](../CONTRIBUTING.md)).

## Next, in this order (decided 4 December)

1. **All the presentation fixes first**: item 4 below, steps 6 to 10 and what is carried with them. Steps 6
   to 9 are released (0.11.0 to 0.16.0): every measurement page is in the shared form; the rework asked for on
   8 December (the chip beside the title replaced by the settings column) is released too (0.17.0), and so is
   step 10, the words guard (0.17.1). What is carried (the "Left from" lists below) goes each kind in a build
   of its own: saved runs and overlays that read recordings (0.18.0), drawing points (0.19.0) and the
   layout at 1280 wide (0.19.1), the report and the CSV (0.20.0) are released, and of what the owner decided
   on 11 December (under item 4 below) the window's three changes (0.21.0), and the first part of the program's
   terminology brought to the industry's (decided 12 December: `docs/terminology.md`; 0.23.0: settings, pages
   and states; 0.24.0: results, checks, graphs and views; 0.25.0: the settings, choices and panels the first
   audit missed, as the owner named them on 13 December; 0.26.0: the twelve results and four names of
   13 December); the analysis and limits changes of 11 December (0.27.0); the screen-reader pass (0.28.0); the
   prose and guard pass (0.29.0); the program playing to the DAC itself (0.30.0; its first bench trial is the
   owner's, "Left from 0.30.0"); what was carried about limits, a converter run's plan before Run and the edges
   of saving settings (0.31.0); the spectrogram in colour, with the Waterfall (CSD) and Burst decay views taken
   out (0.32.0); what served acoustics only taken out (0.33.0); 384 kHz capture behind the analyzer's own
   check of it (0.34.0); the Analyzer characterisation card made plain (0.35.0, asked on 16 December);
   cross-correlation averaging on Noise & hum (0.36.0); the characterisation at every sample rate in one run
   (0.37.0); "saved" in place of "kept", and the characterisation card said for a newcomer (0.38.0); the
   Mac-to-DAC path said for a first-time reader, with test conditions in the DAC's hookup check (0.39.0); the
   frame and the parts every page shares said for a first-time reader, the input limit one statement (0.40.0);
   the inputs' protection exact with a gain before them, and no trip of the line unsaid (0.41.0); the idle
   input checked before a level is raised (0.42.0); the wording and names the owner decided (0.43.0); five
   agreed changes of behaviour (0.44.0); a quiet first reading on the pages that play with no probe (0.45.0);
   the parts the pages share, for a first-time reader (0.46.0); the Analyzer page, for a first-time reader (0.47.0);
   the analogue measurement pages, for a first-time reader, with the names decided (0.48.0);
   three-tone intermodulation and a typed number of multitone tones, for analogue devices (0.49.0);
   three-tone intermodulation for a DAC project (0.50.0);
   the characterisation for DAC measurements with balanced inputs, and a DAC run that works out the peak on the
   inputs before a signal plays (0.51.0);
   the Test sequences page while a sequence runs, one rule for grading a reading against its limit, and the small
   faults carried from 0.48.0 to 0.51.0 (0.52.0);
   Characterise… times the wait that Measured uses after a change of sample rate (0.53.0);
   the analyzer's own place, a top bar that says where you are, and a Characterise… sheet that asks how loud it
   may play (0.54.0, the first half of item 6).
2. **Then the input-settling time on the test-file route** (the Mac to the DAC, files played by this computer), so
   that the cure of 0.10.0 reaches a real analyzer. **Released in 0.22.0**, on the simulated analyzer only: its
   first bench run is the owner's. With it, the parts too weak to time themselves (Noise modulation's low levels
   and the like) end with a closing timing tone and give figures.
3. **Then, asked about on 9 December: the program plays to the DAC itself, with sole use of it** (the Mac to the
   DAC), in place of the Mac's own player and the step in Audio MIDI Setup. The owner: "ensuring that the Mac
   doesn't resample something behind our back is hugely valuable"; "Taking exclusive control is highly desirable,
   as long as it doesn't leave the Mac in an unknown state where the user then needs to debug why normal audio
   output for anything else isn't working". What it needs: the device chosen in the program (the Mac's own sound
   output left alone); its rate and integer format set and read back before every file; sole use while a run
   plays; everything put back however the run ends (the restore record, the guard process and the check at the
   next start are built and tested on simulated devices; the part that talks to the Mac's audio is not built);
   the Mac's default output among what is put back. Its first trial is at the bench with a real DAC, on the
   owner's hookup statement. Settled with him on 9 December: samples are handed to the Mac as 32-bit floating
   point, which carries 24-bit samples exactly while the volume is at unity, the rate matches and nothing else
   plays to the device, so the integer mode some drivers offer is left out unless the bench trial shows the path
   is not exact; the rate is set for each file under sole use and read back, the lead-in covering the DAC's
   relock ("automatic sample rate switching you can definitely do in hog mode"); and while it is built the Mac's
   audio system may be called, playing only silence or short quiet signals and putting back everything changed
   ("I think the builders can contact Mac's audio system. Just don't play anything objectionable through it").
   **Released in 0.30.0**, tried on a stand-in for the Mac's audio layer, on the simulated analyzer and, with
   digital silence only, on one HDMI output: the device chosen in
   the program, sole use, rate and integer format set and read back before every file, samples as 32-bit float,
   everything put back however a run ends; the Mac's default output is read and never changed (the window says when
   it is the device chosen). Its first trial with a real DAC is the owner's: "Left from 0.30.0" below.
4. **Then, asked for on 15 December, one build at a time, in this order:**
   - [x] **The spectrogram in colour** ("let's add a colorful spectrogram feature"): a colour bar with its dB
         figures beside every spectrogram; a choice of colour scale, a rainbow by default and today's violet to
         yellow kept; a range that can be set, wide enough for a sweep's harmonics; time across or frequency
         across; a Spectrogram view of a Frequency response run made with Log sweep (an earlier run kept no
         recording for it and says so). The defaults are taken until the owner says otherwise (issue #6).
         (0.32.0, with the Waterfall (CSD) and Burst decay views of Frequency response taken out: "It doesn't
         belong. This isn't an acoustics tool.")
   - [x] **What serves acoustics only is taken out** ("We're focused on electronics measurements. Not acoustics.
         So we shouldn't have extraneous things like these (and any others) in the tool."): a loudspeaker
         driver's parameters (Thiele-Small) on the Impedance page; the Impulse gate of Frequency response; help
         examples that name a measurement microphone, a room or a house curve. Kept, as agreed: the Impedance
         page, Output impedance's Loudspeaker load model with "Into a loudspeaker" and Damping factor, the
         headphone-amplifier sequences, Wow & flutter, the weighting curves, Smoothing, and Impulse, Step and
         Harmonics of Frequency response. (0.33.0; a kept run says "gated … when measured" or its mass on the
         cone wherever it is shown; help sentences that still take a loudspeaker or a room as their example are
         listed on issue #6 for the owner.)
   - [x] **384 kHz capture, behind a characterisation of its own** ("gray it out if either: (a) char fails on it;
         (b) no char has ever been run"): offered only where the analyzer does not play, and only for an analyzer
         whose characterisation at 384 kHz passed in both its parts: with nothing playing (the noise of each range
         against 192 kHz, stray lines, lost blocks, the true rate) and with a DAC attached that this computer
         plays to (a tone read at 192 and at 384 kHz, for the level to agree). The analyzer never plays at
         384 kHz. Built on the simulated analyzer: the owner's bench run makes it available. Its results say what
         was not measured (the response from 86 to 173 kHz, rejection above 192 kHz). (0.34.0: the "384 kHz
         check" on the Analyzer page; its limits are starting values, listed on issue #6 for the owner.)
   - [x] **Cross-correlation averaging** (the two inputs fed the same signal, to lower the noise the analyzer's
         inputs do not share, not its distortion): on Noise & hum, with the analyzer's own inputs reading
         (0.36.0).
   - [x] **The characterisation at every possible sample rate in one run** (the owner, 16 December: "Have char
         run at all possible rates is the way to go. … Of course these char results should be transparent and
         obvious to the user."): each rate's result shown; nothing at one rate is judged against another rate's
         record ("Don't mix 192 and 384. Way too confusing for users."). (0.37.0: 48, 96 and 192 kHz in one run,
         with the 384 kHz check's part with nothing playing; the card a line per rate.)
   - [x] **"Saved" instead of "kept", everywhere** (the owner, 16 December: "Saved instead of kept. Period.").
         (0.38.0: every word a person reads; the names programs read are listed, not renamed.)
   - [x] **A first-time reader's pass over the whole window** (the owner, 16 December, of the characterisation
         card: "you're still struggling mightily with creating intuitive messages and controls in the app"):
         each screen read from its picture alone by someone who has never seen the program; what that reader
         cannot say the meaning of is reworded or rearranged. Placed here by the session, the owner's to move.
         (0.39.0: the Mac-to-DAC path, read three times. 0.40.0: the frame, the hookup and signal path, and
         the parts every measurement page shares. 0.46.0: live mode, run history, saved loads, limits, report,
         generator panels and test sequences. 0.47.0: the Analyzer page. 0.48.0: the analogue pages' own words.
         What these passes left is listed under "Left from" each version.)
   - [ ] **Cross-correlation for a DAC's measurements** (converter projects, whose analysis is a path of its own),
         and **for Level & distortion** (its figures need definitions of their own): not yet placed in the order.
   - [x] **Three-tone intermodulation**, and **a number of multitone tones set freely** beside Tones per octave,
         which stays as it is. (0.49.0: both built for an analogue device. 0.50.0: Three-tone built for a DAC
         project; a DAC has no typed number of multitone tones unless the owner asks for one.)
   - [x] **Then the characterisation for DAC measurements with balanced inputs** (item 9 of the plan of record;
         built in 0.51.0 on the simulated analyzer: its first run on a real analyzer is the owner's).
         The owner, 16 December, shown the next five items: "Put balanced DAC char between 4 and 5", that is
         after the three above and before the Test sequence table's Status and Enable columns (item 5 of the
         plan of record). He has balanced XLR-to-BNC cables since that day.

The owner's word to work down this list in order, at a measured pace, was given on 5 December. On 9 December he
confirmed the order ("Chip rework (0.17.0), then step 10 and the carried items, then settle time, then exclusive
control") and that a release does not wait for his answer to its pictures: they are sent with it, and questions
and feedback are queued in issue #6.

## Released

- [x] 0.2.0 Versioning: the version and build shown in the window, the API and the reports
- [x] 0.3.0 Test-file route: the program plays the DAC test signals itself; "file was not heard" cured
- [x] 0.4.0 Must-fix flow: Continue is never an answer; the characterisation has a button, a sheet and an end
- [x] 0.5.0 Presentation rework, part A: the hookup drawing fits; stops at the bench as numbered steps
- [x] 0.6.0 One margin against the analyzer's own figures (9.5 dB) on the analogue side
- [x] 0.7.0 Presentation rework, part B: one graph and card builder for analogue and DAC; one tone a graph
- [x] 0.8.0 The same 9.5 dB margin on the DAC side; a range beside a verified harmonic
- [x] 0.9.0 Level & distortion made readable: flags, notices, cards, a checks line that opens into tables
- [x] 0.9.1 Level & distortion in a user's words: every check named, with a hover line and an (i)
- [x] 0.9.2 The whole window in a user's words: wording, explanations and tidiness on every page
- [x] 0.10.0 A DAC reading waits for the analyzer's input to settle (the false "slips" on low tones): on the
      audio-device route only, so not yet on a real analyzer (see "Known and not cured")
- [x] 0.11.0 Frequency, level and crosstalk sweeps in the form of Level & distortion; a DAC's crosstalk directions
      named rightly (the graph's legend had them swapped); a saved run opens at once on these pages
- [x] 0.11.1 A setting changed for the next run keeps its own look (a changed menu was filled with the Run
      button's blue under dark words)
- [x] 0.12.0 Noise & hum, Intermodulation and Readings over time in the same form, which completes step 6; a saved
      run of these pages opens at once; the sweep setting "Points" is "Steps"
- [x] 0.13.0 The four DAC-only pages (Noise modulation, Out of band, Low-level signals, J-test and jitter) in the
      same form, which is step 7; a saved run of them opens at once; what was measured with no figure is said apart
      from what was not measured
- [x] 0.14.0 The DAC check page ("DAC: device and path") in the same form, which is step 8: its verdict line and
      summary table first, a row a check with the word the run stored and its reason; a saved check opens at once
- [x] 0.15.0 Frequency response, Output & input impedance, Impedance and CMRR in the same form, the first half of
      step 9: their cards, checks with reasons, "Every reading" with a Detail on every row; a saved run of them
      opens as measured; on a DAC project each says why it is not read there and where it is
- [x] 0.16.0 Square & triangle, Maximum output, Switching transients, the Signal generator and Wow & flutter in the
      same form, the second half of step 9: every measurement page is now drawn from its run's presentation; on a
      DAC project three of them say why they are not read there, and two listen and say so
- [x] 0.17.0 What changed since this run is said in the settings column, not in a chip beside the title: a card
      with the count and Undo all, each changed setting's row marked with both values and its own Undo, a count
      on a folded panel's head, a row in the card for a setting set on another page
- [x] 0.17.1 The words guard, step 10: a test reads every page of the window in a browser, in every state a run
      can leave, on an analogue project and a DAC project by both sources, with the stops at the bench, the
      dialogs and what the graph draws, and fails on clause numbers, codes and keys, file names, figures and
      units that can't be read, and retired names; what it found is said in words, and the wording carried on
      this list is done
- [x] 0.18.0 The window never waits on a recording: a saved run analysed again, a tone's spectrum, another
      axis, a zoomed stretch and an overlay are read beside the window, which says what is being read and
      answers meanwhile; a newer change takes the place of an older one; a failure keeps the last good analysis
      and says why; never the run before under another run's name; an earlier DAC sweep is laid over a DAC
      sweep; a past run is drawn with the external gain it was measured through
- [x] 0.19.0 One way to write a figure: a level above nought always carries its "+"; the two channels of a
      reading are written to one place, never losing a digit; one rounding rule in the program and the window;
      limits, comparisons, the CSV and what a run stores read as before. Drawing points: the cursor reads every
      trace; coinciding traces are counted and said; the full-level crosstalk reading is drawn; crosstalk rows
      decided in one place; a note many rows share said once; a figure with no channel of its own in one cell;
      the strip names the run on show by its cards
- [x] 0.19.1 The window at 1280 wide: nothing runs past its box, overlaps or is cut off; the tables fit their
      column; the settings go under the results where the column cannot hold both (the Guide open); the top bar
      whole in the app's window; the graph higher on every page
- [x] 0.20.0 The report (PDF) and the CSV say what the window says: made from the run's presentation, in the
      window's words and figures; one record a row; aligned tables; a one-run report's first page is the
      window's first screen; the full record a section, off by default; every run's CSV gives its numbers and
      units in columns of their own, with plain signs; a report of two runs together ends
- [x] 0.21.0 "Graph first", a fourth arrangement, the graph ahead of the cards and whole in the first screen at
      1280 by 800; the line "Next run" a box at the head of the settings column, an item a row, naming the
      device; the cards' buttons never on the checks line
- [x] 0.22.0 Through test files played by this computer a reading waits for the analyzer's input to settle (2 s
      by default) after its tone starts and after the last change of range; a part too weak to time itself ends
      with a closing timing tone and gives a figure
- [x] 0.23.0 The settings, their choices, four pages and the states take the industry's names, each with its plain
      hint; one list of names that tests hold the window to; one Signal source row on the Stepped frequency
      sweep; the key `dac.readS` is `dac.acquisitionS`, the old one still accepted
- [x] 0.24.0 Results and their cards, the checks, the graphs and views take the industry's names; a check is named
      for the thing tested and one named for a fault says what it found beside its verdict; old names in limit
      rules and saved runs are read and shown as today's, nothing stored rewritten
- [x] 0.25.0 160 settings, choices, panels and column heads take the industry's names; the DAC's filter, mode and
      firmware are three fields; Computer earthing has four choices; what is typed of the DAC is words everywhere,
      never judged, differenced or counted; a renamed panel keeps its fold
- [x] 0.26.0 the twelve results and four names of 13 December: the maximum output level, Frequency response
      flatness with the frequency it was read against, Noise spectral density, Data logging's ten RMS level
      statistics, Not judged, Batch, Sequence editor; words a person typed are never read out as a level's name
- [x] 0.27.0 the analysis and limits changes of 11 December: an IMD run kept without its summation method worked
      out as it was made, saying the setting is inferred; the two-ranges check with nothing over the noise a quiet
      outcome; limits' defaults from the project's Test sequence, no limit moved by a change of sequence
- [x] 0.28.0 the screen-reader pass: the window usable with a screen reader and by the keyboard alone (headings,
      regions, names and states, announcements, dialogs, the keyboard's order following the page); checked in
      Chrome by its accessibility tree and real keys, VoiceOver in the app's own window still to be tried
- [x] 0.29.0 the prose and guard pass: the Guide, the (i) texts, the hints and the window's sentences by today's
      terms (result, acquisition, logged sample, measurement), no name changed; the names guard's holes closed; a
      converter sweep's record with the DAC's typed answers; the hint bubble in the theme's own colours
- [x] 0.30.0 the program plays to the DAC itself, with sole use of it: test files played by this computer to the
      device chosen, and the audio-device route on a real analyzer; what it set is put back however a run ends; its
      first trial with a real DAC is the owner's ("Left from 0.30.0")
- [x] 0.31.0 carried items: one limit edited at a time, never onto another; a limit on a sub-row; a step's limit
      of 0; a run's flags past the first six; what a converter run will play, said before Run by the program's
      own planner; a settings change that can't be saved is not made
- [x] 0.32.0 the spectrogram in colour: a colour bar, a colour map (Rainbow or Violet to yellow), a range and a
      top of scale that can be set, time across or frequency across, the bands its FFT size does not resolve left
      empty; a Spectrogram view of a Frequency response log sweep; the Waterfall (CSD) and Burst decay views
      taken out
- [x] 0.33.0 what served acoustics only taken out: a loudspeaker driver's parameters on the Impedance page (its
      cards, settings, rows, checks and the pairing of an added-mass run), the Impulse gate of Frequency response,
      and the Guide's microphone, room and house-curve examples; a kept run says what it was measured under
- [x] 0.34.0 the 384 kHz sample rate offered for the analyzer connected once its own 384 kHz check has passed in
      both parts (nothing playing; with a DAC) with the firmware it runs, greyed out with the reason otherwise;
      the analyzer never plays at 384 kHz; every figure at 48, 96 and 192 kHz is worked out as before
- [x] 0.35.0 the Analyzer characterisation card made plain: what is characterised and when, one item per row and
      for one sample rate; one choice of wiring, a line naming what would be replaced, one button; a baseline
      saved keeps the timed sample-rate settling wait; the Analyzer page's dates follow the date setting
- [x] 0.36.0 cross-correlation averaging, a choice of Averaging type on Noise & hum: an ordinary run of both
      inputs with three figures added from their cross-spectrum, each a measurement with its "±" or an upper
      bound; the splitter asked for at the run; a check that the signal agrees with it
- [x] 0.37.0 the analyzer's characterisation at every sample rate in one run: each part read at 48, 96 and
      192 kHz with each hookup asked once, saved per rate; the card a line per rate with the 384 kHz capture
      check's state; no setting changes while the run runs or waits
- [x] 0.38.0 "saved" wherever the program says it stores something; the program's own earlier sentences shown in
      today's words, typed words never; the characterisation card, its 384 kHz line and its two results dialogs
      said again after readings by people who had never seen the program
- [x] 0.39.0 the Mac-to-DAC path said again after three readings by people who had never seen the program; a
      part Test conditions in the DAC's hookup check (entered values with Change; optional, gating nothing); the
      warm-up time not entered until it is; the room temperature in °C or °F; "not entered" for every field left
      empty; a direction for a limited result only where the reading carries a bound
- [x] 0.40.0 the frame and the parts every page shares, after sixteen readings by people who had never seen the
      program: the analyzer's input limit one statement everywhere; the ceiling said as the analyzer's outputs'
      peak with its dBV; the status bar's two ranges named; "Hookup confirmed" one name; a missing prerequisite
      said before Run; Stop and Cancel promise no outcome
- [x] 0.41.0 the inputs' protection with a Probe / preamp gain entered is the exact figure at the analyzer's
      inputs; Square & triangle response's one rule, its overshoot allowance 30 % of the step and none for a
      triangle; the window's input-peak figure the application's; no trip of the input line unsaid
- [x] 0.42.0 the input of a channel that does not play is checked against the input limit before a louder level
      is played; checks added, nothing relaxed; a run cut short is saved without a verdict
- [x] 0.43.0 the wording and names the owner decided: the hookup check's tick sentences, "Continuous", "Template"
      and "Preset", "Both", two result names, the word-length finding, the help's examples
- [x] 0.44.0 five agreed changes of behaviour: 384 kHz as a choice in the sample-rate bar; Characterise… starts at
      the project's wiring; a run shows its saved verdict, with a regrade on request; the two DAC sequences ask
      for the warm-up time; a DAC page's own empty cards before its first run
- [x] 0.45.0 a quiet first reading before Signal generator, Data logging's tone, Wow & flutter's own tone and the
      Impedance page play: the run is refused where either input would get more than 40 V peak at the full level
- [x] 0.46.0 the parts the measurement pages share reworded for a first-time reader (Continuous mode, run history,
      load fields, Limits, the report dialog, the generator and input panels, Test sequences): words only
- [x] 0.47.0 the Analyzer page reworded for a first-time reader (connection, sample rate, the characterisation card
      and its sheet, the 384 kHz check, the results dialogs): words only
- [x] 0.48.0 the sixteen analogue measurement pages reworded for a first-time reader, and thirteen results and
      views given the names decided: words and names only
- [x] 0.49.0 three-tone intermodulation and a multitone with a typed number of tones, for analogue devices
- [x] 0.50.0 three-tone intermodulation for a DAC project
- [x] 0.51.0 the characterisation for DAC measurements with balanced inputs; a DAC run works out the peak on the
      inputs before a signal plays
- [x] 0.52.0 the Test sequences page while a sequence runs (status, ticks, Abort this step, a timed rest); one
      rule for grading a reading against its limit; small faults carried from 0.48.0 to 0.51.0
- [x] 0.53.0 Characterise… times the wait that Measured uses after a change of sample rate
- [x] 0.54.0 the analyzer's own place (the Projects page and the Analyzer page, the bar says which); the
      Characterise… sheet chooses no level and says what each covers; Close the project and characterise…, Reopen

## 1. The plan of record (issue #5), in order

- [x] **1. Versioning** (0.2.0)
- [x] **2. Test-file route** (0.3.0)
- [x] **3. Must-fix flow** (0.4.0). Small leftovers:
  - [ ] with "Keep playing" on, the sheet can open before the live tone has ended
  - [ ] a characterisation of the shorted inputs alone is not cancelled when the source changes to a DAC
  - [ ] the recipe creator has no tick box for "note required"
  - [ ] a "not judged" card does not link to the Analyzer page by itself
- [ ] **4. Presentation rework** (the design's ten build steps):
  - [x] 1 the hookup drawing (0.5.0)
  - [x] 2 prompts as numbered steps (0.5.0)
  - [x] 3 structured evidence where it is produced (0.7.0)
  - [x] 4 the presentation contract (0.7.0; version 2 since 0.9.0)
  - [x] 5 Level & distortion on the shared pieces (0.7.0), readable (0.9.0), in a user's words (0.9.1)
  - [x] 6 the other six shared pages take the same form:
    - [x] Frequency sweep, Level sweep, Crosstalk sweep (0.11.0)
    - [x] Noise & hum, Intermodulation, Readings over time (0.12.0)
  - [x] 7 the four DAC-only measurement pages: Noise modulation, Out of band, Low-level signals, J-test and jitter
        (0.13.0)
  - [x] 8 the DAC check page ("DAC: device and path"): verdict line and summary table first; its own run shown as
        measured; the same verdict words as Level & distortion; no internal part names (0.14.0)
  - [x] 9 the analogue-only pages: Frequency response, Output & input impedance, CMRR and Impedance (0.15.0);
        Square & triangle, Maximum output, Pop, Generator, Wow & flutter (0.16.0)
  - [x] 10 the words guard over every string the window receives (0.9.2 tests every page's text for two projects;
        not yet every prompt, legend and cursor readout)
  - Carried with these steps:
    - [x] a saved run opens as measured on every page, at once, and never blocks the window (done on the twelve
          pages in the shared form, the DAC check page in 0.14.0, four analogue-only pages in 0.15.0, the last five
          in 0.16.0; left: a spectrum zoomed or put on another axis reads the recording for its columns, analysing
          nothing again, and an overlay is fetched with its recording)
    - [ ] on a converter project, panels a converter run does not use are folded on every page, and their hints
          are not written for an analogue device (done on the seven pages in the shared form; in 0.15.0 the four
          analogue-only pages fold every panel there and say where their reading is made instead, in 0.16.0 three
          more; Switching transients and Wow & flutter are read there and keep their panels)
    - [x] notices on the sweep pages: one a cause, one line, the rest on demand (0.11.0)
    - [x] one name for the card chooser ("Cards…" on the pages in the shared form, "Tiles…" on the others)
    - [x] the sweep setting "Points" given a plain name: "Steps", as the pages call a sweep's rows (0.12.0)
    - [x] crosstalk: the standing against the analyzer's own loopback curve shown on the page; a bound keeps
          its bound in that comparison (0.11.0)
    - [x] crosstalk: one line of cabling advice in the Guide (the page's notice has it)
    - [x] Noise & hum: no standing where the weighting or detector has no matching baseline figure (0.12.0)
    - [x] "Best THD+N" not quoted at a frequency whose harmonics lie outside the band (0.11.0)
    - [x] the report (PDF) and the CSV: the window's wording, one record a row, aligned tables, shorter (0.20.0)
    - [x] at 1280 wide: the step tables and the dropout evidence without sideways scrolling (0.19.1)
    - [x] at 1280 wide: the graph within the first screen: with "Graph first" (0.21.0) every page that has a
          graph to draw shows it whole; with the settings on the right seven pages hold 300 points of it
    - [x] reason codes for the checks that only other pages show (DAC check page, DSD) (0.14.0)
    - [ ] decided by the owner on 11 December (issue #6), after the report and the CSV; the window first:
      - [x] "Graph first": a fourth arrangement beside settings on the right, on the left and above, the graph
            ahead of the cards and the checks (0.21.0)
      - [x] the line "Next run: …" moves from under the title into the settings column, and names the device
            (never "its unbalanced outputs") (0.21.0)
      - [x] the cards' buttons never on the checks line (0.21.0); they still stand beside the last row of cards
            where it has room, 1240 to 1439 wide: say if they should have a row of their own always
      - [ ] noted with these, not yet asked for: a flag under the title that a notice repeats ("90 readings not
            judged") said once
      - [x] an Intermodulation run with no record of "An order's products add as" is analysed again as
            "Powers", as it was made, and says the setting is inferred (0.27.0)
      - [x] the comparison of harmonics on two input ranges where nothing stood over the noise: listed, with no
            notice and no "with caveats" in Run history (0.27.0)
      - [x] limits stay off by default; their defaults follow the project's kind of device: its Test sequence;
            a change of Test sequence moves no limit (0.27.0)
    - [ ] decided by the owner on 12 December: the program's names are the industry's (`docs/terminology.md`):
          187 names change and 12 stay; a plain hint beside each; "Generator", "Analyzer input" and "DUT" say
          whose side a thing is on; results, acquisitions and samples; sequences and presets; the key
          `dac.readS` becomes `dac.acquisitionS`, every other key stays. Part 1 (settings and their choices,
          pages, sequences and presets, states, the key, the list and its tests) is released in 0.23.0; part 2
          is under "Left from 0.23.0"
    - [x] a screen-reader pass (0.28.0: in Chrome, by its accessibility tree and the keyboard; to be tried with a screen
          reader in the app's own window, "Left from 0.28.0")
  - Left from 0.11.0 (the three sweep pages):
    - [x] an earlier DAC sweep ticked to be laid over the graph is not drawn
    - [x] the full-level crosstalk reading has a card and no curve
    - [x] a DAC level sweep's graph caption counts more traces than it draws
    - [x] a dash stands for both "not scheduled" and "lost"; the check name "Tone wanders"; the 25 labels a
          reader of the screens marked as unclear
    - [x] crosstalk directions whose frequency lists differ slightly: a row each, and a gap in each curve
    - [x] a cause repeated on many rows is not grouped ("12 steps from −70 dBFS down")
    - [x] Run history says "with caveats" on an analogue run; an old analogue run does not say it was saved by
          an earlier version; the characterisation notice's "the next run's readings"
    - [x] small drawing points: the legend's seventh mark; the cursor's decimals; one figure shown for both
          channels where the stored values differ beyond the digits shown
    - [x] a margin "at least" over a bound of the analyzer's can read 0.1 dB lower than it need
    - [x] the window's list that replaces clause numbers in stored text: the words changed where the text is
          made instead (the list would drop a version number alone in brackets from 1.0.0 on); with step 10
    - [ ] a new DAC sweep's flags in Run history are one a cause, where earlier versions kept one a tone
    - [x] a setup that changes the response correction and the band together still analyses while the window
          waits
    - [ ] a test dropped in the fix rounds, to restore: the input-range help check (the report's header: 0.20.0)
    - [x] the window copies a sweep's incoming points on every update (cost, not a fault): measured in 0.19.0
          and left as it is
  - Left from 0.12.0 (Noise & hum, Intermodulation, Readings over time). The first six are as in 0.11.1:
    - [x] a run reopened with its spectrum zoomed asks for the spectrum again, which reads its recording
    - [x] while another run loads or fails to load, Limits and Other peaks still show the run before (the run
          line names the run being read since 0.13.0)
    - [x] a kept live view, and an older run with no load stored, are drawn with today's external gain or load
    - [x] a by-hand Readings over time run line gives a time that was not kept ("3 readings over 0:03")
    - [x] the Noise & hum graph's caption names today's mains setting, not the run's
    - [x] Run history's stored words can say "inconclusive: No dropouts" where the page's checks say "not checked"
    - [ ] with an external gain, the noise card alone is referred to the device's input: the hum cards, the grade
          and Run history's figure are at the analyzer's inputs (the page says which is which)
    - [x] Level & distortion: its cards do not follow the Display units, and an axis change reloads the recording
    - [x] a DAC's "other readings" table: a value the stream has once sits centred under L and R
    - [x] small drawing points (cured in 0.13.0): a long card name pushes its (i) to a line of its own; the standing word "between"
          says little alone; two cards word one standing differently ("limited by the analyzer's own noise",
          "limited by the analyzer"; 4.6 and 4.55 dB); the settings column's panels have different widths
    - [ ] not seen in a picture or a live session, only in tests: the noise card in dBu, live Noise & hum
    - [ ] a helper that names a limit's channels has no caller left in the program
  - Left from 0.13.0 (the four DAC-only pages):
    - [x] a settings change that touches the analysis analyses an open saved run again while the window waits (as
          in 0.12.0)
    - [ ] a DAC run stopped half way is not kept, so these pages never show a part of a run
    - [ ] before its first run a page in the shared form shows nothing (the old pages showed "not run" tiles)
    - [ ] a card name's last word carries no hover line of its own (the (i) stands beside the name)
    - [x] a table can show four significant figures where two channels are put to one decimal place
    - [ ] a record's note can say "The analyzer's own figure is not known here" on a run whose analyzer is
          characterised
    - [ ] on the simulated analyzer a dropout planted in a Low-level signals or J-test run is not seen by the
          stream check (not looked into)
    - [x] the self-test's step that reads every page's figures has no test of its own that it fails when a page
          with a run on show is skipped
    - [ ] not seen with a figure on the simulated analyzer: Noise modulation's low-level part, J-test's sidebands
          as jitter; the DSD pictures were made on the audio-device route
  - Asked for on 8 December 2026 (queued; every measurement page):
    - [x] the chip beside the title ("Next run: Measure" with Undo) goes: it is confusing, and the settings column
          takes its place (the owner, 8 December, after 0.16.0: "we need to get rid of the chip that is there
          now"). Released in 0.17.0; what was asked:
          - at the top of the settings column, only when something has changed since the run on show, one line:
            how many settings changed, and "Undo all"
          - on each changed setting's row a clear marker, the value the run on show had ("run on show: IEC's
            method") and an undo for that setting alone
          - on a folded section's head a count ("1 changed"), so a change is never hidden
          - a changed setting that has no row in the column (find out whether the list holds any: the analyzer's
            rate, the pad, the load) is named in the line at the top
          - the same wherever the settings are placed (the "Settings on the right" choice), on every measurement
            page
    - [x] the line "Next run: …" under the title is long and reads like a wiring diagram (0.21.0: a box in the
          settings column, an item a row)
    - [ ] limits: nothing at project setup says limits exist or asks what they should be, and the defaults are
          the same for every kind of device (analyzer-class: a valve amplifier fails them at once) (decided
          11 December: off by default still, defaults by kind of device, under item 4)
  - The release check made faster (12 December; tests and scripts only, no version): `scripts/check.py` runs the
    whole suite and the self-test as one command with one verdict, in about 30 minutes on 8 workers (41 before).
    The whole suite runs once per release, on the release commit. Left from it:
    - [ ] the window's footer wraps to a second line at 1280 px wide when the build label or the project's name
          is long (a changed tree on a branch with a long name), and takes 36 px from the first screen
    - not to be done (the owner, 13 December): the further savings of four to seven minutes that were listed
      (the wording test's pages built once per run, its longest test split, the stored-as-shown table shared)
    - [ ] `scripts/affected.py` chooses about half the suite for a single change, which on two workers takes
          longer than the whole check on eight: it is advice only until its rule is narrower
    - [ ] three "a run named at length" layout states take their figures from what ran before them in the
          module's one browser
  - Left from 0.79.0 (DSD512 and DSD1024 test signals and files); for later:
    - [ ] with 0.81.0: a DAC check that is recalculated with every part read counts as the newest check, also when its
          recording is older than a check that failed since. It should count as of its recording's time. This only adds
          a refusal
    - [ ] with 0.81.0: where a recalculation that does not count is the only DAC check in the project, measurements are
          refused, but the DAC page does not say "Not checked"
    - [ ] writing a set of test files through the API answers only when the whole set is written, many minutes at
          DSD1024. It gives no progress and has no Stop, and a recalculation through the API has none either
    - [ ] a run of DSD test files keeps two old names that limits, flags and pages find it by: the reading "DoP lock:
          the decoded tone's THD+N" and a check's text that starts with "Dop"; the API shows both
    - [ ] a run's notes still call the DSD modulators "quiet" and "high-level"; the window calls them Low noise and High
          level (for the pass over names)
    - [ ] a flag that an earlier version wrote into a project's list of runs keeps its old words
    - [ ] the DSD rate list cuts off the end of the DSD1024 line of the 48 kHz family while an audio device is chosen
    - [ ] a noise signal at DSD1024 would need 13 GB while it is made; no run plays one today
    - [ ] the PCM tone of a DSD512 run on the simulated DAC is at 1411.2 or 1536 kHz, which few real DACs take: to be
          settled before DSD is played to a real device
    - [ ] tests: after a test browser stops responding, the tests that follow in the same file all fail with "fetch
          failed"; they should get a new browser (tests/browser.py)
  - Left from 0.78.0 (DSD test signals over the peak modulation limit, the timing check of DSD recordings); for later:
    - [ ] on a DSD level or frequency sweep the timing check can still say "cannot tell" for single quiet
          recordings that are sound (two of the demo's: -50 dB SA-CD and 31.5 Hz). The clock fit that the blocks
          are held against is made from the record with its noise above the audio band, and bends by up to 25 ns
    - [ ] where the timing check cannot tell and another check confirms the recording, the result does not say
          which check cleared it
    - [ ] PCM recordings: a block's fit has no window, while the noise its scatter is predicted from is read with
          one, so strong noise far above the audio band can flag a sound recording
    - [ ] a clock fit borrowed from another recording enters the drift over the run twice
    - [ ] the timing check's second reading says "These blocks end where the record ends" where blocks that move
          by whole cycles end up to one cycle before it, and "each under one cycle of the tone" can be over by a
          fraction of a frame (with the DAC review's measurement points)
    - [ ] on PCM runs the notes of the clock readings name a recording badly after "part" ("from part the maximum
          input level"): the word order is older than this release
  - Left from 0.77.0 (the disk image, the notice of new releases, Uninstall Timbrescope); for later:
    - [ ] nobody has yet looked at the installed app's window, at its line about a newer release with its link,
          or at the Uninstall question, and nobody has chosen Uninstall Timbrescope from its menu
    - [ ] the installed app has not been tried on a Mac that never had Timbrescope, on macOS 13.3 to 26, with a
          QA403 or with an audio device
    - [ ] there is no image for Macs with an Intel processor, and the image is not signed or notarized
    - [ ] Uninstall with the settings does not see a Timbrescope from a checkout that runs on another port once
          a later one has taken over the file that names the running app
    - [ ] the other settings files (recent projects, templates, presets, baselines, parts) can still keep the app
          from opening when one holds bytes that are no text, as the preferences did
    - [ ] a file that is being downloaded from the API while Uninstall is chosen does not count as work in
          progress
    - [ ] a project that could not be saved as the app quits is not said in the log
    - [ ] the app without its window can end without its shutdown when a signal to stop comes before it has set
          its handlers (a test of this fails now and then under load)
    - [ ] `scripts/make_installer.py --out` replaces any Timbrescope.app in the folder that it is given
  - Left from 0.76.0 (loop gain margins; level checks before the relock and path tones); for later:
    - [ ] where a conditionally stable loop's maximum gain drop is not resolved, the frequency named can be that
          of the phase's first pass of ±180° and not of its return
    - [ ] a margin between −0.005 and 0 is saved as −0.0, so its sign cannot be shown
    - [ ] the Detail of the phase and gain margin cards gives "Comfortable: 45° or more" and "6 dB or more" for
          every loop, also beside a negative margin
    - [ ] the marker cards of a phase margin and of a gain margin break the frequency from its unit over two lines
    - [ ] an injection with its two inputs swapped is shown upside down and is not recognised
    - [ ] a conditionally stable loop has no result card for its maximum gain drop: above the graph it is named
          only in the line of what was not measured, beside a phase margin that reads comfortable
    - [ ] an input that carries a plain wire and no loop (its gain stays at 0 dB) is given a phase margin of 180°,
          at a frequency set by noise
    - [ ] an open marker card can cover its own marker and the marker next to it
    - [ ] a sweep narrower than a decade can leave the frequency axis with a single label
  - Left from 0.75.0 (the start page, the dialogs and the Guide; DAC results near the analyzer's own noise);
    for later:
    - [ ] continuous mode: when a calculation fails with no tone playing, the message at the top still says that
          continuous mode stopped, although it goes on
    - [ ] continuous mode: the message about a failed calculation stays after a later block succeeds, and it can
          show briefly while the last block plays out after an input went over its limit
    - [ ] that message repeats "analysis failed" from the error's own text
    - [ ] the sequence editor's header still gives a file name
    - [ ] on the start page, Create the project can be clicked while a characterisation waits for an answer
    - [ ] one keyboard test of the DC page failed once on a busy computer and passed four times; the script that
          walks the page can record an interrupted walk as finished
    - [ ] with ranges of different noise, the note beside the noise modulation readings gives only the highest of
          the ranges' own noise in a 100 Hz band
    - [ ] wording, for one later pass: a standing's sentences without a subject and a doubled bracket in the DAC
          checks; "with none of the three-times margin"; "unchanging noise" in the summaries; the Guide's line on
          a one-channel pass, to be read against 0.52.0; the words of warning in the Guide's older topics
  - Left from 0.74.0 (a choice of layout for the results, Stacked columns or Ledger); for later:
    - [ ] Level & distortion in continuous mode with Stacked columns still shows its own live cards: to draw them
          as a run's cards, with nothing of the live view lost (Distortion unit, Show all, the supplementary cards)
    - [ ] in Ledger, the live view of Level & distortion gives distortion in dB whatever Distortion unit says
    - [ ] with Cards open, a ninth card can be marked Shown, and Done drops it
    - [ ] a window command can show a card through the other of the two hidden lists
    - [ ] the cards a DAC page shows before a run ignore the hidden cards
    - [ ] the text of a live result is made while the controller's lock is held (measured: 5.2 ms a block at the
          median, 12.46 ms at the longest, where the shortest block is 341 ms)
    - [ ] the ledger has no table roles: a screen reader reads it as a list of named groups
    - [ ] between 620 and 760 px of results' area the ledger is in its narrow form although some pages would fit
    - [ ] at 1440 px wide a long name in the ledger's Result column takes two lines
    - [ ] where both channels are limited by the analyzer, an explanation can give the left figure only
    - [ ] at 1024 px wide with the Guide open, the text of the Checks line runs under its link "Show checks"
    - [ ] Noise & hum held after Stop follows today's settings when the window is opened again
    - [ ] in Ledger, a view of Level & distortion held after Stop keeps the settings it stopped with in its rows
          and Detail, while the graph follows the settings as they are now (external gain, units)
    - [ ] in Ledger, turning Limits off after stopping on a failure takes the verdict from the held rows while
          Checks still reports it
    - [ ] in Ledger, Detail and All results of a held view show the Band and Weighting menus, which write to the
          settings as they are now
    - [ ] a result card can write a small power that is not zero as "0.000 pW"
    - [ ] the comparison of the live cards with 0.73.0 is made from results before Stop and from markup, not from
          a held reply and the drawn window
    - [ ] `tests/test_sweep.py::test_level_sweep_stops_at_the_thdn_limit` fails on Linux; some tests that depend
          on timing fail there under load
    - [ ] the numbers of tests in `docs/testing.md` are those of 0.72.0
  - Left from 0.73.0 (result cards in stacks; the four DAC test pages); for later, or the owner's to decide:
    - [ ] the Test card and the setting in it have the same name
    - [ ] with the settings above the results, the Signal source card scrolls, so the DSD warning can be out of view
    - [ ] pages with no settings of their own still say "Takes all its settings from the DAC page", beside the new
          "Uses … from this page. All other settings come from the DAC page."
    - [ ] Generator level still says "No voltage until the DAC check has measured the gain" and "from the last
          check’s gain", where Low-level signals now names the levels that the check measured
    - [ ] with DSD, Out-of-band tests, Low-level signals and IMD still say "plays a set of its own here: it reads
          nothing from this page"
    - [ ] "This page has no DSD form" (the window, the refusal a script gets, `docs/api.md`): whether "DSD form" is
          a term a newcomer understands
    - [ ] in the sequence editor the explanation of DC offset takes two lines beside its label, and a folded card
          hides its warnings
    - [ ] on DAC: device and path, 1150 px wide with the Guide open, the DAC check's table "As run / Set now" runs
          past its box (as before this release)
    - [ ] while a change to a setting is being applied, other lines taken from the plan (sweep counts, Data
          logging) still show the earlier figures
    - [ ] at 1440 px wide with the settings at the right, four result cards stand two by two; at 1280 px they are
          in one row
    - [ ] the DC offset in the words a run says before it plays can differ from its result by one LSB; with a
          4-bit word and an offset between 0.6875 and 0.74, the editor's figure can differ from the lowered offset
    - [ ] from the bench's verification of 0.72.0 (issue #12): with a player that the person starts, the hookup
          was asked for again before every job of a series, also after a cancelled job: to look whether that is
          intended (the owner's to decide: nothing of the confirmation changes without his word)
    - [ ] from the bench's verification of 0.71.0 (issue #7): in a saved DAC check, two checks that could not
          have seen a slip are named in a period's doubts and have no row under Evidence: to look whether the
          window shows them
    - [ ] two tests of the limits of Impulse & step response need about 2.7 GB of memory for each worker
  - Left from 0.72.0 (impulse and step response of a DAC from a test file; issue #12); for later, or the bench's:
    - [ ] the bench's: the measurement has run on simulated players, DACs and analyzers only
    - [ ] the names Sweep direction, Up and Down are not yet decided (asked in issue #6)
    - [ ] in Above the floor, "+100 dB" stands beside "+99.3 dB"; a level can read "below the floor" beside "+1.80 dB"
          (the rule is 6 dB)
    - [ ] "Applies to several readings (1 notes)"; the refusal of a file too long says "1490 s" where the page says
          "25.2 min"; Sag with an echo says "not measured", its neighbours "measured, no figure"
    - [ ] inside the code the page's kind is "response" and one table of names has the key "irsweep"
    - [ ] seen once each in test runs and not again: a live record's test of the stream it ends with; the window
          "never came still" on 42 page states of the window's words
  - Left from 0.71.0 (a converting player's small difference between periods; issue #7); for later, or the bench's:
    - [ ] in a record's row, a doubt that ends in a full stop and is followed by another finding reads ".; "
    - [ ] not looked at: whether any record of the DAC check has a period shorter than two cycles of its lowest
          tone, where a slip of 100 ns at a flagged place is harder to rule out
    - [ ] a slip in the first or last 2 ms of a record can be missed; an abrupt step of the DC offset in the first
          or last cycle of the tone still fails as a splice
    - [ ] two opposite shifts less than about 30 ms apart can read inconclusive instead of failed
    - [ ] the hover of two reasons says "the smallest slip it could see" where the rows say "could show"
    - [ ] the bench's: why the DC offset is lower at the start of every record and settles over 0.2 to 0.3 s
    - [ ] from issue #11: the CSV export of a run whose recording was repeated says nothing of the repeat
  - Left from 0.70.0 (cards in two stacks on four pages); for later, or the owner's to decide:
    - [ ] Reset card pressed right after a setting is changed, before the app has answered, can still be refused,
          or its message can give a reason that no longer applies
    - [ ] with no audio device listed, Reset card of Signal source keeps the Playback device selection without
          naming it
    - [ ] the line "To reset, lower Stop frequency …" does not say when Start frequency must be lowered first; with
          both sweeps named and Sweep points a custom list, "hidden there" follows the Crosstalk sweep page
    - [ ] in the narrow settings column a figure and its unit can land on different lines ("23520" / "Hz")
    - [ ] from a read of the code, not reproduced: Undo after a reset of Signal source can fail in a project saved
          with 384 kHz capture and reopened with no analyzer connected
    - [ ] the owner's to decide: on DAC: device and path, a fully described DAC has many blue rows; on the Project
          page in one stack, Device under test comes after Other projects
    - [ ] a DAC check by File playback with an Acquisition length of 0.25 s fails "DAC runs at the rate sent" on
          the simulated DAC (0.3 s and 0.5 s pass; the same in 0.68.0)
  - Left from 0.69.0 (recordings with lost frames are repeated or reported; issue #11); for later, or the bench's:
    - [ ] nothing of it has been tried on a real analyzer: 10 and 19 transfers queued at 96 and 192 kHz, the same
          signal played twice in a row, the extra wait of up to 0.5 s after a stop and the refusal to go on until
          the analyzer is connected again
    - [ ] not found: a steady delay that begins in the part of a recording that is thrown away with every
          transfer sent in time; transfers that arrive late just before the end of a recording
    - [ ] not looked at: input transfers still in flight at a stop, the keep-alive on the path that sends
          transfers, and the buffers of a long recording
    - [ ] the results page prints the first sentence of the lost-frames notice twice (layout)
    - [ ] a test of the sweep pages (a result never undoes "show as measured" or a setting changed meanwhile)
          failed once on a busy computer and passed alone; the cause was not found
    - [ ] in the DAC check's All results the Stream continuity text names one recording just "n"
    - [ ] in the DAC check, the reason an out-of-band figure is not judged shows only after Detail is chosen
  - Left from 0.68.0 (DAC measurements corrected); for later, or the owner's to decide:
    - [ ] the test of a characterisation that meets another analyzer after a reconnection failed once in the whole
          check on a busy computer (a register written to the other unit before its serial was read) and passed
          six times alone: find out whether the program or the test can do that, because it guards a safety rule
    - [ ] not built, because the only cure makes a check pass more easily (the owner's to decide): stream
          continuity for a DSD record with no tone on the test-file route; lines of unequal level at multiples of
          8 kHz taken as one USB comb in the rate check
    - [ ] a loud tone behind an attenuator: the analyzer's distortion figure at the tone's level at the input is
          shown but not used to judge the reading
    - [ ] behind a preamplifier the analyzer's noise is taken at the inputs (the preamplifier's own is not known)
    - [ ] PCM full scale measured in the same run as the DSD tone is compared with no correction for the input
          range
    - [ ] the compression sweep has no 997 Hz step at L1 when L1 is at another level; a sweep that ends short of
          the band edge only says so
    - [ ] a USB line that is off its nominal frequency is still fitted at its nominal place; the block check and
          the pilot tone check remove USB lines only at exactly 1 kHz and 8 kHz
    - [ ] "device check" in older sentences and clause numbers in brackets in sentences older than this release
  - Left from 0.67.0 (a listening run that keeps up and says what it lost; issue #10); for later, or the bench's:
    - [ ] not verified on a real analyzer: the longer queue of transfers, the shorter one where it is refused, and
          what the unit does when its queue runs dry (the bench's acceptance check)
    - [ ] transfers that do not come back when a stream is closed are reported, and nothing recovers the
          connection until the analyzer is opened again
    - [ ] "Energy into" a load is too small for a transient with a gap in it, and is not marked as the duration is
    - [ ] continuous mode started again keeps the earlier session's count of dry queues, so the first interruption
          after it may not start the average again
    - [ ] the check is still named "Every block of the listening kept"
    - [ ] a hold-up longer than 0.8 s still loses frames (listed as an estimated loss)
  - Left from 0.66.0 (the pages put back after a sequence run; the settings locked during it); for later, or the
    owner's:
    - [ ] open for the owner (issue #6, question 15): a run made by a sequence shows its settings but can't apply
          them to the page
    - [ ] after a run that connected another load, the Project page names the load from before the run while the
          step's load is still on the device (the hookup confirmation is withdrawn, as before)
    - [ ] a sequence for a DAC leaves the analyzer connected again at the Analyzer page's rate, and the next DAC run
          switches it once more
    - [ ] a recalculation saved by 0.65.0 or earlier whose original run is gone still offers Undo
    - [ ] the line under a held field of the Project page still says "Held while the sequence runs: stop it to
          change it."
  - Left from 0.65.0 (fifteen more pages in the layout of Level & distortion); for later:
    - [ ] on the sweep pages a Reset is still offered where the default lies beyond the other end of the range
          (the app refuses it and gives the cause; Reset card resets both)
    - [ ] a Reset of FFT size can be refused while a very narrow Custom band is set
    - [ ] the numbers of tones under Sweep points, and in some (i) texts, are nominal, not those of the run
    - [ ] the (i) of IMD's Stop DUT output level is still to be compared with what the run does
    - [ ] in a DAC project, Signal source on Wow & flutter has a single choice
    - [ ] a few texts under the controls still take two or three lines
    - [ ] a test's stand-in for a run lacks the field that the recording's ticker reads (a warning in the log of
          `tests/test_saved_runs_reads.py`, no failure)
  - Left from 0.64.0 (the hookup confirmation per project; the sheet of a sequence); for later, or the owner's:
    - [ ] with the hookup already confirmed, the short sheet "Before it starts" has no description and does not
          notice a text that changes while it is shown
    - [ ] the sheet does not say whether the DAC has been checked (the run is still refused, naming the DAC page)
    - [ ] the sheet does not name the stops for a splitter, a series resistor or a common-mode connection, nor a
          step's own instruction
    - [ ] with a valid Custom level list, Next run and the hookup sheet of a single run name the uniform-step
          range, not the list
    - [ ] a confirmation given just before a run that is then refused stays confirmed (as before)
    - [ ] open for the owner (issue #6): the DAC's and the analyzer's tick sentences in a project whose sequence
          plays from the other source; a playback device's identifier in the hookup key
  - Left from 0.63.0 (a recording of the inputs in one piece; issue #9); for later, or the bench's:
    - [ ] finding a loss from the arrival times is not verified on a real analyzer (a steady tone at the bench)
    - [ ] continuous mode that only listens still does not check the inputs' limit
    - [ ] `startedAt` is late by the delays of the converter, USB and the computer, which are not measured
    - [x] the same account of lost frames for single acquisitions: sweeps and the DAC check's captures (issue #11)
  - Left from 0.62.0 (a player that converts the test files; issue #7); for later:
    - [ ] a file that the player never played, and that is left out of the run, leaves the DAC check usable
    - [ ] two DACs fed by hand in one project share one DAC check
    - [ ] an idle tone that comes and goes within a record can still fail continuity (the period check)
    - [ ] in a record with strong lines beside the tone a real disturbance no larger than they make reads
          "cannot tell"; so does a loss of less than a frame in a record's first or last block
    - [ ] in the demo, manual playback can miss the right-channel file; a gap with a time step is still headed
          "A slip in the stream" in a run's checks
  - Left from 0.61.0 (correlated input noise in the characterisation; issue #6, question 8, step A); for later, or
    the owner's:
    - [ ] waits for the owner: one characterisation on a real analyzer gives the first figures; they decide whether
          cross-correlation is built for DAC measurements (and with which allowance for noise in opposite polarity)
    - [ ] Noise & hum's cross-correlated figures are not corrected for the correlated noise, and their "<" is a true
          bound only if that noise is not in opposite polarity: to be said or allowed for once a figure is known
    - [ ] correlated noise within a few hertz of a line is excluded with the line (the card names the line)
    - [ ] a burst on both inputs for most of the recording can still read as measured
    - [ ] cross-correlation averaging itself: the covariance of overlapped blocks across bins, the scale at DC and
          at half the rate, and lines in its variance
    - [ ] a straight apostrophe in the note under "Distortion, clip points and range steps"
  - Left from 0.60.0 (the sequence editor and Level & distortion as the pattern); for later, or the owner's:
    - [ ] a step whose DAC format comes from another step shows the rows of one format only
    - [ ] with no project open, the editor draws every step as it would run in an analyzer project
    - [ ] taking a level away from a step puts in the app's default where no value can be worked out
    - [x] (0.64.0) the hookup sheet of a sequence describes only the steps that will run (issue #6, question 5)
    - [ ] the two stacks of a page can differ much in height
    - [x] (0.65.0) the Reset card of Stepped level sweep stores the level list that fits where the level is set
  - Left from 0.59.0 (a new project starts with the default settings); for later, or the owner's:
    - [x] (0.66.0) a noise limit applies only to the metric it was entered for, in a single run too
    - [x] (0.64.0) a hookup confirmation counts only for the project it was read in (issue #6, question 4: B)
    - [ ] the empty folder of a new project whose file could not be written stays, and blocks the same name
    - [ ] a DAC check that could not be made refuses that DAC's tests in every project until it is run again or
          the app is quit (the record is by DAC, not by project; clearing it would loosen a refusal)
    - [ ] an analyzer baseline saved before 20 November 2026 belongs to a project by its folder alone, so a new
          project in the same folder would take it
    - [ ] after a project is created from a template there is no step to undo
    - [ ] `--rate` at start and a rate chosen with `POST /connect` before a project is created do not reach it
    - [ ] the line that Continuous mode stopped still replaces the error of a failed connection (as before)
    - [ ] a held playback device that will not stop: a second stop is not tried on a real device; it is closed
  - Left from 0.58.0 (the shared code for the layout and the three kinds of text); for later, or the owner's:
    - [ ] an Undo of Signal source does not count as a newer change, so a refusal that answers an earlier choice
          can show again after it (as before 0.58.0)
    - [ ] while a field of the DAC's settings is being typed in, a playback device that was just detached can
          still be chosen; the run is then refused (as before)
    - [ ] removing the first saved load while the list of loads is open makes the list apply the entry that took
          its place (as before)
    - [ ] an Undo message can stay above a confirmation sheet opened right after it (as before)
    - [ ] with some copied projects the window records "graph: Cannot read properties of undefined" (seen in
          tests on 0.57.0 too; cause not traced)
    - [ ] seen in the pictures: Analyzer input and its chip wrap in a narrow card's head; long choices stack in
          three lines (Settling tolerance, Runs with); "(dBV), dBV" on two labels of Other settings
    - [ ] the path of a WAVE file on Signal generator is the field's own text; a few hover texts give a folder
    - [ ] Reveal in Finder fails for a file saved outside the app's three folders (as Show in Finder did)
    - [ ] two refusals that the sequence editor writes itself have no sign
    - [ ] the popover for IMD type gives SMPTE's low tone as 60 Hz also when it is set away from the mains
  - Left from 0.57.0 (a sequence step is the app's defaults and its own settings); for later, or the owner's:
    - [x] (0.66.0) a step's change to another page's settings is put back with the rest when the run ends
    - [ ] a page changed between a step's setup and its play still reaches the recording for the frequency, as
          before
    - [ ] the editor's preview of an IMD level played to a DAC leaves out the first tone's level, as before
    - [ ] the check before a run works out a digital sweep's stop at the rate before the analyzer changes it, as
          before
    - [ ] what saving an older sequence changes is compared only at the entry each level starts on
    - [ ] open for the owner (issue #6): DUT gain in a step; Quick check's level; a preset's limit
  - Left from 0.56.0 (the start page's steps; the projects window; Settings & sharing); for later, or the owner's:
    - [ ] the Import file dialog, this computer's own Trash and a screen reader on the four steps were tested with
          stand-ins only: to be tried on the screen
    - [ ] a .zip made by the Finder is refused if it holds a `__MACOSX` folder
    - [ ] a new run is still written through a `runs` folder that is a link
    - [ ] open for the owner (issue #6): the ellipsis on status lines such as "Measuring…"
  - Left from 0.55.0 (the choice of input range; what a new project starts with); for later, or the owner's:
    - [ ] on an analyzer whose inputs clip at a range's name or below it (none known), the highest DAC output
          shown for a level does not hold. A cure: when a clip point is found under the name plus 0.5 dB, one more
          harmonic at the clip point less 1 dB on that range and the next
    - [ ] the peak that chooses the range is the largest raw fraction with the largest full scale, not each channel
          converted first; with its noise, a tone within about 0.04 dB of a level's figure can go one range up
    - [ ] after a record that overloaded, the next capture of the same signal starts one range too high
    - [ ] a template applied to an open project is checked one setting after another, and a demo device in it
          can change the wiring there (a new project is cured; the import of settings follows in item 6a)
    - [x] (0.59.0, the owner's answer of 23 December) a new project copied each page's settings (its generator
          level, Level control and Generator EQ among them), the analyzer's idle setting, a pinned output range and the
          user weighting: it now starts with the default settings
  - Left from 0.54.0 (the analyzer's own place; Characterise… asks how loud it may play); for later, or the owner's:
    - [x] (0.55.0) a tone up to 0.3 dB above the place where a DAC run changes input range can be "not judged"
          on a unit whose clip point is measured more than 0.5 dB over the range's name (a 2 V DAC's −0.5 dBFS
          tone can fall there). The sheet says it. Cures: one more harmonic point at the clip point less 1 dB, or
          a DAC run's range chosen with the clip point taken no higher than the name plus 0.5 dB
    - [ ] open for the owner (issue #6): the sheet's second tick says "the level chosen on this sheet" also where
          no level is asked for; the quiet check stays the existing one at −8 dBV, not a probe at −20 dBV; Projects
          in the bar closes the project; Reopen does not survive quitting
    - [ ] a request already on its way when another window changes the project is answered for the project then
          open (a hookup confirmation, a Start of the characterisation): the window could send `projectChange`
          with each and the program refuse a stale one
    - [ ] a project's folder replaced by another project at the moment of a close or an open: the identity is
          checked before, not held through the save and the switch
    - [ ] a second close pressed while the first still waits for silence does not know the first one's stopping
          threads; the 15 s count from the stop, not from the request
    - [ ] opening another project, making one, Save a copy, Import and Delete stop what plays but do not confirm
          silence as a close now does
    - [ ] the report's sheet and the sheet that copies runs stay up over a project opened by another window
          (neither plays anything)
    - [ ] in demo mode a simulated DAC that plays through this computer stays attached after its project closes
          until the rate changes
    - [ ] "the project's ceiling" is still said in older words (Maximum output, the sequence editor, four help
          topics, `docs/api.md` on sequences); "relock" in the replies and log of the route that times the clock
    - [ ] the baseline alone plays up to 0 dBV with no check of the cabling (never above 0 dBV; the sheet claims
          no check there)
    - [ ] with a project open the characterisation card is long: at 1440 by 900 the button stands below the
          first screen; in a narrow column the card's older wiring choice was wider than the card
    - [ ] a refusal to open a project says "before you open another project" also for the project just closed;
          Projects' own On startup choice says "This screen"; the self-test's log still says "the welcome screen"
    - [ ] after a project is opened again each page shows its latest run, not the one that was on show
    - [ ] for the bench: the first characterisation at +10 dBV from the new sheet, and a 2 V DAC judged against it
  - Left from 0.53.0 (Characterise… times the wait that Measured uses); for later, or the owner's:
    - [ ] open for the owner (issue #6): when a rate has been timed more than once, Measured follows the longest
          figure (built), not the newest. A figure can then only grow; deleting the analyzer's record starts afresh
    - [ ] for the bench: the first timing on a real analyzer. Whether THD+N at −10 dBV scatters by less than
          0.5 dB between one-second readings (a unit that scatters more never passes, and the wait stays as it
          was); whether a return after 10 s at the other rate times the clock's whole settling, against a return
          after minutes elsewhere, at 48, 96 and 192 kHz
    - [ ] the option's older figure (when the sampling phase stops stepping) is still used by no run and shown
          nowhere in the window
    - [ ] a unit's measured minutes for the option are about four minutes short until it has run once on 0.53.0
    - [ ] other words of the window and `docs/api.md` still say "rate change" where the new sentences say "a
          change of sample rate"; the characterisation's own prompt for the option still says "a few minutes"
    - [ ] a job's clean-up and a reconnect put the page's live settings on the driver, as before; settings cannot
          change while a characterisation runs
    - [ ] in demo mode the clock's part still takes its 10 s of readings at each rate, though nothing is saved:
          the option is about half a minute longer in the demo, and the whole check about eight minutes longer
    - [ ] the window cannot see the script's timing of the clock (`GET /state` has no sign of it): the Analyzer
          card's Forget button stays on during it, and a press is refused with the cause
  - Left from 0.52.0 (the Test sequences page while a sequence runs; one grading rule; small faults); for later:
    - [ ] open for the owner (issue #6): a range that its limit cuts is not judged (built), where Three-tone
          failed it before; an old set of test files stops the run (built), where the first build withheld
          that signal's readings and went on
    - [ ] the hookup confirmation of a sequence counts every step: a step turned off or a rest still counts, so
          a sequence of a rest and a listening step asks for the confirmation. Stricter than needed, kept
    - [ ] a test file's header holds its number alone. A set's identity written into each file would let a run
          tell an old file from a new one by reading it, and would settle every "cannot tell" case (dither,
          word length, a level change under 3 dB, DSD, a tone far from the pilot). It changes the files' format
    - [ ] the old-files comparison is not corrected by a response that the run has measured: a tone outside
          50 Hz to 5 kHz is a "cannot tell"; choosing an old folder of test files by hand is not noticed
    - [ ] a step of a sequence file is known by its place, its measurement and its name: a step identity of its
          own in the file would let ticks follow a step through an edit. A copy of a built-in sequence made by an
          earlier version does not declare `usesPrevious`
    - [ ] readings saved only as printed are not judged where the limit lies within their rounding, but still
          hold no figure of their own: Readings over time's statistics, Switching transients, Wow & flutter,
          Impedance, CMRR, Maximum output's bandwidths, Noise & hum's extras, the Signal generator's burst rows,
          Frequency response's points and cutoffs, the probe rows of a level sweep, AM and FM components. Stepped
          sweeps grade each step's THD+N as stored, rounded to 0.001 dB
    - [ ] a limit curve that a run does not read in full still says FAIL with "not read in full" beside it, where
          the run is only not judged against part of the curve: curves keep their own rule
    - [ ] the checks line writes "limit FAIL" and "limit PASS" in lower case and "Limit not judged" with a
          capital (the two older forms are in many stored files)
    - [ ] every page but the Signal generator still shows two progress bars while it runs
    - [ ] Output & input impedance and Impedance keep two settings for the analyzer's input impedance, and
          200 kΩ can be chosen with unbalanced inputs; the Signal path page names both where they differ
    - [ ] the Playback mode help names the choices Automatic and Manual, the API "This computer" and "I play
          them"
    - [ ] a cabling prompt that returns asks again for the whole cabling of its step, even where one cable is off
    - [ ] the report's series words ("done, 1 of 2 ran") keep their counts; the welcome screen's list of a
          sequence's steps has no ticks; the left list's Waiting and Running tags still pulse fast
    - [ ] a job that is measuring learns that the analyzer is lost only at its next call to it, as before
    - [ ] the demo's Solid-state power amplifier sequence on an 8 Ω device project: six steps of eleven cannot
          run above the demo's 0 dBV ceiling, so the demo shows more "Couldn't run" than a bench would
    - [ ] the cabling check's overload sentence names no input: the record holds one overload flag for both
    - [ ] a single DAC run (not a sequence) still passes over a stream's stop error at its end; a sequence reads
          every output back and ends if one is not silent
    - [ ] before a run, the table says nothing beside a step that uses the result of a step that a switch of the
          sequence turns off; the run's own table says "It uses …, which is turned off."
    - [ ] the first runs on a real analyzer of Abort this step, a timed rest, the old-files stop and the
          unbalanced cabling check are the owner's: everything was built on the simulated analyzer and DAC
  - Left from 0.51.0 (balanced characterisation; the peak worked out before a DAC signal plays); for later builds:
    - [ ] open for the owner (issue #6): whether the refusal before a signal plays acts past 40.46 V peak, the
          point where the run stops a record (built), or past 40.00 V
    - [ ] open for the owner (issue #6): a test file's signal starts abruptly, and through the DAC's filter its
          first peak is up to 1 dB over its steady peak. Built: the prediction is exact to the steady signal and
          the stop after a record catches the rest. The other choices: charge 1 dB for a file's start, or give
          test files a short fade-in (which changes every file written)
    - [ ] the prediction charges a signal's true peak, which a DAC that clips peaks between samples never
          reaches: such a DAC can be refused a few signals it would have played under the limit. It matters only
          for a DAC whose full scale is near 40 V peak
    - [x] (0.52.0: done)
          the unbalanced procedure does not check its cabling before it saves a record, as the balanced one now
          does
    - [x] (0.52.0: done) in demo mode an attenuator entered for the project acts on the simulated outputs during a
          characterisation, so its simulated record is lower by that much
    - [ ] the wait after a change of rate is taken from the unbalanced baseline only; the card's 384 kHz line
          stands under Unbalanced inputs though the check does not depend on the wiring
    - [ ] the first run of the balanced characterisation on a real analyzer, and of the refusal with a real
          DAC, are the owner's: everything was built on the simulated analyzer and DAC
  - Left from 0.50.0 (three-tone intermodulation for a DAC project); for later builds:
    - [ ] open for the owner (issue #6): which set of tones is the default for a DAC. Built: 9, 10.05 and 20 kHz,
          as on the analogue page; the other choice, 8.6, 9.725 and 19.313 kHz, is clear of 50 and 60 Hz mains
          multiples and below 0.45 of a 44.1 kHz rate
    - [x] (0.51.0: built; the run refuses before the signal plays, and the stop after a record stays) a DAC run
          did not work out, before a signal plays, the peak the DAC will put on the analyzer's inputs:
          the run is stopped after the first record past the limit, the test-file route takes the highest input
          range where no range holds the predicted peak instead of refusing, and with "I play them" the player
          plays on until the person stops it. Found in this build, present before it, not changed. Proposed: a
          check before each signal plays, from the maximum output the DAC check measured
    - [x] (0.52.0: a run that finds an old set stops; dither or word length alone cannot be told)
          test files played by hand after a DAC setting was changed (Generator level, dither, word length) are
          read as the new setting's: a run names the pairs at the new level though the old files played.
          Three-tone alone finds this and says so. Proposed: the run says that the files were written with other
          settings, for every signal
    - [x] (0.52.0: done)
          a DAC reading other than Three-tone's totals is graded by a limit as printed, after rounding: −100.6 dB
          printed as −101 dB passes a limit of −101 dB
    - [x] (0.52.0: done)
          the view Spectrum of a DAC project's Intermodulation page draws three stems on a narrow scale, not a
          spectrum; Three-tone spectrum shows what such a view should be for the other signals
    - [x] (0.52.0: done)
          a limit set on both channels passes on one channel's figure where the other channel shows a dash or a
          bound it cannot judge: so for every reading of every page, analogue and DAC, found in this build and not
          changed
  - Left from 0.49.0 (three-tone intermodulation, a typed number of multitone tones); for later builds:
    - [x] **the same two things for a DAC project** (0.50.0): Three-tone built as one more fixed signal of the
          Intermodulation set, three equal tones with a combined peak of −1 dBFS, with two sets of tones to choose
          from. A DAC has no typed number of multitone tones and the AES17 multitone stays: the assumption put to
          the owner in issue #6, who has not asked for one
    - [x] (0.52.0: done)
          the two-tone types (SMPTE, DIN, CCIF, Custom) keep three small faults that Three-tone does not have: a
          product under the noise is printed below the noise, not below the level at which it would be seen; a
          total shown as a range is graded by its lower end; a bound is graded after rounding. A level sweep's
          Worst IMD and Best IMD rows, which Three-tone shares, grade a range by its lower end too
    - [ ] the multitone's input protection, to be examined with tests at unequal Probe / preamp gains: the
          crosstalk passes record with one output silent and no hold of their own
    - [ ] Multitone crosstalk and SNR: its noise bins include bins where even-order distortion can fall
    - [x] (0.52.0: done) Three-tone has no step of its own in the window's self-test
  - Left from 0.48.0 (the analogue pages, for a first-time reader); behaviour, layout, or the owner's word:
    - [x] (0.52.0: done)
          Level & distortion: the chosen cards and the THD+N menus give way to the result's cards after a run
    - [x] (0.52.0: done) Stepped sweeps: Spacing stays live with an ISO list, which is log-spaced already
    - [x] (0.52.0: done) Output & input impedance: Analyzer input impedance does not follow the Signal path page
    - [x] (0.52.0: done)
          CMRR: while it waits for the rewiring the badge says "Measuring", and the progress counts the tone
          being played, one ahead of the points drawn
    - [x] (0.52.0: done) Data logging: Recalculate is offered on a run that saves readings and no recording
    - [x] (0.52.0: done)
          Signal generator: two progress bars start at different moments, and three durations are shown (the
          play time, the estimate with the quiet first reading, the summary's clock)
    - [ ] presentation words shared by every page: "measured" on a figure under the resolution, between tones or
          at a search stopped at the limit; "< at most this" with "beyond the sweep" on the cut-off cards
    - [ ] names for the owner: Data logging's cards ("RMS level, first to last", "Balance R−L, largest",
          "Frequency, the mean", "wandered"); "How loud it may play" was not renamed Generator level limit (the
          same sheet names the project's Generator level limit: two things would share a name); the Quick
          check's steps keep their names (a typed step name cannot be told from a built-in one)
    - [ ] Wow & flutter: a run with no tone stores the summary "No test tone found"
    - [ ] layout: All results cuts its second row of cards; Gain at 1 kHz's table clips its last row; Frequency
          response shows four pairs of end frequencies with no label for each pair's role; in Monochrome the
          right channel's dashes and THD's dashes look alike
    - [ ] proposed, not changed (cabling words change only on the owner's word): CMRR's common-mode prompt. (The
          Impedance jig's IN− wiring, stated in two ways, was decided on 31 December 2026: section 2)
  - Left from 0.47.0 (the Analyzer page, for a first-time reader); behaviour, or the owner's word:
    - [x] (0.53.0: Characterise…'s option times the clock too, and Measured uses it)
          Sample-rate settling time, Measured: only a script can time the figure it uses, and the times that
          Characterise…'s settling option saves are read by no run; the window should time what Measured uses
          (20 December 2026: the two do not time the same thing. The script's figure waits for a tone's THD+N to
          hold steady after a change of rate; Characterise…'s waits for the block timing to stop stepping. Which
          of them Measured should use is the owner's to say)
    - [ ] no view of the baseline's own figures for analogue measurements
    - [ ] the characterisation's ending has no "Run part 2" button, and its sentence, which the log stores, still
          says "the waits after a rate change" and "read worse"
    - [ ] two sentences of the characterisation's hookup were proposed for plainer words and not changed (the
          gate changes only on the owner's word): its lead, and the shorting prompt's two lines
    - [ ] "The generator's own limit" lists points at +11.5, +17.5 and +16 dBV: which range and margin leave them
          out was not traced
  - Left from 0.46.0 (the parts the pages share, for a first-time reader); the first four need a change of behaviour:
    - [ ] an overlay stays when its run becomes the run shown (it now says "now shown")
    - [ ] the report's "Against the limits" stays ticked when Limits is off
    - [ ] the report's group of graphs for runs with several tones shows for runs with one tone too
    - [ ] the sequence editor's "Runs with" starts at its own default, not the project's hookup
    - [x] names for the last wording build: the help says "ceiling" in about a dozen places for the setting named
          Generator level limit; graph notes, reports and CSV say "external gain" for the setting named DUT gain
          (0.48.0: both done). The Quick check's steps are still named unlike their pages: see "Left from 0.48.0"
    - [ ] layout seen in the pictures: one ✕ mark both deletes a run and removes an overlay; run cards' lines are
          cut where status marks push the buttons to a second row; Add a step sits under the steps list
  - Left from 0.45.0 (a quiet first reading on the pages that play with no probe):
    - [ ] a start takes about 1.1 s longer for a steady tone, and the whole loop's length for other signals: a
          square, triangle or sawtooth wave could be read for a few of its own periods (about 3.7 s now at the
          largest sizes), and a WAVE file adds its own length
    - [ ] tones at harmonically related frequencies are charged as if their peaks met. Tried on 20 December 2026
          (branch `exactpeaks`, not released): a figure from the tones' real peak let through peaks at a run's
          start and at its fade-out, which the sum of the tones covers. A cure has to count every frame played,
          the frames the driver drops at a start and the fade at a stop included: a design of its own, not placed
    - [ ] a signal judged by its peak has hum scaled up with it: about 0.2 V of hum alone refuses the run
    - [ ] never run on a real analyzer: the first quiet first reading at the bench is the owner's
  - Left from 0.44.0 (five agreed changes of behaviour):
    - [ ] the empty DAC cards before a first run: not yet on the stepped sweeps, nor for a DSD project on Level &
          distortion, Noise & hum and Intermodulation; only Level & distortion shows the greyed graph views
    - [ ] the warm-up box in the two DAC sequences has no tests of its own for its saving and its refusal (it
          shares the Test conditions code and that code's tests)
    - [ ] a regrade request refused for another run also ends a regrade standing on the run on show
  - Left from 0.43.0 (the wording and names the owner decided):
    - [ ] a change of "DUT volume control" changes the volume tick's words without withdrawing a confirmed hookup
          (that setting is not part of the hookup's key). Decided 31 December 2026: it withdraws it (section 2)
    - [ ] a mixed loopback's tick keeps its earlier pin-by-pin sentences, joined into one
    - [ ] the DAC's interchannel phase is still marked "L−R" (it is read left less right)
  - Left from 0.42.0 (the idle input checked before a level is raised):
    - [ ] the check is a prediction on two assumptions (a path that behaves the same at the next level; nothing
          else at or beside the test frequencies on the idle input): a foreign signal within about a bin of a
          test frequency, a gain that changes with frequency, strong distortion, cancelling outputs and DC are
          left to the driver's stop
    - [ ] live mode at a generator level, and the first block of a sweep or search set at the generator, have
          no check of either input before they play (Signal generator, Data logging, Wow & flutter and the
          impedance jig have a quiet first reading since 0.45.0)
    - [ ] with unequal Probe / preamp gains the larger gain judges every input, so some safe runs are refused:
          DEFERRED by the owner, 20 December 2026 ("No immediate need for unequal preamp/probe gains. Mark it as
          deferred and we can revisit if and when there is nothing else left to do in the entire backlog."). It
          was built twice on 20 December and taken out: unsafe at a run's first acquisition, in live mode and
          where the device's gain changes with frequency. It is the last item of this backlog
    - [ ] multi-tone signals stop early (their peaks are assumed to coincide): see "Left from 0.45.0", the entry
          on tones at harmonically related frequencies
    - [ ] the retry of an unreadable idle reading plays the same level once more on the top range; in the
          probe's ladder a recording with no valid frequency can still fail as it did in 0.41.0
    - [ ] no test drives a level change in live mode through the window; the regulated Stepped frequency sweep
          is tested with a stand-in
  - Left from 0.41.0 (the inputs' protection with a gain before them; no trip unsaid):
    - [ ] outside Square & triangle response, a level set at the device's output with one channel playing is
          judged by the playing channel's return alone (Level & distortion, Frequency response, the stepped
          sweeps, Crosstalk, Output & input impedance, IMD, live mode, the probe's ladder): an input that does
          not play but is fed more can pass the line before the driver's own stop reacts; the next build
    - [ ] the input check takes the highest captured sample, not an estimate of the peak between samples: the
          owner's to decide (the two advisers differ)
    - [ ] checks elsewhere take the larger of the two inputs' gains for both (never too small; up to the
          difference between the gains too cautious)
    - [ ] a DAC run whose check kept one level for both channels picks its first range from that one level
    - [ ] the longer wait for a live reader to end has no test of its own
  - Left from 0.40.0 (the frame and the parts every page shares, for a first-time reader):
    - [ ] the hookup check's other tick sentences, the owner's to decide: a balanced loopback project is asked
          to tick two sentences about a device's wiring; "its common (-) side" for a balanced device; the DAC's
          "load you have described"; the volume tick with "No volume control"; "no terminators" in Analyzer
          input against the tick "An input pair with nothing on it is terminated"
    - [ ] faults found in the code while reading, not of this build, for a build of their own ("input
          protection"): Square & triangle under-reads the peak at the analyzer's inputs by an entered preamp
          gain; the window's own input-peak figure ignores probe and preamp gains; a tone kept playing between
          runs that trips the input limit is silenced without an alert and with the hookup still confirmed
    - [ ] a stepped level sweep stopped during its refinement discards a sweep fully measured; a run saved
          just before its id is registered can be missing from the line after a Stop
    - [ ] not decided, left as they are: duplicate controls (Display's Graph, the read-only Signal path
          configuration); choices that do not apply left live; the cards Level & distortion shows after a run
          (decided and built since: live mode's name, 0.43.0; 384 kHz in the rate bar, Characterise's default
          wiring and the saved verdict, 0.44.0)
    - [ ] the frame, left: "Find a page or setting" does not lead to the setting; Preset, Template and setup
          for one thing; "Confirmed by" with the project's operator; Explain's badges clipping; long hovers
          and (i)s; the path breaking inside ".qa403"; Run dimmed on the Project page with its reason only in
          its hover
    - [ ] shared presentation words that need the hash tables: four harmonic ranges on one page, "floor"
          under a level heading, "noted" for an agreeing check, "Nothing to report: the after-run checks found
          nothing to say", "measured" beside "< below noise floor"
  - Left from 0.39.0 (the Mac-to-DAC path for a first-time reader; test conditions in the hookup check):
    - [ ] the DAC hookup check's five tick sentences are not reworded (the load "you have described", the input
          limit without its figure's kind, the volume tick where "No volume control" is set): they are the gate's
          own words, and go with the next part of the pass, where the analyzer's input limit is said one way
    - [x] a DAC measurement page before its first DAC run shows the analogue page's cards and graph views, which
          a DAC run then replaces with its own: a DAC's own cards before a run are a change of their own (0.44.0;
          what is not yet covered is under "Left from 0.44.0")
    - [ ] hovers longer than 12 words and (i)s longer than three sentences on the DAC pages; DAC result cards
          with no (i) of their own; the graph's (i) opening the cards' help
    - [ ] counts a reader cannot trace: the Checks line against the table's rows, a run card's "6 caveats"; one
          thing "not checked" in the table, "not judged" in the run's line and "inconclusive" in a stored flag
    - [ ] names read two ways: "Lowest THD+N", the "LR" mark, "Word-length reduction" beside "confirmed" (a check
          named after a fault), the run history's lines without their weighting ("CCIR-RMS")
    - [ ] "Output level vs maker and past runs" is one name for two holdings (against the maker's figure, against
          an earlier run); the not-judged notice does not say which kinds or levels the characterisation lacks
    - [x] the two DAC sequences ask for a warm-up in their "before" step but enter no Warm-up time, so their runs
          record it as not entered: whether a ticked warm-up should enter the setting is the owner's to decide
          (0.44.0: a Warm-up time box beside the tick, optional, never filled in by the program)
    - [ ] "0: not given" on Load power rating and Divider voltage rating (Project, Signal path), and "Not read on
          a DAC project" on the analogue-only pages: outside the DAC path, with the next part of the pass
    - [ ] the by-tone table's sideways scroll; Evidence opening a second fold; a margin's decimals ("4.57 dB
          clear" on a card, "4.5 dB clear" on a sweep); a sequence's ending counting "4 passed" of 5 steps
  - Left from 0.38.0 (saved, not kept; the characterisation card said for a newcomer):
    - [ ] the names programs and stored files read that carry "keep" are not renamed (25, among them the `kept`
          members, `POST /api/v1/live/keep`, `--keep`, the stored value `Keep playing`): the owner's to decide
          whether any is renamed with the old name still accepted
    - [ ] "kept" in the sense of selection stays, stored check sentences included ("the second acquisition is
          kept", "the last is kept"); "used" would read better but changes stored words
    - [ ] the window's search finds a page or a setting by its present name only, not by a former one
    - [ ] sentences stored by earlier versions are shown in today's words only in the forms found (23 in runs
          and records, 16 in the log); any other stored "kept" shows as stored
    - [ ] for the first-time reader's pass over the whole window: three ways into one 384 kHz check ("Run part
          2 (with a DAC)", "Go to the 384 kHz check", "View 384 kHz check results"); no view of the figures for
          analogue measurements in "Characterisation results"; no word on why the figures for analogue and for
          DAC measurements differ; the sheet's "Replaces:" line still says "baseline"; live mode's two counts
          ("dropped", "lost data … times"), Continuous beside Live, Save while live runs; the run history's
          "Shown" and "×"; the parts list's second Save and Remove
  - Left from 0.37.0 (the characterisation at every sample rate in one run):
    - [ ] a choice of which rates a run reads (the owner asked for all; a run always reads 48, 96 and 192 kHz)
    - [ ] the times the sheet states before a unit's first run are estimates made on the simulated analyzer; a
          real unit's run was not timed, and its first run through all three rates is the owner's at the bench
    - [ ] a last stop planned to end on the rate the run started at, which would save one change of rate
    - [ ] the card shows one date per rate: the parts of a rate's record keep their own dates, and the firmware
          is stamped per record, not per part
    - [ ] a part is written to the records in several writes where one would do
    - [ ] a harmonic point lost to an overload is left out and the record still counts as whole (as before)
    - [ ] names not yet decided: "Capture checked", "Needs a DAC attached and set up", "Run with a DAC", "View
          the readout" (issue #6)
  - Left from 0.36.0 (cross-correlation averaging on Noise & hum):
    - [ ] Level & distortion with cross-correlation: THD, THD+N and SNR there are not plain sums over the
          spectrum (leakage taken off, doubtful harmonics left out), so their cross-correlated counterparts need
          definitions of their own
    - [ ] cross-correlation for a DAC's measurements (converter projects) and on the other pages; the added
          figures in live mode (live shows the ordinary average)
    - [ ] how much noise a real analyzer's two inputs share was not measured (simulated analyzer only): the check's
          tolerances (levels within 1 dB over the band, five standard deviations) are to be tried at the bench
    - [ ] a single run asks for nothing after it: the page says the inputs must be put back for an ordinary run
          (a Test sequence does stop for the splitter to be taken out)
    - [ ] the density at 1 kHz is the ninth card of Noise & hum, so it is offered under "Cards…"; with few
          averages it is not made (under 100 bins times averages)
    - [ ] overlapped blocks' covariance across bins is not modelled (runs save disjoint blocks); the report's
          rows are the readings' rows, not tested by themselves
  - Left from 0.35.0 (the Analyzer characterisation card made plain):
    - [ ] the procedure reads the DAC characterisation's loopback parts at the sample rate in use only (its noise
          and waits at every rate): whether it should read them at all three rates in one go is asked on issue #6
    - [ ] a DAC run captured at 384 kHz has no characterisation to be judged against (none is ever made at that
          rate: the procedure plays), so what needs one reads "not judged"; the card says so
    - [ ] the Analyzer page's banner and a DAC result's notice judge "not characterised" by the sample rate in
          use, not the DAC capture rate, as before: they warn where they need not
    - [ ] "kept" still stands beside the card for the same stored things (the ending's sentence, an out-of-date
          standing's reasons, the results' baseline line, the 384 kHz check, help topics, log lines: about 50
          places): the owner's to decide
    - [ ] the replace line after a part was written in part at one rate and tried again at another; dates in the
          ISO setting cut from UTC beside local ones; a stored entry of the wrong shape is not guarded
    - [ ] the DAC pages' "Tone" chooser is not on the list of names (the guard reads choosers by name on the
          characterisation card and its sheet only)
    - [ ] the card and its replace line were not heard through VoiceOver
  - Left from 0.34.0 (384 kHz capture behind the analyzer's own check):
    - [ ] nothing ran on a real analyzer: the owner's bench run of both parts (the second with a DAC attached)
          makes the rate available on his unit; the check's limits are starting values, listed on issue #6; how
          the tone's fit converges and how THD+N repeats on a real DAC with two free clocks is seen there first
    - [ ] not measured by the check, and said in its results: the response from 86 to 173 kHz and the rejection
          above 192 kHz (no source here), the noise from 86 to 173 kHz as a figure, polarity at 384 kHz; a line
          within two bins of half the rate is not looked at
    - [ ] the part with a DAC needs both channels connected and a PCM format (DSD is refused)
    - [ ] no printable report page of the check: the window's figures and its CSV
    - [ ] with no analyzer connected and a project that asks for 384 kHz, a preset, a setup or Undo that changes
          the rate is overridden by the project's request when a passed analyzer connects (a change typed on the
          page is not)
    - [ ] on the reopen at 384 kHz the firmware is compared after the rate is written (the serial before it)
    - [ ] the check's twelve new names are not decided (issue #6)
  - Left from 0.33.0 (what served acoustics only taken out):
    - [ ] help sentences that still take a loudspeaker, a crossover, a room or a hearing aid as their example
          (11 places, listed on issue #6): the owner's to decide, one by one
    - [ ] the history entry of a kept run that is not on show gives its stored summary alone: no "gated when
          measured" or mass on the cone there, and a driver's words where the summary kept them
    - [ ] the whole check cannot catch a leftover import of a module that was removed: the test environment's
          installed copy of the program finds it in the main checkout until the release is merged (searched by
          hand for 0.33.0: none)
  - Left from 0.32.0 (the spectrogram in colour; the Waterfall and Burst decay views taken out):
    - [ ] a converter (DAC) run of Level & distortion or of Noise & hum has no Spectrogram view: its result
          carries no spectrogram
    - [ ] a long sweep's frames are skipped, not merged, where the cap of 320 frames puts them further apart than
          their length: a short event between two frames is not drawn (the gap is said beside the graph)
    - [ ] a spectrogram's time axis ends at the last frame's start, not at its end
    - [ ] Frequency response's Spectrogram FFT size is not shown in the sequence creator while the step's view is
          Gain, and its rows there are untested
    - [ ] a removed view or setting spelled in another case or with other spaces is not recognised as removed
    - [ ] the report's colour bar has tick steps of its own, and a colour there can differ from the window's by
          one count
    - [ ] a zoom and the pins of a run show again on a run of the same number in another project (the keys do
          not name the project; as in 0.31.0)
    - [ ] a sequence step's preset is applied key by key, so a span that fits only as a whole can lose a
          frequency there (as before)
    - [ ] a third test fails now and then in the whole check and passes alone: "a failed analysis again keeps the
          last good one" finds no analysis job to wait for (the same family as the two under "Left from 0.31.0")
  - Left from 0.31.0 (carried items: limits, a converter run's plan before Run, settings edges):
    - [ ] a limit cannot be put on Maximum output's burst "re rated output" row nor on one of two converter (DSD)
          rows of one name: the program keeps no exact figure behind those rows, and adding one would change a
          kept run's CSV. A rule on the name alone judges what it judged
    - [ ] another program that sends the whole list of limits (`PUT /limits/rules`) from an old copy, or a setup
          applied meanwhile, replaces an edit made in the window: only the one-edit route checks what it changes
    - [ ] a request of the limits editor that is never answered holds the edits waiting behind it
    - [x] a noise run shown as measured keeps its first verdict where the limit's metric or reference was changed
          since, while the report grades it again with today's limit (0.44.0: the report shows the saved verdict
          too; a regrade there is refused and says that Recalculate is needed)
    - [ ] the names of the computer's audio devices are still shared by the process in places beyond the two
          carried into the controller in 0.31.0
    - [ ] what a settings change does after it is saved (a job stopped, the analysis started again, the analyzer
          connected again) is not undone if a later step of it fails: the window then says which step failed
    - [ ] a refused edit of a limit can show its message twice, and the editor's count of its own replies can
          shift a row twice where the list shows a removal before its reply (the rule that an edit must match
          exactly one limit keeps it from landing elsewhere)
    - [ ] two tests fail now and then in the whole check and pass alone (seen in earlier checks too): the layout
          test's state "the analyzer not connected" on the DAC page, and "a setting put back during an analysis
          still moves the page" (its page reads stale): a race in the tests or the analysis path, cause not found
  - Left from 0.30.0 (the program plays to the DAC itself; needs the bench):
    What only a real DAC at the bench can show, and the owner's first trial, step by step:
    1. Plug in the DAC by USB, nothing on its outputs but the analyzer's inputs (the DAC hookup as the window
       draws it). Quit any program playing through it (the chooser says "in use" otherwise).
    2. On the DAC page: Signal source File playback, Playback mode Automatic, Playback device the DAC, PCM
       44.1 kHz 16-bit. Confirm the hookup: its checks name the DAC by its name and connection and say the program
       unmutes it, sets it to full volume, takes sole use and sets the rate. Note the DAC's own rate display.
    3. Run the DAC check. Look for: the DAC's display following each file's rate; the record's rows "Played to"
       (the DAC's name) and "Read back before the files played" (44100 Hz, 24-bit integer, sole use held, volume
       at unity); the rate check `confirmed`; no "ran short", overload or layout words in the log.
    4. Repeat at 96 kHz 24-bit. What the analogue trial can and can't show: the rate (no resampling) and about
       20 bits arriving, as far as the analyzer's noise lets the word-length checks see; not the lowest bits, nor
       the two end codes. Only a digital capture at the DAC's input (an S/PDIF or AES receiver recording what the
       Mac sends) could show the path bit for bit; until then it is not claimed.
    5. While a run plays, play something else to the DAC from another program: it must not be heard (sole use).
    6. After the run, after Release and after quitting: in Audio MIDI Setup the DAC's rate, format, volume and
       mute are as before the run, other programs play to it again, and the window raised no "could not be put
       back" or "sound output moved" banner. Then force-quit the app during a run (Activity Monitor): within ten
       seconds the DAC is back as it was (the guard), and the next start says nothing is left.
    7. Unplug the DAC during a run: the run stops and says the device went away; plug it back and start the
       program: its settings are put back and the log says so.
    8. Watch the first file after each rate change: if its header is missed (the lead-in grows on the retries),
       the DAC's relock is slower than the play's start allows, and the lead-in's first try needs lengthening.
    Not built, or not settled, in 0.30.0:
    - DSD over DoP through the device: devices are listed without DoP (the program can't know a DAC decodes it),
      so DSD on this route is refused; the float path carries DoP's 24-bit words exactly in principle, untried.
    - Setting volume and mute on a real device is built and tested on the fake only (the build's trials never
      changed a real device's volume or mute).
    - An output the Mac reports as its own loudspeakers is refused (the owner may overrule); a display or receiver
      on HDMI or DisplayPort and a built-in headphone or line output are offered with one more hookup check.
    - What the trials on one HDMI output could not show, and the owner's DAC will meet first, with what the program
      does if the device behaves otherwise: volume and mute set and put back (a control that can't be set is not
      written and judged as it reads; one that won't go back is listed with what to do in Audio MIDI Setup and the
      record kept); a device that re-attaches on a rate change (the open waits up to 5 s for rate, format and
      callback format to hold together, then refuses and puts back; a device that goes away while held stops the
      run and is put back when next seen); several output streams (refused in plain words); a slower settle than
      5 s (refused, said, put back).
    - Tried on the build machine with digital silence only (15 December, on its HDMI display's output, which has no
      volume or mute control; the built-in output was in use by another program all night): sole use taken and
      given up, a second process refused; 44.1 kHz and another integer format set, steady in 0.71 s, put back in
      1.07 s; five seconds of zeros through the callback, no underrun or fault; open, play and close through the
      program's own sink; a holder killed, the guard putting the device back in 0.33 s. No real DAC was tried.
    - Whether the program has the computer's audio devices is kept in one flag for the whole process
      (`Controller._AUDIO_ON`), since the hookup's checks are made from the settings alone: right with one
      controller in a process, as the app has; to be carried in the controller itself. Carried there in 0.31.0,
      with the names of the devices a controller listed.
    - The order in which the callback reads the feed's end and its write position is cured in the native code, but
      no test can drive the two threads into the faulty order: the test checks the result only.
  - Left from 0.29.0 (the prose and guard pass):
    - [ ] names met that hold "reading", left as they are for the owner's decision: the settling tolerance's choices
          "Until two readings agree within …", the Logging interval's "As often as a reading allows", the button
          "Take the reading", the field "Reading asked for", the card head "Limits on other readings", the card
          "Readings", the topic "Readings by hand", the report dialog's "Its readings", the checks "Analyzer's share
          of each reading", "Same readings through a low-pass", "Readings limited by analyzer or signal", "Readings
          held for clock timing", "Readings not made yet", "Harmonics within the reading's reach", "Input clipped on
          a reading", the qualifier ", reading 1" ("THD+N, reading 1"), a check evidence column "Reading", the
          screen reader's name "Reading" of the rule editor's select under the column Result, the detail row "Read
          at"
    - [ ] 92 names the closed holes found, held on the list's `unlisted` only where they are found, with why (39
          graph titles as drawn, 8 column heads, 43 rows of a converter's record, "Hann window", an earlier run's
          "thdn": an old tile drawn from a channel's key, which the window's tile code does not name from the
          registry)
    - [ ] the report's picture titles (app/plots.py) are captions and are not held to the list; some kept runs'
          views title themselves by a view's id ("Imd", "Mtdist", "Spectrum-log", "Spectrum-near") or a part's code
          and a section number ("t1 L: resampling (8.2)")
    - [ ] retired names left in 10 files the guard holds exactly (`knownRetired`, 17 places): the warnings a run
          stores ("Set Mains to", engine and IMD; "an outside source"; "Signal to noise: the generator off"; a
          converter's "capture rate" in two notes): changing them changes
          what a new run stores; and false finds, the analyzer named where the guard reads the retired label "The
          analyzer" (three in the window, the API's route list and its reference). Not found by the guard at all: a
          run's stored warning "Calibration is on but none is stored …" (Path calibration), which dac/names.py
          recognises by those words
    - [ ] "reading" in docs/api.md's prose (about 490 places, many the key `readings` or the API's readings
          command): not gone through; nor the Python messages a run stores
    - [x] a converter run's hints say what is true for every choice and give no count (a DAC sweep's tones, DAC data
          logging's logged samples and their spacing, a duration the plan would refuse): one function in Python
          giving the window the DAC plan, by the state the window has for the next run's line, is not built (0.31.0)
    - [x] a converter run analysed again is given the five answer keys whether or not it kept them
          (app/dacanalyse.py, the record's answers), so its record shows "Not asked" or "— (not given)" for answers
          it never had (0.31.0)
    - [x] the As played comparison and the report word an empty format "— (not asked)" (app/present_check.py,
          app/runpage.py), where the record says "Not asked" (0.31.0)
    - [x] a DAC sweep's Sweep points row still takes the analogue plan's count to mark an entry red: a valid narrow
          span can be marked for a DAC sweep (0.31.0)
    - [ ] a result named with a figure and a unit on a listed name's shape passes whatever the figure ("CMRR at
          99999 Ω")
    - [ ] the layout measure looks for a newer state from the program only once the window is still: a state
          replaced and replaced back in between is not counted
  - Left from 0.28.0 (the screen-reader pass), for the owner to try in the app's own window with VoiceOver:
    - [ ] how each name, description and announcement is actually spoken, and that nothing is said twice
    - [ ] that the app's web view keeps what Chrome keeps: the panels', cards' and graph's headings read as headings
          (boxes of their own now), the channel chips said Left and Right, the arrows in a group of choices and the
          views, a dialog's keyboard and the window behind it out of reach
    - [ ] the announcements' timing: a run's end said once its page shows it; a waiting step's words; the toast's
    - [ ] an (i) opened from the keyboard reads its words in the Guide and Esc comes back; a table's rows and columns
          read by their headers
    - [ ] with VoiceOver's Quick Nav on, whether the arrows still reach the choices and the views' tabs; how a canvas
          graph's name and description are spoken; whether a focused field's changed description is spoken again
    - [ ] the settings column moved at the width where the layout switches (940 points) closes a select whose list is
          open
    - [ ] a test sequence's results (its card on the Test sequences page) are not a table to a screen reader
    - [ ] the arrows do not cross "More" between the two rows of views (the one page that has it)
    - [ ] a pulldown changed by the arrows with its list closed, under a slow reply: whether the value jumps back, and
          whether an open list survives a redraw in the app's web view (the owner's to try)
    - [ ] a preset's "this replaces …" hint cannot appear while its Name is being typed (as before)
    - [x] a name typed with two spaces is trimmed by the window and collapsed by the program, so it can overwrite
          another of that name (as before) (0.31.0)
    - [x] a field typed in and put back to its value without a change keeps the project it was begun in: one later
          edit there, after another project is opened, can be refused once (0.31.0)
    - [ ] the test of typed text kept across a redraw types a figure and does not empty the field; the guard of a
          limit rule's field against another project has no test of its own
  - Left from 0.27.0 (the analysis and limits changes of 11 December):
    - [ ] a CCIF run made before the tone reference (`imd.ccifRef`) was kept reads 3.01 dB lower when analysed again,
          and a DIN run of that time summed orders to five where today's sums to three: not reproduced (found by the
          review)
    - [x] two quick edits of one limit rule can lose the first (each sends the whole list as it last knew it) (0.31.0)
    - [x] a kept run's six stored flags are filtered after the cut, so a seventh that was dropped when it was saved
          does not come back when one of the six becomes quiet
          (0.31.0, for a new run: one kept before shows one fewer, as it did)
    - [ ] the Project page does not list which limits differ from the new kind's defaults after a change of Test
          sequence (each limit's row says it)
    - [x] a sequence run leaves its steps' limits in the project and turns limits on, as before 0.27.0 (a limit set by
          hand before the run is replaced): the owner's decision of 14 December, it stays as it is
    - [x] a new project of another Test sequence, made while Noise & hum is judged by SNR and the new sequence gives
          no SNR figure, keeps the open project's noise limit and metric (0.31.0)
    - [ ] the two-ranges check's quiet outcome is tested against the noise kept for the pair of ranges (the record
          keeps no noise per range): a harmonic 10 to 13 dB over the upper range's own noise can read as nothing above
          the noise
    - [x] a kept sequence step's warnings are read from its linked run and kept between polls: a run moved to the Trash
          or restored meanwhile shows the earlier reading until the project is opened again; a step of several runs
          reads only the last (0.31.0)
    - [x] "Add a limit" with every numeric row already used adds a second rule on the first row (0.31.0)
    - [x] a sequence file replaced by one of the same size and modified time serves the earlier defaults until restart
          (0.31.0)
    - [x] a noise step with `limit: 0` is run with no limit (the editor offers it as a Level limit) (0.31.0)
  - Left from 0.26.0 (the names, part 4: results and words found in part 2, four names left from part 1):
    - [x] the class test of typed answers (tests/test_typed_answers.py) still lacks two routes: Run history's line,
          and the window's own drawing and count of the record in a real browser (step 4 of the brief, not built)
          (0.29.0)
    - [ ] names met that the owner's rows do not decide, shown as they were (the builder's found names): "Inside the
          ±1 dB limit, low end / high end", Data logging's column "Level, dBV", a sweep's "Level, first tone", IMD's
          axis "… peak as a sine", a converter's stored "Power-line products re L2" shown "… re maximum output
          level" beside Mains hum re maximum output level, "re L1" still read "from the maximum input level",
          "Standard deviation over the repeats" and "Mean of the repeats" beside Repeatability, "Spread over the
          blocks, one standard deviation", "Response, highest" and "Response, lowest against 1 kHz" (IMD), the
          step choice written "not graded" in a sequence's report and CSV (Limit checking disabled)
    - [ ] Noise & hum's card Noise spectral density at 1 kHz takes two lines for its name at 1280: the graph 15
          points lower in the first screen (measured, tests/test_layout_1280_browser.py)
    - [ ] words a run kept before 0.26.0 keep "not graded" (a sweep's summary, a verdict's reasons), shown as kept
    - [x] the limits editor writes every stored rule back under today's row name when any one rule is changed
          (main.js 1269, 1973): an untouched rule's stored name is rewritten (0.27.0)
    - [x] a sub-row cannot be addressed by a limit rule (its leading spaces are stripped when kept), and Maximum
          output gives the row "re rated output" twice, for the steady and the burst result
          (0.31.0 for a sub-row; the burst row is under "Left from 0.31.0")
    - [x] an IMD sweep's sentence "… and R is not judged." is not recognised as the not-judged check in either
          spelling (dac/names.py expects "so R"): it shows as a note kept with the run (0.27.0)
    - [ ] a converter's stored "Power-line products" stands beside the card Mains hum re maximum output level: one
          thing under two names
    - [ ] a word a person typed that is exactly "L2" (or "L1") leaves the program's own "re L2" on that page as
          stored: rather the code left than a person's word rewritten
    - [ ] Noise & hum's card name on two lines: neither leaving out the card head's empty spacer (45 points of
          plot, not 56) nor the card's side padding at 10 (45) puts it back on one line; the floor stays 33
  - Left from 0.25.0 (the names, part 3: settings, choices, panels, read-only rows, column heads):
    - [x] step 4 of the brief not built: the twelve results and words found in part 2 (the maximum output level,
          Maximum input level (DSD), a converter's Frequency response flatness, Noise spectral density at a spot
          frequency, Data logging's ten statistics, Peak-to-peak level, Lower and Upper ±1 dB point, Repeatability,
          THD, THD+N and SNR); shown as they were, on the list as not yet decided (built in 0.26.0)
    - [x] step 5 not built: Not judged for the chip "Not graded", Batch for the job a script starts, Sequence editor
          (the Project page's empty choice is Manual mode, p-163, built; the rest built in 0.26.0)
    - [x] a converter sweep's procedure record gives none of the DAC's typed answers, and the report's settings
          table no label setting (Computer earthing, the three DUT display fields): as 0.24.0 did for `dac.shows`
          (0.29.0: the sweep's section The record, its CSV, the report's record of the setup)
    - [ ] names met that the input does not decide, shown as they were and on the list as not yet decided: "DUT
          filter, mode and firmware" (the one field of earlier versions, dac.shows), "Carrier" and "First tone"
          (gen.freq as the signal names it), a converter record's row names ("Rate the DAC shows", "The DAC's input word
          length"), the panels "Series resistor", "Wiring", "Averaging", the read-only "Levels"
    - [ ] the report's harmonics table keeps "L phase" and "R phase": "(°)" does not fit its column (measured)
    - [x] a sweep's notice "Harmonics outside the band" still names the setting Measurement bandwidth "Band" (a
          retired name the words guard does not catch after "and" or "the"); with it the guard's rule for one-word
          names in messages (0.26.0; the guard found six "between From and To" and one "and Slices", put right; it
          cannot flag "Band" itself, which is still a choice's name not yet decided)
  - Left from 0.24.0 (the names, part 2: results, checks, graphs and views):
    - [x] the names test collects only each page's saved state, not every state the words guard opens; the words
          guard's 19 retired phrases are its own, not the list's (step 5 of the brief, not built) (0.29.0)
    - [x] prose: result, acquisition and sample where the program says "reading"; "measurement" where prose says
          "page"; the (i) texts of the settings renamed in part 1 (step 6, not built) (0.29.0; the names that hold
          "reading" are under "Left from 0.29.0")
    - [ ] twelve names found during the build, shown as they were and on the list as not yet decided: the owner
          decided them on 13 December with the 160 the first audit missed; all go into part 3 (the full-level
          output beside Maximum output level, Highest usable level for DSD, a converter's Response, largest
          departure from 997 Hz, Noise density at a spot frequency, Data logging's Level, mean and the rest,
          ±1 dB, low end / high end, and six more)
    - [ ] at 1280 Level & distortion's views (RTA (octave spectrum), Transfer characteristic) take a second row of
          the graph's head: 22 points of plot fewer in the graph-first arrangement
    - [ ] a converter's stored procedure labels keep the earlier names ("Phase between channels", "THD+N against
          level"): shown under the new names, kept as they are where the analysis reads them
    - [x] a limit rule cannot address a sub-row (its name begins with spaces, "  sample peak": the name is stripped
          when kept); two DSD steps share one row name and the last wins, so a rule can pass on the last step what the first
          step fails (both older than 0.24.0) (0.31.0 for a sub-row; the DSD steps are under "Left from 0.31.0")
    - [ ] Frequency response flatness drops the frequency it is read from in its name ("Largest departure from 1 kHz"
          named it; the reference is the response's, set by the person, not always 1 kHz): on the card it stands under
          "Against", but a readings row, the CSV's readable block and a comparison say only "Frequency response
          flatness" (the full-precision key keeps the old name with it). To be named with its reference, "Frequency
          response flatness, re 1 kHz", the list's pattern carrying it for a kept rule
    - [x] the names guard's holes: a qualified result passes on its base name alone ("Gain matching, unicorn"); a
          graph's title is held only to "vs", not to the list; names only a converter's record gives and titles built
          from parts are not collected (0.29.0, for the window; the report's picture titles are under "Left from
          0.29.0")
    - [x] the IMD setting "Distortion against frequency, against" (imd.mtRef) is Multitone TD+N reference (0.25.0)
    - [ ] what a new run stores differs from 0.23.0 in three sentences that name a renamed thing: its flags (a failed
          check by today's name), a converter run's path-checks sentence ("In this run, confirmed: Stream continuity
          …"), a DSD check's note ("the maximum input level"); listed in tests/test_stored_as_main.py and docs/api.md
  - Left from 0.23.0 (the names, part 1: settings, pages, states):
    - [x] part 2 of the names (built in 0.24.0): results and their cards, the checks, the graphs' names; with it what part 1 did
          not reach: the state "Below noise floor" (a stored standing), six column heads (Status, Result,
          Measurement, Type / parameter, ENBW, Peak sidelobe level), two views (All results, Sweep data), the two
          crosstalk results, and the results "SNR against …", "Right against left" and "Blocks averaged" (stored
          limit rules match them by name)
    - [x] the (i) texts of the renamed settings are not rewritten; prose still says "page" for a measurement (0.29.0)
    - [ ] 834 names on the list are "not yet decided" and shown as they were; 160 of them are put to the owner
          (issue #6), four more found since
    - [x] the names test reads each page in its saved state, not every state the words guard opens; the words
          guard keeps 19 retired phrases of its own instead of taking them from the list (0.29.0)
    - [ ] known leftovers the guard tests list and hold (they may only go down): retired names still in prose in 78
          places (17 in 0.29.0, listed under "Left from 0.29.0"), and 37 names that break a pattern (title case,
          "its", an input or output without whose)
    - [x] hints that need the program to work something out, not only new words: a DAC sweep's line says the
          analogue plan's number of tones and "exactly the frequencies you type", where a DAC run takes the
          AES17 grid or adds frequencies to the list; DAC data logging says the analogue count of readings,
          where a DAC run spreads at most 120 over the time asked; "acquisitions of … s" where an averaged part
          or the −60 dB test records longer (0.29.0: each said truly, saying less where the window
          would need a second copy of the program's rule)
    - [x] the window refuses a Stop generator level equal to the Start one and the program accepts it (0.31.0)
    - [ ] a row with a live line under it never shows the list's short hint
    - [x] a settings change of several keys is checked all or none, but a failed save afterwards is not undone
          (0.31.0: saved before it is made)
    - [x] the window's words for the script-only job of several measurements ("Sequence started", "one of a
          sequence") read like a saved test sequence's; the documents tell the two apart
  - Left from 0.22.0 (the wait for the input to settle, on test files):
    - [ ] nothing of it has run on a real analyzer: the first bench run (a real DAC, 20 Hz and 1 kHz, the wait
          at 0 and at 2 s) is to show the `settle` record's times, no false slip at 20 Hz, and the clock fits
          of the low tones agreeing with 1 kHz's; the time the analyzer's notice of a block takes over USB is
          only simulated
    - [ ] runs take a third to a half longer with the default wait (Level & distortion 1 min 33 s to 2 min 22 s
          in simulation); a shorter wait for higher tones would save time on sweeps (asked of the owner)
    - [ ] files the person plays get neither the wait nor the weak parts' closing tone: a copy of a set on
          another player cannot be told from a newer set (the header carries only the file's number)
    - [ ] the measure of "too weak to time itself" is the program's own, set from the simulator (a line's level,
          frequency and the root of its reading's seconds); one word-length toggle keeps a closing tone it may
          not need (it costs time only when the part cannot time itself)
    - [ ] Stop during a part's first record (header, wait and reading in one) acts when that record ends, as
          before; the trend measurement's last record can still end a little past its due
    - [ ] the run-time estimate counts the wait only on the pages that show an estimate (crosstalk)
  - Left from 0.21.0 (the graph first; the next run's box):
    - [x] the setting "Each reading lasts" reads as if it were how long the tone plays (the owner asked,
          12 December): it becomes "Acquisition length" with the terminology (`docs/terminology.md`), its hint
          saying that it is the stretch analysed for one result and that the tone plays longer
    - [ ] not looked at in the app's own web view: the keyboard kept on a control when the arrangement changes or
          a notice's Evidence opens; the fitted height during a live view; whether the arrangement menu shows
          its options' hover lines (the Mac's own menu probably does not)
    - [ ] with the settings above at 1280 the "Next run" box takes a column of its own, so one panel fewer is in
          view; two rows of the box still take three lines (analogue Impedance and Maximum output)
    - [ ] "Graph first" does nothing on the DAC check page, and on a run with no graph (DAC Out of band, a Wow &
          flutter run that heard no tone) the page stands as with the settings on the right: said in the Guide
          only
    - [x] an analogue Intermodulation page's "Next run" names "60 Hz and 7 kHz" without its level (as before) (0.31.0)
    - [ ] a height of exactly 380 chosen in an older version is taken for "none chosen" and fitted
    - [x] the keyboard meets the settings before the results where they stand under them (0.28.0)
  - Left from 0.20.0 (the report and the CSV):
    - [ ] the window's words are finished twice: once in the window, once by a twin in the program for the
          report and the CSV, held equal by a test. Finish them once, in the presentation, and retire the twin
          (with it: a typed name holding a digit that is not 0 to 9; names typed in other open runs)
    - [ ] wording the report now shows because the window has it: "each cell says its own"; "Use longer readings
          (Each reading lasts, on the DAC page)" in a filed report; a DAC record's long reason given for L and
          for R ("not brought onto the DAC's grid … pilot"); "3 checks not played" under the cards as well as
          in the verdict; one record's line given twice in a crosstalk run's evidence
    - [ ] one kept analogue frequency sweep reads "Best THD+N" −23.2 dB at 6.3 kHz in the window's card (its
          best within the band) beside −105.2 dB over every step: look at what the card picks
    - [ ] not in the report: a card's Detail; the line that counts and
          explains a graph's traces; "131072 points" of a DAC spectrum's caption
    - [ ] a picture of a run that has no stored results is still analysed with the window waiting (as before);
          while a long report is drawn the window's own requests can take about half a second
    - [ ] a run's CSV made "now" that falls back to "as measured" has no test of its own; the room kept for a
          heading with its table has none either
    - [ ] not looked at page by page: the reports with the full record (47 pages for a DAC Level & distortion
          run); a DAC sweep saved by 0.10.0 draws no curve in its report (as before)
  - Left from 0.19.1 (the window at 1280 wide):
    - [ ] the window was measured in Chrome only: the app's own web view (its scrollbars that lie over the page,
          a Retina screen) has not been looked at 1280 wide
    - [x] the order in which the keyboard reaches things no longer follows the page where the layout moved them:
          the settings before the results when they stand under them, Limits and Report after the run's lines,
          a card's Detail after its reason (0.28.0)
    - [ ] between 1240 and 1279 wide the top bar wraps to two lines (1280 is the least width looked after)
    - [ ] the cards of one row can differ in height, and a card's place and unit can wrap under its name with
          the dot leading the line ("· −20 dBFS, polarity two tone")
    - [ ] a graph's caption beside a short title can take three narrow lines (under the title it cost height)
    - [ ] with the analyzer not connected, "Not connected" is wider and the top bar at 1280 shortens a short
          project name again
    - [ ] a check's evidence that holds a table inside a table: the outer row's stripe paints the inner cells
          (an older rule), seen with the first column held, the Guide open at 1600
  - Left from 0.19.0 (one way to write a figure; drawing points):
    - [ ] Run history: the cards of runs that are not on show keep the line each run stored (its levels now
          signed): they do not take the cards' figures, mark IEC's method or say where a departure lies (with
          the two strip items under 0.16.0 and 0.15.0, done for the run on show only)
    - [ ] a level is still written without its "+" in: a line for LTspice, toasts, the Guide (the report and a
          picture write it since 0.20.0; a CSV never does, by the owner's decision of 11 December)
    - [ ] not written to one place: the runs side by side (their cells are what the comparison reads), and a
          card's second, smaller figure; a check's words can give "+0.01 dB" beside its row's "+0.010 dB" (a
          sentence's figure is never rewritten)
    - [ ] the readability check judges a pair by what is written only, so it can flag a pair the rule left alone
          because a cell's value and its text did not agree
    - [ ] not seen: the cursor naming an intermodulation pair, in a picture; Wow & flutter's smallest figures
          as a pair, outside the tests (the strip's two lines at 1280 wide with long names: seen and held by a
          test in 0.19.1)
    - [ ] the cost of copying a sweep's points on every update was measured with made-up points (1.4 ms over a
          2000-point sweep), not in a running DAC sweep
    - [ ] wording a reading of this build's pictures found that earlier versions already had, in a DAC run's
          Every reading: rows that read like a nested list ("harmonics (2 (difference (dBc", "second (up 12");
          "L2Basis range L: 12; R: 12; : 12"; "window hft248d"; "Procedures whose parts this run did not play |
          known"; "The DAC's own noise" beside "no analyzer figure"; "807.6 Hz and 1186 Hz" heading both
          channels; "No dropouts not checked"; "Device Test files"; "earlier run's the full-level output"; the
          long reasons after a dash and the file-header line; elsewhere: "OUT L alone" then "OUT L, R
          unbalanced"; two steps of a maximum search both "−0.8 dBV"; "0.000 dB" beside "the left channel the
          louder"; "1.5 Hz bins" beside "1.46 Hz apart"; "3149.99 Hz against 3150"; "879.357 mV"
  - Left from 0.18.0 (the window never waits on a recording):
    - [ ] still read while the window waits: the picture (PNG) of a run that is not on show, or of a zoomed
          stretch (the free-air recording of an added-mass impedance run went with 0.33.0)
    - [x] a picture (PNG) of Spectrum or Bands is not moved by the external gain as the window's trace is (as
          before 0.18.0); in a picture or the report an overlay is drawn with the gain of the run under it, and
          a DAC sweep's overlays are left out (0.20.0)
    - [ ] a live view held after Stop is still drawn with today's external gain; a run that kept no load has
          its watts worked out with today's load (it says so)
    - [ ] to compare at the bench: dropout counts and how fast Stop acts on a real analyzer while saved runs are
          read beside a live view (a live view holds no read back; a measurement does)
    - [x] wording seen in this build's pictures: "a new reading every 683 ms" beside "0.25 s a reading" on a DAC
          page; "Another view of the same run, under the graph" offered on a DAC tone, which has none; "a lower
          range would read less noise" beside "Input clipped … Choose a higher input range"; "the analyzer's
          outputs stay silent" beside "Two extra acquisitions, each output alone"; "On its row" not naming the
          row; "> 0.741 W" beside "> 0.74 W"; a row's hint "the spectrum and the Bands view read 6 dB lower"
          beside "Not applied"; Run history's "inconclusive: No dropouts" on a DAC Level & distortion run
    - [x] the line "Waits for the measurement to finish, then analyses its recording again" takes two lines at
          1440 wide (with the 1280 layout)
  - Left from 0.17.1 (the words guard, step 10):
    - [ ] Run history still says "with caveats" on an analogue run: taking the page's flags in its place dropped
          the warning "within 1 dB of clipping", so the card keeps the flags its run kept
    - [ ] labels two readers marked as unclear that stand as they were, because each run stores them or they are
          a view's or a report's name: "Harmonics: resampled vs not", "Path checks", "Two methods compared", "LR",
          "Read at", "departs from", "right only", "Gain at the probe"
    - [ ] what the guard reads where it is made, not as drawn: toasts, refusals and errors; a recipe's pauses on
          a DAC project (no built-in DAC recipe pauses on the simulated analyzer). Not read at all: a marker on
          a DAC view (none exists there); the limit curve editor and the live view on a DAC project
    - [ ] the guard's DAC projects are not characterised, so every card it reads there says "not judged": a
          judged DAC run's words are read only in the fixtures earlier releases kept
    - [ ] a history card that is not the run shown takes no figures from the run shown: fixed, with no test of
          its own (the history strip cannot be loaded outside a browser test)
    - [x] the DAC check's summary still overlaps at 1280 wide with the Guide open (0.19.1)
    - [ ] "Same readings through a low-pass: not checked" gives as its reason "Its own words, in its evidence,
          say why": the reason itself belongs in the row
    - [x] the line "Next run: This computer, to its sound output … → its unbalanced outputs → IN L, R balanced"
          can be read as the computer's outputs being unbalanced (0.21.0: "the DAC's unbalanced outputs")
    - [ ] a typed word with a figure in it ("4.2") also keeps the same figure in the program's own stored
          sentence from being replaced on that run's page (rare; the figure then shows as it was stored)
  - Left from 0.17.0 (changed settings in the settings column):
    - [x] "the run on show" is still said elsewhere in the program (hints, the Guide, notices): "this run"
          everywhere (the owner, 9 December: "this run is still better than run on show"); with step 10
    - [x] "next run 2000 Hz" stands above "Plays 2000.98 Hz": the setting, then what the generator rounds it to;
          the two are not told apart in words
    - [ ] an Intermodulation run made before the setting "An order's products add as" existed is analysed again with
          today's default (voltages), which is not what that version computed (powers); the row says "Not
          recorded with this run" (question in issue #6)
    - [ ] a live view held after Stop tags every change "Next run", an analysis setting too
    - [ ] "Applied" stands on an averaging change when the run kept one block, which no averaging changes
    - [x] the card's second line wraps to two lines in the narrow column
    - [ ] on the DAC check page a changed list of formats is counted, though the check does not read it
    - [x] Noise & hum: "The analyzer's own outputs play the signal" in the Signal panel beside "Nothing played"
          (older than 0.17.0)
    - [ ] a revert chooses its values and applies them in two steps, as before 0.17.0: a recipe starting between
          them is not excluded
  - Left from 0.16.0 (Square & triangle, Maximum output, Switching transients, Signal generator, Wow & flutter):
    - [x] the box "This page's limit" shows the verdict of the run shown before for a moment while another run is
          fetched, and says a bare PASS where the card says "PASS on L" (shared, every page)
    - [x] an overlay with nothing to draw stays "…" after it has loaded (every page)
    - [ ] a run's line in the history strip is the summary the run stored ("2.00 V" beside the card's "+2.000 V")
    - [x] these five pages sign a level in dBV ("+18.16 dBV"); Level & distortion does not: one rule for all
    - [x] the steps of a one-channel maximum search keep a column of dashes for the channel not played
    - [ ] Wow & flutter: the two channels' smallest figures are not printed to the same place ("0.000007 %" beside
          "0.0000074 %"); "Listen for" accepts 7 s over the hint "Ten seconds or more"; with one channel played,
          the other's figures are read from the tone leaking into it at −71 dBV and stand as "measured"; to check:
          whether the JIS choice's hint (a slower detector) says what is computed
    - [x] Maximum output across frequency: the line explaining "≤" and ">" stands under a table that has neither
    - [x] the graph's limit chip gives the limit with no unit ("PASS · Pop, peak ≤ 1.0") (shared, every page)
  - Left from 0.15.0 (Frequency response, Output & input impedance, Impedance, CMRR):
    - [ ] a run's line in the history strip is the summary the run stored: it rounds as before ("1.1 Ω" beside the
          card's 1.103 Ω), does not mark IEC's method, and Frequency response's does not say the largest departure
    - [ ] "Largest departure from 1 kHz" gives the band searched but not the frequency it lies at (the run keeps
          none)
    - [ ] the table of the response at the typed frequencies cannot be sorted (it says so)
    - [x] the run line says "15 tones from 20 Hz to 20 kHz" over tones played from 26.4 Hz to 16 kHz
    - [ ] with IEC's method a pass that read nothing says "nothing through": the run keeps no floor for each pass,
          so no bound can be given
    - [x] an overlay being fetched again stays drawn with its earlier analysis until the new one arrives (every
          page, as before)
  - Left from 0.14.0 (the DAC check page):
    - [ ] the Graph setting "Checks" draws nothing on the check page and shows the first view (it stays a valid
          stored value; the report follows the window since 0.20.0)
    - [ ] a DSD check's "Every reading" is still long before its fold (the noise above the band, the rates)
    - [x] inside the folded table of signals, a file header's rows read like "drift ppm per: 0 s"
    - [x] "Ultrasonic noise, 40 kHz to 100 kHz" is named so on a capture that reads to 86.4 kHz
    - [x] the evidence of the readings limited by the analyzer names each row "a reading of this run"
    - [x] on a DSD check the two decode rows ("DSD arrives whole", "DSD locks and stays locked") share one reason
    - [ ] no fixture over the analyzer's range (the run stops at the input limit first) and none at 50 Hz mains
          (covered by made-up records in the tests only)
    - [ ] older and partial records (one channel, unequal maximum levels, a bound output) are covered by made-up
          records in the tests, not by a run
- [x] **5. Recipe UX** (0.52.0: built, on the simulated analyzer and DAC):
      Status column with colour states; Enable column, Abort step, dependents unticked with an
      Undo notice; the recipe page opens on start; live status in the left column and the top bar; reset on any new
      run; result headline only; rerun failed or aborted steps; an end summary table; a timed rest with Skip
      (issue #6, Q5); "at skipped" and the step count. (Done so far: cards folded to a name, a line and Run, 0.9.2.)
- [x] **6. Defaults and pages**: the analyzer's own place, with characterisation as a task outside projects and
      a top bar that always shows where you are (Q7); the characterisation sheet with no pre-selected level,
      coverage in words and a quiet probe first (Q4); "Signal from" defaults to the DAC route in a DAC project;
      wiring asked when a project is made; the serial out of the top bar; "Check the analyzer" renamed
      - [x] (0.54.0) the analyzer's own place and the bar; the sheet's level and coverage in words (the quiet check
            is the existing one at −8 dBV); the serial out of the bar; Close the project and characterise…, Reopen
      - [x] (0.54.1) the sheet gives each level one line, the DAC output it covers; its notes are in the help
      - [x] (0.55.0) the other sentences of 0.54.0 that the proofreading marked, reworded (92), and those marked
            in 0.55.0's own text (38)
      - [x] (0.55.0) a DAC tone just above a change of input range is judged (the cap in the choice of range)
      - [x] (0.55.0) a new project asks for its wiring; Signal source by kind of device; what described the last
            device starts at its default
      - [x] (0.55.0) "Check the analyzer" renamed "Analyzer baseline"
- [x] **6a. (0.56.0) The start page as numbered steps** (asked 22 December): the project card in four steps, each greyed
      until the one before it is complete (name or open; Manual mode or a Test sequence; the wiring; Create the
      project); one window, Browse / Open Recent Project, to open, delete (to the Trash) and import projects; no
      folder choice; the panel Settings & sharing with Export and Import all project settings in place of
      templates; no label ending in an ellipsis
- [x] **6b. (0.57.0) A sequence step is the app's defaults plus what the editor sets** (asked 22 December): nothing is
      taken from a measurement page; the choice "Settings this step does not set" and Take the page's settings
      go; "Load Level & distortion presets" (named by the step's measurement) loads a preset's values into the
      step
- [x] **6c. One layout and one way of wording for the whole window** (decided 22 December; it takes in the
      page-by-page proofread of the older text): the text under a control parted into explanation, computed fact
      and warning, with a switch Show descriptions; the (i) as a popover; five or more choices as a pulldown;
      label left and control right in a wide card; two column stacks in place of the grid; a changed setting
      marked "Default … · Reset"; what a step takes from the project shown as "Project · value"; no folder path
      in the window. In this order:
  - [x] (0.58.0) the shared code that every page draws with, and a test that walks every page against the rules
  - [x] (0.60.0) the sequence editor and Level & distortion, complete, as the pattern
  - [x] (0.65.0) fifteen measurement pages, with their older text shortened in the same pass: the three sweeps,
        Maximum output, Impedance, Square & triangle response, Data logging, Switching transients, Signal
        generator, Wow & flutter, Noise & hum, IMD, Crosstalk sweep, CMRR, Output & input impedance
  - [x] (0.70.0, 0.73.0) the pages that were left: Project, Signal path, Analyzer and DAC: device and path
        (0.70.0); Noise modulation, Out-of-band tests, Low-level signals and J-test & jitter, and the result cards
        of every measurement page in stacks (0.73.0)
  - [x] (0.75.0) the start page, the dialogs and the Guide
- [x] **6d. The pages put back after a sequence run** (0.66.0; from 0.57.0; issue #6): a run leaves every
      measurement page as it was before the run, with the results still shown as measured
- [ ] **7. Tabled work**: the answers adopted for the 25 held questions (batches 38 and 39); the twelve changes an
      analogue user meets, written into `docs/changes.md`; corrections to `docs/api.md`
  - [x] (0.75.0) the DSDIFF compression type chunk's size; readings below the analyzer's own noise or distortion
        said as such; the noise figure a clearance is held against; no timing carried from a part that slipped
  - [x] (0.78.0) DSD: a stream over its peak limit says so on every result made with it; a DSD recording's timing
        is read block by block without what lies over the audio band
  - [x] (0.79.0) DSD512 and DSD1024 (asked 31 December 2026): the program's own DSD test signals and test files at
        22.5792 and 24.576 MHz and at 45.1584 and 49.152 MHz, with both modulator profiles at each rate. They reach a
        DAC as test files that a player plays, and they show in the demo. Through the Mac's own audio output no DSD is
        played to a real device at any rate, as before (see "Not built" under 0.30.0)
  - [ ] the USB link to the analyzer (a close look asked for on 31 December 2026; placed after DSD512 and DSD1024, as
        0.79.1). The app drives the analyzer itself through libusb, from inside the app: nothing is installed into
        macOS, and an app without a developer's signature needs no permission for it. Two outside readings agree.
        Found, each to be shown by a test before it is cured:
    - [ ] the installer's check runs the app with USB shut off and never loads the app's own libusb library; the
          built app has not been opened with a real analyzer yet
    - [ ] a failure to open the analyzer always blames another program; it should say the step that failed with
          libusb's own error, and name the other causes (a driver of macOS holding the device, an accessory not yet
          allowed on a portable Mac)
    - [ ] the two event threads end silently on an interrupted wait, and the reading then fails on a time limit
    - [ ] the keepalive closes the link under a live reading when it finds the analyzer unplugged
    - [ ] after sleep and wake the analyzer is on the bus again, so a stale link counts as a passing fault and is
          not opened again
    - [ ] transfers that do not come back after a cancel: a continuous reading lets the next one start, and a single
          one lets go of them
    - [ ] the hold against App Nap covers two kinds of job, not every reading; a single reading's time limit does
          not grow with the number of transfers queued
    - [ ] a sibling model with another product id is opened and told to stop before its interfaces are read
    - [ ] after a loss, whatever else plays (a DAC's signal, the player of the test files) is silenced first, and
          nothing more begins in that measurement
    - [ ] the hookup confirmation ends with the connection it was given on: it does not outlive a loss, a
          different analyzer or a failed Connect. A change of the sample rate on the same analyzer keeps it
    - [ ] the app connects again by itself only to the analyzer that was lost, also where the settings ask for
          384 kHz
  - [ ] native DSD sent by the app (asked 31 December 2026; placed after DSD512 and DSD1024): the app sends its DSD
        test signals to the DAC by itself, without DoP. First to a network endpoint, as a sender for ZeeFlow v1, a
        public protocol that carries native DSD up to DSD1024 to a streamer; the endpoint is a host and port that the
        person enters. Over USB straight from the Mac: not planned, since macOS's own audio system has no DSD format
        and an app could send DSD there only by taking the whole USB device away from macOS. A new route that plays
        to a DAC gets a hookup confirmation of its own. The endpoint cannot report the DAC's volume, mute or sole
        use, and a network transport is refused today. Decided 31 December 2026: the route plays only after the
        person confirms that the streamer's volume is fixed and does not attenuate, and the first tone is quiet
  - [ ] the DAC check and the hookup confirmation keyed on the device that is named; later runs show the path
        words of the last check
  - [ ] reports, CSV files and archives without the analyzer's serial number unless it is asked for; safer
        writing of exports; corrections to the help
  - [ ] DSD, after the review points of item 8: the check for a repeating pattern in the error of the program's own
        modulators, reworked so that one strong tone cannot hide, with the stored profiles made again. A first
        rework was built and not released: it read two tones closer than one bin as one tone, and so could fail a
        stream that is sound and confirm one that is not. The released check does not see one strong tone; none of
        the twelve stored profiles has one. First a question for the advisers: how one tone is told from two closer
        than one bin
- [ ] **8. The review points left unfixed** (145 on 25 November; the full text of each is in issue #5, "Document 3 of
      4"). Each was read against version 0.76.0 on 30 December 2026: 83 are closed (44 when the list was made, 39
      cured since by other work, the last of them in 0.78.0) and 62 are open and listed here. None is known to
      make a headline figure wrong in an ordinary run: most need something unusual, are a race between two writes, or
      are wording. "Narrower" means that part of the point has been cured since. Of the six groups marked "worth doing
      first", two are done (the leakage gate on offset runs, and what the continuity check claims); the other four
      come first: the rate check's unexplained lines, the "<" beside an unknown part of the analyzer's, the 20 Hz line
      on a short record, and the four privacy points
  - [ ] the owner's to decide, because the cure makes the rate check pass more easily: `Z8.2` and `Z48` (both below;
        `Z48` is also among the lines left from 0.68.0)
  - [x] (0.78.0) `G104.2`, a "<" on a DSD harmonic where the stream's own line is unknown. The reading then says
        that it applies to the level read and bounds nothing of the DAC's
  - [ ] measurement (24):
    - [ ] `A12.2` measured graphs: a few traces that are not readings (the measured DSD filter curve among them) are
          still matched by value. Narrower: series made of readings are named by key
    - [ ] `B7.2` stream continuity: an ambiguous gap at a record's end is taken as proof of a slip. It errs to the
          safe side: the record is withheld
    - [ ] `C3.2` the hum warning (analogue pages) uses the nominal notch, not the cut that was made
    - [ ] `C4.2` the search for the largest tone (analogue pages) maximises a sliding sum and recentres once, so it
          can miss the strongest source of leakage
    - [ ] `D14` the design document's cross-check table forbids a signal-to-noise ratio above the differencing
          ceiling. Only the document is wrong: no figure is affected
    - [ ] `G5.2` a SINAD bound beside harmonics of the analyzer that were not characterised. Narrower: unknown orders
          up to 20 give no bound now; orders above 20 in the band are taken as negligible, with a note
    - [ ] `G9.2` summaries find a reading by its printed value
    - [ ] `A5.2` image attenuation: a short reach with no departure said. Narrower, and trivial: the cell shows a dash
          and claims nothing
    - [ ] `B13` the probe and the record predict different scatter beside interference. It decides only how long to
          wait
    - [ ] `D5.2` DSD check 6: a space round zero that holds only a few values can still read "fills the space round
          zero". Narrower. Not settled by reading: it needs a run on a made-up slice with a sparse centre
    - [ ] `J2.2` hum breakdown (analogue pages): a line on the notch's edge counts wholly or not at all
    - [ ] `C2b.2` the chain check reads a dominant 20 Hz line about 6 dB low. Narrower: only on a short record, and
          there the verdict now says "cannot tell"
    - [ ] `B4.2` test-file route: unknown gaps enter the drift bound. Narrower: the closing pilot is placed by
          timestamps where the analyzer gives them; without them the start is still estimated, and fits saved earlier
          are not made again
    - [ ] `J106` hum guidance: the hard cut looks at the nearest order only. Narrower: the frequency suggested is
          checked against all six orders
    - [ ] `J104b` the printed width of the tone's lobe includes a guard bin. Wording only
    - [ ] `D105` DSD check 7 does its growth arithmetic on a trace that is not finite. No effect on the verdict
    - [ ] `A109` dynamic range: a tone up to 1 Hz from 997 Hz is taken as the 997 Hz tone, which is wider than the
          ±0.05 % of AES17 5.1.4. Narrower: a tone with no level stated now departs
    - [ ] `A110b` two checks take a part named `zero` in a plan made by hand as the idle reference, all-zero codes or
          not. Narrower: the built-in plans tell the two apart
    - [ ] `A107` stability: a wait can still overrun one minute. Only the timing: the analysis states a gap over a
          minute as a departure
    - [ ] `A19.2` the band edge is accepted as an analysis setting although it moves the stimulus. The reading at the
          new edge departs and asks for a new run
    - [ ] `G101.2` a "<" shows on a harmonic of a PCM DAC where the analyzer's own part is unknown. Milder than first
          said: the standing is "not judged" and the text says why
    - [ ] `G106.2` a colon exempts a heading from the label check
    - [ ] `Z8.2` rate check: a USB line at 26 kHz fails a clean path whose image is filtered away. Since 0.68.0 the
          text says that it may be a USB line. The owner's to decide (above)
    - [ ] `Z48` rate check: lines of unequal level at multiples of 8 kHz turn "confirmed" into "cannot tell". The
          owner's to decide (above)
  - [ ] robustness: races, error paths, file handling (16):
    - [ ] `H9` WAV export: a file put at the name between the check and the move. A race of milliseconds; the file
          moved aside is then deleted
    - [ ] `I12.2` an old native library replaced between the last look and the delete. A race of microseconds in the
          program's own cache
    - [ ] `I8.2` a project opened without the hold keeps the index it read first, so two runs can get one number
    - [ ] `I109` an archive is not one state of the project where another writer works under another lock. Narrower:
          each file is checked for change and taken again; a report being written can still be half in
    - [ ] `H107` clean-up can remove a file that is not this call's. A race of microseconds
    - [ ] `F3.2` a lent stream that has lost sole use is not refused. Only a stand-in passes: the program's own
          streams are refused
    - [ ] `I107` saving a re-analysis uses the run number before all files are ready. Narrower: the recording is
          copied first; a failed write of the record still leaves a gap in the numbers
    - [ ] `H105b.2` a folder put at the name while an export is staged is moved before its type is checked. Harmless:
          it is put back at once and the export is refused
    - [ ] `I101.2` a second fault while logging can leave a job never marked done. Only Repeat, and only if writing
          the log fails as well
    - [ ] `I108.2` quitting misses a surviving reader on a second call. Needs shutdown called twice in one process
    - [ ] `N7.2` a failed rollback skips putting the earlier files back. Needs two file errors in a row
    - [ ] `H8.2` test-file set: ownership races at clean-up and at the manifest. A race of microseconds
    - [ ] `H10.2` the recordings of a digital Readings over time cannot be exported: every such export is refused
    - [ ] `I108b.2` a project stays held when a report outlasts the wait at quitting. Only where the process goes on
          after shutdown (tests, scripts)
    - [ ] `H12` a restore record can name the plain `file` backend. Narrower: the file must lie inside the program's
          own DAC folder
    - [ ] `Z25.2` an export reads files under the lock of the safety controls. Narrower: only a project that changes
          during three tries in a row
  - [ ] privacy: residues in logs and bundles (4):
    - [ ] `N4.2` the report's log page: a path is not shortened where a folder's name holds ": " or ", " or ends in a
          space
    - [ ] `N103.2` diagnostics bundle: the path of a folder that the program does not know, with a space in its name,
          is cut only up to the space. Narrower: other projects' lines are left out
    - [ ] `N103d.2` one broken line in an older log puts that whole log into a shared archive as it is, with the home
          folder and the sign-in name
    - [ ] `N103e.2` a person's own words in a log entry can be rewritten. Narrower: only where they repeat the
          program's own "Continued by" or "confirmed by Continue" wording
  - [ ] interface, wording, help (13):
    - [ ] `K15` the description of `GET /dac` leaves out `format`. Text only
    - [ ] `L6.2` the naming audit does not see "AES17-Compliant". A gap in a test
    - [ ] `M6` the F4/F5 specification attributes a variance limit to the recommended overlap. Only the document
    - [ ] `K104` lines shown before a run describe what the measurement does not use. Narrower: the analogue preview
          is gone; the J-test line names the word length asked for where the stream carries fewer bits, and some DSD
          lines name choices that the measurement does not read
    - [ ] `K105` an impossible PCM band edge is accepted on the route that writes test files. Needs the source set to
          the analyzer and the files written through the API
    - [ ] `K105b` sweep stop: refused where the plan accepts it. Only at the exact limit
    - [ ] `K18` the list of what an exported setup leaves out is not complete. Text only
    - [ ] `K103` a sequence step that changes the input wiring: the message names the wrong page. Met less often now,
          because a sequence's hookup sheet walks all steps first
    - [ ] `E105c` the generated reference leaves out `too_long`. Text only
    - [ ] `G109b.2` the card of an earlier run can show notices about the device connected now. Narrower: what is set
          now stands in a column of its own
    - [ ] `K109` `normalise: null` is accepted. Harmless: taken as left out
    - [ ] `K108` the change badge does not follow the shown run's route in every case. At worst one analysis too many
    - [ ] `Z53` `?normalise=` with nothing after it is not refused. Harmless: taken as left out
  - [ ] tests, and files from other programs (5):
    - [ ] `L8` the test of the run order also passes without the cure
    - [ ] `L103b` two fixtures leave their modules loaded when they skip. Only on a computer with no C compiler
    - [ ] `L108` the grown-noise check does not ask for every frequency by name: it asks for 21 rows with the right
          first and last
    - [ ] `E105` the WAV reader used by the tests does not check the padding of nested INFO chunks. Used on the
          program's own files only
    - [ ] `E4` a DSF header whose total is shorter than the file is accepted. Longer and contradictory totals are
          refused
  - [ ] tabled on the same days (issue #5, the comments of 25 to 27 November) and found on 30 December 2026 to be in
        no list (11):
    - [ ] characterisation steps for the 18 + 20 kHz intermodulation, the gain non-linearity and the signal-modulation
          noise, so that these three readings can be judged against the analyzer's own (until then they stay "not
          judged")
    - [ ] switching Signal source back to the analyzer is refused where a sweep's stop was set high for a DAC (found
          by reading: confirm with a test first)
    - [ ] `GET /state` can give an older run's highest DSD level where the latest sweep withheld it
    - [ ] the API's message and a job's error say "The DAC has not been checked" where the last DAC check failed (the
          window's own sentence is right)
    - [ ] the DAC page's rows for the maximum level say "not checked as set up now" where there was never a check
    - [ ] a damaged table of unit labels is set aside without a word by an archive and by the diagnostics bundle
    - [ ] "not heard" does not say what was heard instead (nothing over the noise, or a tone at another frequency)
    - [ ] a DSD test file gets no lead-in, so a DAC that mutes as a stream starts can lose its pilot
    - [ ] Test sequences: a step that has not started cannot be unticked or ticked while the sequence runs (asked 27
          November; 0.52.0 was built without it)
    - [ ] Test sequences: a step that needs the DAC check is unticked with it even where a DAC check passed earlier
          for this DAC and format still counts (asked 27 November)
    - [ ] the rate check's name, "DAC runs at the rate sent", says more than the check confirms: a new name is the
          owner's to choose
- [x] **9. Balanced characterisation**, when balanced inputs are to be judged (placed by the owner on
      16 December: see "Next", after the free number of multitone tones). Built in 0.51.0

## 2. Open questions (issue #6)

- [x] Q12, in part (4 December): the presentation steps (4.6 to 4.10) come first, before anything else.
- [x] The order among those steps, and where items 5 and 6 (recipes; the analyzer's own place) go after them.
      Settled by the work: the steps were built in the written order, and items 5 and 6 after them (0.52.0
      and 0.54.0).
- [x] The range comparison reads "inconclusive" on a clean run (nothing found, bounded below the noise).
      Answered 11 December: a quiet outcome, listed, with no notice and no caveat (under item 4).
- [x] Answered 11 December, as built: a level above nought carries its "+", on a graph's axis too; two channels
      are written at the finer of their two places; a saved run's recording waits for a capture to end; Run
      history's two lines; full-level crosstalk as its own view; settings a DAC run does not read left out;
      settings under the results where the column cannot hold both; the full record of a report off by default.
- [x] Answered 11 December, with the report and the CSV (0.20.0): in a CSV the minus is the plain "-", no
      figure begins with "+", and numbers and their units stand in columns of their own.
- [x] The analysis-side continuity change (branch `cont`, not merged). Answered 11 December: kept until 1.0.0
      is near, then decided (it is the other cure if the wait before a record falls short at the bench).
- [x] Q1 to Q11, Q13, Q14: answered (see the issue).
- [x] 30 December 2026: every question of issue #6 was read against version 0.76.0. Of about 280 points, most are
      answered, settled, overtaken by later versions, or were reports of a choice made. The issue's comment of that
      day lists what is open: 28 questions for the owner. The names that nobody has decided go to the two advisers as
      a batch of their own
- [x] 30 December 2026: 39 small questions went to the two advisers (the rule of 18 December: what both advise is
      done, and only their disagreements come back). On 28 both advise what is built, so those are closed as built;
      five went back to the owner
- [ ] adopted on the advisers' agreement (30 December 2026), to build:
  - [ ] the DAC check "DAC runs at the rate sent" gets a name that claims only what it confirms (that nothing
        resampled the signal, not the converter's clock) and is a noun phrase: "Sample rate preservation", unless the
        owner prefers "Delivered sample rate" (the advisers differ)
  - [ ] Loop inversion's choices read "Included" and "Not included" (Automatic as now)
  - [ ] an intermodulation run of early November 2026 with no record of its reference tone is recalculated as it was
        made, with the reference marked as inferred (one saved run is checked against its original figures first)
  - [ ] with a player that converts the files, the checks that are only reported carry the corrections of 0.68.0 (a
        USB line said as such, the proven bounds of the word length, lock lost in a further capture); they stay
        reported and not judged
  - [ ] the Guide's sentence that suggests a balanced connection to an unbalanced input is taken out until the wiring
        is confirmed for this analyzer
  - [ ] the labels i, j, k, l and o of the list of 23 December (issue #6) are renamed as listed there; m and n are
        checked first against what their settings do
- [ ] answered by the owner on 31 December 2026, to build with 0.81.0. Each only adds a confirmation or corrects words:
  - [ ] question 1: connecting a different analyzer withdraws the hookup confirmation (moved up to 0.79.1, which
        changes how the app connects again)
  - [ ] question 8: changing DUT volume control withdraws the hookup confirmation
  - [ ] question 11: with IN R as the reference of a frequency response, the hookup describes that wiring, and so do
        the drawing and the pin list. The exact words are on issue #6, approved by the owner on
        31 December 2026
  - [ ] question 14: the impedance jig's terminators are stated as in its hookup sentence in every place (the input
        panel says "terminators on IN−", or "no terminators" with balanced inputs)
- [ ] "while a run plays" becomes "while a measurement is in progress" wherever the app says it, to build with 0.81.0:
      the hookup sentence of files that the program plays itself, the note on the computer's default output, and the
      help (the owner's wording, 31 December 2026). "Run" stays for the button and the saved history
- [ ] a general rule from the owner (31 December 2026): the same thing is said in the same way everywhere in the app.
      It holds for every build from now on. One pass over what is there already comes with the names pass: wiring first
      (hookup sentences, drawing, panels, help), then settings, readings and units
- [ ] two of the 28 questions were already decided by the owner, so they are closed as decided (31 December 2026), to
      build with the small items:
  - [ ] question 15: the buttons under the result cards always have a row of their own, in windows 1240 to 1439
        points wide too (decided 11 December)
  - [ ] question 17: no three dots on progress messages either (decided 22 December: none in the program)
- [ ] the names pass (30 December 2026): of the 858 names in the window that had never been reviewed one by one, the
      two advisers found about 160 to rename, in two rounds; about 700 stand as built. Both advise the same name for
      91, and 25 more follow from the rules both accept. On 45 they differ on the words: the choice taken for each is
      listed for the owner. Issue #6's comment of 30 December lists every name. To build as one release of its own; in
      it the names that stand are marked as decided
- [x] What native DSD covers. Answered 31 December 2026: the app sends the DSD itself, over USB or to a network
      endpoint
- [ ] DSD512 and DSD1024 (asked 31 December 2026): two questions, each with the answer taken. Which routes until the
      app sends native DSD itself: test files at both rates, and the demo. Which modulators: the two kinds there
      are, quiet and high-level, at each new rate. The quiet kind runs at DSD1024 too, so no lower order was needed
- [ ] The check for patterns in a DSD modulator's error (0.79.0): the high-level kind at 45.1584 MHz reads 0.0216
      against a limit of 0.0212 and is marked "failed". White noise passes over that limit in about 7 of 1000
      records, and with other dithering this kind did in 2 of 1000. Taken: it is offered, with the mark and the
      figures in its help topic, and the limit stays
- [ ] DSD as DoP to a real audio device (31 December 2026): refused at every rate since 0.30.0, because the program
      cannot know that a DAC decodes DoP. Whether a person may state it for their DAC, and after what check, is the
      owner's to decide. Taken: the refusal stays
- [x] Native DSD sent by the app: which network endpoint comes first. Settled 31 December 2026: a sender for
      ZeeFlow v1, a public protocol
- [x] Native DSD over USB straight from the Mac. Settled 31 December 2026: not planned (see item 7)
- [x] native DSD sent by the app: whether a route may play where the program cannot read the volume. Answered
      31 December 2026: yes, once the person confirms that the streamer's volume is fixed and does not attenuate. The
      first tone on that route is quiet
- [x] native DSD sent by the app: the words of its hookup confirmation. Approved by the owner on 31 December 2026, one
      sentence in the owner's own words (issue #6)
- [ ] the DSD pattern check (31 December 2026): its rework comes after the review points of item 8, as a release of
      its own (taken); or next, which moves everything after it by about a week

## 3. Needs the bench

- [ ] One crosstalk run on a real converter, once the wait acts on the test-file route: the 20 Hz and 40 Hz
      records no longer flagged, their clock fit agreeing with the higher tones'; then the setting "Wait for the
      input to settle" brought down if the input settles faster than 2 s
- [ ] The program playing to a sound device itself (0.30.0: test files played by this computer, and the
      audio-device route) on a real analyzer: its bench trial with a real converter, as "Left from 0.30.0" says
- [ ] "File was not heard": the timing confirmed with timestamps
- [ ] Image attenuation and overload, run again
- [ ] DSD runs
- [ ] Filter comparisons on a converter with several filters
- [ ] The analyzer's own crosstalk in loopback
- [ ] Balanced (XLR) runs, after item 9
- [ ] CMRR by the IEC method (needs rewiring); output resistance; network values for the impedance jig
- [x] Crosstalk cabling (30 November): the twin cable was the cause; separate leads read 100 dB at 20 kHz

## 4. Known and not cured

- [ ] **The wait of 0.10.0 does not act on a real analyzer yet.** It is built on the audio-device route, which
      is refused on a real analyzer until its bench trial. The test-file route, the only one that measures a real
      converter today, starts its records as before: the false "slips" on low tones are not cured at the bench.
      To do, after the presentation fixes: the same minimum time on the test-file route for files this
      computer plays (the played signal running that long before the span that is read); files the person plays
      only if it comes with the same code
- [ ] A converter-check signal that carries a DC offset of its own, played once between pilots, cannot wait for
      the input to settle and can still fail continuity on an AC-coupled input
- [ ] Mains hum with harmonics can fail the continuity check's comparison of periods (seen in simulation only)
- [ ] The continuity check's "smallest slip it could show", for a record timed by its own fit with few periods,
      is smaller than what it can in fact show
- [ ] Runs saved before 0.10.0 keep the verdicts they were captured with
- [ ] One test fails now and then when the computer is busy, and passes alone: during a characterisation, an
      analyzer that replaces the confirmed one can receive one keep-alive write (register 0) before its serial
      is read. Seen twice, in simulation only; nothing is armed and no tone is played

## 5. After the list

The order of everything that is open, with an estimated date for each release, is in [plan.md](plan.md).

- [x] An installer (asked 29 December; released in 0.77.0): a disk image with Timbrescope as an app of its own,
      with Python and everything else it needs inside, for Apple silicon; not signed or notarized for now. With it
      (asked the same day): a notice at opening when a newer release is on GitHub, with a link to it and a setting
      to turn the check off, the app downloading and installing nothing; and an Uninstall command that moves the
      app and, if the person chooses so, what it saved for itself to the Trash and leaves projects and runs alone
- [ ] Feature ideas, placed ahead of the audit fixes (decided 29 December), in this order: analysing a WAV file
      made elsewhere; long synchronous averaging, with damaged blocks left out; support for a notch filter ahead
      of the analyzer, and the analyzer released when the app is idle (after a bench check); ideal-filter overlays
      and mains removal as a measurement choice; the live oscilloscope (the next line); generator extras (dither,
      duty cycle, export of the generator's signal)
- [ ] A live oscilloscope with an oscilloscope's functions (asked 13 December, confirmed 29 December): trigger
      modes beyond an edge (normal, single, glitch, pulse width, window, dropout, runt), hysteresis, persistence,
      a math channel, a reference trace (a simulated transient among them) and an amplitude histogram
- [ ] The audit-fix campaign, on hold since batch 23 and placed after the feature ideas. Its lists were read
      against 0.74.0 on 29 December, and what was already cured or overtaken was removed (49 jobs, 24 candidates
      and all but 8 of the collected questions). Left: 12 jobs fixed in part (3 high, 7 medium, 2 low); 99 jobs
      never started (2 medium, 97 low), 39 of which need a new plan; 76 findings of the third pass (21 medium,
      55 low; its high one and two of its medium ones were cured in 0.76.0); 54 candidates
      from other analyzers' manuals and from the standards; then a fresh audit that includes `dac/`. Each finding
      is run again on today's code before it is fixed or closed. It resumes on the owner's word
- [ ] The DAC design specification brought up to date (its errata folded in, and every design change since)
- [ ] 1.0.0, when the DAC feature is acceptable
- [ ] before 1.0.0: the branch `cont` merged in part, archived or deleted (the owner's call then)
- [ ] Potentiometer tracking (asked 13 December): a measurement of how well the two halves of a stereo volume
      control follow each other as it is turned: left less right vs attenuation, a tolerance, a verdict
- [ ] Dockable panels (asked 13 December): settings panels that pin beside the graph or move to a window of their own
- [ ] Each analyzer input judged by its own Probe / preamp gain (deferred by the owner, 20 December 2026, until
      nothing else is left in this backlog; see "Left from 0.42.0")
