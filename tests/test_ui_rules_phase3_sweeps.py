"""The sweep pages in the arrangement of Level & distortion (docs/ui-rules.md): Frequency response, Stepped frequency sweep,
Stepped level sweep, Maximum output and Impedance, in a rendering browser (tests/browser.py).

- every setting that a card's Reset card puts back is marked in blue away from its default, in every state in which the page shows the
  setting; the default named under it, its Reset, and Reset card are held to the values and words written out here;
- a default that hangs on another setting (settings.DEFAULT_WHEN: a list of levels in volts or watts, the window with an
  external source) is the one that goes with the settings in force as the app applies the reset, also where a change of the window's
  is still on its way, or another program's arrives meanwhile;
- a default is named with the digits that it needs, and a list of numbers is compared by its numbers;
- where a run through a DAC takes no level of the page, its one line stands under Signal source, not in a card of its own;
- the (i) of every setting says more than the line under the control, all of it is shown, and what it says is what the program does."""
from __future__ import annotations

import json
import math
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_layout_1280_browser as L  # noqa: E402
import test_ui_rules_layout as Y  # noqa: E402
import test_ui_rules_pattern as P  # noqa: E402
import test_ui_rules_text as T  # noqa: E402
from app import engine as E  # noqa: E402
from app import maxout as MO  # noqa: E402
from app import settings as ST  # noqa: E402
from browser import Browser, need_browser  # noqa: E402

PAGES = ("fr", "tvf", "tvl", "maxout", "imp")
# the states in which each page shows every setting that it has a control for
AN, JIG, DAC = "an", "jig", "dac"
BASE = {AN: {"session": {"dut": "device", "device": "Power amplifier", "load": 8, "loadWatts": 0}, "dac": {"source": "Analyzer outputs"}, "path": {"mode": "Balanced"}},
        JIG: {"session": {"dut": "jig", "device": "Woofer", "rs": 100}, "dac": {"source": "Analyzer outputs"}, "path": {"mode": "Unbalanced"}},
        DAC: {"session": {"dut": "none"}, "dac": {"source": "Test files", "player": "This computer", "format": "PCM", "rate": 96000, "bits": 24, "capture": 192000}, "path": {"mode": "Balanced"}}}
STATES = {
    "fr": [(AN, {}), (AN, {"drive": "Output volts", "corr": "On", "view": "Phase"}), (AN, {"drive": "Output watts", "method": "Stepped"}), (AN, {"method": "Noise"}), (AN, {"view": "Spectrogram", "sgTop": "Typed"}), (AN, {"loop": "On"})],
    "tvf": [(AN, {}), (AN, {"drive": "Output volts", "pts": "PPO", "band": "Custom"}), (AN, {"drive": "Output watts", "pts": "N"}), (AN, {"pts": "Custom"}), (AN, {"source": "Outside source", "pts": "31"}),
            (AN, {"source": "Outside source", "fit": "Window"}), (DAC, {"pts": "3"}), (DAC, {"pts": "Custom"})],
    "tvl": [(AN, {}), (AN, {"band": "Custom", "drive": "Output volts"}), (AN, {"drive": "Output watts"}), (AN, {"plan": "Custom"}), (AN, {"plan": "Custom", "drive": "Output volts"}), (AN, {"plan": "Custom", "drive": "Output watts"})],
    "maxout": [(AN, {}), (AN, {"mode": "Across frequency", "band": "Custom"}), (AN, {"mode": "Burst"})],
    "imp": [(JIG, {})],
}
# the settings of these pages that no control of the window sets (panels.js NO_CONTROL, and those the sequence editor alone shows)
UNSEEN = {"fr.emphTop", "tvf.emphTop", "tvf.steadiness", "tvf.source", "tvf.settleFloor", "tvf.settleOn", "tvl.settleFloor", "tvl.settleOn", "maxout.hold", "maxout.confirm", "imp.cin"}
# a value away from the default for a setting whose control is a field
OTHER = {"start": 40, "stop": 15000, "level": -20, "from": -50, "to": -10, "outV": 0.5, "outW": 0.5, "fromV": 0.02, "toV": 0.5, "fromW": 0.02, "toW": 5, "freq": 500, "startLevel": -40, "top": -6, "step": 3, "normHz": 500,
         "marks": "50, 5k", "list": "0.02, 0.2", "nest": "0.1, 0.2", "lo": 30, "hi": 15000, "perOct": 5, "count": 20, "listen": 60, "quiet": 4, "silence": -60, "ref": 500, "fileTone": 5, "fileGap": 1, "fileLevel": -10}

