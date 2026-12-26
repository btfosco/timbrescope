"""What each path check is held against, where that comes from a recording that may have lost frames (issue #11).

Every check here is made of real parts and run as in any run. Then one of the recordings is said to have lost frames. If the
check takes its full scale, its reference or its levels from that recording, it is not judged, and the reason says so. If it
does not, the check stands word for word as it was. dac.pathcheck.held_against gives the recordings; app.dacanalyse
(_lossy_checks) applies it to what the check gave, with the captures left out for a break in the stream too."""
from __future__ import annotations

import dataclasses
import importlib

import pytest

import tests.test_dac_aes17 as TA
import tests.test_dac_app_analyse as TP
from app import dacanalyse as DA
from app import engine as E
from dac import meas
from dac import native as N
from dac import pathcheck as PC
from dac import run as RUN
from dac import signals
from dac.meas import dsd as D
from dac.model import MeasInput, spec
from dac.sim.dac import SimulatedDac
from test_dac_pathcheck import FS_HI, TONE, _low_parts, _make, _part, _toggles, _tone
from conftest import run_native_dir

_DOP = importlib.import_module("test_fix_dac-pathcheck_dop")
_BROKEN = importlib.import_module("test_fix_app-dacanalyse_withheld")
native, streams = _DOP.native, _DOP.streams                # the DSD streams and the compiled modulator (skipped without it)
LAST = PC.LAST_CHECK
LOSSES = [{"frame": 4096, "frames": 3000, "cause": "stream", "estimated": True, "filled": False, "withinFrames": 1,
           "placeWithinFrames": 2048}]
GAIN = {"gainDbVfsByChannel": {"L": 6.0206, "R": 6.0206}, "gainBasisRange": 0,           # 2 V at full scale, by the gain
        "gainSource": {"part": "ladder:-40", "levelDbfs": -40.0, "inputRange": 0}}
NOW = {PC.LEVELS_NOW: {}}                                  # the levels in the record are this run's own


@pytest.fixture(scope="module", autouse=True)
def _native_dir():
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    yield
    mp.undo()
    N.reset()


def _inp(parts, record=None, dac=None, **kw):
    return MeasInput(parts=dict(parts), settings={"dac": {"bits": 24, "bandEdge": 20000.0, "notchQ": 3.0, **(dac or {})}, "mainsHz": 50.0,
                                                  "path": {"extL": 0.0, "extR": 0.0}}, record=dict(record or {}), **kw)


def _run(name, inp):
    return D.s11_lock(inp) if name == "dsd.s11_lock" else meas.run(name, inp)


def not_judged(name, inp, *lossy, sweep=None):
    """The parts named as the cause where the check is not judged, or [] where it stands as it was, to the letter. lossy: each
    recording that may have lost frames, a part's own or (part, "up" or "again"); LAST: the last DAC check's."""
    if LAST in lossy:
        inp = dataclasses.replace(inp, record=dict(inp.record, earlierLevelsLost=True))
    res = _run(name, inp)
    was, said = [pc.to_json() for pc in res.checks], res.summary
    assert len(was) == 1 and PC.NOT_MEASURED not in was[0]["detail"], was
    DA._lossy_checks(res, name, inp, [x if isinstance(x, tuple) else (x, "") for x in lossy if x != LAST], sweep)
    pc = res.checks[0]
    if pc.reason != PC.LOST:
        assert pc.to_json() == was[0] and res.summary == said
        return []
    why = PC.LOST_LEVELS_WORDS if pc.figures["lostIn"] == [LAST] else PC.LOST_WORDS
    assert pc.word == "not shown" and pc.detail == f"{why} {was[0]['detail']}" and why in res.summary, pc
    assert {k: v for k, v in pc.to_json()["figures"].items() if k != "lostIn"} == was[0]["figures"]          # as read
    return pc.figures["lostIn"]


# -- rate --------------------------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def rates():
    kw = {"fs": FS_HI, "seconds": 0.5}
    return {"ratecheck": _part("ratecheck", _make("ratecheck"), **kw), "t20": _part("t20", _tone(-20.0), **kw),
            "t0": _part("t0", _tone(0.0), **kw), "left": _part("left", _tone(-20.0, channels="L"), **kw),
            "right": _part("right", _tone(-20.0, channels="R"), **kw)}


