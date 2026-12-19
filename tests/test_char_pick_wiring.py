""""Characterise…" starts at the project's own wiring (the owner and two outside engineers, 19 December 2026): the choice of
which inputs the analyzer's characterisation measures (Unbalanced inputs / Balanced inputs) starts at the open
project's analyzer-input wiring (Signal path), and at Unbalanced with no project open. A choice the person makes is
kept for that window session. Nothing else of the characterisation changes. The window's own code, in the window's
script engine; the demo analyzer."""
import json

from test_charcard_window import _connected
from test_window_js import app, window_js  # noqa: F401  (skips off macOS)

PICK = """
  QA.S.char = %s;
  var pick = function () {
    var h = QA.charRows();
    return { on: (h.match(/data-act="char-pick" data-v="(\\w+)"[^>]*aria-checked="true"/) || [])[1],
             go: (h.match(/data-act="char-open" data-wiring="(\\w+)"/) || [])[1] };
  };
  var at = function (project, path) {
    QA.S.server.project = project ? { name: 'P', path: '/p/P.qa403' } : null;
    Object.assign(QA.S.server.settings.path, path || {});
    return pick();
  };
  var out = {};
  out.none = at(false, { mode: 'Balanced' });
  out.unbalanced = at(true, { mode: 'Unbalanced' });
  out.balanced = at(true, { mode: 'Balanced' });
  out.mixedIn = at(true, { mode: 'Mixed', out: 'Unbalanced', in: 'Balanced' });
  out.mixedOut = at(true, { mode: 'Mixed', out: 'Balanced', in: 'Unbalanced' });
  // the person's choice: kept for the window session, whatever project or unit follows
  QA.actions['char-pick']({ dataset: { v: 'unbalanced' } });
  out.chosen = at(true, { mode: 'Balanced' });
  out.chosenNone = at(false, {});
  QA.S.char = Object.assign({}, QA.S.char, { unit: Object.assign({}, QA.S.char.unit, { label: 'U-ANOTHER' }) });
  out.chosenOtherUnit = pick();
  return out;"""


def test_characterise_starts_at_the_projects_input_wiring_and_keeps_the_persons_choice(app):
    c, ctl, tmp = app
    char = _connected(c, ctl)
    got = window_js(tmp, PICK % json.dumps(char), ctl.state(), c.schema())
    want = {"none": "unbalanced", "unbalanced": "unbalanced", "balanced": "balanced", "mixedIn": "balanced",
            "mixedOut": "unbalanced", "chosen": "unbalanced", "chosenNone": "unbalanced", "chosenOtherUnit": "unbalanced"}
    for k, w in want.items():
        assert got[k] == {"on": w, "go": w}, (k, got[k])
    # and the other way round: a balanced choice stays balanced on an unbalanced project
    got = window_js(tmp, PICK.replace("v: 'unbalanced'", "v: 'balanced'") % json.dumps(char), ctl.state(), c.schema())
    assert got["chosen"]["on"] == got["chosenNone"]["on"] == got["chosenOtherUnit"]["on"] == "balanced"
