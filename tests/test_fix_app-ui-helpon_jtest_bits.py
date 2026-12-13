"""The J-test word-length help says what is played when the stream is shorter than the word asked: a 24-bit request
on a 16-bit stream plays the 16-bit form (app.dacsource._jtest_plans takes the shorter of the two), and that form is
labelled as an adaptation [design 5.3; dac.signals.exact]."""
import json
from pathlib import Path

from app import dacsource as DS
from dac import signals as S

ROOT = Path(__file__).resolve().parents[1]
HELP = json.loads((ROOT / "app" / "ui" / "help.json").read_text(encoding="utf-8"))


def _played_bits(stream_bits: int, asked: int) -> int:
    P = DS._Pcm(rate=48000, bits=stream_bits, dither="tpdf", seed=1, acquisition_s=1.0, l1=0.0, edge=20000.0)
    plans = DS._jtest_plans(P, {}, {"jtest": {"bits": asked}})
    jt = [p for p in plans if p.name == "jtest"][0]
    return jt.spec.bits


def test_jtest_bits_help_says_a_24_bit_request_on_a_16_bit_stream_plays_the_16_bit_form():
    assert _played_bits(16, 24) == 16                                     # what the program does
    assert _played_bits(24, 24) == 24
    notes = " ".join(S.make(DS._Pcm(rate=48000, bits=16, dither="tpdf", seed=1, acquisition_s=1.0, l1=0.0,
                                    edge=20000.0).spec("jtest", bits=16)).notes)
    assert "16-bit form is an adaptation" in notes                        # the label the played signal carries
    text = " ".join(HELP["topics"]["jtest_bits"]["paras"])
    assert "16-bit stream" in text, text
    assert "24 bits asked" in text and "16-bit form" in text and "adaptation" in text, text
