"""The test-file route checks the whole set it is about to write before it removes anything [design 4.3; docs/api.md,
Test files]: a file of someone else's under a name a later file of the set would take is refused with the earlier set
left as it was, every file of it and its manifest.

Demo construction: qa403.analyzer.QA403 over a FakeAnalyzer, an engine.Ctx with settings from app.settings.defaults()."""
import pytest

import dac.native as N
from app import dacsource as DS
from app import engine as E
from app import settings as ST
from dac.files.manifest import MANIFEST_NAME
from dac.run import Plan
from dac.sink import files as FS
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _settings():
    s = ST.defaults()
    s["dac"] = dict(s.get("dac") or {}, source="Test files", acquisitionS=0.3, zero="Dither alone (AES17)")
    s["noise"]["mains"] = 50
    return s


def test_a_later_name_in_the_way_is_refused_before_the_earlier_set_is_touched(tmp_path):
    s = _settings()
    ps = DS.plans("noise", s)
    assert len(ps) >= 2
    folder = tmp_path / "files"
    # the earlier set: the first part's file alone, written for a longer reading than the run's (other bytes than the
    # run would write in its place)
    FS.write_set(folder, [Plan(ps[0].name, ps[0].spec, seconds=0.5, ranges="one")], "wav")
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    # someone's own file, under the name the run's second file would take
    theirs = folder / f"0002-{FS._slug(ps[1].name)}.wav"
    theirs.write_bytes(b"not one of the set's own")
    fake = FakeAnalyzer(realtime=False, seed=5)
    qa = QA403(fake, sample_rate=48000, settle_s=0.02, relock_s=0.0)
    qa.connect()
    ctx = E.Ctx(qa=qa, settings=s, pause=lambda w, d: None)
    ctx.dac_state_dir = tmp_path / "state"
    ctx.dac_files_dir = folder
    with pytest.raises(DS.Refusal) as e:
        DS.acquire(ctx, "noise")
    assert e.value.code == FS.IN_THE_WAY and theirs.name in e.value.words
    after = {p.name: p.read_bytes() for p in folder.iterdir() if p.name != theirs.name}
    assert after == before and MANIFEST_NAME in after
    assert theirs.read_bytes() == b"not one of the set's own"
