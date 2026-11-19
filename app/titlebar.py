"""The window's title bar merged with the app's own toolbar: the close, minimise and zoom buttons sit at the left end of
the top bar, as in a Mac app with a unified toolbar, and the title's own strip is gone.

Done on the window pywebview made, once its page has loaded (PyObjC): the content is let run the window's full height,
the title bar is made transparent and its text hidden, and the three buttons are moved down to the middle of the app's
bar (the strip that holds them is made as tall as the bar, and they are centred in it; AppKit puts them back whenever
it lays the window out, so they are moved again after every resize). The page is told (the class tb on its root element) so its bar leaves
room for the buttons, and told again whenever it loads anew (WebKit reloads the page by itself if its content process
ends), as long as the bar stays merged. The bar's empty stretches then have to do what a title bar does, and the page asks for it (main.js): a press
there moves the window (tb_drag: AppKit's own window drag, begun from the press), a double click zooms it or whatever
System Settings says a title bar's double click does (tb_zoom). In full screen the buttons are away, and the page is
told to take the room back.

It checks its own work: after the change it asks the window which view a click in the bar would land on. If that is
not the web view, the page's buttons up there couldn't be pressed, and everything is put back as it was: the standard
title bar.

What it took (macOS 27, pywebview 6.2, November 2026), for whoever meets it again:
  - pywebview paints the title bar's container in the window's background colour (cocoa.py: "so that it does not
    change with the window color"). Opaque, and made as tall as the bar here, it hid the page's bar: a grey strip with
    the three buttons on it and nothing else. merge() clears it. (It looked like the system's own material, and a
    whole evening went on the backdrop layer inside NSTitlebarView, which was never the cause.)
  - presses made up in code and sent to the window near its top are taken for the start of a window move; real
    presses are not. With a person at the mouse the bar's buttons and chips answer, a drag on an empty stretch moves
    the window, a double click does what System Settings says, the three buttons light up and work, and they stay
    put through resizes and full screen. Don't judge this with synthetic events.
  - the app can take a picture of its own window, title bar and all, without the screen-recording permission
    (Quartz.CGWindowListCreateImage with its own window number); screencapture can't.

--standard-title-bar keeps the window as pywebview made it.
"""
from __future__ import annotations

from typing import List

BAR_ROOM_PX = 96                 # what the page's bar leaves at its left for the three buttons
BAR_HEIGHT_PT = 53.0             # the page's bar, one row of it: the buttons are centred in this
BUTTONS_LEFT_PT = 19.0           # the first button's left edge, and
BUTTONS_STEP_PT = 23.0           # from one button to the next (as a unified toolbar has them)
_keep: list = []                 # the notification observers, kept alive
PAGE_JS = f"document.documentElement.style.setProperty('--tb-room', '{BAR_ROOM_PX}px'); document.documentElement.classList.add('tb')"


def _block(*calls):
    """A block for a notification's observer that makes these calls and returns nothing. It has to: AppKit declares the
    block void, PyObjC raises on anything but None coming back from it, and an exception raised inside a notification's
    observer ends the app (a lambda returning the tuple of two calls did, on entering full screen). A call that raises
    is passed over for the same reason: the window stays."""
    def block(note):
        for call in calls:
            try:
                call()
            except Exception:
                pass
    return block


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
    strip = _strip(win)
    if strip is not None and strip.respondsToSelector_("setBackgroundColor:"):
        # pywebview paints the title bar's container in the window's background colour (cocoa.py: "so that it does
        # not change with the window color"). Opaque, and now as tall as the bar, it hid the page's bar: clear it.
        strip.setBackgroundColor_(AppKit.NSColor.clearColor())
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
        if strip is not None and strip.respondsToSelector_("setBackgroundColor:"):
            strip.setBackgroundColor_(AppKit.NSColor.windowBackgroundColor())      # as pywebview had it
        win.setTitleVisibility_(before[2])
        win.setTitlebarAppearsTransparent_(before[1])
        win.setStyleMask_(before[0])
        win.setFrame_display_(before[3], True)
        return [f"standard (a click in the bar would land on {type(hit).__name__ if hit is not None else 'nothing'}, not the page: put back)"]
    return ["merged with the app's bar", "a click there lands on the page"]


def _strip(win):
    """The title bar's container: the view that holds the three buttons' own view."""
    import AppKit
    first = win.standardWindowButton_(AppKit.NSWindowCloseButton)
    if first is None or first.superview() is None:
        return None
    return first.superview().superview()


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
    strip = _strip(win)                                  # the title bar's container: made as tall as the bar
    if strip is None:
        return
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
    done = {"once": False, "merged": False}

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

    def tell():
        """The page told that the bar is merged (and whether the window is in full screen). On the main thread."""
        _, win = _window()
        full = bool(win is not None and (win.styleMask() & AppKit.NSWindowStyleMaskFullScreen))
        say(PAGE_JS + ("; document.documentElement.classList.add('tb-full')" if full else ""))

    def apply():
        try:
            said = merge()
        except Exception as e:                           # anything at all: the window stays as pywebview made it
            said = [f"standard (left as it was: {e})"]
        report("Title bar: " + ", ".join(said))
        if not said[0].startswith("merged"):
            return
        done["merged"] = True
        tell()
        _, win = _window()
        if win is None:
            return
        centre = AppKit.NSNotificationCenter.defaultCenter()
        for name, js in ((AppKit.NSWindowDidEnterFullScreenNotification, "document.documentElement.classList.add('tb-full')"),
                         (AppKit.NSWindowDidExitFullScreenNotification, "document.documentElement.classList.remove('tb-full')")):
            _keep.append(centre.addObserverForName_object_queue_usingBlock_(name, win, None, _block(lambda js=js: say(js), place_buttons)))
        for name in (AppKit.NSWindowDidResizeNotification, AppKit.NSWindowDidBecomeKeyNotification, AppKit.NSWindowDidResignKeyNotification,
                     AppKit.NSWindowDidDeminiaturizeNotification, AppKit.NSWindowDidChangeScreenNotification):
            _keep.append(centre.addObserverForName_object_queue_usingBlock_(name, win, None, _block(place_buttons)))

    def loaded():
        if not done["once"]:
            done["once"] = True
            AppHelper.callAfter(apply)
        elif done["merged"]:                             # the page loaded again (reloaded by WebKit): it has to be told again
            AppHelper.callAfter(tell)
    window.expose(tb_drag, tb_zoom)
    window.events.loaded += loaded
