from datetime import timedelta

from telegram.error import RetryAfter


def retry_after_seconds(error: RetryAfter) -> float:
    wait: float | timedelta = error.retry_after
    if isinstance(wait, timedelta):
        return wait.total_seconds()
    return float(wait)
