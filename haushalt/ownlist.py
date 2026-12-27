"""The tool's own list in Reminders: the only holder of the bridge."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import date
from typing import Any

from haushalt.bridge import Answer, Bridge, Request, carries
from haushalt.plan import LIST_TITLE, Complete, Create, Delete, Op, Seen, Update

MARKER = "haushalt-tool://r/"

log = logging.getLogger(__name__)


class RemindersError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _without_marker(notes: str, marker: str) -> str:
    lines = notes.rstrip().split("\n")
    if lines[-1].strip() == marker:
        lines.pop()
    return "\n".join(lines)


def _day(value: str | None) -> date | None:
    return None if value is None else date.fromisoformat(value[:10])


class OwnList:
    """A reminder is the tool's own only if it is in the tool's list, carries its marker and the
    marker's id is in the ledger. No operation can name an Apple item, a list or all of them."""

    def __init__(self, bridge: Bridge) -> None:
        self._bridge = bridge
        self._list: str | None = None
        self._items: dict[str, str] = {}  # rid to Apple item, from the last fetch

    def _call(self, request: Request) -> Answer:
        answer = self._bridge.call(request)
        if not answer["ok"]:
            raise RemindersError(answer["error"])
        return answer

    def request_access(self) -> None:
        """Ask macOS for access to Reminders; it prompts only while that is undecided."""
        self._call({"op": "request_access"})

    def ensure(self, list_id: str | None) -> str:
        """The list with this id, or a new one. A list is never adopted by name or content."""
        answer = self._call({"op": "ensure_list", "list": list_id, "title": LIST_TITLE})
        return str(answer["list"])

    def fetch(self, list_id: str, known: Iterable[str]) -> dict[str, Seen]:
        items = self._call({"op": "fetch", "list": list_id})["items"]
        self._list, self._items = list_id, {}
        seen: dict[str, Seen] = {}
        for rid in known:
            marker = MARKER + rid
            found: list[dict[str, Any]] = [item for item in items if carries(item, marker)]
            if not found:
                continue
            completed = [_day(item["completed"]) for item in found if item["completed"]]
            seen[rid] = Seen(
                found[0]["title"],
                _without_marker(found[0]["notes"], marker),
                _day(found[0]["due"]),
                completed[0] if completed else None,
                duplicate=len(found) > 1,
            )
            if len(found) == 1:
                self._items[rid] = found[0]["item"]
        return seen

    def apply(self, ops: Iterable[Op]) -> bool:
        """Carry out ``ops``; False where one of them failed."""
        done = True
        for op in ops:
            try:
                self._apply(op)
            except RemindersError as error:
                log.warning("reminder %s: %s", op.rid, error.code)
                done = False
        return done

    def _apply(self, op: Op) -> None:
        marker = MARKER + op.rid
        item = self._items.get(op.rid)
        if item is None and not isinstance(op, Create):
            return
        request: Request = {"list": self._list, "item": item, "marker": marker}
        match op:
            case Create() | Update():
                text = op.content
                notes = f"{text.note}\n{marker}" if text.note else marker
                due = text.at.isoformat(timespec="minutes")
                request |= {"op": "save", "title": text.title, "notes": notes, "due": due}
            case Complete():
                request |= {"op": "save", "completed": True}
            case Delete():
                request |= {"op": "remove"}
        self._call(request)
