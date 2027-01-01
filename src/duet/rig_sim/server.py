"""A simulated rig device on a real WebSocket (spec §9.1 digital twin).

It behaves like the ESP32 will: it answers clock pings with its own clock, acknowledges
every command, queues timed commands and runs them against the physics simulator.
Its clock is offset from the Hub on purpose, so clock sync is really exercised.
"""

from __future__ import annotations

import asyncio
import dataclasses
import logging
from collections.abc import Callable
from dataclasses import dataclass, field

from websockets.asyncio.client import ClientConnection, connect
from websockets.asyncio.server import ServerConnection, serve

from duet.clock import hub_now_us
from duet.conductor.link.limits import HOMING_TIMEOUT_US, DeviceLimits, carriage_said
from duet.conductor.link.lines import LineLink
from duet.instruments.profile import RobotProfile, robot_profile
from duet.orchestrator.performers import strip_said
from duet.orchestrator.timelines import HOME_STEPS
from duet.protocol import (
    CARRIAGE_STRIKER,
    LED_STRIP,
    MICROPHONE,
    MIDI_OUT,
    PROTOCOL,
    RIG_CHANNELS,
    TIMED,
    Ack,
    Bottle,
    Carriage,
    Channel,
    Describe,
    Estop,
    Expect,
    Fault,
    Greet,
    Heartbeat,
    Hello,
    Home,
    Listen,
    Message,
    PlanUpload,
    Play,
    Stop,
    Telemetry,
    TimePing,
    TimePong,
    parse_message,
)
from duet.rig_sim.rig import SimulatedRig

log = logging.getLogger(__name__)


Link = ServerConnection | ClientConnection | LineLink  # every way a Hub reaches it
UNSUPPORTED = "error: not supported by the simulator"  # a stored plan's upload, or play