AWAY_ON = {"tvl": {"nest": "200, 2k"}, "tvf": {"list": "30, 3k"}}
# The default of every setting that these pages show, and its words under the control, written out: nothing here asks the program
ISO3, BAND, WIN = ("ISO3", "ISO, every 1/3 octave"), ("20-20k", "20 Hz – 20 kHz"), ("Hann", "Hann")
OFF, LEVEL_0, HZ_20, HZ_20K, HZ_1K = ("Off", "Off"), (0, "0.0 dBV"), (20, "20 Hz"), (20000, "20000 Hz"), (1000, "1000 Hz")
READ = {"range": ("Auto", "Auto"), "win": WIN, "band": BAND, "lo": HZ_20, "hi": HZ_20K, "weight": ("None", "None"), "weightUser": OFF}
STEP = {"nest": ("", "empty"), "dwell": (0, "None"), "floor": ("On", "On"), "fft": (32768, "32k points"), "avg": (1, "None"), "drive": ("Generator", "Generator")}
OUT = {"outV": (1, "1 V"), "outW": (1, "1 W")}
WANT = {
    "fr": dict(OUT, method=("Chirp", "Log sweep"), start=(10, "10 Hz"), stop=(23000, "23000 Hz"), drive=STEP["drive"], level=LEVEL_0, emph=("None", "Flat"), sweeps=(1, "None"),
               len=(131072, "128k points"), fade=(5, "5 ms"), range=(6, "+6 dBV"), ref=("Generator", "Generator"), loop=OFF, loopInversion=("auto", "Automatic"), bwRef=("Passband median", "Passband median"), cal=OFF, target=("Flat", "Flat"),
               corr=OFF, corrOn=("Both inputs", "IN L and IN R"), smooth=("24", "1/24 octave"), norm=("1 kHz", "Relative"), normHz=HZ_1K, marks=("20, 100, 1k, 10k, 20k", "20, 100, 1k, 10k, 20k Hz"),
               delay=("Removed", "Removed"), ppo=ISO3, dwell=(0, "None"), noise=("Pink", "Pink"), nfft=(16384, "16k points"), periodic=("Periodic", "Periodic"), navg=(16, "16"), sgFrame=(2048, "2048 points · 42.7 ms")),
    "tvf": dict(READ, **STEP, **OUT, start=HZ_20, stop=HZ_20K, pts=ISO3, perOct=(24, "24"), count=(50, "50"), emph=("None", "Flat"), level=LEVEL_0, settle=(0.05, "Within 0.05 dB"),
                fftMode=("Fixed", "Fixed"), spacing=("Log", "Log"), regulate=OFF, approach=("Normal", "Adaptive"), listen=(120, "120 s"), quiet=(5, "5 s"), silence=(-50, "−50 dBV"), ref=HZ_1K, fit=("Resample", "On"),
                list=("20, 50, 100, 200, 500, 1k, 2k, 5k, 10k, 20k", "20, 50, 100, 200, 500, 1k, 2k, 5k, 10k, 20k Hz"),
                fileRate=(44100, "44.1 kHz"), fileBits=(24, "24"), fileTone=(3, "3 s"), fileGap=(0.5, "0.5 s"), fileLevel=(-6, "−6 dBFS")),
    "tvl": dict(READ, **STEP, freq=HZ_1K, plan=("Steps", "Uniform steps"), step=(2, "2 dB"), stopAt=OFF, settle=(None, "Off"), fromV=(0.01, "0.01 V"), toV=(1, "1 V"), fromW=(0.01, "0.01 W"), toW=(10, "10 W"),
                list=("-40, -30, -20, -10, -6, -3, 0", "−40, −30, −20, −10, −6, −3, 0 dBV"), to=LEVEL_0, **{"from": (-40, "−40.0 dBV")}),
    "maxout": dict(READ, mode=("One frequency", "One frequency"), freq=HZ_1K, start=HZ_20, stop=HZ_20K, pts=("ISO", "ISO, every 2/3 octave"), metric=("THD+N", "THD+N"), target=(1, "1 % (−40.0 dB)"),
                   startLevel=(-30, "−30.0 dBV"), top=LEVEL_0, fft=(16384, "16k points")),
    "imp": dict(start=(10, "10 Hz"), stop=(23000, "23000 Hz"), level=(-6, "−6.0 dBV"), len=(131072, "128k points"), range=("Auto", "Auto"), smooth=("24", "1/24 octave"), rin=(100000, "100 kΩ")),
}
VOLTS, WATTS = "0.01, 0.03, 0.1, 0.3, 1", "0.01, 0.03, 0.1, 0.3, 1, 3, 10"


def want(page, k, g):
    """(the default of page.k, its words) where the rest of the group is g."""
    if (page, k) == ("tvf", "win") and g["source"] == "Outside source" and g["fit"] == "Window":
        return "Kaiser 14", "Kaiser 14"
    if (page, k) == ("tvl", "list") and g["plan"] == "Custom" and g["drive"] != "Generator":
        return (VOLTS, VOLTS + " V") if g["drive"] == "Output volts" else (WATTS, WATTS + " W")
    return WANT[page][k]


# after a press: the write that it makes sent, answered and drawn (a press is acted on right after the click)
DONE = "const done = async () => { await new Promise((r) => setTimeout(r, 0)); await QA.settled(); QA.render(); QA.renderNow(); };\n"
# every setting that the page shows, taken away from its default by the app, its row and its card read, the row's Reset pressed; and the
# same once more with the card's Reset card. fresh: the group with each setting at its default for the state, but for the settings that
# make the state; def: the defaults that go with it
WALK = """const G = %s, away = %s, states = %s, out = { rows: [], still: [] }, F = QA.S.schema.groups[G];
  const set = (p) => QA.patch('/api/v1/settings', p).then((r) => { QA.takeSettings(r); QA.S.ui.fieldErr = {}; QA.render(); QA.renderNow(); });
  const at = (k) => $('#panels [data-ck="' + G + '.' + k + '"], #panels input[data-set="' + G + '.' + k + '"]'), row = (k) => at(k).closest('.row-in, .row');
  const own = (k) => { const l = at(k) && Array.from(row(k).children).find((x) => x.matches('.own-line')); return l ? clean(l.innerText) : null; };
  const card = (k) => { const b = at(k) && at(k).closest('.panel').querySelector('.panel-defaults'); return b ? { keys: b.dataset.keys.split(','), off: b.disabled, title: b.title } : null; };
  await QA.put('/api/v1/view', { page: G }); await until(() => QA.page() === G); QA.S.ui.folded = {};
  for (const [i, st] of states.entries()) {
    await set(st.base); await set({ [G]: st.fresh });
    const keys = Array.from(new Set($$('#panels .panel:not(details .panel) [data-set^="' + G + '."]').filter((e) => !e.disabled).map((e) => e.dataset.set.split('.')[1]))).filter((k) => F[k].kind !== 'view' && G + '.' + k !== 'tvf.source');       // (tvf.source: two settings in one row, which no Reset card resets)
    keys.forEach((k) => out.still.push({ i, k, line: own(k), blue: row(k).classList.contains('away'), card: card(k), g: plain(QA.settings()[G]) }));
    for (const k of keys) {
      const e = at(k), pick = e.tagName === 'SELECT' ? Array.from(e.options).filter((o) => !o.disabled).map((o) => o.value) : e.matches('.segs') ? Array.from(e.querySelectorAll('button[data-v]')).map((o) => o.dataset.v) : [G === 'tvf' && k === 'nest' && QA.settings().tvf.drive === 'Generator' ? '-10, -20' : away[k]];
      const v = pick.find((x) => String(x) !== String(st.def[k]));
      for (const by of ['row', 'card']) {
        await set({ [G]: { [k]: v } });
        const x = { i, k, by, now: plain(QA.settings()[G]), line: own(k), blue: row(k).classList.contains('away'), card: card(k) };
        const b = by === 'row' ? row(k).querySelector('.own-line [data-act="setting-reset"][data-k="' + k + '"]') : at(k).closest('.panel').querySelector('.panel-defaults');
        if (b) b.click(); await done();
        out.rows.push(Object.assign(x, { got: plain(QA.settings()[G]), left: own(k) }));
        await set({ [G]: st.fresh });
      }
    }
  }
  return out;"""


