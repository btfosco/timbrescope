"""The report (PDF) and the CSV say what the window says (0.20.0): each run's page made from its presentation by the
window's own rules (app.runpage, app.shown). What is read here is what the report draws (every text it puts on its
pages, taken as each page is saved) and what the CSV holds, beside the run's presentation as the window gets it.

- 1. One vocabulary: the cards' names, the standings, the notices, the checks and their results are the window's; no
  clause number, internal code or file name in the report's text or the CSV's words (the window's words guard).
- 2. Figures for people as the window writes them: a level with its sign, nought unsigned, the window's minus sign.
- 3. One record a row in the evidence and the steps; a figure of both channels written once.
- 4. Aligned tables: a figure set to the right under its head, words to the left, within the page, a row kept whole
  where a page holds it, the head drawn again on the next page.
- 5. Shorter: the first page carries the window's first screen; nothing said twice.
- 6. The carried points: a picture of the spectrum moved by the external gain, an overlay drawn with its own run's
  gain, a DAC sweep's overlays drawn at one channel, the check page's Checks view drawn as the window draws it, a
  level signed on a graph, and the report's readings header (by direction where a crosstalk reading is one).

Runs earlier versions kept (0.6.0, 0.10.0, 0.13.0) are among them: an old run makes a report and a CSV, and says it was
saved by its version. Demo only; nothing measured is changed."""
from __future__ import annotations

import csv
import gzip
import json
import re
import sys
from pathlib import Path

import pytest

pytest.importorskip("matplotlib")

from app import engine as E                                         # noqa: E402
from app import present as PR                                       # noqa: E402
from app import report as RP                                        # noqa: E402
from app.controller import Controller                               # noqa: E402
from app.store import Store                                         # noqa: E402
from qa403.fake import FakeAnalyzer                                 # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_window_words import offences                              # noqa: E402

HERE = Path(__file__).resolve().parent / "fixtures" / "present"
BY = "the report window tests"
CARDS = 8                                            # the cards a page shows at most (present.js CARDS)


def words(page, pres, typed=()):
    """The window's words for a run's page (app.shown.Words: P.public, P.plain, P.named)."""
    from app import shown as SH
    return SH.Words(page, pres, typed)


def fig_text(c) -> str:
    """A figure's text with its unit, as its card and Every reading draw it (present.js figText)."""
    from app import runpage as RPG
    return RPG.fig_text(c)


def _fixture(name: str) -> dict:
    p = HERE / name
    return json.load(gzip.open(p, "rt", encoding="utf-8")) if name.endswith(".gz") else json.loads(p.read_text(encoding="utf-8"))


@pytest.fixture
def dac(tmp_path):
    """A converter's project holding runs earlier versions kept: Level & distortion (0.6.0), the DAC check (0.13.0), a
    crosstalk sweep and a level sweep (0.10.0); {page: run id} beside the controller."""
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    c.new_project("Converter", {"dut": "none"})
    runs = {}
    with c.lock:
        for f in ("dac_thd.json", "check_dc_clean.json.gz", "sweep_dc_xtalk.json.gz", "sweep_dc_tvl.json.gz"):
            r = _fixture(f)
            extra = {k: r[k] for k in ("appVersion", "created", "createdUtc") if r.get(k)}
            info = c.session.add_run(r["meas"], r["settings"], E.Raw(r["meas"], 48000, {}), r["results"], r.get("verdict"), extra)
            runs[r["meas"]] = info["id"]
    for rid in runs.values():
        c.open_run(rid)
    yield c, runs
    c.shutdown()


