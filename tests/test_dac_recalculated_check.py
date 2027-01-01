"""A DAC check recalculated from its recording may not be able to read every part as it was played: a part whose signal
can't be made again. What the original failed then reads "not shown". Such a recalculation that failed no path check counts
for nothing at the gate (Controller._dac_counts_not): a refusal stands, and so does a permission, as if it were not in the
project. One that failed a path check counts, and so does every other run.

The sequences that got past an earlier cure stand here by name. After them, every sequence of up to four events is held
against the gate's rule without this one (`before`, written out below).

Everything runs in demo mode on records kept in a temporary project, or made by hand; nothing plays."""
import copy
import itertools
import json
from types import SimpleNamespace

import pytest

from app import engine as E
from app import present as PR
from app.controller import DAC_WORD_LENGTH_CHECKS, Controller
from test_dac_controller import SHARP, _native_dir, checked, confirm, ctl, digital  # noqa: F401

LEFT = {"level": "bad", "id": "part.unreadable", "reason": "digest-differs", "part": "pcm:t0", "text": (
    "Part pcm:t0 is left out: its signal could not be made again exactly as it was played (digest aa recorded, bb now).")}
READ = dict(LEFT, text=(
    "Part pcm:t0 was compared with a signal that is not exactly the one played: it could not be made again as it was "
    "(digest aa recorded, bb now)."))
UNDESCRIBED = {"level": "bad", "id": "part.unreadable", "reason": "part-unreadable", "part": "pcm:t0",
               "text": "The description of part pcm:t0's signal could not be read: 'kind'."}
OLD = {"level": "bad", "text": "The signal of part pcm:t0 could not be made again, so the part is left out: no such shape"}
OLD_READ = {"level": "bad", "text": (
    "The signal of part pcm:t0 made again from its description does not match the digest recorded when it was played, so what was "
    "compared is not what was sent: aa against bb.")}
FAILED = [{"name": "channels", "word": "failed", "detail": "Left and right are swapped."}]
SILENT = [{"name": "channels", "word": "not shown", "detail": "No part was played for it."}]
GOOD = [{"name": "channels", "word": "confirmed"}]
OVER = "Run {} is a recalculation in which a part could not be read as it was played, so it does not count."


def recalculated(c, rid, paths, checks=()):
    """What analyse_again keeps: a run made from another's recording, naming it."""
    was = c.session.run_record(rid)
    res = copy.deepcopy(was["results"])
    res["dac"]["paths"], res["checks"] = copy.deepcopy(paths), [dict(x) for x in checks]
    return c.session.add_run("dac", was["settings"], E.Raw("dac", 192000, {}), res, None,
                             {"reanalysedFrom": {"id": rid, "created": was["created"]}})["id"]


def why(c):
    with c.lock:
        return c._dac_not_checked("thd", c.settings), c._dac_not_checked_say(c.settings)


def wiring(c, mode):
    c.patch_settings({"path": {"mode": mode}})


def dated(c, rid, when):
    c.session.update_run(rid, created=when)
    c._dac_last_cache = None


def not_made(c, when):
    with c.lock:
        c._dac_check_failed = {c._dac_key(c.settings): (when, "the DAC was off")}


@pytest.fixture
def dac(ctl):  # noqa: F811
    digital(ctl, device=SHARP)
    confirm(ctl)
    return ctl


# -- the sequences found by reading ------------------------------------------------------------------------------------------

def test_1_a_failure_on_the_other_wiring_stays(dac):
    wiring(dac, "Unbalanced")
    good = checked(dac)
    wiring(dac, "Balanced")
    bad = checked(dac, paths=FAILED)
    wiring(dac, "Unbalanced")
    rid = recalculated(dac, good, SILENT, [LEFT])
    said, say = why(dac)
    assert said and f"run {bad}" in said and "failed its path check (Channel identification)" in said
    assert said.endswith(OVER.format(rid)) and say.endswith(OVER.format(rid))


def test_2_an_incomplete_copy_does_not_clear_what_another_failed(dac):
    first = checked(dac)
    bad = recalculated(dac, first, FAILED, [LEFT])
    rid = recalculated(dac, first, SILENT, [LEFT])
    said, _ = why(dac)
    assert said and f"run {bad}" in said and said.endswith(OVER.format(rid))


