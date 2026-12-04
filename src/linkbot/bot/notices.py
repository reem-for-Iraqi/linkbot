import logging
from zoneinfo import ZoneInfo

from telegram import Bot, InlineKeyboardMarkup, User
from telegram.error import BadRequest, Forbidden, TelegramError

from linkbot.bot import keyboards, texts, views
from linkbot.models import Link

log = logging.getLogger(__name__)


async def announce_open(bot: Bot, link: Link, viewer: User, tz: ZoneInfo | None) -> None:
    if viewer.id == link.owner_id:
        return

    text = texts.link_opened(
        viewer.full_name,
        link.content.kind,
        views.format_time(link.created_at, tz),
        link.single_use,
    )
    attempts = [(text, keyboards.open_notice(f"tg://user?id={viewer.id}"))]
    if viewer.username:
        attempts.append((text, keyboards.open_notice(f"https://t.me/{viewer.username}")))
    attempts.append((f"{text}\n\n{texts.NO_CHAT_LINK}", keyboards.open_notice(None)))

    for message, markup in attempts:
        if not await _refused_for_privacy(bot, link.owner_id, message, markup):
            return


async def _refused_for_privacy(
    bot: Bot, owner_id: int, text: str, markup: InlineKeyboardMarkup
) -> bool:
    try:
        await bot.send_message(chat_id=owner_id, text=text, reply_markup=markup)
    except BadRequest as exc:
        if "privacy" in str(exc).lower():
            return True
        log.warning("could not notify %s about an opened link: %s", owner_id, exc)
    except Forbidden:
        log.info("owner %s blocked the bot, open notice dropped", owner_id)
    except TelegramError as exc:
        log.warning("could not notify %s about an opened link: %s", owner_id, exc)
    return False
