"""In-process pub/sub:engine(worker thread)發事件,SSE handler(event loop)收。"""
import asyncio
from collections import defaultdict


class RunEventBus:
    def __init__(self) -> None:
        self._subs: dict[str, list[asyncio.Queue]] = defaultdict(list)
        self._loop: asyncio.AbstractEventLoop | None = None

    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def subscribe(self, run_id: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self._subs[run_id].append(q)
        return q

    def unsubscribe(self, run_id: str, q: asyncio.Queue) -> None:
        if q in self._subs.get(run_id, []):
            self._subs[run_id].remove(q)

    def publish(self, run_id: str, event: dict) -> None:
        for q in list(self._subs.get(run_id, [])):
            if self._loop is not None:
                self._loop.call_soon_threadsafe(q.put_nowait, event)
            else:
                q.put_nowait(event)


bus = RunEventBus()
