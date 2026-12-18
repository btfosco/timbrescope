"""The inputs that don't play (0.42.0, app.idle). With one channel playing, an input whose channel doesn't play can be fed
more than the playing one (IN R across both legs of the left output; a +20 dB preamp entered before it; 6 dB more gain
to it that the settings aren't told of). 0.41.0 raised a level from the probe by the playing input alone, and the
driver's own stop came after the block that passed the line. Each place that raises a level now holds that input to
the line first, by what it read at the level played last; nothing 0.41.0 refused plays, and with the holds off every
run plays as 0.41.0 played it.

Simulated analyzer only."""
import math
import types

import numpy as np
import pytest

from app import engine as E
from app import idle as I
from tests.idle_bench import GAIN_DB, HOOKUPS, bench, dbv, holds, loudest, said

PROBE_WORDS = "Nothing louder than the probe was played."
SAID = "OUT R is off, but the signal still reaches IN R"

DRIVEN = {
    "thd": lambda v: {"drive": "Output volts", "outV": v, "fft": 8192, "avg": 1, "range": "Auto", "xtalk": "Off"},
    "fr": lambda v: {"drive": "Output volts", "outV": v, "method": "Chirp", "len": 65536, "range": "Auto"},
    "tvf": lambda v: {"drive": "Output volts", "outV": v, "pts": "Custom", "list": "100, 1k, 10k", "fft": 8192, "range": "Auto",
                      "floor": "Off"},
    "zout": lambda v: {"drive": "Output volts", "outV": v, "fft": 8192, "pts": "ISO", "range": "Auto"},
    "zin": lambda v: {"drive": "Output volts", "outV": v, "fft": 8192, "pts": "ISO", "range": "Auto", "side": "Input"},
}
CAREFUL = lambda v: dict(DRIVEN["tvf"](v), approach="Careful")              # noqa: E731
TVL = lambda v, **kw: dict({"drive": "Output volts", "fromV": 1.0, "toV": v, "step": 2.0, "fft": 8192, "range": "Auto",  # noqa: E731
                            "floor": "Off", "stopAt": "Off"}, **kw)
IMD = lambda v, **kw: dict({"drive": "Output volts", "fromV": 1.0, "toV": v, "outV": v, "step": 2.0, "mode": "Sweep",  # noqa: E731
                            "std": "SMPTE", "fft": 32768, "range": "Auto", "stopAt": "Off"}, **kw)


def run(qa, s, meas):
    return E.ACQUIRE["zout" if meas == "zin" else meas](E.Ctx(qa, s, pause=lambda text, info: None))


def r_peak(qa) -> float:
    return qa.reach_summary()["R"]["peakV"]


# -- the level set from the probe: Level & distortion, Frequency response, Stepped frequency sweep, Output impedance --------

@pytest.mark.parametrize("hookup", sorted(HOOKUPS))
@pytest.mark.parametrize("meas", sorted(DRIVEN))
def test_the_level_set_from_the_probe_is_held(meas, hookup):
    """IN R would take 56.6 V peak at the level set: refused before the trim plays, naming IN R and the figure, with
    nothing louder than the probe played and the gain read kept."""
    hi = HOOKUPS[hookup][3]
    qa, s, played = bench(hookup, "zout" if meas == "zin" else meas, DRIVEN[meas](hi))
    with pytest.raises(E.MeasureError) as e:
        run(qa, s, meas)
    c, v = said(e.value)
    assert c == "R" and 56.5 < v < 58.5, str(e.value)
    assert str(e.value).startswith(f"{hi:g} V RMS at the device's output would put about ")
    assert "The limit is 40 V peak. " + SAID + "." in str(e.value) and str(e.value).endswith(PROBE_WORDS)
    assert loudest(played) <= dbv(hi) - GAIN_DB - 39.9                       # the probe only
    assert qa.input_over is None and r_peak(qa) < 1.0
    assert getattr(e.value, "probe", None) and e.value.probe["gainDb"]


