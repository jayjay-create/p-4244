from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from conftest import FixedClock, items, only, ref
from test_household_cancellations import contract, dues
from test_household_repeats import filter_job

from haushalt import store
from haushalt.household import Household
from haushalt.plan import Draft, Inspection, Invalid, Span
from haushalt.store import Unreadable


@pytest.mark.parametrize(
    ("due", "tone"),
    [
        ("2027-01-04", "overdue"),
        ("2027-01-05", "soon"),
        ("2027-01-19", "soon"),
        ("2027-01-20", "later"),
    ],
)
def test_tone_of_an_entry(home: Household, due: str, tone: str) -> None:
    assert only(home.add(filter_job(due)))["tone"] == tone


@pytest.mark.parametrize(
    ("draft", "field"),
    [
        (replace(filter_job("2027-01-10"), title="  "), "title"),
        (replace(filter_job("2027-01-10"), every=Span(0, "months")), "every"),
        (replace(filter_job("2027-01-10"), every=Span(1, "fortnights")), "every"),
        (replace(filter_job("2027-01-10"), every=Span(10**6, "years")), "every"),
        (replace(filter_job("2027-01-10"), mode="sometimes"), "mode"),
        (replace(filter_job("2027-01-10"), lead_days=-1), "lead_days"),
        (replace(contract("2027-12-31"), notice=Span(-1, "months")), "notice"),
        (replace(contract("2027-12-31"), renewal=Span(0, "months")), "renewal"),
        (contract("2027-01-31", renewal=None), "contract_end"),
    ],
)
def test_invalid_input_saves_nothing(
    home: Household, tmp_path: Path, draft: Draft, field: str
) -> None:
    home.add(filter_job("2027-03-01"))
    before = (tmp_path / "data" / "data.json").read_bytes()

    with pytest.raises(Invalid) as raised:
        home.add(draft)

    assert raised.value.field == field
    assert raised.value.message
    assert (tmp_path / "data" / "data.json").read_bytes() == before


@pytest.mark.parametrize(
    "content",
    [b"", b"{not json", b'{"schema": 99, "entries": {}}', b'{"schema": 1, "entries": {"e": {}}}'],
)
def test_an_unreadable_data_file_is_reported_and_not_overwritten(
    home: Household, tmp_path: Path, content: bytes
) -> None:
    path = tmp_path / "data" / "data.json"
    path.parent.mkdir()
    path.write_bytes(content)

    home.run()
    wall = home.wall()
    with pytest.raises(Unreadable):
        home.add(filter_job("2027-03-01"))

    assert [problem["code"] for problem in wall["problems"]] == ["data_unreadable"]
    assert wall["empty"] is False
    assert path.read_bytes() == content
    assert not (tmp_path / "icloud" / "haushalt").exists()


def test_a_missing_data_file_beside_a_copy_is_not_replaced_by_an_empty_one(
    home: Household, tmp_path: Path
) -> None:
    home.add(filter_job("2027-03-01"))
    home.run()
    copy = tmp_path / "icloud" / "haushalt" / "data.json"
    kept = copy.read_bytes()
    (tmp_path / "data" / "data.json").unlink()

    home.run()

    assert [problem["code"] for problem in home.wall()["problems"]] == ["data_unreadable"]
    assert copy.read_bytes() == kept
    assert not (tmp_path / "data" / "data.json").exists()


def test_data_is_copied_after_a_change(home: Household, tmp_path: Path) -> None:
    data, copy = tmp_path / "data" / "data.json", tmp_path / "icloud" / "haushalt" / "data.json"
    home.add(filter_job("2027-03-01"))
    home.run()
    assert copy.read_bytes() == data.read_bytes()

    home.add(filter_job("2027-04-01"))
    home.run()

    assert copy.read_bytes() == data.read_bytes()
    assert home.wall()["problems"] == []


def test_a_failed_copy_is_a_problem_and_is_retried(home: Household, tmp_path: Path) -> None:
    (tmp_path / "icloud" / "haushalt").write_text("in the way")
    home.add(filter_job("2027-03-01"))

    home.run()
    assert [problem["code"] for problem in home.wall()["problems"]] == ["copy_failed"]

    (tmp_path / "icloud" / "haushalt").unlink()
    home.run()
    assert home.wall()["problems"] == []


def test_a_missing_icloud_folder_is_a_problem_and_is_not_created(
    home: Household, tmp_path: Path
) -> None:
    (tmp_path / "icloud").rmdir()

    home.run()

    assert [problem["code"] for problem in home.wall()["problems"]] == ["copy_failed"]
    assert not (tmp_path / "icloud").exists()


def test_an_entry_is_read_back_as_saved(home: Household) -> None:
    for draft in (
        filter_job("2027-03-01", "fixed"),
        Inspection("TÜV", "Plakette", date(2027, 4, 30), Span(2, "years")),
        contract("2027-12-31"),
    ):
        wall = home.add(draft)
        entry_id = next(
            item["ref"]["entry"] for item in items(wall) if item["title"] == draft.title
        )
        assert home.entry(entry_id) == draft


