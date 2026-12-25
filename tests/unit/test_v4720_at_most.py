"""4.72.0: what all money limits allow together in one month."""

import math
from datetime import datetime, timedelta, timezone

import pytest

from claudia.limits import IN_A_MONTH, month_at_most, never_fits


def total(*a, **k):
    return sum(v for _, v in month_at_most(*a, **k))


def test_the_sum():
    assert total(8, 15, 10, 10) == 95 and total(8, 15, 10, 10, free=True) == 85
    assert total(20, 15, 10, 10) == 20 and total(0, 15, 10, 10) == 20 and total(15, 15, 0, 0) == 75
    assert total(None, "x", math.nan, True) == 0 and total(8, 15, -5, math.inf) == 75


@pytest.mark.parametrize("job, week, never", [(8, 15, False), (15, 15, False), (15.01, 15, True), (0, 15, True), (0, 0, True), (None, 15, True), ("x", 15, True), (math.nan, 15, True)])
def test_two_limits_that_do_not_fit_together(job, week, never):
    assert never_fits(job, week) is never


def test_five_is_really_the_most():
    """Whoever spends the week's limit the moment it is free again, from the first minute of a month, does so five times at most."""
    for month in range(1, 13):
        at = datetime(2026, month, 1, tzinfo=timezone.utc)
        end, n = datetime(2026 + month // 12, month % 12 + 1, 1, tzinfo=timezone.utc), 0
        while at < end:
            n, at = n + 1, at + timedelta(days=7, seconds=1)
        assert n <= IN_A_MONTH
