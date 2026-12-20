"""Rigs that dial this server (duet.conductor.link.dialed): a rig behind a home router
opens this WebSocket itself and keeps it open, so that a practice can play it as
``rig://<device id>`` (docs/device-api.md, "Dialing a server")."""

from __future__ import annotations

from fastapi import APIRouter, WebSocket, status

from duet.conductor.link.dialed import DIALED

router = APIRouter()

RIG_HEADER = "x-duet-rig"  # the rig's device id
BEARER = "Bearer "


def bearer(authorization: str | None) -> str | None:
    """The key in ``Authorization: Bearer <key>``."""
    if authorization is None or not authorization.startswith(BEARER):
        return None
    return authorization[len(BEARER) :]


@router.websocket("/v1/rigs/link")
async def rig_link(websocket: WebSocket) -> None:
    """A rig dials in with its device id (``X-Duet-Rig``) and its key (``Authorization:
    Bearer``, as ``DUET_RIG_KEYS`` has it); a rig this server does not know is refused
    before the socket opens."""
    ctx = websocket.app.state.ctx
    device_id = websocket.headers.get(RIG_HEADER, "")
    if not ctx.rig_keys.admits(device_id, bearer(websocket.headers.get("authorization"))):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    await websocket.accept()
    await DIALED.serve(device_id, websocket)
