"""The window's title bar merged with the app's own toolbar: the close, minimise and zoom buttons sit at the left end of
the top bar, as in a Mac app with a unified toolbar, and the title's own strip is gone.

Done on the window pywebview made, once its page has loaded (PyObjC): the content is let run the window's full height,
the title bar is made transparent and its text hidden, and the three buttons are moved down to the middle of the app's
bar (the strip that holds them is made as tall as the bar, and they are centred in it; AppKit puts them back whenever
it lays the window out, so they are moved again after every resize). A real toolbar would centre them by itself, but
it draws its own material over the page's bar. The page is told (the class tb on its root element) so its bar leaves
room for the buttons. The bar's empty stretches then have to do what a title bar does, and the page asks for it (main.js): a press
there moves the window (tb_drag: AppKit's own window drag, begun from the press), a double click zooms it or whatever
System Settings says a title bar's double click does (tb_zoom). In full screen the buttons are away, and the page is
told to take the room back.

It checks its own work: after the change it asks the window which view a click in the bar would land on. If that is
not the web view, the page's buttons up there couldn't be pressed, and everything is put back as it was: the standard
title bar.

UNFINISHED, and off unless --merged-title-bar is given. As seen on macOS 27 on 12 November 2026:
  - the title bar's strip still drew its own material over the page's bar (the bar's contents could not be seen under
    it), with a unified toolbar and without one; the layer suspected is the backdrop inside NSTitlebarView;
  - presses made up inside the app and sent to the window at 30 points or less from its top were taken as the start
    of a window move, not given to the page, even with mouseDownCanMoveWindow and
    _opaqueRectForWindowMoveWhenInTitlebar answered for the web view; the view-under-a-click check above passes all
    the same, so it doesn't prove what it was meant to;
  - real presses, a drag and a double click were never tried: the screen had locked.
"""
from __future__ import annotations

from typing import List

BAR_ROOM_PX = 84                 # what the page's bar leaves at its left for the three buttons
BAR_HEIGHT_PT = 53.0             # the page's bar, one row of it: the buttons are centred in this
BUTTONS_LEFT_PT = 19.0           # the first button's left edge, and
BUTTONS_STEP_PT = 23.0           # from one button to the next (as a unified toolbar has them)
_keep: list = []                 # the notification observers, kept alive


def _window():
    from webview.platforms.cocoa import BrowserView
    views = list(BrowserView.instances.values())
    return (views[0], views[0].window) if views else (None, None)


def merge() -> List[str]:
    """On the main thread, the window showing. Returns what was done, for the log; the first word is merged or standard."""
    import AppKit
    bv, win = _window()
    if win is None:
        return ["standard (no window to dress)"]
    before = (win.styleMask(), win.titlebarAppearsTransparent(), win.titleVisibility(), win.frame())
    full = getattr(AppKit, "NSWindowStyleMaskFullSizeContentView", 1 << 15)
    win.setStyleMask_(win.styleMask() | full)
    win.setTitlebarAppearsTransparent_(True)
    win.setTitleVisibility_(getattr(AppKit, "NSWindowTitleHidden", 1))
    win.setFrame_display_(before[3], True)               # the window where and as large as it was
    place_buttons()
    _presses_belong_to_the_page(type(bv.webview))
    # Where would a click in the page's bar land? Half way along, 20 points down from the top.
    frame_view = win.contentView().superview()
    size = frame_view.frame().size
    hit = frame_view.hitTest_(AppKit.NSMakePoint(size.width / 2, size.height - 20))
    v, lands_on_page = hit, False
    while v is not None:
        if v is bv.webview:
            lands_on_page = True
            break
        v = v.superview()
    if not lands_on_page:
        win.setTitleVisibility_(before[2])
        win.setTitlebarAppearsTransparent_(before[1])
        win.setStyleMask_(before[0])
        win.setFrame_display_(before[3], True)
        return [f"standard (a click in the bar would land on {type(hit).__name__ if hit is not None else 'nothing'}, not the page: put back)"]
    return ["merged with the app's bar", "a click there lands on the page"]


def _presses_belong_to_the_page(cls) -> None:
    """A press on the web view is the page's, never the start of a window move. (A view that isn't opaque lets a press
    in the title bar's strip move the window, and pywebview's web view isn't: the page's buttons up there would be dead.)"""
    import objc
    if getattr(cls, "_timbrescope_presses", False):
        return

    def mouseDownCanMoveWindow(self):
        return False
    def _opaqueRectForWindowMoveWhenInTitlebar(self):    # (AppKit asks this of the views under a title bar: where a press is theirs)
        return self.bounds()
    objc.classAddMethods(cls, [objc.selector(mouseDownCanMoveWindow, selector=b"mouseDownCanMoveWindow", signature=b"Z@:"),
                               objc.selector(_opaqueRectForWindowMoveWhenInTitlebar, selector=b"_opaqueRectForWindowMoveWhenInTitlebar",
                                             signature=b"{CGRect={CGPoint=dd}{CGSize=dd}}@:")])
    cls._timbrescope_presses = True


