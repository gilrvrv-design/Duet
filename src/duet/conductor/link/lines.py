"""The serial link as a stream of lines: one JSON message per line, as the firmware's
serial port speaks it (``firmware/src/serial_link.h``).

Two ways to reach one: a USB serial port on this machine (``serial:///dev/ttyUSB0``, or
``serial:///dev/cu.usbserial-0001`` on a Mac, ``serial://COM3`` on Windows; at the
firmware's 115200 baud unless ``?baud=`` says otherwise), as a board plugged into the
computer running the Hub; or a serial port reached over TCP (``tcp://host:port``), as QEMU
exposes the emulated ESP32's UART, and ser2net or esp_rfc2217_server a real one. Lines that are not
JSON (the boot log, the QEMU build's ``# strike ...`` reports) are not messages: they go
to ``console`` so tests and people can read them.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections import deque
from collections.abc import Awaitable, Callable
from urllib.parse import parse_qs, urlparse

CONSOLE_LINES = 2000  # console lines kept
BAUD = 115200  # firmware/src/main.cpp: Serial.begin(115200)
GREET_RETRY_S = 1.0  # ask for the greeting again this often


class LineLink:
    """The few methods the gateway uses on any link: greeting, send, recv, async for,
    close."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._reader = reader
        self._writer = writer
        self.console: deque[str] = deque(maxlen=CONSOLE_LINES)
        self.listeners: list[Callable[[str], None]] = []  # each told every console line

    @classmethod
    async def open(cls, url: str) -> LineLink:
        parts = urlparse(url)
        if parts.scheme == "serial":
            import serial_asyncio  # pyserial: only where a serial port is opened

            port = parts.netloc + parts.path
            baud = int(parse_qs(parts.query).get("baud", [str(BAUD)])[0])
            if not port.strip("/"):
                raise ValueError(f"expected serial:///dev/<port> or serial://COM<n>, got {url!r}")
            reader, writer = await serial_asyncio.open_serial_connection(url=port, baudrate=baud)
            return cls(reader, writer)
        if parts.scheme != "tcp" or not parts.hostname or not parts.port:
            raise ValueError(f"expected tcp://host:port or serial:///dev/<port>, got {url!r}")
        reader, writer = await asyncio.open_connection(parts.hostname, parts.port)
        return cls(reader, writer)

    async def greeting(self, ask: Callable[[], Awaitable[None]], timeout_s: float) -> str:
        """The device's greeting. A serial link has no connect: ``ask`` for the greeting,
        and ask again until it comes (TimeoutError after ``timeout_s``). A board that is
        still booting (one that resets when its port opens, or QEMU, which starts the chip
        when the Hub connects) misses what is sent too soon; a greeting heard twice is
        harmless."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_s
        while True:
            await ask()
            try:
                return await asyncio.wait_for(self.recv(), GREET_RETRY_S)
            except TimeoutError:
                if loop.time() > deadline:
                    raise

    async def send(self, text: str) -> None:
        self._writer.write(text.encode() + b"\n")
        await self._writer.drain()

    async def recv(self) -> str:
        """The next JSON message; other lines go to ``console``."""
        while True:
            raw = await self._reader.readline()
            if not raw:
                raise ConnectionError("serial link closed")
            line = raw.decode(errors="replace").strip()
            if line.startswith("{"):
                return line
            if line:
                self.console.append(line)
                for listener in self.listeners:
                    listener(line)

    def __aiter__(self) -> LineLink:
        return self

    async def __anext__(self) -> str:
        try:
            return await self.recv()
        except ConnectionError:
            raise StopAsyncIteration from None

    async def close(self) -> None:
        self._writer.close()
        with contextlib.suppress(ConnectionError):
            await self._writer.wait_closed()
