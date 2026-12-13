"""The report's optional project log (docs/api.md, the report's sections) leaves out what belongs to this computer
wherever the program wrote it, not only in a Continue's own line:

- a Continue that named no one is recorded under the name this computer's user signs in under, and the hookup lines a
  recipe's Continue confirms ("confirmed by Continue (<name>)") repeat that name;
- a folder inside a quoted path (an error's own words) or a path in the middle of a sentence;
- a recipe whose name holds " Noted: " exported somewhere: only a Continue's line has a typed answer.

And nothing but folders is left out: two paths in one line keep the words between them. Demo only."""
import getpass

import pytest

pytest.importorskip("matplotlib")

from app import report as RP                                        # noqa: E402
from tests.test_report import confirm, ctl, pages, through        # noqa: E402,F401  (ctl: the module's fixture)

LOGIN = "zqlogin8842"
FOLDER = "zq-private-folder-6630"


def _text(monkeypatch, ctl, rid):
    _, got = pages(monkeypatch, ctl, "pdf", [rid], sections={"log": True})
    return " ".join(" ".join(t[2] for texts, _ in got for t in texts).split())


def test_the_login_a_recipe_s_hookup_lines_repeat_is_left_out(ctl, monkeypatch):
    confirm(ctl)
    rid = through(ctl, ctl.run("thd"))["runIds"][-1]
    monkeypatch.setattr(getpass, "getuser", lambda: LOGIN)
    who, how = ctl._continued_by(None)
    assert who == LOGIN
    # continue_job's line, then the hookup lines a recipe's Continue confirms (the wiring, a load, a DAC format family)
    ctl._log("job", f"Continued by {who} ({how}): Connect the 4 ohm load. Then Continue.", by=who)
    ctl._log("hookup", f"Load changed to 4 ohm during A sequence: confirmed by Continue ({who})")
    ctl._log("hookup", f"Wiring changed during A sequence, for step 2 (the inputs' wiring, from balanced to unbalanced): "
                       f"confirmed by Continue ({who})")
    text = _text(monkeypatch, ctl, rid)
    assert "Project log" in text and "confirmed by Continue" in text
    assert LOGIN not in text, text[-2000:]


def test_folders_in_quoted_and_mid_sentence_paths_are_left_out(tmp_path):
    base = tmp_path / FOLDER
    lines = [
        f"Couldn't open {base / 'proj'}: [Errno 2] No such file or directory: '{base / 'proj' / 'project.json'}'",
        f"Imported {base / 'sim' / 'amp.raw'} from LTspice, a transient: 3 traces, THD -60.0 dB at 1000 Hz",
        f"Imported {base / 'sim' / 'amp.raw'} from LTspice, run 1/2",
    ]
    for t in lines:
        got = RP._log_line({"at": "2026-11-24T10:00:00", "kind": "project", "text": t})
        assert FOLDER not in got and str(tmp_path) not in got, got
    got = RP._log_line({"at": "2026-11-24T10:00:00", "kind": "project", "text": lines[2]})
    assert got.endswith("Imported …/amp.raw from LTspice, run 1/2"), got
    got = RP._log_line({"at": "2026-11-24T10:00:00", "kind": "project", "text": lines[0]})
    assert "'…/project.json'" in got and "No such file or directory" in got, got


def test_two_paths_in_a_line_keep_the_words_between_them():
    got = RP._log_line({"at": "2026-11-24T10:00:00", "kind": "job",
                        "text": "Waiting: Compare /bench/A.wav with /bench/B.wav, then Continue."})
    assert got.endswith("Waiting: Compare …/A.wav with …/B.wav, then Continue."), got


def test_a_recipe_name_holding_noted_does_not_carry_its_export_folder(tmp_path):
    dest = tmp_path / FOLDER / "r.json"
    got = RP._log_line({"at": "2026-11-24T10:00:00", "kind": "app",
                        "text": f"Exported the sequence “Hum Noted: mains” to {dest}"})
    assert FOLDER not in got and str(tmp_path) not in got and got.endswith("to …/r.json"), got
