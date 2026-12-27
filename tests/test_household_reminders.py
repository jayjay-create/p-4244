from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

import pytest
from conftest import FixedClock, items, only, ref, reminders
from test_household_cancellations import contract, dues
from test_household_repeats import filter_job

from haushalt.bridge import FakeBridge
from haushalt.household import Household


def ping_days(
    home: Household, clock: FixedClock, bridge: FakeBridge, first: str, last: str
) -> list[str]:
    """Run once a day and note the days on which the reminder's alarm is that very day."""
    day, pings = date.fromisoformat(first), []
    while day <= date.fromisoformat(last):
        clock.set(day.isoformat(), "00:05")
        home.run()
        if any(item["due"] == f"{day}T09:00" for item in reminders(bridge)):
            pings.append(f"{day:%m-%d}")
        day += timedelta(days=1)
    return pings


def test_first_at_the_lead_time_then_weekly_then_daily(
    home: Household, clock: FixedClock, bridge: FakeBridge
) -> None:
    home.add(replace(filter_job("2027-03-31"), lead_days=28))

    pings = ping_days(home, clock, bridge, "2027-02-10", "2027-04-02")

    daily = [f"03-{day}" for day in range(24, 32)] + ["04-01", "04-02"]
    assert pings == ["03-03", "03-10", "03-17", *daily]


def test_a_lead_time_under_a_week_starts_daily(
    home: Household, clock: FixedClock, bridge: FakeBridge
) -> None:
    home.add(replace(filter_job("2027-03-31"), lead_days=3))

    pings = ping_days(home, clock, bridge, "2027-03-01", "2027-03-31")

    assert pings == ["03-28", "03-29", "03-30", "03-31"]


@pytest.mark.parametrize(
    ("draft", "lead"),
    [(filter_job("2027-06-30"), 7), (contract("2027-12-31"), 42)],
)
def test_a_reminder_is_created_14_days_before_its_first_ping(
    home: Household, clock: FixedClock, bridge: FakeBridge, draft: object, lead: int
) -> None:
    due = only(home.add(draft))["due"]  # type: ignore[arg-type]
    first = date.fromisoformat(due) - timedelta(days=lead)
    clock.set((first - timedelta(days=15)).isoformat())
    home.run()
    assert reminders(bridge) == []

    clock.set((first - timedelta(days=14)).isoformat())
    home.run()

    assert [item["due"] for item in reminders(bridge)] == [f"{first}T09:00"]


@pytest.mark.parametrize(
    ("time", "alarm"), [("08:59", "09:00"), ("09:00", "09:02"), ("15:30", "15:32")]
)
def test_the_alarm_is_two_minutes_ahead_when_nine_has_passed(
    home: Household, clock: FixedClock, bridge: FakeBridge, time: str, alarm: str
) -> None:
    home.add(filter_job("2027-01-05"))
    clock.set("2027-01-05", time)

    home.run()

    assert [item["due"] for item in reminders(bridge)] == [f"2027-01-05T{alarm}"]


def test_the_reminder_holds_the_date_and_the_note(home: Household, bridge: FakeBridge) -> None:
    home.add(replace(filter_job("2027-01-10"), note="Typ G4"))

    home.run()

    (item,) = reminders(bridge)
    assert item["title"] == "Filter wechseln – fällig am 10.01.2027"
    assert item["notes"] == f"Typ G4\n{item['url']}"


def test_a_missed_deadline_says_so_in_its_reminder(
    home: Household, clock: FixedClock, bridge: FakeBridge
) -> None:
    home.add(contract("2027-12-31"))
    clock.set("2027-09-01")
    home.run()
    assert [item["title"] for item in reminders(bridge)] == ["Strom: kündigen bis 30.09.2027"]

    clock.set("2027-10-01")
    home.run()

    assert "Frist verpasst: Strom (30.09.2027)" in [item["title"] for item in reminders(bridge)]


def test_a_change_reaches_the_reminder(home: Household, bridge: FakeBridge) -> None:
    item = only(home.add(filter_job("2027-01-10")))
    home.run()

    home.change(item["ref"]["entry"], replace(filter_job("2027-01-12"), title="Neu"))
    home.run()

    assert [r["title"] for r in reminders(bridge)] == ["Neu – fällig am 12.01.2027"]


def test_a_tick_on_the_page_completes_the_reminder(home: Household, bridge: FakeBridge) -> None:
    item = only(home.add(filter_job("2027-01-10")))
    home.run()

    home.tick(ref(item))
    home.run()

    assert [r["title"] for r in reminders(bridge, done=True)] == [
        "Filter wechseln – fällig am 10.01.2027"
    ]
    assert reminders(bridge) == []


