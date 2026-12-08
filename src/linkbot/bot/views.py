from datetime import datetime
from zoneinfo import ZoneInfo

from telegram import InlineKeyboardMarkup

from linkbot.bot import keyboards, texts
from linkbot.bot.callbacks import LinkRef
from linkbot.models import Link
from linkbot.services.links import LinksPage

View = tuple[str, InlineKeyboardMarkup]


def format_time(timestamp: float, tz: ZoneInfo | None) -> str:
    return datetime.fromtimestamp(timestamp, tz).strftime("%Y-%m-%d %H:%M")


def links_page(page: LinksPage, tz: ZoneInfo | None) -> View:
    if page.total == 0:
        return texts.NO_LINKS, keyboards.BACK

    rows = [
        texts.links_row(number, item, format_time(item.created_at, tz))
        for number, item in enumerate(page.items, start=page.offset + 1)
    ]
    text = "\n".join([texts.links_header(page.total), "", *rows])
    return text, keyboards.links_page(page)


def link_detail(link: Link, ref: LinkRef, url: str, tz: ZoneInfo | None, notices: bool) -> View:
    notified = None if link.single_use or not notices else not link.muted
    created = format_time(link.created_at, tz)
    text = texts.link_detail(ref.number, link, created, url, notified)
    return text, keyboards.link_detail(ref, url, link.protected, notified)


def created_link(link: Link, url: str) -> View:
    return texts.link_created(url, link), keyboards.created_link(url, link.token)
