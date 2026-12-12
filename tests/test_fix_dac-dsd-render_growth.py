"""A rendered stream whose filter state grows steadily is not issued [design 5.5 "Whole-stream stability"; design
15.2's watch: four times the largest state at the highest level, or any steady growth], on either channel and from
the cache; a flat state with the same largest value is issued.

Everything that runs the modulator points TIMBRESCOPE_NATIVE_DIR at a temporary folder first and is skipped, saying
why, when no C compiler can build the compiled loop. The planted traces (a clip-free rise from 0.3 to 1.1 times the
profile's largest state, under the watch's four times; and the same largest value held flat) are the program's own."""
import dataclasses

import numpy as np
import pytest

from conftest import need_native

from dac import model as M
from dac.dsd import profiles as P
from dac.errors import SignalRefused
from pathlib import Path  # noqa: E402
from conftest import run_native_dir  # noqa: E402

DSD64 = 2822400


@pytest.fixture(scope="module")
def native(tmp_path_factory):
    folder = Path(run_native_dir())
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TIMBRESCOPE_NATIVE_DIR", str(folder))
        from dac import native as N
        N.reset()
        need_native("the compiled modulator loop")
        yield folder
        N.reset()


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path):
    import os
    if "TIMBRESCOPE_NATIVE_DIR" not in os.environ:
        monkeypatch.setenv("TIMBRESCOPE_NATIVE_DIR", str(tmp_path / "native"))


def _spec():
    return M.spec("sine", DSD64, bits=1, fmt="dsd", level=-6.0, profile="quiet", seed=3)


def _plant(monkeypatch, channel, shape):
    """The modulator as it is, with channel `channel`'s state trace replaced by `shape` ("rise" or "flat") times the
    profile's largest state."""
    from dac.dsd import render as R
    real = R.modulate
    top = P.profile("quiet", DSD64).max_state
    seed = R.channel_seed(_spec().seed, channel)

    def run(x, loop, dither):
        r = real(x, loop, dither)
        if dither.seed != seed:
            return r
        n = len(r.state_trace_max)
        t = np.linspace(0.3, 1.1, n) if shape == "rise" else np.full(n, 1.1)
        return dataclasses.replace(r, state_trace_max=t * top, max_state=1.1 * top)
    monkeypatch.setattr(R, "modulate", run)


@pytest.mark.parametrize("channel", [0, 1])
def test_steady_growth_on_either_channel_is_not_issued(native, monkeypatch, channel):
    from dac.dsd import render as R
    _plant(monkeypatch, channel, "rise")
    with pytest.raises(SignalRefused) as e:
        R.render(_spec(), seconds=0.2)
    assert e.value.code == "unstable"
    st = R.render(_spec(), seconds=0.2, allow_unstable=True)
    assert st.counts["watch"]["ok"] is False and st.counts["void"] is False
    assert st.counts["maxState"] <= st.counts["watch"]["limit"]          # under four times: the growth alone


def test_a_flat_state_with_the_same_largest_value_is_issued(native, monkeypatch):
    from dac.dsd import render as R
    _plant(monkeypatch, 1, "flat")
    st = R.render(_spec(), seconds=0.2)
    assert st.counts["watch"]["ok"] is True


def test_growth_kept_in_the_cache_is_not_issued_and_old_entries_are_not_used(native, monkeypatch, tmp_path):
    from dac.dsd import render as R
    s = _spec()
    with monkeypatch.context() as mp:
        _plant(mp, 0, "rise")
        kept = R.render(s, seconds=0.2, cache_dir=tmp_path, allow_unstable=True)
        assert kept.counts["watch"]["ok"] is False
        with pytest.raises(SignalRefused) as e:
            R.render(s, seconds=0.2, cache_dir=tmp_path)
        assert e.value.code == "unstable"
    # an entry made before the growth was watched (the name of the version before) is not read: a stream is made again
    # and judged
    for f in tmp_path.glob("dsd-*.npz"):
        f.unlink()
    with monkeypatch.context() as mp:
        mp.setattr(R, "RENDER_VERSION", R.RENDER_VERSION - 1)
        mp.setattr(R, "_counts", lambda per, prof: dict(_old_counts(per, prof)))
        _plant(mp, 0, "rise")
        R.render(s, seconds=0.2, cache_dir=tmp_path)
    assert len(list(tmp_path.glob("dsd-*.npz"))) == 1
    _plant(monkeypatch, 0, "rise")
    with pytest.raises(SignalRefused) as e:
        R.render(s, seconds=0.2, cache_dir=tmp_path)
    assert e.value.code == "unstable"


def _old_counts(per, prof):
    """The counts as made before the growth was watched: the four times alone."""
    from dac import thresholds as T
    max_state = max((p["maxState"] for p in per.values()), default=0.0)
    limit = T.MOD_STATE_WATCH_TIMES * prof.max_state
    return {"clips": [sum(p["clips"][k] for p in per.values()) for k in range(prof.loop.order)],
            "overloads": int(sum(p["overloads"] for p in per.values())), "maxState": float(max_state),
            "void": bool(any(p["void"] for p in per.values())),
            "watch": {"limit": float(limit), "ok": bool(max_state <= limit)}, "earlyStates": int(prof.early),
            "channels": per}
