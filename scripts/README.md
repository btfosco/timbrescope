# scripts/

Tools that are run by hand from the top folder of the repository, with the program's Python (`.venv/bin/python`). All of
them are in use. [docs/testing.md](../docs/testing.md) says when to use each check, and with which options.

**Read before you run.** The scripts under [For a real analyzer](#for-a-real-analyzer) open the analyzer or play a
tone. Only a person at the bench runs them. Four of them have no `--help` option and run as usual if you give it. The
table marks them.

## For development

These need no analyzer.

| Script | What it does |
|---|---|
| `sanity.py` | The quick check, about a minute |
| `affected.py` | Chooses and runs the tests that a change concerns. Advice only. |
| `check.py` | The release check: the whole suite and the window's self-test |
| `check_expected_skips.txt` | The tests that may be skipped in the release check |
| `check_hooks/` | The part of `check.py` that runs inside pytest and records each test's outcome |
| `gen_api_reference.py` | Writes [docs/api-reference.md](../docs/api-reference.md) from the code |
| `app_snapshots.py` | Pictures of the window's pages, on the simulated analyzer. `--out <folder>` |
| `window_follows_api.py` | Checks that the window follows a script. On the simulated analyzer, unless you give `--hw`. |
| `dac_profiles/` | Computes the tables of the DSD modulator again. It has [its own README](dac_profiles/README.md). Some runs take hours. |

## For the user

| Script | What it does |
|---|---|
| `make_app.py` | Builds a Timbrescope.app in `~/Applications` (or `--dest <folder>`) that starts this checkout. It replaces the one that is there. |

## For a release

These need no analyzer and open no window.

| Script | What it does |
|---|---|
| `make_installer.py` | Builds the disk image `Timbrescope-<version>-arm64.dmg` and the Timbrescope.app in it, which needs no Homebrew, Python or checkout, and writes a record of the build beside it. Needs a Mac with Apple silicon and an environment with Python 3.13, libusb and the required packages (including PyInstaller 6.22.3), all built for macOS 13.3. The build fails if a file needs a newer macOS than `--min-macos`. It downloads nothing. It writes to `dist/`, or to `--out <folder>` outside the repository. It builds only from committed files, unless you give `--as-is`. |
| `check_installer.py` | Tests a disk image. It starts the app on the simulated analyzer, without Homebrew, the developer tools or the checkout. It takes two measurements, checks the notice of a newer release against a local test server, and moves the app and its data to a folder that stands for the Trash |
| `installer_requirements.txt` | The packages of that environment, each with its version and checksum |

[docs/testing.md](../docs/testing.md#the-installer) has the commands and explains what each one checks.

## For a real analyzer

| Script | How it reaches the analyzer |
|---|---|
| `hw_check.py`, `live_check.py` | The driver, directly. **Opens the analyzer as soon as it is run.** No `--help`. |
| `loopback_sweeps.py`, `stepped_check.py` | The driver, directly. Asks for YES before it opens the analyzer. No `--help`. |
| `link_checks.py`, `settling_checks.py` | The driver, directly |
| `app_api_check.py`, `bench_pass.py` | The HTTP API of a running app |
| `drive_check.py`, `wave_check.py`, `imd_check.py`, `xtalk_check.py`, `ir_check.py`, `analysis_check.py`, `peaks_noise_check.py`, `live_overlap_check.py`, `glitch_check.py` | The HTTP API of a running app |

Give `--out` (or the folder argument) a folder outside the repository. Without a folder, the four scripts that
take it as an argument write to `~/timbrescope-checks/<date>_<name>`.

What each one measures, and how it asks for the confirmation of the hookup, is in
[docs/testing.md](../docs/testing.md#checks-on-a-real-analyzer).

Tests that read this folder: among others `tests/test_affected_script.py`, the `tests/test_check_script*.py` files,
`tests/test_dac_profile_scripts.py` and `tests/test_fix_scripts-*.py`.
