"""What the API needs to know about a rig: its carriage instrument, and a song repaired
so the rig can play it."""

from __future__ import annotations

from typing import Annotated, Literal, get_args

from pydantic import BaseModel, Field, model_validator

from duet.conductor.link.gateway import DeviceFault, DeviceMismatch, OtherProtocol
from duet.conductor.link.limits import strip_problem
from duet.conductor.practices import Practices
from duet.conductor.rigs import Rig
from duet.instruments.profile import RobotProfile, keyboard_profile, robot_profile
from duet.instruments.reachability import Reachability
from duet.music.song import DUO
from duet.orchestrator.planfile import Board
from duet.protocol import LED_STRIP, SIMULATED_BOARDS, Channel
from duet.studio.api import firmware_update
from duet.studio.api.context import AppContext, ServerRig
from duet.studio.api.errors import Problem

# The sizes the site's piano (on the screen, or the virtual pianist's) can be chosen at:
# keyboard profiles, smallest first (the Play page's piano sizes; none chosen: "Fit", the
# keyboard the song is written for).
SitePiano = Literal["piano-25", "piano-88"]
SITE_PIANOS = get_args(SitePiano)


def site_pianos() -> dict[str, dict[str, int]]:
    """Each size of the site's piano, by its profile's id: its lowest and highest keys."""
    return {p: {"low": k.low, "high": k.high} for p in SITE_PIANOS for k in [keyboard_profile(p)]}


def carriage_instrument(profile_id: str, code: str) -> RobotProfile:
    """The rig's carriage instrument, or the Problem ``code`` if there is none by that id."""
    try:
        return robot_profile(profile_id)
    except (KeyError, TypeError) as exc:  # unknown id, or not a carriage instrument
        raise Problem(code, f"no carriage instrument {profile_id!r}") from exc


def own_rig(ctx: AppContext) -> ServerRig:
    """The site's own rig (DUET_RIG_LINK); NOT_FOUND without one."""
    if ctx.rig is None:
        raise Problem("NOT_FOUND", "the site has no rig of its own (DUET_RIG_LINK)")
    return ctx.rig


def own_carriage(ctx: AppContext) -> RobotProfile:
    """The carriage instrument the site plans for: its own rig's (DUET_RIG_PROFILE), with
    the numbers the rig gives for itself, else the duo's bot's; NOT_FOUND if it is no
    carriage instrument."""
    if ctx.rig is None:
        return carriage_instrument(DUO.bot_instrument, "NOT_FOUND")
    return ctx.live.carriage_on(ctx.rig.rig, carriage_instrument(ctx.rig.profile, "NOT_FOUND"))


def greeting(live: Practices, rig: Rig, robot: RobotProfile | None) -> dict:
    """Whether the board ``rig`` answers, and who it says it is: its firmware's board,
    device id (``device_id``) and protocol, and the board it describes (``board_view``).
    While a practice plays, it is not asked: a board takes one Hub at a time (``answers``
    None: busy). One that cannot be reached is ``off``; one on firmware of an older protocol
    gives where the site says how to update it (``update``)."""
    try:
        hello, board = live.greet(rig, robot)
    except Problem as exc:  # PRACTICE_BUSY
        return {"answers": None, "detail": f"busy: {exc.detail}"}
    except OtherProtocol as exc:
        update = {"update": firmware_update.LINK} if exc.old_firmware else {}
        return {"answers": False, "detail": str(exc), **update}
    except (DeviceFault, DeviceMismatch) as exc:
        return {"answers": False, "detail": str(exc)}
    except (OSError, TimeoutError) as exc:
        return {"answers": False, "off": True, "detail": str(exc) or type(exc).__name__}
    return {
        "answers": True,
        "simulated": hello.board in SIMULATED_BOARDS,
        "detail": f"{hello.board} {hello.device_id}, protocol {hello.protocol}",
        "device_id": hello.device_id,
        "board": board_view(board),
    }


class StripSetup(BaseModel):
    """An LED strip as its board is set up: its LED strip channel's fields."""

    count: int
    strip_key: int
    nudge_mm: float
    leds_per_m: float
    white_key_mm: float
    low: int
    high: int


class CarriageSetup(BaseModel):
    """What a rig's carriage can play, as the rig says: ``Reachability``."""

    pitches: tuple[int, ...] = Field(min_length=1)
    jump_ms: tuple[tuple[int, ...], ...]
    home_ms: tuple[int, ...]
    latency_ms: float

    @model_validator(mode="after")
    def _a_time_for_each(self) -> CarriageSetup:
        notes = len(self.pitches)
        if {len(self.home_ms), len(self.jump_ms), *map(len, self.jump_ms)} != {notes}:
            raise ValueError("give a time from each note, and from home, to each note")
        return self


class DescribedBoard(BaseModel):
    """A board as its /api/info describes it: its channel of each kind, and its LED
    strip's setup (none: the keyboard profile's strip)."""

    channels: dict[str, Annotated[int, Field(ge=0, le=255)]]
    strip: StripSetup | None = None
    carriage: CarriageSetup | None = None  # none: as its profile has it

    def board(self, code: str) -> Board:
        """The board as it describes itself; a strip it cannot have is the problem
        ``code``."""
        said = Reachability(**self.carriage.model_dump()) if self.carriage else None
        if self.strip is None:
            return Board(self.channels, said=said)
        strip = Channel(kind=LED_STRIP, **self.strip.model_dump())
        if problem := strip_problem(strip):
            raise Problem(code, problem)
        return Board(self.channels, strip, said)


def board_view(board: Board) -> dict:
    """``board`` as a ``DescribedBoard``, as a page sends it back for a plan file made for
    it (POST /v1/songs/plan). Its numbers as the board gave them: a model would make its
    strip's whole numbers floats."""
    setup = None
    if board.strip is not None:
        setup = {k: getattr(board.strip, k) for k in StripSetup.model_fields}
    carriage = None
    if board.said is not None:
        carriage = {k: getattr(board.said, k) for k in CarriageSetup.model_fields}
    return {"channels": dict(board.channels), "strip": setup, "carriage": carriage}
