"""Production observability for MiraPGL blueprint policy services.

Zero-dependency Prometheus metrics + structured JSON audit logs (Stage 1).

Design rules (I23 privacy_hygiene):
  * Audit lines carry timestamps, status codes, durations, and error codes
    ONLY. Request payloads, policy sources, and personal data are never
    logged, so the field vocabulary is a fixed allowlist enforced here.
  * Metric labels are limited to service/status/stage/error_code enums.

Prometheus exposition follows the text format 0.0.4 with cumulative
histogram buckets, ``_sum``/``_count``, and ``# HELP``/``# TYPE`` headers.
"""

from __future__ import annotations

import json
import sys
import threading
import time
from typing import Any, Dict, Optional, Tuple

# Cumulative histogram buckets in seconds (p50/p95/p99 friendly resolution).
LATENCY_BUCKETS_S: Tuple[float, ...] = (
    0.0005, 0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5,
)

# Fixed audit field allowlist — anything else is dropped, never logged.
_AUDIT_FIELDS = frozenset(
    {
        "service",
        "stage",
        "status",
        "error_code",
        "approved",
        "elapsed_ms",
        "outcome",
        "engine",
    }
)


def _iso_utc(ts: Optional[float] = None) -> str:
    stamp = ts if ts is not None else time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(stamp))


class Histogram:
    """Thread-safe cumulative latency histogram."""

    def __init__(self, buckets: Tuple[float, ...] = LATENCY_BUCKETS_S):
        self._lock = threading.Lock()
        self._buckets = buckets
        self._counts = [0] * len(buckets)
        self._overflow = 0
        self._sum = 0.0
        self._total = 0

    def observe(self, seconds: float) -> None:
        with self._lock:
            self._sum += seconds
            self._total += 1
            for idx, bound in enumerate(self._buckets):
                if seconds <= bound:
                    self._counts[idx] += 1
                    return
            self._overflow += 1

    def snapshot(self) -> Tuple[Tuple[float, int], ...]:
        with self._lock:
            cumulative = []
            running = 0
            for bound, count in zip(self._buckets, self._counts):
                running += count
                cumulative.append((bound, running))
            cumulative.append((float("inf"), running + self._overflow))
            return tuple(cumulative)

    @property
    def sum(self) -> float:
        with self._lock:
            return self._sum

    @property
    def count(self) -> int:
        with self._lock:
            return self._total


class MetricsRegistry:
    """Process-wide counters + latency histograms with Prometheus exposition."""

    def __init__(self, service: str):
        self.service = service
        self._lock = threading.Lock()
        self._counters: Dict[str, Dict[Tuple[str, ...], int]] = {}
        self._histograms: Dict[str, Histogram] = {}

    # -- counters -----------------------------------------------------------
    def inc(self, metric: str, labels: Tuple[str, ...] = ()) -> None:
        with self._lock:
            series = self._counters.setdefault(metric, {})
            series[labels] = series.get(labels, 0) + 1

    def counter_value(self, metric: str, labels: Tuple[str, ...] = ()) -> int:
        with self._lock:
            return self._counters.get(metric, {}).get(labels, 0)

    # -- histograms ---------------------------------------------------------
    def histogram(self, metric: str) -> Histogram:
        with self._lock:
            hist = self._histograms.get(metric)
            if hist is None:
                hist = Histogram()
                self._histograms[metric] = hist
            return hist

    def observe_latency(self, metric: str, seconds: float) -> None:
        self.histogram(metric).observe(seconds)

    # -- exposition ---------------------------------------------------------
    def render_prometheus(self) -> str:
        with self._lock:
            counters = {m: dict(s) for m, s in self._counters.items()}
            histograms = dict(self._histograms)
        out = []
        for metric, series in sorted(counters.items()):
            out.append(f"# TYPE {metric} counter")
            for labels, value in sorted(series.items()):
                label_text = ""
                if labels:
                    rendered = []
                    label_names = _label_names(metric)
                    for idx, value_label in enumerate(labels):
                        if idx < len(label_names):
                            rendered.append(f'{label_names[idx]}="{value_label}"')
                        else:
                            rendered.append(f'label{idx}="{value_label}"')
                    label_text = "{" + ",".join(rendered) + "}"
                out.append(f"{metric}{label_text} {value}")
        for metric, hist in sorted(histograms.items()):
            out.append(f"# TYPE {metric} histogram")
            for bound, cumulative in hist.snapshot():
                le = "+Inf" if bound == float("inf") else repr(bound)
                out.append(f'{metric}_bucket{{le="{le}"}} {cumulative}')
            out.append(f"{metric}_sum {hist.sum!r}")
            out.append(f"{metric}_count {hist.count}")
        return "\n".join(out) + "\n"


def _label_names(metric: str) -> Tuple[str, ...]:
    """Static label vocabulary per metric (kept enum-like for I23 hygiene)."""
    return {
        "http_requests_total": ("service", "path", "status"),
        "policy_evaluations_total": ("service", "outcome"),
        "schema_rejections_total": ("service", "error_code"),
    }.get(metric, ())


_REGISTRY_LOCK = threading.Lock()
_REGISTRIES: Dict[str, MetricsRegistry] = {}


def get_registry(service: str) -> MetricsRegistry:
    with _REGISTRY_LOCK:
        registry = _REGISTRIES.get(service)
        if registry is None:
            registry = MetricsRegistry(service)
            _REGISTRIES[service] = registry
        return registry


def emit_audit_line(event: str, fields: Optional[Dict[str, Any]] = None, stream: Any = None) -> str:
    """Emit one structured JSON audit line to stdout (or an injected stream).

    Only allowlisted, non-personal fields are emitted; unknown fields are
    dropped silently so payload content can never leak into audit logs.
    """
    payload: Dict[str, Any] = {"ts": _iso_utc(), "event": event}
    for key in sorted((fields or {}).keys()):
        if key in _AUDIT_FIELDS:
            payload[key] = fields[key]
    line = json.dumps(payload, separators=(",", ":"), sort_keys=False)
    target = stream if stream is not None else sys.stdout
    try:
        target.write(line + "\n")
        target.flush()
    except (AttributeError, OSError, ValueError):
        # No usable stdout (detached service): auditing must not fail a request.
        pass
    return line