def test_the_probe_s_next_rung_is_held():
    """The playing input hears nothing yet at the first rung (60 dB less gain to it), so the probe would climb 20 dB; IN R,
    behind 60 dB more, takes 14 V peak there and would take 141 V at the next rung: the ladder stops where it is, and the
    level set from it is refused. Nothing louder than the first rung played."""
    from tests.idle_bench import Bench
    from qa403 import QA403
    from app import settings as ST
    fake = Bench({"IN L": -70.0, "IN R": 60.0}, wiring={"IN L": "OUT L", "IN R": "OUT L"}, dut_gain_db=GAIN_DB)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    s = ST.validate_patch(ST.defaults(), {"path": {"chan": "Left", "mode": "Unbalanced"}, "thd": DRIVEN["thd"](1.0)})
    E.set_bench(qa, s)
    qa.arm(E.arm_dbv("thd", s), output="unbalanced", channels="L")
    levels = []
    real = qa.record

    def record(n, *a, **kw):
        levels.append(kw.get("tone_dbv"))
        return real(n, *a, **kw)
    qa.record = record
    with pytest.raises(E.MeasureError):
        run(qa, s, "thd")
    assert max(v for v in levels if v is not None) == pytest.approx(E.probe_level(0.0, E.PROBE_RUNGS_DB[0]))
    assert qa.input_over is None and 13 < r_peak(qa) < 15


def test_without_the_holds_the_same_hookup_passes_the_line(monkeypatch):
    """What the hold stops: as 0.41.0, the trim plays the level and IN R reads past the line."""
    holds(monkeypatch, False)
    qa, s, played = bench("bridged", "thd", DRIVEN["thd"](20.0))
    with pytest.raises(E.MeasureError):
        run(qa, s, "thd")
    assert r_peak(qa) > 40.0


@pytest.mark.parametrize("hookup", sorted(HOOKUPS))
def test_each_move_of_the_careful_approach_is_held(hookup):
    """Careful climbs from the probe in moves of 1 dB at most: refused at the first move that would pass the line, IN R
    under the line throughout."""
    qa, s, played = bench(hookup, "tvf", CAREFUL(HOOKUPS[hookup][3]))
    with pytest.raises(E.MeasureError, match="coming up to it at") as e:
        run(qa, s, "tvf")
    c, v = said(e.value)
    assert c == "R" and v > 40.0 and SAID in str(e.value)
    assert qa.input_over is None and r_peak(qa) < 40.0


@pytest.mark.parametrize("what", ["careful", "tvl", "imd"])
def test_a_small_rise_plays_up_to_the_line(what):
    """What the input read besides the signal is counted once, not with the signal's part again: a 1 dB move plays until
    IN R reads more than 40 V / 1.12 (35.7 V), a 2 dB step until it reads more than 40 V / 1.26 (31.8 V); the next
    would pass the line, and is held."""
    meas, group, rise = {"careful": ("tvf", CAREFUL(20.0), 1.0), "tvl": ("tvl", TVL(20.0), 2.0),
                         "imd": ("imd", IMD(20.0), 2.0)}[what]
    qa, s, played = bench("bridged", meas, group)
    try:
        raw = run(qa, s, meas)
        stop = raw.meta["stopped"]
    except E.MeasureError as e:
        stop = str(e)
    c, v = said(stop)
    assert c == "R" and v > 40.0 and qa.input_over is None
    assert 40.0 / 10 ** (rise / 20) - 0.5 < r_peak(qa) <= 40.0


def test_a_correction_up_the_trim_would_make_is_held_by_what_the_input_read(monkeypatch):
    """The probe's gain reads 3.5 dB high, so the trim plays short of 20 V and corrects up: the correction is held by
    what IN R read at the trim's own level (37.8 V), not by the probe; 0.41.0 corrected up to 42.4 V on IN R."""
    real = E.probe_gain

    def probe(ctx, *a, **kw):
        pr = real(ctx, *a, **kw)
        pr["gainDb"] = {c: g + 3.5 for c, g in pr["gainDb"].items()}
        return pr
    monkeypatch.setattr(E, "probe_gain", probe)
    qa, s, played = bench("bridged", "thd", DRIVEN["thd"](20.0))
    with pytest.raises(E.MeasureError, match="reached at") as e:
        run(qa, s, "thd")
    c, v = said(e.value)
    assert c == "R" and v > 40.0 and "dBV from the generator was played." in str(e.value)
    assert qa.input_over is None and 37 < r_peak(qa) < 38.5
    holds(monkeypatch, False)
    qa, s, played = bench("bridged", "thd", DRIVEN["thd"](20.0))
    with pytest.raises(Exception):
        run(qa, s, "thd")
    assert r_peak(qa) > 40.0                                                    # as 0.41.0: past the line


