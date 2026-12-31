"""A DSD stream whose 28-bit windows pass the largest modulation level of [SA-CD Part 2 D.3.1], 20/28, is still played
(the renderer flags it, limitsOk.peakModulation false, and does not refuse it), and every reading that rests on it says
so as a departure, in plain words with the largest window found; the record carries that figure. A stream within the
limit shows nothing new.

The procedures' arithmetic is driven by planted readings where a capture would be needed (as
tests/test_fix_dac-meas-dsd_highest.py does); the streams are DsdStream objects whose figures are planted, and one is
rendered by dac.dsd.render at +3.10 dB SA-CD with the high-level profile (skipped without a C compiler)."""
import dataclasses
import importlib
import math
from types import SimpleNamespace

import numpy as np
import pytest

from conftest import need_native, run_native_dir

from dac import model as M
from dac.meas import dsd as D
from dac.model import MeasInput, Reading

DSD64 = 2822400


def _stream(peak_n, ok=None, whole_n=None, kind="sine", level=0.0):
    """A DsdStream with planted figures: its largest window peak_n/28 in the signal, whole_n/28 over the whole stream
    (lead and tail with it); ok as the renderer sets it (20/28 or under), unless given."""
    whole_n = peak_n if whole_n is None else whole_n
    ok = (max(peak_n, whole_n) <= 20) if ok is None else ok
    sp = M.spec(kind, DSD64, bits=1, fmt="dsd", level=level, freq=1000.0 if kind == "sine" else None,
                profile="high-level", seed=1)
    ch = {"bandsDb": {"20-50k": -60.0, "50-100k": -40.0, "100k-half": -10.0},
          "halfRateLine": {"hz": None, "db": None, "seen": False, "underDb": -50.0},
          "quarterRateLine": {"hz": None, "db": None, "seen": False, "underDb": -60.0},
          "peakModulation": peak_n / 28.0}
    figs = {"peakModulation": peak_n / 28.0, "peakModulationWhole": whole_n / 28.0,
            "limitsOk": {"peakModulation": bool(ok), "longTerm": True, "hf40to100": True},
            "channels": {"L": dict(ch), "R": dict(ch)}, "profile": {"highestDbSacd": 3.1}}
    return M.DsdStream(spec=sp, profile="high-level", rate=DSD64, bits=np.zeros((56, 2), dtype=np.uint8), lead=0,
                       tail=0, period=0, lines=(), counts={"clips": [0, 0], "overloads": 0}, figures=figs,
                       digest="x")


def _part(name, stream):
    return SimpleNamespace(name=name, spec=stream.spec, sent=stream)


def _peak_deps(r):
    """The reading's departures for a stream over the limit: none or one, never two."""
    got = [d for d in r.departures if d.startswith(D.PEAK_WHAT)]
    assert len(got) <= 1, (r.key, got)
    return got


# ---- the words ---------------------------------------------------------------------------------------------------------

def test_the_departure_gives_the_largest_window_found_in_plain_words():
    over = _part("dsd:lvl:3.1", _stream(22))
    w = D._over_peak(over)
    # 22/28 of full modulation as a sine's peak: 20 lg (22 / 28 / 0.5) = +3.93 dB SA-CD; the limit's 20/28 +3.10
    assert w is not None and w.startswith("the Scarlet Book's limit on peak modulation: ")
    assert "22/28 of full modulation (+3.93 dB SA-CD)" in w and "20/28 (+3.1 dB SA-CD)" in w
    assert "dsd:lvl:3.1" in w
    # a sentence for the window: no clause number in it
    assert "D.3" not in w and "SB " not in w
    # the largest window over the whole stream counts where it is the larger (the lead, the fades)
    w2 = D._over_peak(_part("dsd:lvl:3.1", _stream(20, ok=False, whole_n=24)))
    assert "24/28" in w2
    # within the limit: nothing
    assert D._over_peak(_part("dsd:t0", _stream(16))) is None
    assert D._over_peak(_part("dsd:lvl:3.1", _stream(20))) is None


def test_a_reading_on_several_streams_says_it_once():
    """One sentence, naming the streams over the limit only (each once) and the largest window of them all."""
    a, b, c = _part("dsd:lvl:3.1", _stream(24)), _part("dsd:lvl:3", _stream(22)), _part("dsd:t0", _stream(16))
    w = D._over_peak(c, b, a, b, None)
    assert "dsd:lvl:3 and dsd:lvl:3.1 reach up to 24/28 " in w and "dsd:t0" not in w and "22/28" not in w


# ---- S2: each level's readings rest on that level's stream, the highest usable level on those it was found from -------

class _Notch:
    def describe(self):
        return "notch at the tone"


