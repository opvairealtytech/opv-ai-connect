"""In-process sanitized communication delivery metrics."""

from collections import defaultdict
from threading import Lock


class CommunicationMetrics:
    def __init__(self) -> None:
        self._counts: dict[str, int] = defaultdict(int)
        self._lock = Lock()

    def record(self, outcome: str) -> None:
        if outcome not in {
            "acceptance",
            "delivery",
            "delayed",
            "failure",
            "bounce",
            "complaint",
            "retry",
            "ambiguous",
            "duplicate",
            "unknown_reference",
            "ambiguous_reference",
            "already_processed",
            "stale",
            "rejected_signature",
            "malformed",
        }:
            return
        with self._lock:
            self._counts[outcome] += 1

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(self._counts)
