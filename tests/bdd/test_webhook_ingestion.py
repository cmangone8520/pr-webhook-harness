from __future__ import annotations

import json
import types
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from openai import AsyncOpenAI
from pytest_bdd import given, parsers, scenarios, then, when

from prharness.config import Settings, get_settings
from prharness.main import app as app_factory
from prharness.main import create_app
from prharness.signature import sign
from tests.bdd.conftest import GH, OPENAI, REPO, posted, submit
from tests.conftest import SECRET, RecordingHandler
from tests.test_code_review import DIFF

scenarios("webhook_ingestion.feature")

T0 = 1000.0


class ClosingRecorder(RecordingHandler):
    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self.closed = 0

    async def aclose(self) -> None:
        self.closed += 1


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    now = [T0]
    monkeypatch.setattr("prharness.main.time", types.SimpleNamespace(monotonic=lambda: now[0]))
    return now


def start(request: pytest.FixtureRequest, ctx: dict[str, Any], app: Any) -> TestClient:
    client = TestClient(app)
    client.__enter__()
    ctx["running"] = True

    def stop() -> None:
        if ctx.pop("running", False):
            client.__exit__(None, None, None)

    request.addfinalizer(stop)
    return client


def headers(body: bytes, delivery: str, *, signed: bool = True) -> dict[str, str]:
    result = {
        "Content-Type": "application/json",
        "X-GitHub-Event": "pull_request",
        "X-GitHub-Delivery": delivery,
    }
    if signed:
        result["X-Hub-Signature-256"] = sign(SECRET, body)
    return result


def body_for(payload: dict[str, Any], action: str) -> bytes:
    return json.dumps({**payload, "action": action}).encode()


@given(parsers.parse('the setting "{name}" is "{value}"'))
def a_setting(settings: Settings, name: str, value: str) -> None:
    setattr(settings, name, value)


@given("the harness is running with a recording handler", target_fixture="client")
def harness_with_recorder(
    request: pytest.FixtureRequest, settings: Settings, ctx: dict[str, Any], clock: list[float]
) -> TestClient:
    ctx["handler"] = ClosingRecorder(settings)
    return start(request, ctx, create_app(settings, handlers=[ctx["handler"]]))


@given(
    "the harness runs the code review handler against mocked GitHub and OpenAI",
    target_fixture="client",
)
def harness_with_code_review(
    request: pytest.FixtureRequest,
    settings: Settings,
    ctx: dict[str, Any],
    router: respx.MockRouter,
    clock: list[float],
    monkeypatch: pytest.MonkeyPatch,
) -> TestClient:
    settings.handlers = "code_review"
    settings.github_token = "gh-token"
    settings.openai_api_key = "sk-test"
    settings.github_api_url = GH
    settings.openai_base_url = OPENAI
    settings.openai_model = "test-model"
    monkeypatch.setattr(
        "prharness.handlers.llm_review.AsyncOpenAI",
        lambda **kwargs: AsyncOpenAI(**kwargs, http_client=httpx.AsyncClient()),
    )
    router.get(f"{REPO}/pulls/42").mock(return_value=httpx.Response(200, text=DIFF))
    ctx["reviews"] = router.post(f"{REPO}/pulls/42/reviews").mock(
        return_value=httpx.Response(200, json={"id": 1})
    )
    return start(request, ctx, create_app(settings))


@given(parsers.parse('the model submits a review with one finding on "{path}" line {line:d}'))
def model_submits_finding(router: respx.MockRouter, path: str, line: int) -> None:
    review = {
        "summary": "One bug.",
        "comments": [
            {"path": path, "line": line, "severity": "high", "category": "bug", "body": "Boom."}
        ],
    }
    router.post(f"{OPENAI}/chat/completions").mock(return_value=submit("submit_review", review))


@given(parsers.parse('the environment sets a webhook secret and HANDLERS "{handlers}"'))
def environment(
    request: pytest.FixtureRequest,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    handlers: str,
) -> None:
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("HANDLERS", handlers)
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    request.addfinalizer(get_settings.cache_clear)


@when(parsers.parse('GitHub delivers a signed "{action}" webhook with delivery id "{delivery}"'))
def deliver(
    client: TestClient, ctx: dict[str, Any], sample_payload: dict, action: str, delivery: str
) -> None:
    body = body_for(sample_payload, action)
    ctx["response"] = client.post("/webhook", content=body, headers=headers(body, delivery))


@when(parsers.parse('GitHub redelivers "{delivery}" {seconds:d} seconds after the first delivery'))
def redeliver(
    client: TestClient,
    ctx: dict[str, Any],
    clock: list[float],
    sample_payload: dict,
    delivery: str,
    seconds: int,
) -> None:
    clock[0] = T0 + seconds
    deliver(client, ctx, sample_payload, "opened", delivery)


@when(parsers.parse("a {size:d}-byte body is streamed without a Content-Length header"))
def stream_body(client: TestClient, ctx: dict[str, Any], size: int) -> None:
    body = b"x" * size
    ctx["response"] = client.post(
        "/webhook", content=iter([body]), headers=headers(body, "too-big")
    )


@when(parsers.parse('a webhook with delivery id "{delivery}" arrives without a signature'))
def unsigned(client: TestClient, ctx: dict[str, Any], sample_payload: dict, delivery: str) -> None:
    body = body_for(sample_payload, "opened")
    ctx["response"] = client.post(
        "/webhook", content=body, headers=headers(body, delivery, signed=False)
    )


@when("the harness shuts down")
def shut_down(client: TestClient, ctx: dict[str, Any]) -> None:
    ctx.pop("running")
    client.__exit__(None, None, None)


@when("uvicorn calls the prharness.main:app factory", target_fixture="client")
def uvicorn_factory(request: pytest.FixtureRequest, ctx: dict[str, Any]) -> TestClient:
    return start(request, ctx, app_factory())


@then(parsers.parse("the response status is {status:d}"))
def response_status(ctx: dict[str, Any], status: int) -> None:
    assert ctx["response"].status_code == status, ctx["response"].text


@then(parsers.parse('the response says "{text}"'))
def response_says(ctx: dict[str, Any], text: str) -> None:
    assert text in ctx["response"].text


@then(parsers.parse('the response lists the handlers "{names}"'))
def response_lists(ctx: dict[str, Any], names: str) -> None:
    assert ctx["response"].json()["handlers"] == names.split(",")


@then(parsers.re(r"the recording handler received (?P<count>\d+) events?"))
def recorded(ctx: dict[str, Any], count: str) -> None:
    assert len(ctx["handler"].events) == int(count)


@then(
    parsers.parse('exactly one review was posted, with an inline comment on "{path}" line {line:d}')
)
def one_review(ctx: dict[str, Any], path: str, line: int) -> None:
    assert ctx["reviews"].call_count == 1
    review = posted(ctx["reviews"])
    assert [(c["path"], c["line"]) for c in review["comments"]] == [(path, line)]


@then("the recording handler was closed once")
def closed_once(ctx: dict[str, Any]) -> None:
    assert ctx["handler"].closed == 1


@then(parsers.parse('GET /health returns status "{status}"'))
def health(client: TestClient, status: str) -> None:
    assert client.get("/health").json() == {"status": status}
