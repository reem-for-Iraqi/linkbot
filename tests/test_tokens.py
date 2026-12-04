import pytest

from linkbot.services import tokens


@pytest.mark.parametrize("nbytes", [16, 32])
def test_generated_tokens_are_valid(nbytes):
    assert tokens.is_valid(tokens.generate(nbytes))


def test_tokens_are_unique():
    assert len({tokens.generate(16) for _ in range(1000)}) == 1000


@pytest.mark.parametrize("bad", [None, "", "short", "has space here", "x" * 65, "a/b/c/d/e/f"])
def test_invalid_tokens(bad):
    assert not tokens.is_valid(bad)


@pytest.mark.parametrize(
    "raw",
    [
        "AbCdEfGh123",
        "  AbCdEfGh123 ",
        "https://t.me/some_bot?start=AbCdEfGh123",
        "t.me/some_bot?start=AbCdEfGh123&x=1",
    ],
)
def test_token_from_user_input(raw):
    assert tokens.from_user_input(raw) == "AbCdEfGh123"


def test_redact():
    assert tokens.redact("AbCdEfGh123") == "AbCd...(11)"
    assert tokens.redact("") == "<invalid>"
    assert tokens.redact(None) == "<invalid>"


def test_link_url():
    assert tokens.link_url("my_bot", "abc") == "https://t.me/my_bot?start=abc"
