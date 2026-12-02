"""Every page of the window read as a bench user reads it, in a rendering browser (tests/browser.py): a DAC run (the
converter's pages) and an analogue run (the analogue's), each page of the sidebar opened in turn and every run of text,
hover line and label it holds collected (the Guide aside: it keeps the documents' references).

What is tested: no design-document section, book page or standard's clause number anywhere the window shows text (a
standard may be named)."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from browser import READY, Browser, need_browser, serve_run  # noqa: E402
from test_present_ux import ux  # noqa: E402

pytestmark = need_browser

# every page in the sidebar, opened in turn: its text (outside the Guide) and its hover lines and labels
COLLECT = r"""
(async function () {
  var sleep = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
  var pages = [];
  document.querySelectorAll('#nav [data-act=nav][data-page]').forEach(function (b) { var p = b.getAttribute('data-page'); if (pages.indexOf(p) < 0) pages.push(p); });
  var out = {}, seen = {};             // a text or a label is given once, under the first page that shows it (the
  var once = function (t) { if (seen[t]) return false; seen[t] = 1; return true; };      // whole answer stays small)
  for (var k = 0; k < pages.length; k++) {
    var page = pages[k], b = document.querySelector('#nav [data-act=nav][data-page="' + page + '"]');
    b.click();
    for (var i = 0; i < 60 && QA.page() !== page; i++) await sleep(100);
    await sleep(700);
    QA.renderNow();
    var texts = [], attrs = [];
    var w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), n;
    while ((n = w.nextNode())) {
      var el = n.parentElement;
      if (!el || el.closest('#guide, script, style, template')) continue;
      var t = n.nodeValue.replace(/\s+/g, ' ').trim();
      if (t && once(t)) texts.push(t);
    }
    document.querySelectorAll('[title], [aria-label]').forEach(function (x) {
      if (x.closest('#guide')) return;
      ['title', 'aria-label'].forEach(function (a) { var t = x.getAttribute(a); if (t && once(t)) attrs.push(t); });
    });
    out[page] = { texts: texts, attrs: attrs };
  }
  // fetched in slices, each by a run of its own: the driver's one line of output has a limit
  localStorage.setItem('test-words', JSON.stringify(out));
  return localStorage.getItem('test-words').length;
})()
"""
SLICE = 40000

# what the window may never show: a design document's section, a book's page, a standard's clause
REFERENCES = [
    re.compile(r"of the design\b"), re.compile(r"\[design\b"), re.compile(r"\bDunn\b"), re.compile(r"\bAMH p"),
    re.compile(r"\bpp?\.\s?\d"), re.compile(r"\bAES\d+ (?:[A-Z]\.)?\d+\.\d"), re.compile(r"\(\d+\.\d+\.\d+\)"),
    re.compile(r"\d\.\d+['’]s third way"), re.compile(r"\(\d+\.\d+ reads "), re.compile(r"[a-z] \((?:[1-9]|1[0-2])\.\d\)"),
    re.compile(r"[a-z], (?:[1-9]|1[0-2])\.\d\)"),
]


@pytest.fixture(scope="module")
def pages(tmp_path_factory):
    """{fixture: {page: {"texts": [...], "attrs": [...]}}} for a DAC run (a) and an analogue run (e)."""
    got = {}
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        for name in ("a", "e"):
            tmp = tmp_path_factory.mktemp(f"serve-{name}")
            ctl, srv = serve_run(tmp, ux(name))
            try:
                n = b.run(srv.url + "/", 1440, 900, READY, [{"eval": COLLECT}])[0]
                parts = [b.run(srv.url + "/", 1440, 900, "!!localStorage.getItem('test-words')", [{"eval": f"localStorage.getItem('test-words').slice({i}, {i + SLICE})"}])[0]
                         for i in range(0, n, SLICE)]
                got[name] = json.loads("".join(parts))
            finally:
                ctl.shutdown()
                srv.stop()
    return got


def _found(pages, patterns):
    hits = []
    for name, by_page in pages.items():
        for page, got in by_page.items():
            for t in got["texts"] + got["attrs"]:
                for p in patterns:
                    if p.search(t):
                        hits.append(f"{name}/{page}: {t[:160]}")
    return sorted(set(hits))


def test_every_page_is_collected(pages):
    for name in ("a", "e"):
        assert {"thd", "session", "analyzer", "signal", "recipes"} <= set(pages[name]), sorted(pages[name])
        assert sum(len(got["texts"]) for got in pages[name].values()) > 500


def test_no_design_section_book_page_or_clause_number_anywhere_the_window_shows_text(pages):
    assert _found(pages, REFERENCES) == []


def test_the_references_come_off_words_a_run_kept_and_the_standard_stays_named(tmp_path):
    cases = {
        "THD+N (by the method of AES17 6.3.1)": "THD+N (by the method of AES17)",
        "Crosstalk (AES17 6.5.2)": "Crosstalk",
        "THD+N, dynamic range and polarity (AES17 6.3.1, 6.4.1, 6.2.8)": "THD+N, dynamic range and polarity",
        "Out-of-band noise (AES17 6.4.3, in part)": "Out-of-band noise (AES17, in part)",
        "or 5 minutes (AES17 4.5).": "or 5 minutes.",
        "departs from AES17 5.2.11: the supply": "departs from AES17: the supply",
        "AES17-2020 clause by clause, as far as this bench reaches (10.1 of the design): the DAC check":
            "AES17-2020 clause by clause, as far as this bench reaches: the DAC check",
        "bits (N − 0.8) [Dunn p.109]": "bits (N − 0.8)",
        "(6 dB an octave from 1 kHz, AMH p.88)": "(6 dB an octave from 1 kHz)",
        "are not characterised (7.6 reads 2 to 20): taken": "are not characterised: taken",
        "Signal modulation (6.4.4)": "Signal modulation",
        "The low-level signals of 6.2's third way": "The low-level signals for this check",
        "Capture rate switched (the DAC's capture rate, 7.1).": "Capture rate switched (the DAC's capture rate).",
        "A slip in the stream (7.3) was found": "A slip in the stream was found",
        "a level of 1.5 dB (0.5 of the range) at 2.5 V": "a level of 1.5 dB (0.5 of the range) at 2.5 V",
        "Q (0.71)": "Q (0.71)",
    }
    js = "(function () { var c = " + json.dumps(list(cases)) + "; return c.map(function (s) { return QA.unref(s); }); })()"
    with Browser(tmp_path) as b:
        ctl, srv = serve_run(tmp_path / "s", ux("e"))
        try:
            got = b.run(srv.url + "/", 1280, 800, READY, [{"eval": js}])[0]
        finally:
            ctl.shutdown()
            srv.stop()
    assert dict(zip(cases, got)) == cases


def _all(pages, name, page=None):
    by = pages[name]
    return [t for p, got in by.items() if page in (None, p) for t in got["texts"] + got["attrs"]]


def test_advice_points_to_what_the_page_shows_and_says_what_is_true_where_it_stands(pages):
    # Intermodulation's warning about the mains names "SMPTE low tone": the page shows that setting
    assert "SMPTE low tone" in _all(pages, "e", "imd")
    # Run is live on Level & distortion and Noise & hum; there is no Live button, and a DAC run is never live
    for name in ("a", "e"):
        assert not [t for t in _all(pages, name) if "or Live for" in t]
    # the noise tile names the field it asks for
    assert not [t for t in _all(pages, "e") if "gain under Display for" in t]
    # a DAC run's pages give its format, never one level for signals each page sets itself; the sweep's tones come
    # from the DAC, not "the analyzer plays each tone"
    assert not [t for t in _all(pages, "a") if re.search(r"bit at [−-]?\d+(\.\d+)? dBFS$", t)]
    assert not [t for t in _all(pages, "a", "tvf") if t == "The analyzer plays each tone and measures it."]
    # the analyzer's subtitle never calls a project with a DAC or a device a loopback
    for name in ("a",):
        assert not [t for t in _all(pages, name) if "wired as a balanced stereo loopback" in t]
