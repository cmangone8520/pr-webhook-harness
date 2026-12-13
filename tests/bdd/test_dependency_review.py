from __future__ import annotations

import json
from typing import Any

import httpx
import respx
from pytest_bdd import given, parsers, scenarios, then, when

from prharness.config import Settings
from prharness.handlers.dependency_review import DependencyReviewHandler
from prharness.review.deps import DependencyScanner, changed_dependencies, parse_manifest
from tests.bdd.conftest import BASE, HEAD, REPO, github_client, openai_client, run

scenarios("dependency_review.feature")

OSV = "https://osv.test"
PYPI = "https://pypi.test"
NPM = "https://npm.test"
GO = "https://goproxy.test"

COMMENT_ONLY_DIFF = """\
diff --git a/requirements.txt b/requirements.txt
--- a/requirements.txt
+++ b/requirements.txt
@@ -1,2 +1,2 @@
 flask==3.0.0
-# web
+# web framework
"""


def manifest(ctx: dict[str, Any], path: str, content: str) -> None:
    ctx["path"], ctx["content"] = path, content


@given(parsers.parse('a v1 package-lock.json locking "{name}" at "{version}"'))
def lock_v1(ctx: dict[str, Any], name: str, version: str) -> None:
    lock = {"lockfileVersion": 1, "dependencies": {name: {"version": version}}}
    manifest(ctx, "package-lock.json", json.dumps(lock, indent=2))


@given(parsers.parse('"{requirement}" is added to "{path}"'))
def requirement_added(ctx: dict[str, Any], requirement: str, path: str) -> None:
    manifest(ctx, path, f"{requirement}\n")


@given(parsers.parse('Go module "{module}" "{version}" is added to "{path}"'))
def go_module_added(ctx: dict[str, Any], module: str, version: str, path: str) -> None:
    manifest(ctx, path, f"module example.com/app\n\ngo 1.22\n\nrequire {module} {version}\n")


@given(parsers.parse('npm package "{name}" "{version}" is added to "{path}"'))
def npm_added(ctx: dict[str, Any], name: str, version: str, path: str) -> None:
    manifest(ctx, path, json.dumps({"dependencies": {name: version}}))


@given(parsers.parse('PyPI\'s latest "{name}" release is "{version}"'))
def pypi_latest(router: respx.MockRouter, name: str, version: str) -> None:
    router.get(f"{PYPI}/pypi/{name}/json").mock(
        return_value=httpx.Response(200, json={"info": {"version": version}, "releases": {}})
    )


@given("PyPI is down")
def pypi_down(router: respx.MockRouter) -> None:
    router.get(url__startswith=f"{PYPI}/").mock(return_value=httpx.Response(500))


@given(
    parsers.parse(
        'PyPI describes "{name}" with a long license text and the classifier "{classifier}"'
    )
)
def pypi_license(router: respx.MockRouter, name: str, classifier: str) -> None:
    info = {"version": "3.0.0", "license": "Redistribution and use " * 10,
            "classifiers": ["Framework :: Flask", classifier]}  # fmt: skip
    router.get(f"{PYPI}/pypi/{name}/json").mock(
        return_value=httpx.Response(200, json={"info": info, "releases": {}})
    )


@given(parsers.parse('npm describes "{name}" "{version}" with the license object type "{kind}"'))
def npm_license(router: respx.MockRouter, name: str, version: str, kind: str) -> None:
    data = {"dist-tags": {"latest": version}, "versions": {version: {"license": {"type": kind}}}}
    router.get(f"{NPM}/{name}").mock(return_value=httpx.Response(200, json=data))


@given("the Go proxy says the module is gone")
def go_gone(ctx: dict[str, Any], router: respx.MockRouter) -> None:
    ctx["go"] = router.get(url__startswith=f"{GO}/").mock(return_value=httpx.Response(410))


@given("OSV.dev has no advisories")
def osv_clean(ctx: dict[str, Any], router: respx.MockRouter) -> None:
    ctx["osv"] = router.post(f"{OSV}/v1/querybatch").mock(
        return_value=httpx.Response(200, json={"results": [{}]})
    )


@given("OSV.dev is down")
def osv_down(ctx: dict[str, Any], router: respx.MockRouter) -> None:
    ctx["osv"] = router.post(f"{OSV}/v1/querybatch").mock(return_value=httpx.Response(503))


