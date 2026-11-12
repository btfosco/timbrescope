"""The app's name and mark: on exported graphs, and its own folder brought across from the first name's."""
import pytest

import app
from app import plots


def test_the_mark_on_an_exported_graph_is_the_logo_and_the_name_in_two_weights():
    pytest.importorskip("matplotlib")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig = plt.figure(figsize=(8, 3.5), dpi=150)
    try:
        main = fig.add_subplot(111)
        plots.brand(fig, "light", x=0.01, y=0.01)
        mark = [a for a in fig.axes if a is not main][0]
        words = [(t.get_text(), t.get_fontweight()) for t in mark.texts]
        assert [w for w, _ in words] == ["Timbre", "scope"] and words[0][1] == "bold" and words[1][1] in ("normal", "regular", 400)
        assert mark.texts[0].get_position()[0] < mark.texts[1].get_position()[0]            # one word: scope follows Timbre
        box = mark.get_position()
        assert box.x0 == pytest.approx(0.01) and box.height < 0.08 and box.width < 0.2          # small, in the margin
        assert len(mark.patches) == 1 and len(mark.lines) == 1 and not mark.axison               # the square and its trace
        plots.brand(fig, "bw", x=0.99, y=0.9, anchor="right")
        right = fig.axes[-1]
        assert right.get_position().x1 == pytest.approx(0.99) and right.patches[0].get_facecolor()[:3] == (0.0, 0.0, 0.0)
    finally:
        plt.close(fig)


def test_what_was_kept_under_the_first_name_is_brought_across_once(tmp_path, monkeypatch):
    old, new = tmp_path / "old", tmp_path / "new"
    monkeypatch.setattr(app, "LEGACY_CONFIG_DIR", old)
    monkeypatch.setattr(app, "CONFIG_DIR", new)
    assert app.adopt_legacy_config() == []                             # nothing to bring: nothing made
    assert not new.exists()
    old.mkdir()
    (old / "recent.json").write_text("[]")
    (old / "app.log").write_text("x" * 9000)
    (old / "webview").mkdir()
    (old / "webview" / "state").write_text("1")
    new.mkdir()                                                        # the launcher made the folder for its log first
    (new / "app.log").write_text("two fresh lines\n")
    assert app.adopt_legacy_config() == ["app.log", "recent.json", "webview"]
    assert (new / "recent.json").read_text() == "[]" and (new / "webview" / "state").exists() and len((new / "app.log").read_text()) == 9000
    assert not old.exists() and app.adopt_legacy_config() == []
    assert app.APP_NAME == "Timbrescope"


def test_every_view_added_since_has_a_picture_to_export():
    """The hum, the transfer curve, recovery, the response into a loudspeaker, the balance and readings by hand: a
    picture saved from one of those views is that view, not the page's first."""
    import numpy as np
    from app import engine as E
    from app import settings as ST
    from app import zout as Z
    from qa403 import QA403
    from qa403.dut import OutputStage
    from qa403.fake import FakeAnalyzer

    def bench(**kw):
        qa = QA403(FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **kw), relock_s=0)
        qa.connect()
        qa.arm(0.0, output="balanced")
        return qa
    png = lambda m, r, s, view: plots.render_png(m, r, s, view=view, width=900, height=420)       # noqa: E731
    s = ST.defaults()
    s["noise"].update(fft=16384, avg=2, range=0)
    r = E.ANALYSE["noise"](E.ACQUIRE["noise"](E.Ctx(bench(hum=[(60.0, 1e-4)]), s)), s)
    assert plots.VIEW_MAP["noise"]["Hum"] == "hum" and png("noise", r, s, "hum")[:4] == b"\x89PNG"
    s["thd"].update(fft=16384, range=6, level=0.0, xtalk="Off")
    r = E.ANALYSE["thd"](E.ACQUIRE["thd"](E.Ctx(bench(), s)), s)
    assert png("thd", r, s, "transfer")[:4] == b"\x89PNG"
    s["gen"].update(signal="Burst", freq=1000.0, level=-10.0, on=20.0, period=200.0, down=20, duration=1.0, fft=65536, range=6)
    r = E.ANALYSE["gen"](E.ACQUIRE["gen"](E.Ctx(bench(), s)), s)
    assert r["recovery"] and png("gen", r, s, "recovery")[:4] == b"\x89PNG" and png("gen", r, s, "transfer")[:4] == b"\x89PNG"
    s["trend"].update(duration=2.0, fft=8192)
    r = E.ANALYSE["trend"](E.ACQUIRE["trend"](E.Ctx(bench(), s)), s)
    assert png("trend", r, s, "balance")[:4] == b"\x89PNG"
    hand = dict(r, hand={"what": "Valve", "labels": [f"V{i}" for i in range(r["points"])], "numeric": False, "rows": []})
    assert png("trend", hand, s, "level")[:4] == b"\x89PNG" and png("trend", hand, s, "balance")[:4] == b"\x89PNG"
    stage = OutputStage(r_ohm=2.0, l_h=20e-6, load_ohm=8.0)
    qa = bench(dut_gain_db=20.0, dut_out=stage)
    s["session"].update(dut="device", device="Amp", load=8.0)
    s["zout"].update(load2=4.0, pts="1", fft=16384, level=-20.0, spk="Simulated 8 Ω")
    raw = Z.acquire(E.Ctx(qa, s, pause=lambda text, info: setattr(stage, "load_ohm", 4.0)))
    r = E.ANALYSE["zout"](raw, s)
    assert png("zout", r, s, "spk")[:4] == b"\x89PNG"
    assert plots.render_png("zout", dict(r, speaker=None), s, view="spk")[:4] == b"\x89PNG"      # no loudspeaker chosen: the picture says so
    assert png("gen", dict(r, recovery=None, graph={}), s, "recovery")[:4] == b"\x89PNG"
    for m, label in (("thd", "Transfer"), ("gen", "Recovery"), ("noise", "Hum"), ("trend", "Balance"), ("zout", "Into a loudspeaker")):
        assert label in ST.SCHEMA[m]["view" if m in ("thd", "gen", "noise") else "show"].choices and plots.VIEW_MAP[m][label] in plots.VIEWS[m]
