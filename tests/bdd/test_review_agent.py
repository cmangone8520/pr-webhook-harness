from __future__ import annotations

import json
from typing import Any

import httpx
import respx
from pytest_bdd import given, parsers, scenarios, then, when

from prharness.review.agent import ReviewAgent
from tests.bdd.conftest import chat, openai_client, pr_event, run, submit
from tests.test_code_review import DIFF, OPENAI

scenarios("review_agent.feature")

PROSE = chat(content="Looks fine to me.")


def responses(ctx: dict[str, Any]) -> list[httpx.Response]:
    return ctx.setdefault("responses", [])


@given("the model replies in prose first")
def prose_first(ctx: dict[str, Any]) -> None:
    responses(ctx).append(PROSE)


@given("the model always replies in prose")
def always_prose(ctx: dict[str, Any]) -> None:
    ctx["always"] = PROSE


@given(parsers.parse('the model first calls the tool "{tool}" with arguments "{raw}"'))
def calls_tool(ctx: dict[str, Any], tool: str, raw: str) -> None:
    responses(ctx).append(chat(calls=((tool, raw),)))


@given(parsers.parse('the model then submits a review with summary "{summary}"'))
def then_submits(ctx: dict[str, Any], summary: str) -> None:
    responses(ctx).append(submit("submit_review", {"summary": summary, "comments": []}))


@given("the model submits these findings")
def submits_findings(ctx: dict[str, Any], datatable: list[list[str]]) -> None:
    header, *rows = datatable
    comments = [{k: v for k, v in zip(header, row, strict=True) if v} for row in rows]
    responses(ctx).append(submit("submit_review", {"summary": "s", "comments": comments}))


@given(parsers.parse('the model submits the raw arguments "{raw}"'))
def submits_raw(ctx: dict[str, Any], raw: str) -> None:
    responses(ctx).append(chat(calls=(("submit_review", raw),)))


@given(parsers.parse("the agent may take {turns:d} turns"))
def max_turns(ctx: dict[str, Any], turns: int) -> None:
    ctx["max_turns"] = turns


@when("the agent reviews the PR")
def agent_reviews(ctx: dict[str, Any], router: respx.MockRouter, sample_payload: dict) -> None:
    route = router.post(f"{OPENAI}/chat/completions")
    if "always" in ctx:
        route.mock(return_value=ctx["always"])
    else:
        route.mock(side_effect=responses(ctx))
    ctx["llm"] = route

    async def review() -> None:
        client = openai_client()
        agent = ReviewAgent(
            client,
            "test-model",
            max_turns=ctx.get("max_turns", 4),
            max_file_reads=2,
            max_file_chars=1000,
        )

        async def read_file(path: str) -> str | None:
            return None

        try:
            ctx["result"] = await agent.review(pr_event(sample_payload, "opened"), DIFF, read_file)
        except RuntimeError as exc:
            ctx["error"] = str(exc)
        finally:
            await client.close()

    run(review())


def sent_messages(ctx: dict[str, Any]) -> list[dict[str, Any]]:
    return json.loads(ctx["llm"].calls.last.request.content)["messages"]


@then(parsers.parse('the review summary is "{summary}"'))
def summary_is(ctx: dict[str, Any], summary: str) -> None:
    assert ctx["result"].summary == summary


@then("the review summary is empty")
def summary_empty(ctx: dict[str, Any]) -> None:
    assert ctx["result"].summary == ""


@then(parsers.parse('the agent told the model "{text}"'))
def told_model(ctx: dict[str, Any], text: str) -> None:
    assert {"role": "user", "content": text} in sent_messages(ctx)


@then(parsers.parse('the agent answered the tool call with "{text}"'))
def answered_tool(ctx: dict[str, Any], text: str) -> None:
    assert [m["content"] for m in sent_messages(ctx) if m["role"] == "tool"] == [text]


@then(parsers.parse('the review fails with "{message}"'))
def review_fails(ctx: dict[str, Any], message: str) -> None:
    assert ctx["error"] == message
    assert ctx["llm"].call_count == ctx["max_turns"]


@then(parsers.parse('the review has 1 finding, on "{path}" line {line:d}'))
def one_finding(ctx: dict[str, Any], path: str, line: int) -> None:
    assert [(c.path, c.line) for c in ctx["result"].comments] == [(path, line)]


@then("the review has no findings")
def no_findings(ctx: dict[str, Any]) -> None:
    assert ctx["result"].comments == []
