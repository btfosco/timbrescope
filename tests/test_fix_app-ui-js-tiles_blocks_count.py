"""The noise tile's 'Across the blocks' foot gives the blocks' effective number of averages where they overlap. That
figure is Welch's count for one bin of the spectrum [design F4/F5 5]; the band's noise readings the tile lists can be
more correlated and amount to fewer (eight rectangular blocks at 87.5 % overlap: 1.97 for a bin, about 1.5 for the
band's noise; tests/test_fix_qa403-measure_block_count.py). The foot called the count 'independent' readings."""
import json

from test_window_js import app, bench, run  # noqa: F401  (skips off macOS)


def test_the_blocks_foot_names_the_count_a_bins_effective_averages(app):
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(noise={"fft": 8192, "avg": 8})
    c.run("noise", wait=True)
    noise = c.results("noise")
    blocks = noise["results"]["channels"]["L"].get("blocks")
    assert blocks and blocks["n"] == 8
    # as live listening at the Faster hop gives them: the blocks overlap and their effective count is a bin's
    for ch in noise["results"]["channels"].values():
        if isinstance(ch, dict) and ch.get("blocks"):
            ch["blocks"].update(overlap=0.875, effective=1.969, independent=2)
    tiles = run(tmp, c, ctl, "QA.S.results.noise = " + json.dumps(noise) + "; return QA.tiles('noise');")
    assert "the blocks overlap: about 2 effective averages for a spectral bin" in tiles, tiles
    assert "the band’s noise readings can amount to fewer" in tiles
    assert "2 independent" not in tiles
