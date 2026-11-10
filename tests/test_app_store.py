import numpy as np
import pytest

from app import settings as ST
from app.engine import Raw
from app.store import Store


def test_sessions_and_runs_round_trip(tmp_path):
    st = Store(tmp_path)
    s = st.new_session({"name": "Preamp rev B"}, ST.defaults())
    assert s.id.endswith("preamp-rev-b") and (s.path / "session.json").exists()
    raw = Raw("thd", 48000, {"L": np.ones((2, 8), np.float32), "R": np.zeros((2, 8), np.float32)}, {"f": 1000.0, "steps": [{"a": None}]})
    info = s.add_run("thd", ST.defaults(), raw, {"summary": "THD+N −107 dB"}, {"pass": True})
    assert info["id"] == "r0001" and info["verdict"] is True and info["wiring"] == "balanced, stereo"
    s._raw_cache.clear()
    back = s.raw("r0001")
    assert back.meas == "thd" and back.fs == 48000 and back.meta["f"] == 1000.0 and back.meta["steps"][0]["a"] is None
    assert np.array_equal(back.arrays["L"], raw.arrays["L"])
    assert s.run_record("r0001")["results"]["summary"] == "THD+N −107 dB"
    s.log("hookup", "Confirmed")
    s2 = st.open_session(s.id)
    assert [r["id"] for r in s2.runs] == ["r0001"] and s2.data["log"][-1]["kind"] == "hookup"
    assert st.list_sessions()[0]["runs"] == 1
    s2.delete_run("r0001")
    assert s2.runs == [] and not (s2.path / "runs" / "r0001.npz").exists()
    with pytest.raises(KeyError):
        st.open_session("../etc")
    st.delete_session(s.id)
    assert st.list_sessions() == []
