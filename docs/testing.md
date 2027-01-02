# Testing Timbrescope

This page is a guide for contributors. It says which checks exist, what each needs, and which to run for which change.
It is kept up to date by hand. Counts are for version 0.79.0 unless another version is given.

No check on this page touches an analyzer or plays a sound, except those under
[Checks on a real analyzer](#checks-on-a-real-analyzer). Run every command from the top folder of the repository.

**On this page:** [What you need](#what-you-need) · [The ladder](#the-ladder-from-quick-to-complete) ·
[Which change needs which check](#which-change-needs-which-check) · [Kinds of test](#the-kinds-of-test) ·
[Helpers, data and fixtures](#helpers-data-and-fixtures) ·
[What the tests are kept away from](#what-the-tests-are-kept-away-from) · [The installer](#the-installer) ·
[Checks on a real analyzer](#checks-on-a-real-analyzer)

## What you need

| For | You need |
|---|---|
| Any test | The installation in the [README](../README.md#install), with the extras `app` and `dev`. |
| Tests that use the compiled helper library | A C compiler (`cc`, `clang` or `gcc`). Homebrew's installation brings one. Without a compiler these tests are skipped; with a compiler, a library that does not build is a failure (`need_native` in `tests/conftest.py`). |
| Tests that measure the window as it is drawn (41 files) | Google Chrome, and a Node that has `WebSocket` and `fetch` built in (`tests/browser_drive.mjs` uses both). If Chrome or Node is missing, these tests are skipped (`need_browser` in `tests/browser.py`). `TIMBRESCOPE_TEST_CHROME` names a Chrome in another place. `tests/test_figs.py` fails without Node. |
| Tests that run the window's scripts without a browser | macOS (`osascript`). They are skipped elsewhere. |
| The release check | A Mac with all of the above, because a test that is skipped without being expected fails the check. |

## The ladder, from quick to complete

Run them in this order. Each step takes longer and finds more.

### 1. The quick check

```sh
.venv/bin/python scripts/sanity.py             # --jobs N: how many tests run at once (default 4)
```

It compiles every Python file of the program and runs nine short test files: version, settings, documents, the app's
name, DAC settings, and the API. It takes about a minute and ends with `sanity: passed in N s`. It shows that nothing
basic is broken. It is never enough for a change to a measurement.

### 2. The tests of what you changed

```sh
.venv/bin/python -m pytest -q -n 4 tests/test_protocol.py       # one file, on four workers
.venv/bin/python scripts/affected.py --uncommitted --list       # which files your change concerns, and why
.venv/bin/python scripts/affected.py --uncommitted --jobs 4     # run them
```

`scripts/affected.py` compares your branch with `main` (or with a range that you give). It chooses the test files you
touched, those that name something you changed, and the guard tests for that kind of change. It ends with
`AFFECTED PASSED` or `AFFECTED FAILED`. **Its choice is advice only.** For a change to shared code it often chooses half
the suite, and it then says `whole check advised`.

### 3. The window's self-test

```sh
.venv/bin/python -m app --smoke                          # all 14 parts at once: about a minute
.venv/bin/python -m app --smoke-shard report             # one part
.venv/bin/python -m app --smoke --smoke-serial           # everything in one window, in real time: about 15 minutes
```

The window clicks through every page of the demo by itself, hidden, and the program exits with 0 if every step passed.

- Each part (the code says "shard") is a process with a window, a port and a temporary folder of its own.
- In the parts that do not depend on real time, the simulated analyzer runs 64 times faster and gives the same data.
- Ctrl-C stops every part and leaves nothing behind.
- `--smoke-serial` needs `--smoke`, and `--smoke-timeout` needs a self-test. Otherwise the program ends at once with a
  usage error and opens nothing.

### 4. The release check

```sh
.venv/bin/python scripts/check.py --jobs 8 --out /tmp/check
```

It runs the whole suite (14,664 tests at 0.79.0) and the 14 parts of the self-test. Its last line is the verdict:

```
CHECK PASSED: … passed, 0 failed, … skipped; shards 14 of 14 passed; … s
```

- **`CHECK PASSED`** means that every test ran and passed, that only the expected tests were skipped, and that every part
  of the self-test passed and ended in time. Anything else is `CHECK FAILED`, with the reasons above it.
- **The expected skips** are in `scripts/check_expected_skips.txt`: eight tests at 0.79.0. One of them needs recordings
  from a real analyzer, which are not in the repository. Any other skip fails the check.
- **A partial run does not count.** `--partial … -- tests/test_x.py` ends with `PARTIAL CHECK`. The check refuses to run
  while `PYTEST_ADDOPTS` is set.
- **Time.** On a 10-core Apple silicon Mac the whole check
  took about 3 hours with `--jobs 2` at version 0.70.0 (27 December 2026). More workers shorten it; it has not been
  timed with `--jobs 8` at this size.
- **Memory.** Allow about 3 GB for each worker: at 0.79.0, most of the suite with 16 workers needed 45 GB at its peak, on a
  Linux computer. On a Mac with 16 GB, use `--jobs 4`.
- **The suite is stopped after two hours** by default, and the check then fails. On a machine where the suite takes
  longer, give a larger value in seconds, for example `--suite-timeout 14400`.
- **The parts of the self-test start as the suite's workers come free**, not only after the suite. `--shards-after`
  makes them wait for its end.
- **The folder after `--out`** receives the logs, and is the home folder of everything the check starts. The logs of an
  earlier check in it are replaced. Give it a folder with nothing else in it.
- **Commit first.** The check says which commit it ran on, but it tests the files as they are in the folder. Run it with
  nothing uncommitted.

There is no automatic check on the server. The person who proposes a change runs this one.

## Which change needs which check

| Change | While you work | Before you propose it |
|---|---|---|
| A word or a document | `scripts/sanity.py`; `tests/test_docs.py`, `tests/test_dac_docs.py`, `tests/test_terms.py`, `tests/test_input_limit_one_statement.py` | The release check |
| A page of the window, or a text in it | The page's own tests; the `tests/test_ui_rules_*.py` files; `tests/test_window_words.py`; the self-test | The release check |
| A route or a setting | `scripts/gen_api_reference.py`, then `tests/test_every_route.py`, `tests/test_api_audit.py`, `tests/test_docs.py` | The release check |
| A measurement or its analysis | The measurement's own tests; `tests/test_stored_as_main.py`; `scripts/affected.py` | The release check, and a statement of how far readings move |
| The driver, or anything a real analyzer does | `tests/test_protocol.py`, `tests/test_analyzer.py`, `tests/test_live.py`, `tests/test_gate_safety.py`; `scripts/affected.py` | The release check, and evidence from a real analyzer ([CONTRIBUTING.md](../CONTRIBUTING.md#what-a-change-must-show-to-be-accepted)) |

## The kinds of test

All are in one folder, `tests/`, and named `test_<subject>.py`. There were 869 files at 0.79.0.

| Kind | Examples |
|---|---|
| Arithmetic and analysis, on signals with a known answer | `test_measure.py`, `test_imd.py`, many of `test_dac_*.py` |
| The driver, on the simulated analyzer | `test_protocol.py`, `test_analyzer.py`, `test_live.py` |
| The controller and the HTTP API, on the simulated analyzer | `test_app_controller.py`, `test_app_api.py`, `test_every_route.py` (calls every route), `test_api_audit.py` (holds every click in the window to a route) |
| The window's scripts, without a browser | `test_window_js.py`, and the files that import it |
| The window as it is drawn, in Chrome | `test_layout_1280_browser.py`, `test_ui_rules_*.py`, `*_browser.py` |
| Guards: words, names, documents, version | `test_window_words.py`, `test_saved_words.py`, `test_terms.py`, `test_docs.py`, `test_dac_docs.py`, `test_version.py` |
| Guards: safety | `test_gate_safety.py`, `test_hookup_sheet.py`, `test_hookup_sheet_steps_that_run.py`, `test_ui_rules_protection.py`, `test_input_limit_one_statement.py` |
| Comparison with an earlier version: a stored result must not move | `test_stored_as_main.py`, `test_present_other_pages.py`, and tests that read `tests/data/` |

**`test_fix_<file>_<subject>.py`** (436 files) each hold one fault that was found and corrected, or a small group of
them. The name gives the file in which the fault was reported, with `-` for `/`, and then the subject:
`test_fix_dac-model_report_log.py` is about `dac/model.py`. The name is a hint only, and in some files it misleads.
Read the docstring.

## Helpers, data and fixtures

[tests/README.md](../tests/README.md) lists the helper files. The stored data are in two folders:

- **`tests/data/`**: results that an earlier version computed ("golden" files), and one calibration page.
- **`tests/fixtures/`**: saved runs, projects, texts and page markup, most of them from earlier versions.

They are **frozen on purpose**: they prove that a change moved nothing that it did not mean to move. When a test against
one of them fails, first find out why. Make the file again only if the change is meant, and say so in the commit. The
test or the script beside the fixture says how:

| Fixture | How it is made again |
|---|---|
| `fixtures/hookup_sheet.json`, `fixtures/hookup_ticks.json` | `HOOKUP_SHEET_OUT=<file>` or `HOOKUP_TICKS_OUT=<file>` with the test that reads it. **Only when the maintainer has decided a change to the hookup sheet.** |
| `fixtures/ui_protection.json`, `fixtures/warnings_0_57_0.json` | No script. The list of warnings changes only when the maintainer has decided it. |
| `fixtures/sequence_saved_0_58_0.json` | `SEQUENCE_SAVED_OUT=<file>` with `tests/test_ui_rules_pattern.py` |
| `fixtures/sequence_steps_0550.json`, `fixtures/quiet_first_main.json` | `fixtures/make_sequence_steps.py`, `fixtures/make_quiet_first_main.py` |
| `fixtures/present/` | The `make_*.py` scripts in that folder. Several must run on the source of an earlier version: read the script's docstring. |
| `data/char_golden_*.json`, `data/dac_peak_golden.json` | Written from `tests/char_golden.py` and `tests/peak_golden.py`, run on the version that the docstring names |

## What the tests are kept away from

`tests/conftest.py` sets this up before any test runs:

| Kept away from | How |
|---|---|
| Sound | `TIMBRESCOPE_AUDIO_LAYER=off`. At its end, the run fails if the module that reaches macOS's audio system (`dac/sink/coreaudio.py`) was loaded. Tests of playing use `dac/sink/fakehal.py`. |
| The Trash | `TIMBRESCOPE_TRASH` is a temporary folder. |
| The Finder | `TIMBRESCOPE_FINDER=off`, and the function that opens it is replaced. |
| The cache of the compiled library | `TIMBRESCOPE_NATIVE_DIR` is a temporary folder. |

Two more are conventions that every test follows, not locks:

- **The analyzer.** Tests build `QA403(FakeAnalyzer(...))` or a controller in demo mode. A test that connected a
  `QA403()` without a stand-in would open a real analyzer. Never write one.
- **The home folder and the app's port.** Tests give the store temporary folders and the server a free port.
  `scripts/check.py` also sets `HOME` to its own folder.

## The installer

The disk image is built and checked by hand, on a Mac with Apple silicon. Neither step is part of the test suite or the
release check. `tests/test_installer.py` tests only what needs no build (which compiled library the app loads, how it
starts, what goes in, what the build script refuses).

**The environment.** The oldest macOS that the app supports is set by the file that was built for the newest version.
Homebrew's Python and libusb are built for the macOS version of the Mac where they are installed, so they can't be used
here. These steps make an environment whose files all run on macOS 13.3, in a new folder of its own, and install nothing
anywhere else. They download from GitHub and PyPI; the build script itself downloads nothing. `C` is a clean checkout. The
compiler comes from Apple's command line tools (`xcode-select --install`).

Run the three blocks in one Terminal window, one after the other. Each stops at the first step that fails. If one fails,
find the cause before you run the next.

```sh
C=~/timbrescope; P=cpython-3.13.18+20261215-aarch64-apple-darwin
B=$(mktemp -d /tmp/timbrescope-build.XXXXXX)
(set -e; cd "${B:?}"
R=https://github.com/astral-sh/python-build-standalone/releases/download/20261215
curl -fLO "$R/$P-install_only_stripped.tar.gz"
curl -fLO "$R/$P-pgo+lto-full.tar.zst"
curl -fLO https://github.com/libusb/libusb/releases/download/v1.0.30/libusb-1.0.30.tar.bz2
cat > archives.txt <<END
d48c41b0e03bb060c3a87e18b00e4b1947671fb0286fa6c9066e1637f40c82c8  $P-install_only_stripped.tar.gz
6ad47cac88184b0b23167ac7554c3a11f73f455c0df8420f4c32ec18a992759a  $P-pgo+lto-full.tar.zst
fea36f34f9156400209595e300840767ab1a385ede1dc7ee893015aea9c6dbaf  libusb-1.0.30.tar.bz2
END
shasum -a 256 -c archives.txt)
```

The output must show OK three times. The next block unpacks Python itself, the licences of what is built into it, and
libusb, and makes the environment:

```sh
(set -e; cd "${B:?}"
shasum -a 256 -c archives.txt
tar -xf "$P-install_only_stripped.tar.gz"
tar -xf "$P-pgo+lto-full.tar.zst" python/licenses
tar -xf libusb-1.0.30.tar.bz2
(cd libusb-1.0.30 &&
 env -i PATH=/usr/bin:/bin:/usr/sbin:/sbin HOME="$B" LC_ALL=C MACOSX_DEPLOYMENT_TARGET=13.3 CC=/usr/bin/cc \
   CFLAGS="-O2 -arch arm64 -Werror=unguarded-availability-new" LDFLAGS="-arch arm64" \
   sh -c './configure --prefix="$HOME/libusb" --disable-static && make install' && cp COPYING "$B/libusb/")
python/bin/python3 -m venv env
grep -E "^(setuptools|cython|meson|meson-python|ninja|packaging|pyproject-metadata)==" "$C/scripts/installer_requirements.txt" > first.txt
env/bin/python -m pip install --require-hashes --no-deps -r first.txt
W="-arch arm64 -Werror=unguarded-availability-new"
env -i PATH="$B/env/bin:/usr/bin:/bin:/usr/sbin:/sbin" HOME="$B" TMPDIR="$B" LC_ALL=C MACOSX_DEPLOYMENT_TARGET=13.3 \
  CC=/usr/bin/cc CXX=/usr/bin/c++ CFLAGS="$W" CXXFLAGS="$W" LDFLAGS="-arch arm64" \
  env/bin/python -m pip install --require-hashes --no-deps --no-build-isolation --no-binary numpy -r "$C/scripts/installer_requirements.txt")
```

- The three checksums are the publishers': `SHA256SUMS` on python-build-standalone's release page, and the one that
  Homebrew's formula has for libusb's release. `scripts/installer_requirements.txt` has one for each package, and pip refuses any
  other file.
- NumPy is the one large package that is built here from its source, in about a minute. NumPy publishes two builds: the one
  for macOS 14 and later uses Apple's Accelerate, as a checkout does, and the one for macOS 11 and later has OpenBLAS. With
  OpenBLAS the app was slower, its last digits differed from a checkout's, and now and then a result near a limit passed in
  one and failed in the other. Accelerate's current interface requires macOS 13.3, so NumPy is built for that version. The
  build script refuses a NumPy with another library.
- The main packages are `pyinstaller==6.22.3`, `numpy==2.5.4`, `matplotlib==3.11.2`, `pywebview==6.2.1`, `pyobjc-core==13.0` and
  `libusb1==3.4.0`. The build script refuses an environment in which any package of the list has another version.
- libusb and NumPy are compiled for Apple silicon only, without your environment variables (`env -i`). A call to a function
  that macOS 13.3 does not have is an error. The build script compiles the helper library in the same way.
- For a newer version of a part, change its version and its checksum together. PyInstaller's version is in
  `pyproject.toml` too. `tests/test_installer.py` compares the three places.

**The build and its check.** The image goes into a new folder too, which the last line names:

```sh
O=$(mktemp -d /tmp/timbrescope-image.XXXXXX)
(set -e; cd "$C"
"${B:?}/env/bin/python" scripts/make_installer.py --libusb "$B/libusb/lib/libusb-1.0.dylib" --archives "$B/archives.txt" --out "${O:?}"
"$B/env/bin/python" scripts/check_installer.py "$O"/Timbrescope-*-arm64.dmg
echo "$O")
```

| Step | What it shows |
|---|---|
| `make_installer.py` | Builds the app and the image. It looks at every program file in the app, and once more at those of the app in the finished image: for arm64 only, built for no newer macOS than `--min-macos` (13.3 unless given), with a valid ad-hoc signature, and loading only libraries of macOS and files that are in the app. A link that leads out of the app, a module of NumPy's linear algebra that loads another library than Apple's Accelerate, or a check that could not run, is also a failure. If anything fails, no image is written, and the files are listed. Beside the image it writes `Timbrescope-<version>-arm64.build.json`, the build record: the commit, the archives and packages with their versions and checksums, the compiler and the SDK. |
| `check_installer.py` | Takes the app out of the image, looks at its program files again, and starts it three times with no window, on the simulated analyzer and with its sound off, in a sandbox without Homebrew, the developer tools and this checkout, with an empty home folder outside which it can write nothing. It takes one Level & distortion run and one DAC check, which must use the library built into the app, makes a report and quits. A local test server replaces GitHub. The app must report a newer release, must not report its own version as newer, and must send no request when the check is turned off. No request may be able to uninstall the app. Finally, the script uses the app's own uninstall function to move the app and its data to a folder that stands for the Trash. The last line is `INSTALLER CHECK PASSED` or `INSTALLER CHECK FAILED`. |
| A person | The window, which neither script opens. Start the app with a double-click and look at its pages. Then the steps in the [README](../README.md#from-the-disk-image) on a Mac that has never had Timbrescope, with the image downloaded, because macOS asks its question only about a downloaded app. Then choose Uninstall Timbrescope in the app's menu, on a Mac whose settings you can lose. No script tests this step in the installed app. |

**The oldest macOS.** The build script writes the highest macOS version it finds into the app and prints it. Keep "What you
need" in the README in step with it. Files built for macOS 13.3 do not prove that the app works on it. Test it on a Mac with
that version.

## Checks on a real analyzer

**A person at the bench runs these. An assistant never starts them by itself.** Read a hardware script; do not run it
to see what it does. `scripts/hw_check.py`, `scripts/live_check.py`, `scripts/loopback_sweeps.py` and
`scripts/stepped_check.py` have no `--help` option. If you give `--help`, they run as usual, and the first two open
the analyzer before they ask anything.

All are meant for a **loopback**: cables from the analyzer's outputs to its own inputs, and no device. Only one program
can use the analyzer at a time. A recording or report from a real analyzer does not go into the repository
([house rules](../CONTRIBUTING.md#house-rules)), so give `--out` (or the folder argument) a folder outside it.
Without a folder, the four scripts that take one as `[folder]` write to `~/timbrescope-checks/<date>_<name>`.

### Scripts that use the driver directly

Quit the app first.

| Script | What it does | How a person confirms the hookup |
|---|---|---|
| `hw_check.py [folder] [--silent]` | Registers, noise, then a 1 kHz tone | Types YES before the tone. `--silent` plays nothing. |
| `live_check.py [folder] [--silent]` | Continuous streaming with the outputs silent, at 48 kHz unless `--rates 48000,96000,192000` (or some of these) is given; then a tone at 48 kHz | Types YES before the tone. `--silent` plays nothing. |
| `loopback_sweeps.py [folder]` | Noise, response and distortion sweeps, on the left channel with unbalanced wiring unless `--channels`, `--output` and `--input` say otherwise. Crosstalk only with `--channels LR`. | Types YES at the start |
| `stepped_check.py [folder]` | Stepped sweeps, compared with a recording in `captures/` | Types YES at the start |
| `link_checks.py --by … --out …` | Whether register 0 can be written while samples stream. It plays sustained 1 kHz tones on both outputs, at 0 and then −6 dBV, and asks nothing before them. | `--by "who, and how"` (required) |
| `settling_checks.py --by … --out …` | Settling after a change of range or sample rate | `--by "who, and how"` (required). `--demo` uses the simulated analyzer. |

### Scripts that drive a running app

Start the app first (`python -m app --headless`). Each needs `--by "who confirmed the hookup, and how"` and
`--out <folder>`, and works through the app's HTTP API.

| Script | What it does |
|---|---|
| `app_api_check.py` | The main measurements, a sequence, a report and pictures. `--rates` adds 96 and 192 kHz. |
| `bench_pass.py` | Most of the other measurements that a loopback allows, and exports. It leaves out loads, CMRR and the impedance jig. `--raised` adds levels above 0 dBV. |
| `drive_check.py`, `wave_check.py`, `imd_check.py`, `xtalk_check.py`, `ir_check.py` | Levels set at the output; square and triangle; IMD; crosstalk; impulse response |
| `analysis_check.py`, `peaks_noise_check.py`, `live_overlap_check.py`, `glitch_check.py` | Harmonics from a sweep and noise density; spurs and the response from noise; continuous mode with overlap; the glitch detector and the recorder |

### The window on a real analyzer

| Command | What it does |
|---|---|
| `python -m app --smoke-hw` | A self-test of its own, shorter than the demo's, with the outputs off. It plays no test signal and asks for no hookup confirmation, but connecting writes to the unit: the stop command before the unit is identified, the resting state, and the sample rate where it differs, which resets the converters and puts a click on the outputs. So a person at the bench runs it, with wiring on which a click does no harm. |
| `scripts/window_follows_api.py` | Starts an app of its own, on the simulated analyzer, and checks that the window follows a script |
| `scripts/window_follows_api.py --hw` | The same on the analyzer, listening only |
| `scripts/window_follows_api.py --hw --tones "who confirmed the hookup, and how"` | The same with tones. The value of `--tones` is the confirmation; there is no `--by`. |

[bench-log.md](bench-log.md) records passes made so far.
