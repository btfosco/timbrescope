"""The report's optional project log leaves out the sign-in name a Continue that named no one was recorded under, also
where a recipe's hookup line repeats it ("confirmed by Continue (<name>)") after the Continue's own line has been moved
out of the project file into its older log (log.old.jsonl): the names are read from both, as a shared archive reads
them. Demo only."""
import getpass

import pytest

pytest.importorskip("matplotlib")

from app import store as ST                                         # noqa: E402
from tests.test_report import confirm, ctl, pages, through        # noqa: E402,F401  (ctl: the module's fixture)

LOGIN = "zqlogin5521"


def _text(monkeypatch, ctl, rid):
    _, got = pages(monkeypatch, ctl, "pdf", [rid], sections={"log": True})
    return " ".join(" ".join(t[2] for texts, _ in got for t in texts).split())


def _continue_and_hookup(ctl, monkeypatch, filler: int):
    confirm(ctl)
    rid = through(ctl, ctl.run("thd"))["runIds"][-1]
    monkeypatch.setattr(getpass, "getuser", lambda: LOGIN)
    who, how = ctl._continued_by(None)
    assert who == LOGIN
    ctl._log("job", f"Continued by {who} ({how}): Connect the 4 ohm load. Then Continue.", by=who)
    for k in range(filler):
        ctl._log("app", f"Filler line {k}")
    ctl._log("hookup", f"Wiring changed during A sequence, for step 90 (the inputs' wiring, from balanced to unbalanced): "
                       f"confirmed by Continue ({who})")
    return rid


def test_a_hookup_line_whose_continue_went_to_the_older_log_is_left_out(ctl, monkeypatch):
    rid = _continue_and_hookup(ctl, monkeypatch, ST.LOG_KEEP)
    in_file = [e.get("text", "") for e in ctl.session.data["log"]]
    assert not any(t.startswith("Continued by") for t in in_file)
    assert any(str(e.get("text", "")).startswith(f"Continued by {LOGIN}") for e in ctl.session.archived_log())
    text = _text(monkeypatch, ctl, rid)
    assert "Project log" in text and "confirmed by Continue" in text
    assert LOGIN not in text, text[-2000:]


def test_control_with_the_continue_still_in_the_project_file(ctl, monkeypatch):
    rid = _continue_and_hookup(ctl, monkeypatch, 0)
    text = _text(monkeypatch, ctl, rid)
    assert "Project log" in text and "confirmed by Continue" in text and "Continued by this computer's user" in text
    assert LOGIN not in text, text[-2000:]
