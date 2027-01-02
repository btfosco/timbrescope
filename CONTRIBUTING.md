# Contributing to Timbrescope

This file is the entry point for a contributor, and for an assistant that works for one. It says how to start, which
rules hold, what to run, and what a change must show to be accepted.

## Start here

Timbrescope is a Mac app that measures audio equipment with the QuantAsylum QA403 audio analyzer. It talks to the
analyzer directly over USB, plays test signals, records the answer and works out the results. Its window is one client
of a local HTTP API, which scripts can use too.

Read in this order:

1. This file.
2. [docs/README.md](docs/README.md): what each document holds, and which one answers which question.
3. [docs/architecture.md](docs/architecture.md): how the program is built.
4. [docs/testing.md](docs/testing.md): the checks, and which change needs which.

**Work in demo mode.** `python -m app --demo` uses a simulated analyzer. Nothing in this file needs a real one, except
the evidence for a change to the driver.

## Before you write code

### Agree the scope

Before a large change, open a GitHub issue. Say what you want to change and why, and agree on it before you write the
code. A new analyzer model, a new measurement and a change to a saved format are large changes.

Look first whether it is planned already: [docs/plan.md](docs/plan.md) has the order of the coming releases, and
[docs/backlog.md](docs/backlog.md) everything that is open.

### Terms

1. **Timbrescope has no licence.** All rights in its own code and documents are reserved by its authors. Being able to
   read the repository gives no right to copy, change or redistribute it, apart from what GitHub's terms allow on
   GitHub itself.
2. So agree the terms with the maintainer in the issue before you write code: what you may do with the code to prepare
   your change, and on what terms the maintainer may use what you contribute. Nothing is merged without that agreement.
3. In the pull request, state that you wrote the change or have the right to submit it, and that nothing in it was
   copied from a project whose licence does not allow it.
4. If you want to be named, add your name to [NOTICE.md](NOTICE.md) in the same pull request.
5. You test on your own analyzer at your own risk. There is no warranty of any kind.
6. The maintainer may choose a licence later, and other terms for later contributions.

## Set up

