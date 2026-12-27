from __future__ import annotations

from datetime import date

from conftest import FixedClock, only, ref

from haushalt.household import Household
from haushalt.plan import Maintenance, Span

MONTHS = "months"


def filter_job(first_due: str, mode: str = "after_completion", months: int = 6) -> Maintenance:
    return Maintenance(
        "Filter wechseln", "", date.fromisoformat(first_due), Span(months, MONTHS), mode
    )


def test_repeat_from_completion_counts_from_the_day_of_the_tick(
    home: Household, clock: FixedClock
) -> None:
    item = only(home.add(filter_job("2027-01-10")))
    assert item["due"] == "2027-01-10"

    clock.set("2027-01-20")
    after = only(home.tick(ref(item)))

    assert after["due"] == "2027-07-20"


def test_fixed_rhythm_does_not_drift_from_a_month_end(home: Household, clock: FixedClock) -> None:
    item = only(home.add(filter_job("2027-01-31", "fixed", 1)))
    seen = []
    for _ in range(3):
        item = only(home.tick(ref(item)))
        seen.append(item["due"])

    assert seen == ["2027-02-28", "2027-03-31", "2027-04-30"]


def test_a_fixed_rhythm_is_counted_from_its_anchor(home: Household) -> None:
    # February is shorter: counting on from 28.02. would stay at the month's end for good.
    item = only(home.add(filter_job("2027-01-30", "fixed", 1)))
    seen = []
    for _ in range(3):
        item = only(home.tick(ref(item)))
        seen.append(item["due"])

    assert seen == ["2027-02-28", "2027-03-30", "2027-04-30"]


def test_ticking_the_same_ref_twice_counts_once(home: Household, clock: FixedClock) -> None:
    item = only(home.add(filter_job("2027-01-10")))
    home.tick(ref(item))
    # A day later: a second count would show in the date.
    clock.set("2027-01-06")

    assert only(home.tick(ref(item)))["due"] == "2027-07-05"


def test_dates_follow_the_injected_clock(home: Household, clock: FixedClock) -> None:
    clock.set("2041-03-03")
    item = only(home.add(filter_job("2041-03-10")))

    assert item["tone"] == "soon"
    assert only(home.tick(ref(item)))["due"] == "2041-09-03"