def test_a_changed_title_keeps_what_was_ticked(home: Household) -> None:
    item = only(home.add(filter_job("2027-01-31", "fixed", 1)))
    home.tick(ref(item))
    entry_id = item["ref"]["entry"]
    draft = home.entry(entry_id)

    after = only(home.change(entry_id, replace(draft, title="Neu")))

    assert (after["title"], after["due"]) == ("Neu", "2027-02-28")
    assert only(home.tick(ref(after)))["due"] == "2027-03-31"


def test_a_changed_date_moves_the_rhythm(home: Household) -> None:
    item = only(home.add(filter_job("2027-01-31", "fixed", 1)))
    entry_id = item["ref"]["entry"]

    after = only(home.change(entry_id, filter_job("2027-02-10", "fixed", 1)))

    assert after["due"] == "2027-02-10"
    assert only(home.tick(ref(after)))["due"] == "2027-03-10"


def test_a_changed_contract_keeps_its_missed_deadlines(home: Household, clock: FixedClock) -> None:
    entry_id = only(home.add(contract("2027-12-31")))["ref"]["entry"]
    clock.set("2027-10-02")

    after = home.change(entry_id, contract("2027-12-31", renewal=6))

    assert dues(after) == [("2027-09-30", "Frist verpasst"), ("2028-03-31", None)]


def test_a_new_notice_period_moves_the_open_deadlines(home: Household, clock: FixedClock) -> None:
    entry_id = only(home.add(contract("2027-12-31")))["ref"]["entry"]
    clock.set("2027-10-02")

    after = home.change(entry_id, contract("2027-12-31", notice=1))

    assert dues(after) == [("2027-11-30", None), ("2028-11-30", None)]


def test_a_new_notice_period_does_not_reopen_a_ticked_term(home: Household) -> None:
    item = only(home.add(contract("2027-12-31")))
    home.tick(ref(item))

    after = home.change(item["ref"]["entry"], contract("2027-12-31", notice=1))

    assert dues(after) == [("2028-11-30", None)]


def test_a_deleted_entry_is_gone(home: Household) -> None:
    item = only(home.add(filter_job("2027-03-01")))

    after = home.delete(item["ref"]["entry"])

    assert items(after) == []
    assert after["empty"] is True


def test_preview_tells_the_deadline_and_saves_nothing(home: Household, tmp_path: Path) -> None:
    preview = home.preview(contract("2027-12-31"))

    assert preview["due"] == "2027-09-30"
    assert preview["text"] == "Kündigen bis 30.09.2027 (Vertragsende 31.12.2027)"
    assert not (tmp_path / "data" / "data.json").exists()


def test_the_wall_has_twelve_months_and_keeps_later_entries_apart(
    home: Household, clock: FixedClock
) -> None:
    home.add(filter_job("2027-12-31"))
    home.add(filter_job("2028-01-01"))
    wall = home.add(filter_job("2026-11-03"))

    assert [month["label"] for month in wall["months"]][:2] == ["Januar 2027", "Februar 2027"]
    assert len(wall["months"]) == 12
    # Older than the first row: it stands there and claims no day of that month.
    (older,) = wall["months"][0]["items"]
    assert (older["due"], older["day"], older["mark"]) == ("2026-11-03", None, "03.11.")
    (inside,) = wall["months"][11]["items"]
    assert (inside["day"], inside["mark"]) == (31, "31")
    assert [item["due"] for item in wall["months"][11]["items"]] == ["2027-12-31"]
    assert [item["due"] for item in wall["beyond"]] == ["2028-01-01"]
    assert wall["today"] == {"day": 5}


@pytest.mark.parametrize(
    ("due", "countdown"),
    [
        ("2027-01-05", "heute"),
        ("2027-01-06", "morgen"),
        ("2027-01-17", "in 12 Tagen"),
        ("2027-01-04", "1 Tag überfällig"),
        ("2027-01-02", "3 Tage überfällig"),
    ],
)
def test_countdown_in_words(home: Household, due: str, countdown: str) -> None:
    item = only(home.add(filter_job(due)))

    assert item["countdown"] == countdown


def copy_of(tmp_path: Path) -> Path:
    path = tmp_path / "icloud" / "haushalt" / "data.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def codes(home: Household) -> list[str]:
    return [problem["code"] for problem in home.wall()["problems"]]


def test_nothing_entered_is_not_copied(home: Household, tmp_path: Path) -> None:
    home.run()
    home.run()

    assert not (tmp_path / "icloud" / "haushalt" / "data.json").exists()
    assert codes(home) == []


def test_a_copy_that_appears_after_the_first_run_is_not_replaced(
    home: Household, tmp_path: Path
) -> None:
    home.run()  # a new Mac: iCloud has not delivered the copy yet
    copy = copy_of(tmp_path)
    copy.write_bytes(b"from the old Mac")

    home.run()

    assert copy.read_bytes() == b"from the old Mac"
    assert codes(home) == ["data_unreadable"]
    with pytest.raises(Unreadable):
        home.add(filter_job("2027-03-01"))


