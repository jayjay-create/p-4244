"""The page in a real browser, against the stand-in for Reminders kept in a file."""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from conftest import FixedClock, household
from playwright.sync_api import Dialog, Locator, Page, expect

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


def answering(page: Page, yes: bool) -> list[str]:
    """Answer every question of the page from now on, and note what was asked."""
    asked: list[str] = []

    def answer(dialog: Dialog) -> None:
        asked.append(dialog.message)
        if yes:
            dialog.accept()
        else:
            dialog.dismiss()

    page.on("dialog", answer)
    return asked


def add_contract(page: Page, title: str = "Strom") -> None:
    button(page, "Ersten Eintrag anlegen").click()
    page.get_by_label("Art").select_option(label="Kündigung")
    page.get_by_label("Name").fill(title)
    page.get_by_label("Vertragsende").fill("2027-12-31")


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
    answering(wall, yes=True)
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
    answering(wall, yes=True)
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
    answering(other, yes=True)
    other.locator("#planner .entry").click()
    button(other, "Löschen").click()
    expect(other.locator(".entry")).to_have_count(0)

    wall.evaluate("window.dispatchEvent(new Event('focus'))")

    expect(wall.locator(".entry")).to_have_count(0)


def test_the_stand_in_gets_the_reminder(wall: Page, tmp_path: Path) -> None:
    button(wall, "Ersten Eintrag anlegen").click()
    fill_maintenance(wall, "Heizung", "2027-01-12")
    expect(entry(wall, "Heizung")).to_be_visible()

    # They are written after the page has its answer, so this waits for them.
    titles: list[str] = []
    path = tmp_path / "reminders.json"
    for _ in range(200):
        stored = json.loads(path.read_bytes()) if path.exists() else {"lists": {}}
        titles = [i["title"] for found in stored["lists"].values() for i in found["items"].values()]
        if "Heizung – fällig am 12.01.2027" in titles:
            break
        wall.wait_for_timeout(25)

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


def test_only_the_one_day_of_an_entry_is_filled(wall: Page) -> None:
    button(wall, "Ersten Eintrag anlegen").click()
    fill_maintenance(wall, "Heizung", "2027-01-12")
    item = entry(wall, "Heizung")
    expect(item).to_be_visible()

    paint = "e => [getComputedStyle(e).backgroundColor, getComputedStyle(e).boxShadow]"
    nothing = ["rgba(0, 0, 0, 0)", "none"]
    assert item.evaluate(paint) == nothing
    assert item.locator(".name").evaluate(paint) == nothing
    fill, strip = item.locator(".mark").evaluate(paint)
    assert fill == "rgb(242, 179, 61)"  # urgent
    assert "rgb(95, 158, 143)" in strip  # maintenance
    day, mark = wall.locator("#days span").first, item.locator(".mark")
    day_box, mark_box = day.bounding_box(), mark.bounding_box()
    assert day_box is not None and mark_box is not None
    assert abs(day_box["width"] - mark_box["width"]) < 2


def test_an_old_overdue_date_shows_itself_and_not_the_first_of_the_month(wall: Page) -> None:
    button(wall, "Ersten Eintrag anlegen").click()
    fill_maintenance(wall, "Heizung", "2026-11-03")

    first_row = wall.locator(".month").first
    expect(first_row.locator(".entry .mark")).to_have_text("03.11.")
    mark = first_row.locator(".entry .mark")
    assert mark.evaluate("e => e.scrollWidth <= e.clientWidth")


def test_the_line_of_today_does_not_cross_the_day_number(wall: Page) -> None:
    button(wall, "Ersten Eintrag anlegen").click()
    fill_maintenance(wall, "Heizung", "2027-01-05")
    expect(entry(wall, "Heizung")).to_be_visible()

    on_top = (
        entry(wall, "Heizung")
        .locator(".mark")
        .evaluate(
            """mark => {
          document.querySelector(".today").style.pointerEvents = "auto";
          const box = mark.getBoundingClientRect();
          const found = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
          return found.className;
        }"""
        )
    )

    assert on_top == "mark"


