"""The fixtures of Square & triangle, Maximum output, Switching transients, the Signal generator and Wow & flutter beside
this file (analog2_<store>_<label>.json.gz): run records as a project keeps them, made by version 0.14.0 (from its tag) on
the simulated analyzer with the simulated EL84 push-pull amplifier (20 dB, about 8 W into 8 ohms before it clips), each
run's graph left out (the page's figures, tables and words are what they test). Nothing plays a sound.

  an  the amplifier into 8 ohms, rated 5 W, limits on: a square and a triangle at 1 kHz, a triangle that clips, a 50 Hz
      square, a square on the left alone, one clipped on the 0 dBV input range, one whose IN R was not connected;
      maximum output at 1 % THD+N, on the left alone, in bursts, across frequency (one a octave, 20 Hz to 20 kHz), and
      clipped on the +6 dBV range; a 2 V switching thump (over the 1 V limit), a 50 mV one, none, and a 3 V one clipped
      on the 0 dBV range; the generator's 1 kHz sine, on the left alone, a burst 20 dB over a quieter tone, pink noise,
      two tones, and a sine clipped on the 0 dBV range; wow and flutter of the analyzer's own 3150 Hz, steady, swinging
      ±0.2 % at 4 Hz (over the 0.1 % limit), ±0.05 % on the left alone, listening with no tone, and clipped
  ax  the same with no load and no rating named: maximum output in volts, a thump and none
  ay  the same, rated 5 W: maximum output stopped at an At most of −10 dBV, and at 0.1 % THD; a square set at 20 V
      peak to peak at the output
  ae  one run of each page whose stored result is empty ({}), as a record can be kept
  ao  one run of each page as an earlier version kept it (0.8.0): pop's true and A-weighted peaks and resting level,
      wow and flutter's peak statistic, split and band, maximum output's rating comparison and stops, the square's
      settling and its stimulus scale, the generator's signal RMS and recovery, each left out
  dc  a converter project (a DAC from test files played by this computer, PCM 48 kHz 24-bit) with its DAC check: what
      Switching transients and Wow & flutter made there (Square & triangle, Maximum output and the Signal generator
      are refused there)

usage, from the code's root: python tests/fixtures/present/make_analog2_fixtures.py <folder of the stores>  (each store
<folder>/<store>/d/<project>/runs/, its runs named in <folder>/<store>.json as {label: [page, run id]})"""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAGES = ("wave", "maxout", "pop", "gen", "wf")


def slim(rec: dict) -> dict:
    """The record without what only draws the graph (the period, the envelope, the speed's departure, the search's curve)."""
    r = json.loads(json.dumps(rec))
    res = r.get("results") or {}
    res.pop("graph", None)
    if isinstance(res.get("recovery"), dict):
        res["recovery"].pop("graph", None)
    if isinstance(res.get("burst"), dict):
        res["burst"].pop("waveform", None)
    return r


def main(src: Path) -> None:
    n = 0
    for store in ("an", "ax", "ay", "ae", "ao", "dc"):
        made = json.loads((src / f"{store}.json").read_text(encoding="utf-8"))
        proj = next(x for x in (src / store / "d").iterdir() if x.is_dir())
        for label, (page, rid) in made.items():
            if label.startswith("_") or page not in PAGES or not rid:
                continue
            rec = json.loads((proj / "runs" / f"{rid}.json").read_text(encoding="utf-8"))
            with gzip.open(HERE / f"analog2_{store}_{label}.json.gz", "wt", encoding="utf-8") as f:
                json.dump(slim(rec), f)
            n += 1
    print(n, "fixtures")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
