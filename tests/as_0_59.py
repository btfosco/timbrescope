"""What versions after 0.59.0 changed on purpose in AES17's figures and in how the analyzer's own is read, put back as
0.59.0 had it: the runs stored before (tests/char_golden.py, tests/peak_golden.py) are then still compared figure for
figure and word for word, so nothing else in them has moved. Each change has tests of its own, named here.

Of the releases in between, 0.60.0, 0.63.0, 0.64.0 and 0.65.0 changed nothing that such a run holds. The other two added what
the comparisons leave out themselves, and it alone: 0.61.0 the figure sharedNoise of a characterisation
(tests/char_golden.py's ADDED), 0.62.0 the setting dac.conversion, at its default "None" (tests/test_sequence_page.py's
_run_whole). A flagged block's words and figures and a rate check that sees no image, which 0.62.0 changed too, are in none
of these runs."""
import dataclasses
import math
import re


def put_back(monkeypatch):
    """monkeypatch: pytest's, or its MonkeyPatch in a script."""
    from app import characterise as CH
    from app import dacanalyse as DA
    from dac import capture as C
    from dac import pathcheck as PC
    from dac import thresholds as T
    from dac.clock import blocks as BK
    from dac.meas import aes17 as A
    from dac.meas import aes17more as MM
    from dac.meas import checks as K
    from dac.meas import lowlevel as LL
    from dac.clock.fit import OFFSET_LABEL

    # the rates that the folder of test files lists as its device, now with DSD512 and DSD1024 (tests/test_dac_model.py):
    # only that list in a PCM run's record
    monkeypatch.setattr(T, "DSD_RATES", tuple(r for r in T.DSD_RATES if r <= 12288000))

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
    # they time, and "timed by the pilots" for the pilot tones (tests/test_dacfix_clock.py, tests/test_dacfix_pc.py)
    pilot_slip, path_check = BK.pilot_slip, PC.PathCheck

    def slip(*args, **kw):
        got = pilot_slip(*args, **kw)
        return dict(got, text=got["text"].replace(f" {BK.PILOTS_LIMIT_WORDS}.", ""))

    def check(name, word, detail, *args, **kw):
        return path_check(name, word, detail.replace(f" {PC.PILOTS_LIMIT_WORDS}.", "")
                          .replace("; timed with the pilot tones around them: ", "; timed by the pilots around them: "), *args, **kw)
    monkeypatch.setattr(BK, "pilot_slip", slip)
    monkeypatch.setattr(PC, "PathCheck", check)

    # the smallest slip a record's periods can show worked out in proportion from one frame, now looked for with the slip's own
    # blocks among those it is held against, and none claimed where they hide it (tests/test_dacfix_meeting.py)
    bursts = PC._period_bursts

    def in_proportion(part, ch):
        out = bursts(part, ch)
        if out is not None and "smallestSlipS" in out:
            best = out.get("oneDsdSampleTimes", out["oneFrameTimes"])
            out["smallestSlipS"] = 1.0 / float(part.spec.rate) / math.sqrt(best) if best > 0 else None
        return out
    monkeypatch.setattr(PC, "_period_bursts", in_proportion)

    # the rate check's summary "confirmed" with no word of what it is confirmed for (tests/test_dacfix_pc.py)
    monkeypatch.setattr(PC, "RATE_CONFIRMED_SCOPE", "confirmed")

    # an L2 saved without its input range, as the stand-ins for a DAC check here save it, taken as read on the 0 dBV range with
    # no word of it, now not known (tests/test_dacfix_cures.py)
    saved, basis_of = A.l2_basis_saved, A.l2_basis_of
    monkeypatch.setattr(A, "l2_basis_saved", lambda record, key: True)
    monkeypatch.setattr(A, "l2_basis_of", lambda record, key: basis_of(record, key) if saved(record, key) else 0)

    # a level the DAC check saved held against a capture on whatever range it was read on (tests/test_dacfix_cures.py)
    monkeypatch.setattr(PC, "_saved_on", lambda inp, v, part, key: (v, "", ""))

    # a dynamic range judged against the analyzer's noise alone, now against its harmonics too (tests/test_dacfix_cures.py)
    def noise_alone(ctx, part, ch, edge, ref_v, weight="none", notch=None):
        n = ctx.own_noise_v2(part, ch, A.LOW_HZ, edge, weight=weight, notch=notch)
        return {"own_db": None if n is None else A._S.dr_limits(ref_v, A._db10(n))[0], "kind": "noise",
                "larger_is_better": True}, []
    monkeypatch.setattr(A, "own_under_tone", noise_alone)

    # nothing said of where the DAC check read its gain, and a run's own ladder held against the earlier check's levels with
    # no word of the ranges the two were read on, which the stand-ins for a DAC check here do not save
    # (tests/test_dacfix_levels_ranges.py)
    max_levels = A.max_levels

    def levels(inp):
        res = max_levels(inp)
        for k in (A.GAIN_SOURCE_RECORD, A.GAIN_BASIS_RECORD):
            res.record.pop(k, None)
        return res
    monkeypatch.setattr(A, "max_levels", levels)
    base_record = DA._base_record

    def record(*args, **kw):
        rec = base_record(*args, **kw)
        for k in ("l2BasisRange", A.GAIN_SOURCE_RECORD, A.GAIN_BASIS_RECORD):
            (rec.get("dacLevels") or {}).pop(k, None)
        return rec
    monkeypatch.setattr(DA, "_base_record", record)
    monkeypatch.setattr(PC, "_on_earlier", lambda inp, vals, now, earlier: (dict(vals), {}))

    # in a run with no ladder, the tone at the earlier check's L1 put on the 0 dBV range's basis with no word of it, now on that
    # check's own (tests/test_dacfix_ra_level_ranges.py)
    at_drive = PC._l2_at_drive

    def l2_at_drive(inp, l1_dbfs):
        with monkeypatch.context() as mp:
            mp.setattr(PC, "_on_earlier", lambda inp_, vals, now, earlier: ({
                c: v - (A.l2_step_db({}, A._Ctx(inp_).char, now[""], "") or 0.0) for c, v in vals.items()}, {}))
            return at_drive(inp, l1_dbfs)
    monkeypatch.setattr(PC, "_l2_at_drive", l2_at_drive)

    # mains hum, out-of-band noise and the overload's shortfall re L2 taken against L2 as it was read, whatever ranges the two
    # were read on, with no word of it (tests/test_dacfix_ra_level_ranges.py, tests/test_dacfix_levels_ranges.py)
    def l2_here(inp, part, say=""):
        if inp.l2_v is None or not inp.l2_v > 0:
            return None, "", []
        v, dbv = MM._W.num(inp.l2_v, "V"), 20.0 * math.log10(float(inp.l2_v))
        return dbv, say.format(l2=v) if say else f"dB re L2, {v} ({MM._W.db(dbv, 'dBV')})", []
    monkeypatch.setattr(MM, "_l2_here", l2_here)

    # the ladder's levels compared on the 0 dBV range's basis whatever ranges they were read on, now on the basis the most
    # of them can be put on (tests/test_dacfix_ae_range_pairs.py)
    monkeypatch.setattr(A, "_common_basis", lambda ctx, ranges: 0)

    # the words of levels put on, or compared across, input ranges: the range they are on first in the departure and
    # without its sign in the note, and the design document's section in both; now the lower range first, signed, no section,
    # and other words for the same (tests/test_dacfix_ae_range_pairs.py, tests/test_dacfix_round_analysis.py)
    as_read, basis_words = A._as_read_departures, A._basis_words

    def as_read_0_59(compared, unknown, low=None):
        lo = f"+{low} dBV" if low else "0 dBV"
        return [re.sub(rf"between the (.+) and {re.escape(lo)} input", rf"between the {lo} and \1 input", d)
                .replace("is not characterised, so levels measured", "is not characterised (7.2 item 7), so levels read")
                .replace("are compared without a correction", "are compared as read")
                for d in as_read(compared, unknown, low)]
    monkeypatch.setattr(A, "_as_read_departures", as_read_0_59)

    def basis_words_0_59(ranges, unknown, low=None):
        out = []
        for d in basis_words(ranges, unknown, low):
            d = re.sub(r"^levels measured on the (.+) corrected to the (.+) range for the characterised steps between ranges$",
                       r"levels read on the \1 put on the \2 range's basis by the characterised steps between ranges (7.2 item 7)", d)
            d = d.replace("levels measured there are not corrected", "levels read there are as read (7.2 item 7)")
            out.append(re.sub(rf"(put on the|the step from the) \+{low} dBV", rf"\1 {low} dBV", d) if low else d)
        return out
    monkeypatch.setattr(A, "_basis_words", basis_words_0_59)

    # the ladder's shortfall on the graph of its THD+N, now a graph of its own (tests/test_dacfix_ae_graph_quantities.py)
    monkeypatch.setattr(A, "SHORTFALL_GRAPH", ("levels", "dB"))

    # the clock offset, its drift within the record and its drift over the run with one note, in other words, and the scatter
    # about the fit with none; now the drift over the run has a note of its own and the scatter the offset's
    # (tests/test_fix_dsd-peak_everywhere.py)
    x18_clock = LL.x18_clock

    def clock(inp):
        res = x18_clock(inp)
        now = " ".join(next((r.notes for r in res.readings if r.key == "clockPpm"), ()))
        m = re.fullmatch(r"Relative to the analyzer's clock, whose accuracy is unknown\. Read from part (.+?)"
                         r"(?:, which was timed with the clock fit from part .+)?\.", now)
        head = (f"Relative to the analyzer's clock, of unknown accuracy ({OFFSET_LABEL}); from part {m.group(1)}.",) if m else ()
        res.readings = [dataclasses.replace(r, notes=() if r.key == "clockSigma" else head)
                        if r.key in ("clockPpm", "clockDrift", "clockSigma", "clockDriftOverTime") and r.notes else r
                        for r in res.readings]
        return res
    monkeypatch.setattr(LL, "x18_clock", clock)
