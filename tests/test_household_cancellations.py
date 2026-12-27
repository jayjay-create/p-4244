from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any

import pytest
from conftest import FixedClock, items, only, ref
from test_household_repeats import filter_job

from haushalt.household import Household
from haushalt.plan import Cancellation, Invalid, Span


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


def test_dropping_the_renewal_after_a_tick_saves_and_ends_the_entry(home: Household) -> None:
    item = only(home.add(contract("2027-12-31")))
    entry_id = item["ref"]["entry"]
    home.tick(ref(item))
    changed = contract("2027-12-31", renewal=None, title="Gas")

    after = home.change(entry_id, changed)

    assert items(after) == []
    assert home.entry(entry_id) == changed


def test_a_past_contract_without_renewal_that_was_never_ticked_is_still_refused(
    home: Household,
) -> None:
    entry_id = only(home.add(contract("2027-12-31")))["ref"]["entry"]

    with pytest.raises(Invalid):
        home.change(entry_id, contract("2026-12-31", renewal=None))


@pytest.mark.parametrize(
    ("old", "corrected", "next_deadline"),
    [
        ("2027-12-31", "2028-01-01", "2028-10-01"),
        ("2027-12-31", "2028-03-31", "2028-12-31"),
        # The corrected term of 2028 is the 29.02.: two days on, though the end moved by one.
        ("2027-02-27", "2027-02-28", "2028-11-30"),
    ],
)
def test_a_corrected_contract_end_keeps_the_ticked_term(
    home: Household, old: str, corrected: str, next_deadline: str
) -> None:
    item = only(home.add(contract(old)))
    home.tick(ref(item))

    after = home.change(item["ref"]["entry"], contract(corrected))

    assert dues(after) == [(next_deadline, None)]


def test_a_clearly_new_contract_end_opens(home: Household) -> None:
    item = only(home.add(contract("2027-12-31")))
    home.tick(ref(item))

    after = home.change(item["ref"]["entry"], contract("2028-12-31"))

    assert dues(after) == [("2028-09-30", None)]


def test_the_wall_says_which_tick_ends_an_entry(home: Household) -> None:
    home.add(contract("2027-12-31", renewal=None, title="einmalig"))
    home.add(contract("2027-12-31", title="verlängert"))
    wall = home.add(filter_job("2027-03-01"))

    assert {item["title"]: item["ends"] for item in items(wall)} == {
        "einmalig": True,
        "verlängert": False,
        "Filter wechseln": False,
    }


def test_correcting_a_new_end_does_not_tick_it(home: Household) -> None:
    item = only(home.add(contract("2027-12-31")))
    home.tick(ref(item))
    entry_id = item["ref"]["entry"]
    home.change(entry_id, contract("2029-12-31"))  # a new term: the ticked one is history

    after = home.change(entry_id, contract("2030-01-01"))

    assert dues(after) == [("2029-10-01", None)]


@pytest.mark.parametrize("months", [24, 7])
def test_changing_the_renewal_and_back_keeps_the_ticked_terms(home: Household, months: int) -> None:
    item = only(home.add(contract("2020-12-31")))
    entry_id = item["ref"]["entry"]
    after = home.tick(ref(item))
    held = dues(after)

    home.change(entry_id, replace(contract("2020-12-31"), renewal=Span(months, "months")))
    after = home.change(entry_id, contract("2020-12-31"))

    assert dues(after) == held
