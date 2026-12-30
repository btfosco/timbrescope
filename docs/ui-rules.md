# How the window is laid out and worded

These are the rules for every page, card, dialog and list of the window. They were decided on 22 December 2026. Read
them before you add a setting or a card, or change one. Each rule says where the code that carries it is, and whether
a test checks it. The names of settings and readings have a document of their own, [terminology.md](terminology.md).

The code: `app/ui/js/panels.js` draws the settings on every page and in the sequence editor's cards,
`app/ui/js/creator.js` the sequence editor's own fields, `app/ui/js/help.js` the popover of an (i), and `app/ui/app.css`
holds the layout. `app/ui/terms.json` is the list of names, with every explanation. The window may use any feature that
the web view of macOS 13.3 (Safari 16.4) supports. That is the oldest macOS version that the app supports.

## Adding a setting

1. Add it to `app/settings.py`, and its name and explanation to `app/ui/terms.json`: at most 60 characters. Where its
   choices need explaining, add a line for each under `choiceLines`.
2. In `panels.js`, add its row to a card with one of the builders:
   - `R.pick(group, key, label, choices, topic, under)` for a choice;
   - `R.inp(group, key, label, unit, topic, under, format)` for a number or a short text;
   - `R.area(group, key, label, topic)` for a long text;
   - `R.txt(label, text, colour, topic, under)` for a value that is shown but cannot be changed there.
3. `under` is `{fact, warn, bad}`: the figure worked out for the present values, a warning and a refusal, each a text or
   a list of texts. Leave out what does not apply. Never pass the explanation: the builder takes it from `terms.json`.
4. If the setting can harm the device or the analyzer, or make a reading wrong, say so: under `risks` in the topic's
   entry in `app/ui/help.json`, and as a `warn` while the value that does it is chosen. Give a choice that is greyed out
   its reason as `off`. Add a probe for each to `tests/fixtures/ui_protection.json`.
5. Do not choose between segmented buttons and a pulldown, and do not set a width. The builder and the style sheet do this.
6. Run `tests/test_ui_rules_text.py`, `tests/test_ui_rules_layout.py` and `tests/test_ui_rules_protection.py`. If the
   row appears only with a certain combination of other settings, add that state to `DEEP` in `test_ui_rules_text.py`.

A card of settings is `panel(title, topic, rows, chip)`. Its sentence is the `hint` of the entry of that title in `terms.json`
(kind `panel`), or, where cards of one title differ, the one that `hintsByTopic` gives for its topic. Any other card has its
sentence under `cards` in the same file, drawn by `QA.cardLine(name)`.

A row that no builder fits (the name of a copy, a list with buttons of its own) must still carry what the builders
write: the class `row`, a `row-label` with the label's words first and the (i) after them, and `fitAttr(…)` with the room
that its control needs, or `fitAttr('wide')` for a control that always takes the card's width. The sequence editor's own fields do the
same with the class `cr-f` and `data-fit`; `pick()` in `creator.js` draws a choice there.

## 1. Cards

- Every card has a title and one short sentence under it that says what the card is for. *Checked for the cards of settings
  by `test_ui_rules_text.py`; not for the others.*
- The settings column of a measurement page is one stack of cards. On DAC: device and path, Noise modulation, Out-of-band tests,
  Low-level signals and J-test & jitter, the cards stand in two stacks only while the settings are under the results (a narrow
  window, or one with the Guide open), and in one stack where they are beside the results or in the strip over them. On the last four,
  Signal source is at the left and everything else at the right. *Checked for these four by `test_ui_rules_phase3_d.py`.*
- **The cards of the Project, Signal path and Analyzer pages, and of the five DAC pages above, stand in two stacks**, built as those of the sequence
  editor (below). `STACKS` in `panels.js` lists, for each page, the titles of the cards in the left stack and of any card
  above both stacks (Wiring, which describes the whole signal path). Every other card is at the right, and the order in a stack is the page's
  own. A closed line of settings that a run does not use ("Not used with DSD: Test") is always at the right, so no card changes sides when
  one of them is folded into it. A new card goes to the shorter stack. *Checked by `test_ui_rules_phase3_e.py`.*
