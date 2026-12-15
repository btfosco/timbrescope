"""What the window shows of how a spectrum was read ([design F4/F5 2, 4 and 5], the window's side): the leakage
message on the tile of each reading it flags, the four costs of the window
the readings were read through, the blocks' overlap and the averages in effect, worded alike for blocks that overlap
and for a run's, each its own capture; and the help's window figures held to qa403.measure.window_costs.

The results are made by the engine's own analysis of the simulated analyzer (qa403/fake.py), as
tests/test_window_leakage.py makes them, and drawn by the window's scripts in JavaScriptCore with the stand-in page of
tests/test_dac_window_pages.py, so the window's readability check (QA.unreadable) reads what is drawn."""
import json
import math
import re
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("matplotlib")                    # the app's server pulls in the plots

from test_dac_window_pages import window  # noqa: E402  (skips off macOS)
from test_window_js import HELP, JS  # noqa: E402
from test_window_leakage import FS, _outside, make_qa  # noqa: E402

from app import dacviews as DV  # noqa: E402
from app import engine as E  # noqa: E402
from app import readings  # noqa: E402
from app import settings as ST  # noqa: E402
from app import words as W  # noqa: E402
from app.client import Client  # noqa: E402
from app.controller import Controller  # noqa: E402
from app.server import AppServer  # noqa: E402
from app.store import Store  # noqa: E402
from qa403 import measure as M  # noqa: E402

LEAK_HEAD = "Limited by the window’s leakage"


@pytest.fixture
def app(tmp_path):
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    c = Client(api_file=tmp_path / "api.json")
    c.new_project("Window shows", dut="device", device="A line stage")
    yield c, ctl, tmp_path
    ctl.shutdown()
    srv.stop()


def _js(obj) -> str:
    return json.dumps(obj, default=lambda o: o.item() if isinstance(o, np.generic) else str(o))


def tiles_of(app, page, res, extra=""):
    """The page's tiles drawn from `res` (an engine result), read back: key, head, rows, foot, the leakage line and the
    (i) topics; and what QA.unreadable finds."""
    c, ctl, tmp = app
    body = ("QA.S.results[" + json.dumps(page) + "] = { results: " + _js(res) + " }; QA.S.server.view.page = " + json.dumps(page) + ";" + extra
            + " var t = __tilesRead(" + json.dumps(page) + ");"
            + " var body = __lay(t.html);"
            + " t.tiles.forEach(function (x, i) { var el = __select(body, '#tiles .tile')[i]; var lk = el.querySelector('.tleak');"
            + "   x.leak = lk ? lk.textContent : null; x.leakTopic = lk && lk.querySelector('.info') ? lk.querySelector('.info').getAttribute('data-topic') : null;"
            + "   x.info = el.querySelector('.tile-head .info') ? el.querySelector('.tile-head .info').getAttribute('data-topic') : null; });"
            + " t.bad = (__lay(t.html), QA.unreadable()); delete t.html; return t;")
    return window(tmp, body, ctl.state(), c.schema())


def by_key(t):
    out = {}
    for x in t["tiles"]:
        out.setdefault(x["key"], x)
    return out


def hint_of(app, page, res):
    c, ctl, tmp = app
    return window(tmp, "QA.S.results[" + json.dumps(page) + "] = { results: " + _js(res) + " }; QA.S.server.view.page = " + json.dumps(page) + ";"
                  " QA.report = function (where, e) { throw e; }; document.getElementById('plot').clientWidth = 0; QA.graph.render(" + json.dumps(page) + ");"
                  " var M = QA.graph.model(); return { hint: M.hint, chip: M.chip };", ctl.state(), c.schema())


# ---- 1. the leakage message on its tiles -----------------------------------------------------------------------------