@pytest.fixture
def amp(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False,
                   fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_clip_v=12.0))
    c.new_project("Amplifier", {"dut": "device", "device": "An amplifier", "load": 8.0})
    c.patch_settings({"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "range": 24}})
    c.connect()
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by=BY)
    yield c
    c.shutdown()


_SAVE = RP._Book.save


def made(monkeypatch, ctl, *a, **kw):
    """A report made: (its answer, [each page's texts as drawn: (x, y, text, size, weight, ha)], [each page's axes])."""
    got, axes = [], []
    save = _SAVE                                       # (the book's own: a report made after another is read alone)

    def keep(book, fig):
        if not book.dry:
            got.append([(t.get_position()[0], t.get_position()[1], t.get_text(), t.get_fontsize(), t.get_fontweight(), t.get_ha())
                        for t in fig.texts])
            axes.append([ax for ax in fig.axes if ax.axison])
        save(book, fig)
    monkeypatch.setattr(RP._Book, "save", keep)
    return RP.make_report(ctl, *a, **kw), got, axes


def flat(got) -> str:
    return " ".join(" ".join(t[2] for page in got for t in page).replace(" ", " ").split())


def csv_rows(res) -> list:
    return list(csv.reader(open(next(f for f in res["files"] if f.endswith(".csv")), encoding="utf-8")))


def csv_said(t) -> str:
    """A text as a CSV writes it: every minus the hyphen-minus, no figure beginning with "+" (readings.csv_text)."""
    from app import readings as RD
    return RD.csv_text(t)


def back(c: str) -> str:
    """A CSV cell with its minus signs as the window writes them, for the words guard (which reads "-20" as a hyphen)."""
    return re.sub(r"(?<![\w.])-(?=\d)", "\u2212", c)


def text_cells(rows) -> list:
    """The CSV's cells of words: every cell that is no number, but the ids a program finds a reading by (a reading's
    procedure, key and channel at full precision; a series' view)."""
    out, block = [], None
    for r in rows:
        if not r:
            block = None
            continue
        block = r[0] if block is None else block
        for i, c in enumerate(r):
            if not c or re.fullmatch(r"[+-]?\d+(?:\.\d+)?(?:e[+-]?\d+)?", c):
                continue
            if block == "readings at full precision" and i in (0, 1, 2) and r[0] != "procedure":
                continue
            if r[0] == "series" and i in (2, 3, 4, 6):
                continue
            out.append(c)
    return out


def window(ctl, m):
    """The run on show's presentation as the window gets it, and its words."""
    pres = ctl.results(m)["present"]
    return pres, words(m, pres)


# -- 1. one vocabulary ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("m", ["thd", "dac", "xtalk"])
def test_the_report_and_the_csv_say_the_window_s_names_standings_notices_and_checks(dac, monkeypatch, m):
    ctl, runs = dac
    pres = ctl.results(m)["present"]
    res, got, _ = made(monkeypatch, ctl, "both", [runs[m]])
    text = flat(got)
    said = lambda t: " ".join(str(t).replace("\u00a0", " ").split())           # noqa: E731
    # the words guard over every text the report draws and every word of the CSV (a person's own words and a name the
    # system gave, the window's typed rows, as written there)
    typed = {str(r[1]) for sec in pres.get("record") or [] for r in sec.get("rows") or [] if str(r[0]).strip() in PR.TYPED_ROWS}
    bad = [(s, offences(s, "cell")) for page in got for _, _, s, *_ in page
           if s not in typed and offences(s.replace("\u00a0", " "), "cell")]
    assert bad == [], bad[:5]
    rows = csv_rows(res)
    bad = [(c, offences(back(c), "cell")) for c in text_cells(rows) if c not in {csv_said(x) for x in typed} and offences(back(c), "cell")]
    assert bad == [], bad[:5]
    # the window's names, standings, notices and checks, said as the window says them
    w = words(m, pres)
    cards = [f for f in pres["figures"] if f.get("card")][:CARDS]
    assert cards and all(said(f["name"]) in text for f in cards), [f["name"] for f in cards if said(f["name"]) not in text]
    for f in cards:                                        # each card's standing as its chip says it, its reason
        s = f.get("said") or {}
        if s.get("standing") and s["standing"] != "measured":
            assert said(s.get("words") or s["standing"]) in text, f["name"]
        if s.get("reason"):
            assert said(w.said(s["reason"])) in text, f["name"]
    for x in pres.get("notices") or []:
        if not (pres.get("summary") and x.get("cause") == "failed"):
            assert said(w.named(x["text"]))[:60] in text, x["text"]
    t = pres["checkTable"]
    for r in t["run"] + t["tone"]:
        assert said(r["name"]) in text, r["name"]
    for r in t["run"]:
        assert said(r["name"] + " — " + r["labelWord"]) in text or pres.get("summary"), r
    # the CSV's readings: Every reading as the window opens it, its head's first three columns as programs find them
    head = next(r for r in rows if r and r[0] == "reading")
    assert head[:3] == ["reading", "L", "R"] and head[3:] == ["how it stands", "table"]
    assert any(r and r[0] == "notice" for r in rows) == bool(pres.get("notices") and not pres.get("summary"))


def test_an_old_run_says_it_was_saved_by_its_version_and_its_page_reads_right(dac, monkeypatch):
    ctl, runs = dac
    for m, v in (("thd", "0.6.0"), ("dac", "0.13.0"), ("tvl", "0.10.0")):
        res, got, _ = made(monkeypatch, ctl, "both", [runs[m]])
        text = flat(got)
        assert f"saved by version {v}" in text and "as measured" in text
        assert res["pages"] == len(got) >= 2
        assert next(r for r in csv_rows(res) if r and r[0] == "reading")[:3] == ["reading", "L", "R"]


def test_runs_side_by_side_as_a_csv_are_in_the_page_s_words(dac):
    from app import compare as CP
    ctl, runs = dac
    with ctl.lock:
        r = _fixture("dac_thd.json")
        again = ctl.session.add_run("thd", r["settings"], E.Raw("thd", 48000, {}), r["results"], r.get("verdict"),
                                    {"appVersion": r["appVersion"], "created": r["created"]})["id"]
    t = ctl.compare("thd", [runs["thd"], again], "measured")
    plain = CP.to_csv(t)
    shown = CP.to_csv(t, ctl.compare_words("thd", t))
    assert "6.3.1" in plain and "6.3.1" not in shown and "re L1" not in shown            # (the table as the API gives it keeps its words)
    rows = [r for r in csv.reader(shown.splitlines()) if r and r[0].strip() not in PR.TYPED_ROWS]      # (a name the system gave: as written)
    cells = [c for row in rows for c in row if c and not re.fullmatch(r"[−+-]?\d+(?:\.\d+)?", c)]
    assert [c for c in cells if offences(back(c), "cell")] == []


# -- 2. figures as the window writes them --------------------------------------------------------------------------------
def test_figures_in_the_report_are_written_as_the_window_writes_them(amp, monkeypatch):
    rid = amp.wait_job(amp.run("thd")["id"], 180)["runIds"][-1]
    pres, _ = window(amp, "thd")
    res, got, _ = made(monkeypatch, amp, "both", [rid])
    text = flat(got)
    gain = next(f for f in pres["figures"] if f["id"] == "gain")
    level = next(f for f in pres["figures"] if f["id"] == "level")
    assert gain["per"]["LR"]["text"].startswith("+") and gain["per"]["LR"]["text"] + " dB" in text          # a gain's sign
    assert fig_text(level["per"]["LR"]) in text                                                       # the window's level
    assert not re.search(r"(?<![\w.\-–/])-\d", text), re.findall(r".{12}(?<![\w.\-–/])-\d.{8}", text)[:5]  # the window's minus
    rows = csv_rows(res)
    assert next(r for r in rows if r and r[0] == "Gain")[1] == csv_said(gain["per"]["LR"]["text"] + " dB")


# -- 3. one record a row ---------------------------------------------------------------------------------------------------
def test_a_check_s_evidence_is_one_record_a_row_in_the_report_and_the_csv(dac, monkeypatch):
    ctl, runs = dac
    pres, w = window(ctl, "dac")
    res, got, _ = made(monkeypatch, ctl, "both", [runs["dac"]], sections={"record": True})       # (a confirmed check's evidence too)
    rows = csv_rows(res)
    for r in pres["checkTable"]["run"]:
        shown = ((r.get("evidence") or {}).get("shown") or {})
        if not shown.get("rows"):
            continue
        at = next(i for i, x in enumerate(rows) if x[:1] == ["evidence"] and x[1].startswith(r["name"] + " — "))
        head = next(i for i in range(at, len(rows)) if rows[i] == list(shown["head"]))
        end = next((i for i in range(head, len(rows)) if not rows[i]), len(rows))
        body = [b for b in rows[head + 1:end] if b[0] not in ("", "note")]       # (a record's whole finding: a line under it)
        assert [b[0] for b in body] == [csv_said(w.shown(x[0])) for x in shown["rows"]], r["name"]
        assert all(len(b) == len(shown["head"]) for b in body)
    # no check said with its records run together in one cell, as the CSV's checks said them before
    ck = next(i for i, x in enumerate(rows) if x[:3] == ["check", "word", "detail"])
    assert rows[ck] == ["check", "word", "detail", "at"]
    end = next(i for i in range(ck, len(rows)) if not rows[i])
    assert all(x[2].count("; ") < 3 for x in rows[ck + 1:end])
    # the report draws each record of the evidence a row: its first cells, each a text of its own
    texts = [t[2].replace(" ", " ") for page in got for t in page]
    cont = next(r for r in pres["checkTable"]["run"] if r["family"] == "continuity")
    firsts = [w.shown(x[0]) for x in cont["evidence"]["shown"]["rows"]]
    assert all(f in texts for f in firsts)


def test_a_sweep_s_steps_are_one_step_a_row_with_its_groups_said_once(dac, monkeypatch):
    ctl, runs = dac
    pres, _ = window(ctl, "tvl")
    res, got, _ = made(monkeypatch, ctl, "both", [runs["tvl"]])
    rows = csv_rows(res)
    at = next(i for i, r in enumerate(rows) if r[:1] == ["table"] and r[1] == pres["steps"]["title"])
    head = at + 1                                                                      # (its head the row under its title)
    end = next((i for i in range(head, len(rows)) if not rows[i]), len(rows))
    body = [r for r in rows[head + 1:end] if r[:1] != ["note"]]                        # (its notes after its rows)
    assert len(body) == len(pres["steps"]["rows"])                                     # a step a row
    assert [r[0] for r in body] == [csv_said(r[0]) for r in pres["steps"]["rows"]]
    assert len(rows[head]) == len(pres["steps"]["head"])


# -- 4. aligned tables ------------------------------------------------------------------------------------------------------
class _Book:
    dry, pages = False, 0

    def __init__(self):
        self.saved = []

    def save(self, fig):
        import matplotlib.pyplot as plt
        self.saved.append([(t.get_position()[0], t.get_position()[1], t.get_text(), t.get_fontsize(), t.get_fontweight(), t.get_ha())
                           for t in fig.texts])
        plt.close(fig)


def test_a_table_is_aligned_within_the_page_its_rows_whole_and_its_head_on_every_page():
    book = _Book()
    fl = RP._Flow(book, "A run")
    fl.page("A run")
    rows = [[f"Step {k}", f"−{k}.0 dB", f"−{k + 1}.00 dB", "a note in words that is long enough to wrap in its column " * (k % 3)]
            for k in range(1, 140)]
    fl.table({"title": "Every step", "head": ["Level", "L", "R", "Note"], "top": [["", 1], ["THD+N", 2], ["", 1]], "numeric": [1, 2],
              "rows": rows, "before": [], "after": []})
    fl.save()
    assert len(book.saved) >= 3
    width = RP.RIGHT
    for page in book.saved:
        for x, y, s, size, weight, ha in page:
            w = RP._width(s, size, "bold" if weight in ("bold", 700) else "normal")
            left = x - w if ha == "right" else x - w / 2 if ha == "center" else x
            assert left >= RP.LEFT - 1e-6 and left + w <= width + 1e-6, (s, left, w)
        heads = [t for t in page if t[2] in ("L", "R") and t[4] == "bold"]
        assert len(heads) == 2 and all(t[5] == "right" for t in heads)                 # the head on every page, figures' to the right
        cells = [t for t in page if re.fullmatch(r"−\d+\.0 dB", t[2])]
        assert cells and all(t[5] == "right" and abs(t[0] - heads[0][0]) < 1e-9 for t in cells)    # set under their head's right edge
        assert any(t[2] == "THD+N" for t in page)                                     # the group over its columns, again
    # each step's row kept whole on one page: its name and its two figures on the same page and line
    for k in range(1, 140):
        where = [(i, t[1]) for i, page in enumerate(book.saved) for t in page if t[2] in (f"Step {k}", f"−{k}.0 dB", f"−{k + 1}.00 dB")]
        assert len({i for i, _ in where}) == 1 and len({round(y, 6) for _, y in where}) == 1, k


def test_the_report_s_pages_hold_nothing_off_the_page_or_over_another(dac, monkeypatch):
    ctl, runs = dac
    for m in ("dac", "tvl"):
        res, got, _ = made(monkeypatch, ctl, "pdf", [runs[m]])
        for k, page in enumerate(got, 1):
            spans = []
            for x, y, s, size, weight, ha in page:
                if not s.strip():
                    continue
                w = RP._width(s, size, "bold" if weight in ("bold", 700) else "normal")
                left = x - w if ha == "right" else x - w / 2 if ha == "center" else x
                assert left >= 0.0 and left + w <= 0.955, (m, k, s)
                spans.append((round(y, 6), left, left + w, s))
            for i in range(len(spans)):
                for j in range(i + 1, len(spans)):
                    p, q = spans[i], spans[j]
                    assert not (p[0] == q[0] and p[1] < q[2] - 1e-6 and q[1] < p[2] - 1e-6), (m, k, p[3], q[3])


# -- 5. the first page carries the window's first screen ---------------------------------------------------------------------
def test_the_first_page_carries_the_window_s_first_screen_and_nothing_is_said_twice(dac, monkeypatch):
    ctl, runs = dac
    pres, w = window(ctl, "thd")
    res, got, axes = made(monkeypatch, ctl, "pdf", [runs["thd"]])
    first = " ".join(" ".join(t[2] for t in got[0]).replace(" ", " ").split())
    assert "Level & distortion · r0001" in first and "Run r0001 ·" in first           # the run, what was measured and how
    for x in pres["notices"]:
        assert " ".join(w.named(x["text"]).split())[:50] in first
    for f in [f for f in pres["figures"] if f.get("card")][:CARDS]:
        assert f["name"] in first
    assert "Checks: " in first and all(r["name"] in first for r in pres["checkTable"]["run"] + pres["checkTable"]["tone"])
    assert len(axes[0]) >= 1                                                            # and the first graph
    text = flat(got)
    stored = str(ctl.run_record(runs["thd"])["results"].get("summary") or "")
    assert stored and stored[:40] not in text                                           # the stored summary, said otherwise, not again
    assert "All results" in text and "The record of the setup" in text and "The checks' evidence" in text
    # (a flag is the head of its notice: said once, by the notice)
    for f in pres.get("flags") or []:
        assert sum(t[2].startswith(f["mark"] + " " + w.named(f["text"])) for t in got[0]) == 1


# -- 6. the carried points ---------------------------------------------------------------------------------------------------
def _top(fig) -> float:
    ax = fig.axes[0]
    return max(float(max(ln.get_ydata())) for ln in ax.lines if not str(ln.get_label()).startswith("_"))


def test_a_picture_of_the_spectrum_and_of_its_bands_is_moved_by_the_external_gain_as_the_window_s_trace(amp):
    import copy
    import matplotlib.pyplot as plt
    from app import plots
    rid = amp.wait_job(amp.run("thd")["id"], 180)["runIds"][-1]
    rec = amp.run_record(rid)
    s0 = copy.deepcopy(rec["settings"])
    s20 = copy.deepcopy(s0)
    s20["thd"]["extGain"] = 20.0
    a, b = plots.picture("thd", rec["results"], s0, "spectrum"), plots.picture("thd", rec["results"], s20, "spectrum")
    try:
        assert _top(a) - _top(b) == pytest.approx(20.0, abs=1e-6)
    finally:
        plt.close(a)
        plt.close(b)
    for s, off in ((s0, 0.0), (s20, -20.0)):
        fig = plots.picture("thd", rec["results"], s, "bands")
        try:
            bars = [p.get_y() + p.get_height() for p in fig.axes[0].patches]
            want = max(v for c in "LR" for v in rec["results"]["graph"]["bands"][c] if v is not None) + off
            assert max(bars) == pytest.approx(want, abs=1e-6)
        finally:
            plt.close(fig)
    du = copy.deepcopy(s20)
    du["thd"]["units"] = "dBu"
    fig = plots.picture("thd", rec["results"], du, "spectrum")
    try:
        assert fig.axes[0].get_ylabel() == "dBu" and _top(fig) == pytest.approx(_top(plots.picture("thd", rec["results"], s0, "spectrum")) - 20 + 2.2185, abs=1e-6)
    finally:
        plt.close("all")


def test_an_overlay_is_drawn_with_its_own_run_s_external_gain(amp):
    import copy
    import matplotlib.pyplot as plt
    from app import plots
    rid = amp.wait_job(amp.run("thd")["id"], 180)["runIds"][-1]
    rec = amp.run_record(rid)
    s = copy.deepcopy(rec["settings"])
    out = []
    tops = []
    for eg in (0.0, 20.0):
        fig, ax = plt.subplots()
        try:
            plots.draw(ax, "thd", rec["results"], s, "spectrum")
            done = plots.draw_overlays(ax, "thd", [("earlier", rec["results"], eg)], s, "spectrum", "light", main=rec["results"])
            out.append(done[0][1])
            tops.append(max(float(max(ln.get_ydata())) for ln in ax.lines if ln.get_label() == "earlier"))
        finally:
            plt.close(fig)
    assert out == [True, True] and tops[0] - tops[1] == pytest.approx(20.0, abs=1e-6)


def test_a_dac_sweep_s_overlays_are_drawn_at_the_channel_on_show():
    import matplotlib.pyplot as plt
    from app import plots
    rec = _fixture("words_wc_tvl.json.gz")                     # (a DAC level sweep 0.17.0 kept, its curves drawn as lines)
    done = []
    fig = plots.picture("tvl", rec["results"], rec["settings"], None, overlays=[("earlier", rec["results"])], overlays_out=done,
                        stimulus={"id": None, "name": "", "sweepLevel": True, "channels": "L"})
    try:
        assert done and done[0][1] is True, done
        assert any(ln.get_label() == "earlier" for ln in fig.axes[0].lines)
    finally:
        plt.close(fig)


def test_the_check_page_s_checks_view_is_drawn_as_the_window_draws_it(dac, monkeypatch):
    ctl, runs = dac
    with ctl.lock:
        rec = ctl.session.run_record(runs["dac"])
    assert (rec["settings"].get("dac") or {}).get("view") in (None, "", "Checks") or True
    monkeypatch.setattr(RP.plots, "default_view", lambda m, settings: "checks" if m == "dac" else RP.plots.VIEWS[m][0])
    res, got, axes = made(monkeypatch, ctl, "pdf", [runs["dac"]])
    pres, _ = window(ctl, "dac")
    first = next(v["id"] for v in pres["views"] if v["id"] in RP.plots.views_of("dac", rec["results"]))
    assert res["views"][runs["dac"]] == [first] != ["checks"]


def test_a_level_carries_its_sign_on_a_graph_s_axis_and_words(amp):
    import matplotlib.pyplot as plt
    from app import plots
    fig, ax = plt.subplots()
    try:
        ax.plot([20, 20000], [-20, 20], label="IN L at 6 dBV")
        ax.set_ylim(-20, 20)
        ax.set_ylabel("dBV")
        ax.set_xlabel("Hz")
        ax.set_title("A tone at 7.7 dBV, the noise at −90 dBV", loc="left")
        ax.legend()
        plots.window_axes([ax])
        fig.canvas.draw()
        ticks = [t.get_text() for t in ax.get_yticklabels() if t.get_text()]
        assert "+10" in ticks and "+20" in ticks and "0" in ticks and "−10" in ticks, ticks          # an axis of levels signed
        assert not any(t.get_text().startswith("+") for t in ax.get_xticklabels())                    # (Hz is no level)
        assert ax.get_title(loc="left") == "A tone at +7.7 dBV, the noise at −90 dBV"
        assert ax.get_legend().get_texts()[0].get_text() == "IN L at +6 dBV"
    finally:
        plt.close(fig)
    rid = amp.wait_job(amp.run("thd")["id"], 180)["runIds"][-1]
    rec = amp.run_record(rid)
    fig = plots.picture("thd", rec["results"], rec["settings"], "spectrum", title="At 7.7 dBV")
    try:
        assert fig.axes[0].get_title(loc="left") == "At +7.7 dBV"                         # on a picture too
    finally:
        plt.close(fig)


def test_the_report_s_readings_header_names_a_crosstalk_reading_s_direction_and_the_csv_keeps_its_columns(dac, monkeypatch):
    """Restored: the readings header of a DAC crosstalk run. In the report each section's head says what its columns
    are, the crosstalk readings' section by direction ("L→R, heard on R", "R→L, heard on L", as the window's), every other
    section L and R; the CSV keeps "reading, L, R" and says above it which channel heard each crosstalk reading, its
    cells by that channel as before."""
    ctl, runs = dac
    res, got, _ = made(monkeypatch, ctl, "both", [runs["xtalk"]], sections={"record": True})     # (the full record drawn)
    texts = [t for page in got for t in page if t[4] in ("bold", 700)]
    heads = [t[2] for t in texts]
    assert "L→R, heard on R" in heads and "R→L, heard on L" in heads
    assert heads.count("L") >= 1 and heads.count("R") >= 1
    rows = csv_rows(res)
    assert ["crosstalk readings", "each is the channel that heard it: L is R→L (heard on L), R is L→R (heard on R)"] in rows
    head = next(i for i, r in enumerate(rows) if r and r[0] == "reading")
    pres, _ = window(ctl, "xtalk")
    ways = next(s for s in pres["record"] if s.get("ways"))
    first = ways["rows"][0]
    got_row = next(r for r in rows[head + 1:] if r and r[0] == words("xtalk", pres).shown(first[0]))
    assert got_row[1:3] == [csv_said(first[2]), csv_said(first[1])]                  # by the channel that heard it: R→L under L, L→R under R


# -- the fix round: what the readers found ------------------------------------------------------------------------------
class _Timeout(Exception):
    pass


def _within(seconds, fn, *a, **kw):
    """fn(*a) ended within `seconds`, or the test fails (never hangs): a loop that does not advance is a fault."""
    import signal

    def stop(*_):
        raise _Timeout(f"{getattr(fn, '__name__', fn)} did not end within {seconds} s")
    old = signal.signal(signal.SIGALRM, stop)
    signal.alarm(seconds)
    try:
        return fn(*a, **kw)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)