def test_the_rate_is_held_against_the_first_tone_that_drives_the_channel(rates):
    both = _inp({n: rates[n] for n in ("ratecheck", "t20", "t0")})
    assert not_judged("path.rate", both, "t20") == ["t20"] and not_judged("path.rate", both, "ratecheck") == ["ratecheck"]
    assert not_judged("path.rate", both, "t0") == [] and not_judged("path.rate", both, ("t20", "up")) == []
    # a tone of each channel's own: both count; behind one that drives both, neither does
    own = _inp({n: rates[n] for n in ("ratecheck", "left", "right")})
    assert not_judged("path.rate", own, "left") == ["left"] and not_judged("path.rate", own, "right") == ["right"]
    beside = _inp({n: rates[n] for n in ("ratecheck", "left", "right", "t0")})
    assert not_judged("path.rate", beside, "left", "right") == [] and not_judged("path.rate", beside, "t0") == ["t0"]


def test_a_converting_players_rate_is_read_beside_the_first_reference_alone(rates):
    dac = {"source": "Test files", "player": "I play them", "conversion": PC.CONVERTED}
    own = _inp({n: rates[n] for n in ("ratecheck", "left", "right")}, dac=dac)
    assert not_judged("path.rate", own, "right") == [] and not_judged("path.rate", own, "left") == ["left"]


# -- level -------------------------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def tones():
    out = {n: TA._part(n, TA._sine(level=float(lv)), SimulatedDac(filter="sharp", noise_v=2e-6), fs=48000, rng=12)
           for n, lv in (("ladder:-40", -40), ("ladder:-10", -10), ("ladder:0", 0), ("t20", -20), ("t0", 0), ("t6", -6))}
    return out


def _earlier(v=2.0):
    by, on = {"L": v, "R": v}, {"L": 12, "R": 12, "": 12}
    return {"earlierL2V": by, "dacLevels": {"l1Dbfs": 0.0, "l2V": v, "l2VByChannel": by, "l2BasisRange": on}}


def _level(tones, *names, **record):
    return _inp({n: tones[n] for n in names}, record, dac={"fullScaleV": 2.0}, l1_dbfs=0.0)


def test_the_level_is_read_on_the_first_full_scale_tone(tones):
    inp = _level(tones, "ladder:-40", "ladder:-10", "ladder:0", "t20", "t0")
    assert not_judged("path.level", inp, "ladder:0") == ["ladder:0"]
    assert not_judged("path.level", inp, "t0", "t20", "ladder:-10", "ladder:-40") == []


def test_the_level_held_against_the_last_check_rests_on_the_whole_ladder_and_on_that_check(tones):
    inp = _level(tones, "ladder:-40", "ladder:-10", "ladder:0", "t20", "t0", **_earlier())
    for n in ("ladder:-40", "ladder:-10", "ladder:0", "t20", LAST):
        assert not_judged("path.level", inp, n) == [n]
    assert not_judged("path.level", inp, "t0") == []
    # without the -20 dBFS tone the gain is the lowest step's
    assert not_judged("path.level", _level(tones, "ladder:-40", "ladder:-10", "ladder:0", "t6", **_earlier()), "t6") == []


def test_the_level_of_a_run_with_no_ladder_is_read_on_its_tone_at_the_same_drive(tones):
    inp = _level(tones, "t0", "t6", **_earlier())
    assert not_judged("path.level", inp, "t0") == ["t0"] and not_judged("path.level", inp, LAST) == [LAST]
    assert not_judged("path.level", inp, "t6") == []
    assert set(not_judged("path.level", inp, "t0", LAST)) == {"t0", LAST}


def test_the_level_of_a_level_sweep_is_the_step_it_was_given(tones):
    """Out-of-band tests hand path.level the sweep's step at L1 as its t0 (app.dacanalyse._sweep_level)."""
    step = dataclasses.replace(tones["t0"], name="sweep0:997")
    inp = _inp({"sweep0:997": step, "zero": tones["t6"]}, dict(_earlier()), l1_dbfs=0.0)

    def lost(*lossy):
        res = DA._sweep_level(inp)
        given = dataclasses.replace(inp, record=dict(inp.record, **({"earlierLevelsLost": True} if LAST in lossy else {})))
        DA._lossy_checks(res, "path.level", given, [(n, "") for n in lossy if n != LAST], "sweep0:997")
        assert (res.checks[0].reason == PC.LOST) == ("lostIn" in res.checks[0].figures)
        return res.checks[0].figures.get("lostIn", [])
    assert lost("sweep0:997") == ["sweep0:997"] and lost(LAST) == [LAST] and lost("zero") == []


