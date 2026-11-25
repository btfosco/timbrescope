"""The naming audit of tests/test_gate_names.py sees a claim to the standard made without a clause: "Dynamic range
(AES17)" in a summary is the standard's full name on a reading whose room temperature was not stated [design 0, rule
3; AES17 4.1; design errata E11], and must be caught as surely as "AES17 6.4.1" alone. The qualified forms, a mention
of the standard that is no claim, and a departure's clause stay allowed."""
import pytest

import tests.test_gate_names as TG


@pytest.mark.parametrize("text", (
    "Dynamic range (AES17): 118.2 dB",
    "Dynamic range (AES17-2020), left",
    "Idle noise per AES17",
    "THD+N to AES17.",
    "AES17: -98.1 dB",
    "Dynamic range (AES17 6.4.1): 118.2 dB",                  # the clause form, caught before as now
    # the name followed by more words, where a word before it claims conformance with it
    "Dynamic range per AES17 at 1 kHz",
    "THD+N measured to AES17-2020 at full scale",
    "Idle noise under AES17 with the weighting",
    "Gain measured according to AES17 in the passband",
    "Dynamic range in accordance with AES17 by default",
    "Dynamic range, AES17 compliant",
    "THD+N, AES17-conformant at 997 Hz",
))
def test_a_bare_claim_with_or_without_its_clause_is_caught(text):
    assert TG._bare(text), text


@pytest.mark.parametrize("text", (
    "Dynamic range (by the method of AES17 6.4.1): 118.2 dB",
    "Group delay variation (a reading of AES17 6.8.4)",
    "Dynamic range (by the method of AES17): 118.2 dB",
    # the qualifier begins a sentence as well as it follows a label
    "By the method of AES17.",
    "By the method of AES17 6.4.1: 118.2 dB",
    "A reading of AES17 6.8.4.",
    "Read through the AES17-2020 notch",                       # the standard named as a source, not a claim
    "AES17's standard low-pass",
    "Measured with AES17's standard low-pass",                 # a word before it, but the standard's own filter
    "Digital zero as AES17-2020 defines it",
    "Level, outside the AES17 set",
    "Dynamic range: 118.2 dB",
    "",
    None,
))
def test_a_qualified_claim_or_no_claim_passes(text):
    assert not TG._bare(text), text
