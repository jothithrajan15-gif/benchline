from __future__ import annotations
import asyncio
from collections import defaultdict
from fastapi import WebSocket

class ConnectionManager:
    def __init__(self):
        self.events: dict[str, set[WebSocket]] = defaultdict(set)
        self.tickets: dict[str, set[WebSocket]] = defaultdict(set)
        self.lock = asyncio.Lock()

    async def connect_event(self, event_id: str, websocket: WebSocket):
        await websocket.accept()
        async with self.lock: self.events[event_id].add(websocket)

    async def connect_ticket(self, ticket_id: str, websocket: WebSocket):
        await websocket.accept()
        async with self.lock: self.tickets[ticket_id].add(websocket)

    async def disconnect(self, websocket: WebSocket):
        async with self.lock:
            for bucket in (self.events, self.tickets):
                for key in list(bucket.keys()):
                    bucket[key].discard(websocket)
                    if not bucket[key]: bucket.pop(key, None)

    async def _send(self, sockets: set[WebSocket], payload: dict):
        stale = []
        for socket in list(sockets):
            try: await socket.send_json(payload)
            except Exception: stale.append(socket)
        for socket in stale: await self.disconnect(socket)

    async def publish(self, event_id: str, ticket_id: str, payload: dict):
        async with self.lock:
            event_sockets = set(self.events.get(event_id, set()))
            ticket_sockets = set(self.tickets.get(ticket_id, set()))
        await self._send(event_sockets, payload)
        await self._send(ticket_sockets, payload)

manager = ConnectionManager()
