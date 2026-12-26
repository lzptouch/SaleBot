"""图像识别监控（移植源系统 monitor/store、errors、timings、switches、decorators）。

全部指标走 SaleBot 自研 `core.metrics.registry`（`/metrics` 已导出），不新增未导出的官方客户端指标。
"""

from __future__ import annotations

import functools
import threading
import time
from collections import OrderedDict, deque
from datetime import UTC, datetime
from typing import Any

from app.shared import metrics
from app.shared.config import settings

# ---- 14 个指标 ----
REQUESTS_TOTAL = "salebot_image_requests_total"
DURATION_SECONDS = "salebot_image_duration_seconds"
CONTENT_KEY_HIT = "salebot_image_content_key_hit_total"
CONTENT_KEY_MISS = "salebot_image_content_key_miss_total"
SINGLEFLIGHT_TOTAL = "salebot_image_singleflight_total"
MODEL_CALLS_TOTAL = "salebot_image_model_calls_total"
MODEL_SECONDS = "salebot_image_model_seconds"
FAIL_COOLDOWN_HIT = "salebot_image_fail_cooldown_hit_total"
GATE_BLOCK_TOTAL = "salebot_image_gate_block_total"
TRUNCATED_TOTAL = "salebot_image_truncated_total"
PERSIST_TOTAL = "salebot_image_persist_total"
INFLIGHT_GAUGE = "salebot_image_inflight"
REJECTED_TOTAL = "salebot_image_rejected_total"


class ImageSwitchboard:
    """运行时开关（内存态，重启复位）。"""

    def __init__(self) -> None:
        self._values: dict[str, bool] = {
            "cache_enabled": True,
            "fail_cooldown_enabled": True,
            "persist_enabled": settings.image.persistence_enabled,
        }

    def get(self, name: str) -> bool:
        return self._values.get(name, False)

    def update(self, values: dict[str, Any]) -> dict[str, bool]:
        for key in self._values:
            if key in values:
                self._values[key] = bool(values[key])
        return dict(self._values)

    def snapshot(self) -> dict[str, bool]:
        return dict(self._values)


switches = ImageSwitchboard()


class ImageErrorStore:
    """错误明细环形缓冲 + 分钟桶 + 位置/消息指纹聚合。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._details: deque[dict[str, Any]] = deque(maxlen=max(10, settings.image.monitor_error_buffer_size))
        self._buckets: OrderedDict[str, int] = OrderedDict()
        self._fingerprints: dict[str, int] = {}

    def record(self, *, stage: str, message: str, level: str = "WARNING", trace_id: str = "") -> None:
        threshold = 30 if settings.image.monitor_error_min_level == "ERROR" else 20
        level_num = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40}.get(level.upper(), 30)
        if level_num < threshold:
            return
        now = datetime.now(UTC)
        bucket_key = now.strftime("%Y-%m-%dT%H:%M:00Z")
        detail = {
            "ts": now.isoformat(),
            "stage": stage,
            "level": level.upper(),
            "message": message[: settings.image.monitor_message_max_len],
            "trace_id": trace_id,
            "fingerprint": f"{stage}:{message[:60]}",
        }
        with self._lock:
            self._details.appendleft(detail)
            self._buckets[bucket_key] = self._buckets.get(bucket_key, 0) + 1
            while len(self._buckets) > settings.image.monitor_error_bucket_keep:
                self._buckets.popitem(last=False)
            fp = detail["fingerprint"]
            self._fingerprints[fp] = self._fingerprints.get(fp, 0) + 1

    def list_errors(self, *, stage: str = "", limit: int = 50) -> dict[str, Any]:
        with self._lock:
            items = [d for d in self._details if not stage or d["stage"] == stage][:limit]
            aggregated = sorted(self._fingerprints.items(), key=lambda kv: kv[1], reverse=True)[:20]
            total_matched = len([d for d in self._details if not stage or d["stage"] == stage])
        return {
            "total": total_matched,
            "aggregated_total": sum(self._fingerprints.values()),
            "truncated": total_matched > limit,
            "items": items,
            "aggregated": [{"fingerprint": k, "count": v} for k, v in aggregated],
        }

    def timeline(self) -> list[dict[str, Any]]:
        with self._lock:
            return [{"minute": k, "count": v} for k, v in reversed(self._buckets.items())]


error_store = ImageErrorStore()


class StageTimings:
    """各阶段耗时滚动窗口（分位数）。"""

    def __init__(self, maxlen: int = 256) -> None:
        self._lock = threading.Lock()
        self._samples: dict[str, deque[float]] = {}
        self._maxlen = maxlen

    def record(self, stage: str, seconds: float) -> None:
        with self._lock:
            dq = self._samples.setdefault(stage, deque(maxlen=self._maxlen))
            dq.append(seconds)

    def snapshot(self) -> dict[str, dict[str, float | int]]:
        with self._lock:
            out: dict[str, dict[str, float | int]] = {}
            for stage, dq in self._samples.items():
                if not dq:
                    continue
                arr = sorted(dq)
                n = len(arr)
                out[stage] = {
                    "count": n,
                    "avg": round(sum(arr) / n, 4),
                    "p50": arr[min(n - 1, int(n * 0.5))],
                    "p95": arr[min(n - 1, int(n * 0.95))],
                    "p99": arr[min(n - 1, int(n * 0.99))],
                }
            return out


timings = StageTimings()


def timed_node(stage: str, predicate: Any = None):
    """节点计时装饰器：写 `node_timings[stage]` 并记录到 `timings` / Registry。"""

    def deco(fn):
        @functools.wraps(fn)
        async def wrapper(state, *args, **kwargs):
            if predicate is not None and not predicate(state):
                return await fn(state, *args, **kwargs)
            start = time.perf_counter()
            result = await fn(state, *args, **kwargs)
            elapsed = time.perf_counter() - start
            metrics.observe(DURATION_SECONDS, elapsed, {"stage": stage})
            timings.record(stage, elapsed)
            merged = {**(getattr(state, "node_timings", None) or {}), stage: elapsed}
            if isinstance(result, dict):
                return {**result, "node_timings": merged}
            return result

        return wrapper

    return deco
