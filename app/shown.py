"""The window's word passes, in the program: the words a run's page draws, made from its presentation by the rules
app/ui/js/present.js applies when it draws them (P.public, P.plain with P.checkNames, P.checkPlain on the DAC check
page, P.named: a part's code said as the stimulus it played), each with the person's own words set aside (P.asTyped).
The report and the CSV write a run's words through these, so they say what the window says; tests/test_shown.py runs
one table of the presentations' own strings through both and holds them equal.

Every pattern is the window's, rule for rule, in its order, matched as JavaScript matches (\\w and \\b on ASCII)."""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, Iterable, List, Optional

from . import present as PR

# JavaScript's classes: \d, \w and \b on ASCII alone (re.ASCII), \s on every space Unicode has (a no-break space too)
_JS_SPACE = "\\u00a0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000\\ufeff"


def js(pattern: str, flags: int = 0) -> "re.Pattern":
    r"""A JavaScript pattern compiled to match as JavaScript matches it: \d, \w, \b on ASCII; \s on every Unicode
    space (inside a class as well as outside one)."""
    out, i, cls = [], 0, False
    while i < len(pattern):
        c = pattern[i]
        if c == "\\" and i + 1 < len(pattern):
            pair = pattern[i:i + 2]
            if pair == "\\s":
                out.append("\\s" + _JS_SPACE if cls else "[\\s" + _JS_SPACE + "]")
            else:
                out.append(pair)
            i += 2
            continue
        if c == "[" and not cls:
            cls = True
        elif c == "]" and cls:
            cls = False
        out.append(c)
        i += 1
    return re.compile("".join(out), re.ASCII | flags)


A = re.ASCII
SEC = PR._SEC                                      # the stored section numbers (present.STORED_SECTIONS), as the window's SEC
SEC3 = PR._SEC3


def _js_escape(t: str) -> str:
    """JavaScript's escape of a literal for a pattern (present.js escapes . * + ? ^ $ { } ( ) | [ ] and the backslash),
    nothing else escaped."""
    return re.sub(r"[.*+?^${}()|\[\]\\]", lambda m: "\\" + m.group(0), t)


# -- P.public: the window's own pass, rule for rule and in its order (present.public's patterns, matched as the window
# matches them; "cannot tell" said "inconclusive" after the section words, before the page references and codes) ----
_PUB_SECTION = [(js(rx.pattern), put) for rx, put in PR._SECTION_WORDS]
_PUB_CANNOT = js(r"\b([Cc])annot tell\b")
_PUB_TAIL = [(js(PR._PAGE_REF.pattern), ""), (js(PR._SECTION_SAYS.pattern), ""), (js(PR._DECIDED.pattern), ""),
             (js(PR._CITED_TAIL.pattern), ""), (js(PR._CITED.pattern), ""), (js(PR._CLAUSE.pattern), r"\1\2"),
             (js(PR._SECTION_OWNS.pattern), "the "), (js(PR._NAMED_BY.pattern), ""), (js(PR._CLAUSE_OF.pattern), "the standard"),
             (js(PR._CODE.pattern), "")]


def public(text: Any) -> str:
    """P.public: a standard named without its clause numbers, no design reference, no check code; "cannot tell" said
    "inconclusive"."""
    t = str("" if text is None else text)
    for rx, put in _PUB_SECTION:
        t = rx.sub(put, t)
    t = _PUB_CANNOT.sub(lambda m: ("I" if m.group(1) == "C" else "i") + "nconclusive", t)
    for rx, put in _PUB_TAIL:
        t = rx.sub(put, t)
    return t


# -- P.checkNames: a check kept by its code or its producer's name, said by its page name -------------------------------
def _check_names() -> Dict[str, str]:
    from dac import names as NM
    out = {k: NM.FAMILIES[v][0] for k, v in NM.CHECKS.items() if v in NM.FAMILIES}
    out["lock and switching"] = NM.FAMILIES["dsdlock"][0]
    return out


CHECK_NAMES = _check_names()
_CK_KEYS = sorted(CHECK_NAMES, key=len, reverse=True)
_CK_ANY = "(" + "|".join(_js_escape(k) for k in _CK_KEYS) + ")"
_WORDS = "(failed|inconclusive|not shown|confirmed|cannot tell|not checked)"