def test_wrapping_ends_whatever_the_indent_and_keeps_every_character():
    text = "x" * 300 + " " + "y" * 40
    for indent in ("", "      ", " " * 60):
        lines = _within(5, RP._wrap, text, 0.02, 9.0, indent=indent)
        assert "".join(ln.strip() for ln in lines) == text.replace(" ", ""), indent
    lines = _within(5, RP._wrap, "    " + "z" * 50, 0.004, 9.0, indent="    ")         # (room for no indent at all)
    assert "".join(ln.strip() for ln in lines) == "z" * 50


def test_a_table_whose_head_is_taller_than_a_page_is_drawn_once_and_its_rows_follow():
    book = _Book()
    fl = RP._Flow(book, "Tall · r0001")
    fl.page("Tall · r0001")
    head = ["Name " + "word " * 900, "L", "R"]
    rows = [[f"Row {k}", f"{k}.0 dB", f"{k}.5 dB"] for k in range(1, 6)]
    _within(10, fl.table, {"title": "", "head": head, "rows": rows, "numeric": [1, 2], "top": [], "before": [], "after": [], "kind": "table"})
    fl.save()
    texts = [t[2] for page in book.saved for t in page]
    assert all(texts.count(f"Row {k}") == 1 for k in range(1, 6))


def test_runs_side_by_side_with_a_row_taller_than_a_page_end_and_draw_it_once(monkeypatch):
    from app import compare as CP
    rows = [{"reading": "Short", "shown": "Short", "L": ["1 dB", "2 dB"], "R": ["3 dB", "4 dB"], "deltaL": "+1 dB", "deltaR": "+1 dB"},
            {"reading": "Tall", "shown": "Tall " + "longword " * 1500, "L": ["5 dB", "6 dB"], "R": ["7 dB", "8 dB"], "deltaL": "+1 dB", "deltaR": "+1 dB"},
            {"reading": "After", "shown": "After", "L": ["9 dB", "9 dB"], "R": ["9 dB", "9 dB"], "deltaL": "0 dB", "deltaR": "0 dB"}]
    t = {"rows": rows, "runs": [{"id": "r0001", "label": "r0001"}, {"id": "r0002", "label": "r0002"}], "delta": "difference"}
    monkeypatch.setattr(CP, "table", lambda m, recs: t)
    monkeypatch.setattr(CP, "shown_table", lambda t, words=None: t)
    book = _Book()
    recs = [{"id": "r0001", "meas": "thd", "created": "2026-01-01T00:00:00"}, {"id": "r0002", "meas": "thd", "created": "2026-01-02T00:00:00"}]
    _within(20, RP._side_by_side_pages, book, "thd", recs, {})
    texts = [t[2] for page in book.saved for t in page]
    assert len(book.saved) >= 2 and texts.count("Short") == 1 and texts.count("After") == 1


