"""A graph's title takes the theme's text colour: on the dark theme it was left black, on a near-black background."""
import matplotlib

matplotlib.use("Agg")
import matplotlib.colors as mc  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import pytest  # noqa: E402

from app import plots, settings as ST  # noqa: E402


@pytest.mark.parametrize("theme", ["light", "dark", "bw"])
def test_title_in_the_themes_text_colour(theme):
    fig, ax = plt.subplots()
    plots.draw(ax, "imd", {"mode": "Single", "std": "Multitone", "channels": {}}, ST.defaults(), view="mtdist", theme=theme)
    assert mc.to_hex(ax._left_title.get_color()).lower() == plots.THEMES[theme]["text"].lower()          # titles sit on the left
    assert ax.get_title(loc="left").startswith("Multitone distortion against frequency")
    plt.close(fig)


def test_server_graphs_scale_to_the_data_and_run_to_the_sweeps_end():
    """A50: fixed axes cut data off: +/-2.5 x the limit on gain, +10 dBV on the spectrum, 24 kHz at 96 kHz."""
    import numpy as np
    f = list(np.geomspace(10.0, 40000.0, 60))
    gain = [-4.4 * (x / 40000.0) ** 2 for x in f]
    g = {"L": {"f": f, "gain": gain, "phase": [0.0] * 60, "gd": [0.0] * 60, "pd": [0.0] * 60}, "R": None}
    res = {"meas": "fr", "fs": 96000, "method": "Chirp", "channels": {}, "graph": g, "loop": None}
    s = ST.defaults()
    s["limits"]["on"] = True
    fig, ax = plt.subplots()
    plots.draw(ax, "fr", res, s, view="gain")
    lo, hi = ax.get_ylim()
    assert lo < -4.4 and hi >= s["limits"]["fr"] and ax.get_xlim()[1] >= 39000      # the curve and the limit lines both in view, to 40 kHz
    plt.close(fig)
    sp = {"cols": 4, "fmin": 20.0, "fmax": 24000.0, "Lmx": [260, -900, -1000, -1100], "Lmn": [250, -950, -1050, -1150], "Rmx": [260, -900, -1000, -1100], "Rmn": [250, -950, -1050, -1150]}
    res2 = {"meas": "thd", "fs": 48000, "channels": {"L": {"harmonics": []}, "R": {"harmonics": []}}, "graph": {"spectrum": sp}}
    fig, ax = plt.subplots()
    plots.draw(ax, "thd", res2, s, view="spectrum")
    assert ax.get_ylim()[1] >= 30                                                   # a +26 dBV fundamental stays on the graph
    plt.close(fig)
