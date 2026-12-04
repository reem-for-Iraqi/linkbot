import time
from dataclasses import replace

import pytest

from linkbot.models import Content, ContentType
from linkbot.services.links import DisableResult, LinkService, QuotaProblem


@pytest.fixture
def service(link_repo, settings) -> LinkService:
    return LinkService(link_repo, settings)


def text(value: str = "hi") -> Content:
    return Content(kind=ContentType.TEXT, text=value)


async def test_created_link_resolves(service):
    token = await service.create(1, text("secret"))
    link = await service.resolve(token)
    assert link is not None
    assert link.owner_id == 1
    assert link.content.text == "secret"


async def test_content_round_trips_entities_and_meta(service):
    content = Content(
        kind=ContentType.VIDEO,
        file_id="file",
        text="caption",
        entities=[{"type": "bold", "offset": 0, "length": 3}],
        meta={"duration": 12, "has_spoiler": True},
    )
    token = await service.create(1, content)
    link = await service.resolve(token)
    assert link.content == content


async def test_malformed_tokens_never_hit_the_database(service):
    assert await service.resolve("short") is None
    assert await service.resolve("../../etc/passwd") is None


async def test_only_owner_sees_link(service):
    token = await service.create(1, text())
    assert await service.resolve_owned(token, 1) is not None
    assert await service.resolve_owned(token, 2) is None


async def test_disable_results(service):
    token = await service.create(1, text())
    assert await service.disable(token, 2) is DisableResult.NOT_FOUND
    assert await service.disable(token, 1) is DisableResult.DISABLED
    assert await service.disable(token, 1) is DisableResult.ALREADY_DISABLED
    assert await service.resolve(token) is None


async def test_active_quota(link_repo, settings):
    service = LinkService(link_repo, replace(settings, max_links_per_user=2))
    await service.create(1, text())
    assert await service.quota_problem(1) is None
    await service.create(1, text())
    assert await service.quota_problem(1) is QuotaProblem.TOO_MANY_ACTIVE
    assert await service.quota_problem(2) is None


async def test_daily_quota_counts_disabled_links(link_repo, settings):
    service = LinkService(link_repo, replace(settings, max_links_per_day=1))
    token = await service.create(1, text())
    await service.disable(token, 1)
    assert await service.quota_problem(1) is QuotaProblem.TOO_MANY_TODAY


async def test_paging_clamps_offset(link_repo, settings):
    service = LinkService(link_repo, replace(settings, links_page_size=2))
    for _ in range(5):
        await service.create(1, text())

    page = await service.page(1, 100)
    assert page.total == 5
    assert page.offset == 4
    assert len(page.items) == 1
    assert page.has_previous and not page.has_next


async def test_empty_page(service):
    page = await service.page(1, 0)
    assert page.total == 0
    assert page.items == []


async def test_purge_removes_only_old_disabled_links(service, link_repo, db):
    old = await service.create(1, text())
    await service.disable(old, 1)
    await db.execute(
        "UPDATE links SET disabled_at = ? WHERE token = ?", (time.time() - 40 * 86_400, old)
    )
    recent = await service.create(1, text())
    await service.disable(recent, 1)
    active = await service.create(1, text())

    assert await service.purge_expired() == 1
    assert await link_repo.exists_for_owner(recent, 1)
    assert await link_repo.exists_for_owner(active, 1)
