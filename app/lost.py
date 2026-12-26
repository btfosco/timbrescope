"""Frames that a run's single acquisitions lost, as its result says it (Recording.losses, qa403.acquisitions).

An acquisition whose record lost frames is taken again once by the driver, where a second one is the same over again. Here
the run counts those, names each record that it went on with all the same, and says it in a check: what may be missing,
where, how much at the most, and what to do. A run that has such a record is not judged against limits (app.limits), and a
DAC run's checks don't judge that record (app.dacanalyse)."""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from qa403 import acquisitions as A

from . import words as W

CHECK, REASON = "run.losses", "acquisition-lost"
OTHERS = "Closing other programs may help."
AGAIN = f"Run the measurement again. {OTHERS}"
UNGRADED = "part of a recording may be missing"                  # why a limit judges nothing in such a run
SAID = "The results may be wrong. This run is not judged against limits."
CAPTURES = {"": "", "up": ", next higher input range", "again": ", repeat capture"}       # a DAC capture's name after its part's
# what a waveform was, by the measurement that plays it; where one plays several, it names each itself
WAVEFORMS = {"fr": "the sweep", "xtalk": "the sweep", "imp": "the sweep", "wave": "the wave", "gen": "the signal"}


def tone_words(hz: float, dbv: float) -> str:
    return W.minus(f"{W.hz(hz)}, {W.sig(round(float(dbv), 2), 4)} dBV")


def acquisition_words(of: Any, meas: str) -> str:
    """Which acquisition it is, for a person: the tone by its frequency and level, a DAC capture by its part's name."""
    if isinstance(of, (tuple, list)):
        return tone_words(*of)
    if isinstance(of, dict):
        from .dacsource import part_words
        return part_words(str(of.get("part"))) + CAPTURES.get(of.get("which") or "", "")
    if of == "signal":
        return WAVEFORMS.get(meas, "the test signal")
    return "outputs silent" if of == "silence" else str(of)


def entries(tally: Dict[str, Any], meas: str) -> List[Dict[str, Any]]:
    return [dict({k: v for k, v in e.items() if k not in ("of", "rate")}, acquisition=acquisition_words(e["of"], meas)) for e in tally["losses"]]


def counts(tally: Dict[str, Any]) -> Dict[str, int]:
    return {"repeated": int(tally["repeated"]), "withLosses": int(tally["withLosses"])}


def repeated_words(results: Optional[dict]) -> str:
    """How many of the run's recordings were made a second time, beside its other particulars; "" where none was."""
    got = (results or {}).get("acquisitions")
    n = got.get("repeated") if isinstance(got, dict) else 0
    return f"{n} recording{'s' * (n != 1)} repeated after lost frames" if isinstance(n, int) and n > 0 else ""


def note(tally: A.Tally, said: Optional[list] = None) -> Optional[str]:
    """Where what is read is saved as figures rather than as a run (the analyzer's characterisation, the 384 kHz check):
    a note for the records of the tally that lost frames and are not in `said` yet (they are after), or None."""
    said = [] if said is None else said
    records = [a for a in tally.accounts if a.losses and not any(a is b for b in said)]
    if not records:
        return None
    said.extend(records)
    new = [dict(e, of=a.of, rate=a.rate) for a in records for e in a.losses]
    fs = new[0]["rate"]
    of = [dict(e, frame=e["frame"] * fs / e["rate"], frames=e["frames"] and e["frames"] * fs / e["rate"],
               withinFrames=e["withinFrames"] and e["withinFrames"] * fs / e["rate"],
               acquisition=acquisition_words(e["of"], "") + f", {W.sig(e['rate'] / 1000)} kHz sample rate") for e in new]
    return f"{head(of, len(records), fs)}. The figures may be wrong. Run this part again. {OTHERS}"


def goes_on(ctx) -> Callable[[Any], bool]:
    """What a run asks before it plays the same once more for a record that lost frames (qa403.acquisitions.acquiring's
    `again`): no stop was asked for, and that record read no more at the device than the run may reach there: past it a run
    stops, or a check says so, and plays nothing more at that level."""
    def may(rec):
        from . import engine as E
        if ctx.should_stop():
            return False
        top = E.recorded_top_dbv((rec.left, rec.right), rec.fs)
        return top is None or top <= E.input_limit_dbv(ctx.settings) + 0.1
    return may


