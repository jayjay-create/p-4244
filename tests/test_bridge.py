"""The strongest rule: no reminder but the tool's own is ever changed or removed."""

from __future__ import annotations

import ast
import copy
import random
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from conftest import FixedClock, household, items, only, ref, reminders
from test_household_cancellations import contract
from test_household_repeats import filter_job

import haushalt
from haushalt.bridge import FakeBridge, Request
from haushalt.household import Household
from haushalt.plan import Draft

SHAPED = "haushalt-tool://r/r_not-in-the-ledger"


class Crash(Exception):
    pass


class CrashingBridge:
    """Fails at the n-th write from now, as a process that dies there."""

    def __init__(self, inner: FakeBridge) -> None:
        self.inner = inner
        self.writes_left: int | None = None

    def call(self, request: Request) -> dict[str, Any]:
        if request["op"] in ("save", "remove") and self.writes_left is not None:
            if self.writes_left == 0:
                raise Crash
            self.writes_left -= 1
        return self.inner.call(request)


def seed_foreign(bridge: FakeBridge, own_list: str | None = None) -> dict[str, dict[str, Any]]:
    before = set(bridge.all_items())
    other = bridge.add_list("Einkauf")
    bridge.add_item(other, "Milch")
    bridge.add_item(other, "Filter wechseln – fällig am 10.01.2027", url=SHAPED)
    namesake = bridge.add_list("Haushalt")
    bridge.add_item(namesake, "Haushalt läuft. Nichts offen.", notes=SHAPED)
    if own_list is not None:
        bridge.add_item(own_list, "von Hand", notes="nur eine Notiz")
        bridge.add_item(own_list, "fremde Marke", url=SHAPED, notes=SHAPED)
    return {k: copy.deepcopy(v) for k, v in bridge.all_items().items() if k not in before}


def unchanged(bridge: FakeBridge, foreign: dict[str, dict[str, Any]]) -> None:
    now = bridge.all_items()
    assert {key: now.get(key) for key in foreign} == foreign


def own_list(bridge: FakeBridge) -> str:
    return str(next(r["list"] for r in reminders(bridge)))


@pytest.mark.parametrize("seed", range(40))
def test_foreign_reminders_stay_unchanged_under_random_sequences(
    clock: FixedClock, tmp_path: Path, seed: int
) -> None:
    rng = random.Random(seed)
    bridge = FakeBridge(today=lambda: clock.now().date())
    crashing = CrashingBridge(bridge)
    home = household(tmp_path, crashing, clock)
    home.add(filter_job("2027-01-10"))
    home.run()
    foreign = seed_foreign(bridge, own_list(bridge))
    made = 0

    for _ in range(60):
        open_items = items(home.wall())
        step = rng.choice(["add", "change", "tick", "phone", "delete", "crash", "access", "days"])
        if step == "add":
            drafts: list[Draft] = [filter_job("2027-01-10"), contract("2027-02-28", notice=1)]
            home.add(rng.choice(drafts))
        elif step == "change" and open_items:
            item = rng.choice(open_items)
            draft = home.entry(item["ref"]["entry"])
            home.change(item["ref"]["entry"], replace(draft, title=f"T{rng.random()}"))
        elif step == "tick" and open_items:
            home.tick(ref(rng.choice(open_items)))
        elif step == "phone" and (mine := [r for r in reminders(bridge) if r["id"] not in foreign]):
            bridge.tick_by_hand(rng.choice(mine)["id"], clock.now().date().isoformat())
        elif step == "delete" and open_items:
            home.delete(rng.choice(open_items)["ref"]["entry"])
        elif step == "crash":
            crashing.writes_left = rng.randrange(3)
        elif step == "access":
            bridge.access = not bridge.access
        elif step == "days":
            clock.set((clock.now().date() + timedelta(days=rng.randrange(1, 90))).isoformat())
        made += len(reminders(bridge))
        home.run()
        crashing.writes_left = None
        unchanged(bridge, foreign)

    assert made > 0, "the sequence never had a reminder of the tool's own to work on"


def test_deleting_an_entry_removes_all_of_its_reminders_and_no_other(
    home: Household, clock: FixedClock, bridge: FakeBridge
) -> None:
    doomed = only(home.add(filter_job("2027-01-10")))
    home.add(replace(filter_job("2027-01-11"), title="bleibt"))
    home.run()
    home.tick(ref(doomed))
    home.run()
    clock.set("2027-07-01")
    home.run()
    mine = reminders(bridge) + reminders(bridge, done=True)
    assert len([r for r in mine if r["title"].startswith("Filter")]) == 2
    foreign = seed_foreign(bridge, own_list(bridge))
    (kept,) = [r["id"] for r in reminders(bridge) if r["title"].startswith("bleibt")]

    home.delete(doomed["ref"]["entry"])
    home.run()

    left = [r for r in reminders(bridge) + reminders(bridge, done=True) if r["id"] not in foreign]
    # The very same reminder: one that was removed and made again would have another id.
    assert [(r["id"], r["title"]) for r in left] == [(kept, "bleibt – fällig am 11.01.2027")]
    unchanged(bridge, foreign)