@pytest.fixture(scope="module")
def served(tmp_path_factory):
    ctl, srv, runs, empty, path = L.serve_kind(tmp_path_factory.mktemp("sweeps"), "an")
    start = {g: dict(ctl.settings[g]) for g in PAGES + ("dac", "session", "path")}
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        def drive(js, w=1440, h=900):
            return b.run(srv.url + "/", w, h, T.READY, [{"eval": "(async () => { " + P.STILL + DONE + js + " })()"}], timeout=600)[0]
        drive.url, drive.token = srv.url, srv.token
        yield ctl, drive, start
    ctl.shutdown()
    srv.stop()


def ask(drive, method, path, body):
    """One request of another program's: (the status, the answer)."""
    req = urllib.request.Request(drive.url + path, json.dumps(body).encode(), {"Authorization": "Bearer " + drive.token, "Content-Type": "application/json"}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


@pytest.fixture
def an(served):
    ctl, drive, start = served
    ctl.patch_settings(start)
    yield ctl, drive
    ctl.patch_settings(start)


# -- the blue mark -------------------------------------------------------------------------------------------------------------------
def at_rest(page, more):
    """The group with each setting that has a control at its default for the state `more`."""
    g = dict({k: f.default for k, f in ST.SCHEMA[page].items() if k not in WANT[page]}, **{k: v for k, (v, _) in WANT[page].items()})
    g.update(more)
    return dict(g, **{k: want(page, k, g)[0] for k in ("win", "list") if k in g and k not in more})


@need_browser
@pytest.mark.parametrize("page", PAGES)
def test_every_default_that_a_row_names_is_what_its_reset_and_its_card_s_put_in(an, page):
    ctl, drive = an
    ctl.set_user_weighting("Curve", [[20, 0], [20000, -3]])              # (Additional user weighting is there with a curve alone)
    states = [{"base": BASE[who], "fresh": at_rest(page, more)} for who, more in STATES[page]]
    for st in states:
        st["def"] = {k: want(page, k, st["fresh"])[0] for k in WANT[page]}
    got = drive(WALK % (json.dumps(page), json.dumps(dict(OTHER, **AWAY_ON.get(page, {}))), json.dumps(states)))
    ctl.set_user_weighting(points=None)
    away = lambda g, keys: [k for k in (x.split(".")[1] for x in keys) if g[k] != want(page, k, g)[0]]       # noqa: E731
    bad = []
    for x in got["still"]:                                                # (at its default: no mark, unless the state itself moved it)
        moved = away(x["g"], x["card"]["keys"]) if x["card"] else None
        if moved is None or f"{page}.{x['k']}" not in x["card"]["keys"] or x["card"]["off"] != (not moved) or (x["line"] is not None) != (x["k"] in moved) or x["blue"] != (x["k"] in moved):
            bad.append(("at rest", x["i"], x["k"], x["line"], x["blue"], moved, x["card"]))
    for x in got["rows"]:
        k, now, keys = x["k"], x["now"], x["card"]["keys"]
        n = len(away(now, keys))
        if x["line"] != f"Default {want(page, k, now)[1]} · Reset" or not x["blue"] or x["left"] is not None or x["card"]["off"] or x["card"]["title"] != (f"Resets {n} settings of this card to their defaults. Undo brings them back." if n > 1 else "Resets 1 setting of this card to its default. Undo brings it back."):
            bad.append((x["i"], k, x["by"], x["line"], want(page, k, now), x["blue"], x["left"], n, x["card"]))
        after = dict(now)                                                 # (Reset card: a default that hangs on others goes with those as it leaves them)
        put = [k] if x["by"] == "row" else sorted((y.split(".")[1] for y in keys), key=lambda y: y in ("win", "list"))
        for y in put:
            after[y] = want(page, y, after)[0]
        if x["got"] != after:
            bad.append((x["i"], k, x["by"], {y: (x["got"][y], after[y]) for y in after if x["got"][y] != after[y]}))
    assert not bad, f"{len(bad)}:\n" + "\n".join(map(str, bad[:30]))
    met = {x["k"] for x in got["rows"]}
    assert met == set(WANT[page]), met ^ set(WANT[page])
    assert {k for k, f in ST.SCHEMA[page].items() if f.kind != "view"} - met == {x.split(".")[1] for x in UNSEEN if x.split(".")[0] == page}


def test_every_sweep_page_is_on_the_list_and_none_of_its_controls_is_an_exception():
    js = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "panels.js").read_text(encoding="utf-8")
    row = js.split("QA.MARKS_DEFAULT = [")[1].split("]")[0]
    assert all(f"'{p}'" in row for p in PAGES), row
    assert not [k for k in list(Y.EXEMPT) + sorted(Y.CHANGES_FORM) if k.split(".")[0] in PAGES]