def test_the_inverse_riaa_curve_s_loudest_end_is_held():
    """Set at 1 kHz within the line (5.7 V peak on IN R), the curve then plays about 20 dB louder at the top of the band:
    refused before the sweep plays, by what IN R read as the level was set."""
    group = {"drive": "Output volts", "outV": 2.0, "method": "Stepped", "range": "Auto", "emph": "RIAA inv"}
    qa, s, played = bench("bridged", "fr", group)
    with pytest.raises(E.MeasureError, match="shaped by the inverse RIAA curve") as e:
        run(qa, s, "fr")
    c, v = said(e.value)
    assert c == "R" and v > 40.0 and str(e.value).endswith("Nothing louder than the level set at 1 kHz was played.")
    assert qa.input_over is None and r_peak(qa) < 6.0


# -- a stepped level sweep: every acquisition, under both drives -----------------------------------------------------------

@pytest.mark.parametrize("hookup", sorted(HOOKUPS))
def test_a_level_sweep_ends_before_the_step_that_would_pass_the_line(hookup):
    """Set at the output from 1 V up: the sweep ends before a step held for IN R, says so as its own stop at a level,
    keeps what it measured, and IN R never passes the line."""
    qa, s, played = bench(hookup, "tvl", TVL(HOOKUPS[hookup][3]))
    raw = run(qa, s, "tvl")
    stop = raw.meta["stopped"]
    assert "would put about" in stop and SAID in stop and raw.meta["stop_reason"] == "level"
    assert raw.meta["steps"] and qa.input_over is None and r_peak(qa) <= 40.0


def test_a_level_sweep_at_the_generator_is_held_from_its_second_acquisition():
    """At generator levels (no probe): the first step plays unheld (said in docs/api.md), and every one after it is held."""
    group = {"drive": "Generator", "from": -40.0, "to": -10.0, "step": 2.0, "fft": 8192, "range": "Auto", "floor": "Off", "stopAt": "Off"}
    qa, s, played = bench("bridged", "tvl", group)
    raw = run(qa, s, "tvl")
    assert "would put about" in raw.meta["stopped"] and qa.input_over is None and r_peak(qa) <= 40.0
    assert len(raw.meta["steps"]) > 3


def test_a_level_sweep_with_16_averages_reads_the_tone_where_it_was_played():
    """16 averages record 16 blocks at once, the tone centred for one: read at the frequency played, the hold sees the
    tone (it would read noise 5 bins off) and ends the sweep before the line."""
    qa, s, played = bench("bridged", "tvl", TVL(20.0, avg=16))
    raw = run(qa, s, "tvl")
    assert "would put about" in raw.meta["stopped"] and qa.input_over is None and r_peak(qa) <= 40.0


# -- IMD ----------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("hookup", sorted(HOOKUPS))
def test_an_imd_sweep_ends_before_the_step_that_would_pass_the_line(hookup):
    qa, s, played = bench(hookup, "imd", IMD(HOOKUPS[hookup][3]))
    raw = run(qa, s, "imd")
    assert "would put about" in raw.meta["stopped"] and SAID in raw.meta["stopped"]
    assert raw.meta["steps"] and qa.input_over is None and r_peak(qa) <= 40.0


def test_a_single_imd_level_past_the_line_is_refused_before_it_plays():
    qa, s, played = bench("bridged", "imd", IMD(20.0, mode="Single"))
    with pytest.raises(E.MeasureError) as e:
        run(qa, s, "imd")
    c, v = said(e.value)
    assert c == "R" and 56.5 < v < 58.5 and "peak as a sine at the device's output" in str(e.value)
    assert str(e.value).endswith(PROBE_WORDS) and r_peak(qa) < 1.0


@pytest.mark.parametrize("std", ["Multitone", "CCIF"])
def test_imd_holds_every_line_of_what_it_plays(std):
    """A multitone's every tone, and a pair, summed as if their peaks met: the sweep ends before the line."""
    qa, s, played = bench("bridged", "imd", IMD(20.0, std=std, fft=65536 if std == "Multitone" else 32768))
    raw = run(qa, s, "imd")
    assert "would put about" in raw.meta["stopped"] and qa.input_over is None and r_peak(qa) <= 40.0


