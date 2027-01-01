"""The test files written for a player are the same set whichever Signal source the page shows: planned as test files. A
DSD set holds DSD alone; the PCM tone that a run over DoP plays on the same carrier belongs to the audio-device route."""
import hashlib
from pathlib import Path

import pytest

from app import dacsource as DS
from app import settings as ST
from test_dac_controller import SLOW, _native_dir, checked, ctl, digital  # noqa: F401

ROUTES = ("Audio device", "Test files")


@pytest.fixture
def planned(monkeypatch):
    """The parts each write plans."""
    got = []
    every = DS.plans

    def plans(m, s, **kw):
        ps = every(m, s, **kw)
        got.append((m, [p.name for p in ps], [p.spec for p in ps]))
        return ps
    monkeypatch.setattr(DS, "plans", plans)
    return got


@pytest.mark.parametrize("rate", (2822400, 45158400))
def test_a_dsd_set_holds_no_pcm_part_whichever_source_is_chosen(ctl, tmp_path, planned, monkeypatch, rate):  # noqa: F811
    monkeypatch.setattr("dac.sink.files.write_set", lambda *a, **k: (_ for _ in ()).throw(OSError("nothing is written here")))
    sets = {}
    for route in ROUTES:
        digital(ctl, source=route, device="sim-dsd", format="DSD", dsdRate=rate)
        del planned[:]
        with pytest.raises(Exception) as e:
            ctl.dac_testfiles(str(tmp_path / "out"), ["dac", "thd"])
        assert "nothing is written here" in str(e.value)
        sets[route] = list(planned)
        assert all(n.startswith("dsd:") for _, names, _ in planned for n in names), (route, planned)
    assert sets[ROUTES[0]] == sets[ROUTES[1]]


def test_a_pcm_set_is_the_same_byte_for_byte_and_keeps_the_level_its_check_found(ctl, tmp_path, monkeypatch):  # noqa: F811
    every = DS.plans
    monkeypatch.setattr(DS, "plans", lambda *a, **k: [p for p in every(*a, **k) if p.name in ("t0", "t1", "t20", "zero")])
    digital(ctl, device=SLOW, acquisitionS=0.25)
    checked(ctl, l1=-0.5)                                            # (the audio device's own check: L1 is carried into the set)
    out, seen = {}, {}
    for name, edit in (("as it is", None), ("planned from the page's settings", "old")):
        if edit:
            now = DS.plans
            monkeypatch.setattr(DS, "plans", lambda m, s, **k: now(m, ctl.settings, **k))
        out[name] = ctl.dac_testfiles(str(tmp_path / name), ["thd", "noise"])
        seen[name] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(Path(tmp_path / name).glob("*.wav"))}
    a, b = seen.values()
    assert a and a == b
    for m in ST.DAC_ONLY + ST.DAC_CAPABLE:                           # every measurement's PCM plan, route by route
        try:
            one = every(m, ctl.settings, l1_dbfs=-0.5)
        except Exception as e:                                       # noqa: BLE001  (a plan refused is refused on both)
            with pytest.raises(type(e)):
                every(m, dict(ctl.settings, dac=dict(ctl.settings["dac"], source="Test files")), l1_dbfs=-0.5)
            continue
        assert one == every(m, dict(ctl.settings, dac=dict(ctl.settings["dac"], source="Test files")), l1_dbfs=-0.5), m
