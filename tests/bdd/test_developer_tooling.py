from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
import respx
from pytest_bdd import given, parsers, scenarios, then, when

from prharness.config import Settings
from prharness.dispatcher import Dispatcher
from prharness.registry import build_handlers
from prharness.signature import sign
from tests.bdd.conftest import pr_event, run

scenarios("developer_tooling.feature")

COMMENTS = "https://api.github.com/repos/octo-org/octo-repo/issues/42/comments"


@given(parsers.parse('GITHUB_WEBHOOK_SECRET is "{secret}"'))
def webhook_secret(settings: Settings, monkeypatch: pytest.MonkeyPatch, secret: str) -> None:
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", secret)


@given(parsers.parse('a harness at "{url}" answers {status:d}'))
def harness(ctx: dict[str, Any], router: respx.MockRouter, url: str, status: int) -> None:
    ctx["harness"] = router.post(url).mock(return_value=httpx.Response(status, json={}))


@given(parsers.parse('HANDLERS is "{handlers}" and GITHUB_TOKEN is set'))
def handlers_configured(
    settings: Settings, ctx: dict[str, Any], monkeypatch: pytest.MonkeyPatch, handlers: str
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "gh-token")
    settings.handlers = handlers
    ctx["handlers"] = build_handlers(settings)


@given("GitHub accepts issue comments")
def accepts_comments(ctx: dict[str, Any], router: respx.MockRouter) -> None:
    ctx["comments"] = router.post(COMMENTS).mock(return_value=httpx.Response(201, json={}))


@when(parsers.parse('the configured handlers process a "{action}" event'))
def process(ctx: dict[str, Any], sample_payload: dict, action: str) -> None:
    dispatcher = Dispatcher(ctx["handlers"], timeout_seconds=5)
    ctx["results"] = run(dispatcher.dispatch(pr_event(sample_payload, action)))


@then(parsers.parse('the harness received a "{event}" event signed with "{secret}"'))
def harness_received(ctx: dict[str, Any], event: str, secret: str) -> None:
    request = ctx["harness"].calls.last.request
    assert request.headers["X-GitHub-Event"] == event
    assert request.headers["X-Hub-Signature-256"] == sign(secret, request.content)
    assert json.loads(request.content)["action"] == "opened"


@then("every handler succeeded")
def all_ok(ctx: dict[str, Any]) -> None:
    assert [(r.handler, r.ok) for r in ctx["results"]] == [("log", True), ("comment", True)]


@then(parsers.parse('GitHub received the comment "{body}" on "{target}"'))
def comment_posted(ctx: dict[str, Any], body: str, target: str) -> None:
    request = ctx["comments"].calls.last.request
    assert request.url == COMMENTS and target == "octo-org/octo-repo#42"
    assert request.headers["Authorization"] == "Bearer gh-token"
    assert json.loads(request.content) == {"body": body}


@then(parsers.parse('only "{name}" ran'))
def only_ran(ctx: dict[str, Any], name: str) -> None:
    assert [r.handler for r in ctx["results"]] == [name]


@then("no comment was posted")
def no_comment(ctx: dict[str, Any]) -> None:
    assert not ctx["comments"].called
