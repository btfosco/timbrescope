# Testing Timbrescope

This document explains the checks behind the README's Tests section: the release check, the window's self-test and
the scripts that run on a real analyzer.

## Without hardware

- **The release check**: `scripts/check.py --jobs 8 --out <folder>` runs the whole test suite (some 9,500 tests),
  then the window's self-test. It takes about half an hour and ends with CHECK PASSED or CHECK FAILED.
- **The window's self-test** (`python -m app --smoke`) clicks through every page of the demo by itself. It runs in
  13 shards at once and takes about a minute.
  - Each shard is a process with a hidden window and a temporary folder of its own, set up with only what its steps
    need.
  - In shards whose steps do not depend on real time, the simulated analyzer runs 64 times faster and produces the
    same data sooner.
  - Ctrl-C stops every shard and leaves nothing behind.
  - `--smoke-serial` runs the whole self-test in sequence in one window, in real time (about fifteen minutes).
    `--smoke-shard NAME` runs a single shard.
- **Routes of the API**: `tests/test_api_audit.py` maps every click in the window to a route of the API, and
  `tests/test_every_route.py` calls every route over HTTP.

## On the analyzer

- `python -m app --smoke-hw` runs the window's self-test with the outputs off, so it needs no hookup.
- `scripts/window_follows_api.py --hw` only listens.
- Every script that plays a tone takes `--by "who confirmed the hookup, and how"` and is meant for a loopback:
  - `scripts/bench_pass.py` and `scripts/app_api_check.py`: every measurement through the API, with a summary;
  - `scripts/window_follows_api.py --hw --tones`: the window as a display for the API;
  - the driver's own checks: `drive_check.py`, `wave_check.py`, `imd_check.py`, `xtalk_check.py`, `ir_check.py`,
    `analysis_check.py`, `peaks_noise_check.py`, `live_overlap_check.py` and `glitch_check.py`.
- Their summaries are in `captures/`, and the dated passes are in [bench-log.md](bench-log.md).
