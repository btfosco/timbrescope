"""A reset() from another thread landing between the native loader's look at its failure cache and its read of the
entry must not make the availability lookup raise: _library() never raises (the module's own contract)."""
from dac import native as N


class _ClearedAfterRead(dict):
    """A failure cache that another thread's reset() empties right after the first read of it, whichever way it is
    read: the interleaving a concurrent reset can produce."""

    def __init__(self, *a):
        super().__init__(*a)
        self.armed = True

    def _after(self, value):
        if self.armed:
            self.armed = False
            N.reset()                       # what the other thread does, between this read and the next
        return value

    def __contains__(self, key):
        return self._after(dict.__contains__(self, key))

    def __getitem__(self, key):
        return self._after(dict.__getitem__(self, key))

    def get(self, key, default=None):
        return self._after(dict.get(self, key, default))


def test_failure_lookup_survives_reset_between_reads(monkeypatch, tmp_path):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path))
    monkeypatch.delenv(N.ENV_SWITCH, raising=False)
    monkeypatch.delenv(N.ENV_CC, raising=False)
    N.reset()
    path = N.cache_dir() / N.library_name()
    key = (str(path), "")
    why = "no compiler (a test's stand-in reason)"
    cache = _ClearedAfterRead({key: why})
    cache.armed = False
    monkeypatch.setattr(N, "_failed", cache)
    cache.armed = True
    try:
        lib, got_path, got_why = N._library()
    finally:
        N.reset()
    assert lib is None and got_path is None
    assert got_why == why
