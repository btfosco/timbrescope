"""A DAC check recalculated with a part left out (its signal could not be made again as it was played) says "not shown"
where its original failed. It never clears a failure: the measurements that waited still wait, and the refusal names the
run that failed. What the copy itself failed counts, and a copy with every part read counts as any check does.

Everything runs in demo mode on records kept in a temporary project; nothing plays."""
import copy
import json

import pytest

from app import engine as E
from app import present as PR
from test_dac_controller import SHARP, _native_dir, checked, confirm, ctl, digital  # noqa: F401

LEFT = {"level": "bad", "id": "part.unreadable", "reason": "digest-differs", "part": "pcm:t0", "text": (
    "The signal of part pcm:t0 made again from its description does not match the digest recorded when it was played, so the "
    "part is left out: aa against bb.")}
READ = dict(LEFT, text=(
    "The signal of part pcm:t0 made again from its description does not match the digest recorded when it was played, so "
    "what was compared is not what was sent: aa against bb."))
OLD = {"level": "bad", "text": "The signal of part pcm:t0 could not be made again, so the part is left out: no such shape"}
FAILED = [{"name": "channels", "word": "failed", "detail": "Left and right are swapped."}]
SILENT = [{"name": "channels", "word": "not shown", "detail": "No part was played for it."}]
GOOD = [{"name": "channels", "word": "confirmed"}]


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


@pytest.fixture
def dac(ctl):  # noqa: F811
    digital(ctl, device=SHARP)
    confirm(ctl)
    return ctl


@pytest.mark.parametrize("left", (LEFT, OLD), ids=("with its reason", "of an earlier version"))
def test_a_copy_with_a_part_left_out_does_not_clear_what_its_original_failed(dac, left):
    first = checked(dac, paths=FAILED)
    alone = why(dac)
    assert f"run {first}" in alone[0] and "failed its path check" in alone[0]
    rid = recalculated(dac, first, SILENT, [left])
    said, say = why(dac)
    assert said and f"run {first}" in said and "failed its path check" in said and f"Run {rid} is a recalculation" in said
    assert say.startswith("Not run: the last DAC check at") and "failed" in say and "leaves out a test signal" in say
    again = recalculated(dac, rid, SILENT, [left])                  # a copy of the copy
    said, _ = why(dac)
    assert said and f"run {first}" in said and again in said
    with pytest.raises(Exception) as e:
        dac.run("thd")
    assert e.value.code == "dac_not_checked" and f"run {first}" in str(e.value)
    checked(dac)                                                    # a check made since, and good
    assert why(dac)[0] is None


def test_the_original_counts_from_the_trash_and_one_that_cannot_be_read_clears_nothing(dac):
    first = checked(dac, paths=FAILED)
    rid = recalculated(dac, first, SILENT, [LEFT])
    dac.session.delete_run(first)
    dac._dac_last_cache = None
    assert f"run {first}" in why(dac)[0]
    dac.session.empty_trash()
    dac._dac_last_cache = None
    said, say = why(dac)
    assert said and f"run {rid}" in said and "can't be read" in said and say.startswith("Not run: ")


def test_a_failed_check_made_between_is_not_cleared_by_a_copy_of_an_older_good_one(dac):
    good = checked(dac)
    bad = checked(dac, paths=FAILED)
    recalculated(dac, good, SILENT, [LEFT])
    assert f"run {bad}" in why(dac)[0]


def test_a_check_that_could_not_be_made_is_not_cleared_by_such_a_copy(dac):
    good = checked(dac)
    with dac.lock:
        dac._dac_check_failed = {dac._dac_key(dac.settings): (dac.session.run_record(good)["created"], "the DAC was off")}
    rid = recalculated(dac, good, SILENT, [LEFT])
    dac.session.update_run(rid, created="2999-01-01T00:00:00")      # (the copy is the newer by its own date)
    dac._dac_last_cache = None
    assert "could not be made (the DAC was off)" in why(dac)[0]


def test_what_the_copy_failed_counts_and_a_whole_copy_counts_as_any_check(dac):
    first = checked(dac, paths=GOOD)
    rid = recalculated(dac, first, FAILED, [LEFT])
    assert f"run {rid}" in why(dac)[0]                              # its own failure, left out or not
    recalculated(dac, rid, GOOD)
    assert why(dac)[0] is None                                      # every part read: as any check
    bad = checked(dac, paths=FAILED)
    recalculated(dac, bad, GOOD, [READ])                            # (its part was read, against another stream: as before)
    assert why(dac)[0] is None


def test_a_copy_of_a_good_check_with_a_part_left_out_still_lets_a_measurement_through(dac):
    recalculated(dac, checked(dac), SILENT, [LEFT])
    assert why(dac)[0] is None


def test_a_check_made_here_with_a_part_left_out_counts_as_before(dac):
    """Not a recalculation: nothing was cleared by reading it again."""
    checked(dac, paths=FAILED)
    rid = checked(dac, paths=SILENT)
    rec = dac.session.run_record(rid)
    dac.session.update_run(rid, results=dict(rec["results"], checks=[LEFT]))
    dac._dac_last_cache = None
    assert why(dac)[0] is None


def test_the_page_of_such_a_copy_does_not_say_that_measurements_can_go_ahead(dac):
    rid = recalculated(dac, checked(dac), SILENT, [LEFT])
    rec = dac.session.run_record(rid)
    said = json.dumps(PR.present("dac", rec), ensure_ascii=False)
    i = said.find("go ahead")
    assert i < 0, said[max(0, i - 300):i + 300]
    assert "left out of this check" in said