def test_the_form_holds_every_field_of_a_saved_entry(wall: Page) -> None:
    button(wall, "Ersten Eintrag anlegen").click()
    wall.get_by_label("Name").fill("Heizung")
    wall.get_by_label("Termin").fill("2027-02-01")
    wall.get_by_label("Alle").fill("3")
    wall.get_by_label("Einheit", exact=True).select_option("months")
    wall.get_by_label("Zählweise").select_option("fixed")
    wall.get_by_label("Erste Erinnerung").fill("10")
    button(wall, "Speichern").click()
    button(wall, "Neuer Eintrag").click()
    wall.get_by_label("Art").select_option(label="Kündigung")
    wall.get_by_label("Name").fill("Strom")
    wall.get_by_label("Vertragsende").fill("2027-12-31")
    wall.get_by_label("Kündigungsfrist", exact=True).fill("2")
    wall.get_by_label("Einheit der Frist").select_option("weeks")
    wall.get_by_label("Verlängert sich um").fill("2")
    wall.get_by_label("Einheit der Verlängerung").select_option("years")
    wall.get_by_label("Erste Erinnerung").fill("30")
    button(wall, "Speichern").click()
    expect(entry(wall, "Strom")).to_be_visible()

    wall.reload()
    entry(wall, "Heizung").click()
    for label, value in [("Alle", "3"), ("Zählweise", "fixed"), ("Erste Erinnerung", "10")]:
        expect(wall.get_by_label(label)).to_have_value(value)
    expect(wall.get_by_label("Einheit", exact=True)).to_have_value("months")
    button(wall, "Schließen").click()
    entry(wall, "Strom").click()
    for label, value in [
        ("Einheit der Frist", "weeks"),
        ("Verlängert sich um", "2"),
        ("Einheit der Verlängerung", "years"),
        ("Erste Erinnerung", "30"),
    ]:
        expect(wall.get_by_label(label)).to_have_value(value)
    expect(wall.get_by_label("Kündigungsfrist", exact=True)).to_have_value("2")


def test_the_preview_of_a_ticked_contract_shows_the_open_date(wall: Page) -> None:
    add_contract(wall)
    button(wall, "Speichern").click()
    entry(wall, "Strom").click()
    button(wall, "Abhaken").click()

    wall.locator("#later .entry").click()

    expect(wall.locator("#preview")).to_have_text(
        "Kündigen bis 30.09.2028 (Vertragsende 31.12.2028)"
    )


def test_saving_a_form_from_before_a_tick_elsewhere_keeps_the_new_date(
    wall: Page, url: str
) -> None:
    button(wall, "Ersten Eintrag anlegen").click()
    fill_maintenance(wall, "Heizung", "2027-01-12")
    entry(wall, "Heizung").click()
    expect(wall.get_by_label("Termin")).to_have_value("2027-01-12")
    other = wall.context.new_page()
    other.goto(url)
    other.locator("#planner .entry").click()
    button(other, "Abhaken").click()
    expect(other.locator("#panel")).to_be_hidden()

    wall.get_by_label("Name").fill("Kessel")
    button(wall, "Speichern").click()

    # One year after the day of the tick, and not the 12.01.2027 the form still shows.
    moved = wall.locator("#later .entry")
    expect(moved).to_contain_text("05.01.2028")
    expect(moved).to_contain_text("Kessel")


@pytest.mark.parametrize(
    ("label", "typed"),
    [("Verlängert sich um", "e"), ("Verlängert sich um", ""), ("Erste Erinnerung", "e")],
    ids=["renewal unreadable", "renewal emptied", "lead unreadable"],
)
def test_a_number_that_cannot_be_read_is_told_and_nothing_saved(
    wall: Page, label: str, typed: str
) -> None:
    add_contract(wall)
    wall.get_by_label(label).fill("")
    wall.get_by_label(label).press_sequentially(typed)

    button(wall, "Speichern").click()

    expect(wall.locator("#message")).to_contain_text("ganze Zahl")
    expect(wall.locator(".entry")).to_have_count(0)