def _ck_name(k: str) -> str:
    if k in CHECK_NAMES:
        return CHECK_NAMES[k]
    low = next((x for x in _CK_KEYS if x.lower() == str(k).lower()), None)
    return CHECK_NAMES[low] if low is not None else k


_CN1 = js(r"(^|[.!✗] |\| )(K\d+)((?: [^:()|]*?)?)( \([^()]*\))? " + _WORDS + r"(: )")
_CN2 = js(r"\bIn this run, ([^.|]*)\.")
_CN3 = js(r"(^|[.!✗] |\| )" + _CK_ANY + " " + _WORDS + r"(: )(?:" + _CK_ANY + ": )?", re.I)
_CN4 = js(r"\b(Failed|Inconclusive|Not shown|Confirmed|Cannot tell|Not checked): " + _CK_ANY + ": ", re.I)
_CN5 = js(r"\b" + _CK_ANY + ": " + _WORDS + r"\. " + _CK_ANY + ": ", re.I)


def _run_line(m: "re.Match") -> str:
    parts = []
    for part in m.group(1).split("; "):
        i = part.find(": ")
        parts.append(part if i < 0 else part[:i + 2] + ", ".join(_ck_name(x.strip()) for x in part[i + 2:].split(", ")))
    return "In this run, " + "; ".join(parts) + "."


# (a run that played DSD from test files, app/dsdfiles.py: its decoding check's sentences begin with the check's name)
_CN0 = js(r"\b[Dd]op" + "(?: " + _WORDS + ": |: " + _WORDS + r"\. )(?:DSD decoding(?: failed)?: |(?=The DAC decodes the DSD stream: ))")


def check_names(text: Any) -> str:
    t = _CN0.sub(lambda m: "DSD decoding " + (m.group(1) or m.group(2)) + ": ", str(text))
    t = _CN1.sub(lambda m: m.group(1) + (CHECK_NAMES.get((m.group(2) + m.group(3)).strip()) or CHECK_NAMES.get(m.group(2))
                                          or (m.group(2) + m.group(3))) + (m.group(4) or "") + " " + m.group(5) + m.group(6), t)
    t = _CN2.sub(_run_line, t)
    t = _CN3.sub(lambda m: m.group(1) + _ck_name(m.group(2)) + " " + m.group(3).lower() + m.group(4), t)
    t = _CN4.sub(lambda m: m.group(1) + ": " + _ck_name(m.group(2)) + ": ", t)
    return _CN5.sub(lambda m: _ck_name(m.group(1)) + " " + m.group(2) + ": ", t)


# -- P.plain: a reading's label or note in a bench user's words, the standard's level codes said as what they are ------
def _consecutive(m: "re.Match") -> str:
    xs = [int(x) for x in m.group(0).split(", ")]
    return f"{xs[0]} to {xs[-1]}" if all(x == xs[0] + i for i, x in enumerate(xs)) else m.group(0)


