"""A spectrogram's look: its colour map, the span of levels its colours cover, its orientation and its colour bar, the
same in the report and the window. The window's rule (graph.js SG_COLOURS, sgRgb, sgSpan) and the report's (plots.SG_COLOURS,
sg_rgb, sg_span) are each held once; the cases below are fed to both."""
import base64
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("matplotlib")
from app import engine  # noqa: E402,F401  (loads the measurements before the plots, as the app does)
from app import plots  # noqa: E402
from app import settings as ST  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

# (fraction of the span, colour map): the bottom, the top, below and above the span, between two stops
T_CASES = [(t, name) for name in ST.SG_COLOURS for t in (0.0, 1.0, -0.5, 1.7, 0.5, 0.3125, 0.9, float("nan"))]
# (the loudest cell, the page's settings) -> the span
SPAN_CASES = [(-3.0, {"sgRange": 90, "sgTop": "Peak"}), (-3.0, {"sgRange": 150, "sgTop": "Peak"}), (12.4, {"sgRange": 200, "sgTop": "Peak"}),
              (-3.0, {"sgRange": 60, "sgTop": "Typed", "sgTopLevel": -20.0}), (-41.0, {"sgRange": 120, "sgTop": "Typed", "sgTopLevel": 5.5}),
              (-120.0, {"sgRange": 180, "sgTop": "Peak"})]


def test_the_colour_of_a_cell_at_the_bottom_the_top_and_beyond_the_span_is_an_end_colour_never_blank():
    for name, stops in plots.SG_COLOURS.items():
        assert plots.sg_rgb(0.0, name) == stops[0] and plots.sg_rgb(1.0, name) == stops[-1]
        assert plots.sg_rgb(-3.0, name) == stops[0] and plots.sg_rgb(9.0, name) == stops[-1]        # below and above
        assert plots.sg_rgb(float("nan"), name) == stops[0]
    assert set(plots.SG_COLOURS) == set(ST.SG_COLOURS)
    # today's violet to yellow kept as the other choice, the rainbow's ends violet and red
    assert plots.SG_COLOURS["Violet to yellow"][0] == (68, 1, 84) and plots.SG_COLOURS["Violet to yellow"][-1] == (253, 231, 37)
    lo, hi = plots.SG_COLOURS["Rainbow"][0], plots.SG_COLOURS["Rainbow"][-1]
    assert lo[2] > lo[0] > lo[1] and hi[0] > 200 and hi[1] < 60 and len(plots.SG_COLOURS["Rainbow"]) >= 7


def test_the_span_is_the_peak_rounded_up_or_the_level_typed_and_the_range_below_it():
    assert plots.sg_span(-3.0, {"sgRange": 90, "sgTop": "Peak"}) == (-90.0, 0.0)          # earlier versions' colours
    assert plots.sg_span(-3.0, {"sgRange": 150, "sgTop": "Peak"}) == (-150.0, 0.0)
    assert plots.sg_span(-3.0, {"sgRange": 60, "sgTop": "Typed", "sgTopLevel": -20.0}) == (-80.0, -20.0)
    assert plots.sg_span(-3.0, {}) == (-150.0, 0.0)                                       # the defaults
    assert ST.SCHEMA["thd"]["sgRange"].default == 150 and 90 in ST.SG_RANGES and max(ST.SG_RANGES) >= 150


def _sg(rows=40, cols=64, lo=-150, hi=-3):
    g = np.linspace(lo, hi, rows * cols).reshape(rows, cols)
    b = base64.b64encode(np.clip(np.round(g) + 200, 0, 255).astype(np.uint8).tobytes()).decode()
    return {"rows": rows, "cols": cols, "fmin": 10.0, "fmax": 24000.0, "dt": 0.01, "offset": 200, "frame": 2048, "frameMs": 42.667,
            "hopMs": 10.0, "blocks": 1, "merge": 1, "L": b, "R": b}


@pytest.mark.parametrize("m", ["thd", "noise", "fr", "gen"])
def test_the_report_s_spectrogram_follows_the_page_s_settings_and_carries_its_colour_bar(m):
    res = {"graph": {"spectrogram": _sg()}, "method": "Chirp", "channels": {}}
    s = ST.defaults()
    s[m].update(sgColours="Violet to yellow", sgRange=60, sgTop="Typed", sgTopLevel=-10.0, sgAxes="Frequency across")
    fig = plots.picture(m, res, s, view="spectrogram")
    try:
        ax = fig.axes[0]
        bars = [a for a in fig.axes if a.get_label() == "<colorbar>"]
        assert len(bars) == 1 and bars[0].get_ylabel() == "dBV"           # the colour bar, in the unit of the cells
        mesh = ax.collections[0]
        assert mesh.get_clim() == (-70.0, -10.0)
        assert tuple(round(v * 255) for v in mesh.cmap(1.0)[:3]) == plots.SG_COLOURS["Violet to yellow"][-1]
        assert ax.get_xscale() == "log" and ax.get_ylabel() == "seconds"              # frequency across
        s[m].update(sgColours="Rainbow", sgTop="Peak", sgRange=150, sgAxes="Time across")
        fig2 = plots.picture(m, res, s, view="spectrogram")
        ax2 = fig2.axes[0]
        assert ax2.collections[0].get_clim() == (-150.0, 0.0)
        assert tuple(round(v * 255) for v in ax2.collections[0].cmap(0.0)[:3]) == plots.SG_COLOURS["Rainbow"][0]
        assert ax2.get_yscale() == "log" and ax2.get_ylabel() == "Hz" and ax2.get_xlabel() == "seconds"   # time across
        assert "−150 dBV violet to 0 dBV red" in ax2.get_title(loc="left")             # the colours in words, for who can't see them
        import matplotlib.pyplot as plt
        plt.close(fig2)
    finally:
        import matplotlib.pyplot as plt
        plt.close(fig)


def test_a_stepped_response_s_spectrogram_view_says_it_needs_the_log_sweep():
    fig = plots.picture("fr", {"graph": {}, "method": "Stepped", "channels": {}}, ST.defaults(), view="spectrogram")
    try:
        assert any("log sweep" in t.get_text() for t in fig.axes[0].texts)
    finally:
        import matplotlib.pyplot as plt
        plt.close(fig)
