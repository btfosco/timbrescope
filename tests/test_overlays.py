"""Runs laid on one another, as the report's "runs together" page and an exported PNG draw them: in the main run's units
and against its x quantity, or left out and named as such; only what is drawn is said to be laid on. Demo only."""
import tempfile
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("matplotlib")

import matplotlib.figure                                            # noqa: E402

from app import report as RP                                        # noqa: E402
from app.controller import Controller                               # noqa: E402
from app.store import Store                                         # noqa: E402
from qa403.fake import FakeAnalyzer                                 # noqa: E402

BY = "the overlay tests"
TOGETHER = {"combined": True, "graph": False, "readings": False, "checks": False, "settings": False, "cover": False,
            "summary": False, "grades": False}


def make(tmp, factory=None, fields=None, settings=None, demo_device=None):
    kw = {} if factory is None else {"fake_factory": factory}
    c = Controller(Store(tmp / "data", config_dir=tmp / "cfg"), demo=True, fake_realtime=False, **kw)
    c.new_project("Overlay tests", fields or {"dut": "device", "device": "An amplifier", "load": 8.0, "rated": 6.0})
    base = {"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "xtalk": "Off"}, "fr": {"len": 65536}, "noise": {"fft": 8192}}
    if demo_device:
        base["analyzer"]["demoDevice"] = demo_device
    c.patch_settings(base)
    if settings:
        c.patch_settings(settings)
    c.connect()
    return c


@pytest.fixture
def tmp():
    with tempfile.TemporaryDirectory(prefix="ovl-") as d:
        yield Path(d)


def amp(**kw):
    d = dict(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_clip_v=12.0, dut_knee=0.9)
    d.update(kw)
    return lambda: FakeAnalyzer(**d)


def run(c, m):
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by=BY)
    job = c.run(m)
    for _ in range(40):
        j = c.wait_job(job["id"], 300)
        if j["state"] != "waiting":
            assert j["state"] == "done", j
            return j["runIds"][-1]
        p = j.get("prompt") or {}
        c.continue_job(j["id"], by=BY, answer="230 V" if p.get("note") else None)
    raise AssertionError("the job never ended")


def together(monkeypatch, c, ids):
    """The report's runs-together page for ids (the last drawn as itself): its sentence over the graph, and the graph's
    lines [(label, x, y)] and legend."""
    got = []
    save = RP._Book.save

    def keep(book, fig):
        if not book.dry:
            texts = [t.get_text() for t in fig.texts]
            if any("runs together" in t for t in texts) and not any("continued" in t for t in texts):
                ax = max(fig.axes, key=lambda a: len(a.get_lines()))
                got.append({"says": " ".join(t for t in texts if not t.endswith("runs together") and t not in ("Run", "Measured", "Result"))[:600],
                            "lines": [(str(ln.get_label()), np.asarray(ln.get_xdata(), dtype=float), np.asarray(ln.get_ydata(), dtype=float))
                                      for ln in ax.get_lines()],
                            "legend": [t.get_text() for t in ax.get_legend().get_texts()] if ax.get_legend() else []})
        save(book, fig)
    monkeypatch.setattr(RP._Book, "save", keep)
    RP.make_report(c, "pdf", ids, sections=TOGETHER)
    monkeypatch.setattr(RP._Book, "save", save)
    assert got, "no runs-together page"
    return got[0]


def overlay_lines(page, rid):
    """The lines of the run laid on the page: the one labelled with its id and the unlabelled ones that follow it."""
    out, on = [], False
    for lab, x, y in page["lines"]:
        if lab == rid:
            on = True
        elif not lab.startswith("_"):
            on = False
        if on and len(y) > 1:
            out.append((x, y))
    return out


def peak(lines):
    return max(float(np.nanmax(np.abs(y))) for _, y in lines)


