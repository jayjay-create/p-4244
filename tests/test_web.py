from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from http.client import HTTPConnection
from pathlib import Path
from typing import Any

import pytest
from conftest import FixedClock, items

from haushalt.bridge import FakeBridge
from haushalt.household import Household
from haushalt.web import make_server

MAINTENANCE = {
    "kind": "maintenance",
    "title": "Filter wechseln",
    "note": "Typ G4",
    "first_due": "2027-01-10",
    "every": {"n": 6, "unit": "months"},
    "mode": "after_completion",
    "lead_days": 7,
}
CANCELLATION = {
    "kind": "cancellation",
    "title": "Strom",
    "note": "",
    "contract_end": "2027-12-31",
    "notice": {"n": 3, "unit": "months"},
    "renewal": None,
    "lead_days": 42,
}


class Client:
    def __init__(self, port: int) -> None:
        self.port = port
        self.woken = 0

    def request(
        self,
        method: str,
        path: str,
        body: Any = None,
        headers: dict[str, str | None] | None = None,
    ) -> tuple[int, Any]:
        sent: dict[str, str | None] = {"Host": f"127.0.0.1:{self.port}"}
        if method != "GET":
            sent |= {
                "Content-Type": "application/json",
                "X-Haushalt": "1",
                "Origin": f"http://127.0.0.1:{self.port}",
            }
        sent |= headers or {}
        connection = HTTPConnection("127.0.0.1", self.port, timeout=5)
        connection.putrequest(method, path, skip_host=True)
        payload = b"" if body is None else json.dumps(body).encode()
        for name, value in sent.items():
            if value is not None:
                connection.putheader(name, value)
        if method != "GET":
            connection.putheader("Content-Length", str(len(payload)))
        connection.endheaders(payload if method != "GET" else None)
        response = connection.getresponse()
        content = response.read()
        connection.close()
        if response.headers.get_content_type() == "application/json":
            return response.status, json.loads(content)
        return response.status, content.decode()


@pytest.fixture
def client(home: Household) -> Iterator[Client]:
    woken: list[None] = []
    server = make_server(home, 0, lambda: woken.append(None))
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    result = Client(server.server_port)
    result.woken_calls = woken  # type: ignore[attr-defined]
    yield result
    server.shutdown()
    server.server_close()
    thread.join()


def test_the_server_listens_on_the_loopback_address_only(home: Household) -> None:
    server = make_server(home, 0, lambda: None)
    try:
        assert server.socket.getsockname()[0] == "127.0.0.1"
    finally:
        server.server_close()


@pytest.mark.parametrize("draft", [MAINTENANCE, CANCELLATION])
def test_an_entry_is_returned_as_it_was_saved(client: Client, draft: dict[str, Any]) -> None:
    status, wall = client.request("POST", "/api/entries", draft)
    assert status == 200
    entry_id = items(wall)[0]["ref"]["entry"]

    assert client.request("GET", f"/api/entries/{entry_id}") == (200, draft)


def test_the_routes(client: Client) -> None:
    _, wall = client.request("POST", "/api/entries", MAINTENANCE)
    ref = items(wall)[0]["ref"]
    path = f"/api/entries/{ref['entry']}"

    status, wall = client.request("POST", "/api/tick", ref)
    assert (status, items(wall)[0]["due"]) == (200, "2027-07-05")
    status, wall = client.request("PUT", path, {**MAINTENANCE, "title": "Neu"})
    assert (status, items(wall)[0]["title"]) == (200, "Neu")
    status, preview = client.request("POST", "/api/preview", CANCELLATION)
    assert (status, preview["due"]) == (200, "2027-09-30")
    status, wall = client.request("DELETE", path)
    assert (status, items(wall)) == (200, [])
    _, wall = client.request("POST", "/api/entries", CANCELLATION)
    status, wall = client.request("POST", f"/api/entries/{items(wall)[0]['ref']['entry']}/cancel")
    assert (status, items(wall)) == (200, [])
    assert client.request("GET", "/api/wall")[1]["empty"] is False


def test_a_missing_lead_time_takes_the_default(client: Client) -> None:
    _, wall = client.request("POST", "/api/entries", {**CANCELLATION, "lead_days": None})

    _, entry = client.request("GET", f"/api/entries/{items(wall)[0]['ref']['entry']}")

    assert entry["lead_days"] == 42


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ([], "kind"),
        ({**MAINTENANCE, "kind": "birthday"}, "kind"),
        ({**MAINTENANCE, "title": 7}, "title"),
        ({**MAINTENANCE, "first_due": "morgen"}, "first_due"),
        ({**MAINTENANCE, "every": {"n": "6", "unit": "months"}}, "every"),
        ({**MAINTENANCE, "lead_days": True}, "lead_days"),
        ({**CANCELLATION, "notice": None}, "notice"),
    ],
)
def test_invalid_input_is_answered_with_the_field(client: Client, body: Any, field: str) -> None:
    status, answer = client.request("POST", "/api/entries", body)

    assert (status, answer["field"]) == (400, field)
    assert answer["message"]
    assert client.request("GET", "/api/wall")[1]["empty"] is True


def test_an_unknown_entry_is_not_found(client: Client) -> None:
    assert client.request("GET", "/api/entries/e_nothing")[0] == 404


