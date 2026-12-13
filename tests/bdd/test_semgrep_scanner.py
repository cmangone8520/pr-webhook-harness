from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from pytest_bdd import given, parsers, scenarios, then, when

from prharness.review.scanners import SemgrepScanner
from tests.bdd.conftest import run

scenarios("semgrep_scanner.feature")

SCRIPT = """\
#!{python}
import json, pathlib, sys, time
pathlib.Path({marker!r}).write_text(" ".join(sys.argv[1:]))
{body}
"""


def fake_semgrep(ctx: dict[str, Any], tmp_path: Path, body: str) -> None:
    marker = tmp_path / "semgrep-args"
    script = tmp_path / "fake-semgrep"
    script.write_text(SCRIPT.format(python=sys.executable, marker=str(marker), body=body))
    script.chmod(0o755)
    ctx["binary"], ctx["marker"] = str(script), marker


@given("Semgrep is not installed")
def not_installed(ctx: dict[str, Any]) -> None:
    ctx["binary"] = "prharness-missing-semgrep"


@given("a fake Semgrep that reports nothing")
def reports_nothing(ctx: dict[str, Any], tmp_path: Path) -> None:
    fake_semgrep(ctx, tmp_path, "print(json.dumps({'results': []}))")


@given("a fake Semgrep that hangs")
def hangs(ctx: dict[str, Any], tmp_path: Path) -> None:
    fake_semgrep(ctx, tmp_path, "time.sleep(60)")


@given(parsers.parse('a fake Semgrep that exits with code {code:d} printing "{stderr}"'))
def crashes(ctx: dict[str, Any], tmp_path: Path, code: int, stderr: str) -> None:
    fake_semgrep(ctx, tmp_path, f"sys.stderr.write({stderr!r})\nsys.exit({code})")


@given(parsers.parse('a fake Semgrep that reports "{rule}" on "{path}" line {line:d}'))
def reports(ctx: dict[str, Any], tmp_path: Path, rule: str, path: str, line: int) -> None:
    result = {"check_id": rule, "path": path, "start": {"line": line},
              "extra": {"severity": "ERROR", "message": "bad", "metadata": {}}}  # fmt: skip
    output = json.dumps({"results": [result]})
    fake_semgrep(ctx, tmp_path, f"print({output!r})\nsys.exit(1)")


@given(parsers.parse("a scan timeout of {seconds:g} seconds"))
def scan_timeout(ctx: dict[str, Any], seconds: float) -> None:
    ctx["timeout"] = seconds


def scan(ctx: dict[str, Any], files: dict[str, str]) -> None:
    scanner = SemgrepScanner(ctx["binary"], "p/test", ctx.get("timeout", 30))
    try:
        ctx["findings"] = run(scanner.scan(files))
    except Exception as exc:  # noqa: BLE001 - the scenario asserts on the type
        ctx["error"] = exc


@when(parsers.parse('the scanner scans "{path}"'))
def scans_path(ctx: dict[str, Any], path: str) -> None:
    scan(ctx, {path: "import os\n"})


@when("the scanner scans no files")
def scans_nothing(ctx: dict[str, Any]) -> None:
    scan(ctx, {})


@then(parsers.re(r'the scan fails with "(?P<kind>[^"]+)"$'))
def fails_with(ctx: dict[str, Any], kind: str) -> None:
    assert type(ctx["error"]).__name__ == kind


@then(parsers.re(r'the scan fails with "(?P<kind>[^"]+)" saying "(?P<text>[^"]+)"'))
def fails_saying(ctx: dict[str, Any], kind: str, text: str) -> None:
    assert type(ctx["error"]).__name__ == kind and str(ctx["error"]) == text


@then("the scan returns no findings")
def no_findings(ctx: dict[str, Any]) -> None:
    assert ctx["findings"] == []


@then("Semgrep was not started")
def not_started(ctx: dict[str, Any]) -> None:
    assert not ctx["marker"].exists()


@then(parsers.parse('the scan returns "{rule}" on "{path}" line {line:d}'))
def returns_finding(ctx: dict[str, Any], rule: str, path: str, line: int) -> None:
    assert [(f.rule, f.path, f.line) for f in ctx["findings"]] == [(rule, path, line)]


@then(parsers.parse('Semgrep was run with "{flag}" on "{path}"'))
def run_with(ctx: dict[str, Any], flag: str, path: str) -> None:
    args = ctx["marker"].read_text()
    assert flag in args and args.endswith(f"-- {path}")
