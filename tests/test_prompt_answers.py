"""A plain Continue is never an answer. A prompt that needs a choice carries its choices ({id, label}: buttons named for
what they do), one that needs something typed says so (needs: "answer"), and a Continue without what the prompt needs
is refused (400 answer_needed, saying what is needed), leaving the prompt up. The characterisation's polarity step,
Readings over time by hand and a recipe step's note are the prompts whose answer the program reads.

Demo mode only: a Controller over the simulated analyzer; nothing is played to the computer's audio devices."""
import time

import pytest

import dac.native as N
from app import characterise as CH
from app import engine as E          # noqa: F401 (the engine first: it gathers the measurements' modules)
from app.controller import ApiError, Controller
from app.store import Store
from qa403.fake import FakeAnalyzer
from conftest import char_confirm  # noqa: E402


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _wait(c, jid, states, timeout=120.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(jid)
        if j["state"] in states:
            return j
        time.sleep(0.01)
    raise AssertionError(f"job {jid} never reached {states}: {c.job_info(jid)}")


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False,
                   fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}))
    c.new_project("Prompts")
    c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "none"}, "path": {"mode": "Unbalanced"}})
    c.connect()
    yield c
    c.shutdown()


def _confirm(c):
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")


def test_the_polarity_prompt_offers_its_two_choices_and_a_plain_continue_is_refused(ctl):
    _confirm(ctl)
    job = ctl.characterise(by="test", steps=["polarity"], confirm=char_confirm(ctl))
    j = _wait(ctl, job["id"], ("waiting",))
    p = j["prompt"]
    assert p["step"] == "polarity" and p["needs"] == "choice"
    assert [c["id"] for c in p["choices"]] == ["check", "skip"]
    assert [c["label"] for c in p["choices"]] == ["Check polarity now", "Skip it"]
    assert "Type yes" not in p["text"] and "type" not in p["text"].lower()
    # a plain Continue (nothing chosen), a typed word, a choice the prompt doesn't offer: each refused, the prompt still up
    for kw in ({}, {"answer": "no"}, {"choice": "maybe"}):
        with pytest.raises(ApiError) as e:
            ctl.continue_job(job["id"], by="test", prompt=p["n"], **kw)
        assert e.value.status == 400 and e.value.code == "answer_needed", kw
        assert "Check polarity now" in e.value.message and "Skip it" in e.value.message
        assert ctl.job_info(job["id"])["state"] == "waiting" and ctl.job_info(job["id"])["prompt"]["n"] == p["n"]
    ctl.continue_job(job["id"], by="test", prompt=p["n"], choice="skip")
    j = _wait(ctl, job["id"], ("done", "failed", "cancelled"))
    assert j["state"] == "done", j
    assert any("polarity was not checked" in c["text"] for c in j["results"][0]["checks"])
    assert any("Skip it" in e["text"] for e in ctl.log() if e.get("job") == job["id"])     # what was chosen, in the log


def test_check_polarity_now_goes_on_to_the_cell(ctl):
    _confirm(ctl)
    job = ctl.characterise(by="test", steps=["polarity"], confirm=char_confirm(ctl))
    p = _wait(ctl, job["id"], ("waiting",))["prompt"]
    ctl.continue_job(job["id"], by="test", prompt=p["n"], choice="check")
    j = _wait(ctl, job["id"], ("waiting", "done", "failed"))
    assert j["state"] == "waiting" and j["prompt"]["step"] == "polarity:L" and not j["prompt"].get("needs")
    ctl.cancel_job(job["id"])
    _wait(ctl, job["id"], ("cancelled", "done", "failed"))


def test_the_steps_of_a_prompt_are_a_list_each_on_its_own(ctl):
    """Each prompt that rewires is a numbered list of things to do, with what is read next in a short line after."""
    for st in CH.STEPS:
        assert st["do"] and all(isinstance(x, str) and x for x in st["do"]), st["key"]
        assert st["reads"], st["key"]
    first = CH.STEPS[0]
    assert first["key"] == "shorted" and "loopback cables off IN L+ and IN R+" in first["do"][0]


def _hand(c):
    c.patch_settings({"trend": {"by": "By hand", "what": "Volume, o'clock", "fft": 8192, "level": -10.0}})
    _confirm(c)
    return c.run("trend")


def test_readings_by_hand_need_something_typed_and_finish_by_their_own_button(ctl):
    job = _hand(ctl)
    for k, typed in enumerate(("8", "10", "12")):
        p = _wait(ctl, job["id"], ("waiting",))["prompt"]
        assert p["needs"] == ("answer" if k < 2 else "choice or answer")
        assert p["note"] == "Volume, o'clock"
        assert bool(p.get("choices")) is (k >= 2)
        with pytest.raises(ApiError) as e:                         # nothing typed: refused, and said what is needed
            ctl.continue_job(job["id"], by="test", prompt=p["n"], answer="  ")
        assert e.value.code == "answer_needed" and "Volume, o'clock" in e.value.message
        ctl.continue_job(job["id"], by="test", prompt=p["n"], answer=typed)
        _wait(ctl, job["id"], ("running", "waiting"))
        while ctl.job_info(job["id"])["state"] == "running":
            time.sleep(0.01)
    p = _wait(ctl, job["id"], ("waiting",))["prompt"]
    assert p["choices"] == [{"id": "finish", "label": "Finish: no more readings"}] and "nothing typed" not in p["text"]
    ctl.continue_job(job["id"], by="test", prompt=p["n"], choice="finish")
    j = _wait(ctl, job["id"], ("done", "failed", "cancelled"))
    assert j["state"] == "done", j
    assert ctl.results("trend")["results"]["hand"]["labels"] == ["8", "10", "12"]


