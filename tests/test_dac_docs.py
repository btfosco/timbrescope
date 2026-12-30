"""The help and the documents for measuring DACs [design 12.7, 12.11, 11.3; design 0, rule 3]: every topic the DAC
settings and the window name exists, the five new pages have guides in the guides' own form, no check is called
"passed" and no figure outside AES17 carries its name, the wording rules hold, and the README and the protocol notes
say what is true now. The figures the help quotes are [design Appendix B]'s (dac.checkvalues.B); the clauses it cites
are AES17-2020's, and the 6.3 kHz weighting figure is checked against [AES17 5.2.7] Table 1."""
import json
import re
from pathlib import Path

from app import settings as ST

ROOT = Path(__file__).resolve().parents[1]
HELP = json.loads((ROOT / "app" / "ui" / "help.json").read_text(encoding="utf-8"))
TOPICS, GUIDES = HELP["topics"], HELP["guides"]

PAGES = ("dac", "nmod", "oob", "lowlevel", "jtest", "impulse")
# [design 12.7]: the glossary and explanation topics the DAC help adds
NEW_TOPICS = ("dbfs", "db_sacd", "dop", "digital_zero", "max_input_level", "dac_standing", "dac_path_words",
              "dac_hookup")
# the four built-in DAC recipes' topics, by the window's own rule: 'recipe_' + the recipe id with '-' as '_'
# (pages.js); the recipe ids are the four built-in DAC recipes' [design 12.5]
RECIPE_TOPICS = tuple("recipe_" + r.replace("-", "_") for r in ("dac-aes17", "dac-quick", "dac-posting", "dac-dsd"))
WRITTEN_HERE = NEW_TOPICS + RECIPE_TOPICS + ("standards", "dac_capture")


def _text(topic: dict) -> str:
    return " ".join(list(topic.get("paras", [])) + list(topic.get("items", []))
                    + [" ".join(r) for r in topic.get("table", [])])


def _guide_text(g: dict) -> str:
    return " ".join([g["what"]] + g["steps"] + g["reading"])


def _new_texts():
    """Every text the DAC help adds, named, for the wording checks."""
    out = [(k, _text(TOPICS[k])) for k in WRITTEN_HERE]
    out += [("guide " + p, _guide_text(GUIDES[p])) for p in PAGES]
    rows = [r for r in TOPICS["glossary"]["table"] if r[0] in ("DAC", "dBFS", "dB SA-CD", "DoP", "Digital zero",
                                                               "L1, L2")]
    out += [("glossary", " ".join(" ".join(r) for r in rows))]
    return out


def _settings_topics():
    """Every help topic a field of the dac, nmod, oob, lowlevel, jtest and impulse groups names."""
    keys = set()
    for g in PAGES:
        for name, f in ST.SCHEMA[g].items():
            topic = f.get("topic") if isinstance(f, dict) else getattr(f, "topic", None)
            assert topic, (g, name)
            keys.add(topic)
    return keys


def test_every_topic_the_settings_and_the_contract_name_has_a_title_and_paragraphs():
    keys = _settings_topics() | set(NEW_TOPICS) | set(RECIPE_TOPICS) | {"standards"}
    assert {"dac_source", "nmod_what", "oob_view", "lowlevel_what", "jtest_bits"} <= keys    # the groups were read
    for k in sorted(keys):
        assert k in TOPICS, k
        t = TOPICS[k]
        assert isinstance(t.get("title"), str) and t["title"].strip(), k
        assert t.get("paras") and all(isinstance(p, str) and len(p) > 10 for p in t["paras"]), k


def test_the_dac_only_pages_have_guides_in_the_guides_own_form():
    form = {k for g in GUIDES.values() for k in g}
    assert form == {"what", "steps", "reading"}
    for p in PAGES:
        assert p in ST.MEASUREMENTS, p
        g = GUIDES[p]
        assert set(g) == form, p
        assert isinstance(g["what"], str) and len(g["what"]) > 80, p
        assert 2 <= len(g["steps"]) <= 6 and all(isinstance(s, str) and s for s in g["steps"]), p
        assert g["reading"] and all(isinstance(s, str) and s for s in g["reading"]), p
        # the other guides' steps are imperatives without a closing full stop; keep to it
        assert not any(s.endswith(".") for s in g["steps"]), p