# -- Maximum output ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("mode", ["One frequency", "Burst"])
def test_maximum_output_s_search_stops_for_the_input_that_doesn_t_play(mode):
    """The search climbs 3 dB at a time: each trial (the confirmation and the bursts too) is held by the one before, and
    the search stops for IN R with its own reason, IN R never past the line."""
    group = {"mode": mode, "startLevel": -40.0, "fft": 8192, "range": "Auto", "confirm": "On"}
    qa, s, played = bench("bridged", "maxout", group, dut_clip_v=60.0)
    raw = run(qa, s, "maxout")
    stops = raw.meta["burst_stops"] if mode == "Burst" else raw.meta["stops"][0]
    assert stops["L"].startswith("unplayed R ")
    assert qa.input_over is None and r_peak(qa) <= 40.0
    from app import maxout as MO
    res = MO.analyse(raw, s)
    assert "IN R could exceed 40 V peak" in str(res)


# -- Output impedance's second pass ------------------------------------------------------------------------------------------

def test_output_impedance_s_second_pass_is_held_by_the_true_ratio_of_the_loads():
    """8 ohms, then 800: the output can rise by up to 40 dB into the second load (against the analyzer's 100 kohm), so IN R,
    at 2.8 V peak in the first pass, would pass the line: refused before the load is swapped."""
    asked = []
    qa, s, played = bench("bridged", "zout", DRIVEN["zout"](1.0), patch={"zout": {"load2": 800.0}})
    with pytest.raises(E.MeasureError) as e:
        E.ACQUIRE["zout"](E.Ctx(qa, s, pause=lambda text, info: asked.append(text)))
    c, v = said(e.value)
    assert c == "R" and v > 40.0 and "The second pass, into 800 Ω, which can raise the output by up to 39.9 dB," in str(e.value)
    assert str(e.value).endswith("Nothing louder than the first pass was played.") and not asked


# -- Crosstalk: each direction -------------------------------------------------------------------------------------------------

def test_crosstalk_holds_the_listening_input_in_each_direction():
    """Crosstalk sets each output's level alone: the input listening is held both ways. Here OUT R crosses onto IN L at
    unity and IN L has 6 dB more gain before it: the left direction (14 V peak on IN R) is fine, the right one (56.6 V
    peak on IN L) is refused, naming IN L."""
    from qa403 import QA403
    from app import settings as ST
    from tests.idle_bench import Bench
    group = {"drive": "Output volts", "outV": 20.0, "method": "Stepped", "pts": "ISO", "fft": 8192, "range": "Auto"}
    fake = Bench({"IN L": 6.0206}, wiring={"IN L": "OUT L", "IN R": "OUT R"}, dut_gain_db=GAIN_DB, crosstalk_db_1k=0.0)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    s = ST.validate_patch(ST.defaults(), {"path": {"chan": "Both", "mode": "Unbalanced"}, "xtalk": group})
    E.set_bench(qa, s)
    qa.arm(E.arm_dbv("xtalk", s), output="unbalanced")
    with pytest.raises(E.MeasureError) as e:
        E.ACQUIRE["xtalk"](E.Ctx(qa, s))
    c, v = said(e.value)
    assert c == "L" and v > 40.0 and "OUT L is off, but the signal still reaches IN L" in str(e.value)
    assert qa.input_over is None and qa.reach_summary()["L"]["peakV"] <= 40.0


# -- live mode ------------------------------------------------------------------------------------------------------------------

def test_live_mode_sets_its_level_as_a_run_does(monkeypatch):
    """Live mode's level at the output is set by set_level, which holds the inputs that don't play."""
    import inspect
    from app import controller as C
    src = inspect.getsource(C.LiveBench._probe_then_read)
    assert "E.set_level(" in src and "E.trim_level(" not in src and "E.probe_gain(" not in src
    qa, s, played = bench("bridged", "thd", DRIVEN["thd"](20.0))
    drive = E.drive_of("thd", s)
    with pytest.raises(E.MeasureError) as e:
        E.set_level(E.Ctx(qa, s), drive, 1000.0, "L")
    assert said(e.value)[0] == "R" and r_peak(qa) < 1.0


# -- rule 1: within the line, every run plays as 0.41.0 played it --------------------------------------------------------------