def test_a_typed_finish_is_a_reading_named_finish_not_the_button(ctl):
    job = _hand(ctl)
    for typed in ("1", "2", "finish"):
        p = _wait(ctl, job["id"], ("waiting",))["prompt"]
        ctl.continue_job(job["id"], by="test", prompt=p["n"], answer=typed)
        time.sleep(0.05)
    p = _wait(ctl, job["id"], ("waiting",))["prompt"]
    ctl.continue_job(job["id"], by="test", prompt=p["n"], choice="finish")
    _wait(ctl, job["id"], ("done",))
    assert ctl.results("trend")["results"]["hand"]["labels"] == ["1", "2", "finish"]


def test_a_plain_prompt_still_takes_a_plain_continue_and_refuses_a_choice(ctl):
    """A prompt that asks only for something done at the bench (no answer read) has no choices: Done, continue."""
    _confirm(ctl)
    job = ctl.characterise(by="test", steps=["shorted"], confirm=char_confirm(ctl))
    p = _wait(ctl, job["id"], ("waiting",))["prompt"]
    assert p["step"] == "shorted" and not p.get("needs") and not p.get("choices")
    with pytest.raises(ApiError) as e:
        ctl.continue_job(job["id"], by="test", prompt=p["n"], choice="check")
    assert e.value.code == "bad_request"
    ctl.cancel_job(job["id"])
    _wait(ctl, job["id"], ("cancelled",))


# ---- a recipe step's note is optional unless the step says it is required (fix round 1, F1) --------------------------

def test_a_recipe_note_is_optional_unless_the_step_requires_it(ctl):
    from app import recipes as RC
    r = ctl.save_recipe({"name": "Notes", "steps": [{"meas": "noise", "name": "Optional", "ask": "Short the inputs.",
                                                     "note": "Mains volts"},
                                                    {"meas": "noise", "name": "Required", "note": "Bias, mA",
                                                     "noteRequired": True}]})
    assert RC.check(ctl.recipe(r["id"]))["steps"][1]["noteRequired"] is True
    _confirm(ctl)
    job = ctl.run_recipe(r["id"])
    p = _wait(ctl, job["id"], ("waiting",))["prompt"]
    assert p["note"] == "Mains volts" and not p.get("needs")
    ctl.continue_job(job["id"], by="test", prompt=p["n"])                 # nothing typed: taken, nothing noted
    while True:
        j = _wait(ctl, job["id"], ("waiting", "done", "failed"))
        if j["state"] != "waiting":
            break
        p = j["prompt"]
        if p.get("note") == "Bias, mA":
            assert p["needs"] == "answer"
            with pytest.raises(ApiError) as e:
                ctl.continue_job(job["id"], by="test", prompt=p["n"])
            assert e.value.code == "answer_needed"
            ctl.continue_job(job["id"], by="test", prompt=p["n"], answer="21")
        else:
            ctl.continue_job(job["id"], by="test", prompt=p["n"])
        time.sleep(0.05)
    assert j["state"] == "done", j


def test_a_typed_answer_must_be_text_and_a_refusal_is_logged(ctl):
    job = _hand(ctl)
    p = _wait(ctl, job["id"], ("waiting",))["prompt"]
    with pytest.raises(ApiError) as e:
        ctl.continue_job(job["id"], by="test", prompt=p["n"], answer=True)
    assert e.value.status == 400 and e.value.code == "bad_request"
    with pytest.raises(ApiError):
        ctl.continue_job(job["id"], by="test", prompt=p["n"])
    assert any(e["text"].startswith("Refused") and "answer" in e["text"] for e in ctl.log() if e.get("job") == job["id"])
    ctl.cancel_job(job["id"])
    _wait(ctl, job["id"], ("cancelled", "done"))


@pytest.mark.parametrize("value", [1, 0, "yes", "true", None.__class__])
def test_note_required_takes_only_true_or_false(value):
    """Fix round 2, C6: 1 or 0 is not a yes or a no (1 used to pass the check and be dropped to optional)."""
    from app import recipes as RC
    step = {"meas": "noise", "name": "Required", "note": "Bias, mA", "noteRequired": value}
    with pytest.raises(RC.RecipeError) as e:
        RC.check({"name": "Notes", "steps": [step]})
    assert "noteRequired" in str(e.value)
