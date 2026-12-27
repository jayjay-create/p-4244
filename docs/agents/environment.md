<!-- devloop: 0.242.0 508737215 -->
# Environment

macOS, Python 3.14 (no third-party packages at runtime), Apple's `swiftc` and
`codesign`, `uv` for the development tools and `npm` for Biome. No run costs money.

## What to pull after a change

    uv sync
    npm ci

## Commands

    uv run pytest                  # unit, integration and browser tests
    uv run ruff check .
    uv run ruff format --check .
    uv run mypy
    npx --no-install biome check   # the page's code

`HAUSHALT_REMINDERS_TEST=1 uv run pytest tests/test_helper.py` runs the Swift
helper against Apple Reminders. It asks for access and leaves two empty lists
named `haushalt-test …`, so it is run only on the person's wish.

## Processes and ports

One process, `python3.14 -m haushalt.daemon [--port 8642]`, run from the project
folder: it serves the page on 127.0.0.1 and runs the reminder loop. It needs the
helper `build/haushalt-reminders` and uses the person's real data folder and
Reminders, so it is not started for trying things out. Tests use temporary
folders and a stand-in for Reminders.

`python3.14 install.py` builds the helper, asks for access to Reminders, writes
`~/Library/LaunchAgents/local.haushalt.plist` and `Was ansteht.webloc` and
starts the launchd agent `local.haushalt`; `--stop` ends it. Run it again after a
change. Data: `~/Library/Application Support/haushalt/`, copied to iCloud Drive.
No service has to run for the checks.

## Installed outside the project

- Chromium for the browser tests, `uv run playwright install chromium`, in
  `~/Library/Caches/ms-playwright`.

## Language

language: German
language-recorded: 2026-12-27