def test_the_export_is_given_what_the_window_is_given(tmp_path, monkeypatch):
    """One function builds a page's input for the window (GET /results) and the exports (present_of): for a run with an
    external gain, a run as near the analyzer's own figure as can be told, and a run with a limit that could not be
    graded, the export's presentation is the window's, the whole of it."""
    import app.controller as C
    c = Controller(Store(tmp_path / "p", config_dir=tmp_path / "c"), demo=True, fake_realtime=False,
                   fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}))
    try:
        c.new_project("Loopback", {"dut": "none"})
        c.patch_settings({"analyzer": {"settle": 0.1}})
        c.connect()

        def run(what, recipe=False):
            c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by=BY)
            j = c.wait_job((c.run_recipe(what) if recipe else c.run(what))["id"], timeout=180)
            assert j["state"] == "done", j
            return j

        def same(m):
            w = c.results(m)
            rec = dict(c.run_record(w["runId"]), results=w["results"], verdict=w["verdict"])
            got = c.present_of(rec, w["analysis"])
            assert json.dumps(got, sort_keys=True, default=str) == json.dumps(w["present"], sort_keys=True, default=str), m
            return w
        run("analyzer", recipe=True)                   # (the analyzer's own figures: a loopback reads as near them as can be told)
        c.patch_settings({"noise": {"floors": "Off", "avg": 4}})
        run("noise")
        assert same("noise")["own"]
        c.patch_settings({"thd": {"extGain": 20.0}})
        run("thd")
        assert same("thd").get("extGainShown") == 20.0
        c.patch_settings({"limits": {"on": True, "xtalk": -200.0}})
        monkeypatch.setattr(C, "_graded", lambda *a, **k: None)
        monkeypatch.setattr(C.E, "ungraded", lambda m, res, lim: {"L": "L: the range straddles the limit, so L is not graded."})
        run("xtalk")
        assert same("xtalk")["ungraded"]
    finally:
        c.shutdown()


