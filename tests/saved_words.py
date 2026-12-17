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
    # a name a program reads, said where the interface for scripts names it: a route, a flag, a member, an answer
    ("a machine name", r"data-[\w-]+=\"[^\"]*\"|/live/keep\b|--keep\b|\blive keep\b|\bkeep\?: |\bkept\?, |\bstimulus, kept, fitted\b|\bkeep \(keep running|\bkeep is true or false\b|\bkeep and at go\b|\bkeep is \\?\"V|\(\?:kept\|saved\)|\"keep\"|'keep'"),
    # going on: the quit question's Keep running, the idle tone, live readings, a graph that follows the window
    ("going on", r"\bkeep(?:s|ing)? (?:it )?(?:running|playing|updating|going|doing so|moving|measuring|trying)\b|\bKept running\b"),
    ("the idle tone", r"\b(?:the |a )?tone kept between runs\b|\btone kept on\b"),
    # held to a limit or out of the way: an instruction at the bench, a range, a band, a filter
    ("held clear", r"\bkeep(?:s|ing)? (?:(?:[\w’'+±.-]+ ){0,6}?)(?:clear|out|away|low|small|off|within|under|nearer|flat|long after)\b"),
    ("held clear", r"\b(?:is|are|be) kept (?:out|within|flat|clear)\b|\bkept (?:out|flat) (?:of|to)\b|\bkeeps? (?:to|both to)\b"),
    ("an instruction", r"\bKeep (?:SMPTE|loops small|the analyzer's inputs across|the analyzer’s inputs across|the level low|the generator low|the lower resistor|the flat top|it where it is|in mind)\b|\bkeep (?:the pop|it where it is|one hand)\b"),
    ("what to leave", r"\bmust not keep the line\b|\bthe path to keep\b|\bkeep the run (?:if it repeats|and report it)\b|\bWhat it can’t keep\b|\bearns its keep\b"),
    # what a thing holds on to as it works: its spacing, its level, its name, its own units, a zoom, a row, a window
    ("holds on to", r"\bkeep(?:s|ing)? (?:its|their|the|that) (?:own )?(?:spacing|level|low tone|units|colours|zoom|operating point|name|place|shape|row|button|window chosen|order|whole height|keyboard|sidebands’ phases|size you chose|large FFT’s resolution|notch|tone|harmonics|starting value|limit|mains|power|voltage|volts|figure|bound|grade|mark|date|LINK LED|crest|analyzer['’]s serial number)\b"),
    ("holds on to", r"\bkeeps? (?:a signal present|a steady ramp|a ramp|only what is locked|both|detail|hum|3 dB|this panel open|theirs|what it is|it nearer|it within|them within|it long after|its last pass shown|it:)\b|\b(?:run|FFT|table|Hann|Off,) keeps (?:it|them)\b|\bkeep it\.\B|\bneed dither keep it\b|\bkeeps one entry at least\b|\bwhich keeps everything\b|\bWhat a step keeps when its retries\b|\bkeeps it at ±|\bkept as bounds\b|\bkeeps the (?:volts|tone on a bin|harmonics)\b"),
    ("holds on to", r"\bhum kept\b|\bkept unrounded\b|\bkept as data\b|\bkept the spread\b"),
    # a choice within one measurement: the acquisition, try, point, step, block, band or tone used, the rest dropped
    ("used within a measurement", r"\b(?:point|step|try|acquisition|second|block|tone|tones|order|band|bands|bound|readings that hold it|blocks? of the listening) (?:is |was |are )?(?:the one )?kept\b|\bkept or not\b|\band none kept\b|\b(?:is|are|was|and|be) kept (?:as it is|as they are|as read|as bounds|from a reading|if|while)\b|\bkept, as (?:it|what it(?: found)?) may be the device's\b|\bthe last is kept\b|\bread and kept\b|\bwithheld, \d+ kept\b|\b\{?\w*\}? kept; their notes say so\b|\bthe one kept\b|\bkept from (?:its second take|a reading)\b|\bkept the (?:same|one)\b"),
    # a DAC or a path that holds on to bits of the word it is sent
    ("bits held", r"\b(?:\d+|\{\w+\}|all \{?\w+\}?|every bit|fewer than \d+ bits|a little under \d+ bits|\w+ bits) (?:is |are )?kept\b|\bkeeps? (?:\d+|\{\w+\}|all|every|fewer|a little)\b|\bbits kept\b|\bkeeps the toggles' mean\b|\bevery bit is kept\b"),
    # a step's choice of acquisition, as a step of a stepped sweep makes it (the Settling timeout action's choices)
    ("used within a measurement", r"\bkeeps (?:the last\b|the acquisition|the try|a point|its last try)|\btones that pass kept\b|\ba step it kept\b|\b(?:the rating|it|the limit) is kept\b|\b(?:the|a) path(?: that)? keeps\b|\bkeeps dither on\b|\bof them kept\b|\bthe corner kept at\b|\bkept in the averaged period\b|\bno point of the response was kept\b|\bno point is kept\b"),
    ("a standard's", r"\bAES6-2008 keeps\b"),
    ("a window's title bar", r"\bkeep the window's standard title bar\b"),
    # a check's own name, decided as it is
    ("a check's name", r"\bEvery block of the listening kept\b|\bWhether the sweep kept one input range\b"),
    # memory, not storage: a buffer not freed
    ("memory", r"\bits buffer is kept, not freed\b"),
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
