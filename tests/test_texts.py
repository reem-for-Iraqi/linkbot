import pytest

from linkbot.bot import texts
from linkbot.models import ContentTooLong, ContentType, LinkMode


@pytest.mark.parametrize(
    ("seconds", "phrase"),
    [
        (0, "ثانية واحدة"),
        (1, "ثانية واحدة"),
        (2, "ثانيتين"),
        (5, "خمس ثوانٍ"),
        (10, "عشر ثوانٍ"),
        (30, "30 ثانية"),
        (90, "90 ثانية"),
        (60, "دقيقة واحدة"),
        (300, "خمس دقائق"),
        (7200, "ساعتين"),
        (169200, "47 ساعة"),
    ],
)
def test_duration(seconds, phrase):
    assert texts.duration(seconds) == phrase


def test_welcome_uses_configured_delay():
    assert "ثلاث ثوانٍ" in texts.welcome(3)


def test_help_follows_protection_setting():
    assert "محمية" in texts.help_text(5, protected=True)
    assert "قابلة للحفظ" in texts.help_text(5, protected=False)


def test_once_link_announcement_warns_the_owner():
    text = texts.link_created("https://t.me/b?start=x", LinkMode.ONCE, from_album=False)
    assert "لمرة واحدة" in text
    assert "لا تفتحه بنفسك" in text


def test_album_note():
    text = texts.link_created("https://t.me/b?start=x", LinkMode.PERMANENT, from_album=True)
    assert "مجموعة وسائط" in text


def test_too_long_names_the_field():
    assert "التعليق" in texts.too_long(ContentTooLong("caption", 1024, 2000))


def test_list_row_marks_only_one_time_links():
    assert "لمرة واحدة" in texts.links_row(1, "photo", LinkMode.ONCE, "2026-01-01 10:00")
    assert "لمرة واحدة" not in texts.links_row(1, "photo", LinkMode.PERMANENT, "2026-01-01 10:00")


def test_open_notice_text():
    permanent = texts.link_opened("Ali", ContentType.PHOTO, "2026-12-04 05:00", single_use=False)
    once = texts.link_opened("Ali", ContentType.TEXT, "2026-12-04 05:00", single_use=True)
    assert permanent.startswith("تم فتح الرابط من قِبل Ali")
    assert "2026-12-04 05:00" in permanent
    assert texts.ONCE_CLOSED not in permanent
    assert once.endswith(texts.ONCE_CLOSED)
