"""The window's three buttons in the app's own bar (app/titlebar.py). What AppKit does can only be seen in a window
with someone at the mouse (the module's note says what was seen); here, the parts that must agree with each other."""
from pathlib import Path

from app import __main__ as M
from app import titlebar as TB

ROOT = Path(__file__).resolve().parents[1]


def test_the_merged_bar_is_what_the_window_gets_unless_asked_otherwise():
    assert M._args([]).standard_title_bar is False and M._args(["--standard-title-bar"]).standard_title_bar is True


def test_the_page_leaves_room_for_the_buttons_and_its_bar_does_what_a_title_bar_does():
    last_button_ends = TB.BUTTONS_LEFT_PT + 2 * TB.BUTTONS_STEP_PT + 14
    assert TB.BAR_ROOM_PX >= last_button_ends + 12                    # clear of the zoom button, with air before the logo
    css = (ROOT / "app" / "ui" / "app.css").read_text()
    assert ":root.tb:not(.tb-full) .bar { padding-left: var(--tb-room" in css
    js = (ROOT / "app" / "ui" / "js" / "main.js").read_text()
    assert "api.tb_zoom()" in js and "api.tb_drag()" in js and "classList.contains('tb')" in js
    src = (ROOT / "app" / "titlebar.py").read_text()
    assert "window.expose(tb_drag, tb_zoom)" in src and "classList.add('tb')" in src and "'tb-full'" in src
    assert "setBackgroundColor_(AppKit.NSColor.clearColor())" in src   # pywebview's opaque title-bar colour, cleared: it hid the bar
