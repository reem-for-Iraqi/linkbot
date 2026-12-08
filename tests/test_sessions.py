import time

from linkbot.models import CreateState, Draft, LinkMode, Turn
from linkbot.storage import SessionRepository


async def turn(repo, user_id, group=None, sent_at=None):
    return await repo.begin_create(user_id, group, time.time() if sent_at is None else sent_at)


async def state(repo, user_id, group=None):
    return (await turn(repo, user_id, group)).state


async def test_content_without_create_is_idle(session_repo):
    assert await state(session_repo, 1, None) is CreateState.IDLE


async def test_create_flow_accepts_one_message(session_repo):
    await session_repo.start_awaiting(1)
    assert await state(session_repo, 1, None) is CreateState.READY
    assert await state(session_repo, 1, None) is CreateState.EXTRA
    await session_repo.clear_awaiting(1)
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
    assert await turn(session_repo, 1) == Turn(CreateState.READY, Draft(LinkMode.ONCE, False))


async def test_awaiting_expires(db):
    repo = SessionRepository(db, awaiting_timeout=60)
    await repo.start_awaiting(1)
    await db.execute("UPDATE sessions SET updated_at = updated_at - 61")
    assert await state(repo, 1) is CreateState.EXPIRED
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
    assert await turn(session_repo, 1) == Turn(CreateState.READY, Draft(LinkMode.ONCE, False))


async def test_mode_defaults_to_permanent(session_repo):
    await session_repo.start_awaiting(1)
    assert await turn(session_repo, 1) == Turn(CreateState.READY, Draft(LinkMode.PERMANENT, False))


async def test_a_name_is_only_taken_after_the_prompt(session_repo):
    await session_repo.start_awaiting(1)
    assert await state(session_repo, 1) is CreateState.READY
    assert not await session_repo.start_naming(1, "tok")

    early = await turn(session_repo, 1, sent_at=time.time() - 1)
    later = await turn(session_repo, 1, sent_at=time.time() + 2)
    assert early == Turn(CreateState.EXTRA, Draft(LinkMode.PERMANENT, False), "tok")
    assert later == Turn(CreateState.NAMING, Draft(LinkMode.PERMANENT, False), "tok")


async def test_extras_before_the_prompt_are_reported_once(session_repo):
    await session_repo.start_awaiting(1)
    assert await state(session_repo, 1) is CreateState.READY
    assert await turn(session_repo, 1) == Turn(CreateState.EXTRA, Draft(LinkMode.PERMANENT, False))

    assert await session_repo.start_naming(1, "tok")
    assert not await session_repo.start_naming(1, "tok")


async def test_naming_survives_other_actions_until_it_ends(session_repo):
    await session_repo.start_awaiting(1)
    await state(session_repo, 1)
    await session_repo.start_naming(1, "tok")

    await session_repo.clear_awaiting(1)
    assert (await turn(session_repo, 1, sent_at=time.time() + 2)).naming == "tok"

    await session_repo.end_naming(1)
    assert await state(session_repo, 1) is CreateState.IDLE


async def test_naming_and_creation_expire(db):
    repo = SessionRepository(db, awaiting_timeout=60)
    await repo.start_awaiting(1)
    await state(repo, 1)
    await db.execute("UPDATE sessions SET creating_at = creating_at - 61")
    assert await state(repo, 1) is CreateState.IDLE

    await repo.start_naming(1, "tok")
    await db.execute("UPDATE sessions SET naming_at = naming_at - 61")
    assert await state(repo, 1) is CreateState.IDLE


async def test_a_new_creation_drops_a_pending_name(session_repo):
    await session_repo.start_awaiting(1)
    await state(session_repo, 1)
    await session_repo.start_naming(1, "tok")

    await session_repo.start_awaiting(1)
    assert await state(session_repo, 1) is CreateState.READY