def test_no_help_text_calls_a_dac_check_passed():
    """[design 0, rule 2]: a check that found nothing says 'not shown' or 'cannot tell', never 'passed' (nor a synonym
    of it)."""
    for name, text in _new_texts():
        assert not re.search(r"\bpass(ed|es)\b", text, re.I), name   # "pass band" is a filter's
        assert not re.search(r"\b(succeeded|verified correct|all clear|OK)\b", text), name
    words = _text(TOPICS["dac_path_words"])
    for w in ("confirmed", "not shown", "cannot tell", "failed"):
        assert w in words.lower(), w
    # and the words' own topic says why there is no word for a good path
    assert "No word says the path is good" in words and "path checked for rate, word length, level and continuity" in words


# what "AES17-2020's" may stand before: the standard's own name, filter, definitions and methods, never a figure
_AES17_OWN = ("name", "high-pass", "digital zero", "method")


def test_no_figure_outside_aes17_is_called_aes17():
    """[design 0, rule 3; design 11.3]: in the new texts AES17 is never an adjective on a figure, nor a possessive
    ("AES17's" figure): it is cited as AES17-2020 (with a clause, or by name); the DSD texts name a figure "by the
    method of AES17-2020". The earlier editions are named as such, and the recipe by its name."""
    for name, text in _new_texts():
        for m in re.finditer(r"AES17", text):
            after = text[m.end():m.end() + 6]
            before = text[max(0, m.start() - 30):m.start()]
            ok = (after.startswith("-2020") or "earlier editions of" in before
                  or before.endswith("DAC: "))                                      # the recipe's name
            if after.startswith(("-2020’s", "-2020's")):                            # possessive only on what isn't a figure
                ok = text[m.end() + 8:].startswith(_AES17_OWN)
            assert ok, (name, text[m.start() - 30:m.end() + 30])
        # an AES17 figure is never one of DSD's
        assert not re.search(r"AES17(-2020)? (dynamic range|THD\+N|idle|noise)[^.]*SA-CD", text), name
    for k in ("db_sacd", "recipe_dac_dsd", "standards"):
        assert "by the method of AES17-2020" in _text(TOPICS[k]), k
    for p in ("lowlevel",):
        assert "AES17-2020 does not define these measurements" in _guide_text(GUIDES[p])
    # the posting set and the quick look are not the standard's set
    assert "none of them has the name of a standard" in _text(TOPICS["recipe_dac_posting"])
    assert "not the standard’s set" in _text(TOPICS["recipe_dac_quick"])


def test_the_standards_topic_is_up_to_date():
    s = _text(TOPICS["standards"])
    for needed in ("AES17-2020", "ITU-R BS.468-4", "CCIR-RMS", "DoP", "DSF", "DSDIFF", "Super Audio CD",
                   "only if every clause that applies to it was met"):
        assert needed in s, needed
    # [design 10.1]'s list of where the bench falls short, each said by what it is (changed on purpose in 0.17.1: the
    # Guide names no clause number, as the rest of the window)
    for short in ("the power-supply clause", "the gain-control clauses", "dither at 32 bits", "the high-pass filter",
                  "the standard band-pass filter", "the three-times rule", "jitter susceptibility", "the triggered capture"):
        assert short in s.lower(), short
    assert not re.search(r"\(\d+(?:\.\d+)+(?:, \d+(?:\.\d+)+)*\)", s), s
    assert "have not been checked against it" not in s          # AES17-2020 and BS.468-4 have been read


