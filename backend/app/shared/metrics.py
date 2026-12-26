"""进程内 Prometheus 指标注册表。

此前 ``/metrics`` 只有 WS 连接数一条，无法回答「哪个 provider 慢、哪个接口在
报错、LLM 花了多少 token」。本模块提供轻量的 counter/gauge/histogram 三件套，
指标由业务代码就地埋点，``/metrics`` 统一导出，避免引入额外依赖。

所有写入都假设在 asyncio 单事件循环内发生；导出时按字典快照渲染，即使导出
期间有新增指标也不会破坏响应。
"""

from __future__ import annotations

import math
from typing import Iterable


def _labels_key(labels: dict[str, str] | None) -> tuple[tuple[str, str], ...]:
    return tuple(sorted((labels or {}).items()))


def _escape_label(value: object) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _labels_text(labels: tuple[tuple[str, str], ...]) -> str:
    if not labels:
        return ""
    body = ",".join(f'{key}="{_escape_label(value)}"' for key, value in labels)
    return "{" + body + "}"


class Registry:
    def __init__(self) -> None:
        self._counters: dict[str, dict[tuple[tuple[str, str], ...], float]] = {}
        self._gauges: dict[str, dict[tuple[tuple[str, str], ...], float]] = {}
        self._histograms: dict[str, dict[tuple[tuple[str, str], ...], dict[str, object]]] = {}
        self._help: dict[str, str] = {}

    def describe(self, name: str, help_text: str) -> None:
        self._help[name] = help_text

    def inc(self, name: str, labels: dict[str, str] | None = None, value: float = 1.0, help_text: str = "") -> None:
        if help_text:
            self.describe(name, help_text)
        key = _labels_key(labels)
        series = self._counters.setdefault(name, {})
        series[key] = series.get(key, 0.0) + value

    def set(self, name: str, value: float, labels: dict[str, str] | None = None, help_text: str = "") -> None:
        if help_text:
            self.describe(name, help_text)
        self._gauges.setdefault(name, {})[_labels_key(labels)] = float(value)

    def observe(self, name: str, value: float, labels: dict[str, str] | None = None, buckets: Iterable[float] | None = None, help_text: str = "") -> None:
        if help_text:
            self.describe(name, help_text)
        key = _labels_key(labels)
        series = self._histograms.setdefault(name, {})
        bucket_list = sorted(buckets or [0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0])
        entry = series.setdefault(key, {"buckets": {b: 0 for b in bucket_list}, "count": 0, "sum": 0.0})
        entry["count"] = int(entry["count"]) + 1
        entry["sum"] = float(entry["sum"]) + value
        counts = entry["buckets"]
        for bucket in bucket_list:
            if value <= bucket:
                counts[bucket] = counts.get(bucket, 0) + 1
                break

    def counter_value(self, name: str, labels: dict[str, str] | None = None) -> float:
        return self._counters.get(name, {}).get(_labels_key(labels), 0.0)

    def gauge_value(self, name: str, labels: dict[str, str] | None = None) -> float:
        return self._gauges.get(name, {}).get(_labels_key(labels), 0.0)

    def snapshot(self) -> dict[str, object]:
        return {
            "counters": {name: dict(series) for name, series in self._counters.items()},
            "gauges": {name: dict(series) for name, series in self._gauges.items()},
            "histograms": {name: dict(series) for name, series in self._histograms.items()},
        }

    def render(self) -> str:
        lines: list[str] = []
        for name, series in self._counters.items():
            lines.append(f"# HELP {name} {self._help.get(name, name)}")
            lines.append(f"# TYPE {name} counter")
            for labels, value in series.items():
                lines.append(f"{name}{_labels_text(labels)} {value:g}")
        for name, series in self._gauges.items():
            lines.append(f"# HELP {name} {self._help.get(name, name)}")
            lines.append(f"# TYPE {name} gauge")
            for labels, value in series.items():
                lines.append(f"{name}{_labels_text(labels)} {value:g}")
        for name, series in self._histograms.items():
            lines.append(f"# HELP {name} {self._help.get(name, name)}")
            lines.append(f"# TYPE {name} histogram")
            for labels, entry in series.items():
                cumulative = 0
                for bucket, count in sorted(entry["buckets"].items()):  # type: ignore[union-attr]
                    cumulative += count
                    if math.isinf(bucket):
                        le = "+Inf"
                    else:
                        le = f"{bucket:g}"
                    pairs = ",".join(f'{k}="{_escape_label(v)}"' for k, v in labels)
                    suffix = f",{pairs}" if pairs else ""
                    lines.append(f"{name}_bucket{{le=\"{le}\"{suffix}}} {cumulative}")
                lines.append(f"{name}_count{_labels_text(labels)} {entry['count']}")
                lines.append(f"{name}_bucket{{le=\"+Inf\"{suffix}}} {entry['count']}")
                lines.append(f"{name}_sum{_labels_text(labels)} {entry['sum']:g}")
        return "\n".join(lines) + "\n"


registry = Registry()


def inc(name: str, labels: dict[str, str] | None = None, value: float = 1.0, help_text: str = "") -> None:
    registry.inc(name, labels, value, help_text)


def set_gauge(name: str, value: float, labels: dict[str, str] | None = None, help_text: str = "") -> None:
    registry.set(name, value, labels, help_text)


def observe(name: str, value: float, labels: dict[str, str] | None = None, buckets: Iterable[float] | None = None, help_text: str = "") -> None:
    registry.observe(name, value, labels, buckets, help_text)
