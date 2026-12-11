"""Webhook 重试与去重口径的实测：6 次、24 小时窗口、状态码矩阵。"""

import pytest

from webhook.delivery_policy import (
    BACKOFF_SECONDS,
    MAX_ATTEMPTS,
    RETRY_WINDOW_SECONDS,
    EventDeduplicator,
    attempt_schedule,
    retry_delays,
    should_retry,
)


def test_total_attempts_is_six() -> None:
    schedule = attempt_schedule(1765000000)
    assert len(schedule) == MAX_ATTEMPTS == 6
    assert len(retry_delays()) == MAX_ATTEMPTS - 1


def test_backoff_is_increasing_and_within_24h() -> None:
    schedule = attempt_schedule(1765000000)
    gaps = [b - a for a, b in zip(schedule, schedule[1:])]
    assert tuple(gaps) == BACKOFF_SECONDS
    assert all(gap > 0 for gap in gaps)
    assert all(b > a for a, b in zip(gaps, gaps[1:]))
    assert schedule[-1] - schedule[0] <= RETRY_WINDOW_SECONDS
    assert schedule[-1] - schedule[0] == 30960


@pytest.mark.parametrize(
    ("status_code", "expected"),
    [
        (200, False),
        (204, False),
        (400, False),
        (401, False),
        (404, False),
        (408, True),
        (410, False),
        (425, True),
        (429, True),
        (500, True),
        (503, True),
        (599, True),
    ],
)
def test_should_retry_matrix(status_code: int, expected: bool) -> None:
    assert should_retry(status_code) is expected


def test_dedupe_first_seen_then_duplicate() -> None:
    dedupe = EventDeduplicator(ttl_seconds=86400)
    assert dedupe.first_seen("evt_001", now=1765000000) is True
    assert dedupe.first_seen("evt_001", now=1765000100) is False
    assert dedupe.first_seen("evt_002", now=1765000100) is True


def test_dedupe_expires_after_ttl() -> None:
    dedupe = EventDeduplicator(ttl_seconds=86400)
    assert dedupe.first_seen("evt_001", now=1765000000) is True
    assert dedupe.first_seen("evt_001", now=1765000000 + 86400) is True


def test_dedupe_purge_removes_expired() -> None:
    dedupe = EventDeduplicator(ttl_seconds=60)
    dedupe.first_seen("evt_a", now=100)
    dedupe.first_seen("evt_b", now=200)
    assert dedupe.purge(now=200) == 1
    assert dedupe.purge(now=200) == 0


def test_dedupe_rejects_empty_event_id() -> None:
    with pytest.raises(ValueError):
        EventDeduplicator().first_seen("")