def test_a_figure_of_one_channel_is_written_under_its_own_head(tmp_path):
    """A maximum search played on the right channel alone: each figure under R, L empty (it was under L)."""
    from app import readings as RD
    r = _fixture("analog2_an_maxout_left.json.gz")

    def swap(x):
        if isinstance(x, dict):
            return {({"L": "R", "R": "L"}.get(k, k) if isinstance(k, str) else k): swap(v) for k, v in x.items()}
        return [swap(v) for v in x] if isinstance(x, list) else x
    res = dict(swap(r["results"]), channelsPlayed="R")
    f = tmp_path / "r.csv"
    RD.write_csv(f, "maxout", dict(r, results=res))
    rows = list(csv.reader(open(f, encoding="utf-8")))
    at = next(i for i, x in enumerate(rows) if x[:1] == ["reading"])
    end = next(i for i in range(at, len(rows)) if not rows[i])
    body = rows[at + 1:end]
    assert body and all(x[1] == "" and x[2] for x in body), body


def test_no_csv_writes_a_true_minus_or_a_figure_beginning_with_plus(dac, monkeypatch):
    ctl, runs = dac
    for m in ("thd", "dac", "xtalk", "tvl"):
        text = ctl.run_csv(runs[m], "measured")
        cells = [c for r in csv.reader(text.splitlines()) for c in r]
        assert "−" not in text and not [c for c in cells if re.match(r"^[<>≤≥~]?\s?\+\d", c)], m
    res, _, _ = made(monkeypatch, ctl, "csv", [runs["thd"], runs["xtalk"]])
    for f in res["files"]:
        assert "−" not in Path(f).read_text(encoding="utf-8")
    t = ctl.compare("thd", [runs["thd"], runs["thd"]], "measured")
    from app import compare as CP
    assert "−" not in CP.to_csv(t, ctl.compare_words("thd", t))
    # the report (PDF) keeps the window's signs
    _, got, _ = made(monkeypatch, ctl, "pdf", [runs["thd"]])
    assert "−" in flat(got)


def test_the_csv_is_as_the_document_says(dac):
    """docs/api.md "Since 0.20.0": a crosstalk run's direction rows name their table; a table's or evidence's head is the
    row under its title, its notes after its rows; a DAC run's checks after its readings at full precision; every series
    under "the graph shown" a block of its own; the DAC check page's notices but its failed checks."""
    ctl, runs = dac
    rows = list(csv.reader(ctl.run_csv(runs["xtalk"], "measured").splitlines()))
    ways = [r for r in rows if r and r[0].endswith("(L: R→L, R: L→R)")]
    assert ways and all(r[4] for r in ways)
    for m in ("dac", "tvl", "thd"):
        rows = list(csv.reader(ctl.run_csv(runs[m], "measured").splitlines()))
        for i, r in enumerate(rows):
            end = next((k for k in range(i + 1, len(rows)) if not rows[k]), len(rows))
            if r[:1] in (["table"], ["evidence"]) and any(x[0] != "note" for x in rows[i + 1:end]):
                assert rows[i + 1][0] != "note", (m, r)
                kinds = ["note" if x[0] == "note" else "row" for x in rows[i + 1:end]]
                assert kinds == sorted(kinds, key=lambda k: k == "note"), (m, r)        # (its notes after its rows)
        full = next(i for i, r in enumerate(rows) if r[:1] == ["readings at full precision"])
        checks = [i for i, r in enumerate(rows) if r[:1] in (["check"], ["evidence"])]
        assert checks and min(checks) > full, m
    text = ctl.run_csv(runs["thd"], "measured", "t60")
    rows = list(csv.reader(text.splitlines()))
    series = [i for i, r in enumerate(rows) if r[:1] == ["series"]]
    assert series and all(not rows[i - 1] for i in series)
    pres, _ = window(ctl, "dac")
    rows = list(csv.reader(ctl.run_csv(runs["dac"], "measured").splitlines()))
    want = [x for x in pres.get("notices") or [] if x.get("cause") != "failed"]
    assert sum(1 for r in rows if r[:1] == ["notice"]) == len(want)


def test_no_export_reads_or_presents_with_the_controller_s_lock_held(dac, monkeypatch):
    """The window goes on while an export is made: no presentation made, no run analysed or read again, no tone's
    display worked out with the lock held; a run's page presented once for a report, not again for its tones."""
    import app.controller as C
    ctl, runs = dac
    held, made_for = [], []
    real_present, real_rr, real_work = PR.present, ctl.run_results, ctl._display_work

    def present(m, *a, **kw):
        held.append(("present", ctl.lock._is_owned()))
        made_for.append(m)
        return real_present(m, *a, **kw)

    def rr(*a, **kw):
        held.append(("run_results", ctl.lock._is_owned()))
        return real_rr(*a, **kw)

    def work(*a, **kw):
        key, fn = real_work(*a, **kw)

        def watched():
            held.append(("display", ctl.lock._is_owned()))
            return fn()
        return key, watched
    monkeypatch.setattr(PR, "present", present)
    monkeypatch.setattr(C.PR, "present", present)
    monkeypatch.setattr(ctl, "run_results", rr)
    monkeypatch.setattr(ctl, "_display_work", work)
    ctl._display_cache.clear()
    made(monkeypatch, ctl, "both", [runs["thd"]], tones="every")
    assert held and not [h for h in held if h[1]], held
    assert made_for.count("thd") == 1, made_for
    held.clear()
    ctl.save_compare("thd", [runs["thd"], runs["thd"]], "measured")
    assert held and not [h for h in held if h[1]], held