# The words a run, a record or the project's log stored before 0.38.0 for what was stored, said "saved" as today's
# words say it (the owner's "Saved instead of kept" of 16 December 2026); nothing stored is rewritten. Each rule is held
# to the sentence the program wrote; the end of the text is (?![\s\S]), which Python and JavaScript read alike. The
# window's P.plain holds the same rules in the same order (app/ui/js/present.js).
STORED_SAVED: List[tuple] = [
    (r'\bthe last blocks are kept\b', 'the last blocks are saved'),
    (r'\bwhat was recorded is kept\b', 'what was recorded is saved'),
    (r'\bthe readings so far are kept\b', 'the readings so far are saved'),
    (r'\bthe balanced-source pass is kept beside it\b', 'the balanced-source pass is saved beside it'),
    (r'\bno harmonics kept\b', 'no harmonics saved'),
    (r'\bkept as a number alone by the run that read it\b', 'saved as a number alone by the run that read it'),
    (r'\b(its noise|that point|its clip point) was not kept\b', '\\1 was not saved'),
    (r'\b([Nn])othing was kept(?=[.,]|(?![\s\S]))', '\\1othing was saved'),
    (r'\blabel could not be kept\b', 'label could not be saved'),
    (r'\bin a run kept from before\b', 'in a run saved from before'),
    (r'\bit was kept before\b', 'it was saved before'),
    (r"\bwasn't kept with it\b", "wasn't saved with it"),
    (r'^Kept from live\b', 'Saved from live'),
    (r'^Saved from live\b', 'Saved from continuous mode'),
    (r'\bBaseline kept(?= for this analyzer|, flagged)', 'Baseline saved'),
    (r"\b(No baseline could|The sequence run couldn't|the Repeat couldn't) be kept\b", '\\1 be saved'),
    (r"\bThe baseline wasn't kept\b", "The baseline wasn't saved"),
    (r', nothing kept(?![\s\S])', ', nothing saved'),
    (r'\band kept as (?=r\d)', 'and saved as '),
    (r'\bfailed; kept as\b', 'failed; saved as'),
    (r'\b(rounds?) kept \(', '\\1 saved ('),
    (r'\bthe old file is kept as\b', 'the old file is saved as'),
    (r'\b(restore record is|the record is|session are) kept\b', '\\1 saved'),
    (r'\. Kept for this analyzer\.', '. Saved for this analyzer.'),
    # (0.43.0, the owner's decided words: live mode is continuous mode; two cards renamed; Word-length reduction's good
    # outcome with its finding first. The window's STORED_SAVED holds the same rules in the same order)
    (r'\blive mode shows the ordinary average of each input\b', 'continuous mode shows the ordinary average of each input'),
    (r'\bLive mode shows the ordinary average alone\b', 'Continuous mode shows the ordinary average alone'),
    (r'\bWord-length reduction \(none found\)', 'Word-length reduction (No rounding detected)'),
    (r'(?<![\w\u00c0-\u024f-])The two peaks(?![\w\u00c0-\u024f-])', 'Peak asymmetry'),
    (r'(?<![\w\u00c0-\u024f-])Burst squashed by(?![\w\u00c0-\u024f-])', 'Burst compression'),
    # (0.79.0: the check of the decoded DSD tone and its reading, one name each on both routes)
    (r'\bDoP decoding\b', 'DSD decoding'),
    (r'\bDoP lock(?=: the decoded tone)', 'DSD lock'),
]
# (a text holds none of the words the rules above look for: shown as it is, without a pass)
_STORED_HINT = ("ept", "from live", "ive mode shows", "none found", "two peaks", "squashed", "DoP ")
_STORED_SAVED_RX = [(js(rx), put) for rx, put in STORED_SAVED]


def saved_words(text: Any) -> Any:
    """Words a run, a record or the log stored before 0.38.0 in today's words (STORED_SAVED); anything else as it is."""
    if not isinstance(text, str) or not any(h in text for h in _STORED_HINT):
        return text
    for rx, put in _STORED_SAVED_RX:
        text = rx.sub(put, text)
    return text


