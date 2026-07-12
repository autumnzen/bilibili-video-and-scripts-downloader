from __future__ import annotations

import json
import queue
import time
from datetime import datetime
from typing import Any

from .models import TaskEvent, TaskState


def now_label() -> str:
    return datetime.now().strftime("%H:%M:%S")


class EventBus:
    def __init__(self) -> None:
        self._queues: dict[str, list[queue.Queue[dict[str, Any]]]] = {}

    def subscribe(self, task_id: str) -> queue.Queue[dict[str, Any]]:
        q: queue.Queue[dict[str, Any]] = queue.Queue()
        self._queues.setdefault(task_id, []).append(q)
        return q

    def unsubscribe(self, task_id: str, q: queue.Queue[dict[str, Any]]) -> None:
        queues = self._queues.get(task_id, [])
        if q in queues:
            queues.remove(q)

    def publish(self, task: TaskState, event: TaskEvent) -> None:
        event.at = event.at or now_label()
        task.events.append(event)
        task.current_stage = event.stage
        if event.progress:
            task.total_progress = max(task.total_progress, min(100, event.progress))
        payload = {"task": task.public(), "event": event.__dict__}
        for q in self._queues.get(task.id, []):
            q.put(payload)


def sse_packet(payload: dict[str, Any]) -> bytes:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")


def heartbeat_packet() -> bytes:
    return f": heartbeat {time.time()}\n\n".encode("utf-8")
