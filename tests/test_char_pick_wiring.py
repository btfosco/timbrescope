"""The analyzer is characterised at the project's own wiring (the owner and two outside engineers, 19 December 2026). In a
project (0.54.0) there is no choice on the card: the sheet that "Close the project and characterise…" opens is for the
project's analyzer-input wiring (Signal path), which the button's list names. With no project open the choice of which
inputs are measured (Unbalanced inputs / Balanced inputs) starts at Unbalanced, or at the wiring of the project closed
that way; a choice the person makes is kept for that window session. The window's own code, in the window's script
engine; the demo analyzer."""
import json

from test_charcard_window import _connected
from test_window_js import app, window_js  # noqa: F401  (skips off macOS)

PICK = """
  QA.S.char = %s;
  var pick = function () {
    var h = QA.charRows();
    return { on: (h.match(/data-act="char-pick" data-v="(\\w+)"[^>]*aria-checked="true"/) || [])[1],
             go: (h.match(/data-act="char-open" data-wiring="(\\w+)"/) || [])[1], closes: (h.match(/opens with (\\w+) inputs selected/) || [])[1] };
  };
  var at = function (project, path) {
    QA.S.server.project = project ? { name: 'P', path: '/p/P.qa403' } : null;
    Object.assign(QA.S.server.settings.path, path || {});
    return pick();
  };
  var out = {};
  out.none = at(false, { mode: 'Balanced' });
  QA.S.server.reopen = { name: 'P', wiring: 'balanced', refused: null };
  out.reopen = at(false, {});
  QA.S.server.reopen = null;
  out.unbalanced = at(true, { mode: 'Unbalanced' });
  out.balanced = at(true, { mode: 'Balanced' });
  out.mixedIn = at(true, { mode: 'Mixed', out: 'Unbalanced', in: 'Balanced' });
  out.mixedOut = at(true, { mode: 'Mixed', out: 'Balanced', in: 'Unbalanced' });
  // the person's choice: kept for the window session, whatever unit follows; an open project keeps its own wiring
  QA.actions['char-pick']({ dataset: { v: 'unbalanced' } });
  out.chosen = at(true, { mode: 'Balanced' });
  QA.S.server.reopen = { name: 'P', wiring: 'balanced', refused: null };
  out.chosenNone = at(false, {});
  QA.S.char = Object.assign({}, QA.S.char, { unit: Object.assign({}, QA.S.char.unit, { label: 'U-ANOTHER' }) });
  out.chosenOtherUnit = pick();
  return out;"""


def test_the_sheet_is_for_the_projects_input_wiring_and_with_none_open_for_the_persons_choice(app):
    c, ctl, tmp = app
    char = _connected(c, ctl)
    got = window_js(tmp, PICK % json.dumps(char), ctl.state(), c.schema())
    want = {"none": "unbalanced", "reopen": "balanced", "chosenNone": "unbalanced", "chosenOtherUnit": "unbalanced"}
    for k, w in want.items():
        assert got[k] == {"on": w, "go": w}, (k, got[k])
    for k, w in {"unbalanced": "unbalanced", "balanced": "balanced", "mixedIn": "balanced", "mixedOut": "unbalanced", "chosen": "balanced"}.items():
        assert got[k] == {"closes": w}, (k, got[k])
    # and the other way round: a balanced choice stays balanced
    got = window_js(tmp, PICK.replace("v: 'unbalanced'", "v: 'balanced'") % json.dumps(char), ctl.state(), c.schema())
    assert got["chosenNone"]["on"] == got["chosenOtherUnit"]["on"] == "balanced"