@pytest.mark.parametrize("line", (LEFT, READ, UNDESCRIBED, OLD, OLD_READ),
                         ids=("left out", "read against another signal", "no description", "older, left out", "older, read"))
def test_3_any_part_that_could_not_be_read_as_played_is_known_by_its_id_or_its_older_words(dac, line):
    first = checked(dac, paths=FAILED)
    alone = why(dac)
    rid = recalculated(dac, first, SILENT, [line])
    said, say = why(dac)
    assert said == f"{alone[0]} {OVER.format(rid)}" and say == f"{alone[1]} {OVER.format(rid)}"
    with pytest.raises(Exception) as e:
        dac.run("thd")
    assert e.value.code == "dac_not_checked" and f"run {first}" in str(e.value)
    checked(dac)                                                    # a check made since, and good
    assert why(dac)[0] is None


def test_4_an_hour_that_comes_twice_when_the_clocks_go_back_lets_nothing_through(dac):
    good = checked(dac)
    rid = recalculated(dac, good, SILENT, [LEFT])
    dated(dac, good, "2026-11-01T01:50:00")
    dated(dac, rid, "2026-11-01T01:05:00")
    not_made(dac, "2026-11-01T01:10:00")
    assert "could not be made (the DAC was off)" in why(dac)[0]
    # nor does such a copy, the newer by its own date, clear a check that could not be made
    dated(dac, rid, "2026-11-01T02:30:00")
    not_made(dac, "2026-11-01T02:10:00")
    said, say = why(dac)
    assert "could not be made (the DAC was off)" in said and said.endswith(OVER.format(rid)) and say.endswith(OVER.format(rid))


def test_5_a_repaired_failure_does_not_come_back(dac):
    bad = checked(dac, paths=FAILED)
    checked(dac)
    recalculated(dac, bad, SILENT, [LEFT])
    assert why(dac)[0] is None


def test_6_a_long_chain_of_copies_and_an_original_in_the_trash_change_nothing(dac):
    good = checked(dac)
    bad = rid = checked(dac, paths=FAILED)
    for _ in range(101):
        rid = recalculated(dac, rid, SILENT, [LEFT])
    assert f"run {bad}" in why(dac)[0]
    dac.session.delete_run(bad)                                     # as if neither it nor its copies were there
    dac._dac_last_cache = None
    assert why(dac)[0] is None
    dac.session.delete_run(good)
    dac._dac_last_cache = None
    said, say = why(dac)
    assert said and "has no DAC check" in said and said.endswith(OVER.format(rid))
    assert "has not been checked" in say and say.endswith(OVER.format(rid))


# -- what counts -------------------------------------------------------------------------------------------------------------

def test_what_the_copy_failed_counts_and_a_whole_copy_counts_as_any_check(dac):
    first = checked(dac, paths=GOOD)
    rid = recalculated(dac, first, FAILED, [LEFT])
    assert f"run {rid}" in why(dac)[0] and "does not count" not in why(dac)[0]
    recalculated(dac, rid, GOOD)
    assert why(dac)[0] is None                                      # every part read: as any check


def test_a_copy_that_failed_only_the_word_length_clears_nothing(dac):
    """A word length found stops no measurement (_dac_failed_paths), so at the gate it is no failure of the copy."""
    bad = checked(dac, paths=FAILED)
    recalculated(dac, bad, SILENT + [{"name": DAC_WORD_LENGTH_CHECKS, "word": "failed"}], [LEFT])
    assert why(dac)[0] and f"run {bad}" in why(dac)[0]


def test_a_check_made_here_with_a_part_left_out_counts_as_before(dac):
    """Not a recalculation: nothing was cleared by reading it again."""
    checked(dac, paths=FAILED)
    rid = checked(dac, paths=SILENT)
    rec = dac.session.run_record(rid)
    dac.session.update_run(rid, results=dict(rec["results"], checks=[LEFT]))
    dac._dac_last_cache = None
    assert why(dac)[0] is None


def test_the_levels_are_read_from_such_a_copy_as_before(dac):
    rid = recalculated(dac, checked(dac), SILENT, [LEFT])
    with dac.lock:
        assert dac._dac_last(dac.settings)[0] == rid


