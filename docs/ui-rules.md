# How the window is laid out and worded

These are the rules for every page, card, dialog and list of the window. They were decided on 22 December 2026. Read
them before you add a setting or a card, or change one. Each rule says where the code that carries it is, and whether
a test checks it. The names of settings and readings have a document of their own, [terminology.md](terminology.md).

The code: `app/ui/js/panels.js` draws the settings on every page and in the sequence editor's cards,
`app/ui/js/creator.js` the sequence editor's own fields, `app/ui/js/help.js` the popover of an (i), and
`app/ui/app.css` holds the layout. `app/ui/terms.json` is the list of names, with every explanation.

## Adding a setting

1. Add it to `app/settings.py`, and its name and explanation to `app/ui/terms.json`: at most 60 characters, a whole
   sentence. Where its choices need explaining, add a line for each under `choiceLines`.
2. In `panels.js`, add its row to a card with one of the builders:
   - `R.pick(group, key, label, choices, topic, under)` for a choice;
   - `R.inp(group, key, label, unit, topic, under, format)` for a number or a short text;
   - `R.area(group, key, label, topic)` for a long text;
   - `R.txt(label, text, colour, topic, under)` for something that is shown and cannot be set there.
3. `under` is `{fact, warn, bad}`: the figure worked out for the present values, a warning and a refusal. Leave out
   what does not apply. Never pass the explanation: the builder takes it from `terms.json`.
4. Choose neither segmented buttons nor a pulldown, and set no width: the builder and the style sheet do both.
5. Run `tests/test_ui_rules_text.py` and `tests/test_ui_rules_layout.py`. If the row stands only behind a combination of
   other settings, add that state to `DEEP` in `test_ui_rules_text.py`.

A card is `panel(title, topic, rows, chip)`. Give its title a sentence under `cards` in `terms.json`.

A row that no builder fits (the name of a copy, a list with buttons of its own) must still carry what the builders
write: the class `row`, a `row-label` with the (i) as its first part, and `fitAttr(…)` with the room that its control
needs, or `fitAttr('wide')` for a control that always takes the card's width. The sequence editor's own fields do the
same with the class `cr-f` and `data-fit`; `pick()` in `creator.js` draws a choice there.

## 1. Cards

- Every card has a title and one short sentence under it that says what the card is for. The sentence comes from `cards`
  in `terms.json`, and `panelHtml` draws it. *Checked by `test_ui_rules_text.py`.*
- The settings column of a measurement page is one stack of cards.

## 2. Rows

- **The label stands at the left of its control in a card at least 350 px wide**: 42 % for the label, 58 % for the
  control and every line under it. In a narrower card the label stands over the control. One rule, by the width of
  the card, so the settings column of a measurement page (333 px, or 305 px in a window 1280 px wide) keeps the label
  on top.
- A control that needs more room than 58 % takes the card's whole width under its label. So do a text area and a row
  with buttons of its own.
- A label that is too long for one line breaks between words, and its first line stays level with the control.

  Every card is a CSS container named `card`. A row says how much room its control needs in `data-fit`: a step of
  `QA.FITS` in `panels.js`, or `wide`. The style sheet has one `@container card` rule for each step, under "a settings
  row". If you change `QA.FITS`, change those rules with it; a test compares the two. The room is worked out from the
  widths of the font's characters (`QA.textPx`), so no row is measured after it is drawn.

- **Two to four choices are segmented buttons. Five or more are a pulldown.** `QA.choice` decides by the number of choices
  offered; the code that asks for the control never does. A setting whose number of choices depends on another
  setting changes form with it. Segmented buttons that do not fit on one line keep their words on two lines, or stand
  two by two, or one under the other. The tabs over a graph are not a setting, so the rule does not apply to them. The
  other exceptions, each with its reason, are in `EXEMPT` in `test_ui_rules_layout.py`.
- **A number's field is at most 200 px wide** (`--num-most` in the style sheet), and its unit stands inside the box, after
  the figure. The unit is not part of what is typed, and a screen reader hears it with the field.
- **Figures have digits of one width** (tabular numerals) everywhere. The style sheet sets this once, on `#app`.

*All of this rule is checked by `test_ui_rules_layout.py`.*

## 3. The text under a control

There are three kinds, and `under()` in `panels.js` keeps them apart:

- **An explanation** never changes. It is at most 60 characters and is shown while Show descriptions is on.
- **A fact** is worked out for the present values ("Plays 1999.88 Hz"). It is always shown, the result first. It
  wraps where it needs to and is never cut.
- **A warning or a refusal** is always shown whole, with its cause, and starts with ⚠ or ✗ as well as having a colour.
  A choice that is greyed out says why in words that need no pointer. In a pulldown, where an entry can show no
  reason, `R.pick` writes the reason under the control as a warning.

*Checked by `test_ui_rules_text.py`, on every page and in every state it can reach.*

## 4. The (i)

A click opens a popover beside the (i), and so do Return and Space. It holds the name, the explanation, a line for each
choice where the choices need one, and More, which opens the topic in the Guide. It closes with Esc, with a click
elsewhere and with a second click on the (i), and the keyboard goes back to the (i). Resting the pointer on the (i) for
300 ms opens it too. *Checked by `test_ui_rules_text.py`.*

## 5. Show descriptions

One switch for the whole window, on at first and remembered. It hides the explanations and the cards' sentences, and
nothing else. *Checked by `test_ui_rules_text.py`.*

## 6. Files and folders

A file or a folder is shown by its name, never by its path. Where a person may want the place itself, the link "Reveal
in Finder" stands under the name (`reveal()` in `panels.js`). The app opens only places that it knows: its projects
folder, the open project and the folder of sequences. *Checked by `test_ui_rules_layout.py`, except for the sequence
editor's header, which is not built yet.*

## 7. Words

- A label is a short noun phrase in ordinary English. No label ends in "…". *Checked by `test_ui_rules_layout.py`.*
- One thing has one name. Settings and readings have the names that the industry uses
  ([terminology.md](terminology.md)). *Checked by `test_terms.py`.*
- "Saved", never "kept". When something cannot be done, the sentence gives the cause.

## The hookup confirmation

The dialog that asks a person to compare the hookup with the bench is a safety check. No change of layout or wording
touches it: not its words, not its ticks, not when it is asked for. The settings that it shows under Test conditions
are drawn by the same builders, with `idPre` set to `hk-`; the builders then leave out `data-fit` and the width of a
number's field, and the style sheet keeps the digits of the dialog as they were.

## Decided, not built yet

- **Two stacks of cards** in the sequence editor and on the Project, Signal path and Analyzer pages, with related cards
  together, in place of rows that wait for their tallest card. An empty card is not shown, and a card that holds one
  fact becomes part of another.
- **A setting that is not at its default** has a tinted row with a blue bar at its left, and the line "Default 1.4 s ·
  Reset" under its control. A setting changed since the run on show keeps its own words and has an amber bar.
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
