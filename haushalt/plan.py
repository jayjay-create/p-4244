"""The entries of a household and which of their dates are open. Pure."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, fields, replace
from datetime import date, datetime, time, timedelta
from itertools import count
from typing import Any, ClassVar

from haushalt.dates import next_in_rhythm, shift

MODES = ("after_completion", "fixed")
LIST_TITLE = "Haushalt"
ALARM = time(9, 0)
CREATE_AHEAD_DAYS = 14
# A contract end moved by less than half a year is a correction, not another term.
CORRECTION_DAYS = 183
# How far a month-end can move a term beyond the move of the contract end itself.
MONTH_END_DAYS = 3
MONTHLY = "heartbeat/"
# The most of each unit a period may hold: about a hundred years.
MOST = {"days": 36500, "weeks": 5200, "months": 1200, "years": 100}


class Invalid(Exception):
    def __init__(self, field: str, message: str) -> None:
        super().__init__(f"{field}: {message}")
        self.field = field
        self.message = message


@dataclass(frozen=True)
class Span:
    n: int
    unit: str  # days, weeks, months, years


@dataclass(frozen=True)
class Maintenance:
    kind: ClassVar[str] = "maintenance"
    title: str
    note: str
    first_due: date
    every: Span
    mode: str = "after_completion"  # or "fixed"
    lead_days: int = 7


@dataclass(frozen=True)
class Inspection:
    kind: ClassVar[str] = "inspection"
    title: str
    note: str
    first_due: date
    every: Span
    mode: str = "after_completion"
    lead_days: int = 28


@dataclass(frozen=True)
class Cancellation:
    kind: ClassVar[str] = "cancellation"
    title: str
    note: str
    contract_end: date
    notice: Span
    renewal: Span | None
    lead_days: int = 42


Draft = Maintenance | Inspection | Cancellation


@dataclass
class Entry:
    """A stored entry: what was typed in and what has been ticked."""

    draft: Draft
    anchor: date | None = None  # repeats: where a fixed rhythm is counted from
    due: date | None = None  # repeats: the open date
    last_done: date | None = None
    seq: int = 0  # repeats: counts the ticks, so that each occurrence has its own key
    open_terms: list[date] = field(default_factory=list)  # cancellations: undecided term ends
    last_term: date | None = None  # cancellations: the last term end generated
    decided: date | None = None  # cancellations: the latest term end ticked
    ended: bool = False


@dataclass(frozen=True)
class Occurrence:
    key: str
    due: date


def _check_span(name: str, span: Span, least: int) -> None:
    if span.unit not in MOST or not least <= span.n <= MOST[span.unit]:
        raise Invalid(name, "Bitte eine sinnvolle Zeitspanne angeben.")


def _check_day(name: str, day: date) -> None:
    if not 1970 <= day.year <= 2200:
        raise Invalid(name, "Bitte ein Datum zwischen 1970 und 2200 angeben.")


def check(draft: Draft) -> None:
    """Raise ``Invalid`` for input that cannot be an entry."""
    if not draft.title.strip() or len(draft.title) > 200:
        raise Invalid("title", "Bitte einen Namen mit höchstens 200 Zeichen angeben.")
    if len(draft.note) > 2000:
        raise Invalid("note", "Die Notiz darf höchstens 2000 Zeichen lang sein.")
    if not 0 <= draft.lead_days <= 1000:
        raise Invalid("lead_days", "Die Vorwarnzeit muss zwischen 0 und 1000 Tagen liegen.")
    if isinstance(draft, Cancellation):
        _check_day("contract_end", draft.contract_end)
        _check_span("notice", draft.notice, 0)
        if draft.renewal is not None:
            _check_span("renewal", draft.renewal, 1)
    else:
        _check_day("first_due", draft.first_due)
        _check_span("every", draft.every, 1)
        if draft.mode not in MODES:
            raise Invalid("mode", "Bitte wählen, wie die Wiederholung gezählt wird.")


def deadline(draft: Cancellation, term_end: date) -> date:
    return shift(term_end, -draft.notice.n, draft.notice.unit)


def _terms(draft: Cancellation) -> Iterator[date]:
    yield draft.contract_end
    if draft.renewal is None:
        return
    for k in count(1):
        yield shift(draft.contract_end, k * draft.renewal.n, draft.renewal.unit)


def roll(entry: Entry, today: date) -> None:
    """Hold open every deadline passed since the last term generated, and the next one."""
    draft = entry.draft
    if entry.ended or not isinstance(draft, Cancellation):
        return
    if any(deadline(draft, term) >= today for term in entry.open_terms):
        return
    for term in _terms(draft):
        if entry.last_term is not None and term <= entry.last_term:
            continue
        # Ticked, whatever the schedule says now.
        if entry.decided is not None and term <= entry.decided:
            continue
        # Before the first term is generated, a passed deadline is one from before the entry.
        if entry.last_term is None and deadline(draft, term) < today:
            continue
        if term not in entry.open_terms:
            entry.open_terms.append(term)
            entry.open_terms.sort()
        entry.last_term = term
        if deadline(draft, term) >= today:
            return


def _require_open(entry: Entry) -> Entry:
    if not occurrences(entry):
        raise Invalid("contract_end", "Die Kündigungsfrist dieses Vertrags ist schon vorbei.")
    return entry


def new_entry(draft: Draft, today: date) -> Entry:
    check(draft)
    if isinstance(draft, Cancellation):
        entry = Entry(draft)
        roll(entry, today)
        return _require_open(entry)
    return Entry(draft, anchor=draft.first_due, due=draft.first_due)


def _moved_along(old: Cancellation, new: Cancellation, decided: date | None) -> date | None:
    """The latest ticked term end after the schedule changed. A correction of the contract end
    takes a ticked term of the old schedule with it, so that it stays ticked."""
    move = new.contract_end - old.contract_end
    if not move or decided is None or decided < old.contract_end:
        return decided
    if abs(move.days) >= CORRECTION_DAYS:
        return decided
    moved = decided + move
    for term in _terms(new):
        if term > moved + timedelta(days=MONTH_END_DAYS):
            break
        moved = max(moved, term)
    return moved


def revised(entry: Entry, draft: Draft, today: date) -> Entry:
    """``entry`` with the fields of ``draft``; what was ticked or missed is kept."""
    check(draft)
    old = entry.draft
    if type(old) is not type(draft):
        fresh = new_entry(draft, today)
        fresh.seq = entry.seq + 1
        return fresh
    result = replace(entry, draft=draft, open_terms=list(entry.open_terms))
    if isinstance(draft, Cancellation):
        assert isinstance(old, Cancellation)
        if (old.contract_end, old.renewal) != (draft.contract_end, draft.renewal):
            result.open_terms = [t for t in entry.open_terms if deadline(old, t) < today]
            result.last_term = None
            result.decided = _moved_along(old, draft, entry.decided)
        roll(result, today)
        # Without renewal, and its one term ticked, the entry has run its course.
        ticked = result.decided is not None and draft.contract_end <= result.decided
        if draft.renewal is None and ticked and not result.open_terms:
            result.ended = True
            return result
        return _require_open(result)
    assert not isinstance(old, Cancellation)
    if (draft.first_due, draft.every, draft.mode) != (entry.due, old.every, old.mode):
        result.anchor = result.due = draft.first_due
    return result


def merged(current: Draft, was: Draft, draft: Draft) -> Draft:
    """``current`` with the fields that differ between ``was``, the form as it was opened, and
    ``draft``, the form now. What changed meanwhile and was not typed over stays."""
    if not type(current) is type(was) is type(draft):
        return draft
    changed: dict[str, Any] = {
        f.name: getattr(draft, f.name)
        for f in fields(draft)
        if getattr(draft, f.name) != getattr(was, f.name)
    }
    return replace(current, **changed)


def as_draft(entry: Entry) -> Draft:
    """The fields to prefill the edit form with: the date is the open one."""
    if isinstance(entry.draft, Cancellation):
        return entry.draft
    assert entry.due is not None
    return replace(entry.draft, first_due=entry.due)


def occurrences(entry: Entry) -> list[Occurrence]:
    if entry.ended:
        return []
    draft = entry.draft
    if isinstance(draft, Cancellation):
        return [Occurrence(term.isoformat(), deadline(draft, term)) for term in entry.open_terms]
    assert entry.due is not None
    return [Occurrence(f"n{entry.seq}", entry.due)]


def complete(entry: Entry, key: str, on: date, today: date) -> None:
    """Tick the occurrence ``key`` as done on ``on``; an unknown key changes nothing."""
    if key not in [occurrence.key for occurrence in occurrences(entry)]:
        return
    draft = entry.draft
    if isinstance(draft, Cancellation):
        term = date.fromisoformat(key)
        entry.open_terms.remove(term)
        entry.decided = max(term, entry.decided or term)
        roll(entry, today)
        entry.ended = draft.renewal is None and not entry.open_terms
        return
    assert entry.due is not None and entry.anchor is not None
    n, unit = draft.every.n, draft.every.unit
    if draft.mode == "after_completion":
        entry.due = shift(on, n, unit)
        entry.last_done = on
    else:
        entry.due = next_in_rhythm(entry.anchor, n, unit, max(entry.due, on))
    entry.seq += 1


def ends(entry: Entry, key: str, today: date) -> bool:
    """Whether ticking ``key`` would end the entry."""
    after = replace(entry, open_terms=list(entry.open_terms))
    complete(after, key, today, today)
    return after.ended


# The reminders: what should be in the tool's list, and the ledger of what was put there.


@dataclass
class Record:
    """One line of the ledger, keyed by the random id the reminder carries."""

    entry: str | None
    key: str | None
    state: str  # open, complete (ticked here, not yet there), settled, remove


@dataclass(frozen=True)
class Content:
    title: str
    note: str
    at: datetime


@dataclass(frozen=True)
class Seen:
    """A reminder of the tool as found in its list."""

    title: str
    note: str
    day: date | None
    completed_on: date | None
    duplicate: bool = False  # two carry one marker: neither is touched


@dataclass(frozen=True)
class Create:
    rid: str
    content: Content


@dataclass(frozen=True)
class Update:
    rid: str
    content: Content


@dataclass(frozen=True)
class Complete:
    rid: str


@dataclass(frozen=True)
class Delete:
    rid: str


Op = Create | Update | Complete | Delete


def ping_day(due: date, lead_days: int, today: date) -> date:
    """The next day on which to notify: at the lead time, then weekly, then daily from a week
    before."""
    first, last_week = due - timedelta(days=lead_days), due - timedelta(days=7)
    if today <= first:
        return first
    if today >= last_week:
        return today
    weekly = first + timedelta(weeks=((today - first).days + 6) // 7)
    return min(weekly, max(last_week, first))


def alarm(day: date, now: datetime) -> datetime:
    at = datetime.combine(day, ALARM)
    if at <= now:
        at = now.replace(second=0, microsecond=0) + timedelta(minutes=2)
    return at


def _title(entry: Entry, due: date, today: date) -> str:
    title, day = entry.draft.title, f"{due:%d.%m.%Y}"
    if isinstance(entry.draft, Cancellation):
        if due < today:
            return f"Frist verpasst: {title} ({day})"
        return f"{title}: kündigen bis {day}"
    if isinstance(entry.draft, Inspection):
        return f"{title} – Prüfung am {day}"
    return f"{title} – fällig am {day}"


def _monthly_title(entries: dict[str, Entry]) -> str:
    upcoming = sorted(
        (occurrence.due, entry.draft.title)
        for entry in entries.values()
        for occurrence in occurrences(entry)
    )[:3]
    if not upcoming:
        return "Haushalt läuft. Nichts offen."
    named = ", ".join(f"{title} ({due:%d.%m.%Y})" for due, title in upcoming)
    return f"Haushalt läuft. Als Nächstes: {named}"


def close(reminders: dict[str, Record], entry_id: str, key: str | None = None) -> None:
    """An occurrence, or with no key every one of an entry, was ticked here."""
    for record in reminders.values():
        if record.entry == entry_id and record.state == "open" and key in (None, record.key):
            record.key, record.state = None, "complete"


def forget(reminders: dict[str, Record], entry_id: str) -> None:
    """The entry is deleted: all of its reminders are to be removed."""
    for record in reminders.values():
        if record.entry == entry_id:
            record.entry, record.key, record.state = None, None, "remove"


def take_over_ticks(
    entries: dict[str, Entry],
    reminders: dict[str, Record],
    seen: dict[str, Seen],
    today: date,
) -> None:
    for rid, found in seen.items():
        record = reminders.get(rid)
        if record is None or record.state != "open" or found.completed_on is None:
            continue
        if record.entry is not None and record.key is not None:
            if (entry := entries.get(record.entry)) is not None:
                complete(entry, record.key, found.completed_on, today)
            close(reminders, record.entry, record.key)
        record.state = "settled"


def reconcile(
    entries: dict[str, Entry],
    reminders: dict[str, Record],
    seen: dict[str, Seen],
    now: datetime,
    new_id: Callable[[], str],
) -> list[Op]:
    """Bring the ledger up to date and say what has to happen in the list."""
    today = now.date()
    month = f"{MONTHLY}{today:%Y-%m}"
    take_over_ticks(entries, reminders, seen, today)
    wanted = {
        (entry_id, occurrence.key): (entry, occurrence.due)
        for entry_id, entry in entries.items()
        for occurrence in occurrences(entry)
    }

    def near(entry: Entry, due: date) -> bool:
        return today >= due - timedelta(days=entry.draft.lead_days + CREATE_AHEAD_DAYS)

    # The ledger first gets a line for each reminder that is due to exist and has none.
    listed = {(r.entry, r.key) for r in reminders.values() if r.state == "open"}
    for (entry_id, key), (entry, due) in wanted.items():
        if (entry_id, key) not in listed and near(entry, due):
            reminders[new_id()] = Record(entry_id, key, "open")
    if not any(r.entry is None and r.key == month for r in reminders.values()):
        reminders[new_id()] = Record(None, month, "open")

    ops: list[Op] = []
    covered: set[tuple[str, str]] = set()
    for rid, record in list(reminders.items()):
        found = seen.get(rid)
        monthly = record.entry is None and (record.key or "").startswith(MONTHLY)
        if monthly and record.key != month:
            if record.state == "open":
                record.state = "complete"
            elif record.state == "settled":
                del reminders[rid]
                continue
        if record.state == "remove":
            if found is None:
                del reminders[rid]
            elif not found.duplicate:
                ops.append(Delete(rid))
        elif record.state == "complete":
            if found is None or found.completed_on is not None:
                record.state = "settled"
            elif not found.duplicate:
                ops.append(Complete(rid))
        if record.state != "open":
            continue
        if monthly:
            if found is None:
                content = Content(_monthly_title(entries), "", alarm(today, now))
                ops.append(Create(rid, content))
            continue
        occurrence = (record.entry or "", record.key or "")
        if occurrence not in wanted or occurrence in covered:
            record.entry, record.key, record.state = None, None, "remove"
            if found is not None and not found.duplicate:
                ops.append(Delete(rid))
            continue
        covered.add(occurrence)
        entry, due = wanted[occurrence]
        at = alarm(ping_day(due, entry.draft.lead_days, today), now)
        content = Content(_title(entry, due, today), entry.draft.note, at)
        if found is None:
            if near(entry, due):
                ops.append(Create(rid, content))
        elif not found.duplicate and (found.title, found.note, found.day) != (
            content.title,
            content.note,
            content.at.date(),
        ):
            ops.append(Update(rid, content))
    return ops
