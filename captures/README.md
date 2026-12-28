# captures/

**History.** These are the results of passes on a real QA403 from 9 to 14 November 2026: 51 folders, named by date and
subject. Nothing new is added here. Results from a real analyzer now stay outside the repository, and evidence for a
change is a text summary without the analyzer's serial number ([CONTRIBUTING.md](../CONTRIBUTING.md#house-rules)).

[docs/bench-log.md](../docs/bench-log.md) says what the passes showed. Four folders are not described there:
`2026-11-13_cabot_hw`, `2026-11-13_handbook_hw`, `2026-11-14_audit_fixes` and `2026-11-14_pop_settle`. Each holds only its
summary.

| File | What it is |
|---|---|
| `summary.txt` | What was run and what it read. Read this first. |
| `printout.txt` | The same for five early folders, which have no summary |
| `results.json` | The figures |
| `*.png` | Graphs and pictures of the window |
| `*.npz` | Raw recordings, three in all |

`smoke_hw.txt` in `2026-11-11_bench_pass` is the output of the window's self-test on the analyzer. The figures are those of
one unit, and of the program as it was then. A name in a summary, or a word such as "recipe", can have changed since.

What still reads this folder:

- `scripts/stepped_check.py` compares with `2026-11-09_balanced_stereo/sweeps.npz`.
- `mockup/v2/build_option_data.py` made the mockup's data from it.
- `tests/test_fix_scripts-app_api_check_paths.py` reads the text files, to check that they name no private path.
- Comments and documents cite single folders as evidence, `docs/protocol.md` above all.

So do not move or rename a folder.
