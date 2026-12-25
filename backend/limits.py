"""Limits on questions, so that one visitor cannot use up the AI service's free quota."""

import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from database import DailyUse


class VisitorLimit:
    """Counts each visitor's questions in memory only, so no IP address is ever stored."""

    def __init__(self, limits: list[tuple[int, float]]):
        self._limits = limits  # (questions, seconds)
        self._longest = max(seconds for _, seconds in limits)
        self._asked: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def __len__(self) -> int:
        return len(self._asked)

    def allow(self, visitor: str, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        with self._lock:
            for name in [n for n, times in self._asked.items() if times[-1] <= now - self._longest]:
                del self._asked[name]
            times = self._asked.get(visitor, deque())
            while times and times[0] <= now - self._longest:
                times.popleft()
            for questions, seconds in self._limits:
                if sum(asked > now - seconds for asked in times) >= questions:
                    return False
            times.append(now)
            self._asked[visitor] = times
            return True


def quota_day(now: datetime | None = None) -> str:
    """The current day in Google's time zone, where the free quota starts again at midnight."""
    now = now or datetime.now(timezone.utc)
    return now.astimezone(timezone(timedelta(hours=-8))).date().isoformat()


def use_daily_quota(sessions, limit: int, day: str | None = None) -> bool:
    """Count one question for today. Kept in the database, so a restart does not reset it."""
    day = day or quota_day()
    count_one = (
        update(DailyUse)
        .where(DailyUse.day == day, DailyUse.questions < limit)
        .values(questions=DailyUse.questions + 1)
    )
    with sessions.begin() as session:
        if session.execute(count_one).rowcount:
            return True
        if limit < 1 or session.get(DailyUse, day):
            return False
    try:
        with sessions.begin() as session:
            session.add(DailyUse(day=day, questions=1))
        return True
    except IntegrityError:  # another request added today's row first
        with sessions.begin() as session:
            return bool(session.execute(count_one).rowcount)
