"""Core engine: event bus, event loop, queue manager, and state persistence."""

from src.core.event_bus import EventBus, Event, EventType

# These modules are built by Session 2 and may not exist yet.
# Import them conditionally so that Session 4 code can run independently.
try:
    from src.core.queue_manager import QueueManager
except ImportError:
    QueueManager = None  # type: ignore[assignment,misc]

try:
    from src.core.memory import EventMemory
except ImportError:
    EventMemory = None  # type: ignore[assignment,misc]

__all__ = [
    "EventBus",
    "Event",
    "EventType",
    "QueueManager",
    "EventMemory",
]
