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
- The settings column of a measurement page is one stack of cards.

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
  offered; the code that asks for the control never does. A setting whose number of choices depends on another
  setting changes form with it. Segmented buttons that do not fit on one line keep their words on two lines, or stand
  two by two, or one under the other. The tabs over a graph are not a setting, so the rule does not apply to them. The
  other exceptions, each with its reason, are in `EXEMPT` in `test_ui_rules_layout.py`.
- **Both forms do the same.** Clicking the choice that is already selected does nothing, as in a pulldown, unless its
  last write was refused. The builder compares a press with the last value requested, not with what is drawn. In the
  sequence editor a value that the step takes from the project or from the app's defaults is only shown, and a press
  writes it into the step. A pulldown whose stored value is not among its choices shows that value as an entry that
  cannot be chosen, so that every choice offered is a change. Every choice is written by `QA.writeChoice` (`main.js`),
  or by the sequence editor's own writer. A choice that changes form keeps the keyboard, and an entry that is no longer
  offered is never sent: the window finds the choice again by `data-ck`, which `QA.choice` writes. *Checked by
  `test_ui_rules_protection.py`.*
- **A number's field is at most 200 px wide** (`--num-most` in the style sheet), and its unit stands inside the box, after
  the figure. The unit is not part of what is typed, and a screen reader hears it once: with the field's name where the name
  has it ("Generator level (Vpp)"), else after it. The sequence editor's own fields do the same by hand, in `creator.js`.
- **Figures have digits of one width** (tabular numerals). The style sheet sets this once, on `#app`; the hookup sheet keeps
  its own.

*`test_ui_rules_layout.py` checks this on the settings of every page and in the sequence editor, in the states that
`tests/rules_walk.js` draws. It does not look at the projects list, the dialogs or the cards under a graph.*

## 3. The text under a control

There are three kinds, and `under()` in `panels.js` keeps them apart:

- **An explanation** never changes. It is at most 60 characters and is shown while Show descriptions is on. Never let it
  say more than the program does.
- **A fact** is worked out for the present values ("Plays 1999.88 Hz"). It is always shown, the result first. It
  wraps where it needs to and is never cut.
- **A warning or a refusal** is always shown whole, with its cause, and starts with ⚠ or ✗ as well as having a colour.
  A choice with `off` is greyed out, and `R.pick` writes the reason under the control as a warning, in both forms. (Where
  the entry's own name gives the cause, "20 Hz – 80 kHz (192 kHz)", nothing more is written.)

What a setting can do to the device, to the analyzer or to a reading is not an explanation. It is a warning under the control
while the value that does it is chosen, and it is in the (i)'s popover before anything else. It is never only in a
popover, a hover text or an explanation, which can be hidden.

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
and gives it back to the (i). Resting the pointer on the (i) for 300 ms opens it too. *Checked by `test_ui_rules_text.py`
and `test_ui_rules_protection.py`.*

## 5. Show descriptions

One switch for the whole window, on by default and remembered. It hides the explanations and the cards' sentences, and
nothing else. *Checked by `test_ui_rules_text.py`.*

## 6. Files and folders

A file or a folder is shown by its name, never by its path. Where a person may want to open the location, the link "Reveal
in Finder" stands under the name (`reveal()` in `panels.js`). The app opens only these locations: its projects
folder, the open project and the folder of sequences. Three places still show a path: the header of the sequence editor,
until its new header is built; the field File on Signal generator, where the path is what is typed; and the hover text of a
project in a list. *`test_ui_rules_layout.py` checks the text of the measurement and settings pages.*

## 7. Words

- A label is a short noun phrase in ordinary English. No label ends in "…". *Checked by `test_ui_rules_layout.py`.*
- One thing has one name. Settings and readings have the names that the industry uses
  ([terminology.md](terminology.md)). *Checked by `test_terms.py`.*
- "Saved", never "kept". When something cannot be done, the sentence gives the cause.

## The hookup confirmation

The dialog that asks a person to compare the hookup with the bench is a safety check. Layout and wording changes never
apply to it: its words, its ticks and when it appears stay the same. It is as it was in version 0.57.0. The settings
that it shows under Test conditions are drawn by the same builders with `idPre` set to `hk-`; the builders then write
the texts of that version (`SHEET_HINT` in `panels.js`), and leave out `data-fit`, `data-ck` and the width of a number's
field. Its (i)s (`QA.sheetInfo`) open their topic in the dialog itself, never a popover, and none of the rules above
applies to it.
*`test_hookup_sheet.py` compares its markup with the one of 0.57.0; `test_ui_rules_protection.py` checks that no popover
stands over it.*

## Decided, not built yet

- **Two stacks of cards** in the sequence editor and on the Project, Signal path and Analyzer pages, with related cards
  together, in place of rows that wait for their tallest card. An empty card is not shown, and a card that holds one
  fact becomes part of another.
- **A setting that is not at its default** has a tinted row with a blue bar at its left, and the line "Default 1.4 s ·
  Reset" under its control. A setting changed since the run shown keeps its own words and has an amber bar.
- **What a step takes from the project.** A setting that a step may change is a pulldown that starts with "Project ·
  48 kHz". Once the step has its own value, the line under it reads "Set in this step · Use project". A setting that a
  step cannot change is a line in one block, "From project".
- **Headers.** The sequence editor's header has the title and a badge ("Draft", "Unsaved"), with no path. The step's
  header is one row. "Before the step runs" is one line while it is empty. "Pass or fail" is a quiet note until the
  step has a limit.
- **The names of resets**: "Reset" for one setting, "Reset card", "Reset step", and "Reset all" for everything under
  Modified settings. Each is a link at the right of its header.
- **Lists of changes** in one form: "Generator frequency: 2000 Hz (Default: 1000 Hz)" under a heading for each step.
- **One primary button** in each window.
