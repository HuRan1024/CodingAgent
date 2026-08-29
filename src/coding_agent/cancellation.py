"""Thread-safe cooperative cancellation primitives."""

from __future__ import annotations

import threading


class CancellationToken:
    """An idempotent cancellation flag safe to share across worker threads."""

    def __init__(self) -> None:
        self._event = threading.Event()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def cancel(self) -> None:
        self._event.set()
