"""0.14.0 moved the DAC check page onto the shared presentation and changed no other page: every one of the other
eleven pages' presentations of every existing fixture is the one main (0.13.0) gave, hash for hash
(tests/fixtures/present/make_main_presentations.py made the table from main's source). A difference meant on another
page is listed in MEANT with what it is, and said in the changes; there is none. (The table was made again from 0.17.1,
whose words guard changed these pages' words on purpose: what changed is said in docs/changes.md under 0.17.1; and again
after 0.18.0 by the build that writes a figure one way: every presentation gained the run's lines for the history strip
(headline), a level above nought its "+", the two channels of one reading one place, a DAC record its rows of one
figure (once) and each reading one way on the page, a DAC crosstalk sweep its view at full level and its rows (align),
a note many neighbouring steps share its groups; nothing else moved, string by string.) (And again in 0.25.0: a converter's record sections carry the places of their rows of a person's typed words,
`typed`, the mark every later pass honours; 320 hashes moved, nothing else: the strict proof against 0.24.0 takes the
mark out and finds only the renamed phrases.) (And in 0.26.0, by part 4 of the names: 109 hashes moved; the strict
proof against 0.25.0 finds only the renamed phrases, every id the same, and one converter card's line "re 997 Hz"; its fix
round, 459 more: the presentation's `typed` holds every word of the run a person typed or named with a figure or a
bracket in it, so that none is read out as AES17's L1 or L2.) (And in 0.27.0, by the owner's decision of 11 December: 55
hashes moved, the five converter runs whose comparison of harmonics on two input ranges found nothing over the noise,
on each of their eleven pages: that check's members whose kept evidence shows nothing over the noise on either range,
and their rows, cells and record lines, are noted, "nothing above the noise"; the strict proof against 0.26.0 finds
every id the same and nothing else moved.) (And in 0.29.0, the prose and guard pass: 449 hashes moved; the strict
proof against 0.28.0 finds every key, id, number and standing the same, six strings of prose changed ("result" and
"acquisition" where they said "reading", "DUT gain (input-referred)" for "External gain"), one section added (a
converter sweep's record gives "The record", the DAC's answers, as a single-level run's does), one record row named as
the list names its setting ("DUT input word length", was "The DAC's input word length") and the format not asked
said as "Not asked" (was "— (not given)").) (And in 0.38.0, saved not kept, the owner of 16 December 2026: 198
hashes moved; the strict proof against 0.37.0 finds no structure, number, flag level or order moved and every differing
string a keep→save word: "kept" said "saved", "(shortened: the run's record keeps it whole)" said "(shortened: the whole
is saved in the run's record)", the check "Note kept with the run" named "Note saved with the run".) (And in 0.39.0, the Mac-to-DAC path said for a
first-time reader: 453 hashes moved; the strict proof against 0.38.0 finds every key, id, number, standing and order the
same and the strings changed only so: a field of the person's left empty "not entered" (it was "— (not given)", "—
(not stated)", "not stated", "Not stated", "Not asked"), "5 min, as entered, not timed", the noted mark "•" (was "i"),
the view "Clock timing" (was "Clock"), "not judged"'s one reason "the analyzer's characterisation has no figure for
them" (or "for it" on a card), a card limited by the analyzer which way the DAC's own lies only where the reading
carries a bound ("DAC's own ≤ this, only 4.5 dB clear", it said "only 4.5 dB clear of the analyzer's own"; with a bound
and no margin "the DAC's own is at or below this"), and where it carries none "no bound can be given either way" or "no
bound: analyzer harmonics may cancel the DAC's" with the reading's own words added as `whyWhole`; a level check held
against an earlier run with no maker's figure gains `finding` "held against an earlier run's 2 V"; "the true value lies
in this range", and repeated by-tone heads numbered ("pair 1", "pair 2"). No key, id, number, standing or order moved;
the only keys added are `whyWhole` and `finding`. The second fix round moved 90 more by words alone: a limited
reading with no bound always "no bound can be given either way", its own reason in `whyWhole`; a characterisation
saved and used that has no figure for some readings says characterising again gives none, with no button; a label
typed by hand among `typed`.) (And in 0.48.0, the analogue pages for a first-time reader: 122 hashes moved by words
alone; the proof against 0.47.0's words finds no structure and no non-string value moved, only the names decided
("Wideband residual", "Sidebands", "Fitted signal and residual", "AM component", "FM component", "Multitone TD", "DC
span"), "phase" before an angle, and IMD's low tone named "Away from mains".)"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent / "fixtures" / "present"
sys.path.insert(0, str(HERE))

import make_main_presentations as MK  # noqa: E402

from app import present as PR  # noqa: E402

MAIN = json.loads((HERE / "main_presentations.json").read_text(encoding="utf-8"))
MEANT: dict = {                                      # "<fixture>|<page>": what differs from main, and why it is meant
    # (0.52.0, how a reading is graded, G3) a two-tone product under the noise is given in the products table below the
    # level it would be seen at, as Three-tone's are, with Three-tone's note: no other string, number or id moves
    **{f"pages_{n}.json.gz|imd": "a product under the noise at its threshold" for n in ("an_imd_ccif", "an_imd_din", "an_imd_smpte", "ax_imd_dim")},
    # (0.52.0, small points T2) a DAC's Intermodulation presentation gains `pairs`, each pair's products for the markers of
    # its Spectrum view; with that key taken out the hash is main's (tests/test_small_points_052.py)
    **{f"pages_{n}.json.gz|imd": "the pairs' products for the Spectrum view's markers" for n in ("dc_imd", "dx_imd")},
    # (0.52.0, small points T4e) an analogue Data logging run's `mode` gains `recalc` false and `recalcWhy`: with those two
    # taken out the hash is main's (tests/test_small_points_052.py)
    **{f"pages_{n}.json.gz|trend": "Recalculate offered off, with its cause" for n in ("an_trend", "an_trend_stopped", "ax_trend_hand")},
    # (the DAC corrections) out-of-band noise not judged gives its reading's own cause in `whyWhole`, on its two cards, and
    # `judgesOwn` is true, a characterisation now holding a figure for it: with those put back the hash is main's
    # (tests/test_dacfix_ae_out_of_band_noise.py)
    **{f"pages_{n}.json.gz|oob": "out-of-band noise not judged, with its reading's own cause"
       for n in ("dc_oob", "dc_oob_192k", "dc_oob_44k", "dx_oob_drop", "dx_oob_nochar")},
    # (Result layout) the line under the largest line says each channel's figure (the left channel's stood for both): with
    # that one line put back the hash is main's (test_the_largest_line_s_reason_alone_moved)
    **{f"pages_{n}.json.gz|noise": "each channel's own figure under the largest line" for n in ("an_noise_c", "ax_noise_50", "ax_noise_dbu", "ax_noise_eg")},
}


def test_the_table_covers_every_fixture_and_page_main_drew():
    keys = {f"{n}|{m}" for n, r in MK.fixtures() for m in MK.pages_of(r)}
    assert set(MAIN) <= keys and len(MAIN) > 400


@pytest.mark.parametrize("page", MK.PAGES)
def test_every_other_page_s_presentation_is_main_s(page):
    differ = []
    for n, r in MK.fixtures():
        if page not in MK.pages_of(r):
            continue
        key = f"{n}|{page}"
        pr = PR.present(page, MK.got_of(r))
        if pr is None:
            if key in MAIN:
                differ.append(key + ": vanished")    # (a presentation main gave that this one no longer gives)
            continue
        if key not in MAIN:
            differ.append(key + ": no baseline")      # (a presentation main gave none of is never passed over)
        elif MK.digest(pr) != MAIN[key] and key not in MEANT:
            differ.append(key)
    assert differ == [], differ


@pytest.mark.parametrize("name", ("an_noise_c", "ax_noise_50", "ax_noise_dbu", "ax_noise_eg"))
def test_the_largest_line_s_reason_alone_moved(name):
    n, r = next((n, r) for n, r in MK.fixtures() if n == f"pages_{name}.json.gz")
    pr = PR.present("noise", MK.got_of(r))
    f = next(f for f in pr["figures"] if f["id"] == "largestLine")
    figure = {c: x["why"].split()[0] for c, x in f["per"].items()}
    assert f["said"]["reason"] == f"L: {figure['L']}, R: {figure['R']} dB over the noise round it"
    f["said"]["reason"] = f["why"]                     # (the left channel's alone)
    assert MK.digest(pr) == MAIN[f"{n}|noise"]


def test_the_test_sees_a_change_to_another_page():
    """The control: one word of the Level & distortion page changed, and the hash no longer matches."""
    n, r = next((n, r) for n, r in MK.fixtures() if (r.get("results") or {}).get("dac"))
    pr = PR.present("thd", MK.got_of(r))
    assert MK.digest(pr) == MAIN[f"{n}|thd"]
    pr["line"] = dict(pr.get("line") or {}, text="changed")
    assert MK.digest(pr) != MAIN[f"{n}|thd"]


def test_the_test_fails_on_a_presentation_that_has_vanished(monkeypatch):
    """The control: a page that no longer presents a fixture main presented fails, never passed over."""
    monkeypatch.setattr(PR, "present", lambda page, got: None)
    with pytest.raises(AssertionError, match="vanished"):
        test_every_other_page_s_presentation_is_main_s("thd")
