from __future__ import annotations

import asyncio
from typing import Any

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from prharness import Handler, PullRequestEvent
from prharness.config import Settings
from prharness.dispatcher import Dispatcher
from prharness.registry import build_handlers
from tests.bdd.conftest import pr_event, run

scenarios("handler_pipelines.feature")


class Step(Handler):
    def __init__(self, settings: Settings, name: str, ran: list[str]) -> None:
        super().__init__(settings)
        self.name = name
        self.ran = ran
        self.fail = False
        self.closed = 0

    async def handle(self, event: PullRequestEvent) -> None:
        self.ran.append(self.name)
        await asyncio.sleep(0)
        if self.fail:
            raise RuntimeError(f"{self.name} broke")

    async def aclose(self) -> None:
        self.closed += 1


def names(text: str) -> list[str]:
    return [n.strip() for n in text.split(",") if n.strip()]


@given(parsers.parse('test handlers "{spec}"'), target_fixture="steps")
def given_handlers(
    settings: Settings, ctx: dict[str, Any], monkeypatch: pytest.MonkeyPatch, spec: str
) -> dict[str, Step]:
    ctx["ran"] = []
    steps = {n: Step(settings, n, ctx["ran"]) for n in names(spec)}
    monkeypatch.setattr("prharness.registry._build", lambda name, _settings: steps[name])
    return steps


@given(parsers.parse('handler "{name}" fails'))
def handler_fails(steps: dict[str, Step], name: str) -> None:
    steps[name].fail = True


@given(parsers.parse('handler "{name}" only accepts "{action}" events'))
def only_accepts(steps: dict[str, Step], name: str, action: str) -> None:
    steps[name].actions = frozenset({action})


def pipeline(settings: Settings, spec: str) -> Handler:
    settings.handlers = spec
    [built] = build_handlers(settings)
    return built


@when(parsers.parse('the pipeline "{spec}" handles a "{action}" event'))
def pipeline_handles(
    settings: Settings, ctx: dict[str, Any], sample_payload: dict, spec: str, action: str
) -> None:
    handler = pipeline(settings, spec)
    event = pr_event(sample_payload, action)
    ctx["accepted"] = handler.accepts(event)
    ctx["error"] = None
    if ctx["accepted"]:
        try:
            run(handler.handle(event))
        except RuntimeError as exc:
            ctx["error"] = str(exc)


@when(parsers.parse('the pipeline "{spec}" is shut down'))
def pipeline_shut_down(settings: Settings, spec: str) -> None:
    run(pipeline(settings, spec).aclose())


@when(parsers.parse('the dispatcher runs the pipeline "{spec}" for a "{action}" event'))
def dispatcher_runs(
    settings: Settings, ctx: dict[str, Any], sample_payload: dict, spec: str, action: str
) -> None:
    dispatcher = Dispatcher([pipeline(settings, spec)], timeout_seconds=5)
    ctx["results"] = run(dispatcher.dispatch(pr_event(sample_payload, action)))


@then(parsers.parse('handlers "{spec}" ran'))
def handlers_ran(ctx: dict[str, Any], spec: str) -> None:
    assert ctx["ran"] == names(spec)


@then("no handler ran")
def no_handler_ran(ctx: dict[str, Any]) -> None:
    assert ctx["ran"] == []


@then(parsers.parse('the pipeline fails with "{message}"'))
def pipeline_fails(ctx: dict[str, Any], message: str) -> None:
    assert ctx["error"] == message


@then("the pipeline succeeds")
def pipeline_succeeds(ctx: dict[str, Any]) -> None:
    assert ctx["accepted"] and ctx["error"] is None


@then("the pipeline does not accept the event")
def not_accepted(ctx: dict[str, Any]) -> None:
    assert ctx["accepted"] is False


@then(parsers.parse('handlers "{spec}" were each closed once'))
def closed_once(steps: dict[str, Step], spec: str) -> None:
    assert {n: steps[n].closed for n in names(spec)} == dict.fromkeys(names(spec), 1)


@then(parsers.parse('the dispatcher reports "{name}" failed with "{message}"'))
def dispatcher_reports(ctx: dict[str, Any], name: str, message: str) -> None:
    [result] = ctx["results"]
    assert result.handler == name and not result.ok
    assert message in (result.error or "")
