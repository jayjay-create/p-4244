---
runner: make
all: check
---

<!-- devloop: 0.242.0 508737215 -->
# Checks

| Class | Per-file | Whole | Files | Duration | Blocking | Status |
|---|---|---|---|---|---|---|
| format | fmt-file | fmt | **/*.py, *.py, haushalt/static/** | <1s | yes | filled |
| lint | lint-file | lint | **/*.py, *.py, haushalt/static/** | <1s | yes | filled |
| types | - | types | **/*.py, *.py | 1s | yes | filled |
| unit | test-file | test-unit | haushalt/**/*.py, tests/**/*.py | 1s | yes | filled |
| integration | - | test-integration | - | 2s | yes | filled |
| end-to-end | - | test-e2e | - | 4s | yes | filled |
| secrets | - | scan-secrets | - | <1s | yes | filled |
| dependencies | - | scan-deps | - | 1s | no | filled |
| code-security | - | scan-code | - | 2s | no | filled |

## Running a single test

make test-one NAME=<test name>

## What these checks do not cover

- The Swift helper against real Apple Reminders: opt-in on the Mac, never on GitHub.
- The install script's effect on the Mac, launchd and the iPhone.
- `dependencies` and `code-security` ask online services, so they report and do not
  block, and do not run in `make check` or on GitHub.
- `secrets` reads the git history, not uncommitted files.

## Services that must be running

make services-up