@need_browser
def test_a_list_of_levels_goes_back_to_figures_in_the_unit_it_is_in(an):
    """The fault: the list of a sweep set in volts or watts at the DUT output got the figures in dBV, which it refuses."""
    ctl, drive = an
    ctl.patch_settings(BASE[AN])
    want = {"Output volts": ("0.01, 0.03, 0.1, 0.3, 1", "V"), "Output watts": ("0.01, 0.03, 0.1, 0.3, 1, 3, 10", "W"), "Generator": ("-40, -30, -20, -10, -6, -3, 0", "dBV")}
    for by, (figures, unit) in want.items():
        ctl.patch_settings({"tvl": {"plan": "Custom", "drive": by, "list": "-9, -5" if unit == "dBV" else "0.2, 0.5"}})
        got = drive("""await QA.put('/api/v1/view', { page: 'tvl' }); await until(() => QA.page() === 'tvl'); QA.S.ui.folded = {}; QA.renderNow(); const f = () => $('#panels input[data-set="tvl.list"]'), row = () => f().closest('.row-in'), before = [f().value, text(row().querySelector('.own-line'))];
          row().querySelector('[data-act="setting-reset"]').click(); await until(() => QA.settings().tvl.list !== before[0]); QA.renderNow();
          return [before, f().value, text(row().querySelector('.field span')), row().classList.contains('away'), $$('#panels .hint.bad').map(text), QA.settings().tvl.drive];""")
        assert got[0][1] == f"Default {figures.replace('-', '−')} {unit} · Reset" and got[1].replace("−", "-") == figures and got[2] == unit, (by, got)
        assert got[3:] == [False, [], by], (by, got)


# a request that changes the settings is noted and held until the test lets it go (go) or fails it (fail); the others pass
HELD = """const real = window.fetch, log = [], held = []; window.fetch = (u, o) => { if (!o || o.method === 'GET' || !/\\/settings(\\/defaults)?$/.test(u)) return real(u, o); log.push(o.method + ' ' + u.replace('/api/v1/', '') + ' ' + o.body);
    return new Promise((a, z) => held.push({ go: () => real(u, o).then(a, z), fail: () => z(new Error('no line')) })); };
  const tick = () => new Promise((r) => setTimeout(r, 40)), next = async (how) => { const h = await until(() => held.shift()); h[how || 'go'](); await tick(); };
  const page = async (p) => { await QA.put('/api/v1/view', { page: p }); await until(() => QA.page() === p); QA.S.ui.folded = {}; QA.render(); QA.renderNow(); };
  const look = (gk) => { QA.render(); QA.renderNow(); const e = $('#panels [data-ck="' + gk + '"], #panels input[data-set="' + gk + '"]'), r = e.closest('.row-in, .row'), u = r.querySelector('.field span'), l = r.querySelector('.own-line'); return [e.value, u ? text(u) : null, l ? text(l) : null]; };
  const reset = (gk) => { const [g, k] = gk.split('.'); $('#panels [data-act="setting-reset"][data-g="' + g + '"][data-k="' + k + '"]').click(); }, choose = (gk, v) => $('#panels [data-ck="' + gk + '"] button[data-v="' + v + '"]').click();
"""


@need_browser
def test_a_reset_pressed_while_a_change_is_on_its_way_goes_with_that_change(an):
    """Level control moved to watts, or Resample to FFT bin turned on, and Reset pressed before the answer: what is stored is the default
    in force as the app applies it, the window expects no other meanwhile, and the row then shows what was stored."""
    ctl, drive = an
    ctl.patch_settings(BASE[AN])
    ctl.patch_settings({"tvl": {"plan": "Custom", "drive": "Output volts", "list": "0.2"}, "tvf": {"source": "Outside source", "fit": "Window", "win": "Flat top"}})
    got = drive(HELD + """const out = {}; try {
        await page('tvl'); out.row = look('tvl.list'); choose('tvl.drive', 'Output watts'); reset('tvl.list'); await tick(); out.sent = log.slice(); out.expected = QA.valueNow('tvl', 'list'); await next(); await next(); await QA.settled(); out.list = look('tvl.list'); out.tvl = plain(QA.settings().tvl);
        await page('tvf'); out.winRow = look('tvf.win'); choose('tvf.fit', 'Resample'); reset('tvf.win'); await tick(); out.window = QA.valueNow('tvf', 'win'); out.drawn = look('tvf.win')[0]; await next(); await next(); await QA.settled(); out.win = look('tvf.win'); out.tvf = plain(QA.settings().tvf);
      } finally { window.fetch = real; } return out;""")
    assert got["row"] == ["0.2", "V", f"Default {VOLTS} V · Reset"] and got["sent"] == ['PATCH settings {"tvl":{"drive":"Output watts"}}'], got
    assert (ctl.settings["tvl"]["drive"], ctl.settings["tvl"]["list"]) == ("Output watts", WATTS) == (got["tvl"]["drive"], got["tvl"]["list"]) and got["list"] == [WATTS, "W", None], got
    assert got["winRow"] == ["Flat top", None, "Default Kaiser 14 · Reset"]
    assert (ctl.settings["tvf"]["fit"], ctl.settings["tvf"]["win"]) == ("Resample", "Hann") == (got["tvf"]["fit"], got["tvf"]["win"]) and got["win"] == ["Hann", None, None], got
    assert got["expected"] == WATTS and got["window"] == got["drawn"] == "Hann", got


@need_browser
def test_a_reset_after_a_change_that_failed_shows_what_was_stored(an):
    """The change before it never arrives: the default stored is the one for volts, and the window says that one from the answer on, also
    while a later change is still on its way."""
    ctl, drive = an
    ctl.patch_settings(BASE[AN])
    ctl.patch_settings({"tvl": {"plan": "Custom", "drive": "Output volts", "list": "0.2"}})
    got = drive(HELD + """const out = {}; try { await page('tvl'); choose('tvl.drive', 'Output watts'); reset('tvl.list'); await tick(); QA.set('tvl', 'dwell', 1); await next('fail'); await next(); await until(() => held.length); out.meanwhile = QA.valueNow('tvl', 'list');
        await next(); await QA.settled(); out.after = look('tvl.list'); } finally { window.fetch = real; QA.S.ui.fieldErr = {}; } return out;""")
    assert ctl.settings["tvl"]["list"] == VOLTS and ctl.settings["tvl"]["drive"] == "Output volts" and ctl.settings["tvl"]["dwell"] == 1
    assert got == {"meanwhile": VOLTS, "after": [VOLTS, "V", None]}


