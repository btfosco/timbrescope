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
