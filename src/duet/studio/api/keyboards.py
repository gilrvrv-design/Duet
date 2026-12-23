"""The keyboards the Hub has learned (duet.listener.keyboard), kept in the store by the
device id of the board whose microphone hears each, so they last from visit to visit."""

from __future__ import annotations

from contextlib import suppress
from dataclasses import replace

from duet.listener.keyboard import KeyboardSound, KeySound
from duet.repertoire.storage import NotFound, Store

KIND = "keyboard"


class StoredKeyboards:
    """The learned keyboards in ``store`` (``Keyboards``)."""

    def __init__(self, store: Store) -> None:
        self._store = store

    def sound(self, device_id: str) -> KeyboardSound | None:
        with suppress(NotFound):
            return self._store.get(KIND, device_id).data
        return None

    def learned(self, device_id: str, pitch: int, key: KeySound) -> None:
        self._store.update(
            KIND,
            device_id,
            lambda entry: replace(entry, data=entry.data.with_key(pitch, key)),
            create=KeyboardSound,
        )

    def forget(self, device_id: str) -> None:
        """NotFound if nothing was learned of it."""
        self._store.delete(KIND, device_id)
