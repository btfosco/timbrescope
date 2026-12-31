"""A run's page as the window draws it, for the report (PDF) and the CSV: made from the run's presentation (app.present)
by the rules the window's page follows (app/ui/js/present.js and the run line of pages.js), its words through the
window's word passes (app.shown), its figures as the presentation and app.figs write them. Nothing is judged or
computed again: every name, standing, reason, notice, check and figure is the presentation's, said as the window says
it.

page(meas, rec, pres) -> {
  "title":    the page's name ("Level & distortion"),
  "runLine":  what was measured and how (the window's run line),
  "flags":    [{mark, text}], the run's worst fault, then its reservation,
  "notices":  [{level, mark, text}], one a cause,
  "summary":  the DAC check page's verdict line and its table (a Table), or None,
  "pageNote": what every card is read against, where the page says it once, or "",
  "cards":    a Table: a card a row (its name and stimulus, each channel's figure, how it stands and why),
  "missing":  [line], what the run played and could give no figure for, and what it never played,
  "checksLine": the checks' line ("Checks: 2 confirmed · 1 inconclusive"), "checks": [line], a check a line,
  "tables":   [Table], every reading, the steps, the page's tables, the checks' evidence, the DAC as the run played it,
}
A Table is {title, head, top, numeric, rows, before, after, kind}: head the column names, top [[group, columns]] over
them, numeric the columns of figures (set to the right), rows lists of cells (a row of one cell is a line across the
table; a cell {text, span} stands across that many columns: one figure of both channels, of another kind, or a count),
before and after lines of words said above and under it."""
from __future__ import annotations

import datetime as _dt
import re
from typing import Any, Dict, List, Optional

from . import APP_VERSION
from . import figs as FG
from . import settings as ST
from . import shown as SH
from dac import names as NM

NO_FIGURE = "Measured, no figure"                 # (present.js NO_FIGURE)
CARDS = 8                                         # the cards a page shows at most (present.js CARDS)
ONCE_SAID = "A figure across both columns is one figure, not one for each channel."
SHARED_HEAD = "Applies to several readings"           # what is said once of many readings: the report's head, the CSV's `table` (present.js)
STAND_MARK = {"verified": "✓", "measured": "", "between": "↔", "a bound": "<", "below the noise": "<",
              "limited by the analyzer": "◐", "limited by the test signal": "◐", "limited by the window": "◐",
              "not judged": "○", "withheld": "✗", "clipped": "✗", "not measured": "–"}
_ROW_HEADS = re.compile(r"^(Record|Reading|Channel|Frequency|Generator|Level|Line|Order|Time|Gap|Notch|Input range|Pair|Tones|Label)$")
_FIG = re.compile(r"^[\s<>≥≤−+\-–—\d.,%]*(?:[\d—–][^\s]*)?(?:\s?(?:dB SA-CD|dB FS peak|dB\S*|LSB|V|mV|µV|nV|Hz|kHz|%|bits|ns|ps|µs|ms|s|°|"
                  r"frames?|ppm|ppm/s|[mµnp]?W|nV/√Hz))?$")


def table(title: str, head: List[str], rows: List[List[str]], numeric: Optional[List[int]] = None, top=None,
          before: Optional[List[str]] = None, after: Optional[List[str]] = None, kind: str = "") -> Dict[str, Any]:
    return {"title": title, "head": list(head), "top": [list(g) for g in top or []], "numeric": list(numeric or []),
            "rows": [list(r) for r in rows], "before": [x for x in before or [] if x], "after": [x for x in after or [] if x],
            "kind": kind}


def _s(x: Any) -> str:
    # (a person's typed words keep their mark, app.terms.Typed, through to the CSV's writer, which leaves them as typed)
    from . import terms as _TM
    return "" if x is None else x if _TM.is_typed(x) else str(x)


def span(t: Any, n: int, once: bool = False) -> Dict[str, Any]:
    """A cell standing across n columns: one figure of both channels, of another kind, or a count (once: a figure the
    run names as one with no channel of its own)."""
    return {"text": _s(t), "span": int(n), "once": bool(once)}


def text(c: Any) -> str:
    """A cell's words, whether it stands in one column or across several."""
    return _s(c.get("text")) if isinstance(c, dict) else _s(c)


def is_figure(t: str) -> bool:
    """P.isFigure: a number with its sign and unit, a bound, or a dash."""
    return len(t) <= 24 and bool(re.search(r"\d|^[—–]$", t)) and bool(_FIG.match(t))


def figure_columns(head: List[str], rows: List[List[Any]], numeric: Optional[List[int]] = None) -> List[int]:
    """P.figureColumns: the columns set to the right, the producer's where it names them, else each whose every cell is
    a figure."""
    if numeric is not None:
        return list(numeric)
    out = []
    for i in range(1, len(head or [])):
        cells = [text(r[i]).strip() for r in rows if i < len(r)]
        if rows and all(not t or is_figure(t) for t in cells) and any(cells):
            out.append(i)
    return out


def unsigned0(t: Any) -> str:
    """A figure that is all zeros carries no sign (present.js unsigned0)."""
    return re.sub(r"(^|[\s(<>])[−-](0(?:\.0+)?)(?![\d.])", r"\1\2", _s(t))


def fig_text(c: Optional[Dict[str, Any]]) -> str:
    """A figure's text with its unit, as its card and All results draw it (present.js figText)."""
    c = c or {}
    v = unsigned0(c.get("text") or "—")
    u = c.get("unit")
    if u and v != "—" and u not in v and c.get("kind") not in ("dac", "word", "count"):
        v += ("" if u == "°" else " ") + u
    return v


def _ungrouped(t: Dict[str, Any]) -> List[List[Any]]:
    """P.ungrouped: a table's rows as drawn, a note said once above the rows it covers left out of each."""
    rows = t.get("rows") or []
    groups = t.get("groups") or []
    if not groups:
        return [list(r) for r in rows]
    drop: List[List[str]] = [[] for _ in rows]
    for g in groups:
        for i in g.get("rows") or []:
            if 0 <= i < len(drop):
                drop[i].append(g.get("text"))
    out = []
    for i, r in enumerate(rows):
        r = list(r)
        if drop[i] and r and isinstance(r[-1], str):
            r[-1] = "; ".join(x for x in r[-1].split("; ") if x and x not in drop[i])
        out.append(r)
    return out


