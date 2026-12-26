"""Every value the settings column writes of a change, written as its control writes it (0.17.0): walked over every
setting that can count as changed on every measurement page, on an analogue project, one whose levels are set in volts
and watts, a DAC fed test files and one in DSD, with every choice it has (a number: its default and another), the run's
side and the next run's side alike. Each side is compared with the control itself, drawn by the window with that value:
a choice's own name (cut only where it explains itself, a bare number given its unit), a field's own figure and unit; a
value that stands for none with its words. A setting whose control is not drawn with that value anywhere is counted,
never passed over in silence. The window's scripts run as tests/test_window_js.py runs them (JavaScriptCore, macOS)."""
import copy
import json

import pytest

pytest.importorskip("matplotlib")

from test_window_js import app, bench, window_js  # noqa: E402,F401  (skips off macOS)

from app import settings as ST  # noqa: E402

PAGES = list(ST.MEASUREMENTS)
# values that stand for none, in the words the window says them in (written here, not taken from the window); a DUT input
# word length of 0 is a field of the person's left empty, whose box says "not entered" (0.39.0; it said "not stated")
SENTINELS = {"session.load": {0: "none named"}, "dac.inputBits": {0: "not entered"}, "zout.load2": {0: "no load"}}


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
var OWNER = { path: 'signal', analyzer: 'analyzer', session: 'session', dac: 'dac' };
var unesc = function (t) { return String(t).replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, '&'); };
var rx = function (t) { return String(t).replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); };
// the control of g.k in a page's panels, drawn with settings s: { kind, text, unit } as it is on the screen, or null
var control = function (html, id, v) {
  var sel = new RegExp('<select data-set="' + rx(id) + '"[^>]*>([\\s\\S]*?)</select>').exec(html);
  if (sel) { var o = /<option value="[^"]*" selected[^>]*>([^<]*)<\/option>/.exec(sel[1]); return o ? { kind: 'choice', text: unesc(o[1]) } : null; }
  var seg = new RegExp('data-set="' + rx(id) + '" data-v="' + rx(QA.esc(String(v))) + '"[^>]*>([^<]*)</button>').exec(html);
  if (seg) return { kind: 'choice', text: unesc(seg[1]) };
  var inp = new RegExp('<input data-set="' + rx(id) + '"([^>]*)>(?:<span[^>]*>([^<]*)</span>)?').exec(html);
  if (inp) { var val = /value="([^"]*)"/.exec(inp[1]); return { kind: 'field', text: val ? unesc(val[1]) : '', unit: inp[2] ? unesc(inp[2]) : '' }; }
  return null;
};
var drawn = function (pg, s, g, k, v) {
  var keep = QA.S.server.settings, ch = QA.S.server.changes[pg];
  QA.S.server.changes[pg] = { run: [], applied: [] };
  var s2 = JSON.parse(JSON.stringify(s)); s2[g][k] = v; QA.S.server.settings = s2;
  var got = null;
  [pg].concat(OWNER[g] && OWNER[g] !== pg ? [OWNER[g]] : []).some(function (p) { QA.S.server.view.page = p; try { got = control(QA.panels(p), g + '.' + k, v); } catch (e) { got = null; } return !!got; });
  QA.S.server.settings = keep; QA.S.server.changes[pg] = ch; QA.S.server.view.page = pg;
  return got;
};
// what the column may write for a control's own words: the name whole, or cut where it explains itself, a bare number
// with its unit, an FFT size with "points"; a field's figure, or its list of them (a minus sign for a hyphen) with its unit
var fits = function (w, c, unit) {
  if (c.kind === 'field') return w === (c.text.replace(/(^|, )-(?=\d)/g, '$1−') + (c.unit ? ' ' + c.unit : '')) || (c.text === '' && /^(none|empty)$/.test(w));
  var t = c.text.replace(/ \(recommended\)$/, '');
  if (w === t) return true;
  if (/^[−+-]?\d[\d.,]*$/.test(t) && unit && w === t.replace(/^-/, '−') + ' ' + unit) return true;
  if (/^\d+(?:\.\d+)?[kM]$/.test(t) && w === t + ' points') return true;      // (a control that names a size alone: "64k")
  return [': ', ' · ', ' (', ', '].some(function (cut) { var i = t.indexOf(cut); return i > 0 && (w === t.slice(0, i) || w === t.slice(0, i) + ' points'); });
};
var bad = [], n = 0, absent = [], uncompared = 0, base = QA.S.server.settings;
CASES.forEach(function (c) {
  var pg = c[0], g = c[1], k = c[2], f = QA.S.schema.groups[g][k], id = g + '.' + k, nw = c[4];
  c[3].forEach(function (v) {
    var s = JSON.parse(JSON.stringify(base));
    s[g][k] = nw;
    QA.S.server.settings = s; QA.S.server.view.page = pg;
    var it = { group: g, key: k, label: f.label, was: v, recorded: true, used: true };
    if (f.kind === 'analysis') it.inReadings = true;
    QA.S.server.changes[pg] = f.kind === 'analysis' ? { run: [], applied: [it] } : { run: [it], applied: [] };
    var html = '';
    try { html = QA.panels(pg); } catch (e) { bad.push(pg + ' ' + id + ' ' + v + ': ' + e); return; }
    var at = html.indexOf('data-chg="' + id + '"'); if (at < 0) at = html.indexOf('data-chg-top="' + id + '"');
    if (at < 0) { absent.push(pg + ' ' + id); return; }
    var m = /<span class="was-text"[^>]*>[^<]*<b class="num">([\s\S]*?)<\/b>[^<]*<b class="num">([\s\S]*?)<\/b>/.exec(html.slice(at));
    if (!m) { bad.push(pg + ' ' + id + ' ' + v + ': no value line with both values'); return; }
    n++;
    [[v, unesc(m[1].replace(/<[^>]+>/g, '')), 'this run'], [nw, unesc(m[2].replace(/<[^>]+>/g, '')), 'next run']].forEach(function (side) {
      var val = side[0], w = side[1], where = pg + ' ' + id + ' ' + JSON.stringify(val) + ' (' + side[2] + '): "' + w + '"';
      if (!w || /undefined|null|NaN|\[object/.test(w)) { bad.push(where); return; }
      var sent = (SENTINELS[id] || {})[val];
      if (sent !== undefined) { if (w !== sent) bad.push(where + ' for "' + sent + '"'); return; }
      var ctl = drawn(pg, s, g, k, val);
      if (!ctl) { uncompared++; if (/^[−+-]?\d[\d.,]*$/.test(w) && f.unit) bad.push(where + ' without its unit ' + f.unit); return; }
      if (!fits(w, ctl, f.unit)) bad.push(where + ', its control writes "' + ctl.text + (ctl.unit ? ' ' + ctl.unit : '') + '"');
    });
  });
});
return { n: n, bad: bad, absent: absent, uncompared: uncompared };
"""

KINDS = {
    "amplifier": {},
    "volts and watts": {"tvl": {"plan": "Custom", "drive": "Output watts", "list": "1, 2"}, "thd": {"drive": "Output volts"}},
    "dac": {"dac": {"source": "Test files", "player": "This computer"}},
    "dsd": {"dac": {"source": "Test files", "player": "This computer", "format": "DSD"}},
}


@pytest.mark.parametrize("kind", list(KINDS))
def test_every_value_of_a_change_is_written_as_its_control_writes_it(app, kind):
    c, ctl, tmp = app
    bench(c, ctl)
    c.set(session={"load": 8.0})
    for g, kv in KINDS[kind].items():
        c.set(**{g: kv})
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
    ans = window_js(tmp, "var SENTINELS = " + json.dumps(SENTINELS) + "; var CASES = " + json.dumps(cases) + ";" + WALK, st, c.schema(), {})
    print(kind, len(cases), "settings,", ans["n"], "values read on both sides,", ans["uncompared"], "sides with no control drawn")
    assert ans["absent"] == [], ans["absent"][:20]          # every counted change stands somewhere: a row, a fold or the card
    assert ans["n"] > 1000, ans["n"]
    assert ans["bad"] == [], "\n".join(ans["bad"][:40]) + f"\n… {len(ans['bad'])} in all"


def _valid(s, g, k, v):
    try:
        ST.validate_patch(s, {g: {k: v}})
        return True
    except ST.SettingsError:
        return False
