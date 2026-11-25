"""The kept analysed parts under two analyses at once (the program's own cache).

One analysis finds the oldest part in a full cache while another inserts a new part, which evicts the oldest. Taken
apart, the lookup and its promotion let the eviction fall between them, and the promotion then fails (a KeyError, an
HTTP 500 to the caller). Both analyses return their parts.
"""
import threading

import tests.test_dac_app_analyse as TA
from app import dacanalyse as DA
from dac import run as RUN


class _Slow(DA.collections.OrderedDict):
    """A cache that, on the first lookup that finds the watched key, waits (up to a few seconds) for that key's eviction
    before handing it back: the window between lookup and promotion, held open."""

    def __init__(self):
        super().__init__()
        self.watch = None
        self.found = threading.Event()
        self.evicted = threading.Event()

    def get(self, key, default=None):
        got = super().get(key, default)
        if got is not None and key == self.watch and not self.found.is_set():
            self.found.set()
            self.evicted.wait(5.0)
        return got

    def popitem(self, last=True):
        item = super().popitem(last=last)
        if item[0] == self.watch:
            self.evicted.set()
        return item


def test_a_cache_hit_survives_an_eviction_from_another_analysis(tmp_path, monkeypatch):
    b = TA.Bench(tmp_path, fs=48000)
    try:
        raw = TA.make_raw(b, "thd", [RUN.Plan("a", TA._sine(-1.0), 0.5, "one"),
                                     RUN.Plan("b", TA._sine(-3.0), 0.5, "one")])
    finally:
        b.close()
    entries = {e["name"]: e for e in raw.meta["parts"]}
    cache = _Slow()
    monkeypatch.setattr(DA, "_CACHE", cache)
    monkeypatch.setattr(DA, "CACHE_PARTS", 1)

    def run(name):
        return DA._analysed(raw, entries[name], None, False, None, "", [], [])

    first = run("a")
    assert first is not None and len(cache) == 1
    cache.watch = next(iter(cache))
    out, errors = {}, []

    def worker(name):
        try:
            out[name] = run(name)
        except Exception as e:             # noqa: BLE001 - the failure under test
            errors.append(e)

    hit = threading.Thread(target=worker, args=("a",))
    hit.start()
    assert cache.found.wait(30.0)
    new = threading.Thread(target=worker, args=("b",))
    new.start()
    hit.join(60.0)
    new.join(60.0)
    assert not errors, errors
    assert out["a"] is not None and out["a"][0].name == "a"
    assert out["b"] is not None and out["b"][0].name == "b"
    assert len(cache) == 1