def test_hum_laid_on_hum_is_drawn_in_the_main_run_s_unit(tmp, monkeypatch):
    hums, k = [3e-3, 0.3e-3], {"i": 0}
    c = make(tmp, lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, hum=[(60.0, hums[k["i"]])]),
             {"dut": "device", "device": "A line stage"}, {"noise": {"fft": 32768, "view": "Hum", "avg": 2}})
    try:
        r1 = run(c, "noise")                           # 3 mV RMS of hum: 4.24 mV peak
        k["i"] = 1
        c.disconnect()
        c.connect()
        r2 = run(c, "noise")                           # 0.3 mV RMS: drawn in µV
        pg = together(monkeypatch, c, [r2, r1])                                      # 0.3 mV laid on the mV axis of 3 mV
        assert pg["says"].startswith(f"Drawn as itself: {r1}. Laid on it: {r2}.")
        assert peak(overlay_lines(pg, r2)) == pytest.approx(0.425, rel=0.02)         # mV, not 425
    finally:
        c.shutdown()


def test_a_run_mostly_off_the_main_run_s_scales_is_not_said_to_be_laid_on(tmp, monkeypatch):
    """3 mV of hum (±4250 µV, converted) on the ±470 µV axis of 0.3 mV: a few steep strokes near its zero crossings were
    drawn and the run named as laid on; it is left out, and the page, the PNG and the export's answer say why."""
    hums, k = [3e-3, 0.3e-3], {"i": 0}
    c = make(tmp, lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, hum=[(60.0, hums[k["i"]])]),
             {"dut": "device", "device": "A line stage"}, {"noise": {"fft": 32768, "view": "Hum", "avg": 2}})
    try:
        r1 = run(c, "noise")
        k["i"] = 1
        c.disconnect()
        c.connect()
        r2 = run(c, "noise")
        pg = together(monkeypatch, c, [r1, r2])
        assert pg["says"].startswith(f"Drawn as itself: {r2}. Not laid on it: {r1} (only ")
        assert "of it falls within this graph's scales)" in pg["says"] and "Laid on it" not in pg["says"]
        assert not overlay_lines(pg, r1) and r1 not in pg["legend"]
        texts = {}
        save = matplotlib.figure.Figure.savefig

        def spy(fig, *a, **kw):
            texts["all"] = [t.get_text() for t in fig.texts]
            texts["legend"] = [t.get_text() for t in fig.axes[0].get_legend().get_texts()] if fig.axes[0].get_legend() else []
            return save(fig, *a, **kw)
        monkeypatch.setattr(matplotlib.figure.Figure, "savefig", spy)
        out = c.export_png(r2, None, None, overlays=[r1], stamp=True)
        assert out["overlays"]["drawn"] == [] and out["overlays"]["leftOut"][0]["id"] == r1
        assert "falls within this graph's scales" in out["overlays"]["leftOut"][0]["why"]
        stamp = next(t for t in texts["all"] if r2 in t)
        assert f"+ {r1}" not in stamp and f"not laid on: {r1}, only" in stamp.replace("\n", " ") and r1 not in texts["legend"]
        plain = c.export_png(r2, None, None)["path"]
        assert "_with_" not in Path(out["path"]).name       # the file's name names only the overlays drawn
        assert Path(out["path"]).name.endswith(f"_without_{r1}.png") and out["path"] != plain   # not the plain export's
        # zoomed out to hold all of it (the window's PNG button sends its zoom): judged against the zoom, so drawn whole
        out = c.export_png(r2, None, None, overlays=[r1], stamp=True, zoom={"y0": -5000.0, "y1": 5000.0})
        assert out["overlays"]["drawn"] == [r1] and not out["overlays"]["leftOut"] and "cut" not in out["overlays"]
        stamp = next(t for t in texts["all"] if r2 in t)
        assert f"+ {r1}" in stamp and "not laid on" not in stamp and r1 in texts["legend"]
        assert Path(out["path"]).name.endswith(f"_with_{r1}.png")
    finally:
        c.shutdown()


