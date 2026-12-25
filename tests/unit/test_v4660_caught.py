"""4.66.0: what the second model found in each build, and whether it is worth its price."""

import json

import pytest

from claudia import builds


def run(folder, rid, metrics, **more):
    d = folder / rid
    d.mkdir(parents=True)
    (d / "state.json").write_text(json.dumps({"run_id": rid, "spec": {"name": "Key", "version": "1.0"}, "status": "done", "metrics": metrics, **more}), encoding="utf-8")


def found(blocker=0, major=0, minor=0, suggestion=0, first=True, back=0):
    return {"review_findings": {"blocker": blocker, "major": major, "minor": minor, "suggestion": suggestion}, "first_pass_ok": first, "final_review_rounds": back}


def test_what_was_found_oldest_first(tmp_path):
    run(tmp_path, "20261201-a", found(1, 1, 2, 5, first=False, back=1))
    run(tmp_path, "20261202-b", found())
    run(tmp_path, "20261203-practice", found(1), mock=True)
    run(tmp_path, "20261204-not-yet", {})
    got = builds.caught(builds.runs(tmp_path))
    assert [r["run_id"] for r in got] == ["20261201-a", "20261202-b"]
    assert got[0]["checked"] == {"serious": 2, "small": 2, "first": False, "back": 1} and got[1]["checked"]["serious"] == 0
    assert builds.caught_words(got, [("Looking for mistakes", 0.94)]) == (
        "In the last 2 builds the model that looks for mistakes found 4 problems before you could, 2 of them serious. That step cost $0.94. "
        "1 of 2 passed their tests at the first try. The last look sent 1 back for repair.")


@pytest.mark.parametrize("n, words", [(5, False), (6, True)])
def test_a_cheaper_model_is_mentioned_only_after_enough_builds_without_a_serious_find(tmp_path, n, words):
    for i in range(n):
        run(tmp_path, f"2026120{i}-x", found(minor=1))
    said = builds.caught_words(builds.caught(builds.runs(tmp_path)))
    assert "none of them serious" in said and ("A cheaper model" in said) is words
    if words:
        run(tmp_path, "20261209-y", found(major=1))
        assert "A cheaper model" not in builds.caught_words(builds.caught(builds.runs(tmp_path)))


@pytest.mark.parametrize("metrics", [None, [], "x", {"review_findings": 3}, {"review_findings": None}, {"review_findings": {"major": "many", "minor": -4, "blocker": True}},
                                     {"review_findings": {"minor": 10**12}, "first_pass_ok": "yes", "final_review_rounds": 1.5}])
def test_damaged_records_say_little_and_break_nothing(tmp_path, metrics):
    run(tmp_path, "20261201-a", metrics)
    got = builds.caught(builds.runs(tmp_path))
    assert builds.caught_words(got) is not None and all(0 <= r["checked"][k] <= 999 for r in got for k in ("serious", "small", "back"))


def test_one_build_and_none():
    one = [{"checked": {"serious": 1, "small": 0, "first": None, "back": 0}}]
    assert builds.caught_words(one) == "In the last build the model that looks for mistakes found 1 problem before you could, a serious one."
    assert builds.caught_words([]) == "" and "found nothing" in builds.caught_words([{"checked": {"serious": 0, "small": 0, "first": None, "back": 0}}])
