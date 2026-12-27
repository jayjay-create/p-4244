.PHONY: check

check:
	@plan=$$(tr -d '\r' < docs/agents/checks.md | awk -F'|' 'NF >= 8 { if (!seen++) next; for (i = 2; i <= 8; i++) gsub(/^[ \t`]+|[ \t`]+$$/, "", $$i); if ($$2 ~ /^[-:]+$$/) next; if ($$8 !~ /^(filled$$|skipped \((state|user)\):)/) print "empty", $$2; else if ($$7 == "yes" && $$8 == "filled" && $$4 != "-" && $$4 != "") print "run", $$4; else print "off", $$2 }'); \
	if [ -z "$$plan" ]; then echo "check: docs/agents/checks.md holds no row of the check table"; exit 1; fi; \
	undecided=$$(printf '%s\n' "$$plan" | awk '$$1 == "empty" { printf "%s ", $$2 }'); \
	if [ -n "$$undecided" ]; then \
	  files=$$(git ls-files --cached --others --exclude-standard) || files=unreadable; \
	  if printf '%s\n' "$$files" | grep -v -E '\.md$$|^LICENSE[^/]*$$|^\.gitignore$$|^\.gitattributes$$|^\.editorconfig$$|^\.claude/|^\.github/workflows/checks\.yml$$|^(GNUm|[Mm])akefile$$' | grep -q .; then \
	    echo "check: this project holds code, and these check classes are not decided yet: $$undecided"; \
	    echo "check: run /devloop:setup-checks on this branch, which decides them"; \
	    exit 1; \
	  fi; \
	  echo "check: nothing to check yet, this project holds no code"; \
	  exit 0; \
	fi; \
	red=; \
	for target in $$(printf '%s\n' "$$plan" | awk '$$1 == "run" { print $$2 }'); do \
	  $(MAKE) "$$target" || red="$$red $$target"; \
	done; \
	if [ -n "$$red" ]; then echo "check: red:$$red"; exit 1; fi

UNIT_SKIP = test_page test_web test_daemon test_bridge test_helper
INTEGRATION = tests/test_bridge.py tests/test_web.py tests/test_daemon.py tests/test_helper.py

.PHONY: fmt fmt-file fmt-write

fmt:
	uv run ruff format --check .
	npx --no-install biome format

fmt-file:
	@test -n "$(FILE)" || { echo "fmt-file: FILE=<path> is missing"; exit 1; }
	@case "$(FILE)" in *.py) uv run ruff format --check "$(FILE)";; *) npx --no-install biome format --no-errors-on-unmatched "$(FILE)";; esac

fmt-write:
	uv run ruff format .
	npx --no-install biome format --write

.PHONY: lint lint-file types

lint:
	uv run ruff check .
	npx --no-install biome lint

lint-file:
	@test -n "$(FILE)" || { echo "lint-file: FILE=<path> is missing"; exit 1; }
	@case "$(FILE)" in *.py) uv run ruff check "$(FILE)";; *) npx --no-install biome lint --no-errors-on-unmatched "$(FILE)";; esac

types:
	uv run mypy

.PHONY: test-unit test-file test-integration test-e2e test-one

test-unit:
	uv run pytest -q $(UNIT_SKIP:%=--ignore=tests/%.py)

test-file:
	@test -n "$(FILE)" || { echo "test-file: FILE=<path> is missing"; exit 1; }
	@case "$(FILE)" in tests/test_*.py) uv run pytest -q "$(FILE)";; *) $(MAKE) test-unit;; esac

test-integration:
	uv run pytest -q $(INTEGRATION)

test-e2e:
	uv run pytest -q tests/test_page.py

test-one:
	@test -n "$(NAME)" || { echo "test-one: NAME=<test name> is missing"; exit 1; }
	uv run pytest -q -k "$(NAME)"

.PHONY: scan-secrets scan-deps scan-code

scan-secrets:
	gitleaks git --no-banner --redact .

scan-deps:
	osv-scanner scan source -r .

scan-code:
	uv run semgrep scan --config p/python --config p/javascript --metrics=off --error haushalt install.py helper

.PHONY: services-up

services-up:
	@echo "services-up: no service has to run"