@pytest.mark.parametrize("line", (LEFT, READ), ids=("left out", "read against another signal"))
def test_the_page_of_such_a_copy_says_that_it_does_not_count(dac, line):
    rid = recalculated(dac, checked(dac), SILENT, [line])
    said = json.dumps(PR.present("dac", dac.session.run_record(rid)), ensure_ascii=False)
    assert "go ahead" not in said
    assert "A part of this recalculation could not be read as it was played, so it does not count" in said
    whole = recalculated(dac, rid, GOOD)
    assert "Measurements can go ahead" in json.dumps(PR.present("dac", dac.session.run_record(whole)), ensure_ascii=False)


# -- every sequence of up to four events ---------------------------------------------------------------------------------------

PASS, FAIL, UNMADE, LESS, LESS_FAILED, WHOLE = KINDS = (
    "passes", "fails", "could not be made", "incomplete copy, nothing failed", "incomplete copy, something failed",
    "whole copy, passes")
WIRINGS = ("Unbalanced", "Balanced")
EVENTS = tuple(itertools.product(KINDS, WIRINGS))
CLOCKS = {"forward": (1, 2, 3, 4), "back after two": (3, 4, 1, 2), "back after one": (4, 1, 2, 3), "backward": (4, 3, 2, 1)}
SHORT = {k: v for k, v in CLOCKS.items() if k != "forward"}


def when(hour):
    return f"2026-11-01T0{hour}:00:00"


def before(runs, unmade, here=False):
    """Whether the gate refused a measurement with unbalanced inputs by its rule before recalculations were told apart. runs:
    (kind, wiring, hour) in the project's order; unmade: {wiring: hour} of the checks that could not be made. The latest check
    that could not be made stops it unless the newest run, whatever its wiring, is newer; then that newest run stops it where it
    failed; then the last run of its own wiring does, where there is none or where it failed. here: a check goes before it in
    the same job."""
    newest = runs[-1] if runs else None
    own = [r for r in runs if r[1] == "Unbalanced"]
    if unmade and (newest is None or newest[2] <= max(unmade.values())):
        return True
    if here:
        return False
    failed = (FAIL, LESS_FAILED)
    return newest is not None and newest[0] in failed or not own or own[-1][0] in failed


def project(events, hours):
    """What a sequence of events leaves: the runs, and the checks that could not be made; one made since takes the place of one
    of its wiring that could not be (a recalculation is no check made)."""
    runs, unmade = [], {}
    for (kind, mode), hour in zip(events, hours):
        if kind == UNMADE:
            unmade[mode] = hour
            continue
        if kind in (PASS, FAIL):
            unmade.pop(mode, None)
        runs.append((kind, mode, hour))
    return runs, unmade


@pytest.fixture
def gate(dac, monkeypatch):
    """refused(runs, unmade, here) by the program's own gate, on records made by hand, each read once."""
    records, keys = {}, {}
    for mode in reversed(WIRINGS):                                  # (unbalanced inputs in force at the end)
        wiring(dac, mode)
        s = copy.deepcopy(dac.settings)
        keys[mode] = dac._dac_key(s)
        for kind, hour in itertools.product(KINDS, range(1, 5)):
            paths = FAILED if kind in (FAIL, LESS_FAILED) else SILENT if kind == LESS else GOOD
            rec = {"created": when(hour), "settings": s, "results": {"dac": {"paths": paths},
                                                                     "checks": [LEFT] if kind in (LESS, LESS_FAILED) else []}}
            if kind in (LESS, LESS_FAILED, WHOLE):
                rec["reanalysedFrom"] = {"id": "r0000", "created": when(hour)}
            records[(kind, mode, hour)] = rec
    sess = SimpleNamespace(runs=[], run_record=records.__getitem__)
    settings = copy.deepcopy(dac.settings)

    def refused(runs, unmade, here=False):
        sess.runs = [{"id": r, "meas": "dac"} for r in runs]
        dac._dac_check_failed = {keys[m]: (when(h), "the DAC was off") for m, h in unmade.items()}
        return dac._dac_not_checked("thd", settings, checked_here=here)
    refused.say = lambda: dac._dac_not_checked_say(settings)
    with monkeypatch.context() as m, dac.lock:                      # (undone before the project is closed)
        m.setattr(dac, "session", sess)
        m.setattr(dac, "_dac_key", lambda s: keys[s["path"]["mode"]])           # (the same keys, looked up)
        yield refused


