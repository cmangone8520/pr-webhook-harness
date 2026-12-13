from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
import respx
from pytest_bdd import given, parsers, scenarios, then, when

from prharness.config import Settings
from prharness.precision import collect_outcomes, pr_outcomes, select_prs
from tests.bdd.conftest import GH, github_client, run
from tests.test_precision import BOT, comment, page, pr_page, thread

scenarios("precision_reporting.feature")

AI_REVIEW = {"databaseId": 1, "body": "## AI code quality review\n\nx", "author": {"login": BOT}}
HUMAN_REVIEW = {"databaseId": 2, "body": "Looks fine", "author": {"login": "alice"}}


def numbers(text: str) -> list[int]:
    return [int(n) for n in text.split(",")]


def mock_graphql(ctx: dict[str, Any], router: respx.MockRouter, *, prs=(), reviews=(), threads=()):
    def answer(request: httpx.Request) -> httpx.Response:
        query = json.loads(request.content)
        if "number" not in query["variables"]:
            nodes = [{"number": n, "updatedAt": "2026-10-20T00:00:00Z"} for n in prs]
            return httpx.Response(200, json=page(nodes, "pullRequests"))
        if "reviewThreads" in query["query"]:
            return httpx.Response(200, json=pr_page(list(threads), "reviewThreads"))
        return httpx.Response(200, json=pr_page(list(reviews), "reviews", state="MERGED"))

    ctx["graphql"] = router.post(f"{GH}/graphql").mock(side_effect=answer)


@given(parsers.parse('the repository\'s PRs are "{prs}"'))
def repository_prs(ctx: dict[str, Any], router: respx.MockRouter, prs: str) -> None:
    mock_graphql(ctx, router, prs=numbers(prs))


@given(parsers.parse("PR {number:d} has only human reviews"))
def human_reviews(ctx: dict[str, Any], router: respx.MockRouter, number: int) -> None:
    mock_graphql(ctx, router, reviews=[HUMAN_REVIEW], threads=[thread()])


@given(parsers.parse("PR {number:d} has an AI review and a review thread with no comments"))
def empty_thread(ctx: dict[str, Any], router: respx.MockRouter, number: int) -> None:
    empty = {"isResolved": False, "isOutdated": False, "path": "a.py", "comments": {"nodes": []}}
    mock_graphql(ctx, router, reviews=[AI_REVIEW], threads=[empty])


@given(parsers.parse("PR {number:d} has one AI comment that was fixed"))
def fixed_comment(ctx: dict[str, Any], router: respx.MockRouter, number: int) -> None:
    mock_graphql(
        ctx,
        router,
        prs=[number],
        reviews=[AI_REVIEW],
        threads=[thread(comment(author=BOT, review=1), outdated=True)],
    )


@given(parsers.parse("PR {bad:d} fails to load and PR {slow:d} loads slowly"))
def failing_pr(ctx: dict[str, Any], bad: int, slow: int) -> None:
    ctx["cancelled"] = []

    class FlakyGitHub:
        async def graphql(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
            if variables["number"] == bad:
                await asyncio.sleep(0.01)
                raise RuntimeError("boom")
            try:
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                ctx["cancelled"].append(variables["number"])
                raise
            raise AssertionError("not cancelled")

    ctx["github"] = FlakyGitHub()


@given("GITHUB_TOKEN is set")
def token_set(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "gh-token")
    monkeypatch.setenv("GITHUB_API_URL", GH)


@when(parsers.parse("up to {limit:d} merged PRs are selected"))
def select(ctx: dict[str, Any], limit: int) -> None:
    async def go() -> list[int]:
        github = github_client()
        try:
            return await select_prs(github, "o/r", states=["merged"], limit=limit)
        finally:
            await github.aclose()

    ctx["selected"] = run(go())


@when(parsers.parse("the outcomes of PR {number:d} are collected"))
def outcomes_of(ctx: dict[str, Any], number: int) -> None:
    async def go() -> list[Any]:
        github = github_client()
        try:
            return await pr_outcomes(github, "o/r", number, BOT)
        finally:
            await github.aclose()

    ctx["outcomes"] = run(go())


@when(parsers.parse("the outcomes of PRs {first:d} and {second:d} are collected"))
def outcomes_of_many(ctx: dict[str, Any], first: int, second: int) -> None:
    try:
        run(collect_outcomes(ctx["github"], "o/r", [first, second], BOT, concurrency=2))
    except RuntimeError as exc:
        ctx["error"] = str(exc)


@then(parsers.parse('the selected PRs are "{prs}"'))
def selected(ctx: dict[str, Any], prs: str) -> None:
    assert ctx["selected"] == numbers(prs)


@then("there are no outcomes")
def no_outcomes(ctx: dict[str, Any]) -> None:
    assert ctx["outcomes"] == []


@then(parsers.re(r"GitHub was queried (?P<count>\d+) times?"))
def queried(ctx: dict[str, Any], count: str) -> None:
    assert ctx["graphql"].call_count == int(count)


@then(parsers.parse('collecting fails with "{message}"'))
def collecting_fails(ctx: dict[str, Any], message: str) -> None:
    assert ctx["error"] == message


@then(parsers.parse("the fetch of PR {number:d} was cancelled"))
def was_cancelled(ctx: dict[str, Any], number: int) -> None:
    assert ctx["cancelled"] == [number]


@then(parsers.parse('it prints 1 JSON record for PR {number:d} with outcome "{outcome}"'))
def json_record(ctx: dict[str, Any], number: int, outcome: str) -> None:
    [record] = json.loads(ctx["out"])
    assert (record["pr"], record["outcome"]) == (number, outcome)
