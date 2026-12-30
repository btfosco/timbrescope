"""The menu bar: every command of the window, under Measure, Go, View and Help, with its key.

The window is a web page, and its commands live there (QA.command in main.js; the same ones the keys call). A menu
item sends its command's name to the page. The menus are built through pywebview's own menu support; afterwards, on
the main thread, the items are given their key equivalents and the arrangement and appearance items are moved into
the View menu pywebview already makes (PyObjC; if any of that fails the menus simply stay as built, without keys).

The items follow the window: one that would do nothing just now is greyed out (Stop with nothing running, Undo with
nothing to take back, a project's page with none open), and the arrangement, the appearance and Traces Without Colour wear
a tick when they are the ones in force. The page says which (QA.usable in main.js); it is asked a little over once a
second and the items are set from its answer on the main thread.
"""
from __future__ import annotations

import json
import threading
from typing import List, Optional, Tuple

from dac.native import installed_app

from . import settings as ST

Item = Optional[tuple]                               # (title, command, key, with Shift[, with Option]); None: a separator

MEASURE: List[Item] = [("Run", "run", "r", False), ("Run Once", "once", "r", True), ("Stop", "stop", ".", False), None,
                       ("Check the Hookup", "check", "k", False), None,
                       ("Undo the Last Setting", "undo", "z", False, True), ("Redo the Setting", "redo", "z", True, True), None,
                       ("Older Run", "run-older", "[", False), ("Newer Run", "run-newer", "]", False)]
GO: List[Item] = ([("Projects", "page-projects", "", False), None, ("Project", "page-session", "0", False), ("Test sequences", "page-recipes", "", False),
                   ("Analyzer", "page-analyzer", "", False), ("Signal Path", "page-signal", "", False), None]
                  + [(ST.TITLES[m], "page-" + m, str(i + 1) if i < 9 else "", False) for i, m in enumerate(ST.MEASUREMENTS)])
VIEW: List[Item] = [("Settings on the Right", "layout-A", "", False), ("Settings on the Left", "layout-B", "", False),
                    ("Settings Above", "layout-C", "", False), ("Graph First", "layout-D", "", False),
                    ("Next Layout", "layout-next", "l", True), None,
                    ("Dark", "theme-dark", "", False), ("Light", "theme-light", "", False),
                    ("Switch Dark and Light", "theme-toggle", "d", True), ("Traces Without Colour", "mono-toggle", "", False), None,
                    ("Find in the List", "find", "f", False), ("Explain the Window", "explain", "", False)]
HELP: List[Item] = [("Guide", "guide", "/", False), None, ("A First Measurement", "topic-tutorial", "", False),
                    ("Words Used Here", "topic-glossary", "", False), ("Keys", "topic-keys", "", False),
                    ("Typing Values", "topic-typing", "", False), ("Arranging the Window", "topic-arrange", "", False),
                    ("Safety with Valve Gear", "topic-hb_safety", "", False)]
MENUS = [("Measure", MEASURE), ("Go", GO), ("Arrange", VIEW), ("Help", HELP)]
# the installed app's own command, in the menu named after the app: not in a checkout, which has nothing to uninstall. It is
# the app's, not the page's: the menu calls app.uninstall itself, and always can
APP: List[Item] = [("Uninstall Timbrescope", "uninstall", "", False)]
APP_MENU = "__app__"                                 # what pywebview calls that menu: it puts the items under About
MERGE_INTO_VIEW = "Arrange"                          # this menu's items go into the View menu that is already there


FOLLOW_EVERY_S = 0.7                                 # how often the page is asked what its commands could do
_items: dict = {}                                    # command -> its NSMenuItem, filled each time the menus are polished


def commands() -> dict:
    """{title: command} for every item that the page carries out."""
    return {it[0]: it[1] for _, items in MENUS for it in items if it}


def plan(state: Optional[dict]) -> dict:
    """{command: (enabled, ticked)} for every command, from what the page said: {"off": [commands that would do nothing],
    "on": [commands in force]}. Nothing said (no page yet): everything enabled, nothing ticked."""
    off = set((state or {}).get("off") or [])
    on = set((state or {}).get("on") or [])
    return {c: (c not in off, c in on) for c in commands().values()}


def apply(state: Optional[dict]) -> Tuple[int, int]:
    """Set the items from the page's answer. On the main thread. Returns how many are greyed out and how many ticked, as
    the items themselves then say."""
    for command, (enabled, tick) in plan(state).items():
        it = _items.get(command)
        if it is not None:
            it.setEnabled_(bool(enabled))
            it.setState_(1 if tick else 0)
    return sum(1 for it in _items.values() if not it.isEnabled()), sum(1 for it in _items.values() if it.state() == 1)


