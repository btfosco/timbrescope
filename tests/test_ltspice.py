"""LTspice AC exports as reference curves: both value formats, .step runs, the encodings LTspice writes."""
import math

import numpy as np
import pytest

from app import ltspice as LT
from app.controller import ApiError, Controller
from app.store import Store


def polar_export(steps=(None,), encoding="cp1252"):
    """What LTspice writes for an RC low-pass (1 kHz corner) at V(out) and its input V(in), in its polar format."""
    out = ["Freq.\tV(out)\tV(in)"]
    for k, st in enumerate(steps):
        if st:
            out.append(f"Step Information: {st}  (Run: {k + 1}/{len(steps)})")
        fc = 1000.0 * (k + 1)
        for f in np.geomspace(10, 100000, 41):
            h = 1 / (1 + 1j * f / fc)
            out.append(f"{f:.14e}\t({20 * math.log10(abs(h)):.14e}dB,{math.degrees(np.angle(h)):.14e}°)\t(0.00000000000000e+000dB,0.00000000000000e+000°)")
    return ("\r\n".join(out) + "\r\n").encode(encoding)


def test_polar_cartesian_steps_and_encodings():
    t = LT.parse(LT.decode(polar_export()))
    assert [x["name"] for x in t] == ["V(out)", "V(in)"] and t[0]["step"] is None
    f = np.array(t[0]["f"])
    i = int(np.argmin(np.abs(f - 1000)))
    assert t[0]["gain"][i] == pytest.approx(-3.0103, abs=0.01) and t[0]["phase"][i] == pytest.approx(-45, abs=0.1)
    u16 = polar_export().decode("cp1252").encode("utf-16")                 # newer LTspice: UTF-16 with a BOM
    assert LT.parse(LT.decode(u16))[0]["gain"] == t[0]["gain"]
    steps = LT.parse(LT.decode(polar_export(("R1=1k", "R1=2k"))))
    assert [(x["name"], x["step"]) for x in steps] == [("V(out)", "R1=1k"), ("V(in)", "R1=1k"), ("V(out)", "R1=2k"), ("V(in)", "R1=2k")]
    g2 = np.interp(2000, steps[2]["f"], steps[2]["gain"])
    assert g2 == pytest.approx(-3.01, abs=0.15)                              # the second run's corner is at 2 kHz
    cart = "Freq.\tV(out)\n1.0e+003\t(5.0e-001,-5.0e-001)\n2.0e+003\t(2.0e-001,-4.0e-001)\n"
    c = LT.parse(cart)[0]
    assert c["gain"][0] == pytest.approx(20 * math.log10(math.sqrt(0.5)), abs=1e-3) and c["phase"][0] == pytest.approx(-45)
    for bad, why in (("time\tV(out)\n0\t1\n", "transient"), ("", "empty"), ("Freq.\n1\n", "no traces"), ("hello\tthere\n", "Freq")):
        with pytest.raises(LT.LtspiceError, match=why):
            LT.parse(bad)


def test_a_simulation_in_the_project(tmp_path):
    ctl = Controller(Store(tmp_path / "projects"), demo=True, fake_realtime=False)
    ctl.new_project("PX4")
    src = tmp_path / "px4 sim.txt"
    src.write_bytes(polar_export(("R1=1k", "R1=2k")))
    info = ctl.import_ltspice(str(src))
    assert info["name"] == "px4 sim" and info["shown"] and len(info["traces"]) == 4 and info["traces"][0]["points"] == 41
    assert ctl.state()["references"][0]["id"] == info["id"]
    full = ctl.reference(info["id"])
    assert len(full["traces"][0]["f"]) == 41 and full["traces"][0]["step"] == "R1=1k"
    assert ctl.update_reference(info["id"], shown=False, name="PX4 as designed")["name"] == "PX4 as designed"
    with pytest.raises(ApiError):
        ctl.import_ltspice(text="time\tV(out)\n0\t1\n")
    with pytest.raises(ApiError):
        ctl.import_ltspice(str(tmp_path / "missing.txt"))
    assert ctl.delete_reference(info["id"]) == {"deleted": info["id"]} and ctl.state()["references"] == []
    with pytest.raises(ApiError):
        ctl.reference(info["id"])
    ctl.shutdown()
