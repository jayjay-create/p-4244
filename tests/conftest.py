from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from haushalt.bridge import Bridge, FakeBridge
from haushalt.household import Household
from haushalt.ownlist import OwnList
from haushalt.store import Backup, Store


class FixedClock:
    def __init__(self, day: str = "2027-01-05", time: str = "08:00") -> None:
        self.set(day, time)

    def set(self, day: str, time: str = "08:00") -> None:
        self.current = datetime.fromisoformat(f"{day}T{time}")

    def now(self) -> datetime:
        return self.current


def items(wall: dict[str, Any]) -> list[dict[str, Any]]:
    in_months = [item for month in wall["months"] for item in month["items"]]
    return [*in_months, *wall["beyond"]]


def only(wall: dict[str, Any]) -> dict[str, Any]:
    found = items(wall)
    assert len(found) == 1, found
    return found[0]


def ref(item: dict[str, Any]) -> tuple[str, str]:
    return item["ref"]["entry"], item["ref"]["key"]


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock()


@pytest.fixture
def bridge(clock: FixedClock) -> FakeBridge:
    return FakeBridge(today=lambda: clock.now().date())


def household(folder: Path, bridge: Bridge, clock: FixedClock) -> Household:
    (folder / "icloud").mkdir(exist_ok=True)
    store = Store(folder / "data" / "data.json")
    return Household(
        store, OwnList(bridge), Backup(folder / "icloud", folder / "data" / "copied.sha256"), clock
    )


@pytest.fixture
def home(clock: FixedClock, bridge: FakeBridge, tmp_path: Path) -> Household:
    return household(tmp_path, bridge, clock)


def reminders(bridge: FakeBridge, *, done: bool = False) -> list[dict[str, Any]]:
    """The reminders the tool has made, without the monthly one, open or completed."""
    return [
        {**item, "id": item_id}
        for item_id, item in bridge.all_items().items()
        if (item["url"] or "").startswith("haushalt-tool://")
        and not item["title"].startswith("Haushalt läuft")
        and (item["completed"] is not None) is done
    ]
