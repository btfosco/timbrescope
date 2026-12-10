"""Every value the settings column writes of a change, written as its control writes it (0.17.0): walked over every
setting that can count as changed on every measurement page, on an analogue project and on a DAC fed test files, with
every choice it has (a number: its default and another). A value fails where a control of the window names it otherwise
(a stored code where the control has a name: "20-20k", 2822400 for DSD64), where it is a bare number of a setting with a
unit, or where it is a value that stands for none written as a number ("0 bits" for not stated). The window's scripts run
as tests/test_window_js.py runs them (JavaScriptCore, macOS)."""
import copy
import json

import pytest

pytest.importorskip("matplotlib")

from test_window_js import app, bench, window_js  # noqa: E402,F401  (skips off macOS)

from app import settings as ST  # noqa: E402

PAGES = list(ST.MEASUREMENTS)


def other(f, v):
    if f.type == "enum":
        return next((c for c in f.choices if c != v), v)
    if f.type == "bool":
        return not v
    if f.type == "number":
        return (v or 0) + 1
    return (v or "") + "x"


def counted(meas, s):
    """(group, key) of every setting a one-key change of which `changes` lists for `meas` against `s`."""
    out = []
    cand = [(meas, k) for k, f in ST.SCHEMA[meas].items() if f.kind in ("run", "analysis")]
    cand += list(ST.SHARED_RUN_KEYS[meas]) + [("dac", k) for k in ST.DAC_ANALYSIS_KEYS]
    for g, k in dict.fromkeys(cand):
        f = ST.SCHEMA[g][k]
        s2 = copy.deepcopy(s)
        s2[g][k] = other(f, s[g][k])
        ch = ST.changes(meas, s2, s)
        if any(c["group"] == g and c["key"] == k for c in ch["run"] + ch["applied"]):
            out.append((g, k))
    return out


def values(f, v0):
    if f.type == "enum":
        return list(f.choices)
    if f.type == "bool":
        return [True, False]
    if f.type == "number":
        return [v0, (v0 or 0) + 1] + ([0] if (v0 or 0) != 0 and (f.lo is None or f.lo <= 0) else [])
    return [v0 or "", "x"]


WALK = r"""
var labels = {};                                   // 'g.k' -> { value: the control's own name for it }
var take = function (html) {
  html.replace(/<select data-set="([a-zA-Z]+\.[A-Za-z0-9]+)"[^>]*>([\s\S]*?)<\/select>/g, function (a, id, opts) {
    opts.replace(/<option value="([^"]*)"[^>]*>([^<]*)<\/option>/g, function (b, v, t) { (labels[id] = labels[id] || {})[QA.unesc(v)] = QA.unesc(t); return b; }); return a; });
  html.replace(/data-set="([a-zA-Z]+\.[A-Za-z0-9]+)" data-v="([^"]*)"[^>]*>([^<]*)<\/button>/g, function (a, id, v, t) { (labels[id] = labels[id] || {})[QA.unesc(v)] = QA.unesc(t); return a; });
};
['session', 'analyzer', 'signal'].concat(QA.MEAS).forEach(function (p) { QA.S.server.view.page = p; try { take(QA.panels(p)); } catch (e) {} });
var bad = [], n = 0, base = QA.S.server.settings;
CASES.forEach(function (c) {
  var pg = c[0], g = c[1], k = c[2], f = QA.S.schema.groups[g][k];
  c[3].forEach(function (v) {
    var s = JSON.parse(JSON.stringify(base)), nw = c[4];
    s[g][k] = nw;
    QA.S.server.settings = s; QA.S.server.view.page = pg;
    var it = { group: g, key: k, label: f.label, was: v, recorded: true, used: true };
    if (f.kind === 'analysis') it.inReadings = true;
    QA.S.server.changes[pg] = f.kind === 'analysis' ? { run: [], applied: [it] } : { run: [it], applied: [] };
    var html = '';
    try { html = QA.panels(pg); } catch (e) { bad.push(pg + ' ' + g + '.' + k + ' ' + v + ': ' + e); return; }
    var at = html.indexOf('data-chg="' + g + '.' + k + '"'); if (at < 0) at = html.indexOf('data-chg-top="' + g + '.' + k + '"');
    if (at < 0) return;                            // (its row folded away or not drawn here: walked where it is)
    var m = /<span class="was-text">[^<]*<b class="num">([\s\S]*?)<\/b>/.exec(html.slice(at));
    if (!m) { bad.push(pg + ' ' + g + '.' + k + ' ' + v + ': no value line'); return; }
    n++;
    var w = QA.unesc(m[1].replace(/<[^>]+>/g, '')), id = g + '.' + k, lab = (labels[id] || {})[String(v)];
    var sent = QA.sentinelWords(g, k, v);
    if (sent !== null && sent !== undefined) { if (w !== sent) bad.push(pg + ' ' + id + ' ' + v + ': "' + w + '" for "' + sent + '"'); return; }
    if (lab !== undefined && w !== QA.choiceAsWritten(g, k, lab)) bad.push(pg + ' ' + id + ' ' + JSON.stringify(v) + ': "' + w + '", its control says "' + lab + '"');
    if (/^[−+-]?\d[\d.,]*$/.test(w) && f.unit) bad.push(pg + ' ' + id + ' ' + v + ': "' + w + '" without its unit ' + f.unit);
    if (!w || /undefined|null|NaN|\[object/.test(w)) bad.push(pg + ' ' + id + ' ' + v + ': "' + w + '"');
  });
});
return { n: n, bad: bad };
"""


@pytest.mark.parametrize("kind", ["amplifier", "dac", "dsd"])
def test_every_value_of_a_change_is_written_as_its_control_writes_it(app, kind):
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(session={"load": 8.0})
    if kind != "amplifier":
        c.set(dac={"source": "Test files", "player": "This computer"})
    if kind == "dsd":
        c.set(dac={"format": "DSD"})
    s = ctl.get_settings()
    cases = []
    for pg in PAGES:
        for g, k in counted(pg, s):
            f = ST.SCHEMA[g][k]
            vs = [v for v in values(f, s[g][k]) if _valid(s, g, k, v)]
            if vs:
                cases.append([pg, g, k, vs, s[g][k]])
    assert len(cases) > 300
    st = ctl.state()
    ans = window_js(tmp, "var CASES = " + json.dumps(cases) + ";" + WALK, st, c.schema(), {})
    assert ans["n"] > 1000, ans["n"]
    print(kind, len(cases), "settings,", ans["n"], "values read")
    assert ans["bad"] == [], "\n".join(ans["bad"][:40]) + f"\n… {len(ans['bad'])} in all"


def _valid(s, g, k, v):
    try:
        ST.validate_patch(s, {g: {k: v}})
        return True
    except ST.SettingsError:
        return False