class Page:
    """One run's page, its words made by the window's rules (app.shown.Words)."""

    def __init__(self, meas: str, rec: Dict[str, Any], pres: Dict[str, Any], typed: Any = ()):
        self.m, self.rec, self.p = meas, rec, pres or {}
        sess = (rec.get("settings") or {}).get("session") or {}
        self.w = SH.Words(meas, self.p, [rec.get("name"), rec.get("note"), sess.get("device"), sess.get("name")] + list(typed or ()))
        self.tabled = self.p.get("kind") in ("sweep", "tables")
        # a record's words on the DAC check page, as that page says them (app.present_check), before the shared passes
        from . import present_check as PC
        self.rec_words = PC._rec_words if meas == "dac" else (lambda t: t)
        self.dac_only = meas in ("nmod", "oob", "lowlevel", "jtest", "impulse", "dac")

    # -- small words ----------------------------------------------------------------------------------------------------
    def stim_name(self, sid: Any) -> str:
        s = next((x for x in self.p.get("stimuli") or [] if x.get("id") == sid), None)
        return _s((s or {}).get("name"))

    def stand_words(self, f: Dict[str, Any], ch: str) -> str:
        s, c = f.get("said") or {}, (f.get("per") or {}).get(ch) or {}
        if not c.get("standing"):
            return ""
        return ((s.get("perWords") or {}).get(ch) or (s.get("standing") == c.get("standing") and s.get("words")) or c["standing"])

    def chips(self, f: Dict[str, Any]) -> str:
        """The card's standing once, one word for both channels where it is true of both, else each channel's own
        (present.js chips), with its mark."""
        s = f.get("said") or {}
        per = f.get("per") or {}
        if s.get("standing"):
            if s["standing"] == "measured" and not self.tabled and all(not (per.get(ch) or {}).get("unit") for ch in per):
                return ""
            return self._chip(s["standing"], "", s.get("words"), self._sign(f))
        return " ".join(self._chip(w, "" if ch == "LR" else ch, (s.get("perWords") or {}).get(ch), self._sign(f, ch))
                        for ch, w in (s.get("per") or {}).items() if w)

    @staticmethod
    def _sign(f: Dict[str, Any], ch: Optional[str] = None) -> str:
        ks = [ch] if ch else list((f.get("per") or {}).keys())
        for k in ks:
            b = ((f.get("per") or {}).get(k) or {}).get("bound")
            if b in ("<", ">", "≥"):
                return b
        return ""

    @staticmethod
    def _chip(w: str, ch: str, words: Optional[str], sign: str) -> str:
        mk = sign if w == "a bound" and sign else STAND_MARK.get(w, "")
        return (mk + " " if mk else "") + (ch + ": " if ch else "") + (words or w)

    # -- the run line ---------------------------------------------------------------------------------------------------
    def run_line(self) -> str:
        """The window's run line (pages.js runLine) for a kept run: its number, name and time, what was connected, the
        mode it is shown in, an earlier version's, the wiring, then what it played."""
        rec, res, m = self.rec, self.rec.get("results") or {}, self.m
        st = rec.get("settings") or {}
        sess = st.get("session") or {}
        generic = bool(res.get("generic"))
        try:
            when = _dt.datetime.fromisoformat(str(rec.get("created"))).strftime("%d %b %Y %H:%M")
        except ValueError:
            when = _s(rec.get("created"))
        parts = ["Run " + rec["id"] + (f" “{rec['name']}”" if rec.get("name") else "") + (" · " + when if when else "")]
        dut = sess.get("dut")
        if not generic:
            parts.append((sess.get("device") or "device") if dut == "device" else (sess.get("device") or "the part") + " on the impedance jig"
                         if dut == "jig" else "the DAC" if res.get("dac") else "loopback check")
        elif dut == "device" and sess.get("device"):
            parts.append(sess["device"])
        if self.p:
            mode = rec.get("_mode") or (self.p.get("mode") or {}).get("analysis") or "as measured"
            parts.append("recalculated" if mode == "analysed again" else mode)     # (the stored value, as a person reads it)
            if _older(self.p.get("appVersion")):
                parts.append("saved by version " + _s(self.p.get("appVersion")))
        wiring = _wiring(st)
        if wiring:
            parts.append(re.sub(r", (stereo|left only|right only)$", "", wiring) if m == "imp" else wiring)
        if generic:
            d = res.get("dac") or {}
            dev = (d.get("device") or {}).get("name") if isinstance(d.get("device"), dict) else None
            # (the route by the setting's own words, as the window's subtitle: D 0.39.0)
            pl = (((d.get("record") or {}).get("playback") or {}) if isinstance((d.get("record") or {}).get("playback"), dict) else {}).get("player")
            route = ("File playback" + (", manual" if pl == "I play them" else ", automatic" if pl == "This computer" else "")
                     if d.get("route") == "Test files" else "Audio device" + (f", {dev}" if dev else "") if d.get("route") == "Audio device"
                     else f"on {dev}" if dev else str(d.get("route") or ""))
            parts.append((d.get("format") or "a DAC run") + (f", {route}" if route else ""))
        else:
            parts += _played(m, res)
            from . import reanalyse as RA            # (a condition it was measured under that this version no longer has)
            parts += RA.measured_under(m, st, res)
            if res.get("inputRange") is not None:
                parts.append("input " + (f"+{res['inputRange']:g}" if res["inputRange"] else "0") + " dBV")
            if (res.get("averages") or 0) > 1:
                parts.append(f"{res['averages']} averages")
            if ((res.get("xcorr") or {}).get("splitter")):   # (a run stamped as made with the splitter: app.xcorr)
                parts.append("both inputs on one output, by a splitter")
        if rec.get("live"):
            parts.append("saved from continuous mode")
        if rec.get("sequence"):
            parts.append(f"one of a batch, {rec['sequence']}")
        return FG.signed_levels(" · ".join(_s(x) for x in parts if _s(x)), self.w.typed)

    # -- the parts of the first screen --------------------------------------------------------------------------------
    def flags(self) -> List[Dict[str, str]]:
        return [{"mark": _s(x.get("mark")), "level": _s(x.get("level")), "text": self.w.named(x.get("text"))} for x in self.p.get("flags") or []]

    def notices(self) -> List[Dict[str, str]]:
        """The run's notices (present.js noticeHtml): one a cause, its text in the page's words; a run read on balanced
        inputs is told to characterise them as any other (since 0.51.0: each wiring its own record). (The next run's
        notice, of the analyzer as it stands now, is no word of this run's and is left out.)"""
        out = []
        for x in self.p.get("notices") or []:
            if self.p.get("summary") and x.get("cause") == "failed":
                continue                                 # (the check page: a failed check is its row's, said there)
            text = _s(x.get("text"))
            out.append({"level": _s(x.get("level")), "mark": "✗" if x.get("level") == "bad" else "!", "text": self.w.named(text)})
        return out

    def cards(self) -> Dict[str, Any]:
        """The cards as a table: a card a row, its name and the stimulus it was read at, each channel's figure (with its
        second form, where it was read and a dash's reason), how it stands and why, the limit's grade where it graded
        that card."""
        figs = self.card_figures()
        cols = self.columns()
        if figs and all(set(f.get("per") or {}) <= {"L→R", "R→L"} for f in figs):
            cols = ["L→R", "R→L"]                      # (a page whose every card is read each way: a column a direction)
        rows = []
        for f in figs:
            per = f.get("per") or {}
            name = _s(f.get("name")) + (" · " + self.stim_name(f.get("stimulus")) if self.stim_name(f.get("stimulus")) else "")
            cells = {ch: self._card_cell(f, ch) for ch in per}
            one = not (set(per) <= set(cols)) or ("LR" in per and len(per) == 1)
            if one:
                said = "; ".join((("" if ch == "LR" or (len(cols) == 1 and ch == cols[0]) else ch + " ") + t) for ch, t in cells.items())
                row = [name, span(said, len(cols))]
            else:
                row = [name] + [cells.get(c, "") for c in cols]
            how = ": ".join(x for x in (self.chips(f), self._reason(f)) if x)
            grade = self._grade_of(f)
            if grade:
                how = (grade + (" · " + how if how else ""))
            if f.get("note"):
                how = (how + " · " if how else "") + _s(f["note"])
            rows.append(row + [how])
        head = ["Measurement"] + [self.col_name(c) for c in cols] + ["Status"]
        return table("", head, rows, numeric=list(range(1, len(cols) + 1)), kind="cards")

    def card_figures(self) -> List[Dict[str, Any]]:
        """The figures the page shows as cards, in their order (present.js P.cards: at most CARDS, or the page's own
        cardsMost where its set needs more)."""
        figs = [f for f in self.p.get("figures") or [] if f.get("card") and f.get("id") not in self._missing_ids()]
        return sorted(figs, key=lambda f: f.get("order") or 0)[:int(self.p.get("cardsMost") or CARDS)]

    def _card_cell(self, f: Dict[str, Any], ch: str) -> str:
        c = (f.get("per") or {}).get(ch) or {}
        v = unsigned0(re.sub(r"^([<>≥≤])(?=\S)", r"\1 ", _s(c.get("text") or "—")))
        unit = c.get("unit") if c.get("unit") and v != "—" and c.get("unit") not in v and c.get("kind") not in ("dac", "word") else ""
        out = v + (" " + unit if unit else "")
        if c.get("alt"):
            out += " (" + unsigned0(c["alt"]) + ")"
        if c.get("where") and v != "—":
            out += " " + _s(c["where"]) if re.match(r"(read )?at ", _s(c["where"])) else " (" + _s(c["where"]) + ")"
        if v == "—" and c.get("why") and not (f.get("said") or {}).get("reason") and not (c.get("standing") and c["standing"] in _s(c["why"])):
            out += " (" + self.w.said(c["why"]) + ")"
        if c.get("span") and v != "—":
            out += "; " + self.w.said(c["span"])
        return out

    def _reason(self, f: Dict[str, Any]) -> str:
        said = f.get("said") or {}
        r = said.get("cardReason", said.get("reason"))     # (what the card's note says already, said once)
        return self.w.said(r) if r else ""

    def _grade_of(self, f: Dict[str, Any]) -> str:
        """The page's own limit's grade on the figure it graded (present.js gradeChip), with the rule it was graded by."""
        g = self.p.get("grade") or {}
        v = self.rec.get("verdict")
        if g and g.get("state") == "ungraded" and g.get("inForce") and not v and g.get("figure") == f.get("id"):
            # (0.52.0, G4) no verdict: not judged, with its cause, as the window's chip and line say it
            return "Not judged" + (f" ({_s(g['why'])})" if g.get("why") else "")
        if not g or not g.get("inForce") or not v or not g.get("own"):
            return ""
        if g.get("figure") != f.get("id") and f.get("id") not in (g.get("figures") or []):
            return ""
        word = "FAIL" if g["own"] == "fail" else "PASS, marginal" if g["own"] == "marginal" else \
            "PASS on " + _s(g.get("passOn") or "some channels") if g["own"] == "partial" else "PASS"
        return word + (f" (graded: {g['rule']})" if g.get("rule") else "")

    def _missing_ids(self) -> List[str]:
        return [x.get("id") for x in self.p.get("missing") or []]

    def missing(self) -> List[str]:
        """What the run played and could give no figure for, apart from what it never played (present.js page)."""
        gone = self.p.get("missing") or []

        def why(x):
            w = _s(x.get("why"))
            return self.w.said(w) if w and not re.match(r"^not measured in this run$", w, re.I) else ""

        def said(xs):
            by: List[list] = []
            for x in xs:
                w = why(x)
                g = next((b for b in by if b[0] == w), None)
                (g[1].append(_s(x.get("name"))) if g else by.append([w, [_s(x.get("name"))]]))
            return "; ".join((" and " if len(n) == 2 else ", ").join(n) + (f" ({w})" if w else "") for w, n in by)
        no_fig = [x for x in gone if x.get("measured") is True]
        not_run = [x for x in gone if x.get("measured") is not True]
        out = []
        if no_fig:
            out.append(f"{NO_FIGURE}: {said(no_fig)}")
        if not_run:
            out.append("Not measured in this run: " + (said(not_run) if self.dac_only else
                                                      ", ".join(_s(x.get("name")) + (f" ({why(x)})" if why(x) else "") for x in not_run)))
        return out

    def columns(self) -> List[str]:
        return [c[0] for c in self.p.get("columns") or []] or ["L", "R"]

    def col_name(self, c: str) -> str:
        return next((x[1] for x in self.p.get("columns") or [] if x[0] == c), c)

    # -- the checks ---------------------------------------------------------------------------------------------------
    def checks_line(self) -> str:
        """The checks' line (present.js summaryHtml): each result counted with its mark, what failed by name."""
        t = self.p.get("checkTable") or {}
        L = self.p.get("line") or {}
        counts = []
        for w, n in (t.get("counts") or {}).items():
            mk = ((t.get("marks") or {}).get(w) or ["", ""])[0]
            which = t.get("failedNames") or [] if w == "failed" else t.get("notedNames") or [] if w == "noted" else []
            named = (": " + ", ".join(which[:2]) + (f" and {len(which) - 2} more" if len(which) > 2 else "")) if which else ""
            n = t.get("failedCount") if w == "failed" and t.get("failedCount") else n
            counts.append(f"{mk} {n} {w}{named}".strip())
        said = [L.get("head", "") + ": " + _s(self.p.get("stopped"))] if self.p.get("stopped") else []
        said += counts or (["No checks made"] if L.get("head") == "No checks made" else
                           ["Nothing to report: the after-run checks found nothing to say"])
        if L.get("limit") and (self.p.get("grade") or {}).get("inForce"):
            said.append(_s(L["limit"]))
        return "Checks: " + " · ".join(x for x in said if x)

    def check_lines(self) -> List[str]:
        """Each check in one line with its result: the whole run's (its result, where and why), then those made tone by
        tone or step by step (their worst result, and the tones or steps that fell short); the DAC check page's are its
        table."""
        t = self.p.get("checkTable") or {}
        out = []
        for r in t.get("run") or []:
            out.append(self._run_check_line(r))
        cols = {c.get("id"): _s(c.get("name")) for c in t.get("columns") or []}
        where = "step" if self.p.get("kind") == "sweep" else "tone"
        for r in t.get("tone") or []:
            cells = r.get("cells") or {}
            short = [(cols.get(k, k), x) for k, x in cells.items() if x and x.get("label") != "confirmed"]
            word = r.get("labelWord") or (next(iter(cells.values()), {}) or {}).get("labelWord") or ""
            mark = r.get("mark") or ""
            if not word and short:
                word = short[0][1].get("labelWord", "")
            # (each result that fell short once, with where: the tones or steps by name where two or fewer, else counted)
            by: Dict[str, List[str]] = {}
            for n, x in short:
                by.setdefault(f"{x.get('mark', '')} {x.get('cell') or x.get('labelWord') or ''}".strip(), []).append(self.w.named(n))
            at = "; ".join(f"{k} at " + (" and ".join(ns) if len(ns) <= 2 else f"{len(ns)} {where}s") for k, ns in by.items())
            out.append(f"{mark} {r.get('name')} — {word}" + (f" ({at})" if at else ""))
        return [x.strip() for x in out]

    def _run_check_line(self, r: Dict[str, Any]) -> str:
        extra, why = self.run_check_said(r)
        if r.get("finding"):                           # (a check named for the fault: its finding before its verdict)
            return f"{r.get('mark', '')} {NM.with_finding(r.get('name'), self.w.named(r['finding']), r.get('labelWord', ''))}" + \
                (f" ({extra})" if extra and extra != r["finding"] else "") + (f": {why}" if why else "")
        return f"{r.get('mark', '')} {r.get('name')} — {r.get('labelWord', '')}" + (f" ({extra})" if extra else "") + (f": {why}" if why else "")

    def run_check_said(self, r: Dict[str, Any]) -> tuple:
        """A check of the whole run as its row says it beside its result (present.js runTableHtml): (where and its count
        or few words, why), each empty where it says none (a confirmed check says neither)."""
        by = ""
        cnt = (r.get("count") or {}).get("by") if isinstance(r.get("count"), dict) else None
        if cnt:
            said = {"a bound": "as upper bounds", "between": "within a range"}
            by = " · ".join(f"{n} {said.get(w, w)}" for w, n in sorted(cnt.items(), key=lambda kv: -kv[1]))
        extra = "" if r.get("label") == "confirmed" else " · ".join(
            x for x in (_s(r.get("where")).strip(), by or (_s(r.get("cell")) if r.get("cell") and _s(r.get("cell")) not in _s(r.get("labelWord")) else "")) if x)
        why = "" if r.get("label") == "confirmed" else self.w.named(r.get("whyWords") or r.get("tip") or "")
        return extra, why

    def headline(self) -> str:
        """The run's lines as the history strip names them (present.headline), in the page's words."""
        h = self.p.get("headline") or {}
        return self.w.said(h.get("text")) if h.get("text") else ""

    # -- the DAC check page ---------------------------------------------------------------------------------------------
    def summary(self) -> Optional[Dict[str, Any]]:
        s = self.p.get("summary")
        if not s:
            return None
        L = s.get("line") or {}
        mark = "✗" if L.get("level") == "bad" else "!" if L.get("level") == "warn" else "✓"
        rows = []
        for x in s.get("rows") or []:
            res = ((x.get("mark") or {"measured": "·"}.get(x.get("label"), "")) + " " + _s(x.get("labelWord"))).strip()
            why = self.w.named(x.get("why")) if x.get("why") else ""
            rows.append([_s(x.get("name")), self.w.named(x.get("found") or "—"), res + (": " + why if why else "")])
        notes = [f"{x.get('name')}: {self.w.named(x.get('text'))}" for x in s.get("notes") or []]
        return table("The check, in short", ["Check", "Found", "Result, and why"], rows, numeric=[],
                     before=[f"{mark} {self.w.named(L.get('text'))}"], after=notes, kind="summary")

    def as_played(self) -> Optional[Dict[str, Any]]:
        """The DAC, as this run played it (present.js asPlayedHtml), its own column: what is set now is no word of the
        run's."""
        xs = self.p.get("asPlayed") or []
        if not xs:
            return None
        rows = []
        for g, title in (("device", "The DAC and its route"), ("said", "What you entered")):
            part = [x for x in xs if x.get("group") == g]
            if part:
                rows.append([title])
                # (a field of the person's left empty: "not entered", plain, as the window says it)
                rows += [[_s(x.get("name")), _s(x.get("run")) if x.get("run") is not None else "not entered" if x.get("why") == "not entered"
                          else "— (" + SH.public(x.get("why") or "not entered") + ")"] for x in part]
        return table("The DAC, as this run played it", ["Type / parameter", f"As run {self.rec['id']} played it"], rows, numeric=[], kind="played")

    # -- every reading --------------------------------------------------------------------------------------------------
    def every(self, skip: Optional[set] = None) -> List[Dict[str, Any]]:
        """All results as the window's "All results" opens it: a page of steps or tables, its figures (a row each),
        then its steps or its tables, then a DAC run's other readings procedure by procedure; any other DAC run, its
        readings procedure by procedure; an analogue run of another page, its figures. skip: figures said already (the
        cards above, in the report) left out of the figures' table. A table of a DAC run's full record, procedure by
        procedure, is marked `full`: the report gives it only with its section "The full record"."""
        out: List[Dict[str, Any]] = []
        if self.tabled or self.p.get("source") != "dac":
            out += self.figure_tables(skip)
        if self.p.get("kind") == "tables":
            for t in self.p.get("tables") or []:
                out.append(self.page_table(t))
        elif self.p.get("kind") == "sweep":
            out.append(self.steps_table())
        if self.p.get("source") != "dac" and not self.tabled:
            rest = self.rest_table()
            if rest is not None:
                out.append(rest)
        if self.p.get("source") == "dac" and self.p.get("record"):
            shared = self.shared_lines()
            recs = self.record_tables(self.p.get("record") or [], self.p.get("recordShared") or [])
            title = "The other readings, procedure by procedure" if self.tabled else "All results, procedure by procedure"
            if recs:
                recs[0]["before"] = ([SHARED_HEAD + ":"] + shared if shared else []) + recs[0]["before"]
                recs[0]["group"] = title
            out += [dict(t, full=True) for t in recs]
        return out

    def shared_lines(self) -> List[str]:
        """What is said once of many readings (the presentation's recordShared), a line each with its count, as the
        report prints it above the record and the CSV gives it, a row each (its `table` SHARED_HEAD)."""
        return [f"{self.w.shown(x.get('text'))} ({x.get('count')} readings)" for x in self.p.get("recordShared") or []]

    def readings_count(self) -> int:
        """How many readings the run's full record holds, as the window's All results counts them: a DAC run's
        record a reading a row (a departure or a sub-row not counted), else its figures."""
        if self.p.get("source") == "dac" and self.p.get("record"):
            # (a row of a person's typed words, marked where made, is no result: not counted)
            return sum(1 for sec in self.p.get("record") or [] for i, r in enumerate(sec.get("rows") or [])
                       if not _s(r[0]).startswith(" ") and i not in set(sec.get("typed") or []))
        return len(self.p.get("figures") or [])

    # the readings of an analogue Level & distortion run that the window gives in its cards' detail and All results'
    # tiles but no figure of its presentation stands for: kept in a table of their own, in the page's words, so nothing
    # the run read is lost from the report or the CSV (a figure's own rows are its figure's, never said twice)
    _FIGURED = {"RMS level", "Gain", "THD", "THD+N", "SNR", "SINAD", "ENOB", "Polarity", "Crest factor", "Wideband RMS",
                "Noise alone", "THD+N as a level", "THD+N breakdown: distortion", "The input clipped"}
    _FIGURED_LEAD = ("Output power", "Noise spectral density at", "Gain matching", "Crosstalk", "THD, even", "THD, odd", "THD, H",
                     "Peaks, positive over negative", "in ")

    def rest_table(self) -> Optional[Dict[str, Any]]:
        from .readings import readings_rows
        try:
            rows = readings_rows(self.m, self.rec.get("results") or {}, (self.rec.get("settings") or {}).get(self.m))
        except Exception:                              # noqa: BLE001  (a result its rows cannot be read from)
            return None
        keep = []
        for r in rows:
            name = _s(r[0]).strip()
            if name in self._FIGURED or name.startswith(self._FIGURED_LEAD) or len(r) < 2:
                continue
            cells = [FG.signed_levels(self.w.shown(x).replace("-", "−") if re.match(r"^-\d", _s(x)) else self.w.shown(x)) for x in r[1:3]]
            keep.append([("  " if _s(r[0]).startswith(" ") else "") + self.w.shown(name)] +
                        ([span(cells[0], 2)] if len(cells) > 1 and cells[1] == "" else cells))
        if not keep:
            return None
        two = [r for r in keep if len(r) == 3]
        numeric = [i for i in (1, 2) if two and all(not text(r[i]).strip() or is_figure(text(r[i]).strip()) for r in two)]
        return table("The run's other readings", ["Result", "L", "R"], keep, numeric=numeric, kind="record",
                     before=["What the cards' detail shows beside the figures above."])

    def figure_tables(self, skip: Optional[set] = None) -> List[Dict[str, Any]]:
        figs = sorted((f for f in self.p.get("figures") or [] if f.get("id") not in (skip or set())), key=lambda f: f.get("order") or 0)
        way = lambda f: any("→" in k for k in (f.get("per") or {}))  # noqa: E731
        groups = [g for g in ([f for f in figs if not way(f)], [f for f in figs if way(f)]) if g]
        out = []
        for g in groups:
            cols = ["L→R", "R→L"] if way(g[0]) else self.columns()
            out.append(dict(self.figures_table(g, cols), cols=cols))
        for t in out[1:]:                              # (one title over the figures' tables, as the window's: its name kept)
            t["hideTitle"] = True
        if out:
            out[0]["group"] = "All results"
        return out

    def figures_table(self, figs: List[Dict[str, Any]], cols: List[str]) -> Dict[str, Any]:
        """present.js figuresTableHtml: a row a figure, its name, each channel's figure, where it was read, how it stands
        and why; the compact form (a page only a DAC plays, a page that asks for it) with its standing and reason in one
        column. A figure of both channels, of another kind (R−L) or a count stands across the channels' columns."""
        compact = self.dac_only or bool(self.p.get("compact"))
        no_fig = {x.get("id") for x in self.p.get("missing") or [] if x.get("measured") is True}
        n = len(cols)
        rows = []
        for f in figs:
            per = f.get("per") or {}
            ks = list(per)
            if compact and self.p.get("source") == "analogue":
                rows.append(self._analogue_row(f, cols, no_fig))
                continue
            one = len(ks) == 1 and ks[0] not in cols and (ks[0] != "LR" or bool(f.get("count")) or bool(f.get("both")))
            cells = [fig_text(per.get(c) or per.get("LR")) for c in cols]
            ws = [(k, re.sub(r"^(read )?at ", "", _s((per.get(k) or {}).get("where")))) for k in ks]
            ws = [x for x in ws if x[1]]
            where = [k + " " + w for k, w in ws] if len({w for _, w in ws}) > 1 else [w for _, w in ws[:1]]
            st = list(dict.fromkeys(x for x in (self.stand_words(f, k) for k in ks) if x))
            whys = [(k, (per.get(k) or {}).get("why")) for k in ks if (per.get(k) or {}).get("why")]
            differ = len({w for _, w in whys}) > 1
            why = [f["said"]["reason"]] if self.p.get("kind") == "tables" and (f.get("said") or {}).get("reason") else \
                [("" if k == "LR" else k + ": ") + _s(w) for k, w in whys] if differ else list(dict.fromkeys(_s(w) for _, w in whys))
            why += [f["testSignal"]] if f.get("testSignal") else []        # (a DSD test signal over the peak modulation limit)
            if compact:
                if not one:
                    at = [re.sub(r"^(read )?at ", "", _s(((per.get(c) or per.get("LR")) or {}).get("where"))) for c in cols]
                    cells = [x + (f" ({a})" if a else "") for x, a in zip(cells, at)]
                st1 = [NO_FIGURE.lower()] if f.get("id") in no_fig else st
                extra = ["; ".join(st1) + (((": " if st1 else "") + self.w.said("; ".join(why))) if why else "")]
            else:
                extra = ["; ".join(where), "; ".join(st), self.w.said("; ".join(why))]
            figure = [span(fig_text(per[ks[0]]) + ("" if f.get("count") else f" ({'Both' if ks[0] == 'LR' else ks[0]})"), n)] if one else cells
            rows.append([_s(f.get("name"))] + figure + extra)
        if compact:
            head = ["Result"] + [self.col_name(c) for c in cols] + ["Status"]
        else:
            head = ["Result"] + [self.col_name(c) for c in cols] + ["Read at", "Status", "Why"]
            used = [any(_s(r[-3 + i]).strip() for r in rows) for i in range(3)]
            head = head[:n + 1] + [h for h, u in zip(head[n + 1:], used) if u]
            rows = [r[:len(r) - 3] + [x for x, u in zip(r[-3:], used) if u] for r in rows]
        return table("The figures", head, rows, numeric=list(range(1, n + 1)), kind="figures")

    def _analogue_row(self, f: Dict[str, Any], cols: List[str], no_fig: set) -> List[str]:
        """present.js analogueRow: each figure with where it was read; a figure of both channels, a difference or a count
        across the columns with where it lies; each channel's standing and reason named by its channel where they
        differ."""
        per = f.get("per") or {}
        ks = list(per)
        one = len(ks) == 1 and ks[0] not in cols and (ks[0] != "LR" or bool(f.get("count")) or bool(f.get("both")) or len(cols) == 1)

        def fig(c):
            c = c or {}
            w = _s(c.get("where"))
            return fig_text(c) + (" " + w if w and c.get("value") is not None else "")
        if one:
            tail = "" if f.get("count") or ks[0] in ("LR", "R−L", "L over R") or len(cols) == 1 else f" ({ks[0]})"
            cells = [span(fig(per[ks[0]]) + tail, len(cols))]
        else:
            cells = [fig(per.get(c) or per.get("LR")) for c in cols]
        own = []
        for k in ks:
            c = per.get(k) or {}
            st, w = self.stand_words(f, k), self.w.said(c.get("whyWhole") or c.get("why") or "")
            if st or w:
                own.append((k, st + ((": " if st else "") + w if w else "")))
        differ = len({x[1] for x in own}) > 1
        said = NO_FIGURE.lower() if f.get("id") in no_fig else "; ".join(("" if k == "LR" else k + ": ") + x for k, x in own) if differ \
            else (own[0][1] if own else "")
        return [_s(f.get("name"))] + cells + [said]

    def steps_table(self) -> Dict[str, Any]:
        """present.js stepsHtml: every step a row, as played; a note every row says and the notes neighbouring rows say
        once above it, the key to its marks under it."""
        t = self.p.get("steps") or {}
        title = _s(t.get("title") or "Sweep data")
        before = []
        if t.get("allRows"):
            before.append(f"{title}: " + self.w.said("; ".join(t["allRows"])))
        before += [f"{self.w.said(g.get('where'))}: {self.w.said(g.get('text'))}" for g in t.get("groups") or []]
        rows = _ungrouped(t)
        if not rows:
            return table(title, ["Step"], [["No step was read."]], kind="steps")
        return table(title, t.get("head") or [], [[_s(x) for x in r] for r in rows], numeric=t.get("numeric"), top=t.get("top"),
                     before=before, after=[_s(t.get("note"))] if t.get("note") else [], kind="steps")

    def page_table(self, t: Dict[str, Any]) -> Dict[str, Any]:
        """present.js rowsHtml: one of the page's tables, a row a line, a product or a reading, each cell in the page's
        words; what every row shares said once above it."""
        title = _s(t.get("title"))
        if not t.get("rows"):
            return table(title, [title], [[_s(t.get("empty") or "Nothing to list.")]], kind="table")
        before = ["Every row: " + self.w.said("; ".join(t["allRows"]))] if t.get("allRows") else []
        before += [f"{self.w.said(g.get('where'))}: {self.w.said(g.get('text'))}" for g in t.get("groups") or []]
        rows = [[self.w.shown(_s(x)) for x in r] for r in _ungrouped(t)]
        return table(title, t.get("head") or [], rows, numeric=t.get("numeric"), top=t.get("top"), before=before,
                     after=[_s(t.get("note"))] if t.get("note") else [], kind="table")

    def record_tables(self, secs: List[Dict[str, Any]], shared: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """present.js sectionsHtml: each of the record's sections a table, a reading a row (a packed list a row each), a
        departure said once above them left out of each, one figure with no channel of its own across both columns, the
        producer's notes under it; a person's own words as written."""
        hd = {x.get("raw") for x in shared if x.get("kind") == "departure"}
        hc = {x.get("raw") for x in shared if x.get("kind") == "clause"}
        out = []
        for sec in secs:
            rows: List[List[str]] = []
            once_at = set(sec.get("once") or [])
            once_rows = 0
            typed = set(sec.get("typed") or [])        # (the rows of typed words, marked where made: never split or worded)
            for i, r in enumerate(sec.get("rows") or []):
                if i in typed:
                    rows.append([_s(r[0]).strip(), span(_s(r[1]), 2)])
                    continue
                r = [_s(x) for x in list(r) + ["", ""]][:3]
                if r[0].strip() == "departs from" and r[1] in hd:
                    continue
                got = [r]
                parts = r[1].split("; ") if r[2] == "" and not sec.get("whole") else []
                if len(parts) >= 2 and all(re.match(r"^[^:]{1,80}: \S", x) for x in parts):
                    got = [[r[0], "", ""]] + [["  " + x[:x.index(": ")], x[x.index(": ") + 2:], ""] for x in parts]
                for g in got:
                    rows.append(self._record_row(g, i in once_at and len(got) == 1))
                    once_rows += 1 if (i in once_at and len(got) == 1) else 0
            if rows and all(len(r) == 2 for r in rows):  # (no row with a figure each channel: one column, no L or R)
                rows = [[r[0], text(r[1])] for r in rows]
            notes = []
            for n in sec.get("notes") or []:
                m = re.match(r"^(.*?\((?:left|right|both channels)\)): ([\s\S]*)$", _s(n))
                h, cs = (m.group(1), [c for c in m.group(2).split("; ") if c]) if m else ("", [_s(n)])
                keep = [c for c in cs if c not in hc]
                if keep:
                    notes.append(self.w.shown((h + ": " if h else "") + "; ".join(keep)))
            one_col = bool(rows) and all(len(r) == 2 for r in rows)
            hl, hr = ("L→R, heard on R", "R→L, heard on L") if sec.get("ways") else ("L", "R")
            head = [self.w.shown(sec.get("title"))] + ([""] if one_col else [hl, hr])
            before = [ONCE_SAID] if once_rows and not one_col else []
            two = [r for r in rows if len(r) == 3]
            numeric = [] if one_col else [i for i in (1, 2) if two and all(not _s(r[i]).strip() or is_figure(_s(r[i]).strip()) for r in two)]
            t = table(self.w.shown(sec.get("title")), head, rows, numeric=numeric, before=before, after=notes, kind="record")
            if sec.get("fold"):
                t["before"] = [f"{len(sec.get('rows') or [])} signals: description, level, range, points, digest"] + t["before"]
            out.append(t)
        return out

    def _record_row(self, r: List[str], once: bool) -> List[str]:
        name = r[0]
        if name.strip() in SH.PR.TYPED_ROWS:
            return [name.strip(), span(r[1], 2)]
        sub = name.startswith(" ")
        shown = ("  " if sub else "") + self.w.shown(name.strip())
        if r[2] == "" and r[1]:
            v = r[1]
            fig = is_figure(v.strip()) or bool(re.match(r"^[<>]?\s?[−+]?\d[^;:]{0,24}$", v.strip()))
            return [shown, span(v if fig else self.w.shown(v), 2, once)]
        return [shown, r[1], r[2]]

    # -- the checks' evidence -------------------------------------------------------------------------------------------
    def evidence(self) -> List[Dict[str, Any]]:
        """Each check's evidence as the window opens it under its row (present.js evidenceHtml): why, what it compared
        and what to do, then its rows (one record a row), its own words, its members'; the checks made tone by tone (or
        step by step) as their table, and the evidence of each tone or step that fell short."""
        t = self.p.get("checkTable") or {}
        out = []
        for r in sorted(t.get("run") or [], key=lambda r: r.get("label") != "failed"):
            # (a check named for the fault it looks for, with what it found before its verdict: "Word-length reduction:
            # no rounding to 16 bits shown · confirmed", never the bare word; dac.names.FAULT_NAMED)
            found = r.get("finding")
            got = self._evidence_of(r, (f"{r.get('mark', '')} {NM.with_finding(r.get('name'), self.w.named(found), r.get('labelWord', ''))}" if found else
                                        f"{r.get('mark', '')} {r.get('name')} — {r.get('labelWord', '')}").strip())
            out += [dict(e, full=True) for e in got] if r.get("label") == "confirmed" else got     # (a confirmed check's: the full record's)
        if t.get("tone"):
            out.append(self.tone_table())
            cols = {c.get("id"): _s(c.get("name")) for c in t.get("columns") or []}
            for r in t["tone"]:
                for k, x in (r.get("cells") or {}).items():
                    if not x or x.get("label") == "confirmed":
                        continue
                    k_ = next((y for y in self.p.get("checks") or [] if y.get("id") == x.get("id")), None)
                    member = dict(k_ or x, whyWords=x.get("whyWords"), do=x.get("do"), compared=x.get("compared"))
                    head = f"{x.get('mark', '')} {r.get('name')} · {self.w.named(cols.get(k, k))} — {x.get('labelWord', '')}" + \
                        (f" ({x.get('cell')})" if x.get("cell") else "")
                    out += self._evidence_of(r, head.strip(), member)
        return out

    def tone_table(self) -> Dict[str, Any]:
        t = self.p.get("checkTable") or {}
        by_steps = self.p.get("kind") == "sweep"
        cols = t.get("columns") or []
        cell = lambda r, c: ((lambda x: "–" if not x else (x.get("mark", "") + ("" if x.get("label") == "confirmed" else " " + _s(x.get("cell")))).strip())  # noqa: E731
                             ((r.get("cells") or {}).get(c.get("id"))))
        if by_steps:
            used = [c for c in cols if any((r.get("cells") or {}).get(c.get("id")) for r in t.get("tone") or [])]
            head = ["By step"] + [_s(r.get("name")) for r in t.get("tone") or []]
            rows = [[self.w.named(c.get("name"))] + [cell(r, c) for r in t.get("tone") or []] for c in used]
        else:
            head = ["By tone"] + [_s(c.get("name")) for c in cols]
            rows = [[_s(r.get("name"))] + [cell(r, c) for c in cols] for r in t.get("tone") or []]
        marks = []
        for r in t.get("tone") or []:
            for x in (r.get("cells") or {}).values():
                if x and x.get("label") != "confirmed":
                    k = f"{x.get('mark', '')} {x.get('cell') or x.get('labelWord')}"
                    if k not in marks:
                        marks.append(k)
        unrec = any(x and x.get("label") == "unrecorded" for r in t.get("tone") or [] for x in (r.get("cells") or {}).values())
        where = "step" if by_steps else "tone"
        key = "✓ confirmed" + (" · " + " · ".join(marks[:6]) if marks else "") + f" · – not made at this {where}" + \
            (" · ◇ reason not recorded: saved by an earlier version" if unrec else "") + "."
        return table("Checks by step" if by_steps else "Checks by tone", head, rows, numeric=[], after=[key], kind="tone")

    def _evidence_of(self, r: Dict[str, Any], head: str, member: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        x = member or r
        ev = (x.get("evidence") if member else r.get("evidence")) or {}
        lines = []
        if x.get("whyWords"):
            lines.append("Why: " + self.w.named(x["whyWords"]))
        if x.get("compared") or r.get("compared"):
            lines.append("Compared: " + self.w.named(x.get("compared") or r.get("compared")))
        if x.get("do"):
            d = _s(x["do"])
            lines.append("What to do: " + d)
        tb = ev.get("shown") if (ev.get("shown") or {}).get("rows") else ev
        rows = [[self.w.shown(c) if isinstance(c, str) else _s(c) for c in row] for row in tb.get("rows") or []]
        more = [self.w.shown(m) if m else "" for m in tb.get("more") or []]
        if more and any(more):                          # the producer's whole finding beside a row: a line under it
            rows2 = []
            for i, row in enumerate(rows):
                rows2.append(row)
                if i < len(more) and more[i]:
                    rows2.append(["    " + more[i]])
            rows = rows2
        listed = lambda v: [v] if isinstance(v, str) else list(v or [])      # noqa: E731  (present.js [].concat(...))
        words = [self.w.said(w) for w in listed(ev.get("words")) if w]
        stored = [self.w.said(w) for w in listed(ev.get("stored")) if w]
        if stored:
            words.append("The words this run saved: " + " ".join(stored))
        out = []
        if rows:
            out.append(table(head, tb.get("head") or [""] * max(len(r) for r in rows), rows, numeric=tb.get("numeric"), top=tb.get("top"),
                             before=lines, after=words, kind="evidence"))
        elif lines or words:
            out.append(table(head, [], [], before=lines, after=words, kind="evidence"))
        members = [y for y in ((next((k for k in self.p.get("checks") or [] if k.get("id") == i), None)) for i in ev.get("members") or [])
                   if y and not y.get("quiet")]
        for k in members:
            sub = dict(k, whyWords="" if k.get("whyWords") == x.get("whyWords") else k.get("whyWords"),
                       do="" if k.get("do") == x.get("do") else k.get("do"))
            got = self._evidence_of(dict(r, compared=""), f"{head} · {k.get('mark', '')} {k.get('labelWord', '')} {k.get('stimulus') or k.get('coverage') or ''}".strip(), sub)
            out += got
        if not out:
            out.append(table(head, [], [], before=lines + [_s(ev.get("notKept") or "no evidence saved")], kind="evidence"))
        return out


def page(meas: str, rec: Dict[str, Any], pres: Optional[Dict[str, Any]], typed: Any = ()) -> Dict[str, Any]:
    """The run's page as the window draws it (the module's head says what each part is). "every" is the report's (the
    figures its cards gave left out), "everyAll" the CSV's (every figure); typed: the person's own words the window
    protects from its word passes beside the run's (the project's, the runs' and the settings' typed names)."""
    pg = Page(meas, rec, pres or {}, typed)
    cards = pg.cards()
    shown = {f.get("id") for f in pg.card_figures()}
    return {"title": title_of(meas), "runLine": pg.run_line(), "flags": pg.flags(), "notices": pg.notices(),
            "summary": pg.summary(), "pageNote": _s((pres or {}).get("pageNote")), "cards": cards, "missing": pg.missing(),
            "checksLine": pg.checks_line(), "checks": [] if (pres or {}).get("summary") else pg.check_lines(),
            "every": pg.every(shown), "everyAll": pg.every(), "evidence": pg.evidence(), "played": pg.as_played(),
            "headline": pg.headline(), "readings": pg.readings_count(), "page": pg}


# -- helpers kept apart -----------------------------------------------------------------------------------------------
def _older(v: Any) -> bool:
    """QA.olderVersion: a run saved by an earlier version than this one."""
    if not v:
        return False

    def n(x):
        out = []
        for y in str(x).split("."):
            try:
                out.append(int(re.match(r"\d+", y).group(0)))
            except (AttributeError, ValueError):
                out.append(0)
        return (out + [0, 0, 0])[:3]
    return n(v) < n(APP_VERSION)


def _wiring(settings: Dict[str, Any]) -> str:
    from .store import _wiring_text
    try:
        return _wiring_text(settings or {})
    except Exception:                                  # noqa: BLE001  (settings kept before a key existed)
        return ""


def _hz(f: Any) -> str:
    """QA.hzShort."""
    try:
        f = float(f)
    except (TypeError, ValueError):
        return "—"
    return (f"{round(f / 10) / 100:g} kHz" if f >= 1000 else f"{round(f * 10) / 10:g} Hz")


def _m(v: Any, dp: int) -> str:
    try:
        return FG.fixed(float(v), dp)
    except (TypeError, ValueError):
        return "—"


def _js(v: Any) -> str:
    """A number as the window's JavaScript writes it in words (String(1.0) is "1")."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        from .plots import _js_num
        return _js_num(float(v))
    return _s(v)


def _ohms(r: Any) -> str:
    """QA.ohms: 22000 as 22 kΩ."""
    try:
        r = float(r)
    except (TypeError, ValueError):
        return "—"
    return (f"{float(f'{r / 1e6:.4g}'):g} MΩ" if r >= 1e6 else f"{float(f'{r / 1000:.4g}'):g} kΩ" if r >= 1000 else f"{float(f'{r:.4g}'):g} Ω")


def _clock(s: float) -> str:
    s = int(round(float(s or 0)))
    mm = str(s % 3600 // 60).zfill(2 if s >= 3600 else 1)
    return (f"{s // 3600}:" if s >= 3600 else "") + mm + ":" + str(s % 60).zfill(2)


def _lower_first(t: Any) -> str:
    s = _s(t)
    return s[0].lower() + s[1:] if re.match(r"^([A-Z][a-z]|A\s)", s) else s


def _played(m: str, res: Dict[str, Any]) -> List[str]:
    """What an analogue run played, as the window's run line says it (pages.js runLine)."""
    rd = res.get("drive")

    def lv(dbv):
        return f"{rd['text']} out ({_m(dbv, 2)} dBV in)" if rd else f"{_m(dbv, 1)} dBV"
    try:
        if m == "thd":
            return [f"{_hz(res['tone']['hz'])} at {lv(res['tone']['dbv'])}" if res.get("tone") else "listen only"]
        if m == "fr":
            how = "stepped" if res.get("method") == "Stepped" else (_s(res.get("noise")).lower() + " noise") if res.get("method") == "Noise" else "log sweep"
            return [f"{how} at {lv(res.get('level'))}"]
        if m == "tvf":
            return [f"{len(res['steps'])} tones heard from an outside source" if res.get("outside") else f"{len(res['steps'])} tones at {lv(res.get('level'))}"]
        if m == "tvl":
            return [f"{len(res['steps'])} levels at {_hz(res.get('freq'))}" + (", set at the output" if rd else "")]
        if m == "imp":
            return [f"{res.get('part') or 'the part'} through {_js(res.get('rs'))} Ω at {_m(res.get('level'), 1)} dBV"]
        if m == "gen":
            sg = res.get("signal") or {}
            return [f"played {sg.get('text')} at {_m(sg.get('dbv'), 1)} dBV for {_clock(sg.get('playedS') or 0)}"]
        if m == "pop":
            return [f"listened for {_m(res.get('duration'), 1)} s"]
        if m == "wf":
            return [("its own " if res.get("plays") else "listened for ") + f"{_m(res.get('carrier'), 0)} Hz"]
        if m == "cmrr":
            return [f"{len(res['graph']['f'])} tones at {_m(res.get('level'), 1)} dBV, differential then common mode"]
        if m == "trend":
            hand = res.get("hand")
            first = (f"{res.get('points')} readings by hand" + (f" against {_lower_first(hand['what'])}" if hand.get("what") else "")) if hand else \
                f"{res.get('points')} readings over {_clock(res.get('duration') or 0)}"
            return [first + " · " + (f"{_hz(res.get('freq'))} at {_m(res.get('level'), 1)} dBV" if res.get("signal") == "Tone" else "listening")]
        if m == "maxout":
            return [f"{_js(res.get('target'))} % {res.get('metric')} · " + (f"{len(res.get('points') or [])} frequencies" if res.get("mode") == "Across frequency"
                                                                      else _hz(res.get("freq"))) + f" · {len(res.get('steps') or [])} levels tried"]
        if m == "xtalk":
            xl = res.get("levels") or {}
            dp = 2 if rd else 1
            own = xl.get("LR") is not None and xl.get("RL") is not None and _m(xl["LR"], dp) != _m(xl["RL"], dp)
            both = f"L→R {_m(xl.get('LR'), dp)}, R→L {_m(xl.get('RL'), dp)} dBV"
            n = len(((res.get("directions") or {}).get("LR") or {}).get("f") or [])
            return [(f"a log sweep each way, read at {n} frequencies," if res.get("method") == "Sweep" else f"{n} tones each way") + " at "
                    + (lv(res.get("level")) if not own else f"{rd['text']} out ({both} in)" if rd else both)]
        if m == "imd":
            mode = res.get("mode")
            return [f"{res.get('std')} · " + (f"{len(res.get('steps') or [])} levels" if mode == "Sweep" else
                                             f"{len(res.get('steps') or [])} frequencies at {lv(res.get('level'))}" if mode == "Frequency" else f"at {lv(res.get('level'))}")]
        if m == "wave":
            return [f"{_s(res.get('shape')).lower()} {_hz(res.get('freq'))}, " + (f"{rd['text']} out ({_m(res.get('vpp'), 3)} Vpp in)" if rd else f"{_m(res.get('vpp'), 3)} Vpp")]
        if m == "zout":
            loads = " then ".join(f"{_js(x)} Ω" if x > 0 else "no load" for x in res.get("loads") or [])
            side = (f"its input: direct, then through {_ohms(res.get('rs'))} in series" if res.get("side") == "input" else loads)
            return [f"{len(res['graph']['f'])} tones at {lv(res.get('level'))} · {side}"]
    except (KeyError, TypeError, ValueError):          # a result kept before one of these fields existed: said without it
        return []
    return []


def setup_rows(rec: Dict[str, Any], settings_words: str, analysis: str, extra: List[tuple]) -> List[List[str]]:
    """The record of the setup: how the figures were made, the device, the analyzer and the settings, a row each."""
    rows = [["Figures", analysis]] if analysis else []
    rows += [[k, v] for k, v in extra if v]
    for part in [x.strip() for x in re.split(r"(?<=\.)\s{2}", settings_words) if x.strip()]:
        k, _, v = part.partition(": ")
        rows.append([k, v.rstrip(".")])
    return rows


def title_of(meas: str) -> str:
    return ST.TITLES.get(meas, meas)
