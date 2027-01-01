"""Hub <-> device messages (spec §5.10 FR-D3).

Inside the Hub, times are microseconds on the Hub clock. The gateway converts them to
the device's own clock before sending, so firmware only ever deals with its local time.
The same messages go over WebSocket (JSON) or serial; this module only defines them.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import ClassVar

MAX_MESSAGE_BYTES = 255  # same as kMaxMessage in firmware/lib/duet_core/src/duet_protocol.hpp
TITLE_BYTES = 64  # a stored plan's title; same as kMaxTitle in duet_setlist.hpp
PROTOCOL = 9  # same as kProtocol; 9: the piano's keys and their width; 8: the LED strip's setup
CARRIAGE_STRIKER, LED_STRIP, MIDI_OUT = "carriage_striker", "led_strip", "midi_out"
MICROPHONE = "microphone"  # the rig's ears by the piano: count is its samples a second, 0 for none
# Every rig's channels and LED strip, as RIG_CHANNELS and LED_COUNT in firmware/src/rig.h
# (the conformance suite keeps them the same).
RIG_CHANNELS = {CARRIAGE_STRIKER: 0, LED_STRIP: 1, MIDI_OUT: 2, MICROPHONE: 3}
RIG_LEDS = 176
# A board away from its saved Wi-Fi opens its own open network after JOIN_TIMEOUT_MS, as
# SETUP_SSID and JOIN_TIMEOUT_MS in firmware/src/rig.h; the bottle rig's has a name of its
# own (firmware/platformio.ini). The conformance suite keeps them the same.
SETUP_SSID = "Duet-setup"
BOTTLES_SETUP_SSID = "Duet-setup-bottles"
JOIN_TIMEOUT_MS = 20_000

# A timed command's channel is the device's business: the conductor fills it in for each
# device it sends to (its channel of the right kind). Until then it is None, which a
# device refuses ("cannot parse"), so a forgotten channel can never play by accident.
_CH = field(default=None, kw_only=True)


@dataclass(frozen=True)
class Message:
    type: ClassVar[str] = ""
    seq: int = field(default=0, kw_only=True)

    def to_dict(self) -> dict:
        return {"type": self.type, **asdict(self)}

    def to_json(self) -> str:
        # UTF-8, not \u escapes: the firmware reads UTF-8 and refuses surrogate pairs
        text = json.dumps(self.to_dict(), separators=(",", ":"), ensure_ascii=False)
        if len(text.encode()) > MAX_MESSAGE_BYTES:
            raise ValueError(f"{self.type} message is {len(text)} bytes; limit {MAX_MESSAGE_BYTES}")
        return text


@dataclass(frozen=True)
class Home(Message):
    type: ClassVar[str] = "home"


@dataclass(frozen=True)
class MoveAt(Message):
    type: ClassVar[str] = "move_at"
    t_us: int
    target_steps: int
    v_max_mm_s: float
    a_max_mm_s2: float
    ch: int | None = _CH


@dataclass(frozen=True)
class StrikeAt(Message):
    type: ClassVar[str] = "strike_at"
    t_us: int
    pulse_us: int
    ch: int | None = _CH


@dataclass(frozen=True)
class LedFrameAt(Message):
    type: ClassVar[str] = "led_frame_at"
    t_us: int
    first: int
    count: int
    rgb: tuple[int, int, int]
    ch: int | None = _CH


class Light(StrEnum):
    """What a light tells the pianist; its colour is the strip's business
    (``duet.instruments.lights``, kLights in the firmware's duet_lights.hpp)."""

    PLAY = "play"  # a key: play it now, and hold it while it is lit
    NEXT = "next"  # a key: it comes next
    EARLY = "early"  # a key of a stored plan: it is about to be played
    COUNT_IN = "count_in"  # the whole strip: a beat of the count-in
    FINISH = "finish"  # the whole strip: the song has ended
    YOUR_TURN = "your_turn"  # the whole strip: the pianist's phrase (call and response)


@dataclass(frozen=True)
class LightAt(Message):
    """Light ``key`` (MIDI) as ``light`` says, or the whole strip for a light that is not a
    key's (``key`` None); or put that light out (``on`` false). The strip knows its LEDs
    and colours. For a board whose strip takes ``lights`` (its ``Channel``); any other is
    sent ``LedFrameAt`` in its place."""

    type: ClassVar[str] = "light_at"
    t_us: int
    light: Light
    on: bool
    key: int | None = None
    ch: int | None = _CH

    def to_dict(self) -> dict:
        fields = super().to_dict()
        return fields if self.key is not None else {k: v for k, v in fields.items() if k != "key"}


@dataclass(frozen=True)
class NoteAt(Message):
    """A MIDI note on (``vel`` > 0) or off (``vel`` 0) on MIDI channel ``midi`` (0-15)."""

    type: ClassVar[str] = "note_at"
    t_us: int
    midi: int
    pitch: int
    vel: int
    ch: int | None = _CH


@dataclass(frozen=True)
class Estop(Message):
    type: ClassVar[str] = "estop"


@dataclass(frozen=True)
class Heartbeat(Message):
    """Proof of life from the Hub. Devices stop moving if they hear nothing for 1 s
    (FR-D6), so the gateway sends one every 250 ms. Not acknowledged."""

    type: ClassVar[str] = "heartbeat"


# The boards (Hello.board) that are a program standing in for a rig, not a chip: the native
# build of the firmware (firmware/boards/native) and the ESP32 image in QEMU.
SIMULATED_BOARDS = frozenset({"native", "qemu"})


@dataclass(frozen=True)
class Hello(Message):
    """Who the device is: its first message on every connection. ``channels`` channel
    messages follow, one per thing it drives."""

    type: ClassVar[str] = "hello"
    protocol: int = PROTOCOL
    device_id: str = ""
    board: str = ""
    profile: str = ""
    features: tuple[str, ...] = ()  # duet.conductor.link.features
    channels: int = 0


@dataclass(frozen=True)
class Channel(Message):
    """One thing the device drives. A carriage-striker channel carries the safety limits
    the firmware enforces, and the count of notes whose positions it gives when asked
    (``Describe``; 0: none); an LED strip its number of
    LEDs and where it lies over the keys, as the board is set up: the white key its first
    LED starts at, nudged so many mm right, its LEDs a metre, how wide the piano's white
    keys are, its lowest and highest keys (MIDI), and whether it takes ``LightAt``
    (``lights``: only firmware that does says so). Sent as the firmware sends it: only
    its kind's fields."""

    type: ClassVar[str] = "channel"
    ch: int = 0
    kind: str = ""  # CARRIAGE_STRIKER, LED_STRIP, MIDI_OUT or MICROPHONE
    count: int = 0
    steps_per_mm: float = 0.0
    travel_steps: int = 0
    duty_limit: float = 0.0
    duty_window_us: int = 0
    max_pulse_us: int = 0
    strip_key: int = 0
    nudge_mm: float = 0.0
    leds_per_m: float = 0.0
    white_key_mm: float = 0.0
    low: int = 0
    high: int = 0
    lights: bool = False

    @property
    def says_setup(self) -> bool:
        """Whether an LED strip's channel says how the strip is set up over the keys; an
        older board, and a simulated rig, does not."""
        return self.leds_per_m != 0

    def to_dict(self) -> dict:
        mine = _CHANNEL_FIELDS.get(self.kind, ("count",))
        if self.lights:
            mine = (*mine, "lights")
        return {k: v for k, v in super().to_dict().items() if k in _ALWAYS or k in mine}


# Each kind's fields, as the firmware sends them: every field at once would not fit in
# a message.
_ALWAYS = ("type", "seq", "ch", "kind")
_CHANNEL_FIELDS = {
    CARRIAGE_STRIKER: (
        "count",
        "steps_per_mm",
        "travel_steps",
        "duty_limit",
        "duty_window_us",
        "max_pulse_us",
    ),
    LED_STRIP: ("count", "strip_key", "nudge_mm", "leds_per_m", "white_key_mm", "low", "high"),
}


# The piano's own board (the SP805E: firmware/src/rig.h built with DUET_NO_CARRIAGE): its
# channels, and its LED strip until a person sets it up (boards/sp805e/piano.h), as its
# /api/info gives them. tests/test_device_api.py keeps them the firmware's.
PIANO_CHANNELS = {LED_STRIP: 0, MIDI_OUT: 1, MICROPHONE: 2}
PIANO_STRIP = Channel(
    ch=0, kind=LED_STRIP, count=60, strip_key=36, leds_per_m=60, white_key_mm=23.5,
    low=21, high=108, lights=True,
)  # fmt: skip


@dataclass(frozen=True)
class TimePing(Message):
    type: ClassVar[str] = "time_ping"
    t1: int


@dataclass(frozen=True)
class TimePong(Message):
    type: ClassVar[str] = "time_pong"
    t1: int
    t2: int  # device time the ping arrived
    t3: int  # device time the pong left


@dataclass(frozen=True)
class Ack(Message):
    type: ClassVar[str] = "ack"
    status: str = "ok"


@dataclass(frozen=True)
class Telemetry(Message):
    """Device state, sent when homing ends and whenever position trust changes."""

    type: ClassVar[str] = "telemetry"
    homed: bool = False
    position: int = 0
    queued: int = 0


@dataclass(frozen=True)
class PlanUpload(Message):
    """Store a plan in the device's setlist: the next ``lines`` timed commands, with t_us
    counted from the plan's start, go into ``slot`` (0-7). Acked once, after the last line."""

    type: ClassVar[str] = "plan"
    slot: int = 0
    lines: int = 0
    title: str = ""  # at most TITLE_BYTES of UTF-8, one line


@dataclass(frozen=True)
class Play(Message):
    """Home, then play the plan stored in ``slot``, without the Hub."""

    type: ClassVar[str] = "play"
    slot: int = 0


@dataclass(frozen=True)
class Stop(Message):
    """Stop playing: a stored plan, or the commands the Hub has queued (protocol 5)."""

    type: ClassVar[str] = "stop"


@dataclass(frozen=True)
class Listen(Message):
    """Start (``on``) or stop sending the Hub what the microphone on channel ``ch`` hears:
    the notes, which the rig's ears name, or (``sound``) the sound itself.
    Refused by a rig with no microphone wired; it stops by itself when the Hub falls silent
    or another Hub connects."""

    type: ClassVar[str] = "listen"
    ch: int = 0
    on: bool = False
    sound: bool = False  # the Hub hears the pianist itself: the rig sends it Sound, not Heard


@dataclass(frozen=True)
class Expect(Message):
    """Wait mode: listen on the microphone channel ``ch`` for ``pitches`` (one to ten),
    pressed at ``t_us`` or later. Each one heard comes back as a ``Heard`` with
    ``expected``. Refused unless the rig is listening."""

    type: ClassVar[str] = "expect"
    ch: int = 0
    t_us: int = 0
    pitches: tuple[int, ...] = ()


@dataclass(frozen=True)
class Bottle(Message):
    """A bottle another board strikes sounds ``pitch`` at ``t_us``: so the microphone on
    channel ``ch`` does not take it for the pianist. Ignored while it is not listening;
    refused, while it is, for a note no bottle sounds."""

    type: ClassVar[str] = "bottle"
    ch: int = 0
    t_us: int = 0
    pitch: int = 0


@dataclass(frozen=True)
class Heard(Message):
    """A note the pianist played, as the rig's microphone heard it: named at its attack,
    or one of the notes waited for (``expected``, with ``vel`` 0). ``t_us``: when it was
    pressed."""

    type: ClassVar[str] = "heard"
    ch: int = 0
    t_us: int = 0
    pitch: int = 0
    vel: int = 0
    expected: bool = False


@dataclass(frozen=True)
class Sound(Message):
    """What the microphone on channel ``ch`` heard from ``t_us`` on, without a break, when
    the Hub hears the pianist itself: ``pcm``, base64 of 16-bit little-endian samples at
    the channel's samples a second."""

    type: ClassVar[str] = "sound"
    ch: int = 0
    t_us: int = 0
    pcm: str = ""


@dataclass(frozen=True)
class Greet(Message):
    """Ask the device for its greeting (hello, then its channels). A WebSocket device
    greets when the Hub connects; on a serial link, which has no connect, the Hub asks."""

    type: ClassVar[str] = "greet"


@dataclass(frozen=True)
class Describe(Message):
    """Ask a device for its ``Carriage``: one whose carriage channel counts the positions it
    gives. One that counts none is not asked."""

    type: ClassVar[str] = "describe"


@dataclass(frozen=True)
class Carriage(Message):
    """The rig's own numbers for the carriage on channel ``ch``, which songs are fitted to
    in place of its profile's: how fast it moves, how long it settles, how soon the striker
    strikes again, how long a strike takes to sound, and where each note is, in steps."""

    type: ClassVar[str] = "carriage"
    ch: int = 0
    v_max_mm_s: float = 0.0
    a_max_mm_s2: float = 0.0
    settle_ms: float = 0.0
    recovery_ms: float = 0.0
    latency_ms: float = 0.0
    positions: tuple[int, ...] = ()


@dataclass(frozen=True)
class Fault(Message):
    type: ClassVar[str] = "fault"
    code: str = ""
    detail: str = ""


CHANNEL_KIND = {  # every timed message, and the kind of channel it plays on
    MoveAt: CARRIAGE_STRIKER,
    StrikeAt: CARRIAGE_STRIKER,
    LedFrameAt: LED_STRIP,
    LightAt: LED_STRIP,
    NoteAt: MIDI_OUT,
}
TIMED = tuple(CHANNEL_KIND)
# Every message whose t_us is on the device's clock: the gateway converts it to and from
# the Hub's, so the Hub's side only ever sees its own clock.
TIMED_TO_DEVICE = (*TIMED, Expect, Bottle)
TIMED_FROM_DEVICE = (Heard, Sound)
MESSAGE_TYPES = {cls.type: cls for cls in Message.__subclasses__()}  # every message, by name


def parse_message(data: dict | str) -> Message:
    """Inverse of ``Message.to_dict`` / ``to_json``."""
    if isinstance(data, str):
        data = json.loads(data)
    fields = dict(data)
    cls = MESSAGE_TYPES.get(fields.pop("type", None))
    if cls is None:
        raise ValueError(f"unknown message type: {data.get('type')!r}")
    for name in (
        "rgb",
        "features",
        "pitches",
        "positions",
    ):  # JSON arrays are tuples in frozen messages
        if name in fields:
            fields[name] = tuple(fields[name])
    if "light" in fields:
        fields["light"] = Light(fields["light"])
    return cls(**fields)


def message_time_us(msg: Message) -> int:
    return getattr(msg, "t_us", 0)