def test_a_zoom_in_cuts_an_overlay_no_more_than_the_main_run(tmp):
    """Zoomed into detail (the window's PNG button sends its zoom), an overlay the size of the main run is cut by the
    zoom just as the main run is: it is drawn, and not said to be cut; one off the main run's own scales stays out."""
    hums, k = [0.3e-3, 3e-3, 0.3e-3], {"i": 0}
    c = make(tmp, lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, hum=[(60.0, hums[k["i"]])]),
             {"dut": "device", "device": "A line stage"}, {"noise": {"fft": 32768, "view": "Hum", "avg": 2}})
    try:
        rs = []
        for i in range(3):
            k["i"] = i
            if i:
                c.disconnect()
                c.connect()
            rs.append(run(c, "noise"))
        r1, r2, r3 = rs
        for z in ({"y0": -100.0, "y1": 100.0}, {"x0": 5.0, "x1": 10.0, "y0": 0.0, "y1": 500.0}):
            out = c.export_png(r3, None, "Hum", overlays=[r1, r2], stamp=True, zoom=z)
            assert out["overlays"]["drawn"] == [r1], (z, out)
            assert [d["id"] for d in out["overlays"]["leftOut"]] == [r2] and "cut" not in out["overlays"], (z, out)
        out = c.export_png(r3, None, "Hum", overlays=[r1], zoom={"x0": 1e6, "x1": 2e6})   # none of it within the zoom
        assert out["overlays"]["drawn"] == [] and out["overlays"]["leftOut"][0]["why"].startswith("none of it")
    finally:
        c.shutdown()


def test_a_sweep_zoomed_between_two_steps_keeps_an_overlay_whose_line_crosses_the_zoom(tmp):
    """A stepped sweep at octave points zoomed between two of its steps: no point of either run lies within the zoom,
    but both lines cross it, so an identical re-run laid on is drawn just as the main run is, and not said to be cut."""
    c = make(tmp, amp(), settings={"tvf": {"pts": "1", "fft": 8192, "level": -20.0}})
    try:
        s1, s2 = run(c, "tvf"), run(c, "tvf")
        out = c.export_png(s2, None, "Gain", overlays=[s1], stamp=True, zoom={"x0": 1300.0, "x1": 2400.0})
        assert out["overlays"]["drawn"] == [s1] and not out["overlays"]["leftOut"] and "cut" not in out["overlays"], out
        out = c.export_png(s2, None, "Gain", overlays=[s1], zoom={"x0": 1300.0, "x1": 2400.0, "y0": 40.0, "y1": 50.0})
        assert out["overlays"]["drawn"] == [] and out["overlays"]["leftOut"][0]["why"].startswith("none of it"), out
    finally:
        c.shutdown()


def test_a_transfer_curve_in_percent_laid_on_one_in_ppm(tmp, monkeypatch):
    c = make(tmp, lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, distortion=(0.0, 0.002)),
             {"dut": "device", "device": "A line stage"}, {"thd": {"fft": 32768, "view": "Transfer", "level": 0.0}})
    try:
        r1 = run(c, "thd")                             # 0.0996 % of the peak at 0 dBV
        c.patch_settings({"thd": {"level": -40.0}})
        r2 = run(c, "thd")                             # parts per million at -40 dBV
        tr = c.run_record(r2)["results"]["graph"]["transfer"]
        ppm = max(abs(v) for ch in ("L", "R") for h in ("up", "down") for v in tr[ch][h] if v is not None)
        c.open_run(r1)
        pg = together(monkeypatch, c, [r2, r1])        # the ppm run on the % axis: converted to %, both halves
        assert pg["says"].startswith(f"Drawn as itself: {r1}. Laid on it: {r2}.")
        assert peak(overlay_lines(pg, r2)) == pytest.approx(ppm, rel=0.02) and ppm < 0.01 and len(overlay_lines(pg, r2)) == 4
    finally:
        c.shutdown()