def _leak_words(lk, keys):
    """What the window says of one channel's flags among `keys`, from the result's figures (tiles.js leakSaid)."""
    each = lk["each"]
    worst = max(keys, key=lambda k: each[k]["leakDbc"] - each[k]["floorDbc"])
    x = each[worst]
    if x["per"] == "band":
        return f"leaks {W.sig(x['leakDbc'], 3)} dBc in all into the bins read, the floor there {W.sig(x['floorDbc'], 3)} dBc in all"
    return f"leaks up to {W.sig(x['leakDbc'], 3)} dBc a bin into the bins read, the floor there {W.sig(x['floorDbc'], 3)} dBc a bin"


def test_a_reading_limited_by_the_window_s_leakage_says_so_on_its_tile_and_its_figure_stands(app):
    raw, s = _outside("Flat top")                        # an outside tone between bins through the flat top: THD+N is flagged
    r = E.ANALYSE["thd"](raw, s)
    assert all(r["channels"][c]["leakLimited"] and "thdn" in r["channels"][c]["leakLimited"]["readings"] for c in "LR")
    t = tiles_of(app, "thd", r)
    assert t["bad"] == [], t["bad"]
    tiles = by_key(t)
    thdn = tiles["thdn"]
    assert thdn["leak"] and thdn["leak"].startswith(LEAK_HEAD) and thdn["leakTopic"] == "leak_limited"
    for c in "LR":
        lk = r["channels"][c]["leakLimited"]
        # in the words the result carries: the readings, the window named, the tone, the leak's size and the floor
        part = next(p for p in thdn["leak"].split(" · ") if p.startswith(c + ": "))
        assert "THD+N" in part and "through Flat top" in part and "997" in part, part
        assert _leak_words(lk, ["thdn"]) in part, (part, lk["each"]["thdn"])
    # the harmonics flagged are said on the THD tile, by their names; a tile none of whose readings is flagged says nothing
    hs = sorted({k for c in "LR" for k in r["channels"][c]["leakLimited"]["readings"] if re.fullmatch(r"H\d+", k)})
    if hs:
        assert tiles["thd"]["leak"] and all(h in tiles["thd"]["leak"] for h in hs)
    else:
        assert tiles["thd"]["leak"] is None
    for k in ("level", "snr", "sinad", "harm_groups"):
        assert tiles[k]["leak"] is None, k
    # a flag: the figures are the same as with the message taken out of the result
    quiet = json.loads(_js(r))
    for c in "LR":
        quiet["channels"][c]["leakLimited"] = None
    q = by_key(tiles_of(app, "thd", quiet))
    assert q["thdn"]["leak"] is None and q["thdn"]["rows"] == thdn["rows"] and q["thd"]["rows"] == tiles["thd"]["rows"]


def test_a_reading_not_marked_shows_nothing_and_noise_and_hum_flags_its_density(app):
    # the analyzer's own tone on a bin through Hann leaks nothing: no tile carries the message
    s = ST.validate_patch(ST.defaults(), {"thd": {"level": -6.0, "fft": 32768, "range": 0, "xtalk": "Off"}})
    r = E.ANALYSE["thd"](E.ACQUIRE["thd"](E.Ctx(make_qa(seed=2, distortion=(1e-4, 3e-5)), s)), s)
    t = tiles_of(app, "thd", r)
    assert t["bad"] == [] and all(x["leak"] is None for x in t["tiles"])
    # Noise & hum: a tone beside the hum leaks into the density's bins; the density's cards say so, the hiss's not (its
    # cards since 0.12.0: their standing)
    from app import present as PR
    s = ST.validate_patch(ST.defaults(), {"noise": {"fft": 32768, "avg": 2, "mains": 60, "win": "Hann"}})
    r = E.ANALYSE["noise"](E.ACQUIRE["noise"](E.Ctx(make_qa(seed=4, hum=[(60.0, 3e-5), (1000.37, 1e-2)]), s)), s)
    lk = r["channels"]["L"]["leakLimited"]
    keys = [k for k in lk["readings"] if k.startswith("density:")]
    assert keys and "hiss" not in lk["readings"]
    p = PR.present("noise", {"results": json.loads(_js(r))})
    figs = {f["id"]: f for f in p["figures"]}
    for k in keys:
        x = figs[k]["per"].get("L") or figs[k]["per"]["LR"]
        assert x["standing"] == "limited by the window" and x["why"] == "a line leaks through the window into it", (k, x)
    assert all((c or {}).get("standing") != "limited by the window" for c in figs["hiss"]["per"].values())


