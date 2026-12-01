"""The Rig page: the rig's own web app (firmware/web/), the page the ESP32 serves on the
home network, shown as the server's rig serves it. The app loads from the site's origin
through ``/rig/``, which passes each request to the rig's HTTP server (``DUET_RIG_HTTP``).

The site's rig is shared by every visitor, so unless ``DUET_RIG_PROXY_FULL=1``, only reads,
play and stop reach it: what would change it for everyone (its settings and PIN, its
setlist) or stop it until it restarts (the emergency stop latches) is refused."""

from __future__ import annotations

import re

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response

from duet.studio.api.context import Ctx
from duet.studio.api.errors import Problem
from duet.studio.api.pages import page

router = APIRouter()
TIMEOUT_S = 60  # the app's longest wait: a song uploaded over slow Wi-Fi
FORWARDED = ("content-type", "x-duet-pin")  # the request headers the device API reads
PASSES = re.compile(r"api/setlist/\d+/play|api/stop")  # the commands a visitor may send
REFUSED = (  # (what, why), the first that matches; anything else: the last
    (re.compile(r"api/estop"), "the emergency stop latches until the rig restarts, which would "
     "stop the shared rig for every visitor"),
    (re.compile(r"api/settings"), "the shared rig's settings (Wi-Fi, servers, PIN) are not "
     "changed from this site"),
    (re.compile(r"api/setlist/.*"), "songs are not uploaded to or removed from the shared "
     "rig's setlist from this site"),
    (re.compile(r".*"), "only reads, play and stop reach the shared rig from this site"),
)  # fmt: skip


@router.get("/v1/rig", response_class=HTMLResponse)
def rig_page(ctx: Ctx):
    proxy = "full" if ctx.rig_proxy_full else "restricted"
    return page("rig.html", "/v1/rig", {"<!--DUET_RIG_PROXY-->": proxy})


@router.get("/rig/{path:path}")
@router.post("/rig/{path:path}")
@router.put("/rig/{path:path}")
@router.delete("/rig/{path:path}")
async def rig_app(path: str, request: Request, ctx: Ctx) -> Response:
    """The rig's web app and device API (docs/device-api.md), as the rig answers."""
    if ctx.rig is None or ctx.rig.http is None:
        raise Problem("RIG_OFFLINE", "this server has no rig whose web app it can show")
    if not ctx.rig_proxy_full and request.method != "GET" and not PASSES.fullmatch(path):
        raise Problem("RIG_RESTRICTED", next(why for what, why in REFUSED if what.fullmatch(path)))
    url = httpx.URL(f"{ctx.rig.http}/{path}", query=request.url.query.encode())
    headers = {name: value for name, value in request.headers.items() if name in FORWARDED}
    async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
        try:
            reply = await client.request(
                request.method, url, content=await request.body(), headers=headers
            )
        except httpx.TransportError as exc:
            raise Problem("RIG_OFFLINE", "the rig's web app does not answer") from exc
    return Response(reply.content, reply.status_code, media_type=reply.headers.get("content-type"))
