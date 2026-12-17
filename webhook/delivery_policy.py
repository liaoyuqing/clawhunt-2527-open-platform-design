"""Webhook 投递策略：重试节奏、可重试判定与 event_id 去重。

口径（与设计文档第 5 节 Webhook 一致）：

- 首次投递失败后最多再试 5 次，合计最多 6 次；
- 退避间隔为 60s、300s、1800s、7200s、21600s，累计 8 小时 36 分，
  全部落在 24 小时窗口内；生产实现另加 ±20% 抖动，本模块给出无抖动基准；
- 2xx 视为成功；408/425/429 与 5xx 可重试；其余 4xx 不重试（410 直接停用端点）；
- 消费端必须按 ``event_id`` 去重，保留窗口不少于 24 小时。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

MAX_ATTEMPTS = 6
BACKOFF_SECONDS: tuple[int, ...] = (60, 300, 1800, 7200, 21600)
RETRY_WINDOW_SECONDS = 24 * 60 * 60
DEDUPE_TTL_SECONDS = 24 * 60 * 60
RETRYABLE_STATUS = frozenset({408, 425, 429})


def retry_delays() -> tuple[int, ...]:
    """返回首次失败后的 5 个退避间隔（秒）。"""
    return BACKOFF_SECONDS


def attempt_schedule(first_attempt_ts: int) -> list[int]:
    """返回 6 次尝试的计划时间戳（秒），首项即首次投递时间。"""
    schedule = [int(first_attempt_ts)]
    for delay in BACKOFF_SECONDS:
        schedule.append(schedule[-1] + delay)
    return schedule


def should_retry(status_code: int) -> bool:
    """按响应状态判定是否重试；网络错误由调用方按可重试处理。"""
    code = int(status_code)
    if 200 <= code < 300:
        return False
    if code in RETRYABLE_STATUS:
        return True
    return 500 <= code < 600


@dataclass
class EventDeduplicator:
    """按 event_id 的最短保留窗口去重；进程内实现，生产中换成 Redis SETNX。"""

    ttl_seconds: int = DEDUPE_TTL_SECONDS
    _seen: dict[str, int] = field(default_factory=dict)

    def first_seen(self, event_id: str, now: int | None = None) -> bool:
        """首次见到返回 True；窗口内重复返回 False。空 event_id 抛 ValueError。"""
        if not event_id:
            raise ValueError("event_id 不能为空")
        current = int(time.time()) if now is None else int(now)
        seen_at = self._seen.get(event_id)
        if seen_at is not None and current - seen_at < self.ttl_seconds:
            return False
        self._seen[event_id] = current
        return True

    def purge(self, now: int | None = None) -> int:
        """清理过期条目，返回清理条数。"""
        current = int(time.time()) if now is None else int(now)
        expired = [
            key for key, seen_at in self._seen.items()
            if current - seen_at >= self.ttl_seconds
        ]
        for key in expired:
            del self._seen[key]
        return len(expired)