def follow(window, report=print) -> None:
    """Keep the items in step with the window: a thread that asks the page and hands the answer to the main thread."""
    import os

    from PyObjCTools import AppHelper
    every = bool(os.environ.get("TIMBRESCOPE_MENU_LOG"))       # say every change, not only the first (for checking by hand)
    stop = threading.Event()
    last = {"said": "", "state": None, "told": False, "items": 0}

    def set_items():
        try:
            grey, ticked = apply(last["state"])
            if (every or not last["told"]) and _items:
                last["told"] = True
                report(f"Menu bar: follows the window ({len(_items)} items; just now {grey} greyed out, {ticked} ticked)"
                       + (": " + ", ".join(sorted(c for c, it in _items.items() if not it.isEnabled())) + " | "
                          + ", ".join(sorted(c for c, it in _items.items() if it.state() == 1)) if every else ""))
        except Exception as e:
            if not last["told"]:
                last["told"] = True
                report(f"Menu bar: doesn't follow the window: {e}")

    def loop():
        while not stop.wait(FOLLOW_EVERY_S):
            try:
                said = window.evaluate_js("window.QA && QA.usable ? JSON.stringify(QA.usable()) : ''") or ""
            except Exception:
                continue
            if said == last["said"] and last["items"] == id(_items.get("run")):
                continue                              # nothing changed, and the items are the ones already set
            try:
                last["state"] = json.loads(said) if said else None
            except ValueError:
                continue
            last["said"], last["items"] = said, id(_items.get("run"))
            AppHelper.callAfter(set_items)
    window.events.closed += lambda: stop.set()
    threading.Thread(target=loop, name="qa403-menu-follow", daemon=True).start()


def keys() -> dict:
    """{title: (key, shift, option)} for every item with a key."""
    return {it[0]: (it[2], it[3], bool(it[4]) if len(it) > 4 else False) for _, items in MENUS for it in items if it and it[2]}


def build(window, uninstall=None) -> list:
    """The menus for webview.start(menu=...). `uninstall`: what the installed app's own command does, called on a thread of its
    own (pywebview's); without it, or in a checkout, there is no such command."""
    from webview.menu import Menu, MenuAction, MenuSeparator

    def send(command: str):
        def run():
            def go():
                try:
                    window.evaluate_js(f"window.QA && QA.command && QA.command({json.dumps(command)})")
                except Exception:
                    pass
            threading.Thread(target=go, name="qa403-menu", daemon=True).start()
        run.__name__ = "menu_" + "".join(ch if ch.isalnum() else "_" for ch in command)
        return run
    own = [Menu(APP_MENU, [MenuAction(it[0], uninstall) for it in APP])] if uninstall is not None and installed_app() else []
    return [Menu(title, [MenuSeparator() if it is None else MenuAction(it[0], send(it[1])) for it in items]) for title, items in MENUS] + own


def polish() -> List[str]:
    """Key equivalents on the items, and the arrangement items moved into View. On the main thread, once the menus exist.
    Returns what was done, for the log."""
    import AppKit
    done = []
    main = AppKit.NSApp.mainMenu()
    if main is None:
        return ["no main menu"]
    want = keys()
    named = commands()
    _items.clear()
    tops = {}
    for i in range(main.numberOfItems()):               # a top item is known by its menu's title (the item's own may be empty)
        it = main.itemAtIndex_(i)
        tops[str(it.submenu().title() if it.submenu() is not None and it.submenu().title() else it.title())] = it
    n = 0
    # (the app's own menu is left as it is: macOS itself says when its Hide Others, Show All and Quit can be chosen, which it
    # stops doing for a menu told here what is greyed out)
    for title, _ in MENUS:
        top = tops.get(title)
        sub = top.submenu() if top is not None else None
        if sub is None:
            continue
        sub.setAutoenablesItems_(False)                 # greyed out or not is ours to say (apply, above)
        for i in range(sub.numberOfItems()):
            it = sub.itemAtIndex_(i)
            if str(it.title()) in named:
                _items[named[str(it.title())]] = it
            k = want.get(str(it.title()))
            if k:
                it.setKeyEquivalent_(k[0])
                it.setKeyEquivalentModifierMask_(AppKit.NSEventModifierFlagCommand | (AppKit.NSEventModifierFlagShift if k[1] else 0)
                                                 | (AppKit.NSEventModifierFlagOption if k[2] else 0))
                n += 1
    done.append(f"{n} keys")
    src, view = tops.get(MERGE_INTO_VIEW), tops.get("View")
    if src is not None and view is not None and src.submenu() is not None and view.submenu() is not None:
        vm, sm = view.submenu(), src.submenu()
        vm.setAutoenablesItems_(False)
        vm.addItem_(AppKit.NSMenuItem.separatorItem())
        while sm.numberOfItems():
            it = sm.itemAtIndex_(0)
            sm.removeItemAtIndex_(0)
            vm.addItem_(it)
        main.removeItem_(src)
        done.append("arrangement under View")
    done.append("menus: " + ", ".join(t for t in tops if t and t != MERGE_INTO_VIEW))
    return done


def install(report=print) -> None:
    """Have the menus polished every time pywebview builds them (it rebuilds them when a window first becomes key)."""
    from PyObjCTools import AppHelper
    from webview.platforms.cocoa import BrowserView
    if getattr(BrowserView, "_qa403_menus", False):
        return
    built = BrowserView._recreate_menus

    def polished():
        try:
            report("Menu bar: " + ", ".join(polish()))
        except Exception as e:
            report(f"Menu bar: left as built: {e}")

    def recreate(self, user_menu):
        new = built(self, user_menu)
        AppHelper.callAfter(polished)                  # once the caller has made it the main menu
        return new
    BrowserView._recreate_menus = recreate
    BrowserView._qa403_menus = True
