"""How each kind of record is stored as JSON. The API wires domain types to storage, so
``duet.repertoire.storage`` itself knows nothing about duets or lessons."""

from __future__ import annotations

from duet.listener.keyboard import KeyboardSound
from duet.music.song import Song
from duet.repertoire.songs import KIND as SONG
from duet.repertoire.storage import Codec, Store
from duet.songwriter.audio.pipeline import Transcription
from duet.studio.api.keyboards import KIND as KEYBOARD
from duet.teacher.pedagogy import SkillModel


def _same(value):
    return value


def default_codecs() -> dict[str, Codec]:
    return {
        SONG: (lambda s: s.to_dict(), Song.model_validate),
        "transcription": (lambda t: t.to_dict(), Transcription.from_dict),
        "skills": (lambda m: m.model_dump(mode="json"), SkillModel.model_validate),
        "job": (_same, _same),
        "lesson": (_same, _same),
        "firmware_test": (_same, _same),
        "system_check": (_same, _same),
        KEYBOARD: (lambda k: k.to_dict(), KeyboardSound.from_dict),
    }


def new_store(path: str = ":memory:") -> Store:
    """A store for everything the server keeps: in memory, or in the SQLite file at
    ``path``."""
    return Store(path, default_codecs())


def store_from_env(value: str | None) -> Store:
    """``DUET_DB``: a SQLite file path; unset, in memory."""
    return new_store(value or ":memory:")