# The project's log as earlier versions wrote it: each sentence the program wrote for what was stored, held whole from
# the entry's start (the typed part of a form, a sequence's or a device's name, a step's note, left as it is); an
# entry of any other form is shown as stored. The window's P.savedLog holds the same forms in the same order.
STORED_LOG: List[tuple] = [
    (r'^Kept from live\b', 'Saved from live'),
    (r'^Saved from live\b', 'Saved from continuous mode'),
    (r'^Baseline kept(?= for this analyzer at |, flagged: )', 'Baseline saved'),
    (r'^No baseline could be kept(?=: its noise or distortion reading is missing\.)', 'No baseline could be saved'),
    (r"^The baseline wasn't kept(?=: )", "The baseline wasn't saved"),
    (r"^The sequence run couldn't be kept(?=: )", "The sequence run couldn't be saved"),
    (r'^(Sequence \w+: .*, \d+ of \d+ steps? run, \d+ passed, \d+ failed); kept as (?=q\d+)', '\\1; saved as '),
    (r'^(Sequence \w+: .*), nothing kept(?![\s\S])', '\\1, nothing saved'),
    (r'^(Sequence \w+: .* at every level in turn, \d+ of \d+ rounds?) kept(?= \()', '\\1 saved'),
    (r'^([^:]+: r\d+ recalculated(?: with .*)?) and kept as (?=r\d+(?![\s\S]))', '\\1 and saved as '),
    (r"^([^:]+: the last full pass of the Repeat couldn't be) kept\b", '\\1 saved'),
    (r"^(.*'s settings from an earlier session couldn't be put back: the record is) kept(?=, )", '\\1 saved'),
    (r"^(.*'s settings from an earlier session are) kept(?= to be put )", '\\1 saved'),
    (r"^(.* couldn't be given back cleanly \(.*\): .*\. Its restore record is) kept(?=\.(?![\s\S]))", '\\1 saved'),
    (r"^(.* given back \(.*\): its settings couldn't be put back; the restore record is) kept(?=, and the guard keeps trying\.)", '\\1 saved'),
    (r'^(The 384 kHz check, .*\.) Kept for this analyzer\.(?![\s\S])', '\\1 Saved for this analyzer.'),
    (r'^((?:Waiting: |Continued by [^:]*: ).*?\bType .+?) to keep with the run(?=\.|, then Continue\.)', '\\1 to save with the run'),
    # (0.43.0, the owner's decided words: live mode is continuous mode; "setup" no longer names a preset or a template)
    (r'^Live: (?=\S)', 'Continuous mode: '),
    (r'^Live stopped(?=: |(?![\s\S]))', 'Continuous mode stopped'),
    (r'^(Continuous mode stopped: .*): start live again(?![\s\S])', '\\1: start continuous mode again'),
    (r'^(Outputs off: (?:.*, )?)live stopped(?=,|(?![\s\S]))', '\\1continuous mode stopped'),
    (r'^Cleared as live mode started: ', 'Cleared as continuous mode started: '),
    (r'^Live mode (lost data|caught a glitch): live (.+?)(?=, (?:left|right) input, |\.(?![\s\S]))', 'Continuous mode \\1: \\2 in continuous mode'),
    (r'^(A transient raised the input range: Noise & hum) live: ', '\\1 in continuous mode: '),
    (r"^(The input clipped|The analyzer's inputs read more than they take): live (.+?)(?=: |\.(?![\s\S]))", '\\1: \\2 in continuous mode'),
    (r'^(Cleared as .*? started: )Live mode (lost data|caught a glitch)\b', '\\1Continuous mode \\2'),
    (r'^(Cleared as .*? started: .*?, last in )live (.+?)(?= at \d\d:\d\d)', '\\1\\2 in continuous mode'),
    (r'^(Cleared as .*? started: )Live stopped\b', '\\1Continuous mode stopped'),
    (r'^((?:Cleared as .*? started: )?(?:Continuous mode stopped: .*?)?)\bno live block within\b', '\\1no block from continuous mode within'),
    (r"^([^:]+: )the setup ('.*'|\".*\") applied(?![\s\S])", '\\1the preset \\2 applied'),
    (r'^(?:Setup|Template) applied from (?=.*: \d+ settings)', 'Project settings applied from '),
    (r'^Saved as the template ', 'Project settings saved as '),
]
_LOG_HINT = ("ept", "eep", "ive", "setup", "Setup", "emplate")


def log_kind(kind: Any) -> Any:
    """A log entry's kind as the window and a report show it: "live", which programs read and earlier versions stored,
    said "continuous" (the window's P.logKind the same)."""
    return "continuous" if kind == "live" else kind
_STORED_LOG_RX = [(js(rx), put) for rx, put in STORED_LOG]


def saved_log(text: Any) -> Any:
    """A log entry an earlier version wrote, in today's words where its whole form is the program's (STORED_LOG)."""
    if not isinstance(text, str) or not any(h in text for h in _LOG_HINT):
        return text
    for rx, put in _STORED_LOG_RX:
        text = rx.sub(put, text, count=1)
    return text


