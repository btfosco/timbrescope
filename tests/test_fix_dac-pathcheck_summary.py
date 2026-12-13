"""The short summary of a run says what a confirmed rate check shows and not more [design 6.2, "Rate"]: the tone's
image where a converter at the signal's rate puts it, which samples repeated into a converter at a multiple of the rate
also leave, so not the converter's own rate. The check's own detail says so (dac.pathcheck); the summary, read without
it, says so as well."""
from __future__ import annotations

from app import dacanalyse as DA
from dac.model import PathCheck


def test_a_confirmed_rate_check_in_the_summary_does_not_claim_the_converters_rate():
    words = DA._paths_words([PathCheck("rate", "confirmed", "The image of the rate-check tone sits ...", {}),
                             PathCheck("level", "confirmed", "...", {})])
    assert "does not show the converter's own rate" in words, words
    # (changed on purpose in 0.11.0: each check by the name the page gives it)
    assert words.startswith("In this run, confirmed: DAC runs at the rate sent (") and words.endswith("), Output level vs maker and past runs."), words
    other = DA._paths_words([PathCheck("rate", "failed", "...", {}), PathCheck("continuity", "cannot tell", "...", {})])
    assert other == "In this run, failed: DAC runs at the rate sent; inconclusive: Stream continuity.", other