def test_the_route_puts_in_the_default_that_goes_with_the_settings_it_leaves(an):
    ctl, drive = an
    reset = lambda *keys: ask(drive, "POST", "/api/v1/settings/defaults", {"keys": list(keys)})       # noqa: E731
    ctl.patch_settings(BASE[AN])
    ctl.patch_settings({"tvl": {"plan": "Custom", "drive": "Output watts", "list": "2, 3"}, "tvf": {"source": "Outside source", "fit": "Window"}})
    ctl.patch_settings({"tvf": {"win": "Hann"}})
    status, r = reset("tvl.list", "tvf.win")
    assert (status, r["changed"], r["settings"]["tvl"]["list"], r["settings"]["tvf"]["win"]) == (200, 2, WATTS, "Kaiser 14")
    assert ctl.settings["tvl"]["list"] == WATTS and ctl.settings["tvf"]["win"] == "Kaiser 14" and reset("tvl.list", "tvf.win")[1]["changed"] == 0
    # (Reset card resets Level control and Sweep levels as well: the list in dBV goes with those, in whatever order the keys come)
    dbv = WANT["tvl"]["list"][0]
    for keys in (["tvl.list", "tvl.plan", "tvl.drive"], ["tvl.drive", "tvl.plan", "tvl.list"]):
        ctl.patch_settings({"tvl": {"plan": "Custom", "drive": "Output watts", "list": "2, 3"}})
        assert reset(*keys)[0] == 200 and [ctl.settings["tvl"][k] for k in ("list", "plan", "drive")] == [dbv, "Steps", "Generator"]
    ctl.patch_settings({"tvl": {"plan": "Custom", "drive": "Output volts", "list": "2, 3"}})
    assert reset("tvl.drive", "tvl.list")[1]["settings"]["tvl"]["list"] == dbv and ctl.settings["tvl"]["plan"] == "Custom"                 # (the plan stays: a list in dBV)
    assert reset("tvl.list", "tvl.nothing")[0] == 400


def test_no_other_program_s_change_comes_between_a_default_and_its_writing(an, monkeypatch):
    """Another program moves the list from watts to volts just as a Reset has worked out the default in watts: the reset is made whole
    first, or the change is, and never is a list in watts, 10 at the top, left in volts, whose default ends at 1 V."""
    ctl, drive = an
    ctl.patch_settings(BASE[AN])
    ctl.patch_settings({"tvl": {"plan": "Custom", "drive": "Output watts", "list": "0.2"}})
    real, other = ctl.patch_settings, []

    def between(patch, *a, **kw):
        if patch.get("tvl") == {"list": WATTS} and not other:
            other.append(threading.Thread(target=lambda: other.append(ask(drive, "PATCH", "/api/v1/settings", {"tvl": {"drive": "Output volts", "list": "0.2"}}))))
            other[0].start()
            other[0].join(1.5)                                            # (as long as it would take if nothing held it)
        return real(patch, *a, **kw)
    monkeypatch.setattr(ctl, "patch_settings", between)
    status, r = ask(drive, "POST", "/api/v1/settings/defaults", {"keys": ["tvl.list"]})
    other[0].join(30)
    assert status == 200 and other[1][0] == 200 and r["settings"]["tvl"]["list"] == WATTS and r["settings"]["tvl"]["drive"] == "Output watts"
    assert (ctl.settings["tvl"]["drive"], ctl.settings["tvl"]["list"]) == ("Output volts", "0.2")


@need_browser
def test_a_reset_past_the_other_end_of_a_range_is_refused_with_its_cause_and_changes_nothing(an):
    """The start of a search is −30 dBV by default. Below a stop of −40 dBV the settings check does not take it: the page says so, and
    Reset card, which moves both, does."""
    ctl, drive = an
    ctl.patch_settings(BASE[AN])
    ctl.patch_settings({"maxout": {"startLevel": -60, "top": -40}})
    got = drive("""await QA.put('/api/v1/view', { page: 'maxout' }); await until(() => QA.page() === 'maxout'); QA.S.ui.folded = {}; QA.renderNow(); const f = () => $('#panels input[data-set="maxout.startLevel"]'), line = () => { const l = f().closest('.row').querySelector('.own-line'); return l ? text(l) : null; }, X = () => { QA.render(); QA.renderNow(); return [QA.settings().maxout.startLevel, QA.settings().maxout.top, QA.valueNow('maxout', 'startLevel'), line()]; };
      f().closest('.row').querySelector('[data-act="setting-reset"]').click(); await done(); const said = (QA.S.ui.toast || {}).text || '', one = X(); f().closest('.panel').querySelector('.panel-defaults').click(); await done(); return [said, one, X()];""")
    assert "'Start generator level' can't be above 'Stop generator level'" in got[0].replace("’", "'"), got
    assert got[1] == [-60, -40, -60, "Default −30.0 dBV · Reset"] and got[2] == [-30, 0, -30, None], got


RELATIVE = {"thd": {"level": ("10.04", 0)}, "fr": {"level": ("10.04", 0)}, "tvf": {"level": ("10.04", 0)}, "tvl": {"from": ("−29.96", -40), "to": ("10.04", 0)}, "maxout": {"startLevel": ("−19.96", -30), "top": ("10.04", 0)},
            "imp": {"level": ("4.04", -6)}}