WITHIN = {
    "thd": DRIVEN["thd"], "fr": DRIVEN["fr"], "tvf": DRIVEN["tvf"], "zout": DRIVEN["zout"], "careful": CAREFUL,
    "tvl": lambda v: TVL(v, fromV=v / 8), "imd": lambda v: IMD(v, fromV=v / 8), "imd1": lambda v: IMD(v, mode="Single"),
}
MEAS = {"careful": "tvf", "imd1": "imd"}


@pytest.mark.parametrize("hookup", sorted(HOOKUPS))
@pytest.mark.parametrize("what", sorted(WITHIN))
def test_within_the_line_every_run_plays_as_without_the_holds(what, hookup, monkeypatch):
    """The three hookups with IN R within the line (33.9 V peak there), each caller: every acquisition, what played and
    on which input range, is the same with the holds as without them (0.41.0's code paths)."""
    meas = MEAS.get(what, what)
    v = HOOKUPS[hookup][4]                                     # 33.9 V peak on IN R
    got = []
    for on in (True, False):
        holds(monkeypatch, on)
        qa, s, played = bench(hookup, meas, WITHIN[what](v))
        raw = run(qa, s, meas)
        assert qa.input_over is None and 33 < r_peak(qa) < 35
        got.append((played, raw.meta.get("stopped")))
    assert got[0] == got[1]


def test_within_the_line_maximum_output_and_crosstalk_play_as_without_the_holds(monkeypatch):
    from qa403 import QA403
    from app import settings as ST
    from tests.idle_bench import Bench
    for meas, group, kw in (("maxout", {"mode": "One frequency", "startLevel": -40.0, "fft": 8192, "range": "Auto",
                                        "confirm": "On"}, dict(dut_clip_v=12.0)),
                            ("xtalk", {"drive": "Output volts", "outV": 2.0, "method": "Stepped", "pts": "ISO", "fft": 8192,
                                       "range": "Auto"}, dict(crosstalk_db_1k=-20.0))):
        got = []
        for on in (True, False):
            holds(monkeypatch, on)
            if meas == "maxout":
                qa, s, played = bench("bridged", meas, group, **kw)
            else:
                fake = Bench({"IN L": 6.0206}, wiring={"IN L": "OUT L", "IN R": "OUT R"}, dut_gain_db=GAIN_DB, **kw)
                qa = QA403(fake, relock_s=0)
                qa.connect()
                s = ST.validate_patch(ST.defaults(), {"path": {"chan": "Both", "mode": "Unbalanced"}, "xtalk": group})
                E.set_bench(qa, s)
                qa.arm(E.arm_dbv("xtalk", s), output="unbalanced")
                played = []
                rec = qa.record

                def record(n, *a, _rec=rec, _p=played, _qa=qa, **k):
                    _p.append((k.get("tone_dbv"), _qa.input_range))
                    return _rec(n, *a, **k)
                qa.record = record
            run(qa, s, meas)
            assert qa.input_over is None
            got.append(played)
        assert got[0] == got[1], meas


# -- the figure: adversarial cases (app.idle.look and figure, on recordings made here) ---------------------------------------

FS, N = 48000, 8192


def rec_of(right, left=None):
    left = np.zeros_like(right) if left is None else left
    return types.SimpleNamespace(left=left, right=right, fs=FS, input_range=42, overloaded=False)


def truth(x_after) -> float:
    return float(np.max(np.abs(x_after)))


QA = types.SimpleNamespace(ext_db=(0.0, 0.0), sample_rate=FS)


@pytest.mark.parametrize("bins_away", [1.0, 1.5, 2.0, -1.0])
def test_a_foreign_tone_near_a_line_never_lowers_the_figure_below_the_truth(bins_away):
    """A foreign tone a bin or more from the stimulus's line, at every phase and many sizes against it, before a rise of
    40 dB: the figure is never under the true peak after the rise (the stimulus's part scaled, the foreign tone not)."""
    t = np.arange(N) / FS
    f = 1000 * N // FS * FS / N + 0.3 * FS / N                 # between bins, as Round to FFT bin Off plays it
    k = 100.0
    for b in (0.3, 0.6, 1.0, 2.0, 5.0):
        for ph in np.linspace(0, 2 * np.pi, 12, endpoint=False):
            stim, foreign = 0.1 * np.sin(2 * np.pi * f * t), 0.1 * b * np.sin(2 * np.pi * (f + bins_away * FS / N) * t + ph)
            seen = I.look(QA, rec_of(stim + foreign), "L", 1.0, [f])
            a, w, _ = seen["inputs"]["R"]
            assert k * a + w >= truth(k * stim + foreign) * (1 - 1e-6), (b, ph)