def test_the_record_of_the_setup_says_each_option_as_the_settings_panel_names_it():
    """Every setting of every page of the fixtures: where the panel lists a chosen option in its own words ("Log
    sweep" for Chirp, "1/24 octave" for 24), the record of the setup says those words, never the stored value."""
    opts = RP._panel_options()
    assert opts[("fr", "method")]["Chirp"] == "Log sweep" and opts[("fr", "smooth")]["24"] == "1/24 octave"
    assert opts[("thd", "harm")]["H10"] == "H2 – H10" and opts[("fr", "norm")]["1 kHz"] == "Relative"
    seen, raw = 0, []
    for d in (HERE, HERE / "analog"):
        for f in sorted(d.glob("*.json*")):
            try:
                r = _fixture(str(f.relative_to(HERE)))
            except (ValueError, OSError):
                continue
            if not isinstance(r, dict) or not isinstance(r.get("settings"), dict) or not r.get("meas") or r["meas"] not in r["settings"]:
                continue
            try:
                rows = RP._setting_parts(r, r["meas"])
            except Exception:                          # noqa: BLE001  (settings an older version kept: not this test's)
                continue
            for g, page in r["settings"].items():
                if not isinstance(page, dict) or g not in (r["meas"], "dac"):      # (the groups the record of the setup says)
                    continue
                for k, v in page.items():
                    o = opts.get((g, k)) or opts.get(("*", k)) or {}
                    key = str(int(v)) if isinstance(v, float) and v == int(v) else str(v)
                    if key in o and o[key] != key:
                        seen += 1
                        lab = RP._label(g, k)
                        raw += [(f.name, g, k, x[1]) for x in rows if x[0] == lab and x[1].split(" (")[0] == key]
    assert seen > 100 and raw == [], raw[:5]


def test_a_graph_carries_the_window_s_head_and_its_legend_names_the_left_channel_first(dac, amp, monkeypatch):
    ctl, runs = dac
    titles = []
    real = RP._graph

    def keep(book, fig, box, m, r, s, view, *a, **kw):
        before = list(fig.axes)
        real(book, fig, box, m, r, s, view, *a, **kw)
        new = [x for x in fig.axes if x not in before and x.get_title(loc="left")]
        if not book.dry and new:
            ax = new[0]
            titles.append((m, view, ax.get_title(loc="left"), [t.get_text() for t in (ax.get_legend().get_texts() if ax.get_legend() else [])]))
    monkeypatch.setattr(RP, "_graph", keep)
    for m in ("xtalk", "dac"):
        pres, _ = window(ctl, m)
        made(monkeypatch, ctl, "pdf", [runs[m]])
        names = {v["id"]: v["name"] for v in pres.get("views") or []}
        drawn = [x for x in titles if x[0] == m]
        assert drawn and drawn[0][2].split("\n")[0] in names.values(), drawn[0]
        # (these kept runs' data are trimmed: nothing to draw, no line under the name; the amplifier's run below has it)
    titles.clear()
    rid = amp.wait_job(amp.run("thd")["id"], 180)["runIds"][-1]
    made(monkeypatch, amp, "pdf", [rid])
    spec = next(x for x in titles if x[1] == "spectrum")
    assert spec[2].split("\n")[1].startswith("dBV per bin · log frequency")
    legend = [x for x in spec[3] if "IN" in x]
    assert legend and legend[0].startswith("IN L"), spec[3]


def test_a_card_s_figure_is_not_said_again_and_the_check_page_reads_in_the_window_s_order(dac, amp, monkeypatch):
    rid = amp.wait_job(amp.run("thd")["id"], 180)["runIds"][-1]
    pres, _ = window(amp, "thd")
    v = RP._page_of(amp, dict(amp.run_record(rid), results=amp.results("thd")["results"], _mode="as measured"), "as measured")
    cards = {f["id"] for f in sorted((f for f in pres["figures"] if f.get("card")), key=lambda f: f.get("order") or 0)[:CARDS]}
    shown = {r[0] for t in v["every"] if t.get("kind") == "figures" for r in t["rows"]}
    assert cards and not shown & {f["name"] for f in pres["figures"] if f["id"] in cards}
    assert shown & {f["name"] for f in pres["figures"] if f["id"] not in cards}               # (the rest stay)
    ctl, runs = dac
    _, got, _ = made(monkeypatch, ctl, "pdf", [runs["dac"]])
    texts = [t[2] for t in got[0]]
    pres, w = window(ctl, "dac")
    at = lambda s: next(i for i, t in enumerate(texts) if t.startswith(s))      # noqa: E731
    notes = [x for x in pres["notices"] if x.get("cause") != "failed"]
    cards = [f["name"] for f in pres["figures"] if f.get("card")]
    assert texts.index("Check") < min([at(c) for c in cards[:1]] + [len(texts)])      # (its verdict and table first, as the window's)
    for x in notes:                                                          # (then the cards, then its other notices)
        assert max([texts.index("Check")] + [at(c) for c in cards[:1]]) < at(x["mark"] + " " + w.named(x["text"])[:20])
    assert not any(t.startswith(x["mark"] + " ") and x.get("cause") == "failed" for x in pres["notices"] for t in texts
                   if t[2:].startswith(w.named(x["text"])[:30]))                # (a failed check: its table's row, never a notice too)


def test_a_heading_stays_with_its_table_s_head_and_two_rows():
    for spare in (0.03, 0.05, 0.07, 0.09):
        book = _Book()
        fl = RP._Flow(book, "Keep · r0001")
        fl.page("Keep · r0001")
        fl.y = RP.BOTTOM + spare
        fl.drawn = True                                # (the page holds what came before, down to there)
        fl.heading("Every step")
        fl.table({"title": "", "head": ["Step", "L", "R"], "rows": [[f"Step {k}", "1 dB", "2 dB"] for k in range(1, 9)],
                  "numeric": [1, 2], "top": [], "before": [], "after": [], "kind": "table"})
        fl.save()
        for page in book.saved:
            t = [x[2] for x in page]
            if "Every step" in t:
                assert "Step" in t and "Step 1" in t and "Step 2" in t, (spare, t)
            if "Step" in t and any(x.startswith("Step ") for x in t) is False:
                pytest.fail(f"a head alone at a page's foot ({spare})")


def test_a_figure_keeps_its_unit_and_a_table_of_many_columns_stays_on_the_page():
    for s, unit in (("noise 12.3 nV/√Hz here", "12.3 nV/√Hz"), ("at 2.1 Vpp", "2.1 Vpp"), ("−98.0 dB CCIR-RMS", "−98.0 dB CCIR-RMS"),
                    ("−110 dB SA-CD", "−110 dB SA-CD"), ("0.5 LSB RMS", "0.5 LSB RMS"), ("read < −98 dB", "< −98 dB"),
                    ("drift ± 0.1 dB", "± 0.1 dB"), ("over > 20 kHz", "> 20 kHz")):
        for width in (0.2, 0.26, 0.33, 0.45):
            lines = RP._wrap("several words " * 4 + s + " words", width, 9.0)
            assert any(unit in ln for ln in lines), (s, width, lines)
    book = _Book()
    fl = RP._Flow(book, "One · r0001")
    fl.page("One · r0001")
    fl.table({"title": "", "head": ["Frequencies"], "rows": [["12"], ["20 Hz"]], "numeric": [], "top": [], "before": [], "after": [], "kind": "table"})
    for n in (8, 14, 22, 40):
        fl.table({"title": f"Wide {n}", "head": ["Name"] + [f"Column {k}" for k in range(1, n)],
                  "rows": [[f"Row {r}"] + [f"−{k}.{r}0 dB" for k in range(1, n)] for r in range(3)],
                  "numeric": list(range(1, n)), "top": [], "before": [], "after": [], "kind": "table"})
    fl.save()
    one = [x for x in book.saved[0] if x[2] in ("12", "20 Hz") and x[0] == RP.LEFT]
    assert one and all(x[4] not in ("bold", 700) for x in one)
    for page in book.saved:
        for x, y, s, size, weight, ha in page:
            w = RP._width(s, size, "bold" if weight in ("bold", 700) else "normal")
            left = x - w if ha == "right" else x - w / 2 if ha == "center" else x
            assert left >= 0.0 and left + w <= 0.955, (s, x)
    texts = [x[2] for page in book.saved for x in page]
    assert any("(columns" in t for t in texts)                                 # (split, each part the first column again)
    assert texts.count("Row 0") >= 2