# -- the word length ---------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("rate, held", ((48000, True), (44100, False)))
def test_the_toggles_are_held_against_the_silence_only_where_a_usb_line_can_lie_there(rate, held):
    """A quarter of 48 kHz is 12 kHz, on the USB frame rate; a quarter of 44.1 kHz is not."""
    parts = {f"toggle:{k}": _part(f"toggle:{k}", _make("toggle", rate=rate, params={"n_bits": k}), seconds=0.3, fit="unity") for k in range(12, 17)}
    for n, z in (("zero", "codes"), ("zero:codes", "codes")):
        parts[n] = _part(n, _make("zero", rate=rate, dither="off", zero=z), seconds=0.3, fit="unity")
    inp = _inp(parts)
    assert not_judged("path.toggle", inp, "zero") == (["zero"] if held else [])
    assert not_judged("path.toggle", inp, "zero:codes") == (["zero:codes"] if held else [])
    assert not_judged("path.toggle", inp, "toggle:14") == ["toggle:14"] and not_judged("path.toggle", inp, ("zero", "up")) == []
    # from bit 13 on there is no first toggle to hold a USB line against, so the silence is not read
    assert not_judged("path.toggle", _inp({n: p for n, p in parts.items() if n != "toggle:12"}), "zero") == []


@pytest.fixture(scope="module")
def low():
    """The low-level signals of a clean path, on the 0 dBV range, and the tones a full scale can be read from."""
    out = _low_parts(None)
    for n, lv in (("ladder:-40", -40.0), ("ladder:0", 0.0), ("t0", 0.0), ("t20", -20.0), ("t6", -6.0)):
        out[n] = _part(n, _tone(lv), seconds=0.5)
    return out


@pytest.mark.parametrize("name, own", (("path.sublsb", ("sublsb",)), ("path.dither", ("n1", "sublsb"))))
def test_a_quiet_tone_is_held_against_the_part_its_full_scale_was_read_on(low, name, own):
    def inp(*names, record=None, **kw):
        return _inp({n: low[n] for n in (*own, *names)}, record, **kw)
    assert not_judged(name, inp("t20", "t0"), own[0]) == [own[0]]
    # this run's -20 dBFS tone, then the tone at full scale, then the others, in the order the check looks
    run = inp("t20", "t0", "ladder:0")
    assert not_judged(name, run, "t20") == ["t20"] and not_judged(name, run, "t0", "ladder:0") == []
    run = inp("ladder:0", "t0")
    assert not_judged(name, run, "ladder:0") == ["ladder:0"] and not_judged(name, run, "t0") == []
    run = inp("t0", "t6")
    assert not_judged(name, run, "t0") == ["t0"] and not_judged(name, run, "t6") == []
    # the gain this run's level check read, on the part the record names
    run = inp("ladder:-40", "ladder:0", "t20", "t0", record=dict(GAIN, **NOW))
    assert not_judged(name, run, "ladder:-40") == ["ladder:-40"] and not_judged(name, run, "t20", "t0", "ladder:0") == []
    # the last DAC check's gain: that check's recordings, and none of this run's
    run = inp("ladder:-40", "t20", "t0", record=GAIN)
    assert not_judged(name, run, LAST) == [LAST] and not_judged(name, run, "ladder:-40", "t20", "t0") == []
    # the last DAC check's levels in the record, and this run's tone used: they are not
    run = inp("t20", record={"l1Dbfs": 0.0})
    assert not_judged(name, run, LAST) == [] and not_judged(name, run, "t20", LAST) == ["t20"]
    # the last DAC check's L2
    run = inp("t0", record={"l2VByChannel": {"L": 2.0, "R": 2.0}, "l2BasisRange": {"L": 0, "R": 0, "": 0}}, l2_v=2.0, l1_dbfs=0.0)
    assert not_judged(name, run, LAST) == [LAST] and not_judged(name, run, "t0") == []