def test_a_long_trend_in_minutes_laid_on_one_in_seconds(tmp, monkeypatch):
    c = make(tmp, None, {"dut": "device", "device": "A line stage"}, {"trend": {"fft": 8192, "every": 10, "duration": 320.0}})
    try:
        r1 = run(c, "trend")                           # past 300 s: drawn in minutes
        c.patch_settings({"trend": {"duration": 120.0}})
        r2 = run(c, "trend")
        pg = together(monkeypatch, c, [r1, r2])
        assert max(float(np.nanmax(x)) for x, _ in overlay_lines(pg, r1)) == pytest.approx(320, rel=0.02)
        # past the 120 s run's scale: drawn, cut at the edge, and said to be
        assert pg["says"].startswith(f"Drawn as itself: {r2}. Laid on it: {r1} (cut at this graph's edges, ")
        out = c.export_png(r2, None, None, overlays=[r1], stamp=True)
        assert out["overlays"]["drawn"] == [r1] and out["overlays"]["cut"][0]["id"] == r1
        assert out["overlays"]["cut"][0]["why"].startswith("cut at this graph's edges, ") and out["overlays"]["cut"][0]["why"].endswith(" % of it outside")
        out = c.export_png(r2, None, None, overlays=[r1], stamp=True, zoom={"x0": 0.0, "x1": 330.0})
        assert out["overlays"]["drawn"] == [r1] and "cut" not in out["overlays"]    # the zoom holds all of it
        c.open_run(r1)
        pg = together(monkeypatch, c, [r2, r1])
        assert max(float(np.nanmax(x)) for x, _ in overlay_lines(pg, r2)) == pytest.approx(2.0, rel=0.02)
    finally:
        c.shutdown()


def test_a_level_sweep_set_in_volts_laid_on_one_set_in_watts(tmp, monkeypatch):
    c = make(tmp, amp(), {"dut": "device", "device": "An amplifier", "load": 8.0, "rated": 6.0, "loadWatts": 50.0},
             {"tvl": {"fft": 8192, "step": 5.0, "drive": "Output volts", "fromV": 0.3, "toV": 6.0}})
    try:
        r1 = run(c, "tvl")
        c.patch_settings({"tvl": {"drive": "Output watts", "fromW": 0.01, "toW": 5.0}})
        r2 = run(c, "tvl")
        pg = together(monkeypatch, c, [r1, r2])
        xs = np.concatenate([x for x, _ in overlay_lines(pg, r1)])
        assert pg["says"].startswith(f"Drawn as itself: {r2}. Laid on it: {r1}.")
        assert 0.011 <= np.nanmin(xs) and np.nanmax(xs) <= 4.5 * 1.02          # watts, not 0.3 to 6
    finally:
        c.shutdown()


def test_views_labelled_by_output_balance_or_part_take_overlays_and_those_without_lines_say_so(tmp, monkeypatch):
    c = make(tmp, None, {"dut": "device", "device": "An amplifier", "load": 8.0, "rated": 6.0, "loadWatts": 50.0},
             {"zout": {"pts": "1", "fft": 8192}, "wave": {"fft": 16384}, "trend": {"fft": 8192, "duration": 4.0, "show": "Balance"},
              "pop": {"duration": 2.0, "view": "Whole recording"}}, demo_device="Push-pull amp")
    try:
        for m, n in (("zout", 2), ("wave", 2), ("trend", 1)):
            a, b = run(c, m), run(c, m)
            pg = together(monkeypatch, c, [a, b])
            assert len(overlay_lines(pg, a)) == n, m
            assert pg["says"].startswith(f"Drawn as itself: {b}. Laid on it: {a}."), m
        a, b = run(c, "pop"), run(c, "pop")            # the whole recording: filled areas, no lines
        pg = together(monkeypatch, c, [a, b])
        assert pg["says"].startswith(f"Drawn as itself: {b}. Not laid on it: {a} (this view has no lines to lay on).")
        assert "Laid on it" not in pg["says"] and a not in pg["legend"]
    finally:
        c.shutdown()


def test_an_impedance_run_laid_on_another(tmp, monkeypatch):
    c = make(tmp, None, {"dut": "jig", "device": "A woofer", "rs": 100.0}, {"imp": {"len": 65536}}, demo_device="Loudspeaker driver")
    try:
        a = run(c, "imp")
        c.patch_settings({"imp": {"smooth": "6"}})
        b = run(c, "imp")
        pg = together(monkeypatch, c, [a, b])
        assert len(overlay_lines(pg, a)) == 1 and a in pg["legend"]
    finally:
        c.shutdown()


