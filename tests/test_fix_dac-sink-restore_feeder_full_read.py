"""The feeder's producer fills whatever room the ring has [design 4.1 buffered feeder; the ring is the program's own]:
a reader that takes one frame from a full ring and then waits for a whole ring's worth is served, never left waiting
on a producer that holds out for a whole chunk of room."""
import time

import numpy as np

from dac.sink import base


def test_a_blocking_read_of_the_whole_capacity_after_one_frame_completes_in_order():
    codes = np.arange(2000, dtype=np.int32).reshape(1000, 2)
    fd = base.Feeder(base.array_feed(codes, 16), capacity=64, chunk=16).start()
    try:
        assert fd.wait_ready(64, timeout=5.0)
        t0 = time.monotonic()
        while fd.available < 64 and time.monotonic() - t0 < 5.0:
            time.sleep(0.005)
        assert fd.available == 64                       # the ring is full
        one = np.empty((1, 2), dtype=np.int32)
        assert fd.read_into(one) == 1 and np.array_equal(one, codes[:1])
        out = np.empty((64, 2), dtype=np.int32)
        t0 = time.monotonic()
        k = fd.read_into(out, block=True, timeout=3.0)
        took = time.monotonic() - t0
        assert k == 64 and np.array_equal(out, codes[1:65]) and fd.underruns == 0
        assert took < 2.0, took
    finally:
        fd.stop()