def _planted(res, page, flags):
    """`res` with each channel's leakLimited made by engine.leak_summary from `flags` (the readings' own figures), as
    the analysis gives it: the hiss and a density point are flagged by real captures only slowly."""
    out = json.loads(_js(res))
    sp = SimpleNamespace(window="hann" if page == "noise" else "flattop")
    for c in "LR":
        out["channels"][c]["leakLimited"] = json.loads(_js(E.leak_summary(sp, 60.0 if page == "noise" else 997.3, flags)))
    return out


def test_the_hiss_s_flag_shows_on_hum_and_hiss_and_the_1_khz_density_s_on_residual_levels(app):
    band = {"leakDbc": -80.0, "floorDbc": -85.0, "per": "band"}
    d1k = {"leakDbc": -120.0, "floorDbc": -121.0, "per": "bin"}
    d100 = {"leakDbc": -110.0, "floorDbc": -125.0, "per": "bin"}
    # Noise & hum: the hiss and each density point flagged stand "limited by the window" on their own cards (since
    # 0.12.0), the 10 kHz density, not flagged, as measured
    from app import present as PR
    r = _planted(_noise_raw(False), "noise", {"hiss": band, "density:1000": d1k, "density:100": d100})
    figs = {f["id"]: f for f in PR.present("noise", {"results": r})["figures"]}
    for k in ("hiss", "density:1000", "density:100"):
        read = [c for c in figs[k]["per"].values() if c.get("value") is not None]
        assert all(c["standing"] == "limited by the window" for c in read) and (read or k == "density:100"), (k, figs[k]["per"])
    assert all(c["standing"] == "measured" for c in figs["density:10000"]["per"].values() if c.get("value") is not None)
    # Level & distortion: Residual levels shows the density at 1 kHz alone, so it carries that flag and no other
    raw, s = _outside("Flat top")
    r = _planted(E.ANALYSE["thd"](raw, s), "thd", {"density:1000": d1k, "density:100": d100})
    t = tiles_of(app, "thd", r)
    assert t["bad"] == [], t["bad"]
    rl = by_key(t)["residual_levels"]["leak"]
    assert rl and rl.startswith(LEAK_HEAD) and "Noise spectral density at 1 kHz, through Flat top the tone at 997.3 Hz" in rl, rl
    assert "Noise spectral density at 100 Hz" not in rl and _leak_words({"each": {"density:1000": d1k}}, ["density:1000"]) in rl, rl
    r = _planted(E.ANALYSE["thd"](raw, s), "thd", {"density:100": d100})
    assert by_key(tiles_of(app, "thd", r))["residual_levels"]["leak"] is None


def test_the_help_says_when_the_pilots_confirm_as_the_pilots_check_decides():
    """dac_path_words: the pilots' "confirmed", "cannot tell" and "failed", as dac.clock.blocks.pilot_slip decides them:
    the threshold six times the scatter the fit allows, 5 ns at the least; a departure over it that is not a whole number
    of frames cannot tell; whole frames failed; pilots that couldn't show one frame cannot tell."""
    from dac import thresholds as TH
    from dac.clock.blocks import pilot_slip
    words = " ".join(HELP["topics"]["dac_path_words"]["paras"])
    times = {6: "six"}[int(TH.BLOCK_SCATTER_TIMES)]
    floor = f"{TH.BLOCK_FLOOR_S * 1e9:g} ns"
    assert (f"confirmed where the second pilot lands within {times} times the scatter the clock’s fit allows ({floor} at the "
            "least) of where the first predicts it, and a slip of one frame would have shown") in words
    assert ("cannot tell where it lands further off by what is not a whole number of frames (the clock moving between "
            "the pilots), or where the pilots couldn’t show a slip of one frame") in words
    assert "failed where it is off by a whole number of frames: a slip between the pilots" in words
    assert "closer than a frame" not in words
    f, rate = 1000.0, 48000

    def word(dep_s, scatter_s=None):
        return pilot_slip(0.0, 2 * math.pi * f * dep_s, 0.0, f, rate, scatter_s=scatter_s)["word"]
    # the floor alone, then six times the scatter
    assert word(0.9 * TH.BLOCK_FLOOR_S) == "confirmed" and word(1.1 * TH.BLOCK_FLOOR_S) == "cannot tell"
    sc = 2e-9
    assert word(0.9 * TH.BLOCK_SCATTER_TIMES * sc, sc) == "confirmed" and word(1.1 * TH.BLOCK_SCATTER_TIMES * sc, sc) == "cannot tell"
    # far closer than a frame, yet over the threshold and no whole number of frames: not confirmed
    assert word(5e-6) == "cannot tell"
    assert word(1.0 / rate) == "failed" and word(-2.0 / rate) == "failed"
    # on time, but the pilots too loose to show a slip of one frame
    assert word(0.0, 10e-6) == "cannot tell"


