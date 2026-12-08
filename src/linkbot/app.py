import asyncio
import logging
import time

from telegram import BotCommand
from telegram.error import TelegramError
from telegram.ext import Application, ContextTypes
from telegram.request import BaseRequest

from linkbot.bot import texts
from linkbot.bot.albums import Albums
from linkbot.bot.deps import KEY, BotApplication, Deps, get_deps
from linkbot.bot.handlers import register
from linkbot.bot.notices import Notices
from linkbot.bot.panel import Panel
from linkbot.config import Settings
from linkbot.health import HEARTBEAT_INTERVAL
from linkbot.services.content import ContentSender
from linkbot.services.deletion import RUN_EVEN_IF_LATE, DeletionService
from linkbot.services.delivery import DeliveryService
from linkbot.services.links import LinkService
from linkbot.services.throttle import Throttle
from linkbot.storage import Database, LinkRepository, PendingRepository, SessionRepository

log = logging.getLogger(__name__)


def build_application(settings: Settings, request: BaseRequest | None = None) -> BotApplication:
    builder = (
        Application.builder()
        .token(settings.bot_token)
        .concurrent_updates(True)
        .post_init(_on_startup)
        .post_shutdown(_on_shutdown)
    )
    if request is None:
        builder = builder.read_timeout(settings.send_timeout).write_timeout(settings.send_timeout)
    else:
        builder = builder.request(request).get_updates_request(request)
    app = builder.build()
    if app.job_queue is None:
        raise RuntimeError(
            'JobQueue is missing, install "python-telegram-bot[job-queue]" '
            "or delivered copies will never be deleted"
        )

    db = Database(settings.db_path)
    db.open()
    app.bot_data[KEY] = build_deps(settings, db)
    register(app)
    return app


def build_deps(settings: Settings, db: Database) -> Deps:
    sessions = SessionRepository(db, settings.awaiting_timeout, settings.protect_content)
    links = LinkService(LinkRepository(db, settings.protect_content), settings)
    deletion = DeletionService(PendingRepository(db), settings)
    throttle = Throttle(settings.delivery_limit, settings.delivery_window)
    delivery = DeliveryService(links, ContentSender(settings), deletion, throttle)
    return Deps(
        settings=settings,
        db=db,
        links=links,
        deletion=deletion,
        delivery=delivery,
        sessions=sessions,
        throttle=throttle,
        panel=Panel(sessions),
        albums=Albums(quiet=settings.album_wait),
        notices=Notices(settings),
    )


async def _on_startup(app: BotApplication) -> None:
    deps = get_deps(app)
    job_queue = app.job_queue
    if job_queue is None:
        raise RuntimeError("job queue disappeared after build")
    deps.deletion.start(job_queue)
    deps.notices.start(job_queue)
    await deps.deletion.recover()
    await deps.links.wipe_interrupted(grace=0)
    job_queue.run_repeating(
        _housekeeping,
        interval=deps.settings.housekeeping_interval,
        first=deps.settings.housekeeping_interval,
        name="housekeeping",
        job_kwargs=RUN_EVEN_IF_LATE,
    )
    if deps.settings.health_file is not None:
        job_queue.run_repeating(
            _heartbeat,
            interval=HEARTBEAT_INTERVAL,
            first=0,
            name="heartbeat",
            job_kwargs=RUN_EVEN_IF_LATE,
        )
    try:
        await app.bot.set_my_commands([BotCommand(name, desc) for name, desc in texts.COMMANDS])
    except TelegramError as exc:
        log.warning("could not publish the command list: %s", exc)
    log.info("running as @%s", app.bot.username)


async def _on_shutdown(app: BotApplication) -> None:
    get_deps(app).db.close()


async def _housekeeping(context: ContextTypes.DEFAULT_TYPE) -> None:
    deps = get_deps(context)
    await deps.links.wipe_interrupted()
    await deps.links.purge_expired()
    removed = await deps.sessions.purge_idle(time.time() - deps.settings.session_max_age)
    if removed:
        log.info("cleared %d idle session(s)", removed)
    forgotten = deps.throttle.prune() + deps.notices.prune()
    if forgotten:
        log.debug("forgot the rate history of %d idle user(s)", forgotten)
    await deps.db.checkpoint()


async def _heartbeat(context: ContextTypes.DEFAULT_TYPE) -> None:
    path = get_deps(context).settings.health_file
    if path is not None:
        await asyncio.to_thread(path.write_text, f"{time.time():.0f}\n")