def test_british_spelling_analyzer_and_no_serial_in_the_new_texts():
    american = re.compile(r"\b(analyz(e|es|ed|ing)|color\w*|behavior|center(ed|s)?|optimiz\w*|"
                          r"normaliz\w*|characteriz\w*|recogniz\w*|digitiz\w*|modeled|labeled|gray(ed)?)\b", re.I)
    for name, text in _new_texts():
        assert not american.search(text), (name, american.search(text).group(0))
        assert "analyser" not in text.lower(), name                               # the maker's product word
        assert not re.search(r"\d[eE][+-]?\d", text), name                        # no exponent notation
        assert not re.search(r"(?<![\w(])-\d", text), name                        # minus signs, not hyphens
        assert not re.search(r"serial", text, re.I), name
    joined = " ".join(t for _, t in _new_texts())
    assert "analyzer" in joined and "characterise" in joined and "recognise" in joined


def test_the_readme_no_longer_says_flatly_that_nothing_goes_through_core_audio():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    flat = re.sub(r"\s+", " ", readme)
    assert "so nothing goes through Core Audio" not in flat
    assert "the analyzer never goes through Core Audio" in flat
    assert "test files" in flat and "Playing to a device has not yet been tried on the bench with a real DAC." in flat
    # and how standards are named [design 12.11; design 0, rule 3] (since the README's second pass, in docs/measurements.md)
    measurements = re.sub(r"\s+", " ", (ROOT / "docs" / "measurements.md").read_text(encoding="utf-8"))
    assert "a figure carries a standard's name only where every clause it rests on was met as written" in measurements
    # the Listen button plays to whatever output macOS has selected, which on a DAC bench may be the DAC itself
    assert "on the Mac's speakers" not in flat
    assert "through the Mac's sound output (whatever device macOS has selected)" in flat
    # the characterisation keeps to the level chosen on its sheet as the code does (its sheet is
    # the only way to start it, and an open project's ceiling holds): the points above it dashes naming the level that
    # would let them play, range steps read at that level
    assert "raise the ceiling for it" not in flat
    assert "Only the sheet's own confirmation starts it; the page's hookup confirmation never does." in flat
    assert "The characterisation then never plays above the project's Generator level limit. It never changes that limit." in flat
    assert "says the level that would let it play" in flat
    assert "A range step above the level is measured with the tone at that level instead." in flat


def test_protocol_no_longer_says_the_capture_runs_at_382_7_khz():
    proto = (ROOT / "docs" / "protocol.md").read_text(encoding="utf-8")
    assert "runs at 382.7 kHz" not in proto
    assert "nominal" in proto and "up to 1 % low" in proto


def test_the_bench_log_has_the_four_loopback_sessions_without_the_owner_s_paths():
    log = (ROOT / "docs" / "bench-log.md").read_text(encoding="utf-8")
    part = log[log.index("## 22 November 2026"):log.index("## 13 November 2026")]
    for s in ("Loopback characterisation, and 384 kHz capture", "First follow-up", "Second follow-up",
              "Third follow-up"):
        assert s in part, s
    assert "Downloads" not in part and "timbrescope-phase0" not in part and "/Users/" not in part
    assert log.index("## 22 November 2026") < log.index("## 13 November 2026")       # newest first, as the log runs


def test_the_notices_say_nothing_third_party_new_ships_and_the_specifications_are_cited():
    notice = re.sub(r"\s+", " ", (ROOT / "NOTICE.md").read_text(encoding="utf-8"))
    assert "Nothing third-party new ships with the DAC measurements yet" in notice
    assert "Core Audio through Python's `ctypes` module, so it adds no third-party package" in notice
    assert "`sounddevice`" not in notice and "cited by clause, not included" in notice
    assert "program's own code" in notice and "dac/native/" in notice
    assert "MIT License" in notice                                            # PyQa40x's notice is kept


# --- the path sentence by route, standing for harmonics, [design Appendix B]'s figures, the glossary rows and the
# hookup's five lines, and smaller wording points ---------------------------------------------------------------------