@pytest.mark.parametrize("leave", ["Abhaken", "Schließen", "Escape", "another entry", "new"])
def test_typed_input_is_not_thrown_away_unasked(wall: Page, leave: str) -> None:
    button(wall, "Ersten Eintrag anlegen").click()
    fill_maintenance(wall, "Heizung", "2027-01-12")
    button(wall, "Neuer Eintrag").click()
    fill_maintenance(wall, "Filter", "2027-01-20")
    expect(entry(wall, "Filter")).to_be_visible()
    entry(wall, "Heizung").click()
    wall.get_by_label("Notiz").fill("Ventil prüfen")
    asked = answering(wall, yes=False)

    if leave == "Escape":
        wall.keyboard.press("Escape")
    elif leave == "another entry":
        entry(wall, "Filter").click()
    elif leave == "new":
        button(wall, "Neuer Eintrag").press("Enter")  # the panel lies over it for a mouse
    else:
        button(wall, leave).click()
    wall.wait_for_timeout(200)

    assert len(asked) == 1 and "gehen verloren" in asked[0]
    expect(wall.get_by_label("Notiz")).to_have_value("Ventil prüfen")
    expect(wall.locator(".month").first.locator(".entry")).to_have_count(2)


@pytest.mark.parametrize(("name", "kind"), [("Löschen", "maintenance"), ("Gekündigt", "contract")])
def test_deleting_and_cancelling_ask_first(wall: Page, name: str, kind: str) -> None:
    if kind == "contract":
        add_contract(wall)
        button(wall, "Speichern").click()
    else:
        button(wall, "Ersten Eintrag anlegen").click()
        fill_maintenance(wall, "Strom", "2027-01-12")
    entry(wall, "Strom").click()
    asked = answering(wall, yes=False)

    button(wall, name).click()
    wall.wait_for_timeout(200)

    assert len(asked) == 1 and "Strom" in asked[0]
    expect(wall.locator(".entry")).to_have_count(1)


def test_a_double_click_on_save_adds_one_entry(wall: Page) -> None:
    button(wall, "Ersten Eintrag anlegen").click()
    wall.get_by_label("Name").fill("Heizung")
    wall.get_by_label("Termin").fill("2027-01-12")

    button(wall, "Speichern").dblclick()
    wall.wait_for_load_state("networkidle")
    wall.wait_for_timeout(300)
    wall.reload()

    expect(wall.locator("#planner .entry")).to_have_count(1)


def test_long_words_do_not_widen_the_page(wall: Page) -> None:
    button(wall, "Ersten Eintrag anlegen").click()
    fill_maintenance(wall, "x" * 190, "2027-01-12")
    expect(wall.locator("#tiles button")).to_have_count(1)
    wider = "e => e.scrollWidth - e.clientWidth"

    assert wall.locator("html").evaluate(wider) <= 0
    wall.locator("#tiles button").click()
    expect(wall.locator("#panel")).to_be_visible()
    assert wall.locator("#panel").evaluate(wider) <= 0


def test_saving_that_ends_a_contract_asks_first(wall: Page) -> None:
    add_contract(wall)
    button(wall, "Speichern").click()
    entry(wall, "Strom").click()
    button(wall, "Abhaken").click()
    wall.locator("#later .entry").click()
    wall.get_by_label("Name").fill("Gas")
    wall.get_by_label("Verlängert sich um").fill("0")
    asked: list[str] = []

    def no(dialog: Dialog) -> None:
        asked.append(dialog.message)
        dialog.dismiss()

    wall.once("dialog", no)
    button(wall, "Speichern").click()
    wall.wait_for_timeout(300)

    assert len(asked) == 1 and "verschwindet" in asked[0]
    expect(wall.locator("#later .entry")).to_contain_text("Strom")
    expect(wall.get_by_label("Name")).to_have_value("Gas")
    wall.once("dialog", lambda dialog: dialog.accept())
    button(wall, "Speichern").click()
    expect(wall.locator(".entry")).to_have_count(0)


def test_a_tick_that_ends_a_contract_asks_first(wall: Page) -> None:
    add_contract(wall)
    wall.get_by_label("Verlängert sich um").fill("0")
    button(wall, "Speichern").click()
    entry(wall, "Strom").click()
    asked: list[str] = []

    def no(dialog: Dialog) -> None:
        asked.append(dialog.message)
        dialog.dismiss()

    wall.once("dialog", no)
    button(wall, "Abhaken").click()
    wall.wait_for_timeout(300)

    assert len(asked) == 1 and "verschwindet" in asked[0]
    expect(wall.locator(".entry")).to_have_count(1)
    wall.once("dialog", lambda dialog: dialog.accept())
    button(wall, "Abhaken").click()
    expect(wall.locator(".entry")).to_have_count(0)
