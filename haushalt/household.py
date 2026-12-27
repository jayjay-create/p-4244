"""The household: what the page and the background run can do."""

from __future__ import annotations

import logging
import secrets
import threading
from datetime import date, datetime
from typing import Any, Protocol

from haushalt import plan
from haushalt.dates import shift
from haushalt.ownlist import OwnList, RemindersError
from haushalt.plan import Cancellation, Draft, Entry
from haushalt.store import Backup, Data, Store, Unreadable

Wall = dict[str, Any]
Ref = tuple[str, str]

MONTH_NAMES = [
    "Januar",
    "Februar",
    "März",
    "April",
    "Mai",
    "Juni",
    "Juli",
    "August",
    "September",
    "Oktober",
    "November",
    "Dezember",
]
KIND_LABELS = {"maintenance": "Wartung", "inspection": "Prüfung", "cancellation": "Kündigung"}
PROBLEMS = {
    "data_unreadable": "Die Datendatei kann nicht gelesen werden. Es wird nichts überschrieben. "
    "Eine Kopie liegt in iCloud Drive im Ordner „haushalt“.",
    "copy_failed": "Die Kopie nach iCloud Drive ist fehlgeschlagen. Sie wird wiederholt.",
    "run_failed": "Der letzte Lauf im Hintergrund ist fehlgeschlagen. Er wird wiederholt.",
    "reminders_denied": "Kein Zugriff auf Erinnerungen. Bitte in den Systemeinstellungen unter "
    "„Datenschutz & Sicherheit“ → „Erinnerungen“ erlauben.",
    "reminders_failed": "Die Erinnerungen konnten nicht geschrieben werden. Es wird wiederholt.",
    "duplicate_marker": "Eine Erinnerung des Werkzeugs gibt es doppelt. Keine von beiden wird "
    "angefasst; bitte eine davon löschen.",
}
SOON_DAYS = 14

log = logging.getLogger(__name__)


class Clock(Protocol):
    def now(self) -> datetime: ...


class NotFound(Exception):
    pass


def _tone(due: date, today: date) -> str:
    if due < today:
        return "overdue"
    return "soon" if (due - today).days <= SOON_DAYS else "later"


def _countdown(due: date, today: date) -> str:
    days = (due - today).days
    if days < 0:
        return "1 Tag überfällig" if days == -1 else f"{-days} Tage überfällig"
    return {0: "heute", 1: "morgen"}.get(days, f"in {days} Tagen")


def _text(day: date) -> str:
    return f"{day:%d.%m.%Y}"


