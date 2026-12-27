"""What the Swift helper and its stand-in both refuse.

Against the real helper this is opt-in and on the Mac only, as it writes to Reminders:

    HAUSHALT_REMINDERS_TEST=1 uv run pytest tests/test_helper.py

It works in two new lists named ``haushalt-test …`` and removes its reminders again. The helper
cannot remove a list, so the two empty lists are yours to delete.
"""

from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path
from typing import Any

import pytest

from haushalt.bridge import Bridge, FakeBridge
from haushalt.bridge_eventkit import EventKitBridge
from install import build_helper

ON_REQUEST = pytest.mark.skipif(
    sys.platform != "darwin" or os.environ.get("HAUSHALT_REMINDERS_TEST") != "1",
    reason="writes to Apple Reminders: Mac only, with HAUSHALT_REMINDERS_TEST=1",
)


@pytest.fixture(params=["stand-in", pytest.param("helper", marks=ON_REQUEST)])
def bridge(request: pytest.FixtureRequest, tmp_path: Path) -> Bridge:
    if request.param == "stand-in":
        return FakeBridge()
    helper = tmp_path / "haushalt-reminders"
    build_helper(helper)
    real = EventKitBridge(helper)
    assert real.call({"op": "request_access"}) == {"ok": True}
    return real


def new_list(bridge: Bridge) -> str:
    title = f"haushalt-test {secrets.token_hex(3)}"
    return str(bridge.call({"op": "ensure_list", "list": None, "title": title})["list"])


def test_a_change_or_removal_is_refused_where_list_or_marker_does_not_match(
    bridge: Bridge,
) -> None:
    own, other = new_list(bridge), new_list(bridge)
    marker = f"haushalt-tool://r/r_{secrets.token_hex(8)}"
    content: dict[str, Any] = {"title": "vorher", "notes": marker, "due": "2031-01-10T09:00"}
    saved = bridge.call({"op": "save", "list": own, "item": None, "marker": marker, **content})
    item = saved["item"]

    try:
        for wrong in ({"list": other, "marker": marker}, {"list": own, "marker": f"{marker}0"}):
            target = {**wrong, "item": item}
            for request in (
                {"op": "save", **content, "title": "nachher"},
                {"op": "save", "completed": True},
                {"op": "remove"},
            ):
                answer = bridge.call({**request, **target})
                assert answer == {"ok": False, "error": "refused"}, (wrong, request)

        (found,) = bridge.call({"op": "fetch", "list": own})["items"]
        assert (found["title"], found["completed"]) == ("vorher", None)
    finally:
        removal = {"op": "remove", "list": own, "item": item, "marker": marker}
        removed = bridge.call(removal)

    assert removed == {"ok": True}
    assert bridge.call({"op": "fetch", "list": own})["items"] == []