- **The sequence editor's cards stand in two stacks**, each a column of its own, so that no card waits for a taller one beside
  it: what is played and its format at the left; the acquisition, the analysis and the other cards at the right. What
  comes from the project stands over both. `stacksOf()` in `panels.js` places them by the card's title: the lists `LEFT` and
  `RIGHT` give the side and the order, and a title that is in neither goes to the right. `BESIDE` names, for a measurement, the
  cards that stand at the left as well (the input and the bandwidth of Level & distortion), so that the two stacks are near one
  height as a step is opened. A card's stack depends only on the measurement and the card's title, never on which other
  cards are shown, so no card changes its stack while the editor is open. A new card goes to the shorter stack of its
  measurement. A card is at least 350 px wide at 1440 and 1280; where two of that width do not fit (a CSS container
  named `step`), there is one stack.
- **Result cards stand in stacks: each card is as tall as what it holds, and directly under the one above it.** As many stacks as fit stand
  side by side and start on one line. They may end at different heights. The first card goes into the first stack, the second into the
  second, and so on, then the first stack again, so the first row reads in the order that the button Cards gives them. The keyboard and a
  screen reader keep that order. Cards are never stretched to match their neighbours. The footer (the status and Detail) is the last line
  of a card. The one exception is the button Shown, which goes under it when four narrow cards are in a row and Cards is open. A channel's
  second figure, such as the volts beside a level, stands on the channel's line, and goes under it only where the card is too narrow for both. A
  note on the figures ("15 % of the noise") always stands between them and the footer. Four cards are in one row where every figure fits,
  else two by two. `cardHtml()` and `cardsStack()` in `present.js` draw and place every result card. *Checked by
  `test_result_cards_browser.py`.*
- **Result layout** gives the results a second form, the ledger: one result per row, in the cards' order, with the
  columns Result, Left / Both, Right and Status. The link Detail ends the row and has no heading. It is a preference
  of the app (`resultLayout` in `GET /state`), set under the button Cards, and it applies to every measurement page.
  Stacked columns is the default. Both forms are drawn by `cardHtml()` from the same pieces, so every word, figure,
  state, hover text and link is the same in both; add new card text there, never to one form alone.
  - On Level & distortion in continuous mode, held after Stop and before the first run, the ledger shows the cards of
    a run as rows, with distortion in dB and percent and without the supplementary live cards. The Distortion unit
    setting has no effect there. Stacked columns shows the page's live cards there, as `tiles.js` has always drawn
    them. *Checked by `test_live_tiles_0730_browser.py`.*
  - Each figure is under the heading of its channel, whatever order the run's record has. One figure for both channels
    spans both columns. If only the right channel has a figure, it is under Right. A figure that belongs to no single
    channel (a direction, R−L, a count) spans both columns. Several such figures are side by side, from the left. If
    the page has its own column headings ("L over R", "R, the reference"), the ledger uses them. If every result is
    measured in two directions, the headings are the directions.
  - The numbers are left-aligned, whatever the width of the channel mark before them. Notes are directly under the
    figures, with the same alignment.
  - Status has the verdict and the standing. If both have the same words ("Not judged"), they appear once. A row that
    fails its limit has a red bar at its left and its limit in red.
  - The columns' widths come from the width of the results' area, never from what a row holds. Under 760 px the name,
    the status and Detail are on one line, the figures under them, and the heading line is left out. At 760 px and
    wider, two of the longest figures fit beside a name. The area is narrower than the window: with the settings
    beside the results it is about 685 px at 1280, and with the Guide open 503 px at 1150.
  - *Checked by `test_result_ledger_browser.py` and `test_result_layout_live_browser.py`.*
