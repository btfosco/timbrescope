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


def test_the_page_is_told_again_whenever_it_loads_anew_while_the_bar_is_merged(monkeypatch):
    """WebKit reloads the page by itself when its content process ends: the new page has to hear about the bar again,
    or the three buttons sit over the logo and the bar no longer moves the window."""
    import threading
    import time

    from PyObjCTools import AppHelper
    monkeypatch.setattr(AppHelper, "callAfter", lambda fn, *a, **k: fn(*a, **k))      # (no run loop here: at once)
    monkeypatch.setattr(TB, "_window", lambda: (None, None))

    class Hook(list):
        def __iadd__(self, fn):
            self.append(fn)
            return self

    def window():
        w = type("W", (), {})()
        w.events = type("E", (), {})()
        w.events.loaded = Hook()
        w.said = []
        w.expose = lambda *fns: None
        w.evaluate_js = lambda js: w.said.append(js)
        return w

    def loads(w, n):
        for _ in range(n):
            for fn in list(w.events.loaded):
                fn()
        t0 = time.monotonic()
        while time.monotonic() - t0 < 2 and any(t.name == "qa403-titlebar" for t in threading.enumerate()):
            time.sleep(0.01)

    monkeypatch.setattr(TB, "merge", lambda: ["merged with the app's bar", "a click there lands on the page"])
    w = window()
    TB.install(w, report=lambda text: None)
    loads(w, 3)                                                      # the first load, then two reloads
    assert len(w.said) == 3 and all("classList.add('tb')" in js and "--tb-room" in js for js in w.said)
    monkeypatch.setattr(TB, "merge", lambda: ["standard (put back)"])
    w = window()
    TB.install(w, report=lambda text: None)
    loads(w, 3)
    assert w.said == []                                              # a standard bar: the page is never told


def test_an_observer_s_block_returns_nothing_whatever_its_calls_return_or_raise():
    """Entering full screen ended the app: the observer was a lambda returning a tuple, which PyObjC refuses from a
    block AppKit declares void, and the exception was raised inside the notification. Posted for real here."""
    import Foundation
    centre, said = Foundation.NSNotificationCenter.defaultCenter(), []

    def boom():
        raise RuntimeError("a call that fails")
    block = TB._block(lambda: said.append("page") or "told", boom, lambda: said.append("buttons") or 7)
    assert block(None) is None and said == ["page", "buttons"]
    seen = centre.addObserverForName_object_queue_usingBlock_("TimbrescopeTestEnteredFullScreen", None, None, block)
    try:
        centre.postNotificationName_object_("TimbrescopeTestEnteredFullScreen", None)
    finally:
        centre.removeObserver_(seen)
    assert said == ["page", "buttons"] * 2
    src = (ROOT / "app" / "titlebar.py").read_text()
    assert src.count("usingBlock_(name, win, None, _block(") == src.count("usingBlock_(") == 2   # every observer goes through it