def test_a_foreign_tone_at_a_line_in_antiphase_is_the_said_limit():
    """At the line itself and in antiphase (a signal locked to the generator's: another output reaching the same input),
    one reading can't tell it from a smaller return: the figure is what it reads (said in docs/api.md as signals that
    cancel at one input). In phase, it only adds."""
    t = np.arange(N) / FS
    f = 1000 * N // FS * FS / N
    stim = 0.2 * np.sin(2 * np.pi * f * t)
    a_in = I.look(QA, rec_of(stim + 0.1 * np.sin(2 * np.pi * f * t)), "L", 1.0, [f])["inputs"]["R"][0]
    a_anti = I.look(QA, rec_of(stim - 0.1 * np.sin(2 * np.pi * f * t)), "L", 1.0, [f])["inputs"]["R"][0]
    assert a_in == pytest.approx(0.3, rel=1e-3) and a_anti == pytest.approx(0.1, rel=1e-3)


def test_a_weak_tone_of_a_20_to_1_pair_that_dominates_the_input_counts():
    """A 20:1 pair whose weaker tone reaches the input 30 dB more than the stronger (a path with a peak there): its own
    return counts, so the figure is the sum of both tones as they arrive."""
    t = np.arange(N) / FS
    f1, f2 = 60 * N // FS * FS / N, 7000 * N // FS * FS / N
    played_peak = 1.0 + 0.05
    at_input = 0.01 * np.sin(2 * np.pi * f1 * t) + 0.05 * 31.6 * np.sin(2 * np.pi * f2 * t)
    seen = I.look(QA, rec_of(at_input), "L", played_peak, [f1, f2])
    a, w, _ = seen["inputs"]["R"]
    assert a == pytest.approx(0.01 + 0.05 * 31.6, rel=1e-3)
    assert I.figure(seen, played_peak * 30) is not None                # 1.59 V x 30 + 1.59 V: past the line


def test_a_multitone_counts_every_tone_as_if_their_peaks_met():
    from app import imd as IM
    plan = IM.periodic_plan("Multitone", FS, 32768)
    unit, _ = IM.periodic_wave("Multitone", plan, 32768)
    seen = I.look(QA, rec_of(0.5 * unit), "L", 1.0, [k * FS / 32768 for k in plan["bins"]])
    a, w, _ = seen["inputs"]["R"]
    amp = 0.5 * np.abs(np.fft.rfft(unit))[plan["bins"]] / (32768 / 2)
    assert a == pytest.approx(float(np.sum(amp)), rel=0.02) and a > 1.5 * I.true_peak(0.5 * unit)   # well over its own peak
    assert w < 1e-3 * a                                # the fit takes every tone: nothing of them left to count again


@pytest.mark.parametrize("hz, delay", [(1000.0, 0), (6000.0, 0), (1000.0, 4800), (6000.0, 4800)])
def test_a_burst_is_held_by_its_own_peak(hz, delay):
    """A burst isn't a set of steady tones: its own peak at the input (between samples too) is scaled, nothing fitted,
    at 6 kHz and delayed by a tenth of a second as well (its sparse spectral peaks held a fifth of its peak)."""
    from app import maxout as MO
    from qa403 import signals
    f, spc = MO.burst_frequency(hz, FS)
    n = 1 << int(math.ceil(math.log2(max(16384, 2 * MO.BURST_ON * spc + 4096))))
    x, _ = MO.burst_wave(FS, n, spc, -10.0)
    lead = signals.lead_frames(FS)
    block = np.roll(x[lead:lead + n], delay)
    seen = I.look(QA, rec_of(0.5 * block), "L", I.true_peak(x), None)
    for k in (1.41, 10.0):
        a, w, _ = seen["inputs"]["R"]
        assert k * a + w >= k * 0.5 * I.true_peak(block) * (1 - 1e-9)