def test_a_run_of_another_kind_is_left_out_and_named_and_the_png_says_so(tmp, monkeypatch):
    c = make(tmp, amp(), {"dut": "device", "device": "An amplifier", "load": 8.0, "rated": 6.0, "loadWatts": 50.0},
             {"imd": {"fft": 32768, "level": -20.0}})
    try:
        r1 = run(c, "imd")                             # one level: a spectrum
        c.patch_settings({"imd": {"mode": "Sweep", "from": -30.0, "to": -10.0, "step": 5.0}})
        r2 = run(c, "imd")                             # against level
        pg = together(monkeypatch, c, [r1, r2])
        assert pg["says"].startswith(f"Drawn as itself: {r2}. Not laid on it: {r1} (drawn against Hz where this graph is against dBV at the device, peak as a sine).")
        assert r1 not in pg["legend"] and not overlay_lines(pg, r1)
        texts = {}
        save = matplotlib.figure.Figure.savefig

        def spy(fig, *a, **kw):
            texts["all"] = [t.get_text() for t in fig.texts]
            texts["legend"] = [t.get_text() for t in fig.axes[0].get_legend().get_texts()] if fig.axes[0].get_legend() else []
            return save(fig, *a, **kw)
        monkeypatch.setattr(matplotlib.figure.Figure, "savefig", spy)
        out = c.export_png(r2, None, None, overlays=[r1], stamp=True)
        assert out["overlays"] == {"drawn": [], "leftOut": [{"id": r1, "why": "drawn against Hz where this graph is against dBV at the device, peak as a sine"}]}
        stamp = next(t for t in texts["all"] if r2 in t)
        assert f"+ {r1}" not in stamp and f"not laid on: {r1}, drawn against Hz" in stamp and r1 not in texts["legend"]
        c.patch_settings({"imd": {"mode": "Single"}})
        r3 = run(c, "imd")                             # another spectrum: r1 is drawn on it and named, the sweep left out
        out = c.export_png(r3, None, None, overlays=[r1, r2], stamp=True)
        assert out["overlays"] == {"drawn": [r1], "leftOut": [{"id": r2, "why": "drawn against dBV at the device, peak as a sine where this graph is against Hz"}]}
        stamp = next(t for t in texts["all"] if r3 in t)
        assert f"{r3} + {r1} · Overlay tests" in stamp and f"+ {r2}" not in stamp and f"not laid on: {r2}," in stamp
        assert r1 in texts["legend"] and r2 not in texts["legend"]
    finally:
        c.shutdown()


def test_the_png_s_note_of_runs_left_out_wraps_clear_of_the_mark(tmp, monkeypatch):
    """Four Maximum output searches asked under its sweep across frequency: the note of what was left out ran off the
    picture's left edge and over the mark as one line of 335 characters. Each reason is said once for the runs it
    holds, and the bottom lines all lie within the picture, under the plot and the mark inside it."""
    c = make(tmp, amp(), {"dut": "device", "device": "An amplifier", "load": 8.0, "rated": 6.0, "loadWatts": 50.0},
             {"maxout": {"fft": 8192, "pts": "1"}})
    try:
        srch = [run(c, "maxout") for _ in range(4)]
        c.patch_settings({"maxout": {"mode": "Across frequency", "start": 100.0, "stop": 5000.0}})
        main = run(c, "maxout")
        got = {}
        save = matplotlib.figure.Figure.savefig

        def spy(fig, *a, **kw):
            r = fig.canvas.get_renderer()
            got["texts"] = [(t.get_text(), fig.transFigure.inverted().transform(t.get_window_extent(r))) for t in fig.texts]
            mark = [a for a in fig.axes if not a.axison]
            got["mark"] = min(fig.transFigure.inverted().transform(tx.get_window_extent(r))[0][1] for a in mark for tx in a.texts)
            return save(fig, *a, **kw)
        monkeypatch.setattr(matplotlib.figure.Figure, "savefig", spy)
        for width in (1200, 600, 300):
            out = c.export_png(main, None, None, overlays=srch, stamp=True, width=width, height=520)
            assert [o["id"] for o in out["overlays"]["leftOut"]] == srch
            txt, bb = next((t, b) for t, b in got["texts"] if main in t)
            assert bb[0][0] >= 0.0 and bb[1][0] <= 1.0 and bb[1][1] < got["mark"], (width, bb, got["mark"])
            flat = " ".join(txt.split())
            if width >= 600:
                assert f"not laid on: {srch[0]}, {srch[1]}, {srch[2]} and {srch[3]}, drawn against " in flat
                assert flat.count("drawn against") == 1
    finally:
        c.shutdown()