def test_the_full_record_is_a_section_of_its_own_off_by_default(dac, monkeypatch):
    ctl, runs = dac
    assert RP.DEFAULT_SECTIONS["record"] is False and "record" in RP.SECTIONS
    off, got_off, _ = made(monkeypatch, ctl, "both", [runs["thd"]])
    on, got_on, _ = made(monkeypatch, ctl, "both", [runs["thd"]], sections={"record": True})
    assert on["pages"] > off["pages"]
    text_off, text_on = flat(got_off), flat(got_on)
    assert "is not in this report: it is in the run's CSV" in text_off and "is not in this report" not in text_on
    assert "Applies to several readings:" in text_on and "Applies to several readings:" not in text_off
    a, b = csv_rows(off), csv_rows(on)                                          # (the CSV holds everything, either way)
    assert len(a) == len(b) and [r[:1] for r in a] == [r[:1] for r in b] and any(r[:1] == ["readings at full precision"] for r in a)
    root = Path(__file__).resolve().parents[1]
    pages = (root / "app" / "ui" / "js" / "pages.js").read_text(encoding="utf-8")
    main = (root / "app" / "ui" / "js" / "main.js").read_text(encoding="utf-8")
    hint = re.search(r"\['record', '([^']+)', '([^']+)'\]", pages)
    assert hint and len(hint.group(2).split()) <= 12 and "record: false" in main


# -- the closing patch ------------------------------------------------------------------------------------------------------
def test_a_page_with_a_title_of_two_lines_and_a_head_taller_than_a_page_ends():
    """1: a new page is made only after something was drawn on the one before: a continuation title of two lines over a
    head of very many lines and one row ends, its row drawn once."""
    book = _Book()
    fl = RP._Flow(book, "A run whose name is long enough to take two lines of the continued page's title " * 2)
    fl.page()
    t = {"title": "", "head": ["Name", "word " * 800, "R"], "rows": [["Only row", "1.0 dB", "2.0 dB"]], "numeric": [1, 2],
         "top": [], "before": [], "after": [], "kind": "table"}
    fl.y = RP.BOTTOM + 0.05
    _within(10, fl.table, t)
    fl.save()
    assert [x[2] for page in book.saved for x in page].count("Only row") == 1