@given(parsers.parse('OSV.dev lists advisory "{vid}" but its details are unavailable'))
def osv_hit(ctx: dict[str, Any], router: respx.MockRouter, vid: str) -> None:
    ctx["osv"] = router.post(f"{OSV}/v1/querybatch").mock(
        return_value=httpx.Response(200, json={"results": [{"vulns": [{"id": vid}]}]})
    )
    router.get(f"{OSV}/v1/vulns/{vid}").mock(return_value=httpx.Response(500))


@given("the dependency review handler")
def dependency_handler(review_settings: Settings, ctx: dict[str, Any]) -> None:
    ctx["handler"] = DependencyReviewHandler(
        review_settings,
        github=github_client(),
        openai_client=openai_client(),
        http_client=httpx.AsyncClient(),
    )


@given(parsers.parse('the PR only edits a comment in "{path}"'))
def comment_only(router: respx.MockRouter, path: str) -> None:
    files = {BASE: "flask==3.0.0\n# web\n", HEAD: "flask==3.0.0\n# web framework\n"}
    router.get(f"{REPO}/pulls/42").mock(return_value=httpx.Response(200, text=COMMENT_ONLY_DIFF))
    router.get(f"{REPO}/contents/{path}").mock(
        side_effect=lambda request: httpx.Response(200, text=files[request.url.params["ref"]])
    )


@when("the manifest is parsed")
def parse(ctx: dict[str, Any]) -> None:
    ctx["deps"] = parse_manifest(ctx["path"], ctx["content"])


@when("the changed packages are scanned")
def scan(ctx: dict[str, Any]) -> None:
    changes = changed_dependencies([], parse_manifest(ctx["path"], ctx["content"]))
    assert changes, "the manifest declares no dependency"

    async def go() -> None:
        async with httpx.AsyncClient() as http:
            scanner = DependencyScanner(
                http, osv_url=OSV, pypi_url=PYPI, npm_url=NPM, go_proxy_url=GO
            )
            ctx["findings"], ctx["facts"], ctx["notes"] = await scanner.scan(changes)

    run(go())


def fact(ctx: dict[str, Any], name: str) -> dict[str, Any]:
    [found] = [f for f in ctx["facts"] if f["package"] == name]
    return found


@then(parsers.parse('it locks npm package "{name}" at "{version}"'))
def locks(ctx: dict[str, Any], name: str, version: str) -> None:
    assert [(d.ecosystem, d.name, d.version, d.lockfile) for d in ctx["deps"]] == [
        ("npm", name, version, True)
    ]


@then(parsers.parse('OSV.dev was asked about "{name}" "{version}"'))
def osv_asked(ctx: dict[str, Any], name: str, version: str) -> None:
    [query] = json.loads(ctx["osv"].calls.last.request.content)["queries"]
    assert (query["package"]["name"], query["version"]) == (name, version)


@then(parsers.parse('"{name}" was checked at its "{basis}"'))
def checked_basis(ctx: dict[str, Any], name: str, basis: str) -> None:
    assert fact(ctx, name)["checked_version_basis"] == basis


@then(parsers.parse('the scan notes "{note}"'))
def scan_notes(ctx: dict[str, Any], note: str) -> None:
    assert note in ctx["notes"]


@then("OSV.dev was not queried")
def osv_not_queried(ctx: dict[str, Any]) -> None:
    assert not ctx["osv"].called


@then(parsers.parse('there is a "{rule}" finding saying "{text}"'))
def finding_saying(ctx: dict[str, Any], rule: str, text: str) -> None:
    assert any(f.rule == rule and text in f.message for f in ctx["findings"]), ctx["findings"]


@then(parsers.parse('there is a "{rule}" finding'))
def finding(ctx: dict[str, Any], rule: str) -> None:
    assert rule in {f.rule for f in ctx["findings"]}


@then(parsers.parse('the Go proxy was asked for "{path}"'))
def go_asked(ctx: dict[str, Any], path: str) -> None:
    assert ctx["go"].calls.last.request.url.path == path


@then(parsers.parse('"{name}" is reported as licensed "{license_}"'))
def licensed(ctx: dict[str, Any], name: str, license_: str) -> None:
    assert fact(ctx, name)["license"] == license_