@need_browser
def test_a_default_against_the_generator_reference_is_named_with_the_digits_it_needs(an):
    """The reference at −10.04 dBV: 0 dBV is 10.04 dBrG, and the row does not say 10.0, which is −0.04 dBV. Reset stores what is named."""
    ctl, drive = an
    try:
        for page, keys in RELATIVE.items():
            ctl.patch_settings(BASE[JIG if page == "imp" else AN])
            for k, (named, stored) in keys.items():
                ctl.patch_settings({"path": {"genUnit": "dBrG", "genRef": -10.04}, page: {k: -35 if k == "from" else -3}})
                got = drive("""const [p, k] = %s; await QA.put('/api/v1/view', { page: p }); await until(() => QA.page() === p); QA.S.ui.folded = {}; QA.render(); QA.renderNow(); const r = () => $('#panels input[data-set="' + p + '.' + k + '"]').closest('.row'), own = () => { const l = r().querySelector('.own-line'); return l ? text(l) : null; }, was = own();
                  r().querySelector('[data-act="setting-reset"]').click(); await done(); return [was, own(), QA.settings()[p][k]];""" % json.dumps([page, k]))
                assert got == [f"Default {named} dBrG · Reset", None, stored], (page, k, got)
                assert float(named.replace("−", "-")) - 10.04 == pytest.approx(stored)
    finally:
        ctl.patch_settings({"path": {"genUnit": "dBV", "genRef": 0.0}, "thd": {"level": 0.0}})


@need_browser
def test_a_list_with_the_default_s_numbers_is_at_its_default_however_it_was_typed(an):
    """The app takes the typographic minus sign, k and spaces, and stores what was typed: no mark, and the card counts no change."""
    ctl, drive = an
    ctl.patch_settings(BASE[AN])
    ctl.patch_settings({"tvl": {"plan": "Custom"}, "tvf": {"pts": "Custom"}})
    got = drive("""const out = []; for (const [p, k, same, other] of [['tvl', 'list', '−40, −30, −20, −10, −6, −3, 0', '−40, −30, −20, −10, −6, −2, 0'], ['tvf', 'list', '20 50 100 200 500 1000 2000 5000 10000 20000', '20, 50'], ['fr', 'marks', '20; 100; 1000; 10000; 20k', '20, 100']]) {
        await QA.put('/api/v1/view', { page: p }); await until(() => QA.page() === p); QA.S.ui.folded = {}; const f = () => $('#panels input[data-set="' + p + '.' + k + '"]'), d = QA.S.schema.groups[p][k].default;
        for (const v of [d, same, other]) { QA.render(); QA.renderNow(); const e = f(); if (e.value !== v) { e.focus(); e.value = v; e.dispatchEvent(new Event('change', { bubbles: true })); await QA.settled(); e.blur(); } QA.render(); QA.renderNow();
          const r = f().closest('.row-in, .row'), n = /^Resets (\\d+) setting/.exec(f().closest('.panel').querySelector('.panel-defaults').title); out.push([QA.settings()[p][k] === v, r.classList.contains('away'), !!r.querySelector('.own-line'), n ? +n[1] : 0]); } } return out;""")
    # (the plan and the points are away from their defaults, one each)
    for i, n in ((0, 1), (3, 1), (6, 0)):
        assert got[i:i + 3] == [[True, False, False, n], [True, False, False, n], [True, True, True, n + 1]], (i, got)


# -- rows and cards ------------------------------------------------------------------------------------------------------------------
@need_browser
def test_settling_tolerance_has_the_editor_s_short_choices_and_the_same_values(an):
    ctl, drive = an
    ctl.patch_settings(BASE[AN])
    got = drive("""const read = (s) => Array.from($(s).querySelectorAll('button')).map((b) => [b.dataset.v, text(b)]), out = {}, stored = [];
      for (const p of ['tvf', 'tvl']) { await QA.put('/api/v1/view', { page: p }); await until(() => QA.page() === p); QA.S.ui.folded = {}; QA.renderNow(); out[p] = read('#panels [data-ck="' + p + '.settle"]');
        out[p + ' lines'] = $$('#panels [data-ck="' + p + '.settle"] button').map((b) => { const r = document.createRange(); r.selectNodeContents(b); return new Set(Array.from(r.getClientRects()).map((q) => Math.round(q.top))).size; });
        await open({ name: 'a', steps: [{ meas: p, settings: {} }] }); out[p + ' step'] = read('#creator [data-ck="' + p + '.settle"]'); C.close(true); QA.renderNow();
        for (const v of ['0.1', '0.05', '0.01', 'null', '0.1']) { $('#panels [data-ck="' + p + '.settle"] button[data-v="' + v + '"]').click(); await done(); stored.push([p, (await QA.get('/api/v1/settings'))[p].settle, text('#panels [data-ck="' + p + '.settle"] .on')]); } }
      return [out, stored];""", 1280)
    out, stored = got
    assert [out.pop(f"{p} lines") for p in ("tvf", "tvl")] == [[1] * 4] * 2                       # (at the narrowest too, no figure is parted from its unit)
    choices = [["null", "Off"], ["0.1", "Within 0.1 dB"], ["0.05", "Within 0.05 dB"], ["0.01", "Within 0.01 dB"]]
    assert out == {k: choices for k in ("tvf", "tvf step", "tvl", "tvl step")}, out
    each = [[0.1, "Within 0.1 dB"], [0.05, "Within 0.05 dB"], [0.01, "Within 0.01 dB"], [None, "Off"], [0.1, "Within 0.1 dB"]]
    assert stored == [[p] + x for p in ("tvf", "tvl") for x in each] and ctl.settings["tvf"]["settle"] == ctl.settings["tvl"]["settle"] == 0.1, stored


