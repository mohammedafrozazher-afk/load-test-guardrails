"""Watch live load-test results and decide when to stop.

The guard keeps a rolling window of recent requests. If the error rate or the
p95/p99 latency in that window crosses the SLO, it returns a stop decision,
and the load test shuts itself down before it can hurt real users.
"""

from __future__ import annotations

import json
import math
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class SLO:
    max_error_rate: float = 0.01
    max_p95_ms: float = 500.0
    max_p99_ms: float = 1200.0
    window_s: float = 30.0
    min_requests: int = 50
    breaches_to_stop: int = 2  # consecutive bad checks before stopping, to ignore one-off blips


@dataclass
class Decision:
    stop: bool
    reason: str | None
    requests: int
    error_rate: float
    p95_ms: float
    p99_ms: float


def percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    k = max(0, math.ceil(pct / 100 * len(sorted_values)) - 1)
    return sorted_values[k]


@dataclass
class SLOGuard:
    slo: SLO = field(default_factory=SLO)
    clock: callable = time.monotonic
    _window: deque = field(default_factory=deque, init=False, repr=False)
    _consecutive: int = field(default=0, init=False)
    history: list[Decision] = field(default_factory=list, init=False)
    stopped_reason: str | None = field(default=None, init=False)

    def record(self, latency_ms: float, ok: bool) -> None:
        now = self.clock()
        self._window.append((now, latency_ms, ok))
        self._trim(now)

    def _trim(self, now: float) -> None:
        cutoff = now - self.slo.window_s
        while self._window and self._window[0][0] < cutoff:
            self._window.popleft()

    def check(self) -> Decision:
        self._trim(self.clock())
        n = len(self._window)
        latencies = sorted(lat for _, lat, _ in self._window)
        errors = sum(1 for _, _, ok in self._window if not ok)
        error_rate = errors / n if n else 0.0
        p95, p99 = percentile(latencies, 95), percentile(latencies, 99)

        reason = None
        if n >= self.slo.min_requests:
            if error_rate > self.slo.max_error_rate:
                reason = f"error rate {error_rate:.2%} > {self.slo.max_error_rate:.2%}"
            elif p95 > self.slo.max_p95_ms:
                reason = f"p95 {p95:.0f} ms > {self.slo.max_p95_ms:.0f} ms"
            elif p99 > self.slo.max_p99_ms:
                reason = f"p99 {p99:.0f} ms > {self.slo.max_p99_ms:.0f} ms"

        self._consecutive = self._consecutive + 1 if reason else 0
        stop = self._consecutive >= self.slo.breaches_to_stop
        if stop and not self.stopped_reason:
            self.stopped_reason = reason
        decision = Decision(stop, reason, n, error_rate, p95, p99)
        self.history.append(decision)
        return decision

    def write_report(self, path: str | Path, users_at_stop: int | None = None) -> dict:
        peak_ok = [d for d in self.history if d.reason is None and d.requests >= self.slo.min_requests]
        report = {
            "slo": asdict(self.slo),
            "result": "stopped_on_slo_breach" if self.stopped_reason else "passed",
            "stop_reason": self.stopped_reason,
            "users_at_stop": users_at_stop,
            "checks": len(self.history),
            "worst_p95_ms": max((d.p95_ms for d in self.history), default=0.0),
            "worst_error_rate": max((d.error_rate for d in self.history), default=0.0),
            "last_healthy_check": asdict(peak_ok[-1]) if peak_ok else None,
        }
        Path(path).write_text(json.dumps(report, indent=2), encoding="utf-8")
        return report
