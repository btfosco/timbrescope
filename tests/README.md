# tests/

The test suite, all on simulated hardware and without sound. [docs/testing.md](../docs/testing.md) explains the kinds of
test, what they need, which to run, and how a stored fixture is made again. This page lists what is in the folder
besides the tests.

- `test_<subject>.py` is a test file. `test_fix_<file>_<subject>.py` holds a fault that was corrected; the first part of
  the name is the file in which it was reported.
- `conftest.py` prepares every run: temporary folders, no audio layer, no Finder.

## Helpers

| For | Files |
|---|---|
| The window in Chrome | `browser.py` and `browser_drive.mjs` (start it and drive it), `settle.js` (wait until it is still), `window_project.py` (a project with one run of each analogue measurement) |
| Measuring the window | `layout_measure.js`; `rules_walk.js`, `rules_layout.js`, `rules_protection.js` (the rules in `docs/ui-rules.md`); `words_guard.js`; `a11y_tree.py` and `a11y_measure.js` (screen reader and keyboard) |
| Words and names | `terms_check.py`, `saved_words.py`, `name_positions.py`, `present_claims.py`, `sweep_figures.py` |
| Simulated hardware beyond `qa403/fake.py` | `late_analyzer.py` (loses frames), `idle_bench.py` (one input does not play), `response_player.py` (a player and a DAC), `quiet_trace.py` (records what the analyzer is given to play) |
| Comparison with earlier versions | `char_golden.py`, `peak_golden.py`, `as_0_59.py`, `older_sequence.py` |
| The right answer, worked out without the program | `loop_truth.py` (whether a feedback loop oscillates, and its margins) |
| Packaging | `pyproject_reader.py` |

## Stored data

All of it is in use, and all of it is frozen: a failing comparison means that a result moved.

| Path | What it is |
|---|---|
| `data/calibration_qa403.bin` | The calibration page of one QA403, 512 bytes as read over USB on 9 November 2026. `test_protocol.py` decodes it. |
| `data/char_golden_*.json`, `data/dac_peak_golden.json` | Results of fixed simulated runs, computed by an earlier version |
| `data/dac_hookup_0610.json`, `data/shared_input_noise_before.json`, `period_none_v070.json` | Other results of earlier versions. The number in a name is the version. |
| `fixtures/hookup_sheet.json`, `fixtures/hookup_ticks.json` | The hookup sheet and the sentences a person ticks. **The maintainer decides any change.** |
| `fixtures/ui_protection.json`, `fixtures/warnings_0_57_0.json` | The warnings and refusals of the settings. The same rule applies. |
| `fixtures/present/` | Saved runs of every page, and how earlier versions showed them, with the scripts that made them (`make_*.py`) |
| `fixtures/projects_0260/`, `fixtures/sequence_*`, `fixtures/*_fd63fee.json`, `fixtures/char036/` | Projects, sequences, settings and characterisations as earlier versions wrote them. They must stay readable. |
| `fixtures/live_tiles_0730.json.gz` | How version 0.73.0 drew the readings of Level & distortion in continuous mode |
| `fixtures/quiet_first_main.json`, `fixtures/settle/`, `fixtures/shown_names_cases.json` | What earlier versions played or wrote, and cases for the names |
