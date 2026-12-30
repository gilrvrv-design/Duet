"""What the gateway asks of any link to a device: a serial line, or a rig that dialed in."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from typing import Self


class DeviceLink(ABC):
    """A link to a device, its messages read one by one until it closes."""

    @abstractmethod
    async def greeting(self, ask: Callable[[], Awaitable[None]], timeout_s: float) -> str:
        """The device's greeting, ``ask``ed for (TimeoutError after ``timeout_s``)."""

    @abstractmethod
    async def send(self, text: str) -> None:
        """Write one message."""

    @abstractmethod
    async def recv(self) -> str:
        """The next message; ConnectionError once the link is closed."""

    @abstractmethod
    async def close(self) -> None:
        """Let go of the device."""

    def __aiter__(self) -> Self:
        return self

    async def __anext__(self) -> str:
        try:
            return await self.recv()
        except ConnectionError:
            raise StopAsyncIteration from None
