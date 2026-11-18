"""The bench's own parts: a load's power rating and a divider's limit cap what a run may reach, and a parts list
keeps them."""
import math

import pytest

from app import engine as E
from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store
from qa403.fake import FakeAnalyzer


def settings(**groups):
    s = ST.defaults()
    for g, kv in groups.items():
        s[g].update(kv)
    return s


def test_the_rating_becomes_a_limit_at_the_output():
    s = settings(session={"dut": "device", "device": "Amp", "load": 8.0})
    assert E.parts_limit(s) == (None, "") and E.input_limit_dbv(s) == pytest.approx(E.INPUT_LIMIT_DBV)
    s["session"]["loadWatts"] = 50.0                                # 50 W into 8 ohms is 20 V RMS, +26.02 dBV
    lim, why = E.parts_limit(s)
    assert lim == pytest.approx(26.02, abs=0.01) and "50 W" in why and "8 Ω" in why and "20 V RMS" in why
    assert E.input_limit_dbv(s) == pytest.approx(26.02, abs=0.01)
    s["session"]["loadWatts"] = 5000.0                              # a rating beyond what the inputs take changes nothing
    assert E.input_limit_dbv(s) == pytest.approx(E.INPUT_LIMIT_DBV)
    s["session"]["loadWatts"] = 50.0
    s["path"].update(extL=-20.0, extR=-20.0, extMaxV=10.0)          # a divider that takes 10 V comes first
    lim, why = E.parts_limit(s)
    assert lim == pytest.approx(20.0) and "divider" in why and E.input_limit_dbv(s) == pytest.approx(20.0)
    s["path"].update(extL=0.0, extR=0.0)                            # no divider in the path: its limit is nobody's
    assert E.parts_limit(s)[0] == pytest.approx(26.02, abs=0.01)
    s["session"]["dut"] = "none"
    assert E.parts_limit(s) == (None, "")
    # one level asked for beyond the rating is refused before anything plays; a sweep is not (it stops short by itself)
    s = settings(session={"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": 5.0}, thd={"drive": "Output watts", "outW": 10.0},
                 tvl={"drive": "Output watts", "fromW": 0.1, "toW": 100.0})
    assert "more than the 5 W the 8 Ω load is rated for" in E.drive_problem("thd", s) and "Nothing was played" in E.drive_problem("thd", s)
    s["thd"]["outW"] = 4.0
    assert E.drive_problem("thd", s) is None
    assert "rated" not in (E.drive_problem("tvl", s) or "")
    # after a run: the highest level read, on any channel or step, against the rating
    res = {"channels": {"L": {"level": 16.5}, "R": {"level": 10.0}}}                # 6.7 V, 5.6 W into 8 ohms
    chk = E.parts_checks(res, s)
    assert len(chk) == 1 and chk[0]["level"] == "bad" and "5.58" in chk[0]["text"] and "rated for" in chk[0]["text"]
    assert E.parts_checks({"channels": {"L": {"level": 15.9}}}, s) == []            # 4.9 W: inside
    assert E.parts_checks({"steps": [{"L": {"level": 3.0}, "R": None}, {"L": {"level": 17.0}}]}, s)


def controller(tmp_path, **fake_kw):
    make = lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **fake_kw)
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False, fake_factory=make)
    c.new_project("Parts")
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    return c


def confirm(c):
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")


def test_a_level_sweep_stops_short_of_the_load_s_rating(tmp_path):
    c = controller(tmp_path, dut_gain_db=20.0)                       # a device with 20 dB of gain
    c.patch_settings({"session": {"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": 2.0},
                      "tvl": {"drive": "Generator", "from": -30.0, "to": -6.0, "step": 2.0, "fft": 8192, "stopAt": "Off"}})
    assert "rated for 2 W (4 V RMS across it: sweeps and levels set at the output stay under that" in " ".join(c.hookup_info()["checks"])
    confirm(c)
    j = c.wait_job(c.run("tvl")["id"], 120)
    assert j["state"] == "done", j
    r = c.results("tvl")["results"]
    top = max(st["L"]["level"] for st in r["steps"] if st.get("L"))
    assert top <= 10 * math.log10(2.0 * 8.0) + 0.05 and r["stopped"] and len(r["steps"]) < 13      # 2 W into 8 ohms: 4 V, +12.04 dBV
    assert not any("rated for" in k["text"] for k in r["checks"])                                    # it never went past it
    # with no rating the same sweep runs to its end, 14 dB of output higher
    c.patch_settings({"session": {"loadWatts": 0.0}})
    confirm(c)
    j = c.wait_job(c.run("tvl")["id"], 120)
    r2 = c.results("tvl")["results"]
    assert len(r2["steps"]) == 13 and max(st["L"]["level"] for st in r2["steps"]) > top + 1.5
    # a single level over the rating says so afterwards (a generator level can't be refused beforehand: the gain isn't known)
    c.patch_settings({"session": {"loadWatts": 0.5}, "thd": {"drive": "Generator", "level": -10.0, "fft": 8192, "xtalk": "Off"}})
    confirm(c)
    j = c.wait_job(c.run("thd")["id"], 60)
    chk = [k for k in c.results("thd")["results"]["checks"] if "rated for" in k["text"]]
    assert j["state"] == "done" and len(chk) == 1 and chk[0]["level"] == "bad" and "W into the 8 Ω load: more than the 0.5 W" in chk[0]["text"]
    # and one set at the output is refused before anything plays
    c.patch_settings({"thd": {"drive": "Output watts", "outW": 1.0}})
    confirm(c)
    with pytest.raises(ApiError) as e:
        c.run("thd")
    assert e.value.code == "drive_unmet" and "rated for" in str(e.value)


def test_the_parts_list_is_kept_with_the_app_and_gives_a_listed_load_its_rating(tmp_path):
    c = controller(tmp_path)
    assert c.parts() == {"loads": [], "dividers": []}
    p = c.set_parts({"loads": [{"ohms": 8, "watts": 100}, {"name": "Dale 4R", "ohms": 4, "watts": 50}, {"ohms": 4, "watts": 25}],
                     "dividers": [{"db": -20, "maxV": 100}]})
    assert p["loads"][0] == {"name": "8 Ω, 100 W", "ohms": 8.0, "watts": 100.0} and p["loads"][1]["name"] == "Dale 4R"
    assert p["dividers"] == [{"name": "-20 dB, 100 V", "db": -20.0, "maxV": 100.0}] and c.state()["parts"] == p
    assert c._rating_for(4.0) == 25.0 and c._rating_for(8.0) == 100.0 and c._rating_for(16.0) == 0.0      # the least of those that match
    for bad in ({"loads": [{"ohms": 0}]}, {"loads": [{"ohms": "big"}]}, {"dividers": [{"db": -200}]}, {"loads": ["x"]}, "x"):
        with pytest.raises(ApiError) as e:
            c.set_parts(bad)
        assert e.value.code == "bad_parts"
    c2 = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    assert c2.parts() == p                                           # with the app, not the project
