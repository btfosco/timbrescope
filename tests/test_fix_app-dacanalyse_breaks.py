"""A break in the stream [design 7.3; the F1 ruling]: every capture of a part (the first, one range up, the first range
read again) is checked block by block, the continuity check fails on a break in any of them, and a reading that depends
on a broken capture is withheld while the others stand."""
import numpy as np
import pytest

import tests.test_dac_app_analyse as TA
from app import dacanalyse as DA
from app import engine as E
from dac import model as M
from dac import run as RUN

FS = 96000
REPEAT = 2          # capture frames played twice: one frame of the DAC's 48 kHz at 96 kHz capture


@pytest.fixture(scope="module")
def raw(tmp_path_factory):
    b = TA.Bench(tmp_path_factory.mktemp("breaks"), fs=FS, noise_v=1e-6)
    try:
        return TA.make_raw(b, "thd", [RUN.Plan("t1", TA._sine(-1.0), 1.0, "two"),
                                      RUN.Plan("t60", TA._sine(-60.0), 1.0, "two")])
    finally:
        b.close()


def _planted(raw, key):
    """The same run with REPEAT capture frames played twice past the middle of one capture, on both channels."""
    arrays = dict(raw.arrays)
    for ch in "LR":
        x = np.asarray(arrays[f"{key}:{ch}"])
        n = len(x) // 2 + 1000
        arrays[f"{key}:{ch}"] = np.concatenate([x[:n], x[n - REPEAT:n], x[n:]])[:len(x)].astype(x.dtype)
    return E.Raw(raw.meas, raw.fs, arrays, raw.meta)


def _analysed(raw):
    DA.clear_cache()
    res = DA.analyse(raw, TA.settings())
    by = {r["procedure"]: M.Result.from_json(r) for r in res["dac"]["results"]}
    paths = {p["name"]: p for p in res["dac"]["paths"]}
    return res, by, paths


def _numbers(result, key):
    return [r for r in result.readings if r.key == key and not r.is_dash]


def test_the_clean_run_withholds_nothing(raw):
    res, by, paths = _analysed(raw)
    assert paths["continuity"]["word"] == "confirmed"
    for key in ("thdn", "thdnUp", "thdnAgain"):
        assert len(_numbers(by["aes17.thdn"], key)) == 2, key
    assert len(_numbers(by["aes17.dynamic_range"], "dynamicRange")) == 2
    assert not any("7.3" in c["text"] and c["level"] == "bad" for c in res["checks"])


# the capture broken, and the reading that depends on it alone
CASES = [("t60", "aes17.dynamic_range", "dynamicRange"), ("t1@up", "aes17.thdn", "thdnUp"),
         ("t1@again", "aes17.thdn", "thdnAgain")]


@pytest.mark.parametrize("key,procedure,reading", CASES)
def test_a_break_in_any_capture_fails_continuity_and_withholds_what_reads_it(raw, key, procedure, reading):
    res, by, paths = _analysed(_planted(raw, key))
    assert paths["continuity"]["word"] == "failed", paths["continuity"]
    part = key.split("@")[0]
    bad = [c["text"] for c in res["checks"] if c["level"] == "bad" and "7.3" in c["text"] and part in c["text"]]
    assert bad, res["checks"]
    # the damaged reading is not a number on either channel, and says why
    got = [r for r in by[procedure].readings if r.key == reading]
    assert got and all(r.is_dash and "7.3" in r.reason for r in got), got
    # the strongest tone's own reading, from a capture that is whole, stands
    assert len(_numbers(by["aes17.thdn"], "thdn")) == 2
    assert res["dac"]["clock"]["fromPart"] == "t1"
    assert res["dac"]["record"]["broken"][0]["part"] == part


def test_a_break_in_a_ladder_step_leaves_the_device_check_with_no_levels(tmp_path):
    """[design 9.1, 7.3]: L1 and L2 read from a ladder with a broken step are withheld, and no level is carried on."""
    b = TA.Bench(tmp_path, fs=FS)
    try:
        raw = TA.make_raw(b, "dac", TA._dac_plans(0.5))
    finally:
        b.close()
    res, by, paths = _analysed(_planted(raw, "ladder:0"))
    assert paths["continuity"]["word"] == "failed"
    l1 = [r for r in by["aes17.max_levels"].readings if r.key in ("l1Dbfs", "l2V")]
    assert l1 and all(r.is_dash and "7.3" in r.reason for r in l1), l1
    rec = res["dac"]["record"]
    assert res["dac"]["l1Dbfs"] is None and rec["l1Dbfs"] is None and rec["l2V"] is None
    assert "7.3" in rec["l1Why"] and not rec.get("l2VByChannel")
    # the broken step, the strongest tone, does not give the clock's verdict: its scatter is the break's, and the gain
    # read on a whole part (t20) stands
    assert res["dac"]["clock"]["fromPart"] != "ladder:0" and res["dac"]["clock"]["gate"]["ok"]
    assert not res["dac"]["gated"]
    gain = [r for r in by["aes17.max_levels"].readings if r.key == "gainDbVfs"]
    assert sorted(r.channel for r in gain) == ["L", "R"], gain
    assert all(not r.is_dash for r in gain), gain