def test_the_dither_check_is_held_against_its_own_tone_where_it_has_one(low):
    parts = {n: low[n] for n in ("n1", "n", "lowbits:offset", "lowbits:plain", "sublsb", "t20")}
    assert not_judged("path.dither", _inp(parts), "t20") == []
    for n in ("n1", "n", "lowbits:offset", "lowbits:plain", "sublsb"):
        assert not_judged("path.dither", _inp(parts), n) == [n]
    assert not_judged("path.dither", _inp(parts, GAIN), LAST) == []


def test_the_dither_check_does_not_rest_on_a_gain_it_could_not_use(low):
    """A saved gain whose input range is not known is not used there (0.68.0), so its recordings cost nothing."""
    parts = {n: low[n] for n in ("n1", "sublsb")}
    assert not_judged("path.dither", _inp(parts, {k: v for k, v in GAIN.items() if k != "gainBasisRange"}), LAST) == []
    assert not_judged("path.sublsb", _inp(parts, {k: v for k, v in GAIN.items() if k != "gainBasisRange"}), LAST) == [LAST]


# -- the checks with nothing to be held against ------------------------------------------------------------------------------------

def test_left_and_right_and_de_emphasis_are_read_on_their_own_tones(rates):
    inp = _inp({**{n: rates[n] for n in ("left", "right", "t20", "t0")}, "pcm:t0": dataclasses.replace(rates["t0"], name="pcm:t0")}, GAIN)
    assert not_judged("path.channels", inp, "left") == ["left"] and not_judged("path.channels", inp, "right") == ["right"]
    assert not_judged("path.channels", inp, "pcm:t0", "t20", "t0", LAST) == []
    parts = {f"f:{f}:{lv}": _part(f"f:{f}:{lv}", _tone(float(lv), freq=float(f)), seconds=0.3) for f, lv in ((1000, -20), (5000, -20), (10000, -20), (5000, 0))}
    inp = _inp(dict(parts, t20=rates["t20"]), GAIN)
    assert not_judged("path.deemphasis", inp, "f:5000:-20") == ["f:5000:-20"]
    assert not_judged("path.deemphasis", inp, "f:5000:0", "t20", LAST) == []


# -- DoP ---------------------------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def dsd(streams):
    pl = _DOP.Player(_DOP._dac())
    out = {n: pl.part(n, streams[n]) for n in ("dsd:t20", "dsd:t0", "pcm:t0")}
    out["t20"] = pl.part("t20", signals.make(spec("sine", _DOP.CARRIER, bits=24, level=-20.0, freq=1000.0, dither="tpdf", seed=1)))
    return out


@pytest.mark.parametrize("name", ("path.dop", "dsd.s11_lock"))
def test_dop_is_held_against_the_full_scale_it_was_given(dsd, name):
    def inp(*names, record=None, **kw):
        return _inp({n: dsd[n] for n in names}, record, **kw)
    gain = dict(GAIN, gainBasisRange=12)
    run = inp("dsd:t20", "dsd:t0", "pcm:t0", "t20", record=gain)
    for n in ("dsd:t20", "dsd:t0", "pcm:t0"):                            # the tone judged, the one looked at for lock, full scale
        assert not_judged(name, run, n) == [n]
    assert not_judged(name, run, "t20") == not_judged(name, run, LAST) == not_judged(name, run, ("pcm:t0", "up")) == []
    # no PCM at full scale on the same stream: the last check's gain, else this run's own tone
    run = inp("dsd:t20", "t20", record=gain)
    assert not_judged(name, run, LAST) == [LAST] and not_judged(name, run, "t20") == []
    run = inp("dsd:t20", "t20")
    assert not_judged(name, run, "t20") == ["t20"] and not_judged(name, run, LAST) == []
    # its L2 where L1 is full scale comes before its gain, and is as much that check's
    run = inp("dsd:t20", "t20", record=dict(gain, l2VByChannel={"L": 2.0, "R": 2.0}, l2BasisRange={"L": 12, "R": 12, "": 12}), l2_v=2.0, l1_dbfs=0.0)
    assert not_judged(name, run, LAST) == [LAST] and not_judged(name, run, "t20") == []


def test_a_full_scale_as_entered_is_no_recordings(dsd):
    run = _inp({"dsd:t20": dsd["dsd:t20"], "t20": dsd["t20"]}, dac={"fullScaleV": 2.0})
    assert not_judged("path.dop", run, "t20", LAST) == []


