"""Saved, not kept, in the project's log (B2 of the fix round): every sentence the program wrote into a log before
0.38.0 that said a thing was kept ("Baseline kept for this analyzer …", "…; kept as q0002", "Kept from live: …",
"…, nothing kept") is shown in today's words, in the window's "What happened" and in a report's project log, whatever
the entry's kind; what a person typed (a Continue's answer after "Noted: ") is never touched; nothing stored is
rewritten. Demo only."""
import html
import json
import re

import pytest

pytest.importorskip("matplotlib")

from tests.test_report import confirm, ctl, pages, through        # noqa: E402,F401  (ctl: the module's fixture)

OLD = [("job", "Baseline kept for this analyzer at 48 kHz, unbalanced: noise −115.1 dBV on the 0 dBV range, THD+N −108.0 dB at 0 dBV.",
        "Baseline saved for this analyzer at 48 kHz"),
       ("job", "Sequence done: Amplifier, 3 of 3 steps run, 3 passed, 0 failed; kept as q0002", "3 passed, 0 failed; saved as q0002"),
       ("job", "Sequence cancelled: Amplifier, nothing kept", "Sequence cancelled: Amplifier, nothing saved"),
       ("run", "Kept from live: Noise & hum: noise −116.7 dBV", "Saved from continuous mode: Noise & hum"),
       # (0.43.0: the log's words for live mode, and "setup" for a preset or a template, as an earlier version wrote them)
       ("live", "Live: Level & distortion", "Continuous mode: Level & distortion"),
       ("live", "Live stopped: the sample rate changed: start live again", "Continuous mode stopped: the sample rate changed: start continuous mode again"),
       ("alert", "Live mode caught a glitch: live Noise & hum, left input, 2.1 mV, 9 x its noise.", "Continuous mode caught a glitch: Noise & hum in continuous mode, left input"),
       ("project", "Level & distortion: the setup 'Bench' applied", "Level & distortion: the preset 'Bench' applied"),
       ("project", "Setup applied from Amp.qa403setup.json: 12 settings", "Project settings applied from Amp.qa403setup.json: 12 settings"),
       ("project", "Template applied from Amp: 12 settings", "Project settings applied from Amp: 12 settings"),
       ("project", "Saved as the template 'Amp'", "Project settings saved as 'Amp'"),
       ("alert", "The input clipped: live Level & distortion.", "The input clipped: Level & distortion in continuous mode."),
       ("job", "Cleared as live mode started: The input clipped once, last in live Level & distortion at 12:01.",
        "Cleared as continuous mode started: The input clipped once, last in Level & distortion in continuous mode at 12:01."),
       ("live", "Live stopped: no live block within 1.0 s", "Continuous mode stopped: no block from continuous mode within 1.0 s"),
       ("project", 'Level & distortion: the setup "Ann\'s amp" applied', 'Level & distortion: the preset "Ann\'s amp" applied'),
       ("error", "The baseline wasn't kept: disk full", "The baseline wasn't saved: disk full")]
TYPED = "Continued by test (this computer's user: someone): Type the mains volts. Noted: nothing was kept."


def _old_log(ctl):
    for kind, text, _ in OLD:
        ctl._log(kind, text)
    ctl._log("job", TYPED)


def test_a_report_s_project_log_says_saved_for_what_an_earlier_version_logged_as_kept(ctl, monkeypatch):
    confirm(ctl)
    rid = through(ctl, ctl.run("thd"))["runIds"][-1]
    _old_log(ctl)
    _, got = pages(monkeypatch, ctl, "pdf", [rid], sections={"log": True})
    text = " ".join(" ".join(t[2] for texts, _ in got for t in texts).split())
    for _, old, new in OLD:
        assert new in text, (new, text[-1500:])
    assert not re.search(r"\b(?:Kept from live|Baseline kept|kept as q0002|nothing kept|wasn't kept)\b", text), text[-1500:]
    assert "Noted: nothing was kept." in text                       # (what the person typed, as typed)
    assert any(e["text"] == OLD[0][1] for e in ctl.log())           # (nothing stored is rewritten)


def test_the_window_s_log_says_saved_for_what_an_earlier_version_logged_as_kept(tmp_path):
    from app.controller import Controller
    from app.store import Store
    from test_window_js import window_js
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    try:
        c.new_project("Log")
        _old_log(c)
        log = [dict(e) for e in c.log()]
        h = window_js(tmp_path, "QA.S.log = %s; return QA.pages.extra('session');" % json.dumps(log), c.state(), {})
        t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h)))
        for _, old, new in OLD:
            assert new in t, (new, t[-2000:])
        assert not re.search(r"\b(?:Kept from live|Baseline kept|kept as q0002|nothing kept|wasn't kept)\b", t), t[-2000:]
        assert "Noted: nothing was kept." in t
    finally:
        c.shutdown()
