"""The menu bar: every command it sends is one the window knows, and every key is used once."""
import re
from pathlib import Path

from app import menus as MN
from app import settings as ST

MAIN_JS = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "main.js").read_text(encoding="utf-8")
HELP = (Path(__file__).resolve().parents[1] / "app" / "ui" / "help.json").read_text(encoding="utf-8")


def test_every_menu_command_is_one_the_window_knows():
    commands = [it[1] for _, items in MN.MENUS for it in items if it]
    assert len(commands) == len(set(commands)) and len(commands) > 40
    block = MAIN_JS[MAIN_JS.index("QA.command = (name, args) =>"):MAIN_JS.index("QA.arrange = (v) =>")]
    for c in commands:
        if c.startswith("page-"):
            assert c[5:] in ST.MEASUREMENTS + ("projects", "session", "recipes", "analyzer", "signal") and "/^page-/" in block
        elif c.startswith("topic-"):
            assert f'"{c[6:]}"' in HELP and "/^topic-/" in block
        elif re.fullmatch(r"layout-[ABCD]", c):
            assert "/^layout-[ABCD]$/" in block
        else:
            assert f"'{c}'" in block, c


def test_keys_are_used_once_and_match_the_window_s_own():
    ks = MN.keys()
    assert len(set(ks.values())) == len(ks)                               # no key twice
    assert ks["Run"] == ("r", False, False) and ks["Run Once"] == ("r", True, False) and ks["Stop"] == (".", False, False) and ks["Check the Hookup…"] == ("k", False, False)
    assert ks["Undo the Last Setting"] == ("z", False, True) and ks["Redo the Setting"] == ("z", True, True)
    assert [ks[ST.TITLES[m]][0] for m in ST.MEASUREMENTS[:9]] == list("123456789") and ST.TITLES[ST.MEASUREMENTS[9]] not in ks
    # the same keys the page answers to by itself (QA.keyCommand), so a key does one thing whichever gets it first
    kc = MAIN_JS[MAIN_JS.index("QA.keyCommand = (e) =>"):MAIN_JS.index("QA.command = (name, args) =>")]
    for title, cmd, key, shift in [it[:4] for _, items in MN.MENUS for it in items if it and it[2]]:
        if cmd in ("undo", "redo"):
            assert "e.code === 'KeyZ' ? (e.shiftKey ? 'redo' : 'undo')" in kc
        elif cmd.startswith("page-"):
            assert "'page-' + k" in kc
        else:
            assert re.search(r"['\"]?" + re.escape(key) + r"['\"]?: '" + re.escape(cmd) + "'", kc), (title, key, cmd)


def test_the_items_follow_what_the_page_says():
    """Greyed out when the page says a command would do nothing, ticked when it is in force; nothing said, nothing greyed."""
    p = MN.plan({"off": ["stop", "undo", "page-thd"], "on": ["layout-B", "theme-dark"]})
    assert set(p) == {it[1] for _, items in MN.MENUS for it in items if it}
    assert p["stop"] == (False, False) and p["undo"] == (False, False) and p["page-thd"] == (False, False)
    assert p["run"] == (True, False) and p["layout-B"] == (True, True) and p["layout-A"] == (True, False) and p["theme-dark"] == (True, True)
    assert all(v == (True, False) for v in MN.plan(None).values()) and all(v == (True, False) for v in MN.plan({}).values())
    # the page reports on every command that can be useless or in force (QA.usable): the rest (the Guide's topics, the switches) always work
    block = MAIN_JS[MAIN_JS.index("QA.usable = () =>"):MAIN_JS.index("QA.arrange = (v) =>")]
    for c in [it[1] for _, items in MN.MENUS for it in items if it]:
        if c.startswith("page-"):
            assert "'page-' + p" in block and (c[5:] in ST.MEASUREMENTS or f"'{c[5:]}'" in block)
        elif re.fullmatch(r"layout-[ABCD]", c) or c in ("theme-dark", "theme-light"):
            assert "'layout-' +" in block and "'theme-' +" in block
        elif c.startswith("topic-") or c in ("layout-next", "theme-toggle"):
            continue
        elif c in ("check", "guide", "explain"):
            assert "['check', 'guide', 'explain']" in block
        else:
            assert f"'{c}'" in block, c
