"""The menu bar: every command of the window, under Measure, Go, View and Help, with its key.

The window is a web page, and its commands live there (QA.command in main.js; the same ones the keys call). A menu
item sends its command's name to the page. The menus are built through pywebview's own menu support; afterwards, on
the main thread, the items are given their key equivalents and the arrangement and appearance items are moved into
the View menu pywebview already makes (PyObjC; if any of that fails the menus simply stay as built, without keys).
"""
from __future__ import annotations

import json
import threading
from typing import List, Optional, Tuple

from . import settings as ST

Item = Optional[tuple]                               # (title, command, key, with Shift[, with Option]); None: a separator

MEASURE: List[Item] = [("Run", "run", "r", False), ("Run Once", "once", "r", True), ("Stop", "stop", ".", False), None,
                       ("Check the Hookup…", "check", "k", False), None,
                       ("Undo the Last Setting", "undo", "z", False, True), ("Redo the Setting", "redo", "z", True, True), None,
                       ("Older Run", "run-older", "[", False), ("Newer Run", "run-newer", "]", False)]
GO: List[Item] = ([("Project", "page-session", "0", False), ("Recipes", "page-recipes", "", False),
                   ("Analyzer", "page-analyzer", "", False), ("Signal Path", "page-signal", "", False), None]
                  + [(ST.TITLES[m], "page-" + m, str(i + 1) if i < 9 else "", False) for i, m in enumerate(ST.MEASUREMENTS)])
VIEW: List[Item] = [("Settings on the Right", "layout-A", "", False), ("Settings on the Left", "layout-B", "", False),
                    ("Settings Above", "layout-C", "", False), ("Next Layout", "layout-next", "l", True), None,
                    ("Dark", "theme-dark", "", False), ("Light", "theme-light", "", False),
                    ("Switch Dark and Light", "theme-toggle", "d", True), ("Traces Without Colour", "mono-toggle", "", False), None,
                    ("Find in the List", "find", "f", False), ("Explain the Window", "explain", "", False)]
HELP: List[Item] = [("Guide", "guide", "/", False), None, ("A First Measurement", "topic-tutorial", "", False),
                    ("Words Used Here", "topic-glossary", "", False), ("Keys", "topic-keys", "", False),
                    ("Typing Values", "topic-typing", "", False), ("Arranging the Window", "topic-arrange", "", False),
                    ("Safety with Valve Gear", "topic-hb_safety", "", False)]
MENUS = [("Measure", MEASURE), ("Go", GO), ("Arrange", VIEW), ("Help", HELP)]
MERGE_INTO_VIEW = "Arrange"                          # this menu's items go into the View menu that is already there


def keys() -> dict:
    """{title: (key, shift, option)} for every item with a key."""
    return {it[0]: (it[2], it[3], bool(it[4]) if len(it) > 4 else False) for _, items in MENUS for it in items if it and it[2]}


def build(window) -> list:
    """The menus for webview.start(menu=...)."""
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
    return [Menu(title, [MenuSeparator() if it is None else MenuAction(it[0], send(it[1])) for it in items]) for title, items in MENUS]


def polish() -> List[str]:
    """Key equivalents on the items, and the arrangement items moved into View. On the main thread, once the menus exist.
    Returns what was done, for the log."""
    import AppKit
    done = []
    main = AppKit.NSApp.mainMenu()
    if main is None:
        return ["no main menu"]
    want = keys()
    tops = {}
    for i in range(main.numberOfItems()):               # a top item is known by its menu's title (the item's own may be empty)
        it = main.itemAtIndex_(i)
        tops[str(it.submenu().title() if it.submenu() is not None and it.submenu().title() else it.title())] = it
    n = 0
    for title, _ in MENUS:
        top = tops.get(title)
        sub = top.submenu() if top is not None else None
        if sub is None:
            continue
        for i in range(sub.numberOfItems()):
            it = sub.itemAtIndex_(i)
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
