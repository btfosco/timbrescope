"""A close (or a failed open) that can't put the device's settings back hands the record to its guard [design 4.1]:
the writer's lock is let go before the guard is told, so the guard does not take the still-running measuring process
for a live holder of sole use and refuse to write. The guard then puts the settings back while that process lives,
and removes the record. The simulated device's refused writes are the program's own [design T17]."""
import pytest

from dac.errors import OpenRefused
from dac.sim import presets
from dac.sink import restore
from dac.sink.base import OpenRequest

SLOW = "sim-slow-filter"


def _sink(tmp_path):
    return presets.demo_sink(tmp_path / "state", guard=True)


@pytest.mark.parametrize("refusals", [restore.APPLY_TRIES, restore.APPLY_TRIES + 1])
def test_a_close_that_cannot_restore_lets_the_guard_restore_while_the_process_lives(tmp_path, refusals):
    sink = _sink(tmp_path)
    st = sink.open(OpenRequest(SLOW, 48000, 24))
    try:
        assert sink.state(SLOW)["volumeDb"] == {"L": 0.0, "R": 0.0}
        sink.set_state(SLOW, refuse_writes=refusals)    # the close's own attempts are all ignored
        st.close()
        assert st.restored_ok is False                  # the close itself could not put them back
        assert st.guard.proc.returncode == 0            # the guard did, with this process still alive
        after = sink.state(SLOW)
        assert after["volumeDb"] == {"L": -12.0, "R": -12.0}
        assert after["soleUse"] is None
        assert restore.read_records(sink.state_dir) == []
        assert not restore.held_here(st.record_path)
    finally:
        if st.guard is not None and st.guard.alive():
            st.guard.kill()
        restore.remove(st.record_path)


def test_an_open_refused_after_changes_lets_the_guard_restore_when_its_own_attempts_fail(tmp_path, monkeypatch):
    sink = _sink(tmp_path)
    # The device holds its rate still (the open is refused at read-back) and ignores the open's own attempts to put
    # the settings back; the guard then does it.
    sink.set_state(SLOW, stuck=["rate"])
    real = restore.apply

    def refusing(rec, *a, **k):
        sink.set_state(SLOW, refuse_writes=restore.APPLY_TRIES)
        return real(rec, *a, **k)

    monkeypatch.setattr(restore, "apply", refusing)
    with pytest.raises(OpenRefused):
        sink.open(OpenRequest(SLOW, 96000, 24))
    monkeypatch.undo()
    after = sink.state(SLOW)
    assert after["volumeDb"] == {"L": -12.0, "R": -12.0}
    assert after["soleUse"] is None
    assert restore.read_records(sink.state_dir) == []
