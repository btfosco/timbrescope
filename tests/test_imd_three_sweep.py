"""Three-tone: a level sweep carries what the single run carries (the triple beats and the upper tone in its readings,
the four totals graded by a rule, the steps table and the CSV), and the three tones go by one name each: the lower,
middle and upper tone."""
import csv

import pytest

from app import limits as LM
from app import present_pages as PP
from app import settings as ST
from app.readings import readings_rows, write_csv

from test_imd_three import A2, A3, qa_with, run


@pytest.fixture(scope="module")
def sweep():
    r, s, _ = run(qa_with(distortion=(A2, A3)), mode="Sweep", step=6.0, floor="Off", **{"from": -18.0, "to": -6.0})
    return r, s


def test_a_level_sweep_s_readings_hold_the_four_totals_and_each_tone(sweep):
    r, _ = sweep
    rows = {row[0]: row for row in readings_rows("imd", r)}
    L = r["channels"]["L"]
    for label, k in (("Three-tone IMD", "imd"), ("Second-order IMD", "d2"), ("Third-order IMD", "d3"), ("Triple beat", "beat")):
        row = rows[label + " at the last step"]
        assert float(row[1].replace("−", "-").split()[0]) == pytest.approx(L["totals"][k]["imd"], abs=0.051), label
    for name in ("Lower tone, ", "Middle tone, ", "Upper tone, "):
        assert sum(1 for k in rows if k.startswith(name)) == 1, sorted(rows)
    assert "Worst IMD" in rows and "Best IMD" in rows


@pytest.mark.parametrize("label, k", [("Three-tone IMD", "imd"), ("Second-order IMD", "d2"), ("Third-order IMD", "d3"), ("Triple beat", "beat")])
def test_a_rule_grades_each_total_of_a_sweep_by_its_own_figure(sweep, label, k):
    r, _ = sweep
    v = r["channels"]["L"]["totals"][k]["imd"]

    def grade(mx):
        g = LM.grade("imd", r, {"imd": 0.0}, {"rules": LM.check_rules([{"meas": "imd", "reading": label + " at the last step", "channel": "LR", "max": mx}])})
        return g["more"][0]["state"]
    assert grade(v + 1.0) == "pass" and grade(v - 1.0) == "fail"


def test_the_sweep_s_steps_table_has_a_triple_beat_column(sweep):
    r, _ = sweep
    t = next(t for t in PP.analogue("imd", r, {})["tables"] if t["id"] == "steps")
    assert [x[0] for x in t["top"]] == ["", "IMD", "d2", "d3", "Triple beat", ""]
    i = 1 + 2 * 3                                  # the Level column, then IMD, d2 and d3 for L and R
    for row, st in zip(t["rows"], r["steps"]):
        assert float(row[i].replace("−", "-").split()[0]) == pytest.approx(st["L"]["beat"], abs=0.051)


def test_the_sweep_s_csv_adds_the_upper_tone_and_the_triple_beat_after_every_other_column(sweep, tmp_path):
    r, s = sweep
    write_csv(tmp_path / "imd.csv", "imd", {"id": "r0001", "created": "now", "results": r, "settings": s})
    rows = list(csv.reader(open(tmp_path / "imd.csv", encoding="utf-8")))
    head = next(row for row in rows if row[:2] == ["step", "generator level dBV (equivalent sine)"])
    assert head[-5:] == ["tone 3 Hz", "L triple beat dB", "L tone 3 dBV", "R triple beat dB", "R tone 3 dBV"]
    assert head[:-5][-1] == "R floor, generator off dB"            # every column before as a pair's
    k = rows.index(head)
    for st, row in zip(r["steps"], rows[k + 1:k + 1 + len(r["steps"])]):
        assert float(row[head.index("L triple beat dB")]) == pytest.approx(st["L"]["beat"], abs=1e-6)
        assert float(row[head.index("tone 3 Hz")]) == pytest.approx(r["tones3"]["hz"][2], abs=1e-3)
    prod = next(row for row in rows if row[:1] == ["product (last step)"])
    assert prod == ["product (last step)", "Hz", "L dB", "R dB", "group", "note"]


def test_the_tones_go_by_their_place_in_settings_cards_readings_and_table():
    sch = ST.SCHEMA["imd"]
    assert [sch[k].label for k in ("tf1", "tf2", "tf3", "tl2", "tl3")] == [
        "Lower tone frequency", "Middle tone frequency", "Upper tone frequency", "Middle tone level", "Upper tone level"]
    r, _, _ = run(qa_with(distortion=(A2, A3)), tl2=-6.0, tl3=3.0, ccifRef="One tone")
    out = PP.analogue("imd", r, {})
    names = {f["id"]: f["name"] for f in out["figures"]}
    assert [names[k] for k in ("tone1", "tone2", "tone3")] == ["Lower tone", "Middle tone", "Upper tone"]
    imd = next(f for f in out["figures"] if f["id"] == "imd")
    assert dict(imd["detail"])["Tones"].endswith("middle tone −6.0 dB, upper tone +3.0 dB against the lower")
    assert r["reference"] == "the upper tone, the loudest as played"
    assert out["tables"][0]["note"].startswith("f1, f2 and f3 are the lower, middle and upper tone.")
    with pytest.raises(ST.SettingsError, match="the middle tone must be above the lower one"):
        ST.validate_patch(ST.defaults(), {"imd": {"std": "Three-tone", "tf2": 8000.0}})
