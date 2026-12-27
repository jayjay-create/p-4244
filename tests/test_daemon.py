"""The background process: page and reminder loop together, seen over HTTP and at the bridge."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from conftest import FixedClock, household, reminders
from test_web import MAINTENANCE, Client

from haushalt.bridge import FakeBridge, Request
from haushalt.daemon import Background
from haushalt.ownlist import OwnList


class Recording(FakeBridge):
    def __init__(self, clock: FixedClock) -> None:
        super().__init__(lambda: clock.now().date())
        self.asked: list[str] = []

    def call(self, request: Request) -> dict[str, Any]:
        self.asked.append(request["op"])
        return super().call(request)


def until(true: Callable[[], object]) -> None:
    for _ in range(500):
        if true():
            return
        time.sleep(0.01)
    raise AssertionError("it did not happen")


@pytest.fixture
def phone(clock: FixedClock) -> Recording:
    return Recording(clock)


@pytest.fixture
def background(clock: FixedClock, phone: Recording, tmp_path: Path) -> Iterator[Background]:
    home = household(tmp_path, phone, clock)
    result = Background(home, OwnList(phone), 0, slice_seconds=0.01)
    result.start()
    yield result
    result.stop()


def test_access_is_requested_before_the_first_run(background: Background, phone: Recording) -> None:
    until(lambda: "fetch" in phone.asked)

    assert phone.asked[:2] == ["request_access", "ensure_list"]


def test_a_write_on_the_page_reaches_reminders_at_once(
    background: Background, phone: Recording
) -> None:
    until(lambda: "save" in phone.asked)  # the monthly reminder of the first run

    status, _ = Client(background.port).request("POST", "/api/entries", MAINTENANCE)

    assert status == 200
    until(lambda: reminders(phone))


def test_it_runs_again_after_five_minutes_of_the_clock(
    background: Background, phone: Recording, clock: FixedClock
) -> None:
    Client(background.port).request("POST", "/api/entries", MAINTENANCE)
    until(lambda: reminders(phone))
    time.sleep(0.1)
    phone.delete_by_hand(reminders(phone)[0]["id"])

    clock.set("2027-01-05", "08:04")
    time.sleep(0.2)
    assert reminders(phone) == []

    clock.set("2027-01-05", "08:05")
    until(lambda: reminders(phone))
