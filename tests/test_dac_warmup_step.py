"""The two DAC sequences ask for the warm-up time (the owner and two outside engineers, 19 December 2026): beside the
Done tick of their first step (let the DAC warm up), the box "Warm-up time" (minutes) while the setting is not entered,
else its value with Change, as the hookup sheet's Test conditions part shows it, with that part's code and rules. It
is optional: left empty the sequence runs and its results carry the departure note; the program never fills it in.
Other sequences, and the sheet of a single measurement, are as they were."""
import html
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dac_window import window_js, app     # noqa: E402,F401  (app: the fixture)
from test_window_js import with_plan     # noqa: E402

SHEET = """var hk = QA.S.server.hookup; QA.S.ui.pendingRecipe = %r;
  QA.S.ui.sheet = { action: 'recipe', meas: QA.page(), checks: hk.checks.map(function () { return false; }), why: false, key: hk.key,
                    before: %r, beforeOk: false%s };
  return QA.pages.sheet();"""


def _plan(ctl, recipe):
    """What the sequence plays, as the window has it once the app has answered: a sheet without it can't be confirmed."""
    return with_plan(ctl.hookup_for(recipe)["recipe"], "") if recipe.startswith("dac-") else ""


def _sheet(c, ctl, tmp, recipe="dac-aes17", held=False, ticked=False):
    """The sheet as Run opens it, with the sequence's own words for before it starts (others would be replaced by them, and Done
    asked again), and, `ticked`, with Done and every check ticked."""
    before = ctl.hookup_for(recipe)["recipe"]["before"]
    assert before
    body = _plan(ctl, recipe) + SHEET % (recipe, before, ", hookupHeld: true" if held else "")
    if ticked:
        body = body.replace("return QA.pages.sheet();", "QA.S.ui.sheet.beforeOk = true; QA.S.ui.sheet.checks = hk.checks.map(function () { return true; }); return QA.pages.sheet();")
    page = html.unescape(window_js(tmp, body, ctl.state(), c.schema()))
    assert before in page
    return page


def test_the_dac_sequences_ask_the_warm_up_beside_the_done_tick_while_it_is_not_entered(app):
    c, ctl, tmp = app
    c.set(session={"dut": "device", "device": "A DAC"}, dac={"source": "Test files", "player": "This computer"})
    assert ctl.get_settings()["dac"]["warmupMin"] == 0
    for recipe in ("dac-aes17", "dac-dsd"):
        c.set(dac={"format": "DSD" if recipe == "dac-dsd" else "PCM"})     # (the hookup in the family that its steps play)
        for held in (False, True):
            if held:
                hk = c.hookup()
                c.confirm_hookup("test", checks=[True] * len(hk["checks"]), key=hk["key"])
            sheet = _sheet(c, ctl, tmp, recipe, held)
            box = sheet.split('<div class="before-box">', 1)[1]
            # the box beside the tick, in a part of the sheet's Test conditions kind: optional, saved as entered
            warm = re.search(r'<div class="conds warm-cond" role="group" aria-label="Warm-up time">(.*?)</p></div>', box, re.S)
            assert warm and 'data-set="dac.warmupMin"' in warm.group(1) and 'placeholder="not entered"' in warm.group(1), (recipe, held)
            assert "Optional. Type how long the DAC has been on, in minutes: it is saved as you enter it and recorded with the results." in warm.group(1)
            # asked once on the sheet: never again under Test conditions
            assert sheet.count('data-set="dac.warmupMin"') == 1, (recipe, held)
            # optional: Run or Confirm waits on the ticks alone, never on the box
            ticked = _sheet(c, ctl, tmp, recipe, held, ticked=True)
            assert not re.search(r'data-act="hookup-confirm"[^>]*disabled', ticked), (recipe, held)
        c.revoke_hookup()
    # the conditions part keeps the other three, and says where the warm-up is asked
    sheet = _sheet(c, ctl, tmp)
    assert "These three are also on the DAC page (de-emphasis under DUT specifications). The warm-up time is asked under Before it starts." in sheet


def test_an_entered_warm_up_is_its_value_with_change_and_other_sequences_are_as_they_were(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Test files", "player": "This computer", "warmupMin": 20})
    box = _sheet(c, ctl, tmp).split('<div class="before-box">', 1)[1]
    assert re.search(r'Warm-up time</span> <span class="cond-value">20 min</span> <button[^>]*data-act="cond-change" data-k="warmupMin"', box)
    assert 'data-set="dac.warmupMin"' not in box.split("</p></div>")[0]
    # another sequence with words before it starts: no box beside its tick; the warm-up is in Test conditions as before
    c.set(dac={"warmupMin": 0})
    other = _sheet(c, ctl, tmp, "dac-quick")
    assert "warm-cond" not in other and other.count('data-set="dac.warmupMin"') == 1
    assert "These four are also on the DAC page" in other
    # the program never fills it in: the setting stays as it was
    assert ctl.get_settings()["dac"]["warmupMin"] == 0
