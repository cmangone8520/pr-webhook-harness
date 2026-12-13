from __future__ import annotations

from typing import Any

import httpx
import respx
from pytest_bdd import given, parsers, scenarios, then, when

from prharness.config import Settings
from prharness.handlers.code_review import HEADER, CodeReviewHandler
from tests.bdd.conftest import HEAD, REPO, github_client, mock_push_history, openai_client, run
from tests.test_code_review import DIFF

scenarios("incremental_rereview.feature")

VENDOR_DIFF = """\
diff --git a/vendor.py b/vendor.py
--- a/vendor.py
+++ b/vendor.py
@@ -1 +1,2 @@
 x = 1
+y = 2
"""


@given(parsers.parse('the code review handler posts as "{login}"'))
def code_review_handler(review_settings: Settings, ctx: dict[str, Any], login: str) -> None:
    review_settings.github_reviewer_login = login
    ctx["github_http"], ctx["openai_http"] = httpx.AsyncClient(), httpx.AsyncClient()
    ctx["handler"] = CodeReviewHandler(
        review_settings,
        github=github_client(ctx["github_http"]),
        openai_client=openai_client(ctx["openai_http"]),
    )


@given("the PR diff is empty")
def empty_diff(router: respx.MockRouter) -> None:
    router.get(f"{REPO}/pulls/42").mock(return_value=httpx.Response(200, text=""))
    router.get(f"{REPO}/pulls/42/reviews").mock(return_value=httpx.Response(200, json=[]))


@given(parsers.parse('"{login}" already reviewed the head commit'))
def reviewed_head(router: respx.MockRouter, login: str) -> None:
    mock_push_history(router, HEADER, pr_diff=DIFF, push_diff=DIFF, reviewed=HEAD)


@given(parsers.parse('"{login}" reviewed an earlier commit and the push only touches "{path}"'))
def push_outside_pr(router: respx.MockRouter, login: str, path: str) -> None:
    assert path == "vendor.py"
    mock_push_history(router, HEADER, pr_diff=DIFF, push_diff=VENDOR_DIFF)


@when("the handler is shut down")
def shut_down(ctx: dict[str, Any]) -> None:
    run(ctx["handler"].aclose())


@then("its GitHub and OpenAI clients are closed")
def clients_closed(ctx: dict[str, Any]) -> None:
    assert ctx["github_http"].is_closed and ctx["openai_http"].is_closed