@pytest.mark.parametrize("writes", [0, 1, 2])
def test_a_crash_between_ledger_and_apply_creates_no_duplicate(
    clock: FixedClock, tmp_path: Path, writes: int
) -> None:
    bridge = FakeBridge(today=lambda: clock.now().date())
    crashing = CrashingBridge(bridge)
    home = household(tmp_path, crashing, clock)
    home.add(filter_job("2027-01-10"))
    home.add(filter_job("2027-01-11"))
    crashing.writes_left = writes

    home.run()
    crashing.writes_left = None
    home.run()
    home.run()

    assert len(reminders(bridge)) == 2
    assert len(bridge.all_items()) == 3  # the two and the monthly one


def test_of_two_items_with_one_marker_neither_is_touched(
    home: Household, clock: FixedClock, bridge: FakeBridge
) -> None:
    item = only(home.add(filter_job("2027-01-10")))
    home.run()
    (mine,) = reminders(bridge)
    bridge.add_item(mine["list"], "Kopie", url=mine["url"], notes=mine["notes"])
    both = {k: v for k, v in bridge.all_items().items() if v["url"] == mine["url"]}

    clock.set("2027-01-09")
    home.run()
    assert [p["code"] for p in home.wall()["problems"]] == ["duplicate_marker"]
    home.delete(item["ref"]["entry"])
    home.run()

    unchanged(bridge, both)


def test_a_lost_list_is_replaced_by_a_new_one_and_never_adopted(
    home: Household, bridge: FakeBridge
) -> None:
    home.add(filter_job("2027-01-10"))
    home.run()
    (mine,) = reminders(bridge)
    del bridge.lists[mine["list"]]
    namesake = bridge.add_list("Haushalt")
    bridge.add_item(namesake, "verschoben", url=mine["url"], notes=mine["notes"])
    foreign = copy.deepcopy(bridge.all_items())

    home.run()
    home.run()

    unchanged(bridge, foreign)
    again = [r for r in reminders(bridge) if r["list"] != namesake]
    assert [r["title"] for r in again] == ["Filter wechseln – fällig am 10.01.2027"]


def test_a_reminder_deleted_without_a_tick_comes_back(home: Household, bridge: FakeBridge) -> None:
    home.add(filter_job("2027-01-10"))
    home.run()
    bridge.delete_by_hand(reminders(bridge)[0]["id"])

    home.run()

    assert only(home.wall())["due"] == "2027-01-10"
    assert [r["title"] for r in reminders(bridge)] == ["Filter wechseln – fällig am 10.01.2027"]


def test_a_reminder_moved_to_another_list_is_left_there(
    home: Household, clock: FixedClock, bridge: FakeBridge
) -> None:
    home.add(filter_job("2027-01-10"))
    home.run()
    (mine,) = reminders(bridge)
    other = bridge.add_list("Einkauf")
    bridge.lists[other]["items"][mine["id"]] = bridge.lists[mine["list"]]["items"].pop(mine["id"])
    moved = {mine["id"]: copy.deepcopy(bridge.all_items()[mine["id"]])}

    clock.set("2027-01-12")
    home.run()

    unchanged(bridge, moved)


STARTS_PROCESSES = {"subprocess", "multiprocessing", "pty", "ctypes"}


def test_only_bridge_eventkit_starts_the_helper() -> None:
    package = Path(haushalt.__file__).parent
    starting = set()
    for path in package.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [(node.module or "").split(".")[0]]
            elif (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "os"
                and node.attr.startswith(("exec", "spawn", "posix_", "sys", "popen", "fork"))
            ):
                names = ["subprocess"]
            if STARTS_PROCESSES.intersection(names):
                starting.add(path.name)

    assert starting == {"bridge_eventkit.py"}


class NoFetch:
    """Creates the list and then fails to read it."""

    def __init__(self, inner: FakeBridge) -> None:
        self.inner = inner

    def call(self, request: Request) -> dict[str, Any]:
        if request["op"] == "fetch":
            return {"ok": False, "error": "failed"}
        return self.inner.call(request)


def test_a_list_that_cannot_be_read_is_not_created_again(clock: FixedClock, tmp_path: Path) -> None:
    bridge = FakeBridge(today=lambda: clock.now().date())
    home = household(tmp_path, NoFetch(bridge), clock)

    home.run()
    home.run()

    assert [found["title"] for found in bridge.lists.values()] == ["Haushalt"]