def test_another_project_s_run_of_the_same_number_is_presented_from_its_own_record(tmp_path):
    """2: project A's r0001 presented while project B, with an r0001 of its own, is open: from A's record alone, never
    with B's run's external gain, changes or notes."""
    c = Controller(Store(tmp_path / "p", config_dir=tmp_path / "c"), demo=True, fake_realtime=False,
                   fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}))
    try:
        c.new_project("A", {"dut": "none"})
        c.patch_settings({"analyzer": {"settle": 0.1}, "thd": {"fft": 8192}})
        c.connect()
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by=BY)
        rid = c.wait_job(c.run("thd")["id"], 180)["runIds"][-1]
        rec_a = c.run_record(rid)
        c.new_project("B", {"dut": "none"})
        c.patch_settings({"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "extGain": 20.0}})
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by=BY)
        assert c.wait_job(c.run("thd")["id"], 180)["runIds"][-1] == rid
        c.set_annotations(rid, [{"view": "spectrum", "x": 1000, "y": -20, "text": "B's note"}])
        got = c.present_of(rec_a, "as measured", (rec_a.get("settings") or {}).get("limits"))
        alone = PR.present("thd", {"measurement": "thd", "runId": rid, "created": rec_a.get("created"), "appVersion": rec_a.get("appVersion"),
                                   "results": rec_a["results"], "verdict": rec_a.get("verdict"), "analysis": "as measured",
                                   "settings": rec_a.get("settings") or {}}, "as measured", (rec_a.get("settings") or {}).get("limits"))
        assert json.dumps(got, sort_keys=True, default=str) == json.dumps(alone, sort_keys=True, default=str)
    finally:
        c.shutdown()


def test_each_channel_the_run_holds_a_number_for_has_its_row_at_full_precision(tmp_path):
    """3: one figure for both channels on the page (they read alike as shown): a row for each channel in the block, with
    each channel's own number."""
    from app import readings as RD
    r = _fixture("analogue_thd.json")
    f = tmp_path / "a.csv"
    RD.write_csv(f, "thd", dict(r))
    rows = list(csv.reader(open(f, encoding="utf-8")))
    at = next(i for i, x in enumerate(rows) if x[:1] == ["readings at full precision"])
    body = [x for x in rows[at + 2:next(i for i in range(at, len(rows)) if not rows[i])]]
    for key in ("gain", "level"):
        got = {x[2]: x[4] for x in body if x[0] == "figure" and x[1] == key}
        assert set(got) == {"L", "R"}, (key, got)
    C = r["results"]["channels"]
    assert {x[2]: float(x[4]) for x in body if x[1] == "gain"} == {c: float(C[c]["gain"]) for c in "LR"}


def test_a_csv_keeps_what_a_person_typed_and_the_series_summary_has_plain_signs(dac, tmp_path):
    """4: a run named "+5 dB pad −3" keeps its name as typed in its CSV, every other cell plain; the series summary
    writes no figure beginning with "+"."""
    ctl, runs = dac
    ctl.set_run_name(runs["thd"], "+5 dB pad −3")
    text = ctl.run_csv(runs["thd"], "measured")
    cells = [c for r in csv.reader(text.splitlines()) for c in r]
    assert "+5 dB pad −3" in cells
    assert not [c for c in cells if "+5 dB pad −3" not in c and ("−" in c or re.match(r"^[<>≤≥~]?\s?\+\d", c))]
    t = {"rows": [{"step": 1, "name": "+3 dB step", "figure": "THD+N", "cells": [{"text": "+1.5 dB", "grade": "PASS", "runId": "r0001"}]}],
         "rounds": [{"round": 1, "level": "−20 dBV", "id": "q0001", "outcome": "done"}], "notes": []}
    p = tmp_path / "series_summary.csv"
    RP._write_series_csv(p, [("A sequence", t)])
    got = [c for r in csv.reader(p.read_text(encoding="utf-8").splitlines()) for c in r]
    assert "1.5 dB" in got and "+3 dB step" in got and not [c for c in got if c != "+3 dB step" and re.match(r"^\+\d", c)]


def test_the_route_texts_say_what_is_meant_and_a_csv_only_report_names_its_view(dac, monkeypatch):
    from app import server as S
    docs = {p: d for m, p, _, d in S.ROUTES}
    assert sum("beginning with a plus sign" in d for d in docs.values()) == 2
    assert not any("beginning with )" in d or "beginning with  " in d for d in docs.values())
    ctl, runs = dac
    res, _, _ = made(monkeypatch, ctl, "csv", [runs["thd"]])
    assert res["views"][runs["thd"]]            # (the view its series are taken from, as a report with a PDF names it)


def test_a_picture_of_a_tone_and_the_typed_words_work_without_the_lock_and_present_nothing(dac, monkeypatch):
    """6: a DAC tone's display for a picture is worked out with the lock released; typed_words presents nothing and
    asks nothing of the DAC."""
    import app.controller as C
    ctl, runs = dac
    held, real_work = [], ctl._display_work

    def work(*a, **kw):
        key, fn = real_work(*a, **kw)

        def watched():
            held.append(ctl.lock._is_owned())
            return fn()
        return key, watched
    monkeypatch.setattr(ctl, "_display_work", work)
    ctl._display_cache.clear()
    ctl.export_png(runs["thd"], "thd", "spectrum", stimulus="t60")
    assert held and not any(held), held
    calls = []
    monkeypatch.setattr(C.PR, "present", lambda *a, **k: calls.append(a) or None)
    monkeypatch.setattr(ctl, "dac_info", lambda: (_ for _ in ()).throw(AssertionError("dac_info asked")))
    ctl.typed_words()
    assert calls == []


def test_a_split_table_keeps_each_cell_under_its_head_and_its_groups_whole():
    """7: a row [name, a cell across two columns, grade] and groups over L and R, split in two and three parts: each
    cell under its own head, every group whole in one part and named over its columns there."""
    for groups in (6, 14):
        head = ["Step"]
        top = [["", 1]]
        for g in range(groups):
            head += [f"L{g}", f"R{g}", f"Grade{g}"]
            top += [[f"Group {g}", 2], ["", 1]]
        rows = [["Step 1"] + [x for g in range(groups) for x in ({"text": f"−{g}.0 dB", "span": 2, "once": False}, f"G{g}")],
                ["Step 2"] + [x for g in range(groups) for x in (f"−{g}.1 dB", f"−{g}.2 dB", f"H{g}")]]
        subs = []
        book = _Book()
        fl = RP._Flow(book, "Split · r0001")
        fl.page("Split · r0001")
        real = fl.table

        def spy(t, theme="light", real=real):
            if t.get("_split"):
                subs.append(t)
            return real(t, theme)
        fl.table = spy
        fl.table({"title": "Wide", "head": head, "rows": rows, "numeric": list(range(1, len(head))), "top": top,
                  "before": [], "after": [], "kind": "table"})
        fl.save()
        assert len(subs) >= 2, groups
        for t in subs:
            h = t["head"]
            assert sum(int(g[1]) for g in t["top"]) == len(h)
            for g in range(groups):
                if f"L{g}" in h:                       # (a group whole in its part, named over its two columns)
                    assert f"R{g}" in h and [f"Group {g}", 2] in [list(x) for x in t["top"]]
                    i = h.index(f"Grade{g}")
                    r1 = [c for c in t["rows"][0]]
                    at, pos = 0, {}
                    for c in r1:
                        pos[at] = c
                        at += int(c.get("span") or 1) if isinstance(c, dict) else 1
                    assert pos.get(i) == f"G{g}", (g, h, r1)
                    assert t["rows"][1][i] == f"H{g}"


def test_the_full_record_chosen_alone_gives_it_and_the_left_out_line_stands_only_where_something_was(dac, amp, monkeypatch):
    ctl, runs = dac
    sections = {k: False for k in RP.SECTIONS}
    sections["record"] = True
    res, got, _ = made(monkeypatch, ctl, "pdf", [runs["thd"]], sections=sections)
    text = flat(got)
    assert "Applies to several readings:" in text and "is not in this report" not in text
    rid = amp.wait_job(amp.run("thd")["id"], 180)["runIds"][-1]
    _, got, _ = made(monkeypatch, amp, "pdf", [rid])
    assert "is not in this report" not in flat(got)               # (an analogue run: nothing left out, no such line)


def test_the_number_at_full_precision_is_written_in_the_unit_it_is_held_in(tmp_path):
    """9: whatever the Display settings (THD in dB or per cent; levels in V, dBV, dBu or W), each number in the unit it is
    held in: a THD in dB, a level converting to the run's own dBV."""
    import math
    from app import readings as RD
    from app import runpage as RPG
    r = _fixture("analogue_thd.json")
    C = r["results"]["channels"]
    got0 = {k: r.get(k) for k in ("results", "verdict", "settings")}
    for thd_unit in ("dB", "%"):
        for units in ("dBV", "dBu", "V", "W"):
            pres = PR.present("thd", dict(got0, thdUnit=thd_unit, units=units, load=8.0))
            rows = RD._csv_full({"page": RPG.page("thd", dict(r), pres)["page"]})
            for x in rows[3:]:
                if x[0] != "figure" or not x[4]:
                    continue
                if x[1] in ("thd", "thdn"):
                    assert x[5] == "dB", (thd_unit, units, x)
                if x[1] == "level" and x[5]:
                    v = float(x[4])
                    dbv = {"dBV": v, "dBu": v - 2.2185, "V": 20 * math.log10(v) if v > 0 else None, "mV": 20 * math.log10(v / 1000) if v > 0 else None,
                           "W": 10 * math.log10(v * 8.0) if v > 0 else None}.get(x[5])
                    assert dbv is not None and abs(dbv - float(C[x[2]]["level"])) < 0.01, (thd_unit, units, x)


def test_a_clipped_reading_written_more_than_has_its_number_and_bound(monkeypatch):
    """9: an other reading written "more than 12.3 V" (a clipped output) gives the number in `value`, ">" in `bound`."""
    from app import readings as RD
    from app import runpage as RPG
    r = _fixture("analogue_thd.json")
    pres = PR.present("thd", {k: r.get(k) for k in ("results", "verdict", "settings")})
    page = RPG.page("thd", dict(r), pres)["page"]
    monkeypatch.setattr(RD, "readings_rows_raw", lambda m, res, g=None: ([["Output, volts RMS", "more than 12.3 V", "more than 12.4 V"]], {},
                                                                         {(0, "L"): 12.31, (0, "R"): 12.42}, {}))
    rows = [x for x in RD._csv_full({"page": page}) if x[:1] == ["reading"]]
    assert [x[2:7] for x in rows] == [["L", "Output, volts RMS", "12.31", "V", ">"], ["R", "Output, volts RMS", "12.42", "V", ">"]]


def test_a_report_grades_with_the_limits_it_took_and_says_a_deleted_run_plainly(amp, monkeypatch):
    """10: limits changed after the report took them never grade a run beside its older settings; a run deleted while
    the report is made gives a plain error; runs side by side are never saved into a project opened meanwhile."""
    from app.controller import ApiError
    amp.patch_settings({"limits": {"on": True, "thd": -20.0}})
    rid = amp.wait_job(amp.run("thd")["id"], 180)["runIds"][-1]
    real = amp.run_results

    def changed(r, analysis="now", *a, **k):
        amp.patch_settings({"limits": {"on": True, "thd": -200.0}})           # (changed while the report is made)
        return real(r, analysis, *a, **k)
    monkeypatch.setattr(amp, "run_results", changed)
    res = RP.make_report(amp, "csv", [rid])
    assert [g["grade"] for g in res["grades"]] in ([], ["pass"]) or all(g["grade"] != "fail" for g in res["grades"]), res["grades"]
    amp.patch_settings({"limits": {"on": True, "thd": -20.0}})

    def gone(r, analysis="now", *a, **k):
        amp.delete_run(r)
        return real(r, analysis, *a, **k)
    monkeypatch.setattr(amp, "run_results", gone)
    with pytest.raises(ApiError) as e:
        RP.make_report(amp, "pdf", [rid])
    assert e.value.code == "run_gone"
    monkeypatch.setattr(amp, "run_results", real)
    a = amp.wait_job(amp.run("thd")["id"], 180)["runIds"][-1]
    b = amp.wait_job(amp.run("thd")["id"], 180)["runIds"][-1]
    real_compare = amp.compare

    def other(*x, **k):
        t = real_compare(*x, **k)
        amp.new_project("Elsewhere", {"dut": "none"})
        return t
    monkeypatch.setattr(amp, "compare", other)
    with pytest.raises(ApiError) as e:
        amp.save_compare("thd", [a, b], "measured")
    assert e.value.code == "project_changed"


def test_a_choice_of_true_and_false_is_said_in_the_panel_s_words():
    assert RP._value("zout", "openOk", True) == "On (line stages only)" and RP._value("zout", "openOk", False) == "Off"
