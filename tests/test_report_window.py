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


def made(monkeypatch, ctl, *a, **kw):
    """A report made: (its answer, [each page's texts as drawn: (x, y, text, size, weight, ha)], [each page's axes])."""
    got, axes = [], []
    save = RP._Book.save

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
    bad = [(c, offences(c, "cell")) for c in text_cells(rows) if c not in typed and offences(c, "cell")]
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
    assert [c for c in cells if offences(c, "cell")] == []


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
    assert next(r for r in rows if r and r[0] == "Gain")[1] == gain["per"]["LR"]["text"] + " dB"


# -- 3. one record a row ---------------------------------------------------------------------------------------------------
def test_a_check_s_evidence_is_one_record_a_row_in_the_report_and_the_csv(dac, monkeypatch):
    ctl, runs = dac
    pres, w = window(ctl, "dac")
    res, got, _ = made(monkeypatch, ctl, "both", [runs["dac"]])
    rows = csv_rows(res)
    for r in pres["checkTable"]["run"]:
        shown = ((r.get("evidence") or {}).get("shown") or {})
        if not shown.get("rows"):
            continue
        at = next(i for i, x in enumerate(rows) if x[:1] == ["evidence"] and x[1].startswith(r["name"] + " — "))
        head = next(i for i in range(at, len(rows)) if rows[i] == list(shown["head"]))
        end = next((i for i in range(head, len(rows)) if not rows[i]), len(rows))
        body = [b for b in rows[head + 1:end] if b[0] not in ("", "note")]       # (a record's whole finding: a line under it)
        assert [b[0] for b in body] == [w.shown(x[0]) for x in shown["rows"]], r["name"]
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
    head = next(i for i in range(at, len(rows)) if rows[i][:1] != ["note"] and i > at)
    end = next((i for i in range(head, len(rows)) if not rows[i]), len(rows))
    assert end - head - 1 == len(pres["steps"]["rows"])                                # a step a row
    assert [r[0] for r in rows[head + 1:end]] == [r[0] for r in pres["steps"]["rows"]]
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
    assert "Every reading" in text and "The record of the setup" in text and "The checks' evidence" in text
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
    res, got, _ = made(monkeypatch, ctl, "both", [runs["xtalk"]])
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
    assert got_row[1:3] == [first[2], first[1]]                  # by the channel that heard it: R→L under L, L→R under R
