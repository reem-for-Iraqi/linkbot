from linkbot.bot import callbacks
from linkbot.models import Draft, LinkMode
from linkbot.services import tokens


def test_link_refs_round_trip():
    token = tokens.generate(32)
    ref = callbacks.parse_ref(callbacks.view(16, 3, token))
    assert ref == callbacks.LinkRef(16, 3, token)
    assert ref.number == 20
    assert callbacks.parse_ref(callbacks.preview(0, 0, token)) == callbacks.LinkRef(0, 0, token)


def test_other_actions_round_trip():
    token = tokens.generate(16)
    assert callbacks.parse_remove(callbacks.remove(8, token)) == (8, token)
    assert callbacks.parse_token(callbacks.disable(token)) == token
    assert callbacks.parse_token(callbacks.mute(token)) == token
    assert callbacks.parse_token(callbacks.finish(token)) == token
    assert callbacks.parse_list(callbacks.links_list(24)) == 24
    once = callbacks.create_with(LinkMode.ONCE, True)
    assert callbacks.parse_create(once) == Draft(LinkMode.ONCE, True)
    permanent = callbacks.create_with(LinkMode.PERMANENT, False)
    assert callbacks.parse_create(permanent) == Draft(LinkMode.PERMANENT, False)
    assert callbacks.parse_create_lock(callbacks.create_lock(True)) is True
    assert callbacks.parse_create_lock(callbacks.create_lock(False)) is False
    assert callbacks.parse_ref(callbacks.toggle_protect(8, 2, token)) == callbacks.LinkRef(
        8, 2, token
    )


def test_longest_callback_fits_telegram_limit():
    longest = callbacks.preview(99_999, 19, tokens.generate(32))
    assert len(longest.encode()) <= 64


def test_garbage_is_rejected():
    assert callbacks.parse_ref("v:x:1:abc") is None
    assert callbacks.parse_ref("v:1:1:") is None
    assert callbacks.parse_remove("d:1") is None
    assert callbacks.parse_list("links:abc") == 0
    assert callbacks.parse_create("create:forever") is None
    assert callbacks.parse_create("create:once") is None
    assert callbacks.parse_create("create:once:2") is None
    assert callbacks.parse_create("create:forever:1") is None
