"""The owner, 16 December 2026: "Saved instead of kept. Period." Wherever the program tells a person that it stores
something, or offers to, the word is "save" (saved, not saved, Save, a saved run). What is left of "keep", "keeps",
"kept" and "keeping" in what a person reads is the word in another sense, each sense said here where it stands; the
words guard (tests/test_window_words.py, offences) and tests/test_saved_words.py find any other."""
from __future__ import annotations

import re

KEEP = re.compile(r"\b(?:keep|keeps|kept|keeping)\b", re.I)

# (each: why it is not storage, the phrases). A phrase is taken out of the text before the word is looked for, so
# that one sense let stand never lets another "kept" by.
OTHER_SENSES = [
    # a name a program reads, said where the interface for scripts names it: a route, a flag, a member, an answer; and a
    # control's own name in the window's code (never a hover line: data-tip, title and aria-label are read as words)
    ("a machine name", r'\bdata-(?:act|v|kind)="[^"]*"|\bPOST /(?:api/v1/)?live/keep\b|/api/v1/live/keep\b|\blive keep, live stop\b'
                       r"|--keep\b(?! \w)|--keep needs the project\b|\bkeep\?: true stores the result\b|\bstimulus, kept, fitted\b|\bfitted\?, kept\?, channels\?"
                       r"|\bor keep \(keep running\)|\| keep \(keep running: the question goes away|\bkeep is true or false: whether\b"
                       r"|\b(?:else, )?keep and at go with (?:rated or )?same\b|\bkeep is \\?\"V\\?\" \(the same voltage\)"),
    # going on: the quit question's Keep running, the idle tone, live readings, a graph that follows the window
    ("going on", r"\bKeep running\b|\bKept running: Keep running was chosen\b|\bto keep running\b|\bcouldn't keep it running\b"
                 r"|\bkeeps? playing\b|\breadings (?:that )?keep updating\b|\bkeeps going since live started\b|\bkeeps doing so as the window\b"
                 r"|\bkeeps moving between runs\b|\bKeeps measuring until stopped\b|\bthe guard keeps trying\b"
                 r"|\b(?:the |a )?tone kept between runs\b|\bkept changing in the cache\b"),
    # an instruction at the bench or to a file's writer
    ("an instruction", r"\bKeep SMPTE even when\b|\bKeep loops small\b|\bKeep the analyzer['’]s inputs across the outputs\b|\bKeep the flat top under\b"
                       r"|\bKeep the generator low\b|\bKeep the level low\b|\bkeep the level low\b|\bKeep the lower resistor at\b|\bkeep one hand away\b"
                       r"|\bkeep the pop within\b|\bkeep it where it is\b|\bmust not keep the line\b|\bthe path to keep\b"
                       r"|\bkeep the run (?:if it repeats|and report it)\b|\bWhat it can’t keep\b|\bearns its keep\b"
                       r"|\bkeep the window's standard title bar\b|\bkeep the window off screen\b|\bit is kept off screen otherwise\b|\bkeep the tone clear of the mains\b|\bkeep the whole height\b"
                       r"|\bkeep hum out of a result\b|\bkeep a hum loop out of the measurement\b|\bkeep both to the band\b"),
    # leaving something where it is, when the app is uninstalled: the switch's name, and the README's words on it
    ("left where it is", r"\bKeep my settings\b"),
    # a measurement's or a filter's own behaviour: what it holds on to, holds clear or holds within
    ("held as it works", r"\bAuto keeps 3 dB\b|\bKeeps the DUT output at the target level\b|\bkeeps hum in the result\b|\bhum kept\b|\bkeeps detail like a crossover notch\b|\bKeeps detail like\b"
                         r"|\bkeeps (?:both to the (?:same )?band|a signal present|a steady ramp|a ramp|an amplifier out of hard clipping)\b"
                         r"|\bcoil that keeps a capacitive load off\b|\bkeeps its (?:spacing|level|low tone|operating point|own zoom|place with the steps|row|shape|button in the legend|figure and its tone|name\))"
                         r"|\bkeeps the (?:window chosen|notch at the width|sidebands’ phases|size you chose|spacing|tone within the lobe|tone on a bin|limit only where|order they came|keyboard until|name its file|analyzer's serial number|volts|mains|harmonics of a|harmonics of 50 and 60 Hz mains|zoom|large FFT’s resolution)\b"
                         r"|\bkeep the (?:large FFT’s resolution|order of the list|spacing|crest low|starting value)\b|\bkeep their own (?:units|colours)\b"
                         r"|\bkeeps (?:most of the noise out|clear of the mains|every one of the mains|this panel open|to what the steady|everything, and|only what is locked)\b"
                         r"|\bkeep to these unless\b|\bkeep theirs\b|\bkeep its harmonics\b|\bkeep it long after switch-off\b|\bdither keep it\b"
                         r"|\bkeeps it (?:at ±|nearer|within the lobe)|\bkeeps them within their lobes\b|\b(?:larger|smaller) FFT keeps it\b|\bThe table keeps it\b"
                         r"|\band a new run keeps it\b|\bA saved picture keeps the zoom\b|\bkeeping the whole height\b|\bA level keeps one entry at least\b"
                         r"|\bkeeps what it is(?:,| at)|\bkeeps its last pass shown\b|\bkept unrounded\b|\bkept as data\b|\bkept the spread\b"
                         r"|\b(?:is|are) kept out\b|\bcan't be kept flat to its ends\b|\bkept in the averaged period\b|\bthe corner kept at\b"
                         r"|\bAES6-2008 keeps as its deprecated\b|\bkeeps dither on in both channels\b|\bits buffer is kept, not freed\b"),
    # a choice within one measurement: the acquisition, try, point, step or block used, the rest dropped
    ("used within a measurement", r"\bWhat a step keeps when its retries\b|\b(?:never settles|never agreed) keeps (?:the acquisition|its last try)\b"
                                  r"|\b(?:Last|Median) acquisition keeps the (?:last try|try whose)\b|\band keeps the last\. The two\b"
                                  r"|\bBefore a (?:stepped sweep keeps a point|point is kept it proves)\b|\bthe one kept\b|\bthe point is kept, and a note\b"
                                  r"|\bis kept as it is, unless\b|\bare kept as they are\b|\btones that pass kept\b|\ba step it kept\b|\bkept or not\b"
                                  r"|\bnone kept \(a held sweep\b|\bkept if it holds a\b|\bthe (?:second|second acquisition) is kept\b|\bread and kept\b"
                                  r"|\bthe last is kept\b|\bmedian is kept\b|\bthe step was kept as read\b|\band kept from a reading that held\b"
                                  r"|\bno point (?:of the response was|is) kept\b|\bthe bound is kept\b|\bkept as bounds\b|\beach kept from its second take\b"
                                  r"|\bkept, as (?:it|what it(?: found)?) may be the device's\b|\bthat (?:hold it|use this record) are kept and flagged\b"
                                  r"|\bkept, because the (?:cause may be|check can't tell)\b"
                                  r"|\bwithheld, \d+ kept\b|\b(?:\d+|it is|they are) kept; their notes say so\b"
                                  r"|\bthe rating is kept: it is kept only where\b|\bkept within what the load\b|\bThose ranges keep the starting value\b"),
    # a DAC or a path that holds on to bits of the word it is sent
    ("bits held", r"\b(?:a|the) path(?: that)? keeps\b|\bDAC (?:may keep|that keeps|keeps every bit)\b|\b[Ww]hether (?:it|the path) keeps all\b|\bkeeps (?:fewer than \d+|a little under \d+) bits\b|\bkeeps every bit\b"
                  r"|\bbits kept\b|\bkeeps the toggles'|\bevery bit is kept\b|\b\d+ bits kept\)|\bof them kept: |\bthe path keeps\)"),
    # a check's own name, decided as it is
    ("a check's name", r"\bEvery block of the listening kept\b|\bWhether the sweep kept one input range\b"),
]
_RX = [(why, re.compile(p, re.I)) for why, p in OTHER_SENSES]


def kept_words(text: str) -> list:
    """Each "keep" word in `text` that no other sense lets stand, with a little of what is round it."""
    if not text or not KEEP.search(text):
        return []
    t = text
    for _, rx in _RX:
        t = rx.sub(lambda m: "·" * len(m.group(0)), t)
    return [text[max(0, m.start() - 30):m.end() + 30] for m in KEEP.finditer(t)]
