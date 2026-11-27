#!/usr/bin/env python3
"""Pre-commit check for a Jetson custom integration repo: what CI would fail on, before the push.

Canonical copy: jetsoncontrols/deployment tools/integration-precommit/ (`install.sh <repo>` copies
it into a repo, with its git hook and Claude Code session hook). Edit it THERE and re-install, so
every repo runs the same checks.

Why (2026-11-27): 79 failed GitHub Actions runs in two weeks, each one an email, all from commits
that never ran CI's checks locally: ruff lint/format (`ruff check` / `ruff format --check`, the
step before pytest, so a stray blank line failed the whole Test workflow) and hassfest's
translation rules (no `<tag>`-like text, no URLs in strings.json; HA tightened them in 2026.11,
failing four repos on push and on the daily schedule).

Checks, all from the repo root:
  1. every ruff command the repo's own .github/workflows run, exactly as written (so this never
     drifts from CI), with the local `ruff`;
  2. every JSON file parses (two repos' Lint workflows check this);
  3. strings.json + translations/*.json against hassfest's value rules (`validate_translation_value`
     in home-assistant/core script/hassfest/translations.py, `string_with_no_html` in
     helpers/config_validation.py);
  4. once those pass, every pytest command the workflows run, in the repo's `.venv` (Python 3.14
     from pyenv + requirements_test.txt: CI's versions). A clone without a .venv skips this with a
     note; ruff also comes from the .venv when there is one.

  python3 scripts/precommit.py          check (the git hook runs this; exit 1 = commit refused)
  python3 scripts/precommit.py --fix    let ruff fix and format what it can, then check
"""

from __future__ import annotations

import json
import re
import shlex
import shutil
import string
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# hassfest's rules, copied verbatim (home-assistant/core, 2026-11).
RE_HTML = re.compile(r"<[a-z].*?>", re.IGNORECASE)
RE_URL = re.compile(
    r"(((ftp|ftps|scp|http|https|mqtt|mqtts|socket|socks5):\/\/|www\.)"
    r"[a-z0-9]+([\-\.]{1}[a-z0-9]+)*\.[a-z]{2,5}(:[0-9]{1,5})?(\/.*)?)",
    re.IGNORECASE,
)
RE_PLACEHOLDER_IN_SINGLE_QUOTES = re.compile(r"'{\w+}'")
RE_COMBINED_REFERENCE = re.compile(r"(.+\[%)|(%\].+)")
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".ruff_cache", ".pytest_cache"}


def ruff_commands() -> list[list[str]]:
    """The ruff commands in the repo's workflows, as CI runs them (`pipx run ruff` -> `ruff`)."""
    seen: list[list[str]] = []
    wf = ROOT / ".github" / "workflows"
    for path in sorted(wf.glob("*.y*ml")) if wf.is_dir() else []:
        for raw in path.read_text().splitlines():
            line = raw.split(" #", 1)[0].strip()
            line = re.sub(r"^(-\s*)?run:\s*", "", line)
            m = re.search(r"(?:pipx run |python -m )?(ruff (?:check|format)\b.*)$", line)
            if not m:
                continue
            cmd = shlex.split(m.group(1))
            if cmd not in seen:
                seen.append(cmd)
    return seen


def fix_command(cmd: list[str]) -> list[str] | None:
    """The fixing form of a check command (None when it has none)."""
    if cmd[:2] == ["ruff", "format"]:
        return [a for a in cmd if a not in ("--check", "--diff")]
    if cmd[:2] == ["ruff", "check"]:
        return [*cmd, "--fix"]
    return None


def check_ruff(fix: bool) -> list[str]:
    cmds = ruff_commands()
    if not cmds:
        return []
    # The repo's own .venv (Python 3.14 + requirements_test.txt, CI's versions) first, so the
    # formatter is the same release CI runs; else whatever ruff is on the PATH.
    venv_ruff = ROOT / ".venv" / "bin" / "ruff"
    ruff = str(venv_ruff) if venv_ruff.exists() else shutil.which("ruff")
    if not ruff:
        return ["ruff is not installed: `pip install ruff` (CI runs " + " / ".join(" ".join(c) for c in cmds) + ")"]
    problems = []
    if fix:
        # check --fix first (it may leave code to format), then format
        for cmd in sorted(cmds, key=lambda c: c[1] != "check"):
            fc = fix_command(cmd)
            if fc:
                subprocess.run([ruff, *fc[1:]], cwd=ROOT, check=False)
    for cmd in cmds:
        r = subprocess.run([ruff, *cmd[1:]], cwd=ROOT, capture_output=True, text=True)
        if r.returncode != 0:
            out = (r.stdout + r.stderr).strip()
            problems.append(f"`{' '.join(cmd)}` failed (CI runs it):\n{out}")
    return problems


