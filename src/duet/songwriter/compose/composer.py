"""Who writes a duet: anything with a ``write(system, messages) -> str`` method, so tests use
a scripted fake and production uses ChatGPT (:mod:`duet.songwriter.compose.chatgpt`) or
Claude (:mod:`duet.songwriter.compose.claude`), whichever the server has a key for."""

from __future__ import annotations

from typing import Protocol


class Composer(Protocol):
    def write(self, system: str, messages: list[dict]) -> str:
        """Return the composer's answer (draft JSON text) to the conversation."""
        ...


class ComposerError(Exception):
    """The composer itself failed: unreachable, refused, or answered badly."""


class ComposerRefused(ComposerError):
    """The composer declined the request."""


class ComposerUnavailable(ComposerError):
    """The composer's API could not be reached or returned an error."""
