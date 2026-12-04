import sys
import time

from linkbot.config import ConfigError, Settings

HEARTBEAT_INTERVAL = 30.0
STALE_AFTER = 4 * HEARTBEAT_INTERVAL


def main() -> None:
    try:
        path = Settings.from_env().health_file
    except ConfigError as exc:
        sys.exit(f"configuration error: {exc}")
    if path is None:
        sys.exit("HEALTH_FILE is not set")
    try:
        age = time.time() - path.stat().st_mtime
    except OSError:
        sys.exit("no heartbeat yet")
    if age > STALE_AFTER:
        sys.exit(f"last heartbeat was {age:.0f}s ago")


if __name__ == "__main__":
    main()
