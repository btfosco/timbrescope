"""A restore record file whose pid is not a whole number (null, a list, an infinite number) is a damaged file like
any other: skipped by read_records and pending, listed by unreadable, never stopping the records of other devices
from being read and applied [the reader's own contract in dac/sink/restore.py]."""
import json

import pytest

from dac.sink import restore

FOUND = {"volumeDb": {"L": -20.0, "R": -20.0}}


def _layout(tmp_path):
    devfile = tmp_path / "devices.json"
    restore.write_file_devices(devfile, {"dev-a": dict(FOUND), "dev-c": dict(FOUND)})
    rd = tmp_path / "records"
    for dev in ("dev-a", "dev-c"):
        rec = restore.RestoreRecord(device_id=dev, device_name="Test DAC", settings=dict(FOUND),
                                    applier=f"file:{devfile}", pid=1)
        restore.atomic_write_json(restore.record_path(rd, dev), rec.to_json())
    return devfile, rd


# sorted before, between and after the two healthy records
@pytest.mark.parametrize("name", ["restore-0000.json", "restore-dev-b.json", "restore-zzzz.json"])
@pytest.mark.parametrize("pid", [None, [1], "Infinity"])
def test_a_record_with_a_bad_pid_does_not_hide_the_others(tmp_path, name, pid):
    devfile, rd = _layout(tmp_path)
    bad = rd / name
    text = json.dumps({"version": 1, "deviceId": "dev-b", "deviceName": "", "settings": {},
                       "applier": f"file:{devfile}", "pid": 0})
    text = text.replace('"pid": 0', '"pid": ' + ("Infinity" if pid == "Infinity" else json.dumps(pid)))
    bad.write_text(text)
    with pytest.raises(ValueError):
        restore.read_record(bad)
    assert sorted(r.device_id for _, r in restore.read_records(rd)) == ["dev-a", "dev-c"]
    assert restore.unreadable(rd) == [bad]
    now, later = restore.pending(rd, attached=["dev-a", "dev-b", "dev-c"])
    assert sorted(r.device_id for _, r in now) == ["dev-a", "dev-c"] and later == []
    assert bad.exists()                                   # kept for the person to see and dismiss
