import time

import numpy as np
import pytest

from app.backend import Backend, columns
from qa403 import measure as M


def wait_for(b, n, seq=0, timeout=10):
    got, t0 = [], time.monotonic()
    while len(got) < n and time.monotonic() - t0 < timeout:
        p = b.latest_after(seq)
        if p is not None:
            got.append(p)
            seq = p["seq"]
        else:
            time.sleep(0.01)
    assert len(got) == n, f"only {len(got)} payloads"
    return got


def demo():
    b = Backend(demo=True, demo_realtime=False)
    st = b.connect()
    assert st["connected"] and st["demo"]
    return b


def test_columns_take_the_max_and_min_of_each_column():
    f = np.arange(0, 24001, 1.0)
    db = -100 + np.zeros_like(f)
    db[1000] = -3.0
    mx, mn = columns(f, db, cols=100, fmin=10, fmax=24000)
    assert max(mx) == -30 and min(mn) == -1000 and len(mx) == 100


def test_silent_live_reads_the_noise():
    b = demo()
    st = b.start({"tone": False, "inputRange": 0, "block": 8192, "window": "Hann"})
    assert st["running"] and not st["armed"]
    p = wait_for(b, 2)[-1]
    assert p["tone"] is None and set(p["read"]["L"]) == {"rms", "a", "dc"}
    assert p["read"]["L"]["rms"] < -100 and len(p["spec"]["Lmx"]) == p["cols"]
    b.shutdown()


def test_a_tone_needs_the_hookup_confirmed_and_stays_under_the_ceiling():
    b = demo()
    assert "error" in b.start({"tone": True, "freq": 1000, "level": -6, "block": 8192})
    assert "error" in b.start({"tone": True, "freq": 1000, "level": 3, "confirmed": True, "block": 8192})
    assert not b.status()["armed"] and not b.status()["running"]
    st = b.start({"tone": True, "freq": 1000, "level": -6, "channels": "LR", "wiring": "balanced", "inputRange": 6,
                  "block": 8192, "window": "Hann", "confirmed": True})
    assert st["running"] and st["armed"] and st["wiring"] == "balanced"
    ps = [p for p in wait_for(b, 4) if p["settled"]]
    for c in "LR":
        assert ps[-1]["read"][c]["fund"] == pytest.approx(-6.0, abs=0.02)
        assert ps[-1]["read"][c]["phase"] is not None
    assert "error" in b.set_tone(1000, 2.0)                    # above the ceiling: refused, the tone carries on
    assert b.set_tone(2000, -6)["freq"] == pytest.approx(2000, abs=6)
    ps = wait_for(b, 6, ps[-1]["seq"])
    assert ps[-1]["tone"] == pytest.approx(2000, abs=6)
    st = b.stop()
    assert not st["running"] and not st["armed"]
    b.shutdown()


def test_window_changes_apply_to_the_next_block_and_ranges_restart_the_stream():
    b = demo()
    b.start({"tone": True, "freq": 1000, "level": -10, "channels": "L", "wiring": "unbalanced", "inputRange": 6,
             "block": 8192, "window": "Hann", "confirmed": True})
    p = wait_for(b, 1)[-1]
    assert b.set_window("Flat top") == {"window": "Flat top"}
    assert "error" in b.set_window("Nope")
    assert b.set_range(0) == {"inputRange": 0}
    ps = wait_for(b, 8, p["seq"])
    assert ps[-1]["window"] == "Flat top" and ps[-1]["inputRange"] == 0 and ps[-1]["segment"] == 2
    b.shutdown()
    assert b.qa is None
