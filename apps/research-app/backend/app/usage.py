"""當日平台總 token 計數(記憶體;啟動 seed,終態累加,跨日自動 rescan)。日界=UTC。"""
import threading
from datetime import datetime, timezone

from . import models

_lock = threading.Lock()
_day: str | None = None
_total: int = 0


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _rescan() -> int:
    day = _today()
    return sum(r.tokens_used or 0 for r in models.list_runs()
               if (r.created_at or "").startswith(day))


def seed_today() -> None:
    global _day, _total
    with _lock:
        _day, _total = _today(), _rescan()


def add(tokens: int) -> None:
    global _day, _total
    with _lock:
        if _day != _today():
            _day, _total = _today(), _rescan()
        else:
            _total += max(0, tokens)


def today_total() -> int:
    global _day, _total
    with _lock:
        if _day != _today():
            _day, _total = _today(), _rescan()
        return _total
