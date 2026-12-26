"""A part with no tone to time the DAC's clock by is timed by a pilot straight before and straight after it
[design 8.5; design errata E19], on the test-file route as on the direct one: the file ends with a closing pilot, the
listener records it, and the clock is interpolated between the header's pilot and that one, the drift between them
its bound. A PCM file with the header's pilot alone (one written before files carried a closing pilot) gives the part
no pilots' fit, and the analysis says why, rather than timing ten seconds from the header alone.

Demo construction: qa403.analyzer.QA403 over a FakeAnalyzer, the simulated player playing each written file through a
SimulatedDac whose rate moves by DRIFT ppm a second (2 ppm over the ten seconds of the body), the files written by
the route itself. The drift is planted; the tolerances are this file's choice."""
import pytest

import dac.native as N
from app import dacsource as DS
from app import engine as E
from app import settings as ST
from dac import signals
from dac.files.manifest import Manifest
from dac.model import SignalSpec
from dac.run import Plan, analyse_part
from dac.sim.dac import SimulatedDac
from dac.sink import files as FS
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer

DRIFT = 0.2                    # ppm a second, planted in the simulated DAC
PPM = 12.3
READ_S = 8.0                   # the reading: the file's body some ten seconds with the run's margins

def said(pc):
    """All a continuity check says: its words (a count, since records are rows of their own) and each record's row."""
    from dac import names as _NM
    return " ".join([pc.detail] + [" ".join(r) for r in _NM.continuity_rows(pc.figures, pc.reasons)])



@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _run(tmp_path, monkeypatch, plan=None):
    s = ST.defaults()
    s["dac"] = dict(s.get("dac") or {}, source="Test files", acquisitionS=0.3, zero="Dither alone (AES17)")
    s["noise"]["mains"] = 50
    zero = next(p for p in DS.plans("noise", s) if p.name == "zero")
    only = [plan or Plan("zero", zero.spec, seconds=READ_S, ranges="one", pilots=True)]
    monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None: only)
    fake = FakeAnalyzer(realtime=False, seed=5)
    qa = QA403(fake, sample_rate=48000, settle_s=0.02, relock_s=0.0)
    qa.connect()
    dac = SimulatedDac(name="Drifting DAC", ppm=PPM, drift_ppm_per_s=DRIFT, seed=11, filter="sharp", noise_v=2.0e-6)
    folder = tmp_path / "files"
    player = DS.demo_player(folder, dac, qa=qa)
    ctx = E.Ctx(qa=qa, settings=s, pause=lambda w, d: player(d["number"]))
    ctx.dac_state_dir = tmp_path / "state"
    ctx.dac_files_dir = folder
    raw = DS.acquire(ctx, "noise")
    return raw, Manifest.read(folder)


def test_a_weak_part_is_timed_between_the_header_pilot_and_the_closing_pilot(tmp_path, monkeypatch):
    raw, man = _run(tmp_path, monkeypatch)
    e = man.files[0]
    assert e.closing_pilot_at is not None and e.closing_pilot_at > e.signal_at + e.signal_frames - 1
    row = raw.meta["parts"][0]
    m = row["meta"]
    fit = m["pilotFit"]
    assert "closing pilot" in fit["source"]
    cp = m["closingPilot"]
    # the rate moved by DRIFT ppm a second between the two pilots, and the fit carries that drift
    assert cp["movedPpm"] == pytest.approx(DRIFT * cp["apartS"], abs=0.3)
    assert cp["apartS"] > 9.0
    sent = signals.make(SignalSpec.from_json(row["spec"]))
    zp = analyse_part("zero", sent, DS_capture(raw, row))
    assert zp.capture.meta["analysis"]["fit"] == "pilots" and zp.grid is not None
    assert zp.grid.fit.drift_ppm_per_s == pytest.approx(DRIFT, abs=0.05)


def test_a_file_with_the_header_pilot_alone_gives_no_pilots_fit_and_says_why(tmp_path, monkeypatch):
    real = FS.FileSink._write_pcm

    def header_only(self, feed, req, seconds, name, loop, ranges="two", pilots=False, *more):
        return real(self, feed, req, seconds, name, loop, ranges, False, *more)     # a file as written before
    monkeypatch.setattr(FS.FileSink, "_write_pcm", header_only)
    raw, man = _run(tmp_path, monkeypatch)
    assert man.files[0].closing_pilot_at is None
    row = raw.meta["parts"][0]
    assert "pilotFit" not in row["meta"]
    assert row["meta"]["pilots"]["why"] == DS.NO_CLOSING_PILOT_WORDS + "."
    sent = signals.make(SignalSpec.from_json(row["spec"]))
    zp = analyse_part("zero", sent, DS_capture(raw, row))
    assert zp.grid is None and DS.NO_CLOSING_PILOT_WORDS + "." in zp.capture.meta["analysis"]["why"]


def DS_capture(raw, row):
    """A part's capture rebuilt from the Raw alone, as the analysis rebuilds it."""
    import json

    import numpy as np

    from dac.model import Capture
    meta = json.loads(json.dumps(row["meta"]))
    return Capture(fs=raw.fs, left=np.asarray(raw.arrays[row["name"] + ":L"], float),
                   right=np.asarray(raw.arrays[row["name"] + ":R"], float), input_range=row["range"],
                   overloaded=row["overloaded"], spec=SignalSpec.from_json(row["spec"]), digest=row["digest"],
                   meta=meta)


