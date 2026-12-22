"""The Characterise… sheet asks the person how loud the run may play (0.54.0): no level is chosen when it opens and Start
waits for one; each level's ticks and key are the characterisation's own hookup at that level, and clear when it changes;
each level says, for the wiring chosen, up to what DAC output voltage THD+N and harmonics are judged, worked out from the
procedure's own points; the choice is off where nothing ticked plays above 0 dBV, with 0 dBV's confirmation; a script
that names no level still plays to 0 dBV; and no tone above 0 dBV plays before the cabling has been checked in that run.

Demo mode only: a simulated analyzer (unpaced); nothing is played to the computer's audio devices."""
import json
import math
import re
import time

import numpy as np
import pytest

import char_golden as G
import dac.native as N
from app import characterise as CH
from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store
from dac import capture as C
from qa403.analyzer import QA403
from test_window_js import app, window_js, window_js_async  # noqa: F401  (skips off macOS)

LEVELS = (0.0, 10.0, 16.5)
WIRINGS = ("unbalanced", "balanced")


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    c.qa.settle_s = 0.0
    yield c
    c.shutdown()


def _sheet(c):
    return json.loads(json.dumps(c.characterisation()))["sheet"]


def _hook(c, level):
    return next(x for x in _sheet(c)["levels"] if x["dbv"] == level)["hookup"]


def _confirm(c, level):
    hk = _hook(c, level)
    return {"key": hk["key"], "checks": [True] * len(hk["checks"])}


# -- the API: no level chosen, its own default unchanged ----------------------------------------------------------------

def test_the_api_says_no_level_is_chosen_and_keeps_its_own_default(ctl, monkeypatch):
    sheet = _sheet(ctl)
    assert sheet["level"] is None and sheet["defaultLevel"] == 0.0
    assert [x["dbv"] for x in sheet["levels"]] == list(LEVELS) and list(CH.SHEET_LEVELS_DBV) == list(LEVELS)
    assert [x["vrms"] for x in sheet["levels"]] == [pytest.approx(10 ** (v / 20), abs=1e-4) for v in LEVELS]
    armed = []
    arm = QA403.arm
    monkeypatch.setattr(QA403, "arm", lambda self, dbv=0.0, *a, **k: armed.append(float(dbv)) or arm(self, dbv, *a, **k))
    # a request that names no level plays to 0 dBV, on 0 dBV's confirmation ...
    j = _through(ctl, ctl.characterise(by="test", steps=["swap"], confirm=_confirm(ctl, 0.0)))
    assert j["state"] == "done" and armed and max(armed) == 0.0
    # ... and no other level's
    with pytest.raises(ApiError) as e:
        ctl.characterise(by="test", steps=["swap"], confirm=_confirm(ctl, 10.0))
    assert e.value.code == "hookup_changed"


