"""The real bridge: the Swift helper, run once per call. Nothing else starts it."""

from __future__ import annotations

import json
import logging
import subprocess
from pathlib import Path

from haushalt.bridge import Answer, Request

# A request for access waits for the user to answer the prompt.
TIMEOUT_SECONDS = {"request_access": 300}
DEFAULT_TIMEOUT_SECONDS = 60

log = logging.getLogger(__name__)


class EventKitBridge:
    def __init__(self, helper: Path) -> None:
        self.helper = helper

    def call(self, request: Request) -> Answer:
        try:
            # False positive: a fixed helper path, no shell, `request` is not web input.
            # nosemgrep: python.django.security.injection.command.subprocess-injection.subprocess-injection  # noqa: E501
            result = subprocess.run(
                [str(self.helper)],
                input=json.dumps(request).encode(),
                capture_output=True,
                timeout=TIMEOUT_SECONDS.get(request["op"], DEFAULT_TIMEOUT_SECONDS),
                check=True,
            )
            answer: Answer = json.loads(result.stdout)
            if not isinstance(answer.get("ok"), bool):
                raise ValueError("no answer")
        except (OSError, subprocess.SubprocessError, ValueError, AttributeError) as error:
            log.warning("the Reminders helper failed: %s", error)
            return {"ok": False, "error": "failed"}
        return answer
