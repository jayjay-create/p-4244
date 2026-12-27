"""The install script, with a throwaway home and stand-ins for every program it starts."""

from __future__ import annotations

import plistlib
import socket
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from conftest import FixedClock, household

import install
from haushalt.bridge import FakeBridge
from haushalt.web import make_server


class Mac:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.calls: list[list[str]] = []
        self.failing: str | None = None

    def run(self, command: list[str], **options: Any) -> subprocess.CompletedProcess[bytes]:
        self.calls.append(command)
        if command[0] == "swiftc":
            out = Path(command[command.index("-o") + 1])
            out.write_text("half a helper" if self.failing else "helper")
        if command[0] == self.failing:
            raise subprocess.CalledProcessError(1, command)
        return subprocess.CompletedProcess(command, 0)

    def stopped_the_tool(self) -> bool:
        return any(command[:2] == ["launchctl", "bootout"] for command in self.calls)

    def install(self, *arguments: str) -> None:
        self.calls.clear()
        sys.argv = ["install.py", *arguments]
        install.main()

    def port(self) -> int:
        plist = self.folder / "Library" / "LaunchAgents" / "local.haushalt.plist"
        return int(plistlib.loads(plist.read_bytes())["ProgramArguments"][-1])


@pytest.fixture
def mac(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Mac:
    result = Mac(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(sys, "argv", [])
    monkeypatch.setattr(subprocess, "run", result.run)
    monkeypatch.setattr(install, "HELPER", tmp_path / "build" / "helper")
    monkeypatch.setattr(install, "SHORTCUT", tmp_path / "Was ansteht.webloc")
    monkeypatch.setattr(install, "EventKitBridge", lambda helper: FakeBridge())
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    return result


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@pytest.fixture
def taken() -> Iterator[int]:
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        yield int(other.getsockname()[1])


@pytest.mark.parametrize("between", [[], [["--stop"]]], ids=["again", "after a stop"])
def test_a_port_once_chosen_is_kept(mac: Mac, between: list[list[str]]) -> None:
    port = free_port()
    mac.install("--port", str(port))
    for arguments in between:
        mac.install(*arguments)

    mac.install()

    assert mac.port() == port


@pytest.mark.parametrize("program", ["swiftc", "codesign"])
def test_a_failed_build_leaves_the_tool_and_its_helper_alone(mac: Mac, program: str) -> None:
    mac.install("--port", str(free_port()))
    mac.failing = program

    with pytest.raises(subprocess.CalledProcessError):
        mac.install()

    assert not mac.stopped_the_tool()
    assert (mac.folder / "build" / "helper").read_text() == "helper"


def test_a_taken_port_leaves_the_tool_alone(mac: Mac, taken: int) -> None:
    mac.install("--port", str(free_port()))

    with pytest.raises(SystemExit):
        mac.install("--port", str(taken))

    assert not mac.stopped_the_tool()


def test_the_port_the_running_tool_holds_is_no_obstacle(mac: Mac, tmp_path: Path) -> None:
    server = make_server(household(tmp_path, FakeBridge(), FixedClock()), 0, lambda: None)
    thread = threading.Thread(target=server.serve_forever, args=(0.01,))
    mac.install("--port", str(free_port()))
    plist = tmp_path / "Library" / "LaunchAgents" / "local.haushalt.plist"
    agent = plistlib.loads(plist.read_bytes())
    agent["ProgramArguments"][-1] = str(server.server_port)
    plist.write_bytes(plistlib.dumps(agent))
    thread.start()

    try:
        mac.install()
    finally:
        server.shutdown()
        server.server_close()
        thread.join()

    assert mac.port() == server.server_port