def _through(c, job, timeout=300.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(job["id"])
        if j["state"] in ("done", "failed", "cancelled"):
            return j
        if j["state"] == "waiting":
            p = j["prompt"]
            kw = {"choice": "skip"} if p.get("needs") == "choice" else {}
            try:
                c.continue_job(job["id"], by="test", prompt=p["n"], **kw)
            except ApiError:                                 # (answered already: the job is on its way)
                pass
        time.sleep(0.005)
    raise AssertionError(c.job_info(job["id"]))


# -- what each level covers -----------------------------------------------------------------------------------------------

def _record(wiring, level):
    """The procedure's own record at `level` on the fixed simulated unit, at 48 kHz."""
    from qa403.fake import FakeAnalyzer
    fake = FakeAnalyzer(realtime=False, distortion=G.DISTORTION, seed=G.SEED)

    def make(r):
        qa = QA403(fake, sample_rate=r, settle_s=0.0, relock_s=0.0)
        qa.connect()
        qa.input_wiring = wiring
        return qa
    qa = make(48000)
    qa.arm(level, output=wiring, channels="LR")
    ctx = G._Ctx(qa, fake, make, wiring)
    try:
        return CH.run(ctx, steps=["loopback"], rates=[48000])
    finally:
        ctx.qa.close()


@pytest.mark.parametrize("wiring", WIRINGS)
@pytest.mark.parametrize("level", LEVELS)
def test_what_a_level_covers_is_what_the_procedures_record_judges(wiring, level):
    out = _record(wiring, level)
    got = CH.level_covers(wiring, level)
    ch = C.Characterisation.from_json(out)

    def judged(tone, c):
        rng = C.lowest_range(tone)
        lbs = [ch.loopback(rng, rng - tone, h, c, f) for f, hs in ((997.0, CH.HARMONICS), (20.0, (2,))) for h in hs]
        return all(lb is not None and not lb["heldNearerTop"] for lb in lbs)
    to = got["judgedToDbv"]
    for c in "LR":
        assert all(judged(t / 10.0, c) for t in range(-200, int(round(to * 10)) + 1)), (wiring, level)
        assert not judged(to + 0.1, c)
    assert got["judgedToV"] == pytest.approx(10 ** (to / 20), abs=1e-4)
    assert got["clipRanges"] == sorted(int(k) for k in out["clipDbv"])
    low = [a["what"] for a in out["aboveCeiling"] if a["step"] == "rangeSteps"]
    name = lambda r: f"{r:+d} dBV" if r else "0 dBV"          # noqa: E731
    assert [f"{name(lo)} to {name(hi)}" for lo, hi in got["quieterSteps"]] == low


def test_the_sentences_per_wiring_and_level(ctl):
    said = {(w, x["dbv"]): x["covers"][w]["words"] for x in _sheet(ctl)["levels"] for w in WIRINGS}
    up_to = lambda v, rest: f"A DAC's THD+N and harmonics are judged up to {v} V{rest}"      # noqa: E731
    full = " output they stay “not judged”."
    two = " Also measured: the clip points of the 0 and +6 dBV input ranges."
    three = (" Also measured: the clip points of the 0, +6 and +12 dBV input ranges, and, with a louder tone, the gain "
             "steps between the upper ranges.")
    above = "; above that they stay “not judged”."
    assert said == {
        ("unbalanced", 0.0): up_to("0.94", "; near the full scale of a DAC with a 2 V or 2.5 V" + full + " No clip points are measured."),
        ("unbalanced", 10.0): up_to("3.16", ", which covers a DAC with a 2 V or 2.5 V output" + above + two),
        ("unbalanced", 16.5): up_to("3.16", ", the same as at +10.0 dBV" + above + three),
        ("balanced", 0.0): up_to("0.94", "; near the full scale of a DAC with a 4 V or 5 V" + full + " No clip points are measured."),
        ("balanced", 10.0): up_to("3.16", "; near the full scale of a DAC with a 4 V or 5 V" + full + two),
        ("balanced", 16.5): up_to("6.30", ", which covers a DAC with a 4 V or 5 V output" + above + three)}


def test_the_covers_follow_the_procedures_points(monkeypatch):
    """Moved with the procedure, never a figure typed in: with the generator held cleaner the clean points stop lower."""
    monkeypatch.setattr(CH, "_COVERS", {})
    monkeypatch.setattr(CH, "GEN_UNDER_MIN_DB", 14.0)
    assert CH.level_covers("unbalanced", 16.5)["judgedToDbv"] == 4.0


# -- which parts play above 0 dBV, and the check of the cabling before them ------------------------------------------------

def _spy(monkeypatch):
    """Every tone played and every check of the cabling, in order: ("tone", dBV of its peak as a sine) and ("check",
    passed), with the prompts answered ("prompt", its step)."""
    seen = []
    rec, wav, check = QA403.record, QA403.record_waveform, CH._cabling_check

    def record(self, n, *a, **k):
        if k.get("tone_hz"):
            seen.append(("tone", float(k["tone_dbv"])))
        return rec(self, n, *a, **k)

    def record_waveform(self, n, left=None, right=None, *a, **k):
        pk = max([float(np.max(np.abs(x))) for x in (left, right) if x is not None and len(x)] or [0.0])
        if pk > 0:
            seen.append(("tone", 20 * math.log10(pk / math.sqrt(2))))
        return wav(self, n, left, right, *a, **k)

    def checked(job, swapped):
        found = check(job, swapped)
        seen.append(("check", not found))
        return found
    monkeypatch.setattr(QA403, "record", record)
    monkeypatch.setattr(QA403, "record_waveform", record_waveform)
    monkeypatch.setattr(CH, "_cabling_check", checked)
    return seen


def _loud_only_after_a_check(seen):
    """No tone above 0 dBV unless the last check of the cabling passed, with no prompt that changes it since."""
    good = False
    for kind, v in seen:
        if kind == "check":
            good = v
        elif kind == "prompt" and not v.startswith("rate-wait"):       # (the settling time leaves the loopback as it is)
            good = False
        elif kind == "tone" and v > 0.01:
            assert good, (v, seen[:20])


CHOICES = [(["shorted", "loopback", "swap", "polarity"], "own"), (["loopback"], None), (["swap"], None), (["rate-wait"], None),
           (["loopback", "rate-wait"], None), (["rate-wait", "swap"], "own"), ([], "own"), (["loopback", "swap"], "other")]


@pytest.mark.parametrize("wiring", WIRINGS)
@pytest.mark.parametrize("steps,base", CHOICES, ids=lambda x: "+".join(x) or "none" if isinstance(x, list) else str(x))
def test_no_tone_above_0_dbv_plays_before_the_cabling_has_been_checked(ctl, monkeypatch, wiring, steps, base):
    """Each choice of parts at the loudest level, every tone of the run seen: the parts said to need no level play none
    above 0 dBV, and what plays above it plays only on a cabling checked in that run."""
    monkeypatch.setattr(CH, "RATE_WAIT_S", 1.2)
    monkeypatch.setattr(CH, "CHAR_RATES", (48000, 96000))
    monkeypatch.setattr(Controller, "_char_relock", lambda self, *a, **k: None)     # (its own tone: RELOCK_TONE_DBV, below)
    monkeypatch.setattr(Controller, "_char_away", lambda self, job: None)
    seen = _spy(monkeypatch)
    pause = Controller._pause

    def paused(self, job, qa, w, text, info, *a, **k):
        seen.append(("prompt", str(info.get("step"))))
        return pause(self, job, qa, w, text, info, *a, **k)
    monkeypatch.setattr(Controller, "_pause", paused)
    baseline = None if base is None else wiring if base == "own" else [w for w in WIRINGS if w != wiring][0]
    j = _through(ctl, ctl.characterise(by="test", steps=steps, baseline=baseline, wiring=wiring, level=16.5,
                                       confirm=_confirm(ctl, 16.5)))
    assert j["state"] == "done", j
    tones = [v for k, v in seen if k == "tone"]
    assert tones
    _loud_only_after_a_check(seen)
    assert (max(tones) > 0.01) is ("loopback" in steps), max(tones)
    if set(steps) & {"loopback", "swap", "rate-wait"}:
        assert ("check", True) in seen


def test_a_cabling_put_right_after_a_returned_prompt_is_checked_again_before_it_plays_loud(ctl, monkeypatch):
    """The loopback connected crossed at first: the check fails, its prompt returns, and nothing above 0 dBV plays until
    the check made after the second answer has passed."""
    monkeypatch.setattr(CH, "CHAR_RATES", (48000,))
    seen = _spy(monkeypatch)
    right = Controller._CHAR_DEMO_WIRING["loopback"]
    asked = []

    class Bench(dict):                                       # the bench as the person leaves it: crossed the first time
        def __getitem__(self, k):
            if k == "loopback":
                asked.append(k)
                seen.append(("prompt", k))
                return {"IN L": "OUT R", "IN R": "OUT L"} if len(asked) == 1 else dict(right)
            return dict.__getitem__(self, k)
    monkeypatch.setattr(Controller, "_CHAR_DEMO_WIRING", Bench(Controller._CHAR_DEMO_WIRING))
    j = _through(ctl, ctl.characterise(by="test", steps=["loopback"], level=16.5, confirm=_confirm(ctl, 16.5)))
    assert j["state"] == "done" and len(asked) == 2, (j, asked)
    assert [v for k, v in seen if k == "check"] == [False, True]
    _loud_only_after_a_check(seen)
    assert max(v for k, v in seen if k == "tone") > 16.0


def test_the_parts_that_need_a_level_are_those_that_play_above_0_dbv(ctl):
    sheet = _sheet(ctl)
    assert sheet["levelFor"] == ["unbalanced", "balanced"] and sheet["levelOff"] == "The ticked parts play nothing above 0 dBV."
    for w in WIRINGS:
        assert [CH.loudest_tone_dbv("loopback", w, lv) for lv in LEVELS] == list(LEVELS)
        assert CH.loudest_tone_dbv("swap", w) == -8.0 and CH.loudest_tone_dbv("rate-wait", w) == -2.0
        assert CH.loudest_tone_dbv("shorted", w) is None and CH.loudest_tone_dbv("polarity", w) is None
    assert Controller.RELOCK_TONE_DBV <= 0.0 and ST.CEILING_DBV == 0.0       # the clock's tone, the baseline's own ceiling
    words = {k: x["words"] for x in sheet["cablingCheck"] for k in x["for"]}
    assert words["unbalanced"] == words["balanced"] == (
        "Each cabling used for DAC measurements is first checked with a quiet tone (−8 dBV): nothing plays above 0 dBV until "
        "the check has passed.")
    assert words["rate-wait"] == "Before the settling time is measured, the cabling is checked with a quiet tone (−8 dBV)."


# -- the window ----------------------------------------------------------------------------------------------------------------

WINDOW = """
  var C = %s, W = '%s', posts = []; QA.S.char = C;
  QA.post = function (p, b) {
    if (p === '/api/v1/analyzer/characterise/prepare') return Promise.resolve(JSON.parse(JSON.stringify(C)));
    posts.push([p, JSON.parse(JSON.stringify(b || {}))]); return Promise.resolve({ id: 'j1' });
  };
  var act = function (a, d) { return QA.actions[a]({ dataset: d || {} }); };
  var look = function () {
    var h = QA.pages.sheet(), sh = QA.S.ui.charSheet;
    return { html: h, level: sh.level, key: sh.key, ticks: sh.checks.slice(),
             start: !/data-act="char-start" disabled/.test(h),
             why: (h.match(/id="charStartWhy">([^<]*)</) || [])[1] || '',
             off: (h.match(/char-level-off">([^<]*)</) || [])[1] || '',
             on: (h.match(/<button[^>]*class="char-level on"[^>]*data-v|data-v="[^"]*" class="char-level on"/g) || []).length };
  };
  var tickAll = function () { QA.pages.sheet(); QA.S.ui.charSheet.checks.forEach(function (x, i) { act('char-check', { i: String(i) }); QA.pages.sheet(); }); };
  await act('char-open', { wiring: W });
  var out = {};
  %s
  done(out);"""


def _window(app_, script, wiring="unbalanced", setup=None):
    c, ctl_, tmp = app_
    c.connect(demo=True)
    if setup:
        setup(c, ctl_)
    char = json.loads(json.dumps(ctl_.characterisation()))
    return window_js_async(tmp, WINDOW % (json.dumps(char), wiring, script), ctl_.state(), {}), char


def _words(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).replace("&#39;", "'").replace("&amp;", "&")


@pytest.mark.parametrize("wiring", WIRINGS)
def test_the_sheet_opens_with_no_level_and_start_waits_saying_why(app, wiring):  # noqa: F811
    got, char = _window(app, "out.open = look(); await act('char-start'); out.posts = posts;", wiring)
    o = got["open"]
    assert o["level"] is None and o["key"] is None and o["ticks"] == [] and o["on"] == 0
    assert not o["start"] and o["why"] == "Choose how loud it may play first." and not o["off"]
    assert 'aria-checked="true"' not in re.search(r'class="char-levels".*?</div>', o["html"], re.S).group(0)
    assert 'data-act="char-check"' not in o["html"]                    # no hookup to confirm before a level is chosen
    assert got["posts"] == []                                           # nor is anything sent
    # every level's sentences in view, for the wiring chosen
    said = [_words(x) for x in re.findall(r'class="char-level-words">(.*?)</span></button>', o["html"], re.S)]
    assert [x.replace(" ", "") for x in said] == [lv["covers"][wiring]["words"].replace(" ", "") for lv in char["sheet"]["levels"]]
    assert "is first checked with a quiet tone" in _words(o["html"])
    assert ("across each balanced pair" in o["html"]) is (wiring == "balanced")


def test_a_levels_ticks_and_key_are_its_own_and_clear_when_it_changes(app):  # noqa: F811
    got, char = _window(app, """
      act('char-level', { v: '10' }); out.ten = look(); tickAll(); out.ticked = look();
      act('char-level', { v: '16.5' }); out.top = look();
      act('char-level', { v: '10' }); out.back = look(); tickAll();
      act('char-level', { v: '0' }); out.zero = look(); tickAll(); out.zeroTicked = look();
      act('char-level', { v: '10' }); tickAll(); await act('char-start'); out.posts = posts;""")
    hk = {lv["dbv"]: lv["hookup"] for lv in char["sheet"]["levels"]}
    for name, lv, n in (("ten", 10.0, 3), ("top", 16.5, 3), ("back", 10.0, 3), ("zero", 0.0, 2)):
        g = got[name]
        assert g["level"] == lv and g["key"] == hk[lv]["key"] and g["ticks"] == [False] * n and not g["start"], name
        assert len(hk[lv]["checks"]) == n and g["on"] == 1 and not g["why"]
        for words in hk[lv]["checks"] + [hk[lv]["lead"]]:
            assert words.replace(" ", "") in _words(g["html"]).replace(" ", ""), words
    assert got["ticked"]["start"] and got["zeroTicked"]["start"]
    (path, body), = got["posts"]
    assert path == "/api/v1/analyzer/characterise" and body["level"] == 10
    assert body["confirm"] == {"key": hk[10.0]["key"], "checks": [True] * 3} and body["steps"][:3] == ["shorted", "loopback", "swap"]


def test_a_level_above_the_projects_limit_is_greyed_and_one_the_limit_falls_under_is_dropped(app):  # noqa: F811
    def quiet(c, ctl_):
        c.new_project("Limited", dut="device", device="A line stage")
        c.set(session={"ceiling": 10.0})
    got, _ = _window(app, """
      act('char-level', { v: '16.5' }); out.greyed = look();
      act('char-level', { v: '10' }); tickAll(); out.ten = look();
      QA.S.char.sheet.levels[1].enabled = false; out.dropped = look();                 // the limit lowered elsewhere meanwhile
      await act('char-start'); out.posts = posts;""", setup=quiet)
    g = got["greyed"]
    assert g["level"] is None and not g["start"] and g["why"]
    assert re.search(r'data-v="16.5"[^>]*disabled title="Above this project', g["html"])
    assert not re.search(r'data-v="(0|10)"[^>]*disabled', g["html"])
    assert "+16.5 dBV is above this project’s Generator level limit" in g["html"]
    assert got["ten"]["start"]
    d = got["dropped"]                                                     # none chosen: never another level in its place
    assert d["level"] is None and d["ticks"] == [] and not d["start"] and d["why"] and got["posts"] == []


OFF = """
  act('char-level', { v: '10' }); tickAll();
  act('char-tick', { key: '%(dac)s' }); out.off = look();                              // the DAC part unticked
  act('char-level', { v: '16.5' }); out.still = look();
  tickAll(); out.ready = look(); await act('char-start'); out.posts = posts;
  QA.S.ui.charSheet = null; await act('char-open', { wiring: W });
  act('char-level', { v: '0' }); tickAll(); act('char-tick', { key: '%(dac)s' }); out.zeroOff = look();
  act('char-tick', { key: '%(dac)s' }); out.again = look();                            // ticked again: asked for again
  ['%(dac)s', 'baseline', 'polarity'].forEach(function (k) { act('char-tick', { key: k }); }); out.none = look();
  act('char-tick', { key: 'rate-wait' }); out.wait = look();"""


@pytest.mark.parametrize("wiring", WIRINGS)
def test_where_nothing_plays_above_0_dbv_the_choice_is_off_with_0_dbvs_confirmation(app, wiring):  # noqa: F811
    got, char = _window(app, OFF % {"dac": wiring}, wiring)
    hk = char["sheet"]["levels"][0]["hookup"]
    for name in ("off", "still"):
        g = got[name]
        assert g["off"] == "The ticked parts play nothing above 0 dBV." and g["on"] == 0 and g["level"] is None, name
        assert g["html"].count('title="The ticked parts play nothing above 0 dBV."') == 3
        assert g["key"] == hk["key"] and g["ticks"] == [False, False] and not g["start"] and not g["why"]
    assert got["ready"]["start"]
    (_, body), = got["posts"]
    assert body["level"] == 0 and body["confirm"] == {"key": hk["key"], "checks": [True, True]}
    assert "loopback" not in body["steps"] and body["baseline"] == wiring
    assert got["zeroOff"]["ticks"] == [True, True]                         # the same level's confirmation, as before 0.54.0
    a = got["again"]
    assert a["level"] is None and a["ticks"] == [] and not a["start"] and a["why"] == "Choose how loud it may play first."
    assert got["none"]["off"] == "Nothing is ticked." and not got["none"]["start"]
    assert "Before the settling time is measured, the cabling is checked" in _words(got["wait"]["html"])
    assert "first checked with a quiet tone" not in _words(got["off"]["html"])
