"""WebSocket connection manager for experiment sessions."""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from fastapi import WebSocket
from starlette.websockets import WebSocketDisconnect, WebSocketState

logger = logging.getLogger(__name__)


class WebSocketManager:
    def __init__(self) -> None:
        # session_id -> participant_id -> WebSocket
        self._connections: dict[str, dict[str, WebSocket]] = {}

    def _session_key(self, session_id: UUID | str) -> str:
        return str(session_id)

    def _participant_key(self, participant_id: UUID | str) -> str:
        return str(participant_id)

    async def connect(
        self, websocket: WebSocket, session_id: UUID | str, participant_id: UUID | str
    ) -> None:
        await websocket.accept()
        sid = self._session_key(session_id)
        pid = self._participant_key(participant_id)
        self._connections.setdefault(sid, {})
        # Replace any stale connection for the same participant (reconnection).
        old = self._connections[sid].get(pid)
        if old is not None and old is not websocket:
            try:
                await old.close(code=1000)
            except Exception:  # noqa: BLE001
                pass
        self._connections[sid][pid] = websocket
        logger.info("WS connected session=%s participant=%s", sid, pid)

    def disconnect(
        self,
        session_id: UUID | str,
        participant_id: UUID | str,
        websocket: WebSocket | None = None,
    ) -> bool:
        """
        Remove a connection. If `websocket` is provided, only disconnect when it
        is still the active socket — prevents a stale reconnect handler from
        wiping the replacement connection.
        """
        sid = self._session_key(session_id)
        pid = self._participant_key(participant_id)
        session_conns = self._connections.get(sid)
        if not session_conns:
            return False
        current = session_conns.get(pid)
        if current is None:
            return False
        if websocket is not None and current is not websocket:
            return False
        session_conns.pop(pid, None)
        if not session_conns:
            self._connections.pop(sid, None)
        logger.info("WS disconnected session=%s participant=%s", sid, pid)
        return True

    def is_connected(self, session_id: UUID | str, participant_id: UUID | str) -> bool:
        sid = self._session_key(session_id)
        pid = self._participant_key(participant_id)
        return pid in self._connections.get(sid, {})

    def connection_count(self) -> int:
        return sum(len(participants) for participants in self._connections.values())

    async def send_personal(
        self, session_id: UUID | str, participant_id: UUID | str, event: dict[str, Any]
    ) -> None:
        sid = self._session_key(session_id)
        pid = self._participant_key(participant_id)
        websocket = self._connections.get(sid, {}).get(pid)
        if websocket is None:
            return
        await self._safe_send(websocket, event, sid, pid)

    async def broadcast(self, session_id: UUID | str, event: dict[str, Any]) -> None:
        sid = self._session_key(session_id)
        connections = list(self._connections.get(sid, {}).items())
        for pid, websocket in connections:
            await self._safe_send(websocket, event, sid, pid)

    async def _safe_send(
        self, websocket: WebSocket, event: dict[str, Any], session_id: str, participant_id: str
    ) -> None:
        try:
            if websocket.client_state != WebSocketState.CONNECTED:
                self.disconnect(session_id, participant_id, websocket=websocket)
                return
            await websocket.send_json(event)
        except (WebSocketDisconnect, RuntimeError) as exc:
            logger.warning(
                "Failed to send to session=%s participant=%s: %s",
                session_id,
                participant_id,
                exc,
            )
            self.disconnect(session_id, participant_id, websocket=websocket)
        except Exception as exc:  # noqa: BLE001
            logger.exception(
                "Unexpected WS send error session=%s participant=%s: %s",
                session_id,
                participant_id,
                exc,
            )
            self.disconnect(session_id, participant_id, websocket=websocket)


ws_manager = WebSocketManager()
