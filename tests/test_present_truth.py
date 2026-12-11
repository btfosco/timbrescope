"""What Level & distortion says is true for the run in front of it: a failed check says what failed and where (the
record), then only what the figures show; a reason's words are true wherever it is written, or not said; counts
count one population under one word; a run kept by an earlier version is never said to be better than it recorded;
its stored flags are as it saved them."""
from __future__ import annotations

import copy
import gzip
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import engine as E  # noqa: E402
from app import present as PR  # noqa: E402
from dac import model as DM  # noqa: E402
from dac import names as NM  # noqa: E402
from test_present_ux import got_of, present, ux  # noqa: E402

FALSE_BEFORE = ("the device is at least this good", "too weak to time", "larger FFT", "gain is not unity",
                "Hum may be read", "THD+N at that tone is in doubt", "not read as sent",
                "upsets the input", "characterised since", "not three times clear")


def _withheld(res):
    return sum(1 for p in (res.get("dac") or {}).get("results") or [] for r in p.get("readings") or []
               if str(r.get("reason") or "").startswith("withheld"))


def test_a_failed_check_names_the_record_and_says_only_what_the_figures_show():
    rec = ux("a")
    p = PR.present("thd", got_of(rec))
    n = next(x for x in p["notices"] if x["level"] == "bad")
    # (changed on purpose: the notice says what was found in which record, the flag the same place in a few words)
    assert "at 0 dBFS on the +18 dBV range" in n["text"], n["text"]
    # nothing withheld: nothing said of it (changed on purpose: "No reading is withheld" was counted from the cards)
    assert _withheld(rec["results"]) == 0 and "withheld" not in n["text"].lower(), n["text"]
    assert p["flags"][0]["text"].endswith("at 0 dBFS on the +18 dBV range")              # the flag names the same place


def test_a_withheld_card_names_the_tone_of_the_record_that_broke():
    f = {"standing": "withheld", "per": {"L": PR.cell(None, "—", why="withheld: a slip in the stream was found in the record of "
                                                                     "0 dBFS, one range up (7.3)", standing="withheld")},
         "why": "withheld: a slip in the stream was found in the record of 0 dBFS, one range up (7.3)"}
    said = PR.card_said(f, None, {"t0": "0 dBFS", "t60": "−60 dBFS"})
    assert "0 dBFS" in said["reason"] and "−60" not in said["reason"], said


def test_no_reason_says_a_sentence_that_is_false_at_one_of_its_writers():
    for code, r in NM.REASONS.items():
        assert "means" not in r, code                                     # a consequence comes from the figures
        for bad in FALSE_BEFORE:
            assert bad.lower() not in " ".join(str(v) for v in r.values()).lower(), (code, bad)
    assert not hasattr(NM, "FAILED_MEANS")
    from dac.meas import checks as K
    assert K.K1_REASON["bound"] != "under-noise" and K.K1_REASON["bound"] in NM.REASONS
    src = (Path(NM.__file__).parents[1] / "dac/meas/checks.py").read_text(encoding="utf-8")
    assert 'why_k4.append("under-noise")' not in src                       # one weak phase step is not "no harmonic"
    assert '"failed", "not-locked"' not in src                             # a vector-only line is no sign of a lost lock


def test_a_stream_that_reported_trouble_with_no_slip_found_is_not_called_a_slip():
    from dac import pathcheck as PC
    pc = PC._short_continuity(DM.PathCheck("continuity", "failed", "Continuity: the stream reported 2 underruns.",
                                           {"underruns": 2, "overloads": 0, "parts": {"t1": {"flags": []}}}))
    assert pc.reason != "slip", pc.reason


def test_the_level_check_says_why_each_channel_falls_short():
    from dac import pathcheck as PC
    doubt = PC._level({"L": 2.0, "R": 2.0}, None, {"L": 2.0 * 10 ** (0.2 / 20), "R": 2.0})        # inside the doubt band
    assert doubt.word == "cannot tell" and doubt.reason != "channel-unseen", (doubt.reason, doubt.detail)
    assert PC._level({}, None, None).reason in NM.REASONS                       # nothing measured: a reason too


def test_the_characterisation_notice_names_no_action_it_cannot_promise():
    for name in ("a", "b", "c", "f"):
        for x in present(name)["notices"]:
            assert "characterised since" not in x["text"] and "Today" not in x["text"], x["text"]
    js = (Path(PR.__file__).parent / "ui" / "js" / "present.js").read_text(encoding="utf-8")
    assert "characterised since" not in js


def test_one_population_one_count():
    p = present("a")
    own = next(r for r in p["checkTable"]["run"] if r["family"] == "own")
    k1 = next(k for k in p["checks"] if k["family"] == "own")
    st = {}
    for w in (k1["standingsSaid"] or {}).values():
        st[w] = st.get(w, 0) + 1
    assert own["count"]["by"] == st and "of" not in own["count"]            # by standing, never "N of M"
    char = next(x for x in p["notices"] if x["cause"] == "characterisation")
    assert char["count"] == st.get("not judged") and f"{st['not judged']} readings" in char["text"]
    flag = next(f for f in p["flags"] if f["level"] == "warn")
    assert flag["text"].startswith(f"{st['not judged']} readings not judged")
    d = present("d")
    rows = d["checkTable"]["run"] + d["checkTable"]["tone"]
    unrec = [r for r in rows if r["label"] == "unrecorded"]
    note = next(x for x in d["notices"] if x["cause"] == "unrecorded")
    assert note["count"] == len(unrec) == d["checkTable"]["counts"][NM.NOT_RECORDED]
    assert note["head"].startswith(str(len(unrec)))                           # what a flag would say of it


