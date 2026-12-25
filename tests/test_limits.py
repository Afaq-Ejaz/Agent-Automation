from datetime import datetime, timezone

from limits import VisitorLimit, quota_day, use_daily_quota


def test_visitor_is_stopped_at_the_limit_and_others_are_not():
    limit = VisitorLimit([(2, 60)])
    assert [limit.allow("a", now=t) for t in (0, 1, 2)] == [True, True, False]
    assert limit.allow("b", now=2)


def test_visitor_may_ask_again_later():
    limit = VisitorLimit([(1, 60)])
    assert limit.allow("a", now=0)
    assert not limit.allow("a", now=59)
    assert limit.allow("a", now=61)


def test_every_limit_applies():
    limit = VisitorLimit([(2, 60), (3, 1000)])
    assert [limit.allow("a", now=t) for t in (0, 1, 100, 200)] == [True, True, True, False]


def test_old_visitors_are_forgotten():
    limit = VisitorLimit([(1, 60)])
    for i in range(50):
        limit.allow(f"visitor-{i}", now=0)
    limit.allow("later", now=1000)
    assert len(limit) == 1


def test_daily_quota_is_shared_saved_and_renewed(sessions):
    assert [use_daily_quota(sessions, 2, "2026-12-25") for _ in range(3)] == [True, True, False]
    assert use_daily_quota(sessions, 2, "2026-12-26")


def test_day_changes_when_googles_does():
    assert quota_day(datetime(2026, 12, 25, 7, 59, tzinfo=timezone.utc)) == "2026-12-24"
    assert quota_day(datetime(2026, 12, 25, 8, 1, tzinfo=timezone.utc)) == "2026-12-25"
