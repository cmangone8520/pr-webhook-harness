from __future__ import annotations

import asyncio
from typing import Any
from urllib.parse import quote

import httpx

API_VERSION = "2022-11-28"
_PAGE_SIZE = 100
_PAGINATE_CONCURRENCY = 4


def safe_repo_path(path: str) -> str | None:
    """Return ``path`` if it is a plain repo-relative file path, else ``None``.

    Rejects empty, absolute, backslash, and ``.``/``..``/empty segments so a path can never
    climb out of ``/repos/{repo}/contents/`` once httpx normalizes the URL.
    """
    if not path or "\\" in path or any(ord(c) < 0x20 for c in path):
        return None
    if any(part in ("", ".", "..") for part in path.split("/")):
        return None
    return path


class GitHubClient:
    """Minimal async GitHub REST client for reading PRs and posting reviews."""

    def __init__(self, token: str, api_url: str, client: httpx.AsyncClient | None = None) -> None:
        self._client = client or httpx.AsyncClient(timeout=30)
        self._api = api_url.rstrip("/")
        self._headers = {
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": API_VERSION,
            "User-Agent": "pr-webhook-harness",
        }

    async def get_diff(self, repo: str, number: int) -> str:
        response = await self._client.get(
            f"{self._api}/repos/{repo}/pulls/{number}",
            headers={**self._headers, "Accept": "application/vnd.github.diff"},
        )
        response.raise_for_status()
        return response.text

    async def get_file(self, repo: str, path: str, ref: str) -> str | None:
        if safe_repo_path(path) is None:
            return None
        response = await self._client.get(
            f"{self._api}/repos/{repo}/contents/{quote(path)}",
            params={"ref": ref},
            headers={**self._headers, "Accept": "application/vnd.github.raw+json"},
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.text

    async def get_tree(self, repo: str, ref: str) -> list[str]:
        """Paths of every file in the repository at ``ref``."""
        response = await self._client.get(
            f"{self._api}/repos/{repo}/git/trees/{quote(ref)}",
            params={"recursive": "1"},
            headers=self._headers,
        )
        response.raise_for_status()
        return [e["path"] for e in response.json().get("tree", []) if e.get("type") == "blob"]

    async def get_compare(self, repo: str, base: str, head: str) -> dict[str, Any] | None:
        """Compare two commits; ``None`` if either is unknown (e.g. gone after a force-push)."""
        response = await self._client.get(
            f"{self._api}/repos/{repo}/compare/{base}...{head}",
            params={"per_page": 1},
            headers={**self._headers, "Accept": "application/vnd.github+json"},
        )
        if response.status_code in (404, 422):
            return None
        response.raise_for_status()
        return response.json()

    async def get_compare_diff(self, repo: str, base: str, head: str) -> str:
        response = await self._client.get(
            f"{self._api}/repos/{repo}/compare/{base}...{head}",
            headers={**self._headers, "Accept": "application/vnd.github.diff"},
        )
        response.raise_for_status()
        return response.text

    async def get_login(self) -> str | None:
        """Login of the token's user, or ``None`` when the token can't read it (App tokens)."""
        response = await self._client.get(
            f"{self._api}/user", headers={**self._headers, "Accept": "application/vnd.github+json"}
        )
        if response.status_code in (401, 403, 404):
            return None
        response.raise_for_status()
        return response.json().get("login")

    async def list_reviews(self, repo: str, number: int) -> list[dict[str, Any]]:
        return await self._paginate(f"{self._api}/repos/{repo}/pulls/{number}/reviews")

    async def list_review_comments(self, repo: str, number: int) -> list[dict[str, Any]]:
        return await self._paginate(f"{self._api}/repos/{repo}/pulls/{number}/comments")

    async def list_commits(self, repo: str, number: int) -> list[dict[str, Any]]:
        return await self._paginate(f"{self._api}/repos/{repo}/pulls/{number}/commits")

    async def graphql(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        """Run a GraphQL query; raises on HTTP or GraphQL errors."""
        response = await self._client.post(
            graphql_url(self._api),
            json={"query": query, "variables": variables},
            headers=self._headers,
        )
        response.raise_for_status()
        payload = response.json()
        if payload.get("errors"):
            raise RuntimeError(f"GraphQL error: {payload['errors'][0].get('message')}")
        return payload["data"]

    async def _paginate(self, url: str, max_pages: int = 10) -> list[dict[str, Any]]:
        headers = {**self._headers, "Accept": "application/vnd.github+json"}
        endpoint = httpx.URL(url)
        numbered_url = endpoint.copy_with(params={"per_page": _PAGE_SIZE})
        next_url: httpx.URL | None = None
        items: list[dict[str, Any]] = []
        for page in range(1, max_pages + 1):
            response = await self._client.get(
                next_url or numbered_url.copy_set_param("page", page), headers=headers
            )
            response.raise_for_status()
            batch = response.json()
            items.extend(batch)
            if page == max_pages:
                break
            links = response.links
            following = _pagination_link(endpoint, response.url, links.get("next", {}).get("url"))
            next_page = _page_number(following)
            if following is None or (next_page is not None and next_page > max_pages):
                if next_url is not None or len(batch) < _PAGE_SIZE:
                    break
                continue
            if page == 1 and next_page is not None:
                last_url = _pagination_link(
                    endpoint, response.url, links.get("last", {}).get("url")
                )
                last_page = _page_number(last_url)
                if last_page is not None and last_page > next_page:
                    pages = range(next_page, min(last_page, max_pages) + 1)
                    for rows in await self._fetch_pages(following, pages, headers):
                        items.extend(rows)
                    break
            next_url = following
        return items

    async def _fetch_pages(
        self, url: httpx.URL, pages: range, headers: dict[str, str]
    ) -> list[list[dict[str, Any]]]:
        semaphore = asyncio.Semaphore(_PAGINATE_CONCURRENCY)

        async def fetch(page: int) -> list[dict[str, Any]]:
            async with semaphore:
                response = await self._client.get(url.copy_set_param("page", page), headers=headers)
                response.raise_for_status()
                return response.json()

        tasks = [asyncio.create_task(fetch(page)) for page in pages]
        try:
            return await asyncio.gather(*tasks)
        except BaseException:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise

    async def create_review(
        self,
        repo: str,
        number: int,
        *,
        commit_id: str,
        body: str,
        comments: list[dict[str, Any]],
    ) -> httpx.Response:
        """Post a comment-only review; ``event`` is fixed so the PR's review state never changes."""
        return await self._client.post(
            f"{self._api}/repos/{repo}/pulls/{number}/reviews",
            headers={**self._headers, "Accept": "application/vnd.github+json"},
            json={"commit_id": commit_id, "body": body, "event": "COMMENT", "comments": comments},
        )

    async def aclose(self) -> None:
        await self._client.aclose()


def _pagination_link(endpoint: httpx.URL, base: httpx.URL, link: str | None) -> httpx.URL | None:
    if not link:
        return None
    try:
        url = base.join(link)
    except (httpx.InvalidURL, ValueError):
        return None
    if url.userinfo or (url.scheme, url.host, url.port) != (
        endpoint.scheme, endpoint.host, endpoint.port
    ):
        return None
    return url


def _page_number(url: httpx.URL | None) -> int | None:
    page = url.params.get("page") if url is not None else None
    if not page or not page.isascii() or not page.isdecimal():
        return None
    try:
        number = int(page)
    except ValueError:
        return None
    return number if number >= 2 else None


def graphql_url(api_url: str) -> str:
    """GraphQL endpoint for a REST API root (``/api/v3`` on GitHub Enterprise Server)."""
    api = api_url.rstrip("/")
    return api.removesuffix("/v3") + "/graphql" if api.endswith("/api/v3") else api + "/graphql"