- A card without a control is not drawn. A card that would hold one read-only fact is a line of the card From project.
  *Checked by `test_ui_rules_pattern.py`.* On a page, such a fact is a line of the card that it belongs to. For example,
  when a DAC plays a Stepped level sweep, the line Levels is under Format in the Signal source card. The card Hookup checks on
  the Project page is the one exception (the owner's decision of 13 December 2026).

## 2. Rows

- **The label stands at the left of its control in a card at least 350 px wide**: 42 % for the label, 58 % for the
  control and every line under it. In a narrower card the label stands over the control. One rule, by the width of
  the card, so the settings column of a measurement page (333 px, or 305 px in a window 1280 px wide) keeps the label
  on top.
- A control that needs more room than 58 % takes the card's whole width under its label. So do a text area and a row
  with buttons of its own.
- A label that is too long for one line breaks between words, and its first line stays level with the control. A name with
  no space in it (a device's, a sequence's) breaks where its column ends.

  The four kinds of card (`.panel`, `.cr-sec`, `.cr-box` and `.cr-level`) are CSS containers named `card`, each with 14 px
  and a border at either side, so one figure holds for all four: 320 px inside is a card of 350. A row says how much room
  its control needs in `data-fit`: a step of `QA.FITS` in `panels.js`, or `wide`. The style sheet has, for each step, an
  `@container card` rule that puts the label at the left, and another that puts segmented buttons on one line. If you
  change `QA.FITS`, change those rules with it; a test compares the two. The room is worked out from the widths of the
  font's characters (`QA.textPx`), so no row is measured after it is drawn.

- **Two to four choices are segmented buttons. Five or more are a pulldown.** `QA.choice` decides by the number of choices
  offered; the code that asks for the control never does. A segmented button has only a short name ("64k", "Both tones, RMS").
  The line under the control gives the details of the selected choice. (A setting that a step may take from the project is a
  pulldown whatever the number: rule 7.) A setting whose number of choices depends on another setting changes form with it.
  The words of a button always stand inside it, on one line where they can. The buttons are equally wide where each label then fits
  on one line. Otherwise each is as wide as its label needs ("None" narrow, "Resampled or converted" wide). Labels take two lines only
  if they do not all fit on one. All the buttons then have the height of the tallest. Where that is too
  narrow as well, the buttons stand two by two, or one under the other. *Checked by `test_segments_browser.py`.* The tabs over a graph
  are not a setting, so the rule does not apply to them. The other exceptions, each with its reason, are in `EXEMPT` in
  `test_ui_rules_layout.py`.
- **Both forms do the same.** Clicking the choice that is already selected does nothing, as in a pulldown, unless its
  last write was refused. The builder compares a press with the last value requested, not with what is drawn. In the
  sequence editor a value that the step takes from the project or from the app's defaults is only shown, and a press
  writes it into the step. A pulldown whose stored value is not among its choices shows that value as an entry that
  is selected and can't be chosen again, so every choice offered is a change. This includes the entry Project (rule 7).
  A value of the project's that is not among them has no such entry: the entry Project says it. Every choice is written
  by `QA.writeChoice` (`main.js`), or by the sequence editor's own writer. A choice that changes form keeps the
  keyboard, and an entry that is no longer offered is never sent: the window finds the choice again by `data-ck`, which
  `QA.choice` writes. *Checked by `test_ui_rules_protection.py`.*
- **A number's field is at most 200 px wide** (`--num-most` in the style sheet; 150 px beside its label in a card under 430 px,
  where the column is hardly wider than the field and the unit would stand far from the figure). DC offset on Low-level signals is the
  one exception: its field is 200 px there too, so that its unit, "of full scale", stays on one line. A field's unit stands inside the box, after
  the figure. The unit is not part of what is typed, and a screen reader hears it once: with the field's name where the name
  has it ("Generator level (Vpp)"), else after it. The sequence editor's own fields do the same by hand, in `creator.js`.