def sequences(longest=4):
    """(events, hours): every one of up to `longest` events with the clock going forward, and every one of up to three with each
    clock that goes back."""
    for n in range(longest + 1):
        for events in itertools.product(EVENTS, repeat=n):
            yield events, CLOCKS["forward"][:n]
            if 2 <= n <= 3:
                for hours in SHORT.values():
                    yield events, hours[:n]


def broken(refused, longest=4):
    """Which of the three statements some sequence breaks, each with the first that does, and how many sequences were asked."""
    out, asked, memo = {}, 0, {}

    def ask(runs, unmade, here):
        k = (tuple(runs), tuple(sorted(unmade.items())), here)
        if k not in memo:
            memo[k] = refused(list(runs), unmade, here) is not None
        return memo[k]
    for events, hours in sequences(longest):
        runs, unmade = project(events, hours)
        less = [r for r in runs if r[0] != LESS]
        for here in (False, True):
            asked += 1
            now, was = ask(runs, unmade, here), before(runs, unmade, here)
            if was and not now:
                out.setdefault(1, (events, hours, here))            # 1. what was refused is refused
            if not now and ask(less, unmade, here):
                out.setdefault(2, (events, hours, here))            # 2. what is allowed is allowed without such copies
            if len(less) == len(runs) and now != was:
                out.setdefault(3, (events, hours, here))            # 3. without such a copy nothing changes
    return out, asked


def test_over_every_sequence_nothing_is_looser_and_no_incomplete_copy_lets_a_measurement_through(gate):
    out, asked = broken(gate)
    assert out == {}
    assert asked == 2 * (sum(len(EVENTS) ** n for n in range(5)) + len(SHORT) * (12 ** 2 + 12 ** 3))


def test_both_wordings_name_the_copy_that_was_passed_over_and_only_then(gate):
    for events, hours in sequences(3):
        runs, unmade = project(events, hours)
        said = gate(runs, unmade)
        if said is None:
            continue
        own = [r for r in runs if r[1] == "Unbalanced"]
        over = next((r[-1] for r in (runs, own) if r and r[-1][0] == LESS), None)
        for text in (said, gate.say()):
            assert text.endswith(OVER.format(over)) if over else "does not count" not in text, (events, hours, text)


def _always_every_run(monkeypatch):
    monkeypatch.setattr(Controller, "_dac_counts_not", staticmethod(lambda copied, res: False))


def _failures_passed_over_too(monkeypatch):
    monkeypatch.setattr(Controller, "_dac_counts_not", staticmethod(lambda copied, res: bool(copied) and bool(res["checks"])))


def _whole_copies_passed_over_too(monkeypatch):
    monkeypatch.setattr(Controller, "_dac_counts_not", staticmethod(
        lambda copied, res: bool(copied) and not Controller._dac_failed_paths(res)))


def _one_comparison(counted):
    def put(monkeypatch):
        find = Controller._dac_newest_any

        def not_made(self, s):
            failed, x = self._dac_failed_any(s), find(self, s, counted=counted)
            return failed if failed is not None and (x is None or str(x[1]) <= failed[0]) else None
        monkeypatch.setattr(Controller, "_dac_not_made", not_made)
    return put


def _own_wiring_only(monkeypatch):
    monkeypatch.setattr(Controller, "_dac_newer_failed", lambda self, newest, last: False)


@pytest.mark.parametrize("breaks, found", (
    (_always_every_run, {2}), (_failures_passed_over_too, {1, 3}), (_whole_copies_passed_over_too, {3}),
    (_one_comparison(True), {1}), (_one_comparison(False), {2}), (_own_wiring_only, {1, 3})),
    ids=("no copy passed over", "a copy's own failure passed over", "whole copies passed over", "compared with what counts alone",
         "compared with every run alone", "the other wiring not asked"))
def test_each_statement_fails_when_the_rule_is_broken_on_purpose(gate, monkeypatch, breaks, found):
    breaks(monkeypatch)
    assert set(broken(gate, 3)[0]) == found