@dataclass
class SimulatedDevice:
    profile: RobotProfile = field(default_factory=robot_profile)
    clock_offset_us: int = 987_654_321
    drift_ppm: float = 0.0  # a real crystal is off by tens of ppm
    device_id: str = "sim-1"
    protocol: int = PROTOCOL  # another value plays a device on an older firmware
    lights: bool = True  # False: on firmware whose strip takes only LED frames
    describes: bool = False  # tells of its carriage when asked, as the bench's firmware does
    carriage: Carriage | None = field(init=False)  # what it says of it, when asked
    rig: SimulatedRig = field(init=False)
    commands: int = 0
    heartbeats: int = 0
    start_steps: int = HOME_STEPS  # where the carriage stands at power-on
    home_sensor: bool = True  # False: it never triggers
    homing_timeout_us: int = HOMING_TIMEOUT_US
    early_commands: int = 0  # timed commands scheduled before homing finished
    estopped: bool = False  # latched, like the firmware: only a power cycle clears it
    refusing: tuple[int, int] = (0, 0)  # an upload being refused: (seq, lines still to come)
    answered: dict[int, Ack] = field(default_factory=dict)  # this connection's acks, by seq

    def __post_init__(self) -> None:
        self.carriage = (
            carriage_said(self.profile, RIG_CHANNELS[CARRIAGE_STRIKER]) if self.describes else None
        )
        self.rig = SimulatedRig(
            self.profile,
            home_sensor=self.home_sensor,
            homing_timeout_us=self.homing_timeout_us,
            position=self.start_steps,
        )
        self._start = hub_now_us()

    def now_us(self) -> int:
        return round(self.true_device_time(hub_now_us()))

    def true_device_time(self, hub_us: int) -> float:
        """The device clock at a Hub time: what sync tries to learn."""
        return hub_us + self.clock_offset_us + self.drift_ppm * (hub_us - self._start) / 1e6

    def handle(self, msg: Message) -> list[tuple[float, Message]]:
        """Replies to one message, each with a delay in seconds. As the firmware (FR-D4),
        a command sent twice is answered as the first time and not run again."""
        if msg.seq > 0 and not isinstance(msg, TimePing) and msg.seq in self.answered:
            return [(0.0, self.answered[msg.seq])]
        replies = self._replies(msg)
        for _, reply in replies:
            if isinstance(reply, Ack) and reply.seq > 0:
                self.answered.setdefault(reply.seq, reply)
        return replies

    def _replies(self, msg: Message) -> list[tuple[float, Message]]:
        """Replies to one message, each with a delay in seconds, as the firmware's: by its
        type (REPLIES), else a line of an upload being refused, else a command to run."""
        if reply := REPLIES.get(type(msg)):
            return reply(self, msg)
        if self.refusing[1] and isinstance(msg, TIMED):  # a line of the upload
            return self._upload_line_replies()
        if self.estopped:
            return [(0.0, Ack(seq=msg.seq, status="error: emergency stop"))]
        return self._run_replies(msg)

    def _pong(self, msg: TimePing) -> list[tuple[float, Message]]:
        arrived = self.now_us()
        return [(0.0, TimePong(msg.t1, arrived, self.now_us(), seq=msg.seq))]

    def _heartbeat(self, msg: Heartbeat) -> list[tuple[float, Message]]:
        self.heartbeats += 1
        return []

    def _greet(self, msg: Greet) -> list[tuple[float, Message]]:
        """As the firmware: the greeting again, no ack."""
        self.answered.clear()  # a Hub starts a conversation: its seqs start again
        return [(0.0, m) for m in self.greeting()]

    def _describe(self, msg: Describe) -> list[tuple[float, Message]]:
        """As the firmware: the carriage's own numbers, no ack."""
        return [(0.0, self.carriage)] if self.carriage else []

    def _stop(self, msg: Stop) -> list[tuple[float, Message]]:
        """As the firmware (protocol 5): a stop drops what is queued."""
        self.rig.received.clear()
        return [(0.0, Ack(seq=msg.seq))]

    def _estop(self, msg: Estop) -> list[tuple[float, Message]]:
        """Latched, then run: the rig stops itself."""
        self.estopped = True
        return self._run_replies(msg)

    # Plans stored on the rig live in the firmware; the full-loop tests cover them
    # (tests/test_firmware_loop.py). This simulator only streams live. Like the firmware
    # refusing an upload, it takes the plan's lines and answers once.
    def _upload(self, msg: PlanUpload) -> list[tuple[float, Message]]:
        self.refusing = (msg.seq, msg.lines)
        return [] if msg.lines else [(0.0, Ack(seq=msg.seq, status=UNSUPPORTED))]

    def _upload_line_replies(self) -> list[tuple[float, Message]]:
        """A line of the upload being refused: kept out of the rig; the last is answered
        for the whole upload."""
        seq, lines = self.refusing
        self.refusing = (seq, lines - 1)
        return [(0.0, Ack(seq=seq, status=UNSUPPORTED))] if lines == 1 else []

    def _play(self, msg: Play) -> list[tuple[float, Message]]:
        return [(0.0, Ack(seq=msg.seq, status=UNSUPPORTED))]

    def _hear(self, msg: Listen | Expect | Bottle) -> list[tuple[float, Message]]:
        """As the firmware, even after an estop: the bench has no microphone wired."""
        return [(0.0, Ack(seq=msg.seq, status="error: no microphone wired"))]

    def _run_replies(self, msg: Message) -> list[tuple[float, Message]]:
        """A command the rig runs: acknowledged now; a homing answered when it ends."""
        homing = self.rig.homings[-1] if self.rig.homings else None
        if isinstance(msg, TIMED) and (homing is None or msg.t_us < homing.end_us):
            self.early_commands += 1
        self.rig.send(msg, at_us=self.now_us())
        self.commands += 1
        replies: list[tuple[float, Message]] = [(0.0, Ack(seq=msg.seq))]
        if isinstance(msg, Home):  # the answer comes when homing ends, as on the rig
            replies.append(self._homing_ended())
        return replies

    def _homing_ended(self) -> tuple[float, Message]:
        """The rig's word on its last homing (home found, or the sensor never seen), and
        how long after it started."""
        homing = self.rig.homings[-1]
        after_s = (homing.end_us - homing.start_us) / 1_000_000
        if homing.found:
            return after_s, Telemetry(homed=True, position=0)
        return after_s, Fault(code="HOMING_TIMEOUT", detail="home sensor never triggered")

    def greeting(self) -> list[Message]:
        """What the firmware sends on connect (Player::greet): hello, then its channels,
        the rig's: the carriage, the LED strip, MIDI out, and the microphone, with none
        wired (as the bench rig)."""
        hello = Hello(
            protocol=self.protocol,
            device_id=self.device_id,
            board="sim",
            profile=self.profile.id,
            channels=len(RIG_CHANNELS),
        )
        carriage = dataclasses.replace(
            DeviceLimits.from_profile(self.profile).to_channel(RIG_CHANNELS[CARRIAGE_STRIKER]),
            count=len(self.carriage.positions) if self.carriage else 0,
        )
        strip = strip_said(self.rig.keyboard, RIG_CHANNELS[LED_STRIP], self.lights)
        midi = Channel(ch=RIG_CHANNELS[MIDI_OUT], kind=MIDI_OUT)
        mic = Channel(ch=RIG_CHANNELS[MICROPHONE], kind=MICROPHONE)
        return [hello, carriage, strip, midi, mic]

    async def serve_lines(self, host: str = "127.0.0.1", port: int = 5555, ready=None) -> None:
        """The same device on a serial-style line link (``tcp://``), like the QEMU build.
        It prints a boot line first, as a real ESP32 does."""

        async def session(reader, writer):
            link = LineLink(reader, writer)
            writer.write(b"ets Jun  8 2016 00:22:57 rst:0x1 (POWERON_RESET),boot:0x13\n")
            try:
                await self._session(link)
            finally:  # the Hub hung up: close our end too, or the server cannot stop
                writer.close()

        server = await asyncio.start_server(session, host, port)
        async with server:
            if ready is not None:
                ready(server.sockets[0].getsockname()[1])
            await asyncio.Future()

    async def _session(self, ws: Link) -> None:
        self.answered.clear()  # a new connection numbers from 1 again
        for msg in self.greeting():
            await ws.send(msg.to_json())
        async for text in ws:
            try:
                replies = self.handle(parse_message(text))
            except (ValueError, TypeError) as exc:
                replies = [(0.0, Ack(status=f"error: {exc}"))]
            for delay, reply in replies:
                if delay:
                    asyncio.get_running_loop().call_later(delay, self._send_later, ws, reply)
                else:
                    await ws.send(reply.to_json())

    def _send_later(self, ws: Link, reply: Message) -> None:
        task = asyncio.ensure_future(ws.send(reply.to_json()))
        task.add_done_callback(_log_failure)

    async def dial(self, url: str, key: str) -> None:
        """The same device dialing a server, as a rig behind a home router does
        (``ws://<server>/v1/rigs/link``, duet.conductor.link.dialed), until it hangs up."""
        headers = {"X-Duet-Rig": self.device_id, "Authorization": f"Bearer {key}"}
        async with connect(url, additional_headers=headers) as ws:
            await self._session(ws)

    async def serve(self, host: str = "127.0.0.1", port: int = 8765, ready=None) -> None:
        async with serve(self._session, host, port) as server:
            if ready is not None:
                ready(server.sockets[0].getsockname()[1])
            await asyncio.Future()  # run until cancelled


# What the device answers to each type of message that is not a command it runs: the
# link's own (the clock, a heartbeat, a greeting, a stop), an emergency stop, and what the
# simulator does not do (store or play a plan, hear).
REPLIES: dict[type[Message], Callable[[SimulatedDevice, Message], list[tuple[float, Message]]]] = {
    TimePing: SimulatedDevice._pong,
    Heartbeat: SimulatedDevice._heartbeat,
    Greet: SimulatedDevice._greet,
    Describe: SimulatedDevice._describe,
    Stop: SimulatedDevice._stop,
    Estop: SimulatedDevice._estop,
    PlanUpload: SimulatedDevice._upload,
    Play: SimulatedDevice._play,
    Listen: SimulatedDevice._hear,
    Expect: SimulatedDevice._hear,
    Bottle: SimulatedDevice._hear,
}


def _log_failure(task: asyncio.Future) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.warning("simulated device could not send: %r", task.exception())