@need_browser
def test_a_level_sweep_through_a_dac_has_no_card_for_its_one_line(an):
    """Its levels are the test's own: one line that cannot be changed, under the format; the frequency sweep keeps its Sweep card."""
    ctl, drive = an
    ctl.patch_settings(BASE[DAC])
    got = drive("""const out = {}; for (const p of ['tvl', 'tvf']) { await QA.put('/api/v1/view', { page: p }); await until(() => QA.page() === p); QA.S.ui.folded = {}; QA.renderNow();
      const cards = $$('#panels > .panel'), rows = (c) => Array.from(c.querySelectorAll('.row-label > span:first-child')).map(text); out[p] = Object.fromEntries(cards.map((c) => [text(c.querySelector('.panel-fold b')), rows(c)])); out[p + ' line'] = text(Array.from(document.querySelectorAll('#panels .row')).find((r) => text(r.querySelector('.row-label span')) === 'Levels').querySelector('.text')); } return out;""")
    assert "Sweep" not in got["tvl"] and got["tvl"]["Signal source"][-2:] == ["Format", "Levels"], got["tvl"]
    assert "Levels" in got["tvf"]["Sweep"] and "Levels" not in got["tvf"]["Signal source"], got["tvf"]
    assert got["tvl line"] == got["tvf line"] == "Set by this test, from the maximum input level"


# -- the text --------------------------------------------------------------------------------------------------------------------------
def test_every_setting_has_a_paragraph_or_lines_of_its_own_that_the_popover_shows_whole():
    """What an (i) opens with, after the explanation: the topic's paragraph for this setting, or a line for each choice; never the
    general paragraph of a topic that several settings share. No paragraph starts with the explanation over again, and none is longer
    than the popover shows (help.js, PARA_MOST)."""
    from app import terms as TM
    most = int((Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "help.js").read_text(encoding="utf-8").split("PARA_MOST = ")[1].split(";")[0])
    lines = {gk.split(",")[0] for c in T.TERMS["choiceLines"] for gk in c["of"]}
    shared = {"fr.view", "imp.view", "fr.target", "imp.range"}                                    # (each the only setting of its topic, or with lines)
    bad = []
    for g in PAGES:
        for k, f in ST.SCHEMA[g].items():
            gk, own = f"{g}.{k}", (T.HELP[f.topic].get("settings") or {}).get(f"{g}.{k}") if f.topic else None
            if f.kind == "view" or gk in ("tvf.source",) or gk in lines | shared or k in ("sgFrame",):
                continue
            hint = TM.hint(g, k) or ""
            if not own:
                if k in ("band", "lo", "hi", "weightUser", "weight", "win", "range"):              # (the shared cards of every page)
                    continue
                bad.append((gk, "no paragraph of its own"))
            elif len(own) > most:
                bad.append((gk, len(own)))
            elif own.split(".")[0].strip().lower() == hint.rstrip(".").lower():
                bad.append((gk, "says its explanation twice"))
    assert not bad, bad


@need_browser
def test_the_popover_of_an_i_shows_the_whole_paragraph_of_its_setting(an):
    ctl, drive = an
    ctl.patch_settings(BASE[AN])
    ctl.patch_settings({"tvf": {"drive": "Output volts"}, "fr": {"view": "Gain"}})
    of = {"fr.normHz": "fr_norm", "tvf.approach": "st_approach", "maxout.startLevel": "maxout_levels"}
    got = drive("""const out = {}; for (const gk of %s) { const p = gk.split('.')[0]; await QA.put('/api/v1/view', { page: p }); await until(() => QA.page() === p); QA.S.ui.folded = {}; QA.render(); QA.renderNow(); const b = $('#panels .info[data-for="' + gk + '"]'); b.scrollIntoView({ block: 'center' }); b.click();
      const e = await until(() => { const x = $('#infoPop'); return shown(x) && x; }); out[gk] = [text(e.querySelector('.pop-name')), Array.from(e.querySelectorAll('.pop-body p')).map((x) => clean(x.textContent).replace(/\u00a0/g, ' '))]; QA.closePop(false); } return out;""" % json.dumps(list(of)))
    assert [got[gk][0] for gk in of] == ["Reference frequency", "Generator level increments", "Start generator level"], got
    for gk, topic in of.items():
        assert T.HELP[topic]["settings"][gk] in got[gk][1], (gk, got[gk])


def said(topic, *keys):
    return [T.HELP[topic]["settings"][k] for k in keys]


def test_what_the_help_says_of_a_sweep_s_level_is_what_the_program_does():
    # the first quiet tones climb by 20 dB, whatever Generator level increments says of the moves after them
    assert {a - b for a, b in zip(E.PROBE_RUNGS_DB, E.PROBE_RUNGS_DB[1:])} == {20.0}
    text, = said("st_approach", "tvf.approach")
    assert "never" not in text and "can rise by 20 dB at a time until the device’s output is detected" in text and "once the device’s gain is known" in text
    # a level needing up to 0.1 dB over the limit is played at it, one further over is not
    assert [E.at_ceiling(x, 0.0) for x in (-1.0, 0.1, 0.11)] == [-1.0, 0.0, None]
    for t in said("drive", "fr.outV", "tvf.outV", "fr.outW", "tvf.outW", "tvl.toV", "tvl.toW") + said("st_step", "tvl.step"):
        assert "up to 0.1 dB more than the Generator level limit" in t and "at the limit" in t, t
    # Maximum output started over the target: one step up is always tried, further where the figure falls, else it comes down
    def search(metric):
        tried = []
        MO._search(lambda lv: (tried.append(lv) or lv, metric(lv), None), -30.0, 0.0, -40.0, lambda *a: None)
        return tried
    noise, dirty = search(lambda lv: -20.0 - (lv + 30.0)), search(lambda lv: -20.0 + (lv + 30.0))
    assert noise[:4] == [-30.0, -27.0, -24.0, -21.0] and dirty[:4] == [-30.0, -27.0, -33.0, -36.0]
    text, = said("maxout_levels", "maxout.startLevel")
    assert "If the distortion is already above the target, it still tries one step up first." in text and "continues upward. If not, it goes down." in text