_PLAIN: List[tuple] = [
    *STORED_SAVED,
    # (a test condition a run had no entry for: said "not entered", with where it is entered; present.js the same)
    (r"(^|: |\. )([Tt])he room's temperature is not stated(?=$|[.,;:)])", "\\1\\2he room's temperature is not entered (Test conditions, DAC page)"),
    (r"(^|: |\. )([Tt])he DAC's warm-up before measuring is not stated(?=$|[.,;:)])", "\\1\\2he DAC's warm-up is not entered (Test conditions, DAC page)"),
    (r"(^|: |\. )([Tt])he DAC's supply is not stated(?=$|[.,;:)])", "\\1\\2he DAC's power supply is not entered (Test conditions, DAC page)"),
    (r"(^|: |\. )([Tt])he DAC's emphasis setting is not stated(?=$|[.,;:)])", "\\1\\2he DAC's de-emphasis is not entered (DUT specifications, DAC page)"),
    # ("not judged" said one way, 0.39.0: the analyzer's own figure not known is its characterisation having none)
    (r"(^|: |\. |, )([Tt])he analyzer's own figure is not known here(?=$|[.,;:)])", "\\1\\2he analyzer's characterisation has no figure for it"),
    (r", (?:the )?removed bins\b", ", brick-wall notch"), (r", out of band beside\b", ", wide band"), (r", beyond the band\b", ", wide band"),
    (r"relative to an unverified input: the analyzer input's own polarity", "the analyzer input's own polarity"),
    (r"\(?relative to an unverified input\)?", "analyzer input's polarity unverified"),
    (r"dB re the total signal read through the same low-pass", "dB of the whole signal, through the same filter"),
    (r"dB re the total signal through the same band", "dB of the whole signal in the same band"),
    (r" \(a clean clock's σ here: (about [^()]*)\)", "; a clean clock's σ here: \\1"),
    (r"\bANSI S3\.22's criteria\b", lambda m: ("The" if m.start() == 0 else "the") + " criteria of ANSI S3.22"),
    (r"\b20-30k\b", "20 Hz – 30 kHz"), (r"\b20-80k\b", "20 Hz – 80 kHz"), (r"\b22-22k\b", "22 Hz – 22 kHz"), (r"\b10-24k\b", "10 Hz – 24 kHz"),
    (r"\bthe At most you set, -?", lambda m: "the level you set under Stop generator level, " + ("−" if m.group(0).endswith("-") else "")),
    (r"\bwith the At most you set at -?", lambda m: "with the level under Stop generator level at " + ("−" if m.group(0).endswith("-") else "")),
    (r"(^|[\s(])-(\d+(?:\.\d+)?[  ](?:dB|dBV|dBu|dBFS|V|mV|Hz|kHz|%)\b)", "\\1−\\2"),
    (r"\bhave pilots or a block check that could not tell\b", "could not be told either way by their timing tones or block check"),
    (r"\bMaximum input level \((?:L1|by the method of AES17)\)", "Maximum input level"), (r"\bMaximum output level \(L2\)", "Maximum output level"),
    (r"\s*Path checked for [^.]*\.(?=\s*In this run, )", ""),
    (r"\bpilot(?:s| tones)\b", "timing tones"), (r"\bpilot(?: tone)?\b", "timing tone"),
    (r"\bthe capture was not brought onto the DAC's grid\b", "the recording could not be timed against the DAC's clock"),
    (r"\bnot brought onto the DAC's grid\b", "not timed against the DAC's clock"), (r"\bnot analysed onto the DAC's grid\b", "not analysed against the DAC's clock"),
    (r"\bof " + SEC + r"['’]s third way\b", "of the dither check"),
    (r"\(its characterisation, " + SEC + r", holds no such figure\)", "(its characterisation holds no such figure)"),
    (r"\b" + SEC3 + r" allows\b", "the standard allows"), (r"\bL2 of the (L|R) channel itself", "the maximum output level of the \\1 channel itself"),
    (r"\s*\((?:AES17(?:-2020)? )?" + SEC + r"\)", ""), (r"\((?:AES17(?:-2020)? )?" + SEC + r":\s*", "("),
    (r"(^|[\s(])(?:AES17(?:-2020)? )?" + SEC + r"'s\b", "\\1the standard's"),
    (r"\bthe [−+-]?0(?:\.0+)?[  ]dB re L1 step\b", "the step at the maximum input level"),
    (r"\bthe ([−+-]?\d+(?:\.\d+)?)[  ]dB re L1 step\b", "the step \\1 dB from the maximum input level"),
    (r"\bat [−+-]?0(?:\.0+)?[  ]dB re L1\b", "at the maximum input level"), (r"(?<![\d.,])[−+-]?0(?:\.0+)?[  ]dB re L1\b", "the maximum input level"),
    (r"(?<![\d.,])([−+-]?\d+(?:\.\d+)?)[  ]dB re L1\b", "\\1 dB from the maximum input level"),
    (r"(?<![\d.,])[−+-]?0(?:\.0+)?[  ]dB re L2\b", "the maximum output level"),
    (r"(?<![\d.,])([−+-]?\d+(?:\.\d+)?)[  ]dB re L2\b", "\\1 dB from the maximum output level"),
    (r"\bdB re L1\b", "dB from the maximum input level"), (r"\bdB re L2\b", "dB from the maximum output level"),
    (r"\bre L1\b", "from the maximum input level"), (r"\bre L2\b", "re maximum output level"),
    (r"\brelative to L1\b", "relative to the maximum input level"), (r"\brelative to L2\b", "relative to the maximum output level"),
    (r"\s*\(dac\.levels\.full_scale\)", ""), (r"\s*\((?:design )?" + SEC + r" S\d+\)", ""), (r"\s*\(set dac\.foldingRate for an oversampling DAC\)", ""),
    (r"\bL2 at L1\b", "the maximum output level"), (r"\s*\(L[12]\)", ""), (r"\bL1\b", "the maximum input level"), (r"\bL2\b", "the maximum output level"),
    (r"\bthe the\b", "the"),
    (r"\b(\d+)(?:, (\d+)){3,}\b", _consecutive),
]
_PLAIN_RX = [(js(rx), put) for rx, put in _PLAIN]


