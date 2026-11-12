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
    ctl.new_project("Line stage")
    src = tmp_path / "px4 sim.txt"
    src.write_bytes(polar_export(("R1=1k", "R1=2k")))
    info = ctl.import_ltspice(str(src))
    assert info["name"] == "px4 sim" and info["shown"] and len(info["traces"]) == 4 and info["traces"][0]["points"] == 41
    assert ctl.state()["references"][0]["id"] == info["id"]
    full = ctl.reference(info["id"])
    assert len(full["traces"][0]["f"]) == 41 and full["traces"][0]["step"] == "R1=1k"
    assert ctl.update_reference(info["id"], shown=False, name="Line stage as designed")["name"] == "Line stage as designed"
    with pytest.raises(ApiError):
        ctl.import_ltspice(text="time\tV(out)\n0\t1\n")
    with pytest.raises(ApiError):
        ctl.import_ltspice(str(tmp_path / "missing.txt"))
    assert ctl.delete_reference(info["id"]) == {"deleted": info["id"]} and ctl.state()["references"] == []
    with pytest.raises(ApiError):
        ctl.reference(info["id"])
    ctl.shutdown()


def raw_file(plot, flags, names, body, npts, wide=True, marker="Binary:"):
    head = (f"Title: * test\nDate: now\nPlotname: {plot}\nFlags: {flags}\nNo. Variables: {len(names)}\nNo. Points: {npts}\n"
            "Offset: 0\nCommand: LTspice\nVariables:\n" + "".join(f"\t{i}\t{n}\t{ty}\n" for i, (n, ty) in enumerate(names)) + marker + "\n")
    return head.encode("utf-16-le" if wide else "latin-1") + body


def distorted(n=30000, T=0.02, f0=1000.0, seed=1):
    """A sine with -40 dB of second and -60 dB of third harmonic and a start-up transient, on LTspice's uneven time base."""
    rng = np.random.default_rng(seed)
    t = np.sort(np.concatenate([[0, T], rng.uniform(0, T, n)]))
    v = (1.414 * np.sin(2 * np.pi * f0 * t) + 0.01414 * np.sin(2 * np.pi * 2 * f0 * t + 0.5) + 0.001414 * np.sin(2 * np.pi * 3 * f0 * t)
         + 0.1 * np.exp(-t / 0.001))
    return t, v


def test_a_transient_s_harmonics_and_thd():
    t, v = distorted()
    r = LT.transient_thd(t, v)
    assert r["f0"] == 1000.0 and r["cycles"] == 10 and r["dbv"] == pytest.approx(0.0, abs=0.01)
    h = {x["n"]: x for x in r["harmonics"]}
    assert h[2]["dbc"] == pytest.approx(-40.0, abs=0.05) and h[3]["dbc"] == pytest.approx(-60.0, abs=0.2) and h[4]["dbc"] < -110
    assert h[2]["phase"] == pytest.approx(np.degrees(0.5), abs=0.5) and len(h) == 19           # as sines, like a measured run's
    assert r["thd"] == pytest.approx(-39.96, abs=0.05) and r["thdPct"] == pytest.approx(1.005, rel=0.01)
    assert len(r["wave"]["v"]) == 512 and r["wave"]["dt"] == pytest.approx(2e-3 / 512)
    assert LT.transient_thd(t, v, f0=1000.0, cycles=4)["cycles"] == 4
    one = LT.transient_thd(t, v, f0=500.0)                   # told another fundamental: 1 kHz is then its second harmonic
    assert one["harmonics"][0]["dbc"] > 40
    for bad in (lambda: LT.transient_thd(t[:5], v[:5]), lambda: LT.transient_thd(t, v, f0=10.0), lambda: LT.transient_thd(t, v * 0)):
        with pytest.raises(LT.LtspiceError):
            bad()


