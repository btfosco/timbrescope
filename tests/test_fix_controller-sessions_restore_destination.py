"""A restore record names the file its applier writes [design 4.1]: a simulated device's record may name only the
devices' state file kept beside the records (dac.sink.simulated.STATE_FILE), and a records' folder that is a link to
somewhere else is refused before anything is opened there. Either way the record is kept and refused, and no lock or
state file is written (the program's own rule).

Simulated devices only, in the test's own temporary folder."""
import json
import os

import pytest

from dac.sim import presets
from dac.sink import restore, simulated


def _files(top):
    return sorted(str(p.relative_to(top)) for p in top.rglob("*"))


def _foreign(state, dev, target):
    rec = restore.RestoreRecord(dev.id, dev.name, {"rate": 44100}, f"{simulated.APPLIER_KIND}:{target}", pid=999999)
    return restore.atomic_write_json(restore.record_path(state, dev.id), rec.to_json())


def test_a_simulated_record_naming_another_file_in_the_dac_folder_is_refused_and_nothing_is_written(tmp_path):
    state = tmp_path / "dac" / "devices"
    sink = presets.demo_sink(state, guard=False)
    dev = sink.list_devices()[0]
    for target in (tmp_path / "dac" / "other.json", state / "elsewhere.json", state / "sub" / simulated.STATE_FILE):
        p = _foreign(state, dev, target)
        before = _files(tmp_path)
        with pytest.raises(restore.OutsideFolder):
            restore.apply_file(p, tries=2, wait_s=0.0)
        assert _files(tmp_path) == before, target            # no lock, no state file, no folder made
        assert not target.exists() and p.exists()
        restore.remove(p)
    # the record naming the state file beside the records is applied as before
    st = json.loads((state / simulated.STATE_FILE).read_text())
    st[dev.id]["rate"] = 96000
    (state / simulated.STATE_FILE).write_text(json.dumps(st))
    p = _foreign(state, dev, state / simulated.STATE_FILE)
    assert restore.apply_file(p, tries=2, wait_s=0.0) and not p.exists()
    assert json.loads((state / simulated.STATE_FILE).read_text())[dev.id]["rate"] == 44100


def test_a_redirected_records_folder_is_refused_before_anything_is_opened(tmp_path):
    real = tmp_path / "elsewhere" / "dac" / "devices"
    sink = presets.demo_sink(real, guard=False)
    dev = sink.list_devices()[0]
    p0 = _foreign(real, dev, real / simulated.STATE_FILE)
    (tmp_path / "config" / "dac").mkdir(parents=True)
    link = tmp_path / "config" / "dac" / "devices"
    os.symlink(real, link)
    p = link / p0.name
    before = _files(tmp_path / "elsewhere")
    state = (real / simulated.STATE_FILE).read_bytes()
    with pytest.raises(restore.OutsideFolder):
        restore.apply_file(p, tries=2, wait_s=0.0)
    assert _files(tmp_path / "elsewhere") == before and (real / simulated.STATE_FILE).read_bytes() == state
    assert p0.exists()
    # a link standing for the DAC folder that holds the records' folder is refused alike
    os.unlink(link)
    os.rmdir(tmp_path / "config" / "dac")
    os.symlink(real.parent, tmp_path / "config" / "dac")
    with pytest.raises(restore.OutsideFolder):
        restore.apply_file(tmp_path / "config" / "dac" / "devices" / p0.name, tries=2, wait_s=0.0)
    assert _files(tmp_path / "elsewhere") == before and (real / simulated.STATE_FILE).read_bytes() == state