- The levels in the sheet Characterise this analyzer are cards, not segmented buttons: each card shows the figures for its
  level, and the choice is based on them. A row in a sheet follows the rules above; put it in a container named `card`, as Make a report does (`.rs-card`).
  *Checked by `test_ui_rules_last.py`.*
- **Figures have digits of one width** (tabular numerals). The style sheet sets this once, on `#app`; the hookup sheet keeps
  its own.

*`test_ui_rules_layout.py` checks this on the settings of every page and in the sequence editor, in the states that
`tests/rules_walk.js` draws. It does not look at the projects list, the dialogs or the cards under a graph.*

## 3. The text under a control

There are three kinds, and `under()` in `panels.js` keeps them apart:

- **An explanation** never changes. It is at most 60 characters and is shown while Show descriptions is on. Never let it
  say more than the program does.
- **A fact** is worked out for the present values ("Plays 1999.88 Hz"). It is always shown, the result first. It
  wraps where it needs to and is never cut. What cannot be done, with its cause, and what the program does by itself (a step that
  it moves, a file that it replaces) are facts, never explanations. Some facts come from the app's plan of the next
  run, such as the volts of a DC offset (`plan` instead of `fact`). Such a fact is hidden while a change to a setting that the plan uses is
  being applied. Its space stays reserved.
- **A warning or a refusal** is always shown whole, with its cause, and starts with ⚠ or ✗ as well as having a colour.
  A choice with `off` is greyed out, and `R.pick` writes the reason under the control, in both forms: as a fact while
  the choice is only unavailable, and as a warning when it is the one in use. Give `off` to the stored value too where a
  run would refuse it (`avgOpts` does). (Where the entry's own name gives the cause, "20 Hz – 80 kHz (192 kHz)", nothing
  more is written.)

What a setting can do to the device, to the analyzer or to a reading is not an explanation. It is a warning under the control
while the value that does it is chosen, and it is in the (i)'s popover before anything else. It is never only in a
popover, a hover text or an explanation, which can be hidden. Two warnings stay in view when their card is folded (`stays` in
`panel()`): the warning on Signal source that a page does not support DSD, with its button to the DAC page, and the DC warning on the
Offsets card of Low-level signals.

A warning or a refusal keeps its words, those of version 0.57.0, unless they no longer match what the program does:
`tests/fixtures/warnings_0_57_0.json` holds them all, and the test lists each exception with its reason.

*`test_ui_rules_text.py` checks how the texts are drawn, in the states it reaches. `test_ui_rules_protection.py` checks that
each warning, refusal and risk in `tests/fixtures/ui_protection.json` is in its place: a new one has to be added there. It also
holds every warning and refusal of 0.57.0 to its words.*

## 4. The (i)

A click opens a popover beside the (i), and so do Return and Space. It holds the name, the explanation, what to know before
the setting is changed (`risks` in `help.json`, always whole), then a line for each choice where the choices need one, or
the topic's paragraph about the setting, and More, which opens the topic in the Guide. It closes with Esc, with a click
elsewhere, with a second click on the (i) and when a dialog opens over it. Opened from the keyboard, it takes the keyboard
and gives it back to the (i). The paragraph follows the explanation above it. It says what to choose and never repeats the
explanation. Resting the pointer on the (i) for 300 ms opens it too. *Checked by `test_ui_rules_text.py`
and `test_ui_rules_protection.py`.*

## 5. Show descriptions

One switch for the whole window, on by default and remembered. It is above the settings on every page, and at the head of the
step's settings in the sequence editor. It hides the explanations and the cards' sentences, and nothing else. *Checked by `test_ui_rules_text.py`.*

## 6. A setting that is not at its default, and one changed since the run

Two meanings, two colours, each with a bar at the left of the row and words under the control:

