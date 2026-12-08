import pytest

from linkbot.bot import texts
from linkbot.models import Content, ContentTooLong, ContentType, Link, LinkMode, LinkSummary


def make_link(
    kind: ContentType = ContentType.TEXT,
    mode: LinkMode = LinkMode.PERMANENT,
    **fields,
) -> Link:
    return Link(
        token="AbCdEfGh", owner_id=1, content=Content(kind=kind), created_at=0, mode=mode, **fields
    )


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
    assert "«قفل الحفظ والتوجيه»" in texts.help_text(5)


def test_once_link_announcement_warns_the_owner():
    text = texts.link_created(
        "https://t.me/b?start=x", make_link(mode=LinkMode.ONCE, protected=True)
    )
    assert "لمرة واحدة" in text
    assert "لا تفتحه بنفسك" in text
    assert "الاسم" not in text
    assert text.endswith("الحفظ والتوجيه: مُقفل")


def test_created_link_shows_an_escaped_name():
    text = texts.link_created("https://t.me/b?start=x", make_link(name="<b>trip</b>"))
    assert "الاسم: &lt;b&gt;trip&lt;/b&gt;" in text
    assert "الحفظ والتوجيه: مسموح" in text


def test_too_long_avoids_number_agreement():
    text = texts.too_long(ContentTooLong("caption", 1024, 1100))
    assert "1100" in text
    assert "حرفًا" not in text


def test_too_long_names_the_field():
    assert "التعليق" in texts.too_long(ContentTooLong("caption", 1024, 2000))


def test_list_row_marks_only_one_time_links():
    def row(mode, name=None):
        item = LinkSummary("t", ContentType.PHOTO, 0, mode, name)
        return texts.links_row(1, item, "2026-01-01 10:00")

    assert row(LinkMode.ONCE) == "1. صورة، لمرة واحدة — 2026-01-01 10:00"
    assert row(LinkMode.PERMANENT) == "1. صورة — 2026-01-01 10:00"
    assert row(LinkMode.PERMANENT, "الرحلة") == "1. الرحلة، صورة — 2026-01-01 10:00"


def test_list_buttons_show_the_name_or_the_type():
    named = LinkSummary("t", ContentType.PHOTO, 0, LinkMode.PERMANENT, "الرحلة")
    plain = LinkSummary("t", ContentType.PHOTO, 0, LinkMode.PERMANENT)
    assert texts.list_button(3, named) == "رابط 3 · الرحلة"
    assert texts.list_button(3, plain) == "رابط 3 · صورة"


def test_link_page_shows_name_and_opens_for_permanent_links():
    permanent = texts.link_detail(1, make_link(name="a&b", opens=7), "now", "url", True)
    once = texts.link_detail(1, make_link(mode=LinkMode.ONCE), "now", "url", None)
    assert "الاسم: a&amp;b" in permanent
    assert "مرات الفتح: 7" in permanent
    assert "مرات الفتح" not in once
    assert "الاسم" not in once


def test_open_notice_text():
    def notice(kind, single_use, delivered=True):
        mode = LinkMode.ONCE if single_use else LinkMode.PERMANENT
        return texts.link_opened("Ali", make_link(kind, mode), "2026-12-04 05:00", delivered)

    permanent = notice(ContentType.PHOTO, single_use=False)
    once = notice(ContentType.TEXT, single_use=True)
    unsure = notice(ContentType.TEXT, single_use=True, delivered=False)
    assert permanent.startswith("تم فتح الرابط من قِبل \u2068Ali\u2069")
    assert "النوع: صورة" in permanent
    assert "الرمز: AbCd…" in permanent
    assert "AbCdE" not in permanent
    assert "2026-12-04 05:00" in permanent
    assert texts.ONCE_CLOSED not in permanent
    assert once.endswith(texts.ONCE_CLOSED)
    assert unsure.endswith(texts.ONCE_UNSURE)
    assert texts.ONCE_CLOSED not in unsure

    named = texts.link_opened("Ali", make_link(name="<trip>"), "now", True)
    assert "الرابط: \u2068<trip>\u2069" in named
    assert "الرمز" not in named


def test_held_opens_summary_counts_in_arabic():
    assert texts.opens_held(2).startswith("فُتحت روابطك مرتين بعد آخر إشعار")
    assert texts.opens_held(5).startswith("فُتحت روابطك خمس مرات بعد")
    assert texts.opens_held(15).startswith("فُتحت روابطك 15 مرة بعد")


def test_album_labels():
    album = Content(kind=ContentType.ALBUM, meta={"items": [{}, {}, {}]})
    pair = Content(kind=ContentType.ALBUM, meta={"items": [{}, {}]})
    assert texts.content_label(album) == "ألبوم (3 عناصر)"
    assert texts.content_label(pair) == "ألبوم (عنصران)"
    assert texts.saved(album) == "تم حفظ الألبوم (3 عناصر)."
    assert texts.saved(Content(kind=ContentType.PHOTO)) == texts.SAVED
    assert texts.content_label(Content(kind=ContentType.LIVE_PHOTO)) == "صورة حية"


def test_too_long_names_the_album_item():
    text = texts.too_long(ContentTooLong("caption", 1024, 1100, item=2))
    assert "التعليق في العنصر 2" in text