def _s2(monkeypatch, plant, over_at):
    """plant {level: (THD+N dB, compression dB)} for both channels; the stream at over_at passes 20/28 (22/28)."""
    parts = {f"dsd:lvl:{D._key_num(lvl)}": _part(f"dsd:lvl:{D._key_num(lvl)}",
                                                 _stream(22 if lvl == over_at else 16, level=lvl))
             for lvl in plant}
    by_part = {id(p): D._level(n) for n, p in parts.items()}

    def thdn(inp, part, ch):
        lvl = by_part[id(part)]
        t_db, comp = plant[lvl]
        amp = math.sqrt(2.0) * 10.0 ** ((lvl + comp) / 20.0)
        return {"tone": SimpleNamespace(amp_v=amp), "res": 10.0 ** (t_db / 10.0), "total": 1.0, "stream": None,
                "analyzer": None, "edge": 20000.0, "notch": _Notch()}

    monkeypatch.setattr(D, "_dsd_parts", lambda inp: parts)
    monkeypatch.setattr(D, "_thdn", thdn)
    monkeypatch.setattr(D, "_sacd_v", lambda inp, ch: (1.0, "planted"))
    monkeypatch.setattr(D, "_sacd_part", lambda inp, ch: parts["dsd:lvl:0"])      # 0 dB SA-CD, as _SACD_PARTS has it
    return D.s2_highest(MeasInput(parts=parts, settings={}))


def test_the_same_signals_give_the_same_entry_in_whatever_order_they_came():
    """Two readings that rest on the same streams over the limit name them in one order (by name, a number by its
    value), so a record lists their departure once and not twice with the names turned round."""
    def over(name, n):
        return D._EarlierStream(name, {"limitsOk": {"peakModulation": False}, "peakModulation": n / 28,
                                       "peakModulationWhole": n / 28})
    a, b, c = over("dsd:lvl:3", 22), over("dsd:lvl:3.1", 24), over("dsd:lvl:10", 26)
    assert D._over_peak(a, b) == D._over_peak(b, a)
    assert "the test signals dsd:lvl:3 and dsd:lvl:3.1 reach" in D._over_peak(b, a)
    assert "the test signals dsd:lvl:3, dsd:lvl:3.1 and dsd:lvl:10 reach" in D._over_peak(c, b, a)


def test_s2_the_readings_at_a_level_over_the_limit_carry_the_departure(monkeypatch):
    plant = {-20.0: (-90.0, 0.0), 0.0: (-90.0, 0.0), D.TOP_DB_SACD: (-90.0, 0.0)}
    res = _s2(monkeypatch, plant, D.TOP_DB_SACD)
    top = D._key_num(D.TOP_DB_SACD)
    for ch in ("L", "R"):
        for key in (f"thdnLevel:{top}", f"compression:{top}"):
            r = res.reading(key, ch)
            assert r is not None and _peak_deps(r), (key, ch, r.departures if r else None)
            assert "22/28" in _peak_deps(r)[0]
        for lvl in ("-20", "0"):
            for key in (f"thdnLevel:{lvl}", f"compression:{lvl}"):
                assert not _peak_deps(res.reading(key, ch)), (key, ch)
        # neither criterion reached: the highest usable level is the top level played, which passed the limit
        assert _peak_deps(res.reading("dsdHighest", ch))
    # the figure in the record
    rec = res.record["streams"][f"dsd:lvl:{top}"]["figures"]
    assert rec["peakModulationWhole"] == pytest.approx(22 / 28)
    assert rec["limitsOk"]["peakModulation"] is False


def test_s2_a_level_found_below_the_stream_over_the_limit_does_not_rest_on_it(monkeypatch):
    """THD+N reaches -40 dB between -20 and 0 dB SA-CD: the level found rests on those two streams, not the top one."""
    plant = {-20.0: (-90.0, 0.0), 0.0: (-30.0, 0.0), D.TOP_DB_SACD: (-20.0, 0.0)}
    res = _s2(monkeypatch, plant, D.TOP_DB_SACD)
    for ch in ("L", "R"):
        hi = res.reading("dsdHighest", ch)
        assert hi.value < 0.0 and hi.bound is None
        assert not _peak_deps(hi)
        assert _peak_deps(res.reading(f"thdnLevel:{D._key_num(D.TOP_DB_SACD)}", ch))


def test_s2_streams_within_the_limit_show_nothing_new(monkeypatch):
    plant = {-20.0: (-90.0, 0.0), 0.0: (-90.0, 0.0), D.TOP_DB_SACD: (-90.0, 0.0)}
    res = _s2(monkeypatch, plant, over_at=None)
    assert not any(_peak_deps(r) for r in res.readings)


