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
