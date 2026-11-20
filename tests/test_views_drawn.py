"""Every view and presentation the window offers is drawn by the server (Save as PNG, the report), or the server says
it can't: it never draws another graph in its place without a word. Demo only."""
import matplotlib.figure
import numpy as np
import pytest

pytest.importorskip("matplotlib")

from app import plots                                                # noqa: E402
from app import report as RP                                         # noqa: E402
from app import settings as ST                                       # noqa: E402
from app.controller import ApiError, Controller                      # noqa: E402
from app.store import Store                                          # noqa: E402
from qa403.fake import FakeAnalyzer                                  # noqa: E402

BY = "the view tests"


def test_every_view_label_a_setting_offers_has_a_plot_of_its_own():
    for m in plots.VIEW_MAP:
        for key in ("view", "show"):
            f = ST.SCHEMA[m].get(key)
            if f is None or not getattr(f, "choices", None):
                continue
            missing = [v for v in f.choices if v not in plots.VIEW_MAP[m]]
            assert not missing, (m, key, missing)


def test_a_label_with_no_plot_is_refused_not_drawn_as_the_first_view():
    with pytest.raises(ValueError, match="Nonsense"):
        plots.default_view("tvl", {"tvl": {"show": "Nonsense"}})
    assert plots.default_view("tvl", {"tvl": {}}) == "thdn"          # no label: the first view, as before


@pytest.fixture(scope="module")
def tvl(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("views")
    amp = lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_clip_v=12.0, dut_knee=0.9)  # noqa: E731
    c = Controller(Store(tmp / "data", config_dir=tmp / "cfg"), demo=True, fake_realtime=False, fake_factory=amp)
    c.new_project("View tests", {"dut": "device", "device": "An amplifier", "load": 8.0, "rated": 6.0})
    c.patch_settings({"analyzer": {"settle": 0.1}, "tvl": {"fft": 8192, "step": 5.0, "from": -40.0, "to": -10.0}})
    c.connect()
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by=BY)
    j = c.wait_job(c.run("tvl")["id"], 240)
    for _ in range(20):
        if j["state"] != "waiting":
            break
        c.continue_job(j["id"], by=BY)
        j = c.wait_job(j["id"], 240)
    assert j["state"] == "done", j
    yield c, j["runIds"][-1]
    c.shutdown()


def _png(monkeypatch, c, rid, view):
    got = {}
    save = matplotlib.figure.Figure.savefig

    def spy(fig, *a, **kw):
        ax = fig.axes[0]
        got.update(title=ax.get_title(loc="left"), ylabel=ax.get_ylabel(), lines=[(ln.get_linestyle(), list(ln.get_ydata())) for ln in ax.get_lines()])
        return save(fig, *a, **kw)
    monkeypatch.setattr(matplotlib.figure.Figure, "savefig", spy)
    out = c.export_png(rid, None, view)
    return out, got


def _same(a, b):
    return len(a) == len(b) and all((np.isnan(x) and y is None) or (y is not None and abs(x - y) < 1e-9) for x, y in zip(a, b))


def test_linearity_and_noise_are_saved_as_png_as_the_window_draws_them(tvl, monkeypatch):
    c, rid = tvl
    steps = c.run_results(rid)["results"]["steps"]
    out, got = _png(monkeypatch, c, rid, "Linearity")
    assert "departure from a straight line" in got["title"] and "_linearity_" in out["path"]
    dev = [st["L"].get("linDev") for st in steps]
    assert any(_same(y, dev) for _, y in got["lines"])
    out, got = _png(monkeypatch, c, rid, "Noise")
    assert "noise with the tone playing" in got["title"] and got["ylabel"] == "dBV"
    noise = [None if st["L"].get("noise") is None else st["L"]["fundamental"] + st["L"]["noise"] for st in steps]
    assert any(_same(y, noise) for _, y in got["lines"])


def test_a_png_of_a_view_with_no_plot_is_refused(tvl):
    c, rid = tvl
    with pytest.raises(ApiError) as e:
        c.export_png(rid, None, "Nonsense")
    assert e.value.status == 400 and e.value.code == "bad_view"
    assert "Linearity" in e.value.message


def test_a_report_asked_for_the_linearity_view_draws_it(tvl):
    c, rid = tvl
    res = RP.make_report(c, "pdf", [rid], views={"tvl": ["Linearity"]})
    assert res["views"][rid] == ["linearity"]


def test_distortion_in_dbv_is_drawn_as_levels(tvl, monkeypatch):
    c, rid = tvl
    c.patch_settings({"tvl": {"dist": "dBV", "show": "THD+N"}})
    try:
        _, got = _png(monkeypatch, c, rid, "THD+N")
    finally:
        c.patch_settings({"tvl": {"dist": "dB"}})
    steps = c.run_results(rid)["results"]["steps"]
    assert got["ylabel"] == "dBV" and "as levels" in got["title"]
    assert any(_same(y, [st["L"]["fundamental"] + st["L"]["thdn"] for st in steps]) for _, y in got["lines"])


def test_the_output_level_is_the_tone_alone_with_slope_one_through_each_channel_s_gain(tvl, monkeypatch):
    c, rid = tvl
    r = c.run_results(rid)["results"]
    _, got = _png(monkeypatch, c, rid, "Output level")
    assert any(_same(y, [st["L"]["fundamental"] for st in r["steps"]]) for _, y in got["lines"])
    xs = [st["dbv"] for st in r["steps"]]
    for ch in "LR":
        g = r["channels"][ch]["gainRef"]
        assert any(s == "--" and _same(y, [min(xs) + g, max(xs) + g]) for s, y in got["lines"]), ch