- **Blue: the setting is not at its default.** The line under the control reads "Default 1.4 s · Reset", the default muted and
  written as the control writes it. If the control's usual number of digits would show a different value, the default is written
  with as many digits as it needs ("Default 10.04 dBrG"), and a value that would look the same as its default is shown with
  all its digits. It is a fact, so
  it is always shown. The line names the value that Reset stores. If a default depends on another setting (`DEFAULT_WHEN` in
  `app/settings.py`), it names the default that matches that setting. Examples are the window of a sweep from an external source and a
  list of levels in volts. A list of numbers is compared by its numbers, however it was typed (`isAt()`). `ownOf()` in
  `panels.js` says whether a row is marked,
  `ownLine()` draws the line, and `R.pick` and `R.inp` ask both, so a new setting has the mark without doing anything.
  The app refuses some defaults if another setting has certain values; `QA.resetGuard()` in `core.js` lists them, and the pages and
  the sequence editor both ask it. Burst period, whose default is 1000 cycles, must be longer than Burst length: while the app would
  refuse the default, the line names it without Reset, and Reset card resets both. A file, a noise and Off (listen only) have no
  frequency, so a frequency that is too high for a tone at this sample rate can be set without being shown. The reset of the waveform
  or of the generator signal then resets the frequency too, and the line says so ("Default Sine at 1000 Hz · Reset").
- **Amber: the setting was changed since the run on show.** The row keeps its tag and its line with both values and Undo
  (`wasLine()`). A row that is both is amber and has both lines, the run's first.