def _plain0(text: Any) -> str:
    t = str(text)
    for rx, put in _PLAIN_RX:
        t = rx.sub(put, t)
    return check_names(t)


# -- P.checkPlain: the DAC check page's own words after the shared ones -----------------------------------------------------
_CHECK_PLAIN = [(js(rx), put) for rx, put in [
    (r"\bMaximum input level \(L1\)", "Maximum input level"), (r"\bMaximum output level \(L2\)", "Maximum output level"),
    (r"\s*\((?:L1|L2)\)", ""), (r"\breason not recorded: ", ""), (r"\bSB D(?:\.\d+)+", "the Scarlet Book"),
    (r"(low-pass(?: of 30 dB per octave)?) of " + SEC + r"(?![\d.]|\s?[kM]?Hz)", "\\1"),
    (r"^L1\b", "The maximum input level"), (r"^L2\b", "The maximum output level"), (r"\bL1\b", "the maximum input level"),
    (r"\bL2\b", "the maximum output level"), (r"\bthe the\b", "the")]]


def _check_plain0(text: Any) -> str:
    t = str(text)
    for rx, put in _CHECK_PLAIN:
        t = rx.sub(put, t)
    return t


# -- the person's own words set aside (P.asTyped) ------------------------------------------------------------------------
# A person's word a rule could change, held back where it stands whole (present.TYPED_HOLD)
TYPED_HOLD = PR.TYPED_HOLD
def typed_of(xs: Iterable[Any]) -> List[str]:
    """The words of a run a person typed or the system named that a rule could change (with a figure or a bracket, or
    a "keep" word an earlier version's stored sentence holds, STORED_SAVED), each once, longest first (P.typedNow's
    typedOf)."""
    out: List[str] = []
    for x in xs:
        if isinstance(x, str) and re.search(TYPED_HOLD, x) and len(x.strip()) > 1 and x.strip() not in out:
            out.append(x.strip())
    return sorted(out, key=len, reverse=True)


def held_back(fn: Callable[[str], str], x: str, text: str) -> Optional["re.Pattern"]:
    """A person's word to hold back from a pass over text: only where the pass would itself change it ("Tap L2", never
    "10"), and only where it stands whole, never inside a longer word or number (P.asTyped's rule)."""
    if not x or x not in text:
        return None
    key = (fn, x)
    if key not in _CHANGES:
        _CHANGES[key] = fn(x) != x
    if not _CHANGES[key]:
        return None
    rx = re.compile(r"(?<![\w.])" + re.escape(x) + r"(?![\w])")
    return rx if rx.search(text) else None


