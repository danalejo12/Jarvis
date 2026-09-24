from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import RLock
from typing import Any, Callable

@dataclass(frozen=True)
class Event:
    type: str
    payload: dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

class EventBus:
    """Bus síncrono, thread-safe e independiente de cualquier toolkit GUI."""
    def __init__(self) -> None:
        self._subscribers: dict[str, list[Callable[[Event], None]]] = {}
        self._lock = RLock()

    def subscribe(self, event_type: str, callback: Callable[[Event], None]) -> None:
        with self._lock: self._subscribers.setdefault(event_type, []).append(callback)
    def unsubscribe(self, event_type: str, callback: Callable[[Event], None]) -> None:
        with self._lock:
            if callback in self._subscribers.get(event_type, []): self._subscribers[event_type].remove(callback)
    def publish(self, event: Event) -> None:
        with self._lock: callbacks = tuple(self._subscribers.get(event.type, ())) + tuple(self._subscribers.get("*", ()))
        for callback in callbacks: callback(event)
