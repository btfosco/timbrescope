"""[AES17 6.3.2]: THD+N against frequency is swept at -1 dB re L1 first, and "then repeated" at -20 dB: the plan plays
every -1 dB point before the first -20 dB point (a DAC whose settling depends on level sees the clause's order)."""
from app import dacsource as DS
from app import settings as ST


def _settings(**dac):
    s = ST.defaults()
    s["dac"] = dict(s.get("dac") or {}, **dac)
    return s


def test_the_minus_1_db_sweep_plays_before_the_minus_20_db_sweep():
    for fmt in ({"rate": 48000, "bits": 24}, {"rate": 96000, "bits": 16}):
        names = [p.name for p in DS.plans("tvf", _settings(**fmt), l1_dbfs=-0.5)]
        level = [n.rsplit(":", 1)[1] for n in names]
        assert set(level) == {"-1", "-20"}, names
        last_1 = max(i for i, v in enumerate(level) if v == "-1")
        first_20 = min(i for i, v in enumerate(level) if v == "-20")
        assert last_1 < first_20, names
