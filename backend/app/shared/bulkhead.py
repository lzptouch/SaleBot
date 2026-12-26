"""并发舱壁：限制上游并发，超限时快速拒绝。"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager


class BulkheadRejected(RuntimeError):
    pass


class Bulkhead:
    def __init__(self, *, limit: int, name: str, acquire_timeout: float = 10.0, inflight_gauge=None, rejected_counter=None) -> None:
        self.limit = max(1, limit)
        self.name = name
        self.acquire_timeout = acquire_timeout
        self._sem = asyncio.Semaphore(self.limit)
        self.in_flight = 0
        self.rejected = 0

    @asynccontextmanager
    async def slot(self):
        try:
            await asyncio.wait_for(self._sem.acquire(), timeout=self.acquire_timeout)
        except TimeoutError as exc:
            self.rejected += 1
            raise BulkheadRejected(f"{self.name} bulkhead rejected") from exc
        self.in_flight += 1
        try:
            yield
        finally:
            self.in_flight = max(0, self.in_flight - 1)
            self._sem.release()

    def stats(self) -> dict[str, int]:
        return {"limit": self.limit, "in_flight": self.in_flight, "rejected": self.rejected}