def test_a_write_wakes_the_background_run(client: Client) -> None:
    client.request("GET", "/api/wall")
    client.request("POST", "/api/preview", CANCELLATION)
    assert client.woken_calls == []  # type: ignore[attr-defined]

    client.request("POST", "/api/entries", MAINTENANCE)

    # The server wakes after it has answered, so this waits for it.
    for _ in range(500):
        if client.woken_calls:  # type: ignore[attr-defined]
            break
        time.sleep(0.01)
    assert len(client.woken_calls) == 1  # type: ignore[attr-defined]


REFUSED = [
    ("Content-Type", None),
    ("Content-Type", "text/plain"),
    ("X-Haushalt", None),
    ("Origin", None),
    ("Origin", "http://evil.example"),
    ("Origin", "null"),
    ("Host", "evil.example"),
    ("Host", None),
]


@pytest.mark.parametrize(("header", "value"), REFUSED)
def test_a_write_from_elsewhere_is_refused_and_changes_nothing(
    client: Client, tmp_path: Path, header: str, value: str | None
) -> None:
    _, wall = client.request("POST", "/api/entries", MAINTENANCE)
    client.request("POST", "/api/entries", CANCELLATION)
    ref = items(wall)[0]["ref"]
    path = f"/api/entries/{ref['entry']}"
    before = (tmp_path / "data" / "data.json").read_bytes()

    for method, route, body in [
        ("POST", "/api/tick", ref),
        ("POST", "/api/entries", MAINTENANCE),
        ("PUT", path, {**MAINTENANCE, "title": "Neu"}),
        ("POST", f"{path}/cancel", None),
        ("DELETE", path, None),
        ("POST", "/api/preview", CANCELLATION),
    ]:
        assert client.request(method, route, body, {header: value})[0] == 403, route

    assert (tmp_path / "data" / "data.json").read_bytes() == before


@pytest.mark.parametrize("route", ["/", "/api/wall", "/app.js", "/api/entries/e_x"])
def test_reading_under_another_host_is_refused(client: Client, route: str) -> None:
    host = f"evil.example:{client.port}"

    assert client.request("GET", route, headers={"Host": host})[0] == 403


def test_the_page_is_served(client: Client) -> None:
    status, page = client.request("GET", "/")

    assert status == 200
    assert "Was ansteht" in page
    assert client.request("GET", "/../household.py")[0] == 404


RENEWING = {**CANCELLATION, "renewal": {"n": 12, "unit": "months"}}


def test_saving_a_form_from_before_a_phone_tick_keeps_the_new_date(
    client: Client, home: Household, bridge: FakeBridge
) -> None:
    _, wall = client.request("POST", "/api/entries", MAINTENANCE)
    path = f"/api/entries/{items(wall)[0]['ref']['entry']}"
    home.run()
    mine = next(k for k, v in bridge.all_items().items() if v["title"].startswith("Filter"))
    bridge.tick_by_hand(mine, "2027-01-05")
    home.run()

    changed = {**MAINTENANCE, "title": "Neu", "was": MAINTENANCE}
    _, wall = client.request("PUT", path, changed)

    assert [(i["title"], i["due"]) for i in items(wall)] == [("Neu", "2027-07-05")]


def test_a_date_changed_in_the_form_wins(client: Client) -> None:
    _, wall = client.request("POST", "/api/entries", MAINTENANCE)
    path = f"/api/entries/{items(wall)[0]['ref']['entry']}"

    changed = {**MAINTENANCE, "first_due": "2027-02-01", "was": MAINTENANCE}
    _, wall = client.request("PUT", path, changed)

    assert items(wall)[0]["due"] == "2027-02-01"


@pytest.mark.parametrize("state", ["ticked early", "missed"])
def test_the_preview_of_an_entry_knows_what_was_ticked_and_missed(
    client: Client, clock: FixedClock, state: str
) -> None:
    _, wall = client.request("POST", "/api/entries", RENEWING)
    ref = items(wall)[0]["ref"]
    if state == "ticked early":
        client.request("POST", "/api/tick", ref)
    else:
        clock.set("2027-10-02")

    body = {**RENEWING, "entry": ref["entry"], "was": RENEWING}
    _, preview = client.request("POST", "/api/preview", body)

    assert preview["due"] == "2028-09-30"


def test_no_other_page_may_frame_this_one(client: Client) -> None:
    connection = HTTPConnection("127.0.0.1", client.port, timeout=5)
    connection.request("GET", "/")
    headers = connection.getresponse().headers
    connection.close()

    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    assert headers["X-Frame-Options"] == "DENY"


@pytest.mark.parametrize(
    ("change", "due", "ends"),
    [
        ({"contract_end": "2028-01-01"}, "2028-10-01", False),
        ({"renewal": None}, None, True),
    ],
)
def test_the_preview_of_a_change_after_a_tick(
    client: Client, change: dict[str, Any], due: str | None, ends: bool
) -> None:
    _, wall = client.request("POST", "/api/entries", RENEWING)
    ref = items(wall)[0]["ref"]
    client.request("POST", "/api/tick", ref)

    body = {**RENEWING, **change, "entry": ref["entry"], "was": RENEWING}
    status, preview = client.request("POST", "/api/preview", body)

    assert (status, preview.get("due"), preview.get("ends")) == (200, due, ends)
