from linkbot.models import CreateState, Draft, LinkMode
from linkbot.storage import SessionRepository


async def state(repo, user_id, group=None):
    current, _ = await repo.begin_create(user_id, group)
    return current


async def test_content_without_create_is_idle(session_repo):
    assert await state(session_repo, 1, None) is CreateState.IDLE


async def test_create_flow_accepts_one_message(session_repo):
    await session_repo.start_awaiting(1)
    assert await state(session_repo, 1, None) is CreateState.READY
    assert await state(session_repo, 1, None) is CreateState.IDLE


async def test_rest_of_album_is_ignored(session_repo):
    await session_repo.start_awaiting(1)
    assert await state(session_repo, 1, "album") is CreateState.READY
    assert await state(session_repo, 1, "album") is CreateState.DUPLICATE
    assert await state(session_repo, 1, "album") is CreateState.DUPLICATE


async def test_album_sent_while_idle_is_left_alone(session_repo):
    assert await state(session_repo, 1, "album") is CreateState.IDLE
    assert await state(session_repo, 1, "album") is CreateState.IGNORED


async def test_rest_of_a_rejected_album_is_ignored(session_repo):
    await session_repo.start_awaiting(1, LinkMode.ONCE, rejected_group="album")
    assert await state(session_repo, 1, "album") is CreateState.IGNORED
    assert await session_repo.begin_create(1, None) == (
        CreateState.READY,
        Draft(LinkMode.ONCE, False),
    )


async def test_awaiting_expires(db):
    repo = SessionRepository(db, awaiting_timeout=60)
    await repo.start_awaiting(1)
    await db.execute("UPDATE sessions SET updated_at = updated_at - 61")
    assert await state(repo, 1) is CreateState.IDLE
    await db.execute("UPDATE sessions SET updated_at = updated_at + 61")
    assert await state(repo, 1) is CreateState.IDLE


async def test_purge_drops_expired_create_sessions(db):
    repo = SessionRepository(db, awaiting_timeout=60)
    await repo.start_awaiting(1)
    await db.execute("UPDATE sessions SET updated_at = updated_at - 120")
    assert await repo.purge_idle(float("inf")) == 1


async def test_users_do_not_share_state(session_repo):
    await session_repo.start_awaiting(1)
    assert await state(session_repo, 2, None) is CreateState.IDLE
    assert await state(session_repo, 1, None) is CreateState.READY


async def test_panel_reference_round_trip(session_repo):
    assert await session_repo.get_panel(1) is None
    await session_repo.set_panel(1, 10, 20)
    assert await session_repo.get_panel(1) == (10, 20)
    await session_repo.set_panel(1, None, None)
    assert await session_repo.get_panel(1) is None


async def test_setting_panel_keeps_awaiting(session_repo):
    await session_repo.start_awaiting(1)
    await session_repo.set_panel(1, 10, 20)
    assert await state(session_repo, 1, None) is CreateState.READY


async def test_purge_keeps_users_mid_create(session_repo):
    await session_repo.start_awaiting(1)
    await session_repo.clear_awaiting(2)
    assert await session_repo.purge_idle(float("inf")) == 1
    assert await state(session_repo, 1, None) is CreateState.READY


async def test_chosen_mode_is_remembered(session_repo):
    await session_repo.start_awaiting(1, LinkMode.ONCE)
    assert await session_repo.begin_create(1, None) == (
        CreateState.READY,
        Draft(LinkMode.ONCE, False),
    )


async def test_mode_defaults_to_permanent(session_repo):
    await session_repo.start_awaiting(1)
    assert await session_repo.begin_create(1, None) == (
        CreateState.READY,
        Draft(LinkMode.PERMANENT, False),
    )
