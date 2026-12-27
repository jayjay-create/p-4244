"""The one data file, replaced atomically."""

from __future__ import annotations

import hashlib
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
    Invalid,
    Maintenance,
    Record,
    Span,
    check,
)

SCHEMA = 1


class Unreadable(Exception):
    pass


class Foreign(Exception):
    """There is a copy that was not written from here."""


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


class Backup:
    """The copy in iCloud Drive. ``root`` is the drive's folder, which is never created.
    ``record`` keeps the digest of what was last written there: nothing else is overwritten."""

    def __init__(self, root: Path, record: Path) -> None:
        self.record = record
        self.root = root
        self.path = root / "haushalt" / "data.json"
        # What stands in for a file that iCloud has not downloaded.
        self.placeholder = self.path.with_name(f".{self.path.name}.icloud")

    def exists(self) -> bool:
        """False only where there is surely no copy: one that cannot be seen counts as one."""
        for path in (self.path, self.placeholder):
            try:
                path.stat()
            except FileNotFoundError, NotADirectoryError:
                continue
            except OSError:
                pass
            return True
        return False

    def copy(self, content: bytes | None) -> None:
        """Write ``content``; None where there is nothing to keep yet, so only the drive is
        looked for."""
        if not self.root.is_dir():
            raise FileNotFoundError(self.root)
        if content is None:
            return
        if self.placeholder.exists():
            raise OSError("the copy is still in iCloud")
        self.path.parent.mkdir(exist_ok=True)
        try:
            old = self.path.read_bytes()
        except FileNotFoundError:
            old = None
        if old != content:
            if old is not None and _digest(old) != self._written():
                raise Foreign
            write_atomically(self.path, content)
        self._note(content)

    def recognise(self, data: Path) -> None:
        """A copy equal to the data file is this data: the user took it over, or a crash came
        between writing it and noting it."""
        try:
            content = self.path.read_bytes()
            if content == data.read_bytes():
                self._note(content)
        except OSError:
            pass  # no copy, or none to be read: the next write finds out

    def _written(self) -> str | None:
        try:
            return self.record.read_text()
        except FileNotFoundError:
            return None

    def _note(self, content: bytes) -> None:
        if _digest(content) != self._written():
            write_atomically(self.record, _digest(content).encode())


@dataclass
class Data:
    entries: dict[str, Entry] = field(default_factory=dict)
    list_id: str | None = None  # the tool's own list in Reminders
    reminders: dict[str, Record] = field(default_factory=dict)
    used: bool = False  # whether the user ever entered anything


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


def text_field(value: dict[str, Any], name: str) -> str:
    text = value.get(name)
    if not isinstance(text, str):
        raise Invalid(name, "Bitte einen Text angeben.")
    return text


def _date(value: dict[str, Any], name: str) -> date:
    try:
        return date.fromisoformat(value[name])
    except KeyError, TypeError, ValueError:
        raise Invalid(name, "Bitte ein Datum angeben.") from None


def _whole(number: Any, name: str) -> int:
    if type(number) is not int:
        raise Invalid(name, "Bitte eine ganze Zahl angeben.")
    return number


def _span(value: dict[str, Any], name: str) -> Span:
    span = value.get(name)
    if not isinstance(span, dict) or not isinstance(span.get("unit"), str):
        raise Invalid(name, "Bitte eine Zeitspanne angeben.")
    return Span(_whole(span.get("n"), name), span["unit"])


def draft_from_json(value: Any) -> Draft:
    if not isinstance(value, dict):
        raise Invalid("kind", "Bitte die Art des Eintrags wählen.")
    kind = value.get("kind")
    lead = value.get("lead_days")
    extra = {} if lead is None else {"lead_days": _whole(lead, "lead_days")}
    if kind == "cancellation":
        renewal = None if value.get("renewal") is None else _span(value, "renewal")
        return Cancellation(
            text_field(value, "title"),
            text_field(value, "note"),
            _date(value, "contract_end"),
            _span(value, "notice"),
            renewal,
            **extra,
        )
    if kind not in ("maintenance", "inspection"):
        raise Invalid("kind", "Bitte die Art des Eintrags wählen.")
    repeat = Maintenance if kind == "maintenance" else Inspection
    return repeat(
        text_field(value, "title"),
        text_field(value, "note"),
        _date(value, "first_due"),
        _span(value, "every"),
        text_field(value, "mode"),
        **extra,
    )


def _day(value: str | None) -> date | None:
    return None if value is None else date.fromisoformat(value)


def _entry_to_json(entry: Entry) -> dict[str, Any]:
    return {
        **draft_to_json(entry.draft),
        "anchor": entry.anchor and entry.anchor.isoformat(),
        "due": entry.due and entry.due.isoformat(),
        "last_done": entry.last_done and entry.last_done.isoformat(),
        "seq": entry.seq,
        "open_terms": [term.isoformat() for term in entry.open_terms],
        "last_term": entry.last_term and entry.last_term.isoformat(),
        "decided": entry.decided and entry.decided.isoformat(),
        "ended": entry.ended,
    }


def _entry_from_json(value: dict[str, Any]) -> Entry:
    draft = draft_from_json(value)
    check(draft)
    return Entry(
        draft,
        anchor=_day(value["anchor"]),
        due=_day(value["due"]),
        last_done=_day(value["last_done"]),
        seq=value["seq"],
        open_terms=[date.fromisoformat(term) for term in value["open_terms"]],
        last_term=_day(value["last_term"]),
        decided=_day(value["decided"]),
        ended=value["ended"],
    )


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> Data:
        try:
            try:
                content = self.path.read_bytes()
            except FileNotFoundError:
                return Data()
            value = json.loads(content)
            if value["schema"] != SCHEMA:
                raise Unreadable(f"unknown schema {value['schema']}")
            entries = {key: _entry_from_json(item) for key, item in value["entries"].items()}
            reminders = {key: Record(**item) for key, item in value["reminders"].items()}
            list_id = value["list"]["id"]
            used = value["used"]
        except (OSError, ValueError, KeyError, TypeError, AttributeError, Invalid) as error:
            raise Unreadable(str(error)) from error
        return Data(entries, list_id, reminders, used)

    def save(self, data: Data) -> None:
        value = {
            "schema": SCHEMA,
            "used": data.used,
            "list": {"id": data.list_id, "title": LIST_TITLE},
            "entries": {key: _entry_to_json(entry) for key, entry in data.entries.items()},
            "reminders": {key: asdict(record) for key, record in data.reminders.items()},
        }
        content = json.dumps(value, ensure_ascii=False, indent=2).encode()
        if not self.path.exists() or self.path.read_bytes() != content:
            write_atomically(self.path, content)
