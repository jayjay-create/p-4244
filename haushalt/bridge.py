"""The boundary to Apple Reminders: JSON in, JSON out, and stand-ins for it."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any, Protocol

from haushalt.store import write_atomically

Request = dict[str, Any]
Answer = dict[str, Any]


class Bridge(Protocol):
    def call(self, request: Request) -> Answer:
        """One operation: request_access, ensure_list, fetch, save or remove."""
        ...


def carries(item: dict[str, Any], marker: str) -> bool:
    """Whether a reminder carries ``marker``, as its URL or else as the last line of its notes."""
    if item["url"]:
        return bool(item["url"] == marker)
    lines = item["notes"].rstrip().split("\n")
    return bool(lines[-1].strip() == marker)


class FakeBridge:
    """Apple Reminders in memory. It refuses the writes the Swift helper refuses."""

    def __init__(self, today: Callable[[], date] = date.today) -> None:
        self.today = today
        self.access = True
        self.lists: dict[str, dict[str, Any]] = {}
        self.counter = 0

    # What happens in Reminders without the tool, for tests.

    def _next(self, prefix: str) -> str:
        self.counter += 1
        return f"{prefix}{self.counter}"

    def add_list(self, title: str) -> str:
        list_id = self._next("list")
        self.lists[list_id] = {"title": title, "items": {}}
        return list_id

    def add_item(self, list_id: str, title: str, notes: str = "", url: str | None = None) -> str:
        item_id = self._next("item")
        self.lists[list_id]["items"][item_id] = {
            "title": title,
            "notes": notes,
            "url": url,
            "due": None,
            "completed": None,
        }
        return item_id

    def find(self, item_id: str) -> dict[str, Any]:
        for found in self.lists.values():
            if item_id in found["items"]:
                item: dict[str, Any] = found["items"][item_id]
                return item
        raise KeyError(item_id)

    def all_items(self) -> dict[str, dict[str, Any]]:
        return {
            item_id: {**item, "list": list_id}
            for list_id, found in self.lists.items()
            for item_id, item in found["items"].items()
        }

    def tick_by_hand(self, item_id: str, on: str) -> None:
        self.find(item_id)["completed"] = on

    def delete_by_hand(self, item_id: str) -> None:
        for found in self.lists.values():
            found["items"].pop(item_id, None)

    # The bridge itself.

    def call(self, request: Request) -> Answer:
        if not self.access:
            return {"ok": False, "error": "no_access"}
        operation = request["op"]
        if operation == "request_access":
            return {"ok": True}
        if operation == "ensure_list":
            list_id = request["list"]
            if list_id not in self.lists:
                list_id = self.add_list(request["title"])
            return {"ok": True, "list": list_id}
        if request["list"] not in self.lists:
            return {"ok": False, "error": "failed"}
        items = self.lists[request["list"]]["items"]
        if operation == "fetch":
            found = [{"item": key, **copy.deepcopy(value)} for key, value in items.items()]
            return {"ok": True, "items": found}
        item_id = request["item"]
        if item_id is not None and (
            item_id not in items or not carries(items[item_id], request["marker"])
        ):
            return {"ok": False, "error": "refused"}
        if operation == "remove":
            del items[item_id]
            return {"ok": True}
        assert operation == "save"
        if item_id is None:
            item_id = self.add_item(request["list"], "")
        item = items[item_id]
        if request.get("completed"):
            item["completed"] = self.today().isoformat()
        else:
            item.update({name: request[name] for name in ("title", "notes", "due")})
            item["url"] = request["marker"]
        return {"ok": True, "item": item_id}


class FileBridge(FakeBridge):
    """The stand-in kept in a file, for the page in a browser."""

    def __init__(self, path: Path, today: Callable[[], date] = date.today) -> None:
        super().__init__(today)
        self.path = path

    def call(self, request: Request) -> Answer:
        if self.path.exists():
            state = json.loads(self.path.read_bytes())
            self.lists, self.counter = state["lists"], state["counter"]
        answer = super().call(request)
        state = {"lists": self.lists, "counter": self.counter}
        write_atomically(self.path, json.dumps(state, indent=2).encode())
        return answer