def pytest_commands() -> list[list[str]]:
    """The pytest commands in the repo's workflows (`pytest tests/ -q`, `python -m pytest -q`)."""
    seen: list[list[str]] = []
    wf = ROOT / ".github" / "workflows"
    for path in sorted(wf.glob("*.y*ml")) if wf.is_dir() else []:
        for raw in path.read_text().splitlines():
            line = raw.split(" #", 1)[0].strip()
            line = re.sub(r"^(-\s*)?run:\s*", "", line)
            m = re.match(r"(?:python -m )?(pytest\b.*)$", line)
            if m:
                cmd = shlex.split(m.group(1))
                if cmd not in seen:
                    seen.append(cmd)
    return seen


def check_pytest() -> tuple[list[str], str | None]:
    """CI's pytest, in the repo's .venv (Python 3.14 + requirements_test.txt); skipped without one."""
    cmds = pytest_commands()
    if not cmds:
        return [], None
    venv_pytest = ROOT / ".venv" / "bin" / "pytest"
    if not venv_pytest.exists():
        return [], (
            "pytest skipped: no .venv (make one: ~/.pyenv/versions/3.14.10/bin/python -m venv "
            ".venv && .venv/bin/pip install -r requirements_test.txt)"
        )
    problems = []
    for cmd in cmds:
        r = subprocess.run(
            [str(venv_pytest), *cmd[1:], "-p", "no:cacheprovider"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        if r.returncode != 0:
            tail = "\n".join((r.stdout + r.stderr).strip().splitlines()[-40:])
            problems.append(f"`{' '.join(cmd)}` failed (CI runs it):\n{tail}")
    return problems, None


def check_json() -> list[str]:
    problems = []
    for path in ROOT.rglob("*.json"):
        if SKIP_DIRS.intersection(path.relative_to(ROOT).parts):
            continue
        try:
            json.loads(path.read_text())
        except (ValueError, UnicodeDecodeError) as err:
            problems.append(f"{path.relative_to(ROOT)}: not valid JSON ({err})")
    return problems


def value_problem(value: str, key_path: str) -> str | None:
    """hassfest's `validate_translation_value`, in its order; None when the value passes."""
    if RE_HTML.search(value):
        return "contains HTML (anything like <word>; write it another way, e.g. TOKEN or {token})"
    if RE_PLACEHOLDER_IN_SINGLE_QUOTES.search(value):
        return "has a placeholder inside single quotes"
    try:
        for _, field, _, _ in string.Formatter().parse(value):
            if field and not field.isidentifier():
                return f"placeholder {{{field}}} is not a valid identifier"
    except ValueError as err:
        return f"has a stray brace ({err}); use {{name}} placeholders only"
    if RE_COMBINED_REFERENCE.search(value):
        return "combines a translation reference with other text"
    if value != value.strip():
        return "has leading or trailing spaces"
    url_ok = re.match(r"preview_features\.[^.]+\.description$", key_path)
    if not url_ok and RE_URL.search(value):
        return "contains a URL (use a description placeholder instead)"
    return None


def walk(node, path: str = ""):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from walk(v, f"{path}.{k}" if path else str(k))
    elif isinstance(node, str):
        yield path, node


def check_translations() -> list[str]:
    problems = []
    files = sorted(ROOT.glob("custom_components/*/strings.json")) + sorted(
        ROOT.glob("custom_components/*/translations/*.json")
    )
    for path in files:
        try:
            data = json.loads(path.read_text())
        except ValueError:
            continue  # reported by check_json
        for key_path, value in walk(data):
            why = value_problem(value, key_path)
            if why:
                problems.append(f"{path.relative_to(ROOT)} at {key_path}: {why}\n    {value[:160]!r}")
    return problems


def main() -> int:
    fix = "--fix" in sys.argv[1:]
    problems = check_ruff(fix) + check_json() + check_translations()
    if not problems:  # tests only once the cheap checks pass
        test_problems, note = check_pytest()
        problems += test_problems
        if note:
            print(f"pre-commit: {note}", file=sys.stderr)
    if not problems:
        return 0
    print("pre-commit: CI would fail this commit:\n", file=sys.stderr)
    for p in problems:
        print(f"- {p}\n", file=sys.stderr)
    print(
        "Fix it (`python3 scripts/precommit.py --fix` handles ruff), stage it, and commit again.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