def test_the_path_sentence_follows_the_route():
    """[design 4.3, 6.4]: through an audio device a result says the path was checked for rate, word length, level and
    continuity; from test files, for rate and word length only. The help gives both, in the program's own words."""
    from dac.pathcheck import ROUTE_SENTENCES
    direct = ROUTE_SENTENCES["direct"].rstrip(".").lower()
    files = ROUTE_SENTENCES["files"].rstrip(".").lower()
    assert direct == "path checked for rate, word length, level and continuity"
    assert files == "path checked for rate and word length only"
    for name, text in (("dac_path_words", _text(TOPICS["dac_path_words"])), ("guide dac", _guide_text(GUIDES["dac"]))):
        low = text.lower()
        assert direct in low and files in low, name
        assert "test files" in low and "audio device" in low, name
    # the README's catalogue of measurements (docs/measurements.md) doesn't give level and continuity to a run from test files
    flat = re.sub(r"\s+", " ", (ROOT / "docs" / "measurements.md").read_text(encoding="utf-8"))
    bullet = flat[flat.index("- **DACs**"):flat.index("- **Test sequences**")]
    assert "rate and word length only" in bullet
    assert "(rate, level, word length, continuity" not in bullet
    i = bullet.index("level and continuity")
    assert "audio device" in bullet[max(0, i - 80):i + 80]


def test_limited_by_the_analyzer_is_explained_for_harmonics_by_the_three_times_rule():
    """[design 7.2] item 4: a harmonic is limited by the analyzer when it stands less than the three-times margin
    [AES17 5.2.11] over the larger of the difference between ranges and the analyzer in loopback: the one margin that
    verifies it. The standing topic says so, with the program's figure, and no clause number."""
    from dac.thresholds import THREE_TIMES_DB
    s = _text(TOPICS["dac_standing"])
    para = next(p for p in TOPICS["dac_standing"]["paras"] if p.startswith("Limited by the analyzer"))
    assert "harmonic" in para.lower()
    said = f"less than the three-times margin ({THREE_TIMES_DB:.2f} dB, the margin that verifies it) over the larger of"
    assert said in para
    assert "difference between the two ranges" in para and "loopback" in para and "(7.2)" not in para
    assert "noise within the three-times margin" in s                       # and the noise case is still there


def _neg(v: float, decimals: int) -> str:
    """A figure as the help writes it: a minus sign (U+2212), never a hyphen."""
    s = f"{abs(v):.{decimals}f}"
    return ("−" + s) if v < 0 else s


def test_the_figures_the_help_quotes_are_appendix_b_s():
    """[design Appendix B]: each value exists once (dac.checkvalues.B) and the text quotes copies. Each figure the new
    help quotes is formatted as written there (to the decimals shown, so a change beyond that rounding is caught)."""
    from dac.checkvalues import B
    from dac.thresholds import THREE_TIMES_DB
    standing = _text(TOPICS["dac_standing"])
    # no clause number in the window's words; the direction as it is: the DAC's own harmonic about the reading
    assert f"three times better than what it verifies: {THREE_TIMES_DB:.2f} dB" in standing
    hi, lo = B["near_own_db"]
    assert f"the DAC’s own harmonic may lie {-lo:.2f} dB under to {hi:.2f} dB over the result" in standing
    assert "dB high or" not in standing
    eq2, ver2 = B["analyzer_vs_dac"][2.0]
    eq4, ver4 = B["analyzer_vs_dac"][4.0]
    assert f"about {ver2:.1f} dB for a DAC of 2 V at full scale ({eq2:.0f} dB where the two noises are equal)" in standing
    assert f"{ver4:.1f} dB for 4 V" in standing
    zero = _text(TOPICS["digital_zero"])
    assert f"about {_neg(-B['tpdf_sine_snr_16_db'], 1)} dBFS over the whole band" in zero
    assert f"{_neg(B['dither_silence_16_dbfs'][48000], 1)} dBFS from 20 Hz to 20 kHz at 48 kHz" in zero
    assert f"reads {B['crest_3k_48k_low_db']:.2f} dB low by its samples alone" in _text(TOPICS["dbfs"])
    sacd = _text(TOPICS["db_sacd"])
    assert f"full modulation would be +{B['dsd']['full_mod_sacd_db']:.2f} dB SA-CD" in sacd
    assert f"its peak to +{B['dsd']['plus310_sacd_db']:.2f} dB SA-CD (D.3.1)" in sacd
    jt = _guide_text(GUIDES["jtest"])
    assert f"each sideband at {_neg(B['jitter']['pp500p_20k_each_db'], 1)} dB" in jt
    assert f"{-B['jtest']['tone_dbfs']:.0f} dB under full scale" in jt


