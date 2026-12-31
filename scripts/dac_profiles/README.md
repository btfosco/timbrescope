# Remaking the DSD profiles' tables

The DSD modulator profiles (`dac/dsd/profiles.py`) and their checks (`dac/dsd/checks.py`) carry tables of figures that
take far too long to compute when the program starts or in the test suite. The scripts here compute them again from
the code, with the same arithmetic, seeds and rounding, so that anyone can see where each figure comes from and remake
it after a change. Every run is deterministic: on the same code and machine a remake gives the same figures, digit for
digit. On another kind of machine, the last digits can differ, far below the precision of the tables.

| Script | Remakes | Takes (one process) | Prints |
|---|---|---|---|
| `design_loops.py` | `DESIGNS` in `profiles.py`: each loop's `c`, `g`, `zeros_hz`, `hinf` (and `corner_hz`) | a second or two for all of them | each profile's fields, ready to paste; with `--check`, "as in DESIGNS" or what differs; with `--exact`, how far each stands from the exact solution |
| `swings.py` | `DESIGNS` in `profiles.py`: each state's `swing` and its `clip` level | about 5 s a profile at DSD64, 10 s at DSD128, 20 s at DSD256; two to three minutes for all twelve | each profile's `clip` and `swing`, ready to paste; with `--check`, "as in DESIGNS" or what differs |
| `measure_levels.py` | `MEASURED` in `profiles.py`: highest level, `max_state`, counts, `snr_db` | each run also makes the input render() gives the modulator, which costs more than the run: on 24 November 2026, four profiles side by side on a machine with other work, 5.5 to 14 minutes a profile at DSD64, 13.5 to 50 at DSD128, 80 to 160 at DSD256 (the quiet ones longest, since their search starts at 0 dB SA-CD); about three hours for all twelve, four at a time | each level of the search as it goes (voids, clips, overloads, largest state), then the profile's `MEASURED` entry; `--summary DIR` prints the whole table, `--check DIR` compares |
| `profile_checks.py` | `PROFILE_CHECKS` and `PROFILE_FINDINGS` in `checks.py` | about 1.5 minutes a profile at DSD64, 4 at DSD128, 13 to 15 at DSD256; about 75 minutes for all twelve | each profile's words as it finishes; `--summary DIR` prints both tables, `--check DIR` compares |

`profile_probe.py` is what the others share: `chainprobe.c`, the chain loop's update exactly as the compiled library
has it (`dac/native/dacnative.c`), which also reports each state's largest magnitude and the first clip and stops a
run at the first clip on an early state; it is compiled into a temporary folder with the program's own compiler flags.

## How the loops were solved, below and above DSD256

The twelve loops from DSD64 to DSD256 were solved in double precision, by least squares on polynomials in z. All the
roots of those polynomials stand close to z = 1, and the closer they stand the more of the last coefficients is lost.
For the DSD256 quiet loops the last coefficient is about 1 % off the exact value (1.0 % at 11289600 Hz, 1.4 % at
12288000 Hz). That moves their poles by less than 0.2 % of their distance from z = 1 and their in-band noise by less than
0.002 dB, so it does no harm, and the loops keep the coefficients that their tables were measured with. At the lower
rates and for every high-level loop the error is far smaller (`design_loops.py --exact` prints it for each).

At DSD512 the same method gets the last coefficient wrong by more than half of its value, and at DSD1024 the loop is
another filter, once with a pole outside the unit circle. Above DSD256 the loops are therefore solved exactly in z - 1
(`exact_loops.py`, with fractions and 60-digit decimals from the standard library) and rounded to doubles at the end.
Each is accepted only if the loop with its rounded coefficients, analysed again at 60 digits in a separate way, has
its poles within one part in a million of p - 1 and its in-band noise within 0.01 dB of the filter that was asked for.
Rounding alone leaves about one part in 10^14.

## Running them

From the repository's top folder, with the program's Python (numpy and a C compiler are all they need):

```sh
python scripts/dac_profiles/design_loops.py --check
python scripts/dac_profiles/swings.py --check
python scripts/dac_profiles/measure_levels.py --out profile-figures quiet@2822400 high-level@2822400
python scripts/dac_profiles/measure_levels.py --check profile-figures quiet@2822400 high-level@2822400
python scripts/dac_profiles/profile_checks.py --out profile-checks high-level@2822400
python scripts/dac_profiles/profile_checks.py --summary profile-checks high-level@2822400
```

Profiles are named `NAME@RATE` (`quiet` or `high-level`, and a DSD rate in hertz: 2822400, 3072000, 5644800, 6144000,
11289600, 12288000); with none named, a script does all twelve, one after another, on one core.

The long scripts (`measure_levels.py`, `profile_checks.py`) take one core per profile. To save time, run the profiles
as separate jobs with one core each, for example through a job queue, instead of all twelve one after another. To find
the memory that a job needs, run one profile first. Give each job a time limit well above the times in the table, such
as 8 hours. If a job runs on another machine, bring each profile's JSON file back into one folder before `--summary`
or `--check`.

Unless `TIMBRESCOPE_NATIVE_DIR` is set,
the compiled loop and the probe are built in a temporary folder that is removed afterwards, so nothing is left behind.

## The order, when something changes

The tables build on one another, so a change early on means remaking what follows it:

1. `design_loops.py`: the loops, from each profile's order and corner (a change to either, or to the design).
2. `swings.py`: the clip levels, from the loops' swings at each profile's `clip_from_db` with its dither (a change to a
   loop or a dither).
3. `measure_levels.py`: the highest levels and the rest of `MEASURED`, with the clippers and dither as set (a change
   to anything above, or to the level search). A profile's figures change what `dac.dsd.render` makes, so its streams
   in any render cache are made again (`fingerprint()`).
4. `profile_checks.py`: the checks' words and findings, on the profiles as they now stand (a change to anything above,
   or to a check).

Paste each printed table over the one in the module, then run the profiles' tests (`tests/test_dac_dsd_profiles.py`,
`tests/test_dac_dsd_checks.py`) and this folder's own (`tests/test_dac_profile_scripts.py`, which remakes one cheap
entry of each table in about ten seconds).
