import asyncio

import httpx
import pytest

from prharness.review.github import GitHubClient

API = "https://api.github.test"
COMMENTS = f"{API}/repos/octo/repo/pulls/42/comments"
CANONICAL = f"{API}/repositories/123/pulls/42/comments"


def pagination_links(next_url: str, last_url: str | None = None) -> str:
    links = f'<{next_url}>; rel="next"'
    if last_url is not None:
        links += f', <{last_url}>; rel="last"'
    return links


@pytest.mark.parametrize("items", [[], [{"id": 1}]])
async def test_paginate_single_page(items) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == f"{COMMENTS}?per_page=100&page=1"
        return httpx.Response(200, json=items)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        assert await GitHubClient("test", API, http).list_review_comments("octo/repo", 42) == items


@pytest.mark.parametrize("next_page", [None, 20])
async def test_paginate_keeps_numbered_fallback_for_full_page(next_page: int | None) -> None:
    pages = []

    def respond(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params["page"])
        pages.append(page)
        if page != 1:
            return httpx.Response(200, json=[])
        headers = {}
        if next_page is not None:
            headers["Link"] = pagination_links(
                f"{COMMENTS}?page={next_page}", f"{COMMENTS}?page=21"
            )
        return httpx.Response(200, headers=headers, json=[{"id": n} for n in range(100)])

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        items = await GitHubClient("test", API, http)._paginate(COMMENTS)

    assert len(items) == 100
    assert pages == [1, 2]


async def test_paginate_fetches_linked_pages_concurrently_in_result_order() -> None:
    first_wave = asyncio.Event()
    later_page_finished = asyncio.Event()
    active = peak = 0
    completed = []

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal active, peak
        page = int(request.url.params["page"])
        if page == 1:
            link = pagination_links(
                f"{CANONICAL}?per_page=100&page=2&sort=created&tag=a&tag=b",
                f"{CANONICAL}?per_page=100&page=8",
            )
            return httpx.Response(200, headers={"Link": link}, json=[{"id": 1}])
        assert request.url.path == httpx.URL(CANONICAL).path
        assert request.url.params["per_page"] == "100"
        assert request.url.params["sort"] == "created"
        assert request.url.params.get_list("tag") == ["a", "b"]
        active += 1
        peak = max(peak, active)
        if active == 4:
            first_wave.set()
        try:
            await asyncio.wait_for(first_wave.wait(), timeout=2)
            if page == 2:
                await asyncio.wait_for(later_page_finished.wait(), timeout=2)
            completed.append(page)
            if page == 3:
                later_page_finished.set()
            return httpx.Response(200, json=[{"id": page}])
        finally:
            active -= 1

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        items = await GitHubClient("test", API, http)._paginate(COMMENTS)

    assert items == [{"id": page} for page in range(1, 9)]
    assert peak == 4
    assert completed.index(3) < completed.index(2)


@pytest.mark.parametrize("max_pages", [0, 1, 3])
async def test_paginate_respects_max_pages(max_pages: int) -> None:
    pages = []

    def respond(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params["page"])
        pages.append(page)
        link = pagination_links(f"{COMMENTS}?page={page + 1}", f"{COMMENTS}?page=20")
        return httpx.Response(200, headers={"Link": link}, json=[{"id": page}])

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        items = await GitHubClient("test", API, http)._paginate(COMMENTS, max_pages=max_pages)

    expected_pages = list(range(1, max_pages + 1))
    assert sorted(pages) == expected_pages
    assert items == [{"id": page} for page in expected_pages]


@pytest.mark.parametrize(
    ("second_query", "third_query", "last_query"),
    [
        ("page=2", "page=3", None),
        ("page=2", "page=3", "page=2"),
        ("page=2", "page=3", "page=invalid"),
        ("page=2", "page=3", "after=last"),
        ("after=second", "after=third", "page=3"),
        ("after=second", "after=third", "after=last"),
    ],
)
async def test_paginate_follows_next_sequentially(second_query, third_query, last_query) -> None:
    queries = ["per_page=100&page=1", second_query, third_query]
    completed = []

    async def respond(request: httpx.Request) -> httpx.Response:
        query = request.url.query.decode()
        index = queries.index(query)
        assert len(completed) == index
        await asyncio.sleep(0)
        completed.append(query)
        headers = {}
        if index < 2:
            last = f"{COMMENTS}?{last_query}" if last_query is not None else None
            headers["Link"] = pagination_links(f"?{queries[index + 1]}", last)
        return httpx.Response(200, headers=headers, json=[{"id": index}])

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        items = await GitHubClient("test", API, http)._paginate(COMMENTS)

    assert completed == queries
    assert items == [{"id": index} for index in range(3)]


async def test_paginate_does_not_follow_cross_origin_link() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.github.test"
        link = pagination_links("https://elsewhere.test/comments?page=2", f"{COMMENTS}?page=3")
        return httpx.Response(200, headers={"Link": link}, json=[{"id": 1}])

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        assert await GitHubClient("test", API, http)._paginate(COMMENTS) == [{"id": 1}]


async def test_paginate_raises_http_error_from_concurrent_page() -> None:
    later_request_started = asyncio.Event()
    later_request_cancelled = asyncio.Event()

    async def respond(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params["page"])
        if page == 1:
            link = pagination_links(f"{COMMENTS}?page=2", f"{COMMENTS}?page=3")
            return httpx.Response(200, headers={"Link": link}, json=[{"id": 1}])
        if page == 2:
            await asyncio.wait_for(later_request_started.wait(), timeout=2)
            return httpx.Response(503)
        later_request_started.set()
        try:
            await asyncio.Future()
        finally:
            later_request_cancelled.set()

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        with pytest.raises(httpx.HTTPStatusError) as error:
            await GitHubClient("test", API, http)._paginate(COMMENTS)

    assert error.value.response.status_code == 503
    assert error.value.request.url.params["page"] == "2"
    assert later_request_cancelled.is_set()