Install as the [README](README.md#install) says, with both extras (`".[app,dev]"`). Use the Python 3.13 that it names:
the program needs Python 3.12 or later, and the install fails with an older version.

The release check needs more than the app does:

| Also needed | Without it |
|---|---|
| Google Chrome, and a Node that has `WebSocket` and `fetch` built in | Without Chrome or Node, the tests that measure the window as drawn are skipped (`tests/browser.py`), one test file fails (`tests/test_figs.py`), and the release check fails. |
| A C compiler | The tests of the compiled library are skipped (`tests/conftest.py`), and the release check fails. Homebrew's installation brings a compiler. |
| macOS | The tests that run the window's scripts are skipped, and the release check fails. |

The app keeps its settings and logs in `~/.timbrescope` and its projects in `~/Documents/Timbrescope`, in demo mode
too. `--projects-dir <folder>` chooses another folder for projects. Only one Timbrescope runs at a time, so quit yours
before you start a demo from a script.

## House rules

Each rule has a reason and the file that states or enforces it. "Maintainer's rule" means that no code enforces it.

### Hardware

- **Write only registers that the vendor has published.** An unknown write can change or damage a unit in a way nobody
  can undo. `PUBLISHED_REGISTERS` in `qa403/protocol.py` lists them, `pack_write` refuses every other, and
  `tests/test_analyzer.py` checks that 7 and 0x0F are refused. Do not add a register to the list to try it.
- **Never enter the firmware-update mode.** A failed update can leave a unit unusable. Register 0x0F leads there
  ([docs/protocol.md](docs/protocol.md#identity)).
- **A fact about a register needs a source.** Either it was published, or it is a recorded observation, with its source
  key in [docs/protocol.md](docs/protocol.md). "It seems to work" is not a source. No experiment writes an unpublished
  register on a real unit.
- **Hardware scripts are run by a person at the bench.** Some scripts in `scripts/` open the analyzer as soon as they
  are run; `scripts/hw_check.py` is one. Read them; do not run them
  ([docs/testing.md](docs/testing.md#checks-on-a-real-analyzer)).

### Safety limits

- **A change never loosens a limit, raises a ceiling or removes a refusal** (maintainer's rule). This covers the
  resting state, the output ceiling, the input limit, the refused levels and sweeps, the rule that 384 kHz only
  captures, and the stop after an overload. They protect the analyzer, the device and the person. The
  [README](README.md#safety) states them, and
  [docs/architecture.md](docs/architecture.md#where-safety-is-enforced) says which code holds them.
- If you believe that a limit is wrong, open an issue. The maintainer decides before any code changes.

### The hookup confirmation

- **Only a person at the bench confirms what is wired to what.** The software cannot see the cables. A script or an
  assistant never invents a confirmation for a real analyzer
  ([docs/api.md](docs/api.md#safety-what-a-script-may-and-may-not-do)). In demo mode nothing is wired, so a script may
  confirm; first check that the app it reached is the demo.
- **The sentences a person ticks, when the sheet appears, and what a run needs are the maintainer's to change**
  ([docs/ui-rules.md](docs/ui-rules.md#the-hookup-confirmation)). `tests/test_hookup_sheet.py`,
  `tests/test_hookup_sheet_steps_that_run.py` and `tests/test_ui_rules_protection.py` freeze them, with
  `hookup_sheet.json`, `hookup_ticks.json`, `ui_protection.json` and `warnings_0_57_0.json` in `tests/fixtures/`. If
  one of these tests fails, change your code, not the fixture.

### Tests

- **Tests never touch hardware and never play a sound.** They run on the simulated analyzer, with the audio layer off
  (`TIMBRESCOPE_AUDIO_LAYER=off` in `tests/conftest.py`) or replaced by a stand-in.
- **Do not weaken, skip or delete a test to make a change pass.** The expected skips are listed in
  `scripts/check_expected_skips.txt`.

### What is never committed

Maintainer's rule, except where a file is named. The repository's history cannot be cleaned easily.

- An analyzer's serial number.
- Recordings, reports or window pictures made on a real analyzer. Evidence from a bench goes in as a text summary,
  without the serial number.
- A personal path or name. `tests/test_fix_scripts-app_api_check_paths.py` looks for them in `captures/`. Your own name
  as the author of a commit or in `NOTICE.md` is not meant.
- The compiled library (`dac/native/__init__.py`).
- The text of a standard (`NOTICE.md`).

Two things in the repository are older than this rule. `captures/` holds recordings and pictures of November 2026
([captures/README.md](captures/README.md)). `tests/data/calibration_qa403.bin` is the calibration page of one QA403,
which `tests/test_protocol.py` decodes. They are history: add no new ones.

### Other people's work

- The USB protocol follows the vendor's published code; [NOTICE.md](NOTICE.md) has its licence. Add a notice for
  anything new.
- Copy nothing from a project that has no licence, or whose licence does not allow it. From such a project take facts
  and methods only, and name it as the source. You state in the pull request that you kept to this.
- Cite standards by clause. Do not quote them at length. The standards are not in the repository
  ([docs/README.md](docs/README.md#what-is-not-in-the-repository)).

### Words in the window

- Read [docs/ui-rules.md](docs/ui-rules.md) and [docs/terminology.md](docs/terminology.md) before you add a text.
- Use the industry's term. Write "saved", never "kept". A refusal says its cause. Show no internal code, clause number
  or file path.
- Say the same fact in the same way everywhere: in the window, the help, the API and the documents. Where two places
  differ, correct the one that is wrong (maintainer's rule).
- British spelling, except "analyzer".
- `tests/test_terms.py`, `tests/test_window_words.py`, `tests/test_saved_words.py` and the `tests/test_ui_rules_*.py`
  files check this.

### Purpose

- **The program is general.** It is not built around one device or one DAC. Where people follow different conventions,
  offer a setting (maintainer's rule).
- **It measures electronics, not acoustics** ([README](README.md#status)).

### Text and commits

- Code, comments, help, documents, tests and commit messages describe the program. They do not mention the tools used
  to write it (maintainer's rule).
- A commit message is plain prose. Its first line says what changed for the user. It ends with the line `Refs #N`,
  with the number of the issue. Never use a word that closes the issue, such as "Fixes" or "Closes" (maintainer's rule).

### `[design …]` in comments

Comments and tests cite `[design 7.2]` and similar. This is a design specification that is **not in the repository**
([docs/dac-sources.md](docs/dac-sources.md#the-programs-own-documents) explains the forms). The code and the tests are
the authority. Do not write new `[design …]` citations.

## Before you propose a change

This is the presubmit procedure. [docs/testing.md](docs/testing.md) explains each step.

```sh
.venv/bin/python scripts/sanity.py                                # 1. the quick check, about a minute
.venv/bin/python -m pytest -q -n 4 tests/test_protocol.py         # 2. the test files of what you changed
.venv/bin/python scripts/affected.py --uncommitted --jobs 4       #    or let the script choose them (advice only)
.venv/bin/python -m app --smoke                                   # 3. the window's self-test, about a minute
git commit                                                        # 4. commit; nothing left uncommitted
.venv/bin/python scripts/check.py --jobs 8 --out /tmp/check       # 5. the release check, on that commit
```

The last line of step 5 must begin with `CHECK PASSED`. If you change anything afterwards, run step 5 again. A line that
begins with `PARTIAL CHECK` does not count.

Bring with the change:

| If you change | Also change |
|---|---|
| Anything | Its tests, and every document that it makes untrue |
| A route or a setting | `docs/api.md` by hand, and `docs/api-reference.md` with `.venv/bin/python scripts/gen_api_reference.py` (`tests/test_docs.py` checks both) |
| What the user sees | The Guide, `app/ui/help.json`, and the names in `app/ui/terms.json` |
| What is known of the hardware | `docs/protocol.md`, with the source |

## What a change must show to be accepted

This is the maintainer's present practice. The maintainer may ask for more.

1. **An issue** that says what and why, agreed before a large change.
2. **Tests** that come with the change and run on the simulated analyzer. No existing test is weakened, skipped or
   deleted, and `scripts/check_expected_skips.txt` is unchanged unless that was agreed.
3. **The checks.** `scripts/sanity.py` passes, and `scripts/check.py` ends with `CHECK PASSED` on the exact commit you
   propose. Nothing runs automatically on the server. State the commit and the last line in the pull request.
4. **Evidence from a real unit**, for a change to the driver or to anything a real analyzer does. A person takes it on a
   loopback and gives it as a text summary without the serial number. Also list every register that the change writes,
   with its published source.
5. **For a new analyzer model, in addition:**
   - the QA403 behaves as before: the release check passes, and the maintainer repeats the bench pass on a QA403;
   - a simulated analyzer for the new model, so that its tests need no hardware;
   - its protocol facts in a document, with their sources.
6. **No safety limit, refusal or hookup sentence changed**, unless the maintainer decided it in the issue.
7. **The documents kept true** (the table above).
8. **The maintainer's review.** The maintainer runs the release check again on the commit to be merged, merges it, and
   writes the release.

## Who decides

The maintainer is the owner of the repository. The maintainer reviews, merges and releases.

- Work on a branch and open a pull request. Never push to `main`.
- The maintainer writes the version, the tag, the entry in `docs/changes.md` and the ticks in `docs/backlog.md` at a
  release. Leave them alone. `tests/test_version.py` holds `APP_VERSION` in `app/__init__.py`, `__version__` in
  `dac/__init__.py` and the first heading of `docs/changes.md` equal, so a change to one of them fails.
  `pyproject.toml` takes the version from `APP_VERSION`.
- Say in the pull request what a reader of the release should know: what changed, and how far readings move.

## Adding another analyzer model

Read [Where a QA403 is assumed](docs/architecture.md#where-a-qa403-is-assumed), which lists the places that a second
model touches, and [Adding another model](docs/protocol.md#adding-another-model), which says how to record its protocol.
Agree the design in an issue first, also how the window treats a feature that the new model does not have.

The QA402 is not in scope unless it is agreed in an issue. The same holds for a calibration page of the new model as test
data: do not add one without asking the maintainer.

These hold for every model:

- **Identify the unit before you write anything to it.** Know its USB identity from a published source.
- **Its own list of published registers.** A register that is published for one model is not published for another.
- **The safety rules above:** a safe resting state, an output ceiling, an input limit, and a hookup confirmed by a
  person. The model's own ratings, from its maker, decide the figures; the maintainer agrees them.
- **An unknown stays unknown.** Write it down as unknown, and refuse what depends on it. Do not take over a QA403 figure
  because the models look alike.
- **The simulated analyzer comes first.** Then every test, and the demo, work without the hardware.
- **The QA403 does not change.** Its readings, its waits and its saved projects stay as they are.

## Ten things to know first

1. Start with the demo. No test needs an analyzer (`tests/conftest.py`).
2. Never write a register outside `PUBLISHED_REGISTERS` (`qa403/protocol.py`).
3. Never loosen a safety rule in `qa403/analyzer.py` or `app/controller.py`.
4. Never invent a hookup confirmation. Before a script confirms one, it checks that `status` says `"demo": true`
   ([README](README.md#driving-it-from-a-script)).
5. The driver trusts its caller: `QA403.arm` cannot know whether anybody confirmed the hookup (`qa403/analyzer.py`).
6. The window has no private way in: what changes the app goes through a route (`app/server.py`,
   `tests/test_api_audit.py`).
7. A saved run can be analysed again: acquisition (`ACQUIRE`) and analysis (`ANALYSE`) are separate in `app/engine.py`.
   Keep old runs readable.
8. "Test sequences" in the window are `recipes` in the code and the API; `sequence` there is something else
   ([names](docs/architecture.md#a-map-of-names)).
9. A failing fixture test usually means that your change moved something it should not have
   ([docs/testing.md](docs/testing.md#helpers-data-and-fixtures)).
10. Say in the pull request what you tested, what was skipped, which readings moved, and what has not been tried on a
    real analyzer.
