"""What each reading, series and check was made from, set where a procedure's result is made (dac.names.stamp), by
codes and never by English: the part named in a reading's key, the one part the procedure read, the loudest part for
the procedure whose unsuffixed readings are its; every check of a Level & distortion run named in plain words, with
its family, part and evidence rows. Nothing it adds is a figure: a reading, bound, standing or word never moves, and a
record kept before reads as it was (re-analysis counts what is beside the figures as no difference)."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import reanalyse as RA  # noqa: E402
from dac import model as DM  # noqa: E402
from dac import names as NM  # noqa: E402
from present_claims import load  # noqa: E402


def _part(level, freq=997.0, fmt="pcm"):
    return SimpleNamespace(spec=SimpleNamespace(level=level, freq=freq, fmt=fmt, kind="sine"))


PARTS = {"t0": _part(0.0), "t1": _part(-1.0), "t20": _part(-20.0), "t60": _part(-60.0), "t90": _part(-90.0),
         "zero": _part(None, None)}


def _inp():
    return SimpleNamespace(parts=PARTS, l1_dbfs=0.0)


def _res(proc, readings, parts, series=(), checks=()):
    return DM.Result(procedure=proc, readings=list(readings), series=list(series), checks=list(checks),
                     record={"parts": {p: {} for p in parts}})


def _r(key, ch="L", value=-100.0, unit="dB"):
    return DM.Reading(key=key, label=key, value=value, unit=unit, channel=ch)


@pytest.mark.parametrize("proc,parts,key,want", [
    ("aes17.thdn", ["t1"], "thdn", "t1"), ("aes17.thdn", ["t1"], "h2", "t1"),
    ("aes17.dynamic_range", ["t60"], "dynamicRange", "t60"),
    ("spectra.x2_figures", ["t0", "t1", "t60", "t90"], "sinad", "t0"),           # the loudest part's
    ("spectra.x2_figures", ["t0", "t1", "t60", "t90"], "sinad:-60", "t60"),       # a level re L1 in its key
    ("spectra.x1_spectra", ["t0", "t1", "t60", "t90"], "floor:-1", "t1"),
    ("checks.k1_analyzer", ["t0", "t1"], "k1Thdn:t1", "t1"),                      # a part's code in its key
    ("checks.k1_analyzer", ["t0", "t1"], "k4Centre", None),                       # no one part: none made up
])
def test_a_reading_s_stimulus_is_the_part_it_was_made_from(proc, parts, key, want):
    res = NM.stamp(_res(proc, [_r(key)], parts), _inp())
    st = res.readings[0].stimulus
    assert (st and st["part"]) == want or (st is None and want is None)
    if want:
        assert st["name"] == NM.level_name(PARTS[want].spec.level) and st["level"]["unit"] == "dBFS"
        assert "t" + st["name"][1:] != st["name"] and not st["name"].startswith("t")         # its level, never its code


def test_a_series_and_a_check_are_stamped_from_their_codes():
    s = DM.Series("spectrum:t1:L:floor", "x", "spectrum", [1.0], [-120.0], "Hz", "dBFS", "L")
    k = DM.PathCheck("K2 two ranges (t1)", "not shown", "words",
                     {"channels": {"L": {"harmonics": {"2": {"difference": {"dbc": -150.0, "overNoiseDb": -1.0}}}}}})
    res = NM.stamp(_res("checks.k2_ranges", [], ["t0", "t1"], [s], [k]), _inp())
    assert res.series[0].stimulus["part"] == "t1"
    ev = res.checks[0].evidence
    assert ev["family"] == "ranges" and ev["name"] == NM.FAMILIES["ranges"][0] and ev["part"] == "t1"
    assert ev["stimulus"]["name"] == "−1 dBFS" and ev["channels"] == ["L"]
    assert ev["rows"]["rows"] == [["L", "H2", "−150 dBc", "−1 dB"]]


def test_nothing_stamped_is_a_figure_and_old_records_read_as_they_were():
    r = _r("thdn")
    before = r.to_json()
    NM.stamp(_res("aes17.thdn", [r], ["t1"]), _inp())
    after = r.to_json()
    assert {k: v for k, v in after.items() if k != "stimulus"} == before
    assert DM.Reading.from_json(after).stimulus == after["stimulus"]
    assert RA.same_figures({"readings": [after]}, {"readings": [before]}) == []          # beside the figures
    assert RA.same_figures({"readings": [dict(after, value=-99.0)]}, {"readings": [before]}) != []


def test_every_check_of_a_level_and_distortion_run_has_a_plain_name():
    rec = load("dac_thd")
    names = {k["name"] for p in rec["results"]["dac"]["results"] for k in p["checks"]} | {p["name"] for p in rec["results"]["dac"]["paths"]}
    for n in names:
        fam, plain = NM.family(n)
        assert fam is not None, n
        assert not any(c.isdigit() for c in plain) and "K" not in plain.split()[0], plain


def test_every_reading_of_a_level_and_distortion_run_has_a_plain_name():
    rec = load("dac_thd")
    keys = {r["key"] for p in rec["results"]["dac"]["results"] for r in p["readings"]
            if p["procedure"].split(".")[0] in ("aes17", "spectra")}
    for k in keys:
        assert NM.reading_name(k) != "a reading of this run", k


def test_the_level_and_distortion_checks_say_what_they_bear_on_where_they_are_made():
    rec = load("analogue_thd")
    # the frozen run was made before the fields: its checks have none (projected from their words' place in time)
    assert all("id" not in c for c in rec["results"]["checks"])
    from app import engine as E
    src = Path(E.__file__).read_text(encoding="utf-8")
    for cid in ("thd.clipped", "thd.notch_widened", "thd.harmonics_unread", "path.loopback", "path.unheard"):
        assert f'"id": "{cid}"' in src, cid
    from app import settings as ST
    s = ST.defaults()
    s["session"]["dut"] = "none"
    out = E.loopback_checks(s, {"L": 0.0, "R": 0.0}, None, 48000,
                            unheard={"R": -90.0})
    # the gain alone: what any unity-gain path reads, so noted; with the analyzer's own delay measured too, confirmed
    assert [(c["id"], c["outcome"], c.get("channel")) for c in out] == [("path.loopback", "noted", None),
                                                                        ("path.unheard", "failed", "R")]
    from qa403.sweep import LOOPBACK_DELAY_FRAMES
    timed = E.loopback_checks(s, {"L": 0.0, "R": 0.0}, {"L": LOOPBACK_DELAY_FRAMES[48000], "R": LOOPBACK_DELAY_FRAMES[48000]}, 48000)
    assert [(c["id"], c["outcome"]) for c in timed] == [("path.loopback", "confirmed")]
    assert json.dumps(out)


# -- the analyzer's own, channel by channel ------------------------------------------------------------------------------

def test_the_standing_against_the_analyzer_s_own_is_per_channel_and_named_where_they_differ():
    from app import baseline as BL
    base = {"floors": {"0": {"L": {"flat": -160.0, "a": -162.0}, "R": {"flat": -160.0, "a": -162.0}}},
            "thd": {"L": {"thd": -116.0}, "R": {"thd": -140.0}}}
    thd = {"band": [20.0, 20000.0], "weighting": "None", "inputRange": 0, "tone": {"dbv": -10.0},
           "channels": {"L": {"thdn": -112.0, "level": -10.0}, "R": {"thdn": -112.0, "level": -10.0}}}
    o = BL.against("thd", thd, base)
    assert o["channels"]["L"]["close"] is True and o["channels"]["R"]["close"] is False
    assert o["text"].startswith("Left: ") and " Right: " in o["text"]
    both = BL.against("thd", dict(thd, channels={c: {"thdn": -112.0, "level": -10.0} for c in "LR"}),
                      dict(base, thd={"L": {"thd": -116.0}, "R": {"thd": -116.0}}))
    assert not both["text"].startswith("Left")


@pytest.mark.parametrize("res", [{"weighting": "C"}, {"weighting": "None", "weightingUser": True},
                                 {"weighting": "None", "detector": "Quasi-peak"}])
def test_no_standing_where_the_baseline_has_no_figure_of_the_weighting_or_detector(res):
    from app import baseline as BL
    base = {"floors": {"0": {"L": {"flat": -100.0, "a": -102.0}}}, "thd": {"L": {"thd": -116.0}}}
    noise = dict({"band": [20.0, 20000.0], "inputRange": 0, "channels": {"L": {"unweighted": -95.0, "a": -97.0}}}, **res)
    assert BL.against("noise", noise, base) is None
    assert BL.against("noise", dict(noise, weighting="None", weightingUser=False, detector="RMS"), base) is not None
