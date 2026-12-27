from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from conftest import FixedClock, items, only, ref

from haushalt.household import Household
from haushalt.plan import Cancellation, Span


def contract(
    end: str, notice: int = 3, renewal: int | None = 12, title: str = "Strom"
) -> Cancellation:
    return Cancellation(
        title,
        "",
        date.fromisoformat(end),
        Span(notice, "months"),
        None if renewal is None else Span(renewal, "months"),
    )


def dues(wall: dict[str, Any]) -> list[tuple[str, str | None]]:
    return [(item["due"], item["label"]) for item in items(wall)]


def test_deadline_is_term_end_minus_notice(home: Household) -> None:
    assert dues(home.add(contract("2027-12-31"))) == [("2027-09-30", None)]


def test_deadline_is_clamped_at_month_ends(home: Household) -> None:
    assert dues(home.add(contract("2027-05-31"))) == [("2027-02-28", None)]


def test_a_missed_deadline_stays_while_the_next_one_is_open(
    home: Household, clock: FixedClock
) -> None:
    home.add(contract("2027-12-31"))
    clock.set("2027-10-02")

    assert dues(home.wall()) == [("2027-09-30", "Frist verpasst"), ("2028-09-30", None)]


def test_two_missed_deadlines_are_ticked_separately(home: Household, clock: FixedClock) -> None:
    home.add(contract("2027-12-31"))
    clock.set("2028-10-02")
    first, second, _ = items(home.wall())
    assert (first["label"], second["label"]) == ("Frist verpasst", "Frist verpasst")

    after = home.tick(ref(second))

    assert dues(after) == [("2027-09-30", "Frist verpasst"), ("2029-09-30", None)]


def test_a_term_ticked_before_its_deadline_is_not_open_afterwards(
    home: Household, clock: FixedClock
) -> None:
    item = only(home.add(contract("2027-12-31")))

    assert dues(home.tick(ref(item))) == [("2028-09-30", None)]
    clock.set("2027-10-02")
    assert dues(home.wall()) == [("2028-09-30", None)]


def test_cancelled_removes_the_entry_from_the_wall(home: Household, clock: FixedClock) -> None:
    item = only(home.add(contract("2027-12-31")))

    after = home.cancel(item["ref"]["entry"])

    assert items(after) == []
    clock.set("2029-01-01")
    assert items(home.wall()) == []


def test_a_contract_without_renewal_has_one_term(home: Household, clock: FixedClock) -> None:
    item = only(home.add(contract("2027-12-31", renewal=None)))
    clock.set("2029-01-01")
    assert dues(home.wall()) == [("2027-09-30", "Frist verpasst")]

    assert items(home.tick(ref(item))) == []


def test_deadlines_passed_before_the_entry_was_added_are_not_missed(home: Household) -> None:
    assert dues(home.add(contract("2024-12-31"))) == [("2027-09-30", None)]


@pytest.mark.parametrize(
    ("changed", "next_deadline"),
    [
        (contract("2027-12-31", renewal=6), "2028-03-31"),
        (contract("2027-11-30"), "2028-08-31"),
    ],
)
def test_a_changed_contract_does_not_reopen_a_ticked_term(
    home: Household, changed: Cancellation, next_deadline: str
) -> None:
    item = only(home.add(contract("2027-12-31")))
    home.tick(ref(item))

    after = home.change(item["ref"]["entry"], changed)

    assert dues(after) == [(next_deadline, None)]
