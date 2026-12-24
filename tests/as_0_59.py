"""What versions after 0.59.0 changed on purpose in AES17's figures and in how the analyzer's own is read, put back as
0.59.0 had it: the runs stored before (tests/char_golden.py, tests/peak_golden.py) are then still compared figure for
figure and word for word, so nothing else in them has moved. Each change has tests of its own, named here."""
import re


def put_back(monkeypatch):
    """monkeypatch: pytest's, or its MonkeyPatch in a script."""
    from app import characterise as CH
    from dac import capture as C
    from dac import pathcheck as PC
    from dac.clock import blocks as BK
    from dac.meas import aes17 as A
    from dac.meas import checks as K

    # a loopback figure between two distances read off the line between them, now the larger of the two
    # (tests/test_dacfix_ae_analyzers_own.py)
    by_under_now = C._by_under

    def by_under(points, u, hold_further):
        if points and min(points) <= u <= max(points):
            return C._interp(list(points), list(points.values()), u), None
        return by_under_now(points, u, hold_further)
    monkeypatch.setattr(C, "_by_under", by_under)
    monkeypatch.setattr(C, "larger_between", lambda points, u: "")

    # no noise saved above the audio band, now for AES17 6.4.3, and none read from a record that holds it
    # (tests/test_dacfix_ae_out_of_band_noise.py)
    monkeypatch.setattr(CH, "high_noise_dbv", lambda x, fs: None)
    from_json = C.Characterisation.from_json
    monkeypatch.setattr(C.Characterisation, "from_json", staticmethod(
        lambda d, *a, **k: from_json({n: v for n, v in d.items() if n != "highNoiseDbv"}, *a, **k)))

    # the two methods' time-domain chain half-way down at 20 Hz on every record, now flat there where the record is long
    # enough, and said to be flat from 40 Hz where it is not (tests/test_dacfix_ae_chain_low_edge.py)
    monkeypatch.setattr(K, "chain_whole_lo", lambda *a, **k: False)
    monkeypatch.setattr(K, "CHAIN_FLAT_FROM", "")

    # no word of what two pilots can't show, now with a confirmed pilots' check and where continuity names the records
    # they time (tests/test_dacfix_clock.py, tests/test_dacfix_pc.py)
    pilot_slip, path_check = BK.pilot_slip, PC.PathCheck

    def slip(*args, **kw):
        got = pilot_slip(*args, **kw)
        return dict(got, text=got["text"].replace(f" {BK.PILOTS_LIMIT_WORDS}.", ""))

    def check(name, word, detail, *args, **kw):
        return path_check(name, word, detail.replace(f" ({PC.PILOTS_LIMIT_WORDS})", ""), *args, **kw)
    monkeypatch.setattr(BK, "pilot_slip", slip)
    monkeypatch.setattr(PC, "PathCheck", check)

    # the rate check's summary "confirmed" with no word of what it is confirmed for (tests/test_dacfix_pc.py)
    monkeypatch.setattr(PC, "RATE_CONFIRMED_SCOPE", "confirmed")

    # no word of an L2 saved without its input range, as the stand-ins for a DAC check here save it
    # (tests/test_dacfix_ae_range_pairs.py)
    on_range, of_run = A.l2_on_range, A._l2_of_run

    def l2_on_range(*args):
        v, words = on_range(*args)
        return v, words.replace("; " + A.L2_RANGE_NOT_SAVED, "")

    def l2_of_run(ctx, ch):
        v, notes = of_run(ctx, ch)
        return v, [n for n in notes if n != A.L2_RANGE_NOT_SAVED]
    monkeypatch.setattr(A, "l2_on_range", l2_on_range)
    monkeypatch.setattr(A, "_l2_of_run", l2_of_run)

    # the ladder's levels compared on the 0 dBV range's basis whatever ranges they were read on, now on the basis the most
    # of them can be put on (tests/test_dacfix_ae_range_pairs.py)
    monkeypatch.setattr(A, "_common_basis", lambda ctx, ranges: 0)

    # the words of levels put on, or compared across, input ranges: the range they are on first in the departure and
    # without its sign in the note, and the design document's section in the departure; now the lower range first, signed,
    # and no section (tests/test_dacfix_ae_range_pairs.py, tests/test_dacfix_round_analysis.py)
    as_read, basis_words = A._as_read_departures, A._basis_words

    def as_read_0_59(compared, unknown, low=None):
        lo = f"+{low} dBV" if low else "0 dBV"
        return [re.sub(rf"between the (.+) and {re.escape(lo)} input", rf"between the {lo} and \1 input", d)
                .replace("is not characterised, so", "is not characterised (7.2 item 7), so")
                for d in as_read(compared, unknown, low)]
    monkeypatch.setattr(A, "_as_read_departures", as_read_0_59)
    monkeypatch.setattr(A, "_basis_words", lambda ranges, unknown, low=None: [
        re.sub(rf"(put on the|the step from the) \+{low} dBV", rf"\1 {low} dBV", d) if low else d
        for d in basis_words(ranges, unknown, low)])

    # the ladder's shortfall on the graph of its THD+N, now a graph of its own (tests/test_dacfix_ae_graph_quantities.py)
    monkeypatch.setattr(A, "SHORTFALL_GRAPH", ("levels", "dB"))