In a closed line of settings that no run of the project reads ("Not used with DSD", "Settings a DAC run does not take", "Not used on a
DAC project"), a setting has no mark, no Default line, no Reset and no Reset card. The line "Not used by the DAC
check" on DAC: device and path is different. Generator level and Sequence formats are read by the runs of other pages and by sequences,
and are set there, so they keep their mark. *Checked by `test_ui_rules_phase3_d.py`.*

A row has one bar. A field inside another setting's row (`nest()`, the number of points of a sweep) has none of its own where that
row is marked, but keeps its line with its own Reset.

The blue mark is on in the sequence editor and on the pages listed in `MARKS_DEFAULT` in `panels.js`. **To add a page**, put
its id in that list, and add it to the pages of `test_the_mark_is_on_for_the_pages_listed_alone`. A page marks the settings that
Reset card resets. It does not mark a setting that only affects how a result is shown (kind `view`). The default comes
from `QA.defaultIn()` in `core.js`, and the app's own `default_in()` decides what Reset stores: the default that matches the
settings in force when the reset is applied, after all earlier changes. On most pages, if Reset would move one end of a range
past the other, the app refuses it and gives the cause, as it does for a typed value. On Noise & hum,
IMD, Crosstalk sweep, CMRR and Output & input impedance the line then has no Reset and says what to change first ("Default 7000 Hz ·
Change Lower tone frequency first"); Reset card resets both ends. The line of Second load names its default without Reset while the
first load is the same ("Default 4 Ω · The same as the first load"), because no run can use two equal loads, and Reset card leaves
that setting out. On DAC: device and path, a default that the app would refuse has no Reset. The line names every setting to change and
its limit, even if that setting is on another page or hidden ("Default 48 kHz · To reset, lower Upper band-edge frequency to 24000 Hz
or less, and Stop frequency on the Stepped frequency sweep page to below 23520 Hz"). The rules are in `dacStops()` in
`core.js`; if you add one to `check_consistency` in `app/settings.py` that looks at a setting of the group `dac`, add it there too: a test
compares the two. Reset card resets every setting whose default the app accepts, all in one change (`QA.cardResets()`). What it
leaves out is named, with the reason, in the hover text of its button and in the message after the reset. The Project,
Signal path and Analyzer pages have no Reset card, and so no blue mark.

*Checked by `test_ui_rules_pattern.py`, and setting by setting by the `test_ui_rules_phase3_` file of each group of pages.*

## 7. What a step takes from the project

- **A setting that a step may change is a pulldown whose first entry takes the project's value**: "Project · 48 kHz", or "Step 1 ·
  48 kHz" where an earlier step of the sequence sets it. Any other entry states its value in the step, the one that equals the
  project's too. Then the line under the control reads "Set in this step · Use project". A typed setting has the entries Project
  and Other value; the second opens its field, and nothing is set until something is typed: left empty, the pulldown goes back to
  Project. What is typed is never read as one of the entries. The list of these settings is the program's own (`PROJECT_OWN` in `app/recipes.py`,
  given to the window by `GET /schema`).
- **A setting that a step can never change is a line of the card From project**: `NOT_IN_STEPS` in `app/recipes.py`, and the wiring,
  the device and the analyzer's sample rate (`projectFacts` in `creator.js`). `crFixed()` in `panels.js` takes the row out of its
  card.
- **The values follow the project** while the editor is open (`follow()` in `creator.js`), and none of them is saved in
  the step.
- **What a run may play is always in the step's cards.** A step takes its Signal source from itself, a step before it or the project,
  and in a run of several rounds from a step after it too; a step that is turned off sets nothing. `may_play` in `app/recipes.py` and
  `C.mayPlay` in `creator.js` work out from every choice of steps whether a step may play the analyzer's generator and whether it may
  play through a DAC; one test holds both to one table. Where only one is possible, only that one's settings are shown. Where both
  are, both are shown: a line at the top of the step gives the reason, and each card starts with a fact that says when it is used
  (`routeOf()` in `panels.js`). If you add a setting that a DAC run reads from the measurement's own page, add it to `dacTakes()` too.
- **A setting is hidden only if it never has an effect in the step, whichever other steps run.** An example is the
  generator level in dBV in a step that always runs with a DAC. What is hidden stays in the file through every reset, is
  not under Modified settings, and no figure is worked out from it.
- **A value worked out when the step runs shows a figure only if the run is sure to play it.** Otherwise the field has a dash and the
  line under it the reason (`_known_before` in `app/controller.py`), and Make it a plain value opens the field for a typed figure. The
  figure that it saves is never above the one shown.

*Checked by `test_ui_rules_pattern.py` and `test_ui_rules_pattern_fix.py`.*

## 8. Headers and resets

- The sequence editor's header has the title, the badge Draft or Unsaved, and no path. The step's header is one row.
- **Before the step runs** is one line while it holds nothing. It opens by itself when it holds something, and stays open while
  something in it is wrong (`beforeOpen()` in `creator.js`). A step whose file sets the wiring says so in the line.
- **Pass or fail** is a note beside the heading of the step's settings until the step has a limit; then it is a bar
  (`limitOpen()`). The note tells three states apart: never graded; graded by the project's limit, or not while Limits is off; its own
  figure (the bar). It gives the project's figure only where a run is sure to use it (`projectLimit` in the answer of
  `POST /recipes/check`), in the limit's own unit. Opening the bar changes nothing.
- **The names of resets**: "Reset" for one setting, under its control; "Reset card" at the right of the card's header; "Reset step"
  at the right of the header of the step's settings; "Reset all" beside Modified settings, for everything that the list names. Each
  is a link, never a filled button. Reset step resets every setting that the step's cards show, the DAC's included, and leaves
  the limit, the load and the instruction. On a page, a Reset is queued with the other changes (`QA.resetKeys`). Undo is
  different: it restores the value that the run had. Reset all needs two clicks, and removes only what the first one
  showed: any change to the list in between makes the second click a first one.
- **The window sends one change of the settings at a time**, in the order they were made (`inTurn()` in `core.js`),
  because the app answers in threads. A start, a saved preset, an export, and a new, opened, copied or closed project
  take their turn in the same queue. The next request is sent when the one before it is answered, has failed, or has had
  30 s (`QA.TURN_MS`). The export of a project waits for its turn but holds up nothing, because it can take minutes and
  changes no setting. A Stop never waits, and it removes every start that has not been sent. If a change fails or is not
  answered in time, everything behind it except other changes is not sent, and the line at the foot of the window gives
  the reason. If the answer comes later, the window reads the state again. Add a new request to the lists there:
  `CHANGES` if it changes the settings, `AFTER` and `STARTS` if it starts something, `STOPS` if it stops something.
  *Checked by `test_ui_rules_pattern_fix.py`.*
- **One filled button** in every window and sheet, and on the start page: the main action, such as Save the sequence, Make the report
  or Create the project. Every other button is plain. A button that deletes is plain with red text. While a
  characterisation waits for the person, the start page’s main action is the button that continues it, and Create the project is
  plain. The Stop in the bar is not the page’s main action, and it is always filled while something runs. A choice made in
  segmented buttons is filled too, but it is a choice and not a button. There are two exceptions. The hookup confirmation is a safety
  check, and its form does not change. The Test sequences page is a page and not a window: each card has its own Run.
  *Checked by `test_ui_rules_last.py`.*

*Checked by `test_ui_rules_pattern.py`.*

## 9. Lists of changes

One form: "Generator frequency: 2000 Hz (Default: 1000 Hz)" under a heading for each step, the bracket muted. A row never
repeats what its heading says. The bracket names what Reset all puts back: "(Project: 96 kHz)" or "(Step 1: 96 kHz)" for a setting that
the step sets in place of the project's, which is listed whatever its value, and "(Default: project limit)" for a limit. The words are the program's (`summary_row` in `app/recipes.py`). *Checked by
`test_ui_rules_pattern.py`.*

## 10. Files and folders

A file or a folder is shown by its name, never by its path. Where a line names two files of the same name, each is given
from the folder in which they differ: “A/tone.wav” (`QA.fileWords()`). Where a person may want to open the location, the
link "Reveal in Finder" is under the name (`reveal()` in `panels.js`). The app opens only these locations: its projects
folder, the open project and the folder of sequences. Two places still show a path: the field File on Signal generator,
where the path is what is typed, and the hover text of a project in a list.
*`test_ui_rules_layout.py` checks the text of the measurement and settings pages.*

## 11. Words

- A label is a short noun phrase in ordinary English. No label ends in "…". *Checked by `test_ui_rules_layout.py`.*
- One thing has one name. Settings and readings have the names that the industry uses
  ([terminology.md](terminology.md)). *Checked by `test_terms.py`.*
- "Saved", never "kept". When something cannot be done, the sentence gives the cause.

## The hookup confirmation

The dialog that asks a person to compare the hookup with the bench is a safety check. Layout and wording changes never
apply to it: its words, its ticks and when it appears stay the same. It is as it was in version 0.57.0, with one
exception: before a sequence, the text above the ticks now describes only the steps that will run (the owner's decision).
A sequence can be confirmed only when that description is on the sheet. Confirm and run is disabled, and one line above
the ticks says why, in three cases: the app is still working out the description, it could not work it out, or the run
would certainly be refused or stop. The settings
that it shows under Test conditions are drawn by the same builders with `idPre` set to `hk-`; the builders then write
the texts of that version (`SHEET_HINT` in `panels.js`), and leave out `data-fit`, `data-ck` and the width of a number's
field. Its (i)s (`QA.sheetInfo`) open their topic in the dialog itself, never a popover, and none of the rules above
applies to it.
*`test_hookup_sheet.py` compares its markup with the one of 0.57.0; `test_hookup_sheet_steps_that_run.py` checks that
the text before a sequence matches what the run does, and that the tick sentences have not changed; `test_ui_rules_protection.py` checks that no popover
stands over it.*

## Decided, not built yet

Nothing at present.
