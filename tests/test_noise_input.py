"""What the device's input saw while its noise was read, kept with the run and said with the result (Metzler, AMH
pp.17, 87): shorted, terminated by a resistor, or on the analyzer's silent outputs."""
from app import engine as E
from app import readings as RD
from app import recipes as RC
from app import settings as ST
from qa403 import QA403
from qa403.fake import FakeAnalyzer


def noise(patch):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"})
    qa = QA403(fake, relock_s=0)
    qa.connect()
    s = ST.validate_patch(ST.defaults(), {"noise": dict({"fft": 8192, "avg": 1}, **patch)})
    return E.analyse_noise(E.acquire_noise(E.Ctx(qa, s)), s)


def test_the_condition_is_said_with_the_result():
    assert noise({})["inputCondition"] is None and "input" not in noise({})["summary"]
    r = noise({"input": "Shorted"})
    assert r["inputCondition"] == "the device's input shorted" and r["summary"].endswith(", the device's input shorted")
    assert noise({"input": "Terminated", "inputOhms": 600})["inputCondition"] == "the device's input terminated by 600 Ω"
    assert "100 Ω a leg" in noise({"input": "Generator, silent"})["inputCondition"]
    rows = {row[0]: row[1:] for row in RD.readings_rows("noise", r)}
    assert rows["Read with"][0] == "the device's input shorted"


def test_the_recipes_short_the_inputs_and_say_so():
    for r in RC.builtin():
        for st in r["steps"]:
            if st["meas"] == "noise" and st["settings"] and r["device"] not in ("analyzer", "dac"):      # (a loopback, and a DAC's digital input, have nothing to short)
                assert st["settings"]["noise"]["input"] == "Shorted" and "hort" in st["ask"], (r["id"], st["ask"])
