"""Rigs that dial this server (``rig://<device id>``): a rig behind a home router cannot
be reached from the internet, so it opens the WebSocket itself (to ``/v1/rigs/link``,
duet.studio.api.routes.rigs) and keeps it open; a practice then talks to it over that
socket as over any other link.

The rig's socket lives on the server's event loop; each gateway runs its own. A rig
holds one gateway at a time (``DialedRig.attach``), as a rig takes one Hub at a time.
What the rig writes while no gateway is attached is not anyone's, and is dropped.
"""

from __future__ import annotations

import asyncio
import hmac
import threading
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Protocol
from urllib.parse import urlparse

SCHEME = "rig"
_CLOSED = None  # in a gateway's inbox: the rig hung up


class TextSocket(Protocol):
    """The rig's side of the socket, as the server holds it (a Starlette WebSocket)."""

    def iter_text(self) -> AsyncIterator[str]: ...

    async def send_text(self, data: str) -> None: ...

    async def close(self, code: int = 1000) -> None: ...


def is_dialed(url: str) -> bool:
    """Whether ``url`` names a rig that dials this server (``rig://<device id>``)."""
    return url.startswith(f"{SCHEME}://")


def rig_id(url: str) -> str:
    """The device id in ``rig://<device id>``."""
    parts = urlparse(url)
    if parts.scheme != SCHEME or not parts.hostname or parts.path not in ("", "/"):
        raise ValueError(f"expected rig://<device id>, got {url!r}")
    return parts.hostname


def parse_keys(setting: str) -> dict[str, str]:
    """``DUET_RIG_KEYS``: ``<device id>=<key>``, comma-separated, one for each rig that may
    dial in."""
    keys = {}
    for entry in filter(None, (e.strip() for e in setting.split(","))):
        device, sep, key = entry.partition("=")
        if not sep or not device.strip() or not key.strip():
            raise ValueError(f"DUET_RIG_KEYS: expected <device id>=<key>, got {entry!r}")
        keys[device.strip()] = key.strip()
    return keys


@dataclass(frozen=True)
class RigKeys:
    """The rigs that may dial in, and the key each must show: to dial in, and to be
    played by a practice."""

    keys: dict[str, str] = field(default_factory=dict)

    def admits(self, device_id: str, key: str | None) -> bool:
        expected = self.keys.get(device_id)
        return expected is not None and key is not None and hmac.compare_digest(expected, key)


class DialedLink:
    """A gateway's side of a dialed rig: the few methods the gateway uses on any link
    (greeting, send, recv, async for, close), on the gateway's loop."""

    def __init__(self, rig: DialedRig) -> None:
        self._rig = rig
        self._loop = asyncio.get_running_loop()
        self._inbox: asyncio.Queue[str | None] = asyncio.Queue()

    def deliver(self, text: str | None) -> None:
        """From the server's loop: a message the rig wrote (``_CLOSED``: it hung up)."""
        self._loop.call_soon_threadsafe(self._inbox.put_nowait, text)

    async def greeting(self, ask: Callable[[], Awaitable[None]], timeout_s: float) -> str:
        """The rig's greeting, ``ask``ed for once (TimeoutError after ``timeout_s``): the
        rig is running (it dialed in), and asked again, a slow answer would come twice,
        and the second would reach the next practice."""
        await ask()
        return await asyncio.wait_for(self.recv(), timeout_s)

    async def send(self, text: str) -> None:
        await self._rig.send(text)

    async def recv(self) -> str:
        text = await self._inbox.get()
        if text is _CLOSED:
            self._inbox.put_nowait(_CLOSED)  # every later recv hears it too
            raise ConnectionError(f"rig {self._rig.device_id} hung up")
        return text

    def __aiter__(self) -> DialedLink:
        return self

    async def __anext__(self) -> str:
        try:
            return await self.recv()
        except ConnectionError:
            raise StopAsyncIteration from None

    async def close(self) -> None:
        """Let go of the rig, which stays connected for the next practice."""
        self._rig.detach(self)


class DialedRig:
    """One rig that dialed in, while its socket is open."""

    def __init__(self, device_id: str, socket: TextSocket) -> None:
        self.device_id = device_id
        self._socket = socket
        self._loop = asyncio.get_running_loop()  # the server's
        self._lock = threading.Lock()
        self._attached: DialedLink | None = None
        self._open = True

    def attach(self) -> DialedLink:
        """On a gateway's loop: this rig, for that gateway alone."""
        with self._lock:
            if not self._open:
                raise ConnectionError(f"rig {self.device_id} hung up")
            if self._attached is not None:
                raise ConnectionError(f"rig {self.device_id} is busy with another Hub")
            self._attached = DialedLink(self)
            return self._attached

    def detach(self, link: DialedLink) -> None:
        with self._lock:
            if self._attached is link:
                self._attached = None

    async def send(self, text: str) -> None:
        """From a gateway's loop: write to the rig on the server's."""
        sent = asyncio.run_coroutine_threadsafe(self._socket.send_text(text), self._loop)
        await asyncio.wrap_future(sent)

    async def pump(self) -> None:
        """On the server's loop: hand each message the rig writes to the attached gateway,
        until the rig hangs up."""
        try:
            async for text in self._socket.iter_text():
                with self._lock:
                    link = self._attached
                if link is not None:
                    link.deliver(text)
        finally:
            with self._lock:
                self._open, link = False, self._attached
            if link is not None:
                link.deliver(_CLOSED)

    async def hang_up(self) -> None:
        await self._socket.close()


class DialedRigs:
    """The rigs connected to this server, by device id: the one a ``rig://`` link names."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._rigs: dict[str, DialedRig] = {}

    async def serve(self, device_id: str, socket: TextSocket) -> None:
        """On the server's loop: hold the rig's socket until it hangs up. A rig that dials
        again (it restarted, or its Wi-Fi came back) replaces its old socket."""
        rig = DialedRig(device_id, socket)
        with self._lock:
            old, self._rigs[device_id] = self._rigs.get(device_id), rig
        if old is not None:
            await old.hang_up()
        try:
            await rig.pump()
        finally:
            with self._lock:
                if self._rigs.get(device_id) is rig:
                    del self._rigs[device_id]

    def connected(self) -> list[str]:
        with self._lock:
            return sorted(self._rigs)

    def open(self, url: str) -> DialedLink:
        """On a gateway's loop: the rig ``url`` names, for that gateway alone."""
        device_id = rig_id(url)
        with self._lock:
            rig = self._rigs.get(device_id)
        if rig is None:
            raise ConnectionError(f"rig {device_id} is not connected to this site")
        return rig.attach()


DIALED = DialedRigs()  # this process's: the server's endpoint and its practices share them
