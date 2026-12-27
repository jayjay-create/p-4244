"""The one data file, replaced atomically."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from haushalt.plan import (
    LIST_TITLE,
    Cancellation,
    Draft,
    Entry,
    Inspection,
    Maintenance,
    Record,
    Span,
)

SCHEMA = 1


class Unreadable(Exception):
    pass


class Backup:
    """The copy in iCloud Drive. ``root`` is the drive's folder, which is never created."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.path = root / "haushalt" / "data.json"

    def exists(self) -> bool:
        return self.path.exists()

    def copy(self, content: bytes) -> None:
        if not self.root.is_dir():
            raise FileNotFoundError(self.root)
        self.path.parent.mkdir(exist_ok=True)
        if not self.path.exists() or self.path.read_bytes() != content:
            write_atomically(self.path, content)


@dataclass
class Data:
    entries: dict[str, Entry] = field(default_factory=dict)
    list_id: str | None = None  # the tool's own list in Reminders
    reminders: dict[str, Record] = field(default_factory=dict)


def write_atomically(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        Path(temporary).replace(path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def draft_to_json(draft: Draft) -> dict[str, Any]:
    values = asdict(draft)
    for name, value in values.items():
        if isinstance(value, date):
            values[name] = value.isoformat()
    return {"kind": draft.kind, **values}


def _span(value: dict[str, Any]) -> Span:
    return Span(value["n"], value["unit"])


def _day(value: str | None) -> date | None:
    return None if value is None else date.fromisoformat(value)


def _draft_from_stored(value: dict[str, Any]) -> Draft:
    title, note, lead = value["title"], value["note"], value["lead_days"]
    if value["kind"] == "cancellation":
        renewal = None if value["renewal"] is None else _span(value["renewal"])
        end = date.fromisoformat(value["contract_end"])
        return Cancellation(title, note, end, _span(value["notice"]), renewal, lead)
    classes: dict[str, type[Maintenance] | type[Inspection]] = {
        "maintenance": Maintenance,
        "inspection": Inspection,
    }
    cls = classes[value["kind"]]
    first = date.fromisoformat(value["first_due"])
    return cls(title, note, first, _span(value["every"]), value["mode"], lead)


def _entry_to_json(entry: Entry) -> dict[str, Any]:
    return {
        **draft_to_json(entry.draft),
        "anchor": entry.anchor and entry.anchor.isoformat(),
        "due": entry.due and entry.due.isoformat(),
        "last_done": entry.last_done and entry.last_done.isoformat(),
        "seq": entry.seq,
        "open_terms": [term.isoformat() for term in entry.open_terms],
        "last_term": entry.last_term and entry.last_term.isoformat(),
        "ended": entry.ended,
    }


def _entry_from_json(value: dict[str, Any]) -> Entry:
    return Entry(
        _draft_from_stored(value),
        anchor=_day(value["anchor"]),
        due=_day(value["due"]),
        last_done=_day(value["last_done"]),
        seq=value["seq"],
        open_terms=[date.fromisoformat(term) for term in value["open_terms"]],
        last_term=_day(value["last_term"]),
        ended=value["ended"],
    )


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> Data:
        if not self.path.exists():
            return Data()
        try:
            value = json.loads(self.path.read_bytes())
            if value["schema"] != SCHEMA:
                raise Unreadable(f"unknown schema {value['schema']}")
            entries = {key: _entry_from_json(item) for key, item in value["entries"].items()}
            reminders = {key: Record(**item) for key, item in value["reminders"].items()}
            list_id = value["list"]["id"]
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            raise Unreadable(str(error)) from error
        return Data(entries, list_id, reminders)

    def save(self, data: Data) -> None:
        value = {
            "schema": SCHEMA,
            "list": {"id": data.list_id, "title": LIST_TITLE},
            "entries": {key: _entry_to_json(entry) for key, entry in data.entries.items()},
            "reminders": {key: asdict(record) for key, record in data.reminders.items()},
        }
        content = json.dumps(value, ensure_ascii=False, indent=2).encode()
        if not self.path.exists() or self.path.read_bytes() != content:
            write_atomically(self.path, content)