class Household:
    def __init__(self, store: Store, reminders: OwnList, backup: Backup, clock: Clock) -> None:
        self.store = store
        self.reminders = reminders
        self.backup = backup
        self.clock = clock
        self._lock = threading.RLock()
        self._problems: set[str] = set()
        self._last_run: datetime | None = None

    def _today(self) -> date:
        return self.clock.now().date()

    def _load(self) -> Data:
        # A lost data file beside its copy is not a first start: the copy would be overwritten.
        if not self.store.path.exists() and self.backup.exists():
            raise Unreadable("the data file is missing and a copy exists")
        data = self.store.load()
        for entry in data.entries.values():
            plan.roll(entry, self._today())
        return data

    def run(self) -> None:
        """The background call. Safe at any moment, never raises."""
        try:
            self._run()
            self._problems.discard("run_failed")
        except Unreadable:
            log.warning("the data file cannot be read")
        except Exception:
            log.exception("run failed")
            self._problems.add("run_failed")

    def _run(self) -> None:
        with self._lock:
            data = self._load()
        # Reminders is slow to answer: the page does not wait for it.
        list_id, seen, trouble = None, {}, None
        try:
            list_id = self.reminders.ensure(data.list_id)
            # Saved at once: a list that then cannot be read would else be made again each run.
            self._remember_list(list_id)
            seen = self.reminders.fetch(list_id, set(data.reminders))
        except RemindersError as error:
            trouble = "reminders_denied" if error.code == "no_access" else "reminders_failed"
        ops: list[plan.Op] = []
        with self._lock:
            data = self._load()
            if trouble is None:
                ops = plan.reconcile(data.entries, data.reminders, seen, self.clock.now(), _new_rid)
            # The ledger is saved before anything is written to Reminders.
            self.store.save(data)
        if trouble is None and not self.reminders.apply(ops):
            trouble = "reminders_failed"
        with self._lock:
            self._problems -= {"reminders_denied", "reminders_failed", "duplicate_marker"}
            if trouble is not None:
                self._problems.add(trouble)
            if any(found.duplicate for found in seen.values()):
                self._problems.add("duplicate_marker")
            try:
                self.backup.copy(self.store.path.read_bytes())
                self._problems.discard("copy_failed")
            except OSError:
                log.exception("copy failed")
                self._problems.add("copy_failed")
            self._last_run = self.clock.now()

    def _remember_list(self, list_id: str) -> None:
        with self._lock:
            data = self._load()
            data.list_id = list_id
            self.store.save(data)

    def wall(self) -> Wall:
        with self._lock:
            try:
                return self._wall(self._load())
            except Unreadable:
                return {**self._frame(), "empty": False, "problems": [_problem("data_unreadable")]}

    def _frame(self) -> Wall:
        return {
            "empty": True,
            "problems": [_problem(code) for code in sorted(self._problems)],
            "last_run": self._last_run and self._last_run.isoformat(),
            "today": {"day": self._today().day},
            "months": [],
            "beyond": [],
        }

    def _wall(self, data: Data) -> Wall:
        today = self._today()
        first = today.replace(day=1)
        months: list[dict[str, Any]] = []
        for index in range(12):
            start = shift(first, index, "months")
            months.append({"label": f"{MONTH_NAMES[start.month - 1]} {start.year}", "items": []})
        beyond: list[dict[str, Any]] = []
        found = sorted(
            (occurrence.due, entry.draft.title, entry_id, occurrence.key)
            for entry_id, entry in data.entries.items()
            for occurrence in plan.occurrences(entry)
        )
        for due, _, entry_id, key in found:
            index = (due.year - today.year) * 12 + due.month - today.month
            item = _item(data.entries[entry_id], entry_id, key, due, today)
            # Older overdue dates sit at the start of the first row.
            item["day"] = 1 if index < 0 else due.day
            (months[max(0, index)]["items"] if index < 12 else beyond).append(item)
        return {**self._frame(), "empty": not data.entries, "months": months, "beyond": beyond}

    def entry(self, entry_id: str) -> Draft:
        with self._lock:
            return plan.as_draft(_find(self._load(), entry_id))

    def preview(self, draft: Draft) -> dict[str, Any]:
        entry = plan.new_entry(draft, self._today())
        first = plan.occurrences(entry)[0]
        if isinstance(draft, Cancellation):
            end = date.fromisoformat(first.key)
            text = f"Kündigen bis {_text(first.due)} (Vertragsende {_text(end)})"
        else:
            text = f"Nächster Termin: {_text(first.due)}"
        return {"due": first.due.isoformat(), "text": text}

    def add(self, draft: Draft) -> Wall:
        with self._lock:
            data = self._load()
            data.entries[f"e_{secrets.token_hex(6)}"] = plan.new_entry(draft, self._today())
            self.store.save(data)
            return self._wall(data)

    def change(self, entry_id: str, draft: Draft) -> Wall:
        with self._lock:
            data = self._load()
            data.entries[entry_id] = plan.revised(_find(data, entry_id), draft, self._today())
            self.store.save(data)
            return self._wall(data)

    def tick(self, ref: Ref) -> Wall:
        entry_id, key = ref
        with self._lock:
            data = self._load()
            if (entry := data.entries.get(entry_id)) is not None:
                plan.complete(entry, key, self._today(), self._today())
                if key not in [occurrence.key for occurrence in plan.occurrences(entry)]:
                    plan.close(data.reminders, entry_id, key)
                self.store.save(data)
            return self._wall(data)

    def cancel(self, entry_id: str) -> Wall:
        with self._lock:
            data = self._load()
            entry = _find(data, entry_id)
            if not isinstance(entry.draft, Cancellation):
                raise plan.Invalid("kind", "Nur ein Vertrag kann gekündigt werden.")
            entry.ended = True
            plan.close(data.reminders, entry_id)
            self.store.save(data)
            return self._wall(data)

    def delete(self, entry_id: str) -> Wall:
        with self._lock:
            data = self._load()
            if data.entries.pop(entry_id, None) is not None:
                plan.forget(data.reminders, entry_id)
                self.store.save(data)
            return self._wall(data)


def _new_rid() -> str:
    return f"r_{secrets.token_hex(8)}"


def _problem(code: str) -> dict[str, str]:
    return {"code": code, "text": PROBLEMS[code]}


def _find(data: Data, entry_id: str) -> Entry:
    try:
        return data.entries[entry_id]
    except KeyError:
        raise NotFound(entry_id) from None


def _item(entry: Entry, entry_id: str, key: str, due: date, today: date) -> dict[str, Any]:
    kind = entry.draft.kind
    cancellation = kind == "cancellation"
    return {
        "ref": {"entry": entry_id, "key": key},
        "kind": kind,
        "kind_label": KIND_LABELS[kind],
        "title": entry.draft.title,
        "note": entry.draft.note,
        "due": due.isoformat(),
        "due_text": f"{due:%d.%m.}",
        "date_text": _text(due),
        "countdown": _countdown(due, today),
        "tone": _tone(due, today),
        "label": "Frist verpasst" if cancellation and due < today else None,
        "can": ["tick", "change", *(["cancel"] if cancellation else []), "delete"],
    }