def test_s2_what_rests_on_the_output_at_0_db_carries_that_streams_departure(monkeypatch):
    """The compression at every level, and the highest level found with it, are read against the output at 0 dB SA-CD:
    where that stream is the one over the limit they rest on it too; the other levels' THD+N does not."""
    plant = {-20.0: (-90.0, 0.0), 0.0: (-90.0, 0.0), D.TOP_DB_SACD: (-90.0, 0.0)}
    res = _s2(monkeypatch, plant, 0.0)
    for ch in ("L", "R"):
        for lvl in ("-20", "0", D._key_num(D.TOP_DB_SACD)):
            assert _peak_deps(res.reading(f"compression:{lvl}", ch)), (lvl, ch)
        assert not _peak_deps(res.reading("thdnLevel:-20", ch)) and _peak_deps(res.reading("thdnLevel:0", ch))
        hi = _peak_deps(res.reading("dsdHighest", ch))
        assert len(hi) == 1 and "dsd:lvl:0 reaches" in hi[0]


def test_a_dash_departs_from_nothing():
    """A reading shown as a dash holds no figure that could rest on the stream [design 0, rule 2]."""
    rs = [M.dash("a", "A", "dB", "nothing was read"), Reading("b", "B", 1.0, "dB")]
    D._peak_marked(rs, 0, [_part("dsd:lvl:3.1", _stream(22))])
    assert rs[0].departures == () and len(_peak_deps(rs[1])) == 1


# ---- S3: only the part over the limit ----------------------------------------------------------------------------------

def test_s3_only_the_readings_of_the_part_over_the_limit_carry_it(monkeypatch):
    parts = {"dsd:t0": _part("dsd:t0", _stream(22)), "dsd:t20": _part("dsd:t20", _stream(6, level=-20.0))}

    def thdn_reading(inp, part, ch, key, label):
        r = Reading(key, label, -100.0, "dB", channel=ch)
        return [r, Reading(key + "Sent", label, -110.0, "dB", channel=ch)]

    def harmonics(inp, part, ch, suffix=""):
        return [Reading(f"h2{suffix}", "Harmonic 2", -120.0, "dBc", channel=ch)]

    monkeypatch.setattr(D, "_thdn_reading", thdn_reading)
    monkeypatch.setattr(D, "_harmonics", harmonics)
    res = D.s3_thdn(MeasInput(parts=parts, settings={}))
    for ch in ("L", "R"):
        for key in ("thdn", "thdnSent", "h2"):
            assert _peak_deps(res.reading(key, ch)), key
        for key in ("thdnLevel:-20", "thdnLevel:-20Sent", "h2:-20"):
            assert not _peak_deps(res.reading(key, ch)), key


# ---- every procedure, on parts played to a simulated DAC ----------------------------------------------------------------

_MEAS = importlib.import_module("test_dac_dsd_meas")
_native, streams, clean = _MEAS.native, _MEAS.streams, _MEAS.clean          # that module's fixtures
NAMES = ("dsd:t0", "dsd:t20", "dsd:t60", "dsd:zero", "dsd:silence", "dsd:pol", "pcm:t0")


def _flagged(part):
    """The part with its stream's figures as the renderer gives them for one whose largest window is 22/28."""
    sent = part.sent
    figs = dict(sent.figures, peakModulation=22 / 28, peakModulationWhole=22 / 28,
                limitsOk=dict(sent.figures["limitsOk"], peakModulation=False))
    return dataclasses.replace(part, sent=dataclasses.replace(sent, figures=figs))


def _marked(clean, over):
    """{procedure: (keys of the figures that say so, keys of those that do not)} on the left channel, with the named
    streams over the limit."""
    parts = {n: _flagged(clean[n]) if n in over else clean[n] for n in NAMES}
    out = {}
    for proc in _MEAS.PROCEDURES:
        res = getattr(D, proc)(_MEAS._inp(parts))
        rs = [r for r in res.readings if r.channel in ("L", "") and not r.is_dash]
        assert not any(_peak_deps(r) for r in res.readings if r.is_dash), proc
        out[proc] = ({r.key for r in rs if _peak_deps(r)}, {r.key for r in rs if not _peak_deps(r)})
    return out


