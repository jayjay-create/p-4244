"""The real bridge, with a script in the helper's place."""

from __future__ import annotations

from pathlib import Path

import pytest

from haushalt.bridge_eventkit import EventKitBridge


@pytest.mark.parametrize(
    "ending", ["""printf '{"ok": false, "error": "failed"}'""", "exit 1"], ids=["answer", "crash"]
)
def test_what_the_helper_says_about_a_failure_is_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, ending: str
) -> None:
    helper = tmp_path / "helper"
    helper.write_text(f"#!/bin/sh\necho 'EKErrorDomain 29' >&2\n{ending}\n")
    helper.chmod(0o700)

    answer = EventKitBridge(helper).call({"op": "fetch", "list": "l"})

    assert answer == {"ok": False, "error": "failed"}
    assert "EKErrorDomain 29" in caplog.text
