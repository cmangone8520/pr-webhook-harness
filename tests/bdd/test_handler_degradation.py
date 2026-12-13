from __future__ import annotations

import json
from typing import Any

import httpx
import respx
from pytest_bdd import given, parsers, scenarios, then

from prharness.config import Settings
from prharness.handlers.hygiene_review import HEADER as HYGIENE_HEADER
from prharness.handlers.hygiene_review import HygieneReviewHandler
from prharness.handlers.infra_review import InfraReviewHandler
from prharness.handlers.test_review import TestReviewHandler
from tests.bdd.conftest import (
    REPO,
    github_client,
    mock_push_history,
    openai_client,
    submit,
    user_prompt,
)
from tests.test_infra_review import FILES, new_file_diff
from tests.test_security_review import FakeSemgrep
from tests.test_test_review import DIFF

scenarios("handler_degradation.feature")


def clients() -> dict[str, Any]:
    return {"github": github_client(), "openai_client": openai_client()}


@given("the hygiene review handler")
def hygiene_handler(review_settings: Settings, ctx: dict[str, Any]) -> None:
    ctx["handler"] = HygieneReviewHandler(review_settings, **clients())


@given(parsers.parse('the hygiene review handler posting as "{login}"'))
def hygiene_handler_as(review_settings: Settings, ctx: dict[str, Any], login: str) -> None:
    review_settings.github_reviewer_login = login
    hygiene_handler(review_settings, ctx)


@given("the test review handler")
def make_test_review_handler(review_settings: Settings, ctx: dict[str, Any]) -> None:
    ctx["handler"] = TestReviewHandler(review_settings, **clients())


@given("the infra review handler with Semgrep disabled")
def infra_without_semgrep(review_settings: Settings, ctx: dict[str, Any]) -> None:
    review_settings.semgrep_enabled = False
    ctx["handler"] = InfraReviewHandler(review_settings, **clients())


@given("the infra review handler whose Semgrep scan times out")
def infra_semgrep_timeout(review_settings: Settings, ctx: dict[str, Any]) -> None:
    semgrep = FakeSemgrep(error=TimeoutError())
    ctx["handler"] = InfraReviewHandler(review_settings, semgrep=semgrep, **clients())


@given("the infra review handler built from default settings")
def infra_default(review_settings: Settings, ctx: dict[str, Any]) -> None:
    review_settings.github_token = "gh-token"
    review_settings.openai_api_key = "sk-test"
    ctx["handler"] = InfraReviewHandler(review_settings)


@given(parsers.parse('the PR diff changes "{path}"'))
def pr_diff(router: respx.MockRouter, path: str) -> None:
    assert f"+++ b/{path}" in DIFF
    router.get(f"{REPO}/pulls/42").mock(return_value=httpx.Response(200, text=DIFF))


@given(parsers.parse('the PR adds a "{path}"'))
def pr_adds(router: respx.MockRouter, path: str) -> None:
    router.get(f"{REPO}/pulls/42").mock(
        return_value=httpx.Response(200, text=new_file_diff(path, FILES[path]))
    )
    router.get(f"{REPO}/contents/{path}").mock(return_value=httpx.Response(200, text=FILES[path]))


@given("GitHub fails to list the PR's commits")
def commits_fail(router: respx.MockRouter) -> None:
    router.get(f"{REPO}/pulls/42/commits").mock(return_value=httpx.Response(502))


@given("GitHub fails to return the repository tree")
def tree_fails(router: respx.MockRouter) -> None:
    router.get(url__startswith=f"{REPO}/git/trees/").mock(return_value=httpx.Response(502))


@given(parsers.parse('the model submits a "{tool}" review'))
def model_submits(llm: respx.Route, tool: str) -> None:
    llm.mock(return_value=submit(tool, {"summary": "Looks reasonable.", "comments": []}))


@given(parsers.parse('"{login}" reviewed an earlier commit and the push changes "{path}"'))
def earlier_review(router: respx.MockRouter, login: str, path: str) -> None:
    assert f"+++ b/{path}" in DIFF
    mock_push_history(router, HYGIENE_HEADER, pr_diff=DIFF, push_diff=DIFF)


@then(parsers.parse("the test map counts {count:d} test files in the repository"))
def counts_test_files(llm: respx.Route, count: int) -> None:
    prompt = user_prompt(llm)
    test_map = json.loads(prompt.split("<test_map>")[1].split("</test_map>")[0])
    assert test_map["test_files_in_repo"] == count


@then(parsers.parse('its Semgrep rule packs are "{packs}"'))
def semgrep_packs(ctx: dict[str, Any], packs: str) -> None:
    assert ctx["handler"]._semgrep.label == packs