def test_what_is_relative_to_the_output_at_0_db_rests_on_that_stream(clean):
    got = _marked(clean, ("dsd:t0",))
    assert got["s1_reference"][0] == {"sacdV", "sacdDbv", "dsdOffsetDb"}
    yes, no = got["s3_thdn"]
    assert {"thdn", "thdnSent", "h2", "h3"} <= yes and {"thdnLevel:-20", "thdnLevel:-60", "h2:-20"} <= no
    yes, no = got["s4_dynamic_range"]
    # the dynamic range is that output over the noise; the stream's own noise is put in that output's volts, and the idle
    # noise's standing is held against it
    assert {"dynamicRange", "idleNoise", "idleNoiseSent"} <= yes and {"dynamicRangeSent", "idleNoiseSilence"} <= no
    yes, no = got["s5_ultrasonic"]
    assert {"ultra20to50k", "ultra20to50k:tone", "ultra20to50k:toneSent"} <= yes and {"ultra20to50kSent"} <= no
    assert got["s6_filter"][0] and not got["s6_filter"][1]                  # against 1 kHz's gain, read on dsd:t0
    assert not got["s9_polarity"][0] and not got["s14_low_level"][0]
    assert not got["s11_lock"][0]                                           # judged on the quieter tone
    assert "ultraAtInput:dsd:t0" in got["s12_lowpass"][0] and "ultraAtInput:dsd:t20" in got["s12_lowpass"][1]
    yes, no = got["s10_rates"]
    assert {k.split(":")[-1] for k in yes} == {"sacdV", "thdn", "dynamicRange", "idleNoise", "ultra40to100k"}, yes


def test_the_streams_read_by_one_procedure_each(clean):
    got = _marked(clean, ("dsd:pol", "dsd:t20"))
    assert got["s9_polarity"][0] == {"dsdPolarity"}
    assert "dopLock" in got["s11_lock"][0] and "pcmAfterDsd" in got["s11_lock"][1]
    assert not got["s1_reference"][0] and "thdnLevel:-20" in got["s3_thdn"][0]
    assert {"h2:-20", "h3:-20"} <= got["s14_low_level"][0] and {"h2:-60"} <= got["s14_low_level"][1]


def test_streams_within_the_limit_add_nothing_to_any_procedure(clean):
    assert not any(yes for yes, _ in _marked(clean, ()).values())


# ---- S15: the stream's own figures ---------------------------------------------------------------------------------------

def test_s15_the_stream_over_the_limit_says_so_and_the_other_does_not():
    parts = {"dsd:lvl:3.1": _part("dsd:lvl:3.1", _stream(22)), "dsd:t0": _part("dsd:t0", _stream(16))}
    res = D.s15_above_band(MeasInput(parts=parts, settings={}))
    over = [r for r in res.readings if "dsd:lvl:3.1" in r.key]
    within = [r for r in res.readings if "dsd:t0" in r.key]
    assert over and within
    assert all(_peak_deps(r) for r in over if not r.is_dash) and any(not r.is_dash for r in over)
    assert not any(_peak_deps(r) for r in within)


# ---- a stream the renderer made: +3.10 dB SA-CD with the high-level profile -------------------------------------------

@pytest.fixture(scope="module")
def native(tmp_path_factory):
    import dac.native as N
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    try:
        need_native("the compiled DSD modulator")
    except BaseException:
        mp.undo()
        raise
    yield
    N.reset()
    mp.undo()


def test_a_rendered_stream_at_the_formats_top_is_played_flagged_and_read_with_the_departure(native):
    from dac.dsd.render import render
    s = render(M.spec("sine", DSD64, bits=1, fmt="dsd", level=D.TOP_DB_SACD, freq=1000.0, profile="high-level",
                      seed=1), seconds=0.3)
    assert s.figures["limitsOk"]["peakModulation"] is False          # issued and flagged, not refused
    n = round(max(s.figures["peakModulation"], s.figures["peakModulationWhole"]) * 28)
    assert n > 20
    res = D.s15_above_band(MeasInput(parts={"dsd:lvl:3.1": _part("dsd:lvl:3.1", s)}, settings={}))
    assert res.readings and all(_peak_deps(r) for r in res.readings if not r.is_dash)
    assert f"{n}/28" in _peak_deps(next(r for r in res.readings if not r.is_dash))[0]
    assert res.record["streams"]["dsd:lvl:3.1"]["figures"]["peakModulationWhole"] == pytest.approx(n / 28)


def test_a_rendered_stream_within_the_limit_is_read_with_nothing_new(native):
    """The control: the same profile at 0 dB SA-CD holds every window of 28 bits within 20/28."""
    from dac.dsd.render import render
    s = render(M.spec("sine", DSD64, bits=1, fmt="dsd", level=0.0, freq=1000.0, profile="high-level", seed=1),
               seconds=0.3)
    assert s.figures["limitsOk"]["peakModulation"] is True
    res = D.s15_above_band(MeasInput(parts={"dsd:t0": _part("dsd:t0", s)}, settings={}))
    assert res.readings and not any(r.departures for r in res.readings)