# ---- 2. the overlap and the averages in effect -----------------------------------------------------------------------

def _noise_raw(live):
    n, m = 8192, 4
    rec = 1e-5 * np.random.default_rng(1).standard_normal(n + 3 * (n // 8))
    hop = n // 8
    arrs = {c: np.stack([rec[i * hop:i * hop + n] for i in range(m)]).astype(np.float32) for c in "LR"}
    starts = [i * hop for i in range(m)] if live else [i * n for i in range(m)]
    meta = {"input_range": 0, "fft": n, "avg": m, "overloaded": False, "block_starts": starts, "block_segments": [0] * m,
            "in_wiring": "balanced", "load_ohms": 0.0, "live": live}
    s = ST.validate_patch(ST.defaults(), {"noise": {"fft": n, "avg": m, "mains": 60, "win": "Hann"}})
    return E.analyse_noise(E.Raw("noise", FS, arrs, meta), s)


@pytest.mark.parametrize("live", [True, False])
def test_the_overlap_and_the_averages_in_effect_print_beside_the_result_alike_for_both_kinds_of_average(app, live):
    r = _noise_raw(live)
    words = readings.averaging_text(r["overlapPct"], r["effectiveAverages"], r["blocksAveraged"])
    assert words.startswith("87.5 %: ") if live else words == "0 %: 4 averages, each block its own capture"
    # (since 0.12.0 in the noise card's Detail, as the run kept them)
    from app import present as PR
    noise = next(f for f in PR.present("noise", {"results": json.loads(_js(r))})["figures"] if f["id"] == "noise")
    assert ["Averages", words] in noise["detail"], noise["detail"]
    # and in the line under the graph's title, the same words
    assert ("blocks’ overlap " + words) in hint_of(app, "noise", r)["hint"]


@pytest.mark.parametrize("periodic,overlap", [("Random", 50.0), ("Periodic", 0.0)])
def test_the_noise_method_s_response_prints_its_overlap_on_each_channel_and_under_its_graph(app, periodic, overlap):
    # random noise: Hann blocks overlapping by half; periodic: each period its own capture, the count as set
    s = ST.validate_patch(ST.defaults(), {"fr": {"method": "Noise", "level": -10.0, "periodic": periodic}})
    r = E.ANALYSE["fr"](E.ACQUIRE["fr"](E.Ctx(make_qa(seed=6), s)), s)
    C = r["channels"]
    assert all(C[c].get("effectiveAverages") is not None and C[c]["overlapPct"] == overlap for c in "LR")
    # (since 0.15.0 in the response's presentation: the averages in effect a figure, its overlap beside it)
    from app import present as PR
    av = next(f for f in PR.present("fr", {"results": json.loads(json.dumps(r))})["figures"] if f["id"] == "averages")
    for ch, cell in av["per"].items():
        x = C["L" if ch == "LR" else ch]                     # (L and R alike: one cell, LR)
        assert cell["why"] == "overlap " + readings.averaging_text(x["overlapPct"], x["effectiveAverages"], x["averages"]), (ch, cell)
    assert ("overlap " + readings.averaging_text(C["L"]["overlapPct"], C["L"]["effectiveAverages"], C["L"]["averages"])) in hint_of(app, "fr", r)["chip"]


def test_the_window_s_words_for_the_figures_are_the_analysis_s(app):
    """The window prints what app/readings.py and app/engine.py print: the averaging words, the reading names in the
    leakage message and the windows' names."""
    c, ctl, tmp = app
    cases = [(87.5, 2.4332, 8), (0.0, 4.0, 4), (0.0, 1.0, 1), (50.0, 9.5238, 18), (None, 3.0, 3), (75.0, 1.0, 2), (0.0, 2.7, 4)]
    pts = [{"remainderBlocks": 10, "remainderPoints": 32768, "overlapPct": 50.0, "effectiveAverages": 9.5238},
           {"remainderBlocks": 1, "remainderPoints": 8192, "overlapPct": 0.0, "effectiveAverages": 1.0},
           {"remainderBlocks": 14, "remainderPoints": 131072, "overlapPct": 66.1, "effectiveAverages": 13.3132}]
    procs = ["spectra.x13_folding", "spectra.x16_pairs", "aes17more.mod_dist", "aes17more.power_line"]
    names = ["thdn", "hiss", "density:100", "density:1000", "density:10000", "H3"]
    ans = window(tmp, "return { avg: " + json.dumps(cases) + ".map(function (x) { return QA.averagingText(x[0], x[1], x[2]); }),"
                 " names: " + json.dumps(names) + ".map(QA.leakName), titles: QA.WIN_TITLE,"
                 " gone: [typeof QA.dacAveragingWords, typeof QA.dacProcedureTitle] };",
                 ctl.state(), c.schema())
    assert ans["avg"] == [readings.averaging_text(*x) for x in cases]
    assert ans["names"] == [E.reading_name(k) for k in names]
    assert ans["titles"] == {v: k for k, v in ST.WINDOW_KEYS.items()}
    # (a DAC record's averaging words and procedure titles: since 0.14.0 said by the record itself, in app.dacviews' words,
    # on every DAC page's Every reading; the window words neither)
    assert ans["gone"] == ["undefined", "undefined"]
    assert [DV._averaging_words(e) for e in pts][1] == "1 block of 8192 points, 1 effective average" and DV._procedure_title(procs[2])


# ---- 3. the window's four costs where the result names its window ----------------------------------------------------

def _wide(bins, n, fs):
    hz = bins * fs / n
    return f"{W.sig(bins, 3)} bins (" + (f"{W.sig(hz / 1000, 3)} kHz" if hz >= 1000 else f"{W.sig(hz, 3)} Hz") + ")"


@pytest.mark.parametrize("win,read", [("Kaiser 14", "kaiser14"), ("Rectangle", "hann")])
def test_the_four_costs_of_the_window_the_readings_were_read_through_stand_beside_them(app, win, read):
    raw, s = _outside(win)
    r = E.ANALYSE["thd"](raw, s)
    n = r["windowCosts"]["n"]
    cst = M.window_costs(read, n)
    assert r["windowCosts"] == cst.to_json()
    t = tiles_of(app, "thd", r)
    assert t["bad"] == [], t["bad"]
    w = by_key(t)["window_costs"]
    title = {v: k for k, v in ST.WINDOW_KEYS.items()}[read]
    assert w["head"] == title + " window" and w["info"] == "win"
    row = w["rows"][0]
    assert row["val"] == W.sig(cst.highest_side_lobe_db, 3) and row["unit"] == "dB" and "−" in row["val"]
    for said in ("peak sidelobe level", f"main lobe {_wide(cst.main_lobe_bins, n, FS)} wide", f"ENBW {_wide(cst.enbw_bins, n, FS)}",
                 f"worst error between bins {W.sig(cst.between_bins_db, 3)} dB"):
        assert said in row["sub"], (said, row["sub"])
    assert w["foot"].startswith(f"At {n // 1024}k points and 48 kHz")
    if title == win:
        assert "the window the acquisitions were read through" in w["foot"]
    else:
        assert f"read through {title} in place of the {win} chosen" in w["foot"]
    # the selector's words and units (panels.js winCostsHtml), the same four
    panels = (JS / "panels.js").read_text(encoding="utf-8")
    assert all(p in panels for p in ("main lobe ", " wide; equivalent noise bandwidth (ENBW) ", "worst error between bins ", "peak sidelobe level "))


def test_the_graph_names_the_window_the_run_was_made_with(app):
    raw, s = _outside("Kaiser 14")
    r = E.ANALYSE["thd"](raw, s)
    c, ctl, tmp = app
    ctl.patch_settings({"thd": {"win": "Hann"}})              # the page's setting moved on since the run
    assert "Kaiser 14 window" in hint_of(app, "thd", r)["hint"]


# ---- 5. the help's window figures, against window_costs --------------------------------------------------------------

def test_the_help_s_window_figures_are_the_windows_own():
    topics = HELP["topics"]
    win = " ".join(topics["win"]["paras"])
    assert "165" not in win and "170 dB" in win
    n = 65536
    side = {k: -M.window_costs(k, n).highest_side_lobe_db for k in ("kaiser5", "kaiser7", "kaiser14", "equiripple")}
    m = re.search(r"Kaiser 5 is close to Hamming \(a narrow peak, skirts (\d+) dB down\), Kaiser 7 close to Hann’s width with skirts (\d+) dB "
                  r"down, and Kaiser 14 is like Blackman-Harris, a wide peak with skirts about (\d+) dB down", win)
    assert m, "the Kaiser sentence"
    assert [int(x) for x in m.groups()] == [round(side["kaiser5"]), round(side["kaiser7"]), round(side["kaiser14"])]
    # the Equiripple: 170 dB at every length [design F4/F5 2], its peak about six and a half bins either side
    assert re.search(r"holds every sidelobe the same distance down, 170 dB, at every FFT size", win)
    for length in (4096, 65536, 65537):
        assert -M.window_costs("equiripple", length).highest_side_lobe_db == pytest.approx(170.0, abs=0.05)
    assert "about six and a half bins either side" in win and M.window_costs("equiripple", n).main_lobe_bins / 2 == pytest.approx(6.5, abs=0.1)
    assert "Equiripple, for side lobes 170 dB down" in win
    # the flat top reads a tone's level within a hundredth of a dB wherever it falls
    assert "within a hundredth of a dB" in win and abs(M.window_costs("flattop", n).worst_in_bin_db) <= 0.01
    # the line that no window removes the skirts the analyzer's own gain wander leaves near a tone
    assert re.search(r"no window, the Equiripple included, takes them away", win) and "gain wandering" in win
    # the window topic says a result shows the four costs
    assert "in a card named for the window" in win
    # the overlap figures: Heinzel's recommended overlaps [Heinzel 2002, section 10, Table 2], and eight Hann blocks an
    # eighth of a block apart
    ov = " ".join(topics["overlap_figures"]["paras"])
    assert f"Hann {W.sig(100 * M.recommended_overlap('hann'), 3)} %" in ov and f"Blackman-Harris {W.sig(100 * M.recommended_overlap('blackmanharris'), 3)} %" in ov
    eff = M.effective_averages("hann", 8192, 8, overlap=7 / 8)
    assert f"about {eff:.1f} averages in effect" in ov
    assert readings.averaging_text(87.5, 2.43, 8) in ov and readings.averaging_text(0.0, 4, 4) in ov
    # the leakage message's topic: the margin as the analysis takes it, and where the window shows it
    lk = " ".join(topics["leak_limited"]["paras"])
    assert f"less {M.LEAK_MARGIN_DB:g} dB" in lk and "under the foot of the card" in lk
    assert topics["leak_limited"]["title"] == LEAK_HEAD and "Limited by the window’s leakage" in (JS / "tiles.js").read_text(encoding="utf-8")
