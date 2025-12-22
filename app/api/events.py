"""Utilities for emitting AG-UI compatible Server-Sent Events."""
from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import AsyncIterator, Awaitable, Callable, Dict, Optional

from fastapi import HTTPException

from .models import AGEvent, AGEventKind


class EventStream:
    """In-memory broker for Server-Sent Events scoped by run identifier."""

    def __init__(self) -> None:
        self._subscribers: Dict[str, list[asyncio.Queue[AGEvent]]] = {}
        self._lock = asyncio.Lock()

    async def publish(self, run_id: str, event: AGEvent) -> None:
        async with self._lock:
            queues = list(self._subscribers.get(run_id, []))
        for queue in queues:
            await queue.put(event)

    async def subscribe(self, run_id: str) -> AsyncIterator[AGEvent]:
        queue: asyncio.Queue[AGEvent] = asyncio.Queue()
        async with self._lock:
            self._subscribers.setdefault(run_id, []).append(queue)
        try:
            while True:
                event = await queue.get()
                yield event
        finally:
            async with self._lock:
                subscribers = self._subscribers.get(run_id)
                if subscribers and queue in subscribers:
                    subscribers.remove(queue)
                if subscribers == []:
                    self._subscribers.pop(run_id, None)


event_stream = EventStream()


def make_event(
    *,
    run_id: str,
    kind: AGEventKind,
    sender: str,
    body: Dict,
    event_id: Optional[str] = None,
    ts: Optional[int] = None,
) -> AGEvent:
    """Helper to construct an :class:`AGEvent` with defaults."""

    return AGEvent(
        id=event_id or f"evt_{uuid.uuid4().hex[:12]}",
        run_id=run_id,
        kind=kind,
        ts=ts or int(time.time()),
        sender=sender,  # type: ignore[arg-type]
        body=body,
    )


async def emit_and_log(
    *,
    run_id: str,
    kind: AGEventKind,
    sender: str,
    body: Dict,
    audit_log: Callable[[AGEvent], Awaitable[None]],
) -> None:
    event = make_event(run_id=run_id, kind=kind, sender=sender, body=body)
    await event_stream.publish(run_id, event)
    await audit_log(event)


async def sse_iterator(run_id: str) -> AsyncIterator[str]:
    async for event in event_stream.subscribe(run_id):
        payload = event.model_dump()
        yield f"id: {payload['id']}\n"
        yield f"event: {payload['kind']}\n"
        yield f"data: {json.dumps(payload)}\n\n"


def ensure_run(run_id: Optional[str]) -> str:
    if not run_id:
        raise HTTPException(status_code=400, detail="run_id required")
    return run_id