def test_raw_files_binary_fast_access_ascii_and_stepped():
    t, v = distorted()
    n = len(t)
    names = [("time", "time"), ("V(n001)", "voltage"), ("V(out)", "voltage"), ("I(R1)", "device_current")]
    rec = np.zeros(n, dtype=[("x", "<f8"), ("v", "<f4", (3,))])
    rec["x"], rec["v"][:, 1] = t, v
    rec["x"][7] *= -1                                         # a compressed point's marker
    got = LT.load(raw_file("Transient Analysis", "real forward", names, rec.tobytes(), n))
    assert got["kind"] == "tran" and got["available"] == ["V(n001)", "V(out)", "I(R1)"]
    assert [x["name"] for x in got["traces"]] == ["V(out)"] and got["traces"][0]["thd"] == pytest.approx(-39.96, abs=0.1)
    fast = t.astype("<f8").tobytes() + np.zeros(n, "<f4").tobytes() + v.astype("<f4").tobytes() + np.zeros(n, "<f4").tobytes()
    got = LT.load(raw_file("Transient Analysis", "real forward fastaccess", names, fast, n, wide=False), want=["v(OUT)"], f0=1000.0)
    assert got["traces"][0]["thd"] == pytest.approx(-39.96, abs=0.1)
    with pytest.raises(LT.LtspiceError, match="no trace"):
        LT.load(raw_file("Transient Analysis", "real forward", names, rec.tobytes(), n), want=["V(nope)"])
    with pytest.raises(LT.LtspiceError, match="cut short"):
        LT.load(raw_file("Transient Analysis", "real forward", names, rec.tobytes()[:-100], n))
    # an AC analysis, stepped: a first-order low-pass and the same with twice the gain
    f = np.logspace(1, 5, 41)
    h = 1 / (1 + 1j * f / 1000)
    arr = np.zeros((82, 2), dtype="<c16")
    arr[:41, 0], arr[:41, 1], arr[41:, 0], arr[41:, 1] = f, h, f, 2 * h
    ac = LT.load(raw_file("AC Analysis", "complex forward log stepped", [("frequency", "frequency"), ("V(out)", "voltage")], arr.tobytes(), 82))
    assert ac["kind"] == "ac" and [(x["step"], len(x["f"])) for x in ac["traces"]] == [("step 1", 41), ("step 2", 41)]
    assert ac["traces"][0]["gain"][20] == pytest.approx(-3.0103, abs=1e-3) and ac["traces"][0]["phase"][20] == pytest.approx(-45.0, abs=1e-3)
    assert ac["traces"][1]["gain"][20] == pytest.approx(3.0103, abs=1e-3)
    # the same as an ASCII .raw
    body = "".join(f"{i}\t{f[i]:.15e},0.0\n\t{h[i].real:.15e},{h[i].imag:.15e}\n" for i in range(41)).encode("latin-1")
    asc = LT.load(raw_file("AC Analysis", "complex forward log", [("frequency", "frequency"), ("V(out)", "voltage")], body, 41, wide=False, marker="Values:"))
    assert asc["traces"][0]["gain"] == ac["traces"][0]["gain"] and asc["traces"][0]["step"] is None
    with pytest.raises(LT.LtspiceError, match="can't be used"):
        LT.load(raw_file("DC transfer characteristic", "real forward", [("v1", "voltage"), ("V(out)", "voltage")], np.zeros(4, "<f8").tobytes() * 3, 4))


def test_a_transient_in_the_project_from_text_and_from_a_raw_file(tmp_path):
    ctl = Controller(Store(tmp_path / "projects"), demo=True, fake_realtime=False)
    ctl.new_project("Line stage")
    t, v = distorted(6000)
    text = "time\tV(out)\tV(in)\n" + "".join(f"{a:.12e}\t{b:.9e}\t{0.1 * np.sin(2 * np.pi * 1000 * a):.9e}\n" for a, b in zip(t, v))
    info = ctl.import_ltspice(text=text, name="Line stage at 1 V", traces=["V(out)"])
    assert info["kind"] == "tran" and info["available"] is None and len(info["traces"]) == 1
    assert info["traces"][0]["f0"] == 1000.0 and info["traces"][0]["thd"] == pytest.approx(-39.96, abs=0.2) and info["traces"][0]["points"] == len(t)
    full = ctl.reference(info["id"])
    assert full["kind"] == "tran" and [h["n"] for h in full["traces"][0]["harmonics"]][:3] == [2, 3, 4] and full["traces"][0]["wave"]["v"]
    assert len(ctl.import_ltspice(text=text)["traces"]) == 2                     # every column of a text export
    n = len(t)
    rec = np.zeros(n, dtype=[("x", "<f8"), ("v", "<f4", (1,))])
    rec["x"], rec["v"][:, 0] = t, v
    src = tmp_path / "px4.raw"
    src.write_bytes(raw_file("Transient Analysis", "real forward", [("time", "time"), ("V(out)", "voltage")], rec.tobytes(), n))
    raw = ctl.import_ltspice(str(src), f0=1000.0, cycles=5)
    assert raw["name"] == "px4" and raw["kind"] == "tran" and raw["available"] == ["V(out)"] and raw["traces"][0]["cycles"] == 5
    assert [r["kind"] for r in ctl.state()["references"]] == ["tran", "tran", "tran"]
    for kw in ({"text": text, "f0": -1}, {"text": text, "cycles": 0}, {"text": text, "traces": []}, {"text": text, "traces": ["V(nope)"]}, {"text": text, "f0": "x"}):
        with pytest.raises(ApiError):
            ctl.import_ltspice(**kw)
    ctl.shutdown()