def test_hum_at_50_hz_under_a_1_khz_stimulus_is_counted_once_and_plays_up_to_the_line(monkeypatch):
    """IN R carries 2 V of 50 Hz hum and the return of a 1 kHz level (bridged): the hum is in the wideband peak, never
    scaled with the drive, so the level that puts 33.9 V there plays as 0.41.0 played it."""
    def hum(t):
        return 2.0 * math.sqrt(2) * np.sin(2 * np.pi * 50.0 * t)
    got = []
    for on in (True, False):
        holds(monkeypatch, on)
        qa, s, played = bench("bridged", "thd", DRIVEN["thd"](12.0), extra={"IN R": hum})
        run(qa, s, "thd")
        got.append(played)
        assert qa.input_over is None and r_peak(qa) < 40.0
    assert got[0] == got[1]


# -- readings that are not readings --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("bad", ["nan", "inf", "empty", "short"])
def test_a_reading_that_can_t_be_read_lets_nothing_louder_play(bad):
    """NaN, infinite, empty and wrong-length samples on the input that doesn't play: unknown (never silence), so no rise
    follows; zeros and noise alone are a level of their own."""
    x = np.random.default_rng(1).normal(0, 1e-4, N)
    y = {"nan": np.where(np.arange(N) == 5, np.nan, x), "inf": np.where(np.arange(N) == 5, np.inf, x),
         "empty": np.zeros(0), "short": x[:N - 1]}[bad]
    seen = I.look(QA, types.SimpleNamespace(left=np.zeros(len(y)), right=y, fs=FS, input_range=42, overloaded=False),
                  "L", 1.0, [1000.0], n=N)
    assert seen["inputs"]["R"] is None and seen["bad"] == ["R"]
    assert I.figure(seen, 1.01) == ("R", None) and I.figure(seen, 1.0) is None
    for quiet in (np.zeros(N), x):
        ok = I.look(QA, rec_of(quiet), "L", 1.0, [1000.0], n=N)
        assert ok["inputs"]["R"] is not None and I.figure(ok, 100.0) is None


class _Poisoned:
    """A driver whose IN R comes back as `bad` samples from the `at`-th acquisition on."""

    def __init__(self, qa, at: int, bad: str):
        self._qa, self.at, self.bad, self.count = qa, at, bad, 0

    def __getattr__(self, name):
        return getattr(self._qa, name)

    def _spoil(self, rec):
        self.count += 1
        if self.count >= self.at:
            r = rec.right
            r = {"nan": np.full_like(r, np.nan), "inf": np.full_like(r, np.inf), "empty": r[:0], "short": r[:-7]}[self.bad]
            rec = type(rec)(**dict(vars(rec), right=r))
        return rec

    def record(self, n, *a, **kw):
        return self._spoil(self._qa.record(n, *a, **kw))

    def record_waveform(self, n, *a, **kw):
        return self._spoil(self._qa.record_waveform(n, *a, **kw))


@pytest.mark.parametrize("bad", ["nan", "inf", "empty", "short"])
@pytest.mark.parametrize("meas", ["tvl", "imd"])
def test_a_sweep_stops_at_a_block_it_can_t_read_and_keeps_none_of_it(meas, bad):
    """In a level sweep and in IMD: no crash, nothing louder after it, and the block is not among what the run keeps."""
    group = TVL(12.0) if meas == "tvl" else IMD(12.0)
    qa, s, played = bench("bridged", meas, group)
    raw = E.ACQUIRE[meas](E.Ctx(_Poisoned(qa, 6, bad), s))
    assert "could not be measured" in raw.meta["stopped"]
    for k in ("L", "R"):
        a = raw.arrays[k]
        assert np.all(np.isfinite(a)) and (a.ndim == 2 or a.ndim == 1)
    kept = len(raw.meta["steps"])
    assert kept >= 1 and loudest(played[:len(played)]) <= max(st["dbv"] for st in raw.meta["steps"]) + 6.1


@pytest.mark.parametrize("bad", ["nan", "empty"])
def test_the_probe_s_reading_that_can_t_be_read_is_taken_again_then_refuses(bad):
    """The probe's final reading of IN R can't be read, nor once more on the top range: the level set is refused, naming
    IN R, nothing louder than the probe played."""
    qa, s, played = bench("bridged", "thd", DRIVEN["thd"](1.0))
    with pytest.raises(E.MeasureError, match="Timbrescope could not measure the level at IN R") as e:
        E.ACQUIRE["thd"](E.Ctx(_Poisoned(qa, 2, bad), s))
    assert str(e.value).endswith(PROBE_WORDS) and loudest(played) <= dbv(1.0) - GAIN_DB - 39.9