def test_a_copy_that_cannot_be_seen_is_not_taken_as_absent(home: Household, tmp_path: Path) -> None:
    copy = copy_of(tmp_path)
    copy.write_bytes(b"kept")
    copy.parent.chmod(0)

    try:
        home.run()
        seen = codes(home)
    finally:
        copy.parent.chmod(0o700)

    assert seen == ["data_unreadable"]
    assert copy.read_bytes() == b"kept"
    assert not (tmp_path / "data" / "data.json").exists()


def test_a_copy_still_in_icloud_is_a_copy(home: Household, tmp_path: Path) -> None:
    folder = copy_of(tmp_path).parent
    (folder / ".data.json.icloud").write_bytes(b"placeholder")

    home.run()

    assert codes(home) == ["data_unreadable"]
    assert not (folder / "data.json").exists()


def test_nothing_is_written_beside_a_copy_still_in_icloud(home: Household, tmp_path: Path) -> None:
    home.add(filter_job("2027-03-01"))
    folder = copy_of(tmp_path).parent
    (folder / ".data.json.icloud").write_bytes(b"placeholder")

    home.run()

    assert codes(home) == ["copy_failed"]
    assert not (folder / "data.json").exists()


def test_deleting_the_last_entry_reaches_the_copy(home: Household, tmp_path: Path) -> None:
    item = only(home.add(filter_job("2027-03-01")))
    home.run()
    home.delete(item["ref"]["entry"])

    home.run()

    data = (tmp_path / "data" / "data.json").read_bytes()
    assert (tmp_path / "icloud" / "haushalt" / "data.json").read_bytes() == data


@pytest.mark.parametrize(
    ("good", "bad"),
    [('"unit": "months"', '"unit": "fortnights"'), ('"title": "Filter wechseln"', '"title": 7')],
)
def test_a_data_file_with_a_value_that_cannot_be_is_unreadable(
    home: Household, tmp_path: Path, good: str, bad: str
) -> None:
    home.add(filter_job("2027-03-01"))
    path = tmp_path / "data" / "data.json"
    content = path.read_text().replace(good, bad)
    path.write_text(content)

    home.run()

    assert codes(home) == ["data_unreadable"]
    assert path.read_text() == content


def test_a_copy_that_arrives_after_the_first_entry_is_not_replaced(
    home: Household, tmp_path: Path
) -> None:
    home.add(filter_job("2027-03-01"))  # a new Mac, and iCloud shows nothing yet
    home.run()
    copy = copy_of(tmp_path)
    copy.write_bytes(b"from the old Mac")

    home.add(filter_job("2027-04-01"))
    home.run()

    assert copy.read_bytes() == b"from the old Mac"
    assert codes(home) == ["copy_foreign"]
    copy.rename(copy.with_name("data-old.json"))  # what this Mac holds is to count
    home.run()
    assert copy.read_bytes() == (tmp_path / "data" / "data.json").read_bytes()
    assert codes(home) == []


def test_a_copy_downloaded_later_is_not_replaced(home: Household, tmp_path: Path) -> None:
    home.add(filter_job("2027-03-01"))
    copy = copy_of(tmp_path)
    placeholder = copy.with_name(".data.json.icloud")
    placeholder.write_bytes(b"placeholder")
    home.run()

    placeholder.unlink()
    copy.write_bytes(b"from the old Mac")
    home.run()

    assert copy.read_bytes() == b"from the old Mac"
    assert codes(home) == ["copy_foreign"]


def test_the_copy_taken_over_by_hand_is_written_again(home: Household, tmp_path: Path) -> None:
    home.add(filter_job("2027-03-01"))
    home.run()
    data, copy = tmp_path / "data" / "data.json", copy_of(tmp_path)
    copy.write_bytes(copy.read_bytes().replace(b"Filter wechseln", b"vom alten Mac"))
    home.run()
    assert codes(home) == ["copy_foreign"]

    data.write_bytes(copy.read_bytes())  # what the copy holds is to count
    home.add(filter_job("2027-04-01"))
    home.run()

    assert codes(home) == []
    assert copy.read_bytes() == data.read_bytes()
    assert b"vom alten Mac" in copy.read_bytes()


@pytest.mark.parametrize("moment", ["before the copy is written", "after it"])
def test_a_crash_while_copying_raises_no_false_alarm(
    home: Household, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, moment: str
) -> None:
    home.add(filter_job("2027-03-01"))
    home.run()
    home.add(filter_job("2027-04-01"))
    copy = copy_of(tmp_path)
    write = store.write_atomically

    def crashing(path: Path, content: bytes) -> None:
        if path == copy and moment == "before the copy is written":
            raise KeyboardInterrupt
        write(path, content)
        if path == copy:
            raise KeyboardInterrupt

    monkeypatch.setattr(store, "write_atomically", crashing)
    with pytest.raises(KeyboardInterrupt):
        home.run()
    monkeypatch.setattr(store, "write_atomically", write)

    home.add(filter_job("2027-05-01"))
    home.run()

    assert codes(home) == []
    assert copy.read_bytes() == (tmp_path / "data" / "data.json").read_bytes()
