from dataclasses import dataclass
from typing import Any

from telegram.ext import Application, ContextTypes, ExtBot, JobQueue

from linkbot.bot.albums import Albums
from linkbot.bot.notices import Notices
from linkbot.bot.panel import Panel
from linkbot.config import Settings
from linkbot.services.deletion import DeletionService
from linkbot.services.delivery import DeliveryService
from linkbot.services.links import LinkService
from linkbot.services.throttle import Throttle
from linkbot.storage import Database, SessionRepository

KEY = "deps"

BotApplication = Application[
    ExtBot[None],
    ContextTypes.DEFAULT_TYPE,
    dict[Any, Any],
    dict[Any, Any],
    dict[Any, Any],
    JobQueue[ContextTypes.DEFAULT_TYPE],
]


@dataclass(frozen=True)
class Deps:
    settings: Settings
    db: Database
    links: LinkService
    deletion: DeletionService
    delivery: DeliveryService
    sessions: SessionRepository
    throttle: Throttle
    panel: Panel
    albums: Albums
    notices: Notices


def get_deps(source: ContextTypes.DEFAULT_TYPE | BotApplication) -> Deps:
    app = source if isinstance(source, Application) else source.application
    deps = app.bot_data[KEY]
    if not isinstance(deps, Deps):
        raise RuntimeError("application was not built with build_application")
    return deps
