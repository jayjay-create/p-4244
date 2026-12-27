"""The page in a real browser, against the stand-in for Reminders kept in a file."""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from conftest import FixedClock, household
from playwright.sync_api import Locator, Page, expect

from haushalt.bridge import FileBridge
from haushalt.web import make_server


@pytest.fixture
def url(clock: FixedClock, tmp_path: Path) -> Iterator[str]:
    bridge = FileBridge(tmp_path / "reminders.json", today=lambda: clock.now().date())
    home = household(tmp_path, bridge, clock)
    server = make_server(home, 0, home.run)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}/"
    server.shutdown()
    server.server_close()
    thread.join()


@pytest.fixture
def wall(page: Page, url: str) -> Page:
    page.set_default_timeout(5000)
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(url)
    return page


def button(page: Page, name: str) -> Locator:
    return page.get_by_role("button", name=name, exact=True)


def entry(page: Page, title: str) -> Locator:
    return page.locator("#planner .entry").filter(has_text=title)


def fill_maintenance(page: Page, title: str, day: str, note: str = "") -> None:
    page.get_by_label("Art").select_option(label="Wartung")
    page.get_by_label("Name").fill(title)
    page.get_by_label("Termin").fill(day)
    page.get_by_label("Notiz").fill(note)
    button(page, "Speichern").click()


def stands_on_day(page: Page, item: Locator, day: int) -> None:
    """The entry's marked day lies under that day in the header row."""
    expect(item).to_be_visible()
    header = page.locator("#days span").nth(day - 1).bounding_box()
    mark = item.locator(".mark").bounding_box()
    assert header is not None and mark is not None
    assert abs((mark["x"] + mark["width"] / 2) - (header["x"] + header["width"] / 2)) < 3
    expect(item.locator(".mark")).to_have_text(str(day))


def test_with_no_entry_a_button_leads_to_the_first_one(wall: Page) -> None:
    button(wall, "Ersten Eintrag anlegen").click()

    expect(wall.get_by_label("Name")).to_be_visible()
    expect(wall.get_by_label("Name")).to_be_focused()


def test_an_entry_is_added_changed_ticked_and_deleted(wall: Page) -> None:
    button(wall, "Ersten Eintrag anlegen").click()
    fill_maintenance(wall, "Filter wechseln", "2027-01-12", "Typ G4")

    january = wall.locator(".month").filter(has_text="Januar 2027")
    item = january.locator(".entry").filter(has_text="Filter wechseln")
    stands_on_day(wall, item, 12)
    expect(january.locator(".count")).to_have_text("1")
    expect(button(wall, "Ersten Eintrag anlegen")).to_be_hidden()
    expect(wall.locator("#tiles")).to_contain_text("in 7 Tagen")

    # A fresh page: what the form then holds can only have been filled in from the entry.
    wall.reload()
    item.click()
    expect(wall.locator("#panel")).to_be_visible()
    expect(wall.get_by_label("Name")).to_have_value("Filter wechseln")
    expect(wall.get_by_label("Termin")).to_have_value("2027-01-12")
    expect(wall.get_by_label("Notiz")).to_have_value("Typ G4")
    expect(wall.get_by_label("Alle")).to_have_value("1")
    expect(wall.locator("#panel")).to_contain_text("in 7 Tagen")

    wall.get_by_label("Name").fill("Filter tauschen")
    button(wall, "Speichern").click()
    expect(entry(wall, "Filter tauschen")).to_be_visible()
    expect(wall.locator("#panel")).to_be_hidden()

    entry(wall, "Filter tauschen").click()
    button(wall, "Abhaken").click()
    expect(january.locator(".entry")).to_have_count(0)
    later = wall.locator("#later .entry")
    expect(later).to_contain_text("05.01.2028")
    expect(later).to_contain_text("Filter tauschen")

    wall.locator(".entry").filter(has_text="Filter tauschen").click()
    button(wall, "Löschen").click()
    expect(wall.locator(".entry")).to_have_count(0)
    expect(button(wall, "Ersten Eintrag anlegen")).to_be_visible()


