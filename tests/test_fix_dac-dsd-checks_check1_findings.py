"""The stored findings of check 1 are what the full check 1 says now, word for word (scripts/dac_profiles/README.md:
remake the findings after a check changes): each repeating stretch with its place and the spacing of its recurrences
[design 5.5, check 1], and the profile's highest level as profiles.py now holds it.

Only the DC that shows anything (0.7, above the highest level of the quiet DSD64 loops) is run, with the dither seed it
has in the full run, so the test takes seconds rather than the full minute and more; the finding's text does not count
the DCs. Everything that runs the modulator points TIMBRESCOPE_NATIVE_DIR at a temporary folder first and is skipped,
saying why, when the compiled loop is turned off or no C compiler can build it; with a compiler found, a build or
self-check that fails is a failure."""
import pytest
from conftest import need_native

from dac import text as X
from dac.dsd import checks as C
from dac.dsd import profiles as P
from pathlib import Path  # noqa: E402
from conftest import run_native_dir  # noqa: E402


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


def _only_dc(key, dc, monkeypatch):
    """Check 1 in full on one DC, with that DC's place (and so its dither seed) in the full list."""
    p = P.profile(*key)
    i = C.dc_values(p).index(dc)
    seeded = C._dither
    monkeypatch.setattr(C, "_dither", lambda prof, j: seeded(prof, j + i))
    return C.check1_no_repetition(key, False, dcs=[dc])


@pytest.mark.parametrize("key", [k for (k, c) in C.PROFILE_FINDINGS if c == "1"])
def test_stored_check1_finding_is_the_full_check1_detail(native, key, monkeypatch):
    o = _only_dc(key, 0.7, monkeypatch)
    assert o.word == C.PROFILE_CHECKS[key]["1"] == "cannot tell"
    assert X.minus(o.detail) == C.PROFILE_FINDINGS[(key, "1")]


def test_stored_check1_finding_names_each_stretch_and_the_highest_level_now_held():
    # the 48 kHz family's quiet DSD64 loop repeats in thousands of stretches: the finding gives their span and the
    # range of their spacings, not the longest one's place with one median spacing
    q48 = C.PROFILE_FINDINGS[(("quiet", 3072000), "1")]
    assert "a 167-bit cycle from sample 701426 to sample 3072000, the longest from sample 709423" in q48
    assert "recurring every 497 to 1000 bits" in q48
    for key in (("quiet", 2822400), ("quiet", 3072000)):
        text = C.PROFILE_FINDINGS[(key, "1")]
        assert f"(peak {X.num(P.profile(*key).highest_amp, n=3)} of full modulation)" in text, key
    # the record says when it was remade and that check 1 was among what changed
    assert C.PROFILE_CHECKS_DATE == "24 November 2026; above DSD256, 31 December 2026"
    assert "again on 24 November" in C.PROFILE_CHECKS_HOW and "check 1's findings" in C.PROFILE_CHECKS_HOW
