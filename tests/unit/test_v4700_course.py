"""4.70.0: one build step by step: money, time and what came out."""

from claudia import builds


def _st(*ends, **k):
    return {"created": "2026-12-20T10:00:00", "history": [{"stage": s, "ended": f"2026-12-20T{t}:00"} for s, t in ends], **k}


def test_the_steps_stand_in_the_order_of_the_work():
    st = _st(("contract", "10:04"), ("build", "10:19"), ("review", "10:24"), ("remediate", "10:31"), ("verify", "10:33"), ("remediate", "10:40"), ("verify", "10:41"), ("final_review", "10:41"), ("release", "10:41"))
    got = builds.course(st, {"remediate": .3, "build": .8, "contract": .3, "review": .25, "verify": .1, "final_review": 0.0})
    assert got == [("Writing the plan and its tests", .3, "$0.30, 4 min"), ("Writing the code", .8, "$0.80, 15 min"), ("Looking for mistakes", .25, "$0.25, 5 min"),
                   ("Fixing what was found", .3, "$0.30, 14 min, 2 times"), ("Testing", .1, "$0.10, 3 min, 2 times"), ("The last look", 0.0, "$0.00, under 1 min"), ("Packing it up", 0.0, "no AI, under 1 min")]


def test_a_build_that_stood_still_says_no_time_and_a_running_step_is_there():
    st = _st(("contract", "10:04"), ("build", "19:30"))
    assert builds.course(st, {"contract": .2, "build": .5, "review": .1, "something new": .01}) == [
        ("Writing the plan and its tests", .2, "$0.20, 4 min"), ("Writing the code", .5, "$0.50"), ("Looking for mistakes", .1, "$0.10"), ("Other", .01, "$0.01")]


def test_damaged_records_are_no_trouble():
    assert builds.course({}, {}) == [] and builds.course({"history": "x", "created": 5}, {"build": float("nan")}) == [("Writing the code", 0.0, "$0.00")]
    assert builds.course({"history": [7, {"stage": None, "ended": "2026-12-20T10:00:00"}, {"ended": "no"}]}, {}) == [("Other", 0.0, "no AI")]
    assert builds._exact(-3) == "" and builds._exact(61) == "1 h 1 min" and builds._exact(120) == "2 h" and builds._exact(181) == ""


def test_what_came_out():
    say = lambda **m: builds.outcome({"metrics": m})  # noqa: E731
    assert say() == "" and builds.outcome({"mock": True, "metrics": {"review_findings": {"major": 1}}}) == ""
    assert say(review_findings={"blocker": 1, "major": 1, "minor": 3}, first_pass_ok=False, final_review_rounds=2) == \
        "The second model found 2 serious and 3 small problems. The tests did not pass at the first try. The last look sent it back 2 times."
    assert say(review_findings={}, first_pass_ok=True) == "The second model found nothing wrong. The tests passed at the first try."
    assert say(review_findings={"minor": 1}, final_review_rounds=1) == "The second model found 1 small problem. The last look sent it back once."