def passes(check: Callable[[Any], Any]) -> Callable[[Any], bool]:
    """`again` for an acquisition whose record the run holds to `check`, which raises where the run ends there: the same
    check, asked before the same plays once more."""
    def may(rec):
        from . import engine as E
        try:
            check(rec)
        except (E.MeasureError, E.Cancelled):
            return False
        return True
    return may


def counted(meas: str, fn):
    """A measurement's acquisition, with the count of its single acquisitions kept in the recording's meta, and none of
    them taken again where the run would not have gone on (goes_on)."""
    def acquire(ctx):
        with A.counted() as tally, A.acquiring(again=goes_on(ctx)):
            raw = fn(ctx)
        meta = getattr(raw, "meta", None)
        if isinstance(meta, dict):
            meta["acquisitions"] = counts(tally)
            if tally["withLosses"]:
                meta["acquisitionLosses"] = entries(tally, meas)
        return raw
    acquire.__name__, acquire.__doc__ = getattr(fn, "__name__", "acquire"), getattr(fn, "__doc__", None)
    return acquire


def told(fn):
    """A measurement's analysis, with what counted() kept beside the recording: `acquisitions`, and in a run that went on
    with a record that lost frames `losses` and the check. A run saved before they were counted has none of it."""
    def analyse(raw, s):
        res = fn(raw, s)
        meta = getattr(raw, "meta", None) or {}
        got = meta.get("acquisitions")
        if isinstance(got, dict) and isinstance(res, dict):
            res["acquisitions"] = dict(got)
            lost = meta.get("acquisitionLosses")
            if got.get("withLosses") and lost:
                res["losses"] = [dict(e) for e in lost]
                res["checks"] = [check(lost, int(got["withLosses"]), int(raw.fs))] + list(res.get("checks") or [])
        return res
    analyse.__name__, analyse.__doc__ = getattr(fn, "__name__", "analyse"), getattr(fn, "__doc__", None)
    return analyse


def lossy(results: Optional[dict]) -> bool:
    """Whether the run went on with a record that lost frames."""
    got = (results or {}).get("acquisitions")
    return isinstance(got, dict) and bool(got.get("withLosses"))


def _span(s: float) -> str:
    return f"{s:.2f} s" if s >= 0.9995 else f"{s * 1e3:.0f} ms" if s >= 0.0095 else f"{s * 1e3:.1f} ms"


def head(losses: List[dict], records: int, fs: int) -> str:
    """What may be missing: how much at the most, where the first of it is, and in which acquisition."""
    most = [e["withinFrames"] if e["frames"] is None else e["frames"] for e in losses]
    long = f"up to {_span(sum(most) / fs)}" if None not in most else "an unknown length"
    first, n = losses[0], len(losses)
    named = str(first["acquisition"])                  # (a name with brackets of its own is quoted, not put in brackets)
    at = f"{first['frame'] / fs:.2f} s " + (f'in "{named}"' if "(" in named else f"({named})")
    return ((f"Part of a recording may be missing: {long} at {at}" if n == 1 else
             f"Parts of a recording may be missing: {long} at {n} places, the first at {at}") if records == 1 else
            f"Parts of {records} recordings may be missing: {long} in all, the first at {at}")


def check(losses: List[dict], records: int, fs: int) -> Dict[str, Any]:
    return {"level": "warn", "id": CHECK, "outcome": "cannot tell", "reason": REASON, "affects": ["*"],
            "text": f"{head(losses, records, fs)}. {SAID} {AGAIN}"}


def notice(checks: List[Dict[str, Any]], rows: List[Dict[str, Any]], most: int) -> Optional[Dict[str, Any]]:
    """The results page's notice of the check, in the form a listening run's has: its first sentence and what to do, as
    much of it as `most` characters take."""
    k = next((k for k in checks if str(k.get("id")).startswith(CHECK)), None)
    if k is None:
        return None
    first = str((k.get("evidence") or {}).get("words") or "").split(f". {SAID}")[0]
    short = first.split(", the first at ")[0]
    said = next((h for h in (first, short) if len(f"{h}. {AGAIN}") <= most), None)
    text = f"{said}. {AGAIN}" if said else f"{short}. {AGAIN.split('. ')[0]}."
    return {"id": "notice:" + CHECK, "level": "warn", "cause": CHECK, "head": said or short, "text": text,
            "rows": [r["id"] for r in rows if k["id"] in r["members"]], "action": None}
