"""Set the tool up on this Mac and start it, or with --stop end it."""

from __future__ import annotations

import argparse
import os
import plistlib
import socket
import subprocess
import sys
import time
from pathlib import Path

from haushalt.bridge_eventkit import EventKitBridge
from haushalt.daemon import HELPER, PORT, PROJECT, data_folder
from haushalt.ownlist import OwnList, RemindersError
from haushalt.web import HOST

LABEL = "local.haushalt"
SHORTCUT = PROJECT / "Was ansteht.webloc"
SOURCES = PROJECT / "helper"
ATTEMPTS = 5


def build_helper(out: Path) -> None:
    """Compile the Swift helper and sign it. macOS shows the text in Info.plist when it asks."""
    out.parent.mkdir(parents=True, exist_ok=True)
    embed = ["-sectcreate", "__TEXT", "__info_plist", str(SOURCES / "Info.plist")]
    linker = [part for argument in embed for part in ("-Xlinker", argument)]
    source = str(SOURCES / "reminders.swift")
    subprocess.run(["swiftc", "-O", source, "-o", str(out), *linker], check=True)
    identifier = f"{LABEL}.reminders"
    subprocess.run(
        ["codesign", "--force", "--sign", "-", "--identifier", identifier, str(out)], check=True
    )


def stop_agent() -> None:
    # Fails where nothing runs, which is what is wanted anyway.
    target = f"gui/{os.getuid()}/{LABEL}"
    subprocess.run(["launchctl", "bootout", target], check=False, capture_output=True)


def start_agent(plist: Path) -> None:
    command = ["launchctl", "bootstrap", f"gui/{os.getuid()}", str(plist)]
    # Right after a stop launchd may still be busy with the old one.
    for _ in range(ATTEMPTS - 1):
        if subprocess.run(command, check=False, capture_output=True).returncode == 0:
            return
        time.sleep(1)
    subprocess.run(command, check=True)


def port_is_free(port: int) -> bool:
    for _ in range(ATTEMPTS):
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind((HOST, port))
                return True
            except OSError:
                time.sleep(1)
    return False


def main() -> None:
    parser = argparse.ArgumentParser(prog="install.py", description=__doc__)
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--stop", action="store_true", help="das Werkzeug beenden")
    arguments = parser.parse_args()
    if sys.platform != "darwin":
        sys.exit("Das Werkzeug läuft nur auf dem Mac.")

    home = Path.home()
    plist = home / "Library" / "LaunchAgents" / f"{LABEL}.plist"
    stop_agent()
    if arguments.stop:
        plist.unlink(missing_ok=True)
        SHORTCUT.unlink(missing_ok=True)
        print(f"Das Werkzeug ist beendet. Deine Daten bleiben in {data_folder(home)}.")
        return

    if not port_is_free(arguments.port):
        sys.exit(f"Der Port {arguments.port} ist belegt. Bitte mit --port einen anderen wählen.")
    print("Das Hilfsprogramm für die Erinnerungen wird gebaut …")
    build_helper(HELPER)
    print("Bitte den Zugriff auf Erinnerungen erlauben, falls der Mac danach fragt.")
    try:
        OwnList(EventKitBridge(HELPER)).request_access()
    except RemindersError:
        print(
            "Kein Zugriff auf Erinnerungen. Erlauben unter Systemeinstellungen → "
            "Datenschutz & Sicherheit → Erinnerungen."
        )

    data = data_folder(home)
    data.mkdir(parents=True, exist_ok=True)
    agent = {
        "Label": LABEL,
        "ProgramArguments": [
            sys.executable,
            "-m",
            "haushalt.daemon",
            "--port",
            str(arguments.port),
        ],
        "WorkingDirectory": str(PROJECT),
        "RunAtLoad": True,
        "KeepAlive": True,
        "StandardErrorPath": str(data / "log.txt"),
    }
    plist.parent.mkdir(parents=True, exist_ok=True)
    plist.write_bytes(plistlib.dumps(agent))
    address = f"http://{HOST}:{arguments.port}/"
    SHORTCUT.write_bytes(plistlib.dumps({"URL": address}))
    start_agent(plist)
    print(f"Das Werkzeug läuft. Zum Öffnen „{SHORTCUT.name}“ doppelklicken ({address}).")


if __name__ == "__main__":
    main()
