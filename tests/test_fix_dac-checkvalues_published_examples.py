"""Five check values of dac/checkvalues.py are figures a publication works as an example: each entry names that
example beside it, and still says the value was recomputed. The examples: [Dunn & Dennis 1994 §3.3.1] (5 ns
peak-to-peak on 12 kHz, -80.51 dB each sideband by model 1; at 4.9 kHz, model 2's 85.10 and 77.53 dB),
[Dunn & Dennis 1994 §3.3.2] (12 ns, -72.9 dB), [Dunn AN-5 p.25] (1 ns RMS on noise at 1 MHz, -44 dB) and
[Dunn AN-5 p.40] (a 3 kHz crest midway between 48 kHz samples, 0.17 dB low)."""
import re
from pathlib import Path

from dac.checkvalues import B

SRC = (Path(__file__).resolve().parents[1] / "dac" / "checkvalues.py").read_text(encoding="utf-8").splitlines()

EXPECTED = {
    "pp5n_12k_each_db": ("[Dunn & Dennis 1994 §3.3.1]", -80.51),
    "pp12n_12k_each_db": ("[Dunn & Dennis 1994 §3.3.2]", -72.9),
    "own_freq_5n_4k9_12k_db": ("[Dunn & Dennis 1994 §3.3.1]", (-85.1, -77.5)),
    "rms1n_noise1MHz_db": ("[Dunn AN-5 p.25]", -44.0),
    "crest_3k_48k_low_db": ("[Dunn AN-5 p.40]", 0.17),
}


def _entry_text(key: str) -> str:
    """The entry's own line and the comment lines straight above it."""
    i = next(n for n, line in enumerate(SRC) if re.match(r'\s*"%s"\s*:' % re.escape(key), line))
    lines = [SRC[i]]
    j = i - 1
    while j >= 0 and SRC[j].strip().startswith("#"):
        lines.insert(0, SRC[j])
        j -= 1
    return " ".join(line.strip() for line in lines)


def test_each_published_example_is_named_beside_its_value():
    for key, (locator, _) in EXPECTED.items():
        assert locator in _entry_text(key), key


def test_the_recomputation_is_still_stated_and_the_values_are_unchanged():
    for key in ("rms1n_noise1MHz_db", "crest_3k_48k_low_db"):
        assert "own arithmetic" in _entry_text(key) or "20 log10" in _entry_text(key), key
    assert B["jitter"]["pp5n_12k_each_db"] == -80.51
    assert B["jitter"]["pp12n_12k_each_db"] == -72.9
    assert B["jitter"]["own_freq_5n_4k9_12k_db"] == (-85.1, -77.5)
    assert B["jitter"]["rms1n_noise1MHz_db"] == -44.0
    assert B["crest_3k_48k_low_db"] == 0.17
