"""Every AES17 THD+N prints the notch's Q and shape [AES17 5.2.8; design 10.1; design Decision 8]. The engine keeps
them per channel (notchWords, with the combined Q where the band removed takes it outside 1.2 to 3), but the THD+N
tile's foot left them out unless the notch had been widened, and then gave only its width; and the checks said
nothing of a combined Q outside the range. A 20.5 Hz tone through Hann at 16384 points, 48 kHz, has its lobe removed
±8.79 Hz: with the second-order notch of Q 3 the combined Q is 1.17, under the 1.2 the standard allows."""
import json
import re

from test_window_js import app, bench, run  # noqa: F401  (skips off macOS)


def _low_q_run(c, ctl):
    bench(c, ctl)
    c.set(thd={"freq": 20.5, "notch": "AES17-2020, second-order", "fft": 16384, "win": "Hann"})
    c.run("thd", wait=True)
    return c.results("thd")


def test_the_thdn_tile_prints_the_notch_shape_q_and_its_departure(app):
    c, ctl, tmp = app
    thd = _low_q_run(c, ctl)
    words = thd["results"]["channels"]["L"]["notchWords"]
    assert "combined Q, 1.17" in words and "departs" in words, words
    # the tiles' builder (the Generator page's, a run without a presentation's) prints it in the THD+N tile
    old = {k: v for k, v in thd.items() if k != "present"}
    ans = run(tmp, c, ctl, "QA.S.results.thd = " + json.dumps(old) + "; var h = QA.tiles('thd');"
              " document.getElementById('tiles').innerHTML = h; return { html: h, bad: QA.unreadable() };")
    m = re.search(r'data-tile="thdn".*?(?=<div class="tile[ "])', ans["html"], re.S)
    assert m, ans["html"]
    tile = m.group(0)
    assert "notch Q 3, second-order" in tile, tile
    assert "combined Q, 1.17" in tile and "departs from its notch" in tile, tile
    assert not ans["bad"], ans["bad"]
    # the page drawn from its presentation: the departure beside the THD+N figure, the notch's words in its detail
    ans = run(tmp, c, ctl, "QA.S.results.thd = " + json.dumps(thd) + "; var card = QA.tiles('thd');"
              " QA.S.ui.presentDetail = { thd: { run: QA.S.results.thd.runId, fig: 'thdn' } }; var d = QA.tiles('thd');"
              " document.getElementById('tiles').innerHTML = d; return { card: card, detail: d, bad: QA.unreadable() };")
    assert not ans["bad"], ans["bad"]
    card = re.search(r'data-fig="thdn".*?(?=<div class="pc[ "])', ans["card"], re.S).group(0)
    assert "departs from its notch" in card, card
    assert "combined Q, 1.17" in ans["detail"] and "departs from its notch" in ans["detail"]


def test_the_checks_say_the_combined_q_departs_from_the_standard(app):
    c, ctl, tmp = app
    thd = _low_q_run(c, ctl)
    said = [k["text"] for k in thd["results"]["checks"] if "1.17" in k["text"] and "1.2" in k["text"]]
    assert said and all("AES17-2020" in t for t in said), thd["results"]["checks"]
    assert [k["level"] for k in thd["results"]["checks"] if k["text"] in said] == ["warn"]
