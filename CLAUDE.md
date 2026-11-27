# CLAUDE.md

Guidance for Claude Code when working in this repo.

## ha-hacs-token-manager — notes

- [notes](docs/notes.md) — HA integration that lets the Marketplace (HA 2026.11+) and HACS (older HA) install private GitHub repos across the fleet; created 2026-07-21, current v0.3.0. Tests (stdlib, no HA): `python3 -m unittest discover -s tests`. Per-site deployment status is deliberately NOT tracked here — read it off the site's `binary_sensor.hacs_private_token_manager_private_repo_access`.

## Before a release: profile it

Every release that changes how this integration runs (update or push paths, coordinators, entity creation or fan-out, polling, timers, new I/O) is profiled on a real HA system before the fleet updates: HA's `profiler` for 2 minutes with asyncio debug on, then the deployment repo's `tools/host/ha_profile_report.py` inside the HA container. No event-loop stall over 100 ms and no "Detected blocking call" may be blamed on this integration (the report exits `2`), call counts must scale with changes rather than with entity count, and the before/after numbers go in the release commit. Unit tests do not catch this: ha-monitoring 0.41.0 passed all of them while stalling Oak Forest's event loop every 3-4 s. Procedure, pass bar and traps: the deployment repo's `homeassistant/standards/integration-profiling.md`.

## Pre-commit check

`.githooks/pre-commit` runs `scripts/precommit.py` and refuses a commit CI would fail: every ruff command this repo's workflows run, exactly as written; every JSON file parses; strings.json and translations against hassfest's rules (no `<word>`-like text, no URLs); once those pass, every pytest command CI runs, in this clone's `.venv` (`~/.pyenv/versions/3.14.10/bin/python -m venv .venv && .venv/bin/pip install -r requirements_test.txt`, or the Python this repo's CI uses; without a .venv tests are skipped with a note). `python3 scripts/precommit.py --fix` fixes what ruff can. Never commit with `--no-verify`. Claude Code's session hook (`.claude/settings.json`) turns the git hook on in each clone. The canonical copy lives in jetsoncontrols/deployment `tools/integration-precommit/`: change it there and re-run its `install.sh`.