def test_the_glossary_has_the_rows_12_7_names_and_the_hookup_its_five_lines():
    """[design 12.7]: glossary entries for dBFS, dB SA-CD, DoP, digital zero and the maximum input level; [design 12.3]:
    the DAC hookup's five checks, each with its reason."""
    rows = {r[0]: r[1] for r in TOPICS["glossary"]["table"]}
    want = {"dBFS": "full-scale", "dB SA-CD": "DSD", "DoP": "24-bit PCM", "Digital zero": "dither",
            "Maximum input level, maximum output level": "maximum input level"}      # (named as the window names it, 0.17.1; 0.26.0)
    for name, word in want.items():
        assert name in rows, name
        assert word in rows[name], (name, rows[name])
    items = TOPICS["dac_hookup"].get("items", [])
    assert len(items) == 5
    covers = (("analyzer’s inputs", "nothing is on the analyzer’s outputs"),
              ("Nothing else is on the DAC’s outputs",),
              ("are at full (0 dB, or fixed line mode on the DAC) for the session",),
              ("analyzer’s inputs take", "nothing over ±40 V (peak, DC included) reaches the analyzer except through a divider rated for it"),
              ("sole use", "test files"))
    for item, words in zip(items, covers):
        for w in words:
            assert w in item, (w, item)
        assert ":" in item                                                # each says why, after its colon


def test_the_smaller_wording_points():
    """Settings named as the window names them; the signal-modulation tone follows the band edge; the CCIR-RMS
    disagreement stated as AES17-2020's Table 1 has it; ITU-R 468's curve is not among the standards followed only as
    generally described; the bench notes cite their own sources."""
    labels = {f.get("label") if isinstance(f, dict) else getattr(f, "label", None) for f in ST.SCHEMA["dac"].values()}
    assert "Acquisition length" in labels and "Read for" not in labels
    nmod = _guide_text(GUIDES["nmod"])
    # (changed on purpose: the DAC group is the DAC page now)
    assert "Read for" not in nmod and "Acquisition length (on the DAC page)" in nmod
    for text in (nmod, _text(TOPICS["nmod_what"])):
        assert "0.4999 of the upper band-edge (9998 Hz at the default 20 kHz)" in text
        assert "a 9998 Hz tone" not in text
    # AES17-2020 Table 1 gives 6.6 dB ±0.01 dB at 6.3 kHz [AES17 5.2.7]; the network the program follows gives
    # 6.588 dB, so the two are 0.012 dB apart, just past the tolerance (the design's "0.02 dB beyond" is not the
    # table's; [design errata E12])
    import numpy as np
    from dac import filters as F
    apart = 6.6 - float(F.weighting_db("CCIR-RMS", np.array([6300.0]))[0])
    assert 0.01 < apart < 0.015, apart
    for k in ("standards", "weight"):
        t = _text(TOPICS[k])
        assert "disagree, by 0.02 dB at 6.3 kHz" not in t and "0.02 dB beyond" not in t, k
        assert (f"at 6.3 kHz the network is {apart:.3f} dB under the table’s 6.6 dB, just outside its ±0.01 dB "
                "tolerance") in t, k
    std = TOPICS["standards"]["paras"]
    after = next(p for p in std if p.startswith("For other devices"))
    listed = after[after.index("("):after.index(")")]
    assert "ITU-R 468" not in listed and "IEC 60268-3" in listed
    assert "BS.468-4" in after
    readme = re.sub(r"\s+", " ", (ROOT / "docs" / "measurements.md").read_text(encoding="utf-8"))   # (moved from the README)
    elsewhere = readme[readme.index("Elsewhere, where the app names a standard"):]
    assert "ITU-R 468" not in elsewhere[:elsewhere.index(")")]
    proto = (ROOT / "docs" / "protocol.md").read_text(encoding="utf-8")
    row9 = next(line for line in proto.splitlines() if line.startswith("| 9 |"))
    assert "reads up to 1 % low [T]" not in row9 and "bench-log.md" in row9
    log = (ROOT / "docs" / "bench-log.md").read_text(encoding="utf-8")
    part = re.sub(r"\s+", " ", log[log.index("## 22 November 2026"):log.index("## 13 November 2026")])
    assert "about −82 dBV from +24 dBV" not in part
    assert "−77 dBV on +42" in part or "−77 dBV on +36 and +42" in part or "−80 and −77 dBV on +36 and +42" in part


