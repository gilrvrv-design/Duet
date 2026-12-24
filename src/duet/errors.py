"""Errors with stable codes (spec §6.3): what the API answers as problem details
(duet.studio.api.errors), and what a background job fails with. One kind of coded error for
both; every code is in ``STATUS``, the one place that decides its HTTP status.
"""

from __future__ import annotations

STATUS = {
    "NOT_FOUND": 404,
    "SONG_INVALID": 422,
    "LINE_UP_INVALID": 422,  # a part names an unknown instrument or a performer it cannot have
    "MIDI_INVALID": 422,
    "FILE_TOO_LARGE": 413,
    "FILE_EMPTY": 422,
    "RIGHTS_NOT_CONFIRMED": 422,
    "COPYRIGHT_MATCH": 422,
    "AUDIO_INVALID": 422,
    "VARIATION_INVALID": 422,
    "SONG_UNPLAYABLE": 422,  # the rig or the pianist could not play the song as it is
    "SONG_TOO_LONG": 422,  # more notes, or longer, than a practice plays
    "PLAN_INVALID": 422,  # the song cannot be planned for that rig
    "RECORD_INVALID": 422,  # not a performance record
    "LIVE_INVALID": 422,  # a practice asked for a mode or input this server cannot give
    "PRACTICE_BUSY": 409,  # a practice is already playing
    "RIG_KEY_INVALID": 403,  # a rig that dialed in is played only with its key
    "FIRMWARE_LAB_OFF": 403,  # this server does not build and run uploaded firmware code
    "FIRMWARE_LAB_BUSY": 429,  # the lab is building and running another upload
    "JOB_TIMEOUT": 504,  # a background job ran out of time, and was stopped
    "JOB_INTERRUPTED": 503,  # the server stopped while a background job ran
    "JOBS_BUSY": 429,  # too many background jobs queued or running
    "READ_ONLY": 403,  # this server keeps nothing sent to it (DUET_READ_ONLY)
    "FIRMWARE_FILES_INVALID": 422,  # not the core's files, or too many or too large
    "COMPOSITION_FAILED": 502,
    "LLM_ERROR": 502,
    "COMPOSER_NOT_SET_UP": 503,  # no API key for a composer on this server
    "TRANSCRIBER_UNAVAILABLE": 503,  # SheetSage2 is not installed, or its service is not reached
    "TRANSCRIPTION_FAILED": 502,  # the transcription service did not answer with one
    "INTERNAL": 500,
}


class Problem(Exception):
    """A request or job that cannot be done, with a stable code and what went wrong."""

    def __init__(self, code: str, detail: str):
        if code not in STATUS:
            raise ValueError(f"unknown error code {code!r}: add it to STATUS")
        super().__init__(detail)
        self.code, self.detail, self.status = code, detail, STATUS[code]