@pytest.mark.parametrize("name", ("path.dop", "dsd.s11_lock"))
def test_dop_reads_the_further_captures_it_names(dsd, name):
    further = dataclasses.replace(dsd["dsd:t20"], up=dsd["dsd:t20"], again=dsd["dsd:t20"])
    run = _inp({"dsd:t20": further, "pcm:t0": dsd["pcm:t0"]})
    looked = _run(name, run).checks[0].figures["lockLookedAtFurther"]
    assert looked == ["dsd:t20 one range up", "dsd:t20 read again"]
    for which in ("up", "again"):
        assert not_judged(name, run, ("dsd:t20", which)) == ["dsd:t20"]


# -- a whole run -------------------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def run(tmp_path_factory):
    b = TP.Bench(tmp_path_factory.mktemp("held"), fs=96000)
    try:
        raw = TP.make_raw(b, "dac", TP._dac_plans(0.5))
    finally:
        b.close()
    DA.clear_cache()
    return raw, DA.analyse(raw, TP.settings())


def _lost(raw, *names, **meta):
    """The saved run with those parts' own recordings said to have lost frames."""
    parts = [dict(p, meta=dict(p["meta"], losses=LOSSES)) if p["name"] in names else p for p in raw.meta["parts"]]
    DA.clear_cache()
    res = DA.analyse(E.Raw(raw.meas, raw.fs, raw.arrays, {**raw.meta, "parts": parts, **meta}), TP.settings())
    return res, {p["name"]: p for p in res["dac"]["paths"]}


def test_a_whole_run_leaves_out_what_the_loss_touches_and_nothing_else(run):
    raw, res0 = run
    was = {p["name"]: p for p in res0["dac"]["paths"]}
    for lossy, gone in (("t20", {"rate"}), ("ladder:-3", set()), ("ladder:0", {"level"}), ("right", {"channels"})):
        res, now = _lost(raw, lossy)
        assert {n for n in now if n != "continuity" and now[n].get("reason") == PC.LOST} == gone, lossy
        assert {n: p for n, p in now.items() if n not in gone | {"continuity"}} == {n: p for n, p in was.items() if n not in gone | {"continuity"}}
        assert now["continuity"]["reasons"][lossy] == PC.LOST and was["continuity"]["word"] == "confirmed"
        assert res["dac"]["record"].get("levelsLostIn") == (None if lossy == "right" else [lossy])


def test_the_run_after_a_check_with_a_loss_says_so_and_holds_nothing_against_its_levels(run):
    raw, res0 = run
    rec = res0["dac"]["record"]
    keys = ("l1Dbfs", "l2V", "l2VByChannel", "l2BasisRange", "gainDbVfs", "gainDbVfsByChannel", *DA.GAIN_READ_KEYS)
    levels = {k: rec[k] for k in keys}
    res, now = _lost(raw, **levels)
    assert now["level"]["word"] == "confirmed" and "earlierLevelsLost" not in res["dac"]["record"]
    res, now = _lost(raw, **levels, levelsLost=True)
    assert (now["level"]["word"], now["level"]["reason"], now["level"]["figures"]["lostIn"]) == ("not shown", PC.LOST, [LAST])
    assert res["dac"]["record"]["earlierLevelsLost"] is True and all(res["dac"]["record"]["dacLevels"][k] == rec[k] for k in DA.GAIN_READ_KEYS)
    assert now["rate"]["word"] == "confirmed"
    res, now = _lost(raw, "ladder:-3", **levels)
    assert now["level"]["figures"]["lostIn"] == ["ladder:-3"]


def test_what_is_read_again_without_a_broken_capture_is_held_to_the_same_rule(run):
    """A slip of the stream in one capture and lost frames in another: the checks made without the first are looked at too."""
    raw, _ = run
    res, now = _lost(_BROKEN._planted(raw, "ladder:-3"), "t20")
    assert res["dac"]["record"]["broken"][0]["part"] == "ladder:-3"
    assert (now["rate"]["word"], now["rate"]["reason"]) == ("not shown", PC.LOST) and now["channels"]["word"] == "confirmed"
    # the capture that lost frames shows no slip of the stream's, whatever its blocks say
    res, now = _lost(_BROKEN._planted(raw, "ladder:-3"), "ladder:-3")
    assert "broken" not in res["dac"]["record"] and now["continuity"]["reasons"]["ladder:-3"] == PC.LOST