def place_buttons() -> None:
    """The three buttons in the middle of the app's bar. On the main thread; again after every layout of the window."""
    import AppKit
    _, win = _window()
    if win is None or (win.styleMask() & AppKit.NSWindowStyleMaskFullScreen):
        return                                           # in full screen they are away, in a strip of the system's own
    first = win.standardWindowButton_(AppKit.NSWindowCloseButton)
    if first is None or first.superview() is None or first.superview().superview() is None:
        return
    strip = first.superview().superview()                # the title bar's container: made as tall as the bar
    f = strip.frame()
    f.size.height = BAR_HEIGHT_PT
    f.origin.y = win.frame().size.height - BAR_HEIGHT_PT
    strip.setFrame_(f)
    for i, kind in enumerate((AppKit.NSWindowCloseButton, AppKit.NSWindowMiniaturizeButton, AppKit.NSWindowZoomButton)):
        b = win.standardWindowButton_(kind)
        if b is not None:
            b.setFrameOrigin_(AppKit.NSMakePoint(BUTTONS_LEFT_PT + i * BUTTONS_STEP_PT, (BAR_HEIGHT_PT - b.frame().size.height) / 2.0))


def drag() -> None:
    """Move the window with the mouse, from the press the page has just reported. On the main thread."""
    import AppKit
    _, win = _window()
    ev = AppKit.NSApp.currentEvent()
    if win is None or ev is None or not (AppKit.NSEvent.pressedMouseButtons() & 1):
        return                                           # the button is up again: a click, not a drag
    if ev.type() in (AppKit.NSEventTypeLeftMouseDown, AppKit.NSEventTypeLeftMouseDragged) and ev.window() is win:
        win.performWindowDragWithEvent_(ev)


def zoom() -> None:
    """What a double click on a title bar does, as System Settings has it. On the main thread."""
    import AppKit
    _, win = _window()
    if win is None:
        return
    what = AppKit.NSUserDefaults.standardUserDefaults().stringForKey_("AppleActionOnDoubleClick")
    if what == "Minimize":
        win.performMiniaturize_(None)
    elif what != "None":
        win.performZoom_(None)


def install(window, report=print) -> None:
    """Merge the title bar once the page has loaded, tell the page, and answer what its bar then asks for."""
    import threading

    import AppKit
    from PyObjCTools import AppHelper
    done = {"once": False}

    def say(js: str) -> None:                            # (evaluate_js waits on the main thread: never called from it)
        def go():
            try:
                window.evaluate_js(js)
            except Exception:
                pass
        threading.Thread(target=go, name="qa403-titlebar", daemon=True).start()

    def tb_drag():
        AppHelper.callAfter(drag)

    def tb_zoom():
        AppHelper.callAfter(zoom)

    def apply():
        try:
            said = merge()
        except Exception as e:                           # anything at all: the window stays as pywebview made it
            said = [f"standard (left as it was: {e})"]
        report("Title bar: " + ", ".join(said))
        if not said[0].startswith("merged"):
            return
        say(f"document.documentElement.style.setProperty('--tb-room', '{BAR_ROOM_PX}px'); document.documentElement.classList.add('tb')")
        _, win = _window()
        centre = AppKit.NSNotificationCenter.defaultCenter()
        for name, js in ((AppKit.NSWindowDidEnterFullScreenNotification, "document.documentElement.classList.add('tb-full')"),
                         (AppKit.NSWindowDidExitFullScreenNotification, "document.documentElement.classList.remove('tb-full')")):
            _keep.append(centre.addObserverForName_object_queue_usingBlock_(name, win, None, lambda note, js=js: (say(js), place_buttons())))
        for name in (AppKit.NSWindowDidResizeNotification, AppKit.NSWindowDidBecomeKeyNotification, AppKit.NSWindowDidResignKeyNotification,
                     AppKit.NSWindowDidDeminiaturizeNotification, AppKit.NSWindowDidChangeScreenNotification):
            _keep.append(centre.addObserverForName_object_queue_usingBlock_(name, win, None, lambda note: place_buttons()))

    def loaded():
        if not done["once"]:
            done["once"] = True
            AppHelper.callAfter(apply)
    window.expose(tb_drag, tb_zoom)
    window.events.loaded += loaded
