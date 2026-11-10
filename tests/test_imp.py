"""Impedance through a series resistor, against simulated parts, and the jig's rules in the controller."""
import numpy as np
import pytest

from app import engine as E
from app import imp as Z
from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store
from qa403 import QA403
from qa403.dut import Jig
from qa403.fake import FakeAnalyzer


def measure(jig, part="part"):
    fake = FakeAnalyzer(jig=jig)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="unbalanced")
    s = ST.defaults()
    s["session"].update(dut="jig", device=part, rs=jig.rs)
    s["path"].update(mode="Unbalanced")
    return Z.analyse(Z.acquire(E.Ctx(qa, s)), s)


@pytest.mark.parametrize("jig", [Jig(1000.0, r=6.0, l_h=0.5e-3), Jig(1000.0, c_f=1e-6), Jig(10000.0, r=200.0, l_h=5.0)])
def test_parts_read_back(jig):
    r = measure(jig)
    f = np.array(r["graph"]["f"])
    mag = np.array(r["graph"]["mag"])
    keep = (np.abs(np.log10(np.abs(jig.z(f)) / jig.rs)) < 2)          # where the resistor suits the part
    assert np.max(np.abs(mag[keep] - np.abs(jig.z(f[keep]))) / np.abs(jig.z(f[keep]))) < 0.01


def test_series_equivalents_at_1k():
    a = measure(Jig(1000.0, c_f=1e-6))["channels"]["Z"]["at1k"]
    assert a["cF"] == pytest.approx(1e-6, rel=0.01) and a["lH"] is None
    a = measure(Jig(1000.0, r=6.0, l_h=0.5e-3))["channels"]["Z"]["at1k"]
    assert a["lH"] == pytest.approx(0.5e-3, rel=0.01) and a["r"] == pytest.approx(6.0, abs=0.1)


def test_the_jig_rules(tmp_path):
    ctl = Controller(Store(tmp_path), demo=True, fake_realtime=False, fake_factory=lambda: FakeAnalyzer(jig=Jig(1000.0, r=8.0), realtime=False))
    ctl.new_project("Jig")
    try:
        ctl.connect()
        ctl.patch_settings({"session": {"dut": "jig", "device": "8 ohm resistor", "rs": 1000}, "imp": {"len": 65536}})
        info = ctl.hookup_info()
        assert "1000 ohm series resistor" in info["checks"][1]
        ctl.confirm_hookup([True] * len(info["checks"]), by="test")
        with pytest.raises(ApiError) as e:
            ctl.run("imp")
        assert e.value.code == "imp_setup"                                   # balanced wiring: refused
        ctl.patch_settings({"path": {"mode": "Unbalanced"}})
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
        with pytest.raises(ApiError) as e:
            ctl.run("thd")
        assert e.value.code == "jig_connected"
        job = ctl.wait_job(ctl.run("imp")["id"], 60)
        assert job["state"] == "done", job
        assert ctl.results("imp")["results"]["channels"]["Z"]["z1k"] == pytest.approx(8.0, rel=0.01)
    finally:
        ctl.shutdown()
