"""The weighting menu on the THD+N, Noise, THD+N vs frequency and THD+N vs level tiles lists every weighting the
setting takes. CCIR-RMS [AES17 5.2.7] is one of them (app/settings.py WEIGHTS); the menu left it out, so with it set the
browser showed the first entry, Unweighted, beside a CCIR-RMS reading."""
import re

from test_window_js import app, run  # noqa: F401  (skips off macOS)


def test_each_analogue_tile_menu_shows_ccir_rms_when_it_is_the_weighting(app):
    c, ctl, tmp = app
    c.new_project("Menus", dut="device", device="A line stage")
    pages = ("thd", "noise", "tvf", "tvl")
    c.set(**{p: {"weight": "CCIR-RMS"} for p in pages})
    for p in pages:
        html = run(tmp, c, ctl, "return QA.tiles(" + repr(p) + ");")
        m = re.search(r'<select data-set="' + p + r'\.weight"[^>]*>(.*?)</select>', html)
        assert m, (p, html)
        sel = re.findall(r'<option value="([^"]*)" selected>([^<]*)</option>', m.group(1))
        assert sel == [("CCIR-RMS", "CCIR-RMS")], (p, m.group(1))
