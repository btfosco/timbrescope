"""The text a person reads from X14, X5 and X9 names its sources so they can be looked up: a citation in square
brackets uses a key of docs/dac-sources.md (or [design ...]), and a source with no key there (Audio Science Review,
the Federal Agencies Digital Guidelines Initiative, the Super Best Audio Friends posting standards) is named in full
[design 18; docs/dac-sources.md, "Sources named in words"]."""
import os
import re

import tests.test_dac_beyond_lowlevel as TL
import tests.test_dac_beyond_spectra as TS
from dac import meas
from dac.sim.dac import SimulatedDac

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _keys():
    with open(os.path.join(ROOT, "docs", "dac-sources.md"), encoding="utf-8") as f:
        keys = re.findall(r"^\| ([^|]+?) \| ", f.read(), flags=re.M)
    return sorted({k for k in keys if k not in ("Key", "Form", "---")} | {"design"}, key=len, reverse=True)


KEYS = _keys()


def _bad_citations(texts):
    """Each bracketed citation in the texts that does not start with an indexed key."""
    bad = []
    for t in texts:
        for c in re.findall(r"\[([^\]]+)\]", t):
            if not any(c == k or c.startswith(k + " ") or c.startswith(k + ",") for k in KEYS):
                bad.append((c, t))
    return bad


def _texts(res):
    out = [res.summary]
    for r in res.readings:
        out += list(r.notes)
    rec = res.record if isinstance(res.record, dict) else {}
    if isinstance(rec.get("reading"), str):
        out.append(rec["reading"])
    return out


def test_x14_jtest_names_audio_science_review_and_cites_dunn_an5_by_its_key():
    res = meas.run("lowlevel.x14_jtest", TL._inp(TL._jtest_parts(24, SimulatedDac())))
    texts = _texts(res)
    assert not _bad_citations(texts), _bad_citations(texts)
    head = TL._get(res, "jtest", "L")
    assert any("Audio Science Review" in n for n in head.notes), head.notes
    assert any("[Dunn AN-5 p. 131]" in n for n in head.notes), head.notes
    assert "Audio Science Review" in res.summary and "Audio Science Review" in res.record["reading"]


def test_x5_linearity_names_its_sources_at_every_readable_level():
    parts = {}
    for i, db in enumerate((-5, -20, -60, -100)):
        sig = TS._sig("sine", freq=1000.0, level=float(db))
        parts[f"lin:{db}"] = TS._part(f"lin:{db}", sig, SimulatedDac(seed=i + 1), fs=48000)
    res = meas.run("spectra.x5_linearity", TS._inp(parts))
    texts = _texts(res)
    assert not _bad_citations(texts), _bad_citations(texts)
    for ch in "LR":
        for db in (-5, -20, -60, -100):
            r = TS._get(res, f"linearity:{db}", ch)
            assert not r.is_dash and any("Audio Science Review" in n for n in r.notes), (db, r.notes)
        assert any("Federal Agencies Digital Guidelines Initiative" in n
                   for n in TS._get(res, "linearityStd", ch).notes)
        assert any("[AP 2700 p. 474]" in n for n in TS._get(res, "linearityFitted", ch).notes)


def test_x9_at_48_khz_names_the_super_best_audio_friends_posting_standards():
    sig = TS._sig("sine", rate=48000, freq=19100.0, level=-1.0)
    part = TS._part("wide", sig, SimulatedDac(), fs=192000)
    res = meas.run("spectra.x9_wide", TS._inp({"wide": part}))
    texts = _texts(res)
    assert not _bad_citations(texts), _bad_citations(texts)
    notes = TS._get(res, "wideReach").notes
    assert any("not 44.1 kHz" in n and "Super Best Audio Friends" in n for n in notes), notes