def test_a_date_near_the_month_end_has_its_name_on_the_left(wall: Page) -> None:
    button(wall, "Ersten Eintrag anlegen").click()
    fill_maintenance(wall, "Dachrinne", "2027-01-29")

    item = entry(wall, "Dachrinne")
    stands_on_day(wall, item, 29)
    name, mark = item.locator(".name").bounding_box(), item.locator(".mark").bounding_box()
    assert name is not None and mark is not None
    assert name["x"] < mark["x"]


def test_a_contract_shows_its_deadline_before_saving_and_can_be_cancelled(wall: Page) -> None:
    button(wall, "Ersten Eintrag anlegen").click()
    wall.get_by_label("Art").select_option(label="Kündigung")
    wall.get_by_label("Name").fill("Strom")
    wall.get_by_label("Vertragsende").fill("2027-12-31")
    wall.get_by_label("Kündigungsfrist", exact=True).fill("3")

    expect(wall.locator("#preview")).to_have_text(
        "Kündigen bis 30.09.2027 (Vertragsende 31.12.2027)"
    )
    button(wall, "Speichern").click()
    expect(entry(wall, "Strom")).to_be_visible()
    wall.reload()
    entry(wall, "Strom").click()
    expect(wall.locator("#panel")).to_be_visible()
    expect(wall.get_by_label("Vertragsende")).to_have_value("2027-12-31")
    button(wall, "Gekündigt").click()

    expect(wall.locator(".entry")).to_have_count(0)


def test_escape_closes_the_panel_and_invalid_input_is_told(wall: Page) -> None:
    button(wall, "Ersten Eintrag anlegen").click()
    button(wall, "Speichern").click()
    expect(wall.locator("#message")).to_contain_text("Bitte")

    wall.keyboard.press("Escape")

    expect(wall.locator("#panel")).to_be_hidden()


def test_a_tick_from_elsewhere_appears_on_focus(wall: Page, url: str, tmp_path: Path) -> None:
    button(wall, "Ersten Eintrag anlegen").click()
    fill_maintenance(wall, "Heizung", "2027-01-12")
    expect(entry(wall, "Heizung")).to_be_visible()
    other = wall.context.new_page()
    other.goto(url)
    other.locator("#planner .entry").click()
    button(other, "Löschen").click()
    expect(other.locator(".entry")).to_have_count(0)

    wall.evaluate("window.dispatchEvent(new Event('focus'))")

    expect(wall.locator(".entry")).to_have_count(0)


def test_the_stand_in_gets_the_reminder(wall: Page, tmp_path: Path) -> None:
    button(wall, "Ersten Eintrag anlegen").click()
    fill_maintenance(wall, "Heizung", "2027-01-12")
    expect(entry(wall, "Heizung")).to_be_visible()
    wall.wait_for_load_state("networkidle")

    stored = json.loads((tmp_path / "reminders.json").read_bytes())
    titles = [i["title"] for found in stored["lists"].values() for i in found["items"].values()]

    assert "Heizung – fällig am 12.01.2027" in titles


def test_the_texts_of_the_page_are_german(wall: Page) -> None:
    expect(wall).to_have_title("Was ansteht")
    expect(wall.locator("html")).to_have_attribute("lang", "de")
    button(wall, "Ersten Eintrag anlegen").click()
    fill_maintenance(wall, "Heizung", "2027-01-12")
    for text in ["Wartung", "Prüfung", "Kündigung", "dringend", "überfällig"]:
        expect(wall.locator("#legend")).to_contain_text(text)
    entry(wall, "Heizung").click()
    for name in ["Abhaken", "Speichern", "Löschen", "Schließen"]:
        expect(button(wall, name)).to_be_visible()

    shown = wall.locator("body").inner_text()
    english = r"\b(save|delete|close|cancel|add|new|title|note|date|overdue|soon|days?|month)\b"
    assert not re.findall(english, shown, re.IGNORECASE)
    expect(wall.locator(".month").first).to_contain_text("Januar 2027")