def test_a_check_whose_members_differ_says_several_and_keeps_every_reason():
    reason, each = DM.check_why("cannot tell", [("L", "cannot tell", "not-on-grid"), ("R", "cannot tell", "overloaded"),
                                                ("R", "cannot tell", "no-loopback")])
    assert reason == "several" and each == {"L": "not-on-grid", "R": ["overloaded", "no-loopback"]}
    assert DM.check_why("cannot tell", [("L", "cannot tell", "moved"), ("R", "cannot tell", "moved")]) == ("moved", {"L": "moved", "R": "moved"})
    d = NM.describe("ranges", "cannot tell", "several", each)
    assert d["word"] in ("not checked", "inconclusive") and d["cell"] == "several reasons"


def test_the_saved_flags_are_as_an_earlier_version_saved_them_and_shown_worst_first():
    d = ux("d")
    assert E.run_flags("thd", copy.deepcopy(d["results"])) == d["flags"]
    flags = [{"level": "warn", "code": "check", "text": f"w{i}"} for i in range(6)] + [{"level": "bad", "code": "check", "text": "b"}]
    res = {"checks": [dict(f, level=f["level"]) for f in flags]}
    stored = E.run_flags("thd", res)
    assert [f["text"] for f in stored] == ["w0", "w1", "w2", "w3", "w4", "w5"]       # kept as found, cut at six
    assert [f["text"] for f in E.ranked_flags(flags)][:2] == ["b", "w0"]            # shown worst first


def test_a_failed_check_of_an_earlier_version_keeps_its_words_and_its_records_their_status():
    d = ux("d")
    k = next(c for p in d["results"]["dac"]["results"] for c in p["checks"] if c["name"] == "continuity")
    long = dict(k, detail=k["detail"] + " " + "x " * 150)
    name, said, _ = NM.check_said(long)
    assert said.startswith("failed") and "No dropout" not in said, said
    old = dict(k["figures"], notTimed=["t1"], checked=["t20"])
    rows = {name: r for r in NM.continuity_rows(old, None) for name in r[0].split("; ")}
    assert "confirmed" not in rows["t1"][2] and "confirmed" not in rows["t1 read again"][2]
    assert "confirmed" in rows["t20"][2]
    listed = dict(old, parts=[dict(v, name=n) for n, v in old["parts"].items()])
    assert NM.continuity_rows(listed, None)


def test_a_stopped_run_and_a_run_with_no_checks_say_so_and_keep_the_limit():
    got = got_of(ux("e"))
    res = copy.deepcopy(got["results"])
    res["stopped"] = "cancelled during the run"
    p = PR.present("thd", dict(got, results=res))
    assert p["line"]["head"] == "Stopped before its end" and not p["line"]["text"].endswith("· ") and " ·  ·" not in p["line"]["text"]
    res = copy.deepcopy(got["results"])
    res["checks"] = []
    p = PR.present("thd", dict(got, results=res))
    assert p["line"]["head"] == "No checks made" and not p["line"]["text"].endswith(" · ")


def test_the_presentation_is_version_two_and_a_reading_s_text_never_moves():
    assert PR.V == 2
    # (0.8.0 wrote "−0.000"; since the build that writes a figure one way, a figure that rounds to nought has no sign)
    assert PR._m(-0.0004, 3) == "0.000"


def test_continuity_s_records_with_one_finding_are_one_row_marked_failed_first():
    p = present("a")
    k = next(k for k in p["checks"] if k["family"] == "continuity" and k["evidence"].get("rows"))
    rows = k["evidence"]["rows"]
    assert rows[0][2].startswith("✗"), rows[0]
    finds = [(r[1], r[2], str(r[3])) for r in rows]          # (a finding: its few words and the whole of it)
    assert len(finds) == len(set(finds)), "a finding said twice"
    assert all(re.match(r"^[✓✗○?◐◇–]\u00a0", r[2]) for r in rows), [r[2] for r in rows]    # (never apart)


def test_every_figure_and_row_is_named():
    p = present("a")
    names = [f["name"] for f in p["figures"]] + [r[0] for k in p["checks"] for r in (k.get("evidence") or {}).get("rows") or []]
    assert not [n for n in names if "a reading of this run" in str(n)]


def test_a_notice_never_shows_a_part_s_code_nor_grows_when_shortened():
    for name in ("a", "b", "c", "d", "e", "f"):
        for x in present(name)["notices"]:
            assert not re.search(r"\b(?:t\d+|zero|pol:[\w-]+)\b", x["text"]), x["text"]
    long = "A " * 100 + "end. Do this."
    assert len(PR._shorten(long)) <= PR.NOTICE_MAX and len(PR._shorten(long)) <= len(long)


def test_a_part_left_out_of_a_check_already_inconclusive_keeps_both_reasons():
    from dac import pathcheck as PC
    pc = DM.PathCheck("continuity", "cannot tell", "Continuity: one record could not show a slip.", {}).why(
        "coarse-slip", {"t90": "coarse-slip"})
    out = PC.left_out_check(pc, ["t60"])
    assert out.word == "cannot tell" and out.reasons == {"t90": "coarse-slip", "t60": "left-out"} and out.reason == "several"
    ok = PC.left_out_check(DM.PathCheck("continuity", "confirmed", "Continuity: nothing flagged.", {}), ["t60"])
    assert (ok.word, ok.reason, ok.reasons) == ("cannot tell", "left-out", {"t60": "left-out"})