_CHANGES: Dict[Any, bool] = {}


def _as_typed(fn: Callable[[str], str], text: str, typed: Iterable[str]) -> str:
    kept: List[str] = []
    for x in typed:
        rx = held_back(fn, x, text)
        if rx is not None:
            text = rx.sub(lambda m, k=len(kept): "" + chr(0xE100 + k) + "", text)
            kept.append(x)
    if not kept:
        return fn(text)
    return re.sub("([-])", lambda m: kept[ord(m.group(1)) - 0xE100], fn(text))


class Words:
    """A run's page's words: P.public, P.plain and P.named for one presentation (its page, its stimuli and parts, the
    person's own words of the run set aside)."""

    def __init__(self, page: str, pres: Optional[Dict[str, Any]], typed: Iterable[Any] = ()):
        self.page = page
        self.pres = pres or {}
        # (P.typedNow's order: the project's, then the run's; the run's own list is typed by where it comes from, taken
        # whole: fix 2, item 10)
        own = [x.strip() for x in self.pres.get("typed") or [] if isinstance(x, str) and len(x.strip()) > 1]
        self.typed = sorted(dict.fromkeys(typed_of(list(typed)) + own), key=len, reverse=True)
        ss: List[Dict[str, Any]] = []
        for s in list(self.pres.get("stimuli") or []) + list(self.pres.get("parts") or []):
            if s and s.get("id") and s.get("name") and not any(x.get("id") == s["id"] for x in ss):
                ss.append(s)
        self.codes = sorted(ss, key=lambda s: len(str(s["id"])), reverse=True) if self.pres.get("source") == "dac" else []
        self._rx = None
        if self.codes:
            # (a code whose level the run's words kept with a true minus, "dsd:lvl:−30", is the same code)
            alts = "|".join(re.sub(r"-(?=\d)", "[-−]", _js_escape(str(s["id"]))) for s in self.codes)
            self._rx = js(r"(^|[^\w-])(" + alts + r")(?![\w-])(?![ \u00a0](?:dB[\w ]*|[kM]?Hz|[mµ]?V|%|ppm|ps)(?![\w]))")

    def public(self, text: Any) -> str:
        return _as_typed(public, str("" if text is None else text), self.typed)

    def plain(self, text: Any) -> str:
        return _as_typed(_plain0, str("" if text is None else text), self.typed)

    def check_plain(self, text: Any) -> str:
        return _as_typed(_check_plain0, str("" if text is None else text), self.typed)

    def _named0(self, text: str) -> str:
        t = _check_plain0(_plain0(text)) if self.page == "dac" else _plain0(text)
        if self._rx is None:
            return t
        by = {str(s["id"]): str(s["name"]) for s in self.codes}

        def put(m: "re.Match") -> str:
            pre, id0 = m.group(1), m.group(2)
            ident = id0.replace("−", "-")
            name = by.get(ident, id0)
            start = m.start() + len(pre)
            if ident in PR.WORD_CODES and t.strip() != ident and not re.search(
                    r"(?:record of|records of|around|parts?|played|at|Signal|Points of|Digest of|Level figures of|line of) $", t[:start]) \
                    and t[start + len(ident):start + len(ident) + 1] != ":":
                return m.group(0)
            if len(ident) < 2 and not re.search(r"(?:record of|records of|around|Signal|Points of|Digest of|Level figures of) $", t[:start]):
                return m.group(0)
            k = name.find(ident, 1)
            while k > 0:
                if t[max(0, start - k):start].lower() == name[:k].lower():
                    return m.group(0)
                k = name.find(ident, k + 1)
            return pre + name
        return self._rx.sub(put, t)

    def named(self, text: Any) -> str:
        """P.named: the window's plain words (on the check page its own too), each part's code said as the stimulus it
        played (a DAC run's)."""
        return _as_typed(self._named0, str("" if text is None else text), self.typed)

    def shown(self, text: Any) -> str:
        """named(plain(public(text))): the words of a record's row, a table's cell, a check's evidence."""
        return self.named(self.plain(self.public(text)))

    def said(self, text: Any) -> str:
        """named(public(text)): a reason, a note, a check's why."""
        return self.named(self.public(text))
