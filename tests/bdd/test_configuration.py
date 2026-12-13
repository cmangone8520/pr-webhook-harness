from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from prharness import PullRequestEvent
from prharness.config import Settings, get_settings
from prharness.handlers.log import LogHandler
from tests.bdd.conftest import pr_event, run

scenarios("configuration.feature")


@given(parsers.parse('the environment sets HANDLERS to "{handlers}"'))
def env_handlers(
    request: pytest.FixtureRequest,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    handlers: str,
) -> None:
    monkeypatch.setenv("HANDLERS", handlers)
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    request.addfinalizer(get_settings.cache_clear)


@given(parsers.parse('PR_ACTIONS is "{actions}"'))
def pr_actions(settings: Settings, actions: str) -> None:
    settings.pr_actions = actions


@given(parsers.parse('a "{action}" event for the sample PR'), target_fixture="event")
def sample_event(sample_payload: dict, action: str) -> PullRequestEvent:
    return pr_event(sample_payload, action)


@when("the settings are loaded twice")
def load_twice(ctx: dict[str, Any]) -> None:
    ctx["loads"] = (get_settings(), get_settings())


@when("the log handler handles it")
def log_handles(
    settings: Settings, event: PullRequestEvent, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="prharness.handlers.log")
    run(LogHandler(settings).handle(event))


@then("both loads return the same settings")
def same_settings(ctx: dict[str, Any]) -> None:
    first, second = ctx["loads"]
    assert first is second


@then(parsers.parse('the handler specs are "{first}" and "{second}"'))
def handler_specs(ctx: dict[str, Any], first: str, second: str) -> None:
    assert ctx["loads"][0].handler_specs == [first, second]


@then("no action filter is applied")
def no_filter(settings: Settings) -> None:
    assert settings.pr_action_set is None


@then(parsers.parse('a handler without its own filter accepts a "{action}" event'))
def accepts(settings: Settings, sample_payload: dict, action: str) -> None:
    assert LogHandler(settings).accepts(pr_event(sample_payload, action))


@then(parsers.parse('the event\'s owner is "{owner}" and its repo is "{repo}"'))
def owner_repo(event: PullRequestEvent, owner: str, repo: str) -> None:
    assert (event.owner, event.repo) == (owner, repo)


@then(parsers.parse('the log says "{text}"'))
def log_says(caplog: pytest.LogCaptureFixture, text: str) -> None:
    assert any(text in r.getMessage() for r in caplog.records)
