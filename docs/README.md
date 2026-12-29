# The documents

This page says what each document in `docs/` holds, how it is kept true, and where to start in a long one. New to the
code? Read [CONTRIBUTING.md](../CONTRIBUTING.md) first, then this page, then [architecture.md](architecture.md) and
[testing.md](testing.md).

**On this page:** [Which document answers which question](#which-document-answers-which-question) ·
[Every document](#every-document) · [What is not in the repository](#what-is-not-in-the-repository)

## Which document answers which question

| Question | Read |
|---|---|
| How do I install and use the app? Which limits protect my equipment? | [README](../README.md) |
| What may I change, what must I run, and what must a change show? | [CONTRIBUTING.md](../CONTRIBUTING.md) |
| Which licence holds, and on which terms do I contribute? | None: all rights are reserved. The terms are agreed first: [CONTRIBUTING.md](../CONTRIBUTING.md#terms) |
| Which module does this? What is it called in the code? | [architecture.md](architecture.md) |
| Which test do I run? What does a failed check mean? | [testing.md](testing.md) |
| What does this USB register do, and who says so? | [protocol.md](protocol.md) |
| What must I know to add another analyzer model? | [CONTRIBUTING.md](../CONTRIBUTING.md#adding-another-analyzer-model), then [architecture.md](architecture.md#where-a-qa403-is-assumed) and [protocol.md](protocol.md#adding-another-model) |
| Which routes, settings and values does the API have? | [api-reference.md](api-reference.md) |
| How do I use this route? What does its answer mean? | [api.md](api.md): search for the route |
| What can the program measure? | [measurements.md](measurements.md) |
| How does a test signal reach a DAC? | [dac-playback.md](dac-playback.md) |
| What does `[AES17 6.3.5]` or `[design 7.3]` in a comment mean? | [dac-sources.md](dac-sources.md) |
| How must a setting, a card or a text in the window look? | [ui-rules.md](ui-rules.md) |
| Why does the window use this name? | [terminology.md](terminology.md) |
| Has this run on a real analyzer, and what did it read? | [bench-log.md](bench-log.md) |
| When and why did this change? Did readings move? | [changes.md](changes.md): search for the name |
| Is this known, planned or open? | [backlog.md](backlog.md): search for `[ ]` |
| What comes next, and roughly when? | [plan.md](plan.md) |

## Every document

The kinds are: **guide** (read it to learn something), **reference** (look things up in it), **rule** (follow it), and
**record** (what happened or was decided; it grows). "By hand" means that the change that makes a document untrue also
corrects it.

| Document | What it holds | For | Kind | How it is kept true | Where to start |
|---|---|---|---|---|---|
| [README.md](README.md) | This page | Everybody | Guide | By hand | The table of questions |
| [api.md](api.md) | How to drive the app over HTTP: safety, settings, jobs, results, errors, examples. More than 8,000 lines. | Script writers | Guide | By hand. `tests/test_docs.py` checks that every route and client method is named; other tests check single statements. | "A first script" and "Safety"; then search for the route or setting |
| [api-reference.md](api-reference.md) | Every route and every setting, with type, choices and default | Script writers, contributors | Reference | Generated: run `scripts/gen_api_reference.py`, never edit it. `tests/test_docs.py` fails when it is out of date. | "Endpoints" |
| [architecture.md](architecture.md) | Packages, layers, safety, simulation, storage, names, where a QA403 is assumed | Contributors | Guide | By hand | The start |
| [backlog.md](backlog.md) | What is released and what is open | The maintainer; contributors who want to know if something is planned | Record | The maintainer, at every release | Search for `[ ]` |
| [bench-log.md](bench-log.md) | The passes on a real QA403 and what they read | Contributors, users who want evidence | Record | By hand, after a pass. `tests/test_dac_docs.py` checks its form. | The newest entry, at the top |
| [changes.md](changes.md) | Every release: what changed, why, and how far readings move. More than 6,000 lines. | Users, contributors | Record | The maintainer, at every release. `tests/test_version.py` holds its first heading to the program's version. | The newest entry; then search |
| [dac-playback.md](dac-playback.md) | How test signals go from the Mac to a DAC, and what the app does to the audio device | Users | Guide | By hand | The start |
| [dac-sources.md](dac-sources.md) | What the citations in the DAC code refer to | Contributors | Reference | By hand; two tests check parts of its tables. Its counts are dated. | The citation's key |
| [measurements.md](measurements.md) | Every measurement, the tools for reading results, and how standards are named | Users | Guide | By hand. `tests/test_dac_docs.py` checks its statements about standards. | The heading for your measurement |
| [plan.md](plan.md) | The order of the coming releases, with an estimated date for each, and what waits beside them | Users, contributors | Record | The maintainer, with every commit to `main` | The table of releases |
| [protocol.md](protocol.md) | What is known of the QA403's USB interface, each fact with its source | Contributors to the driver | Reference and record | By hand, with the code that uses the fact. Tests check single statements. | The house rule at the top, then "Registers" |
| [terminology.md](terminology.md) | Which name the window uses, and why | Contributors to the window | Rule and record | By hand. `tests/test_terms.py` holds the program to `app/ui/terms.json`. | "How the terminology is kept" |
| [testing.md](testing.md) | The checks, what each needs, which change needs which | Contributors | Guide | By hand | "The ladder, from quick to complete" |
| [ui-rules.md](ui-rules.md) | How the window is laid out and worded, and what is frozen | Contributors to the window | Rule | By hand. The `tests/test_ui_rules_*.py` files check many of the rules. | "Adding a setting" |

Three guard tests read the documents here. `tests/test_docs.py` checks the links inside a page, in every document.
`tests/test_terms.py` looks for names that are no longer used, in every document except `changes.md`, `terminology.md`,
`backlog.md` and `bench-log.md`. `tests/test_input_limit_one_statement.py` checks that the input limit is stated one way,
in every document except `changes.md`.

**When two sources disagree.** The code and its tests decide what the program does. `api-reference.md`, which is
generated from the code, decides what the API offers. `changes.md`, `bench-log.md` and the reviews noted in
`backlog.md` say what was true on their dates. The maintainer decides anything about limits, refusals and the hookup
confirmation.

Documents in other folders: [NOTICE.md](../NOTICE.md) (copyright, and other people's licences), [scripts/README.md](../scripts/README.md),
[tests/README.md](../tests/README.md), [scripts/dac_profiles/README.md](../scripts/dac_profiles/README.md), and two
folders of history, [captures/README.md](../captures/README.md) and [mockup/README.md](../mockup/README.md). The Guide
that the user reads in the app is `app/ui/help.json`.

## What is not in the repository

**The standards and format specifications.** The code cites them by clause. They belong to their publishers and most are
sold, so their text is not here, and must not be added. A clause cannot be checked without a copy of your own.

- AES17-2020 (Audio Engineering Society)
- ITU-R BS.468-4 (International Telecommunication Union)
- DoP 1.1 (DSD over PCM)
- DSF 1.01 (Sony) and DSDIFF 1.5 (Philips)
- the Super Audio CD System Description, Part 2 (Philips and Sony)

**The papers, application notes and manuals** that the code cites, among them those of Audio Precision, Analog Devices
and Texas Instruments. [dac-sources.md](dac-sources.md) gives each one's full title.

**The design specification** that comments cite as `[design 7.3]`, with its errata and two short specifications. The code
and the tests are the authority ([dac-sources.md](dac-sources.md#the-programs-own-documents)).

**Recordings and reports from a real analyzer** made after 14 November 2026
([house rules](../CONTRIBUTING.md#house-rules)).

**The issues** that the documents name by number, such as issue #5. They are on GitHub.
