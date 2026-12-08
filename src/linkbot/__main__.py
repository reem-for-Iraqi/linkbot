import asyncio
import logging
import os
import sys

from dotenv import find_dotenv, load_dotenv

from linkbot.app import build_application
from linkbot.config import ConfigError, Settings


def main() -> None:
    os.environ.setdefault("PTB_TIMEDELTA", "1")
    load_dotenv(find_dotenv(usecwd=True))
    try:
        settings = Settings.from_env()
    except ConfigError as exc:
        sys.exit(f"configuration error: {exc}")

    logging.basicConfig(
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        level=settings.log_level,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("apscheduler").setLevel(logging.WARNING)
    logging.getLogger("telegram").setLevel(
        max(logging.INFO, logging.getLevelName(settings.log_level))
    )

    asyncio.set_event_loop(asyncio.new_event_loop())
    app = build_application(settings)
    app.run_polling(allowed_updates=["message", "callback_query"])


if __name__ == "__main__":
    main()
