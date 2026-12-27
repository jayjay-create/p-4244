"""The page and its HTTP interface, on this Mac only."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from haushalt.household import Household, NotFound
from haushalt.plan import Cancellation, Draft, Inspection, Invalid, Maintenance, Span
from haushalt.store import Unreadable, draft_to_json

HOST = "127.0.0.1"
CUSTOM_HEADER = "X-Haushalt"
MOST_BYTES = 64 * 1024
STATIC = Path(__file__).parent / "static"
FILES = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}
ENTRY = re.compile(r"/api/entries/([A-Za-z0-9_]+)")
CANCEL = re.compile(r"/api/entries/([A-Za-z0-9_]+)/cancel")

log = logging.getLogger(__name__)


def _text(value: dict[str, Any], name: str) -> str:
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
            _text(value, "title"),
            _text(value, "note"),
            _date(value, "contract_end"),
            _span(value, "notice"),
            renewal,
            **extra,
        )
    if kind not in ("maintenance", "inspection"):
        raise Invalid("kind", "Bitte die Art des Eintrags wählen.")
    repeat = Maintenance if kind == "maintenance" else Inspection
    return repeat(
        _text(value, "title"),
        _text(value, "note"),
        _date(value, "first_due"),
        _span(value, "every"),
        _text(value, "mode"),
        **extra,
    )


def make_server(
    household: Household, port: int, changed: Callable[[], None]
) -> ThreadingHTTPServer:
    """A server on the loopback address. ``changed`` is called after a write."""

    class Handler(BaseHTTPRequestHandler):
        timeout = 30

        def log_message(self, format: str, *args: Any) -> None:
            log.debug(format, *args)

        def do_GET(self) -> None:
            self._answer("GET")

        def do_POST(self) -> None:
            self._answer("POST")

        def do_PUT(self) -> None:
            self._answer("PUT")

        def do_DELETE(self) -> None:
            self._answer("DELETE")

        def _refused(self, method: str) -> bool:
            # Another site open in the same browser must not write, nor read by rebinding a name.
            expected = f"{HOST}:{server.server_port}"
            if self.headers.get_all("Host") != [expected]:
                return True
            if method == "GET":
                return False
            return (
                self.headers.get_content_type() != "application/json"
                or self.headers.get("Content-Type") is None
                or self.headers.get(CUSTOM_HEADER) is None
                or self.headers.get("Origin") != f"http://{expected}"
            )

        def _send(self, status: int, content: bytes, kind: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'self'")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(content)

        def _json(self, status: int, value: Any) -> None:
            self._send(status, json.dumps(value).encode(), "application/json")

        def _body(self) -> Any:
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 <= length <= MOST_BYTES:
                    raise ValueError(length)
                content = self.rfile.read(length)
                return json.loads(content) if content else None
            except ValueError, RecursionError:
                raise Invalid("body", "Die Anfrage ist nicht lesbar.") from None

        def _answer(self, method: str) -> None:
            if self._refused(method):
                self._json(403, {"message": "Diese Anfrage wird nicht angenommen."})
                return
            if method == "GET" and self.path in FILES:
                name, kind = FILES[self.path]
                self._send(200, (STATIC / name).read_bytes(), kind)
                return
            try:
                result = self._route(method)
            except Invalid as error:
                self._json(400, {"field": error.field, "message": error.message})
            except NotFound:
                self._json(404, {"message": "Diesen Eintrag gibt es nicht mehr."})
            except Unreadable:
                self._json(409, {"message": "Die Datendatei kann nicht gelesen werden."})
            except Exception:
                log.exception("request failed")
                self._json(500, {"message": "Das hat nicht geklappt."})
            else:
                if result is None:
                    self._json(404, {"message": "Unbekannte Adresse."})
                    return
                self._json(200, result)
                if method != "GET" and self.path != "/api/preview":
                    changed()

        def _route(self, method: str) -> Any:
            path = self.path
            if method == "GET" and path == "/api/wall":
                return household.wall()
            if match := ENTRY.fullmatch(path):
                if method == "GET":
                    return draft_to_json(household.entry(match[1]))
                if method == "PUT":
                    return household.change(match[1], draft_from_json(self._body()))
                if method == "DELETE":
                    return household.delete(match[1])
            if method != "POST":
                return None
            if match := CANCEL.fullmatch(path):
                return household.cancel(match[1])
            if path == "/api/entries":
                return household.add(draft_from_json(self._body()))
            if path == "/api/preview":
                return household.preview(draft_from_json(self._body()))
            if path == "/api/tick":
                ref = self._body()
                if not isinstance(ref, dict):
                    raise Invalid("ref", "Die Anfrage ist nicht lesbar.")
                return household.tick((_text(ref, "entry"), _text(ref, "key")))
            return None

    server = ThreadingHTTPServer((HOST, port), Handler)
    return server