def test_the_dac_recipes_texts_say_what_their_steps_run():
    """The four built-in DAC recipes' abouts and help topics against the recipe files and the procedures each step runs
    (app.dacanalyse.PROCEDURES): DAC: DSD lists as not yet in the set exactly the DSD procedures none of its steps runs;
    DAC: AES17's gain stability comes after the check (its tone is set from the check's L1) and the set has no
    shorting-caps step; DAC: quick look's THD+N is at -1 dB re L1, not a flat -1 dBFS."""
    from app import dacanalyse as DA
    recipes = {r: json.loads((ROOT / "app" / "recipes" / f"{r}.json").read_text(encoding="utf-8"))
               for r in ("dac-dsd", "dac-aes17", "dac-quick")}
    # DSD: what each procedure is called in the about and in the help
    words = {"dsd.s2_highest": ("maximum input level (DSD)",), "dsd.s6_filter": ("DSD filter", "DAC’s filter"),
             "dsd.s14_low_level": ("low-level tones",), "dsd.s13_whose": ("two modulator profiles",)}
    run = {p for st in recipes["dac-dsd"]["steps"] for p in DA.PROCEDURES.get(st["meas"] + "/dsd", [])}
    about = recipes["dac-dsd"]["about"]
    help_ = _text(TOPICS["recipe_dac_dsd"])
    for text in (about, help_):
        assert "Not yet in the set:" in text
        not_yet = text[text.index("Not yet in the set:"):]
        not_yet = not_yet[:not_yet.index(".") + 1]
        for proc, names in words.items():
            said = any(n in not_yet for n in names)
            assert said == (proc not in run), (proc, not_yet)
            if proc in run:
                assert any(n in text for n in names), (proc, text)
    # AES17: the check, then gain stability, and no step fits shorting caps
    steps = recipes["dac-aes17"]["steps"]
    assert [s["meas"] for s in steps[:2]] == ["dac", "trend"]
    assert not any("short" in (s["ask"] + s["name"]).lower() for s in steps)
    t = _text(TOPICS["recipe_dac_aes17"])
    assert "placed first" not in t and "fitting shorting caps" not in t
    assert t.index("the DAC page’s check") < t.index("gain stability")
    assert "no shorting-caps step" in t and "no shorting-caps step" in recipes["dac-aes17"]["needs"]
    # quick look: the THD+N step is named by its level against the maximum input level, and so is its help (changed on
    # purpose in 0.17.1: the window says "the maximum input level", never the standard's code L1)
    thd = next(s for s in recipes["dac-quick"]["steps"] if s["meas"] == "thd")
    assert "1 dB under the maximum input level" in thd["name"] and "maximum input level" in recipes["dac-quick"]["about"]
    q = _text(TOPICS["recipe_dac_quick"])
    assert "1 dB under the maximum input level" in q and "spectrum at −1 dBFS," not in q and "L1" not in q


def test_the_api_reference_gives_not_stepped_its_analogue_words():
    """The generator takes a refusal's first message in source order; a DAC run's own words for a step preview are said
    only of a DAC's run, so the reference's row for not_stepped must be the sweep's (the window's page is a sweep's)."""
    row = next(ln for ln in (ROOT / "docs" / "api-reference.md").read_text(encoding="utf-8").splitlines()
               if ln.startswith("| `not_stepped` |"))
    assert "isn't a stepped sweep" in row and "DAC" not in row, row
    src = (ROOT / "app" / "controller.py").read_text(encoding="utf-8")
    assert src.index('"not_stepped", f"{rid} isn\'t a stepped sweep') < src.index('"not_stepped", f"{rid} is a DAC\'s'), \
        "the analogue raise must come first, or the generator gives the DAC's words"
