"""Shared fixtures, helpers and steps for the BDD scenarios in ``tests/features``."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
from collections.abc import Coroutine, Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest
import respx
from openai import AsyncOpenAI
from pytest_bdd import parsers, then, when

from prharness import PullRequestEvent
from prharness.config import Settings
from prharness.review.github import GitHubClient
from tests.test_code_review import GH, OPENAI

REPO = f"{GH}/repos/octo-org/octo-repo"
BASE = "1111111111111111111111111111111111111111"
HEAD = "2222222222222222222222222222222222222222"
EARLIER = "a" * 40


def run(coro: Coroutine[Any, Any, Any]) -> Any:
    return asyncio.run(coro)


def chat(*, content: str | None = None, calls: tuple[tuple[str, str], ...] = ()) -> httpx.Response:
    """An OpenAI chat completion with raw (possibly malformed) tool-call arguments."""
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if calls:
        message["tool_calls"] = [
            {"id": f"call_{i}", "type": "function", "function": {"name": name, "arguments": args}}
            for i, (name, args) in enumerate(calls)
        ]
    choice = {"index": 0, "finish_reason": "tool_calls" if calls else "stop", "message": message}
    return httpx.Response(
        200,
        json={
            "id": "c",
            "object": "chat.completion",
            "created": 0,
            "model": "test-model",
            "choices": [choice],
        },
    )


def submit(tool: str, review: dict[str, Any]) -> httpx.Response:
    return chat(calls=((tool, json.dumps(review)),))


def user_prompt(route: respx.Route, call: int = 0) -> str:
    return json.loads(route.calls[call].request.content)["messages"][1]["content"]


def posted(route: respx.Route) -> dict[str, Any]:
    return json.loads(route.calls.last.request.content)


def github_client(http: httpx.AsyncClient | None = None) -> GitHubClient:
    return GitHubClient("gh-token", GH, client=http)


def openai_client(http: httpx.AsyncClient | None = None) -> AsyncOpenAI:
    return AsyncOpenAI(api_key="sk-test", base_url=OPENAI, http_client=http or httpx.AsyncClient())


def pr_event(payload: dict[str, Any], action: str) -> PullRequestEvent:
    payload["action"] = action
    return PullRequestEvent.from_payload(payload, f"bdd-{action}")


def mock_push_history(
    router: respx.MockRouter, header: str, *, pr_diff: str, push_diff: str, reviewed: str = EARLIER
) -> None:
    """GitHub state for a push to a PR that ``bot`` reviewed at commit ``reviewed``."""
    router.get(f"{REPO}/pulls/42").mock(return_value=httpx.Response(200, text=pr_diff))
    router.get(f"{REPO}/pulls/42/reviews").mock(
        return_value=httpx.Response(
            200,
            json=[
                {"id": 7, "user": {"login": "bot"}, "body": f"{header}\n\nx", "commit_id": reviewed}
            ],
        )
    )
    router.get(f"{REPO}/pulls/42/comments").mock(return_value=httpx.Response(200, json=[]))

    def compare(request: httpx.Request) -> httpx.Response:
        if request.headers["Accept"] == "application/vnd.github.diff":
            return httpx.Response(200, text=push_diff)
        return httpx.Response(200, json={"status": "ahead"})

    router.get(f"{REPO}/compare/{reviewed}...{HEAD}").mock(side_effect=compare)


@pytest.fixture
def ctx() -> dict[str, Any]:
    return {}


@pytest.fixture
def router() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as mock:
        yield mock


@pytest.fixture
def review_settings(settings: Settings) -> Settings:
    settings.github_api_url = GH
    settings.openai_model = "test-model"
    settings.security_model = "test-model"
    return settings


@pytest.fixture
def reviews(router: respx.MockRouter, ctx: dict[str, Any]) -> respx.Route:
    ctx["reviews"] = router.post(f"{REPO}/pulls/42/reviews").mock(
        return_value=httpx.Response(200, json={"id": 1})
    )
    return ctx["reviews"]


@pytest.fixture
def llm(router: respx.MockRouter, ctx: dict[str, Any]) -> respx.Route:
    ctx["llm"] = router.post(f"{OPENAI}/chat/completions")
    return ctx["llm"]


@then("the model was not called")
def model_not_called(llm: respx.Route) -> None:
    assert not llm.called


@then("no review was posted")
def no_review_posted(reviews: respx.Route) -> None:
    assert not reviews.called


@then("a review was posted")
def review_posted(reviews: respx.Route) -> None:
    assert reviews.call_count == 1


@then(parsers.parse('the posted review says "{text}"'))
def posted_review_says(reviews: respx.Route, text: str) -> None:
    assert text in posted(reviews)["body"]


SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def load_script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"bdd_script_{name}", SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@when(parsers.parse('I run "{command}"'))
def run_script(
    ctx: dict[str, Any],
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    command: str,
) -> None:
    script, *args = command.split()
    monkeypatch.chdir(tmp_path)  # keep a developer's .env out of the run
    monkeypatch.setattr(sys, "argv", [script, *args])
    ctx["exit"] = load_script(script.removesuffix(".py")).main()
    captured = capsys.readouterr()
    ctx["out"], ctx["err"] = captured.out, captured.err


@then(parsers.parse("it exits with code {code:d}"))
def exits_with(ctx: dict[str, Any], code: int) -> None:
    assert ctx["exit"] == code, ctx["err"]


@then(parsers.parse('it prints "{text}"'))
def prints(ctx: dict[str, Any], text: str) -> None:
    assert text in ctx["out"]


@then(parsers.parse('it reports "{text}"'))
def reports(ctx: dict[str, Any], text: str) -> None:
    assert text in ctx["err"]


@when(parsers.parse('the handler reviews a "{action}" event'))
def handler_reviews(
    ctx: dict[str, Any],
    sample_payload: dict[str, Any],
    llm: respx.Route,
    reviews: respx.Route,
    action: str,
) -> None:
    run(ctx["handler"].handle(pr_event(sample_payload, action)))
