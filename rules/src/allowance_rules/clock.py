from datetime import UTC, datetime
from zoneinfo import ZoneInfo

DUBLIN = ZoneInfo("Europe/Dublin")


def to_utc(now: datetime) -> datetime:
    if now.utcoffset() is None:
        raise ValueError("time must be an aware datetime; the engine never guesses a time zone")
    return now.astimezone(UTC)