def _zero_part(tmp_path, monkeypatch):
    raw, man = _run(tmp_path, monkeypatch)
    row = raw.meta["parts"][0]
    sent = signals.make(SignalSpec.from_json(row["spec"]))
    return raw, row, sent


def test_the_pilots_fit_carries_the_drift_between_the_pilots_as_its_bound(tmp_path, monkeypatch):
    """[design 8.5; design errata E19]: the drift between the two pilots is the interpolated ratio's bound, as on the
    direct route (dac.clock.fit.pilots_report): the fit's sigma is at least PILOT_DRIFT_SHARE of the change in ratio
    times the time between the pilots, not the header pilot's own scatter alone."""
    from dac.clock import fit as FIT
    raw, row, sent = _zero_part(tmp_path, monkeypatch)
    cp = row["meta"]["closingPilot"]
    bound = abs(cp["movedPpm"]) * 1e-6 * cp["apartS"] * FIT.PILOT_DRIFT_SHARE
    assert bound > 1e-6                                   # some microseconds: the planted drift moved the ratio
    sigma = float(row["meta"]["pilotFit"]["sigmaS"])
    assert sigma >= 0.99 * bound, (sigma, bound)


def test_continuity_does_not_say_a_part_between_the_files_pilots_had_none(tmp_path, monkeypatch):
    """[design 7.3, 8.5; design errata E19]: the header's pilot and the closing pilot lie in separate records, the
    time between them not known on the test-file route, so their phases can't show a slip. Continuity says so
    ("cannot tell"); it does not say the part had no pilots round it."""
    from dac import pathcheck as PC
    raw, row, sent = _zero_part(tmp_path, monkeypatch)
    zp = analyse_part("zero", sent, DS_capture(raw, row))
    pc = PC._continuity([zp])
    assert pc.word == "cannot tell", pc.detail
    assert "separate recordings" in said(pc), said(pc)
    # a record whose periods could not be compared either: nothing else in it shows a slip
    monkeypatch.setattr(PC, "_period_bursts", lambda part, ch: None)
    pc = PC._continuity([zp])
    assert "no pilots round it" not in said(pc) and "none was played between pilots" not in said(pc), said(pc)
    assert pc.word == "cannot tell" and "separate recordings" in said(pc), said(pc)


def test_a_part_planned_with_pilots_is_timed_by_them_even_when_its_body_could_time_itself(tmp_path, monkeypatch):
    """[design errata E19]: a part whose signal is not a sine (a square) is timed by the pilots either side of it, as
    on the direct route (dac.run.Runner.capture plays every plan with pilots between them), not by its own lines."""
    s = ST.defaults()
    s["oob"] = dict(s.get("oob") or {}, what="Impulse and step")
    sq = next(p for p in DS.plans("oob", s) if p.name == "square")
    assert sq.pilots
    raw, man = _run(tmp_path, monkeypatch, Plan("square", sq.spec, seconds=READ_S, ranges="one", pilots=True))
    row = raw.meta["parts"][0]
    assert "closing pilot" in row["meta"]["pilotFit"]["source"], row["meta"].get("pilotFit")
    sent = signals.make(SignalSpec.from_json(row["spec"]))
    zp = analyse_part("square", sent, DS_capture(raw, row))
    assert zp.capture.meta["analysis"]["fit"] == "pilots"


def test_a_weak_tone_not_planned_with_pilots_is_not_said_to_predate_closing_pilots(tmp_path, monkeypatch):
    """A tone too weak to time [design 8.5] whose part is not planned between pilots: its file, written now, has no
    closing pilot, and writing it again would not add one. The words say why there is no pilots' fit without calling
    the file an old one."""
    from dac.model import spec as mkspec
    s = ST.defaults()
    s["dac"] = dict(s.get("dac") or {}, source="Test files")
    rate = next(p for p in DS.plans("noise", s) if p.name == "zero").spec.rate
    weak = mkspec("sine", rate, bits=24, level=-150.0, freq=997.0, dither="off", seed=1)
    raw, man = _run(tmp_path, monkeypatch, Plan("weak", weak, seconds=READ_S, ranges="one", pilots=False))
    assert man.files[0].closing_pilot_at is None
    m = raw.meta["parts"][0]["meta"]
    assert "pilotFit" not in m
    why = m["pilots"]["why"]
    assert why != DS.NO_CLOSING_PILOT_WORDS + "." and "written before" not in why, why


def test_reanalysis_does_not_time_a_pcm_part_by_a_saved_header_pilot_alone(tmp_path, monkeypatch):
    """A Raw saved before PCM files carried a closing pilot holds a fit from the header's pilot alone: one pilot can't
    bound the DAC's drift over the part [design 8.5], so reanalysis gives that part no grid and says why, as a new run
    with such a file does."""
    raw, row, sent = _zero_part(tmp_path, monkeypatch)
    old = DS_capture(raw, row)
    old.meta["pilotFit"]["source"] = "pilots: the file's header pilot (4.3)"
    old.meta.pop("closingPilot", None)
    zp = analyse_part("zero", sent, old)
    assert zp.grid is None
    assert "header's pilot alone" in " ".join(zp.capture.meta["analysis"]["why"])