def test_a_tick_on_the_phone_is_taken_over_after_downtime_from_its_day(
    home: Household, clock: FixedClock, bridge: FakeBridge
) -> None:
    home.add(filter_job("2027-01-10"))
    home.run()
    bridge.tick_by_hand(reminders(bridge)[0]["id"], "2027-01-12")

    clock.set("2027-03-01")
    home.run()

    assert only(home.wall())["due"] == "2027-07-12"


def test_ticking_on_phone_and_page_counts_once(
    home: Household, clock: FixedClock, bridge: FakeBridge
) -> None:
    item = only(home.add(filter_job("2027-01-10")))
    home.run()
    bridge.tick_by_hand(reminders(bridge)[0]["id"], "2027-01-05")

    home.run()
    # A day later: a second count would show in the date.
    clock.set("2027-01-06")
    home.tick(ref(item))
    clock.set("2027-02-01")
    home.run()
    home.run()

    assert only(home.wall())["due"] == "2027-07-05"


def test_a_cancellation_ticked_on_the_phone_leaves_the_missed_one(
    home: Household, clock: FixedClock, bridge: FakeBridge
) -> None:
    home.add(contract("2027-12-31"))
    clock.set("2028-09-01")
    home.run()
    held = next(r for r in reminders(bridge) if r["title"].endswith("30.09.2028"))
    bridge.tick_by_hand(held["id"], "2028-09-01")

    home.run()

    assert dues(home.wall()) == [("2027-09-30", "Frist verpasst"), ("2029-09-30", None)]


def test_cancelled_completes_the_reminders(home: Household, bridge: FakeBridge) -> None:
    item = only(home.add(contract("2027-02-28", notice=1)))
    home.run()
    assert len(reminders(bridge)) == 1

    home.cancel(item["ref"]["entry"])
    home.run()

    assert reminders(bridge) == []
    assert len(reminders(bridge, done=True)) == 1


def monthly(bridge: FakeBridge) -> list[dict[str, object]]:
    return [i for i in bridge.all_items().values() if i["title"].startswith("Haushalt läuft")]


def test_one_reminder_a_month_names_the_next_three_dates(
    home: Household, clock: FixedClock, bridge: FakeBridge
) -> None:
    for due, title in [
        ("2027-05-01", "D"),
        ("2027-02-01", "A"),
        ("2027-04-01", "C"),
        ("2027-03-01", "B"),
    ]:
        home.add(replace(filter_job(due), title=title))

    home.run()
    home.run()

    (first,) = monthly(bridge)
    assert first["title"] == (
        "Haushalt läuft. Als Nächstes: A (01.02.2027), B (01.03.2027), C (01.04.2027)"
    )
    assert first["due"] == "2027-01-05T09:00"

    clock.set("2027-02-01", "12:00")
    home.run()
    home.run()

    old, new = monthly(bridge)
    assert (old["completed"], new["completed"]) == ("2027-02-01", None)
    assert new["due"] == "2027-02-01T12:02"


def test_the_monthly_reminder_says_when_nothing_is_open(
    home: Household, bridge: FakeBridge
) -> None:
    home.run()

    assert [i["title"] for i in monthly(bridge)] == ["Haushalt läuft. Nichts offen."]


def test_without_access_the_page_still_works_and_it_is_delivered_later(
    home: Household, bridge: FakeBridge
) -> None:
    bridge.access = False
    item = only(home.add(filter_job("2027-01-10")))
    home.run()
    assert [p["code"] for p in home.wall()["problems"]] == ["reminders_denied"]
    home.tick(ref(item))
    assert items(home.wall())[0]["due"] == "2027-07-05"

    bridge.access = True
    home.change(item["ref"]["entry"], filter_job("2027-01-20"))
    home.run()

    assert home.wall()["problems"] == []
    assert [r["due"] for r in reminders(bridge)] == ["2027-01-13T09:00"]


@pytest.mark.parametrize("act", ["tick", "delete"])
def test_what_was_done_without_access_reaches_reminders_later(
    home: Household, bridge: FakeBridge, act: str
) -> None:
    item = only(home.add(filter_job("2027-01-10")))
    home.run()
    assert len(reminders(bridge)) == 1
    bridge.access = False
    if act == "tick":
        home.tick(ref(item))
    else:
        home.delete(item["ref"]["entry"])
    home.run()

    bridge.access = True
    home.run()

    assert reminders(bridge) == []
