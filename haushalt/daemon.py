"""The background process launchd keeps running: the page and the reminder loop."""

from __future__ import annotations

import argparse
import logging
import threading
from datetime import datetime, timedelta
from pathlib import Path

from haushalt.bridge_eventkit import EventKitBridge
from haushalt.household import Household
from haushalt.ownlist import OwnList, RemindersError
from haushalt.store import Backup, Store
from haushalt.web import make_server

INTERVAL = timedelta(minutes=5)
PORT = 8642
PROJECT = Path(__file__).resolve().parent.parent
HELPER = PROJECT / "build" / "haushalt-reminders"

log = logging.getLogger(__name__)


class Background:
    def __init__(
        self, household: Household, reminders: OwnList, port: int, slice_seconds: float = 1.0
    ) -> None:
        self.household = household
        self.reminders = reminders
        self.slice_seconds = slice_seconds
        self._wake = threading.Event()
        self._stopped = threading.Event()
        self.server = make_server(household, port, self._wake.set)
        self.port = self.server.server_port
        self._threads = [
            threading.Thread(target=self.server.serve_forever, args=(0.1,)),
            # A daemon thread: a request for access may wait for the user for minutes.
            threading.Thread(target=self._remind, daemon=True),
        ]

    def start(self) -> None:
        for thread in self._threads:
            thread.start()

    def stop(self) -> None:
        self._stopped.set()
        self._wake.set()
        self.server.shutdown()
        self.server.server_close()
        for thread in self._threads:
            thread.join()

    def wait(self) -> None:
        self._threads[0].join()

    def _remind(self) -> None:
        try:
            self.reminders.request_access()
        except RemindersError as error:
            # The run that follows finds the same and tells the page.
            log.warning("no access to Reminders: %s", error.code)
        while not self._stopped.is_set():
            self._wake.clear()
            self.household.run()
            self._sleep()

    def _sleep(self) -> None:
        """Until a write on the page, or the interval has passed on the clock. It waits in short
        slices: a long wait would not count the time the Mac was asleep."""
        clock = self.household.clock
        started = clock.now()
        while not self._wake.wait(self.slice_seconds):
            # A clock set back ends the wait as well.
            if not started <= clock.now() < started + INTERVAL:
                return


class SystemClock:
    def now(self) -> datetime:
        return datetime.now()


def data_folder(home: Path) -> Path:
    return home / "Library" / "Application Support" / "haushalt"


def icloud_folder(home: Path) -> Path:
    return home / "Library" / "Mobile Documents" / "com~apple~CloudDocs"


def main() -> None:
    parser = argparse.ArgumentParser(prog="haushalt.daemon", description=__doc__)
    parser.add_argument("--port", type=int, default=PORT)
    port = parser.parse_args().port

    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    reminders = OwnList(EventKitBridge(HELPER))
    store = Store(data_folder(Path.home()) / "data.json")
    backup = Backup(icloud_folder(Path.home()))
    background = Background(Household(store, reminders, backup, SystemClock()), reminders, port)
    background.start()
    background.wait()


if __name__ == "__main__":
    main()