def test_what_the_help_says_of_a_sweep_s_results_is_what_the_program_does():
    # the gain at the reference is between two points, and the passband's median stands in for it in the bandwidth
    f, gain = [500.0, 700.0, 900.0, 1200.0, 1600.0, 2200.0], [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]
    at = E._interp(f, gain, 1000.0)
    assert at not in gain and 2.0 < at < 3.0 and E.corners(f, gain, "1 kHz")["ref"] == pytest.approx(at, abs=1e-3) and E.corners(f, gain)["ref"] == 2.5
    text, = said("fr_norm", "fr.normHz")
    assert "nearest to it reads 0 dB" not in text and "worked out between the two nearest points" in text and "With Bandwidth reference at Passband median, the bandwidth is measured from the median gain" in text
    # the noise is recorded for each pair of ranges
    class Qa:
        input_range, output_pin, n = None, None, 0
        def set_input_range(self, r): self.input_range = r
        def record(self, n):
            self.n += 1
            return type("Rec", (), {"left": E.np.zeros(8), "right": E.np.zeros(8)})
    class Ctx:
        qa = Qa()
        def check(self): pass
        def progress(self, *a): pass
    raw = E.Raw(meas="tvf", fs=48000, arrays={}, meta={"steps": [{"input_range": 6, "output_range": o} for o in (-2, 8, 8)]})
    E.add_floor(Ctx(), raw, 8)
    assert raw.meta["floor_pairs"] == [[6, -2], [6, 8]] and Ctx.qa.n == 2
    for t in said("sweep_floor", "tvf.floor", "tvl.floor") + [T.HELP["sweep_floor"]["paras"][0]]:
        assert "once for each pair of input range and output range that the sweep used" in t, t


@pytest.mark.parametrize("start", (1.0, 10.0))
def test_a_log_sweep_is_shown_between_the_bounds_that_the_help_gives(an, start):
    ctl, _ = an
    ctl.patch_settings(dict(BASE[AN], fr={"start": start, "stop": 20000.0, "len": 131072, "smooth": "None"}))
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
    assert ctl.wait_job(ctl.run("fr")["id"], 300)["state"] == "done"
    f = ctl.results("fr")["results"]["graph"]["L"]["f"]
    lowest = max(2.0, 1.05 * start)                                       # (a point is the middle of a narrow band: it lies near the bound)
    assert lowest <= f[0] <= 1.1 * lowest and f[-1] == pytest.approx(20000 / 1.05, rel=0.01), (f[0], f[-1])
    for t in said("fr_range", "fr.start", "imp.start"):
        assert "from about 1.05 times this frequency, but never from below 2 Hz" in t
    for t in said("fr_range", "fr.stop", "imp.stop"):
        assert "up to about this frequency divided by 1.05" in t
    assert math.isclose(23000 / 1.05, 21905, abs_tol=1) and "from about 1.05 times the Start frequency, but never from below 2 Hz, to about the Stop frequency divided by 1.05 (10.5 Hz to 21.9 kHz with the default settings)" in T.HELP["fr_range"]["paras"][0]


@need_browser
def test_a_fact_is_no_warning_and_a_refusal_gives_its_cause(an):
    """Spacing with the ISO points, as the page comes: a fact. A search with nothing to try, and a sweep of too many steps: what is wrong
    and what to enter. A level list that a run refuses: the next run says so, and no dash stands for a level."""
    ctl, drive = an
    ctl.patch_settings(BASE[AN])
    got = drive("""const at = (p, more, gk) => { const S = plain(QA.S.server.settings), keep = QA.settings, d = document.createElement('div'); Object.assign(S[p], more); QA.settings = () => S; try { d.innerHTML = QA.panels(p); } finally { QA.settings = keep; } const e = d.querySelector('[data-ck="' + gk + '"], input[data-set="' + gk + '"]'); return Array.from(e.closest('.row, .row-in').querySelectorAll('.hint:not(.expl):not(.own-line)')).map((h) => [h.className, clean(h.textContent)]); };
      const out = { spacing: at('tvf', {}, 'tvf.spacing'), top: at('maxout', { startLevel: -10, top: -20 }, 'maxout.top'), steps: at('tvl', { from: -100, step: 0.1 }, 'tvl.step') }; out.load = (() => { const S = QA.S.server.settings.session, l = S.load; S.load = 0; try { return at('tvl', { drive: 'Output watts' }, 'tvl.step'); } finally { S.load = l; } })();
      await QA.put('/api/v1/view', { page: 'tvl' }); await until(() => QA.page() === 'tvl'); out.next = []; for (const [drive_, list] of [['Generator', '-20, -10'], ['Output watts', '-20, -10'], ['Output watts', '-20, 2'], ['Output watts', '1, 2'], ['Generator', '1, 2']]) {
        QA.takeSettings(await QA.patch('/api/v1/settings', { tvl: { plan: 'Custom', drive: drive_, list } })); QA.render(); QA.renderNow(); out.next.push([Array.from($$('.next-run-rows li')).slice(0, 2).map(text), $$('#panels .row-in .hint.bad').map((h) => clean(h.textContent)).length]); } return out;""")
    assert got["spacing"] == [["hint fact", "Not used: the ISO frequencies already have log spacing."]], got["spacing"]
    assert got["top"][0] == ["hint bad", "✗ Below Start generator level, so the search has no levels to try. Enter that level or a higher one."], got["top"]
    assert got["steps"] == [["hint bad", "✗ A sweep takes at most 400 steps. Enter a larger step size."]] and got["load"] == [["hint bad", "✗ The steps cannot be worked out without the load. Enter it on the Project page."]], got
    refused = [["Nothing to play", "The level list is not valid"], 1]
    assert [got["next"][i] for i in (1, 2, 4)] == [refused] * 3 and [x[1] for x in got["next"]] == [0, 1, 1, 0, 1], got["next"]
    assert got["next"][3][0][0].startswith("1 kHz, stepping from 1.000 W into 8 Ω up to 2.000 W"), got["next"]
