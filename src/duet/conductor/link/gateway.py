"""The Hub side of the device link (spec §5.10).

``DeviceGateway`` is a blocking ``send(msg)`` device for the conductor. A background
thread runs the link: a WebSocket (``ws://``, the rig over Wi-Fi), a USB serial port
(``serial:///dev/ttyUSB0``, a board plugged into this computer) or a serial port reached
over TCP (``tcp://``, e.g. the firmware in QEMU; see ``duet.conductor.link.lines``), or
a rig that dialed this server (``rig://<device id>``, ``duet.conductor.link.dialed``).
Timed commands are converted from Hub time to device time using the measured clock
offset.

Every message gets a wire ``seq`` of the gateway's own, so two performances that both
number their plan from 1 can never confuse acknowledgements. Anything that means the
performance cannot go on (a lost connection, an error ack, a fatal fault) wakes every
waiter and is raised as ``DeviceFault`` from the next ``send`` or wait.
"""

from __future__ import annotations

import asyncio
import dataclasses
import logging
import threading
import time
from collections.abc import Awaitable, Callable

from websockets.asyncio.client import ClientConnection, connect

from duet.clock import hub_now_us
from duet.conductor.link.clock import ClockSync, SyncSample, best_sync
from duet.conductor.link.dialed import DIALED, DialedLink, DialedRigs, is_dialed
from duet.conductor.link.limits import (
    DutyLimit,
    as_it_says,
    mismatches,
    reachability_said,
    strip_problem,
)
from duet.conductor.link.lines import LineLink
from duet.instruments.lights import StripLights
from duet.instruments.profile import RobotProfile, keyboard_profile
from duet.instruments.reachability import Reachability
from duet.orchestrator.performers import piano_under
from duet.orchestrator.planfile import Board, PlanFile
from duet.protocol import (
    CARRIAGE_STRIKER,
    LED_STRIP,
    MICROPHONE,
    PROTOCOL,
    SIMULATED_BOARDS,
    TIMED_FROM_DEVICE,
    TIMED_TO_DEVICE,
    Ack,
    Channel,
    Describe,
    Fault,
    Greet,
    Heartbeat,
    Hello,
    Home,
    LightAt,
    Message,
    PlanUpload,
    Play,
    Reach,
    Stop,
    Telemetry,
    TimePing,
    TimePong,
    parse_message,
)

log = logging.getLogger(__name__)

# Faults after which the rig cannot carry on without a person (docs/device-protocol.md).
FATAL_FAULTS = frozenset({"WATCHDOG", "HOMING_TIMEOUT", "STALL"})
SYNC_SAMPLES = 16
HEARTBEAT_EVERY_S = 0.25  # a quarter of the firmware's 1 s watchdog (a contract test checks)
CONNECT_TIMEOUT_S = 5.0  # a board answers within this: one on USB may restart as its port opens
RESYNC_EVERY_S = 2.0


class DeviceFault(RuntimeError):
    """The device refused something, faulted, or the connection was lost; ``link``: the
    device's, when its gateway tells."""

    def __init__(self, reason: str, link: str | None = None) -> None:
        super().__init__(reason)
        self.link = link


class Interrupted(Exception):
    """Waiting for the device was given up (``interrupt``): the performance was stopped."""


class DeviceMismatch(ConnectionError):
    """The device is not what the Hub plans with: it enforces other limits than the
    profile's, has no microphone wired to hear the pianist, or an LED strip set up beyond
    what a board accepts."""


class OtherProtocol(ConnectionError):
    """The device speaks another protocol than this Hub: its firmware is older
    (``old_firmware``: update it), or the Hub is."""

    def __init__(self, hello: Hello) -> None:
        self.old_firmware = hello.protocol < PROTOCOL
        older = "its firmware is older: update it"
        newer = "its firmware is newer: update the Hub"
        super().__init__(
            f"device {hello.device_id} speaks protocol {hello.protocol}; this Hub speaks "
            f"{PROTOCOL}: {older if self.old_firmware else newer}"
        )


class CarriageUntold(OtherProtocol):
    """The rig's firmware is from before rigs said what they can play: its carriage takes
    moves and strikes, which this Hub no longer sends."""

    def __init__(self, hello: Hello) -> None:
        self.old_firmware = True
        ConnectionError.__init__(
            self,
            f"device {hello.device_id} does not say which notes it has: its firmware is older: "
            "update it",
        )


class WebSocketLink(ClientConnection):
    """A rig over Wi-Fi (``ws://``): a WebSocket connection to it."""

    async def greeting(self, ask: Callable[[], Awaitable[None]], timeout_s: float) -> str:
        """The device's greeting: a WebSocket device greets when the Hub connects, unasked."""
        return await self.recv()


class DeviceGateway:
    def __init__(
        self,
        url: str,
        timeout_s: float = CONNECT_TIMEOUT_S,
        resync_every_s: float | None = RESYNC_EVERY_S,
        profile: RobotProfile | None = None,
        dialed: DialedRigs = DIALED,
    ) -> None:
        self.url = url
        self.dialed = dialed  # where a rig://<device id> link is found
        self.resync_every_s = resync_every_s
        self.timeout_s = timeout_s
        self.profile = profile
        self.hello: Hello | None = None
        self.channels: dict[str, int] = {}  # kind -> channel number, from the greeting
        self.strip: Channel | None = None  # its LED strip, as the board is set up; or none
        # Its strip's lights, on firmware that takes only LED frames: worked out here
        self._strip_lights: StripLights | None = None
        self.said: Reachability | None = None  # its notes and how soon each can be played
        self.mic_rate = 0  # its microphone's samples a second, from the greeting; 0: none
        self.duty: DutyLimit | None = None  # its solenoid's, if it has a carriage
        self.sync: ClockSync | None = None
        self.errors: list[str] = []
        self.faults: list[Fault] = []
        self.telemetry: Telemetry | None = None
        # Each message sent, as sent (a timed one in device time), and when, on the device's
        # clock: what the rig was told, to compare with what its hardware did.
        self.sent: list[tuple[int, Message]] = []
        self.unlit = 0  # lights not sent: older firmware's strip does not reach their keys
        # Told each message written (on_sent) and each received (on_received), with the
        # Hub time it was: the conversation as it happens.
        self._on_sent: list[Callable[[Message, int], None]] = []
        self._on_received: list[Callable[[Message, int], None]] = []
        self._state = threading.Condition()  # guards everything below; notified on change
        self._homed = False
        self._interrupted = False  # a stop gave up waiting for homing
        self._failure: str | None = None
        self._unacked: dict[int, int] = {}  # wire seq -> the caller's seq
        self._wire_seq = 0
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._ws: WebSocketLink | LineLink | DialedLink | None = None
        self._tasks: list[asyncio.Task] = []
        self._sync_lock: asyncio.Lock | None = None
        self._pongs: asyncio.Queue[tuple[TimePong, int]] | None = None

    # lifecycle ---------------------------------------------------------------
    def connect(self) -> DeviceGateway:
        self._thread.start()
        try:
            self._call(self._connect())
            self.resync()
        except BaseException:
            self.close()
            raise
        if self.resync_every_s:
            self._start(self._resync_forever(), "resync")
        self._start(self._heartbeat_forever(), "heartbeat")
        return self

    def close(self) -> None:
        if self._thread.is_alive():
            self._call(self._shutdown())
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=self.timeout_s)
        if not self._loop.is_closed():
            self._loop.close()

    async def _shutdown(self) -> None:
        tasks, self._tasks = self._tasks, []
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self._ws is not None:
            await self._ws.close()

    def __enter__(self) -> DeviceGateway:
        return self.connect()

    def __exit__(self, *exc) -> None:
        self.close()

    def _call(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(self.timeout_s)

    def _start(self, coro, name: str) -> None:
        """From any thread: run ``coro`` as a watched task on the gateway's loop."""
        self._loop.call_soon_threadsafe(self._spawn, coro, name)

    def _spawn(self, coro, name: str) -> None:
        """On the gateway's loop: run ``coro`` as a watched task."""
        task = self._loop.create_task(coro, name=name)
        task.add_done_callback(self._task_done)
        self._tasks.append(task)

    def _task_done(self, task: asyncio.Task) -> None:
        """A background task must never die silently: its death stops the performance."""
        if task.cancelled():
            return
        exc = task.exception()
        reason = f"{task.get_name()} stopped: {exc!r}" if exc else "connection closed"
        if exc:
            log.error("device link %s", reason)
        self._fail(reason)

    def _fail(self, reason: str) -> None:
        with self._state:
            if self._failure is None:
                self._failure = reason
            self._state.notify_all()

    async def _connect(self) -> None:
        self._ws = await self._open()
        try:
            self.hello = await asyncio.wait_for(self._hello(), self.timeout_s)
        except TimeoutError:
            raise ConnectionError(f"no greeting from {self.url}") from None
        self._pongs = asyncio.Queue()
        self._sync_lock = asyncio.Lock()
        if self.hello.protocol != PROTOCOL:
            raise OtherProtocol(self.hello)
        described = [await self._expect(Channel) for _ in range(self.hello.channels)]
        self.channels = {c.kind: c.ch for c in described}  # kind -> channel number
        self.strip = next((c for c in described if c.kind == LED_STRIP), None)
        if self.strip is not None and (problem := strip_problem(self.strip)):
            raise DeviceMismatch(f"device {self.hello.device_id}: {problem}")
        if self.strip is not None and not self.strip.lights:
            self._strip_lights = StripLights(piano_under(self.strip, keyboard_profile()))
        self.mic_rate = sum(c.count for c in described if c.kind == MICROPHONE)
        if carriage := next((c for c in described if c.kind == CARRIAGE_STRIKER), None):
            self.duty = DutyLimit.from_channel(carriage)
            if carriage.count:
                self.said = await asyncio.wait_for(self._described(carriage), self.timeout_s)
        self._check_profile()
        self._spawn(self._reader(), "reader")

    async def _open(self) -> WebSocketLink | LineLink | DialedLink:
        """The link ``url`` names."""
        if self.url.startswith(("tcp://", "serial://")):
            return await LineLink.open(self.url)  # a serial port: USB, or over TCP (QEMU)
        if is_dialed(self.url):
            return self.dialed.open(self.url)  # a rig that dialed this server
        return await connect(self.url, create_connection=WebSocketLink)

    async def _hello(self) -> Hello:
        """The device's hello. What comes before it was sent before the device heard the
        greet (a microphone streaming to the Hub's last practice: greeted, it stops), so is
        passed over."""
        msg = parse_message(await self._ws.greeting(self._greet, self.timeout_s))
        while not isinstance(msg, Hello):
            msg = parse_message(await self._ws.recv())
        return msg

    async def _greet(self) -> None:
        """Ask the device for its greeting."""
        await self._write(Greet())

    async def _described(self, carriage: Channel) -> Reachability:
        """The notes the rig has on its ``carriage`` channel, as it says when asked. What it
        sends of itself before (telemetry, a fault) is passed over, as before its hello."""
        await self._write(Describe())
        reaches: list[Reach] = []
        while len(reaches) < carriage.count:
            msg = parse_message(await self._ws.recv())
            if isinstance(msg, Reach):
                reaches.append(msg)
        try:
            return reachability_said(carriage, reaches)
        except ValueError as exc:
            raise DeviceMismatch(f"device {self.hello.device_id}: {exc}") from exc

    async def _expect(self, kind: type[Message]) -> Message:
        """The next message of the greeting, which must be ``kind``."""
        return self._greeting(await self._ws.recv(), kind)

    @staticmethod
    def _greeting(text: str, kind: type[Message]) -> Message:
        msg = parse_message(text)
        if not isinstance(msg, kind):
            raise ConnectionError(f"device greeting: expected {kind.type}, got {msg}")
        return msg

    def _check_profile(self) -> None:
        if self.profile is None:
            return
        if self.duty is not None and self.said is None:
            raise CarriageUntold(self.hello)
        problems = []
        # the virtual xylophone's speeds are only for an emulated board: a real motor would
        # be driven at the most its firmware takes
        emulated = self.hello.board in SIMULATED_BOARDS
        inst = self.profile.instrument
        if self.hello.profile != (inst.named_in_songs if emulated else inst.id):
            problems.append(f"profile: device {self.hello.profile}, Hub {self.profile.id}")
        if self.duty is None:
            problems.append("the device has no carriage to play this robot")
        else:
            problems += mismatches(self.duty, self.profile)
            try:
                as_it_says(self.profile, self.said)
            except ValueError as exc:
                problems.append(f"its notes: {exc}")
        if problems:
            raise DeviceMismatch("device and profile disagree: " + "; ".join(problems))

    async def _reader(self) -> None:
        async for text in self._ws:
            received = hub_now_us()
            msg = parse_message(text)
            if isinstance(msg, TIMED_FROM_DEVICE):
                msg = dataclasses.replace(msg, t_us=self.sync.to_hub(msg.t_us))
            for listener in self._on_received:
                listener(msg, received)
            if isinstance(msg, TimePong):
                await self._pongs.put((msg, received))
            else:
                self._receive(msg)

    def _receive(self, msg: Message) -> None:
        with self._state:
            if isinstance(msg, Telemetry):
                self.telemetry = msg
                self._homed = msg.homed
            elif isinstance(msg, Fault):
                self.faults.append(msg)
                if msg.code in FATAL_FAULTS:
                    self._homed = False
                    self._failure = self._failure or f"fault {msg.code}: {msg.detail}"
            elif isinstance(msg, Ack):
                seq = self._unacked.pop(msg.seq, msg.seq)
                if msg.status != "ok":
                    self.errors.append(f"seq {seq}: {msg.status}")
                    self._failure = self._failure or f"device refused seq {seq}: {msg.status}"
            self._state.notify_all()

    def _check(self) -> None:
        """Raise if the performance cannot go on. Call with ``_state`` held."""
        if self._failure is not None:
            raise DeviceFault(self._failure, self.url)

    def on_console(self, listener: Callable[[str], None]) -> None:
        """Tell ``listener`` each console line from now on (a serial link has them)."""
        if isinstance(self._ws, LineLink):
            self._ws.listeners.append(listener)

    def on_sent(self, listener: Callable[[Message, int], None]) -> None:
        """Tell ``listener`` each message written to the device from now on, and the Hub
        time it was written: with its wire ``seq``, a timed one's ``t_us`` in Hub time (a
        stored plan's, from the plan's start)."""
        self._on_sent.append(listener)

    def on_received(self, listener: Callable[[Message, int], None]) -> None:
        """Tell ``listener`` each message from the device from now on (acks, faults,
        telemetry, pongs, what the microphone heard), and the Hub time it arrived: a
        timed one's ``t_us`` in Hub time."""
        self._on_received.append(listener)

    @property
    def board(self) -> Board:
        """The board as its greeting describes it, for a plan file to be made for."""
        return Board(self.channels, self.strip, self.said)

    @property
    def console(self) -> list[str]:
        """Non-message lines from a serial link (boot log, QEMU hardware reports)."""
        return list(self._ws.console) if isinstance(self._ws, LineLink) else []

    # clock sync --------------------------------------------------------------
    def resync(self) -> ClockSync:
        self.sync = self._call(self._sync())
        return self.sync

    def _next_wire_seq(self) -> int:
        with self._state:
            self._wire_seq += 1
            return self._wire_seq

    async def _sync(self) -> ClockSync:
        async with self._sync_lock:  # one exchange at a time, so pongs match pings
            samples = []
            for _ in range(SYNC_SAMPLES):
                await self._write(TimePing(hub_now_us(), seq=self._next_wire_seq()))
                pong, t4 = await asyncio.wait_for(self._pongs.get(), self.timeout_s)
                samples.append(SyncSample(pong.t1, pong.t2, pong.t3, t4))
            return best_sync(samples, previous=self.sync)

    async def _resync_forever(self) -> None:
        """Keep the offset and drift fresh during long sessions (FR-D2)."""
        while True:
            await asyncio.sleep(self.resync_every_s)
            self.sync = await self._sync()

    async def _heartbeat_forever(self) -> None:
        """Never let the device go a whole watchdog period without hearing from us."""
        beat = Heartbeat()
        while True:
            await self._write(beat)
            await asyncio.sleep(HEARTBEAT_EVERY_S)

    # sending -----------------------------------------------------------------
    async def _write(self, msg: Message, told: Message | None = None) -> None:
        """Write ``msg`` to the device; tell the on_sent listeners ``told`` (the same
        message on the Hub's clock; by default ``msg`` itself) first, so that they hear of
        it before its acknowledgement."""
        written = hub_now_us()
        for listener in self._on_sent:
            listener(told or msg, written)
        await self._ws.send(msg.to_json())

    def send(self, msg: Message) -> None:
        if self.sync is None:
            raise RuntimeError("connect() before sending")
        if self._strip_lights is not None:
            frame = self._as_led_frame(msg, self._strip_lights)
            if frame is None:  # a key past the strip's end stays dark: nothing to write
                self.unlit += 1
                return
            msg = frame
        told = dataclasses.replace(msg, seq=self._next_wire_seq())
        if isinstance(msg, TIMED_TO_DEVICE):
            msg = dataclasses.replace(msg, t_us=self.sync.to_device(msg.t_us))
        with self._state:
            self._check()
            if isinstance(msg, Home):
                self._homed = False
            self._unacked[told.seq] = msg.seq
            self.sent.append((self.sync.to_device(hub_now_us()), msg))
        self._call(self._write(dataclasses.replace(msg, seq=told.seq), told))

    @staticmethod
    def _as_led_frame(msg: Message, lights: StripLights) -> Message | None:
        """``msg`` for firmware that takes no lights: a light as the LED frame that shows
        it, if any does; anything else as it is, noting that it makes the strip dark."""
        if isinstance(msg, LightAt):
            return lights.frame(msg)
        if isinstance(msg, Home | Play | Stop):
            lights.all_out()
        return msg

    # plans stored in the rig's setlist ---------------------------------------------
    def upload(self, slot: int, plan: PlanFile) -> None:
        """Store a plan file (duet.orchestrator.planfile) in a slot of the rig's setlist.
        Its times count from the plan's start, not Hub times, so it bypasses send(): no
        clock conversion."""
        wire = self._next_wire_seq()
        with self._state:
            self._check()
            self._unacked[wire] = wire
        header = PlanUpload(slot=slot, lines=len(plan.commands), title=plan.title, seq=wire)
        self._call(self._write_all([header, *plan.commands]))
        self.wait_acked()

    async def _write_all(self, messages: list[Message]) -> None:
        for msg in messages:
            await self._write(msg)

    def play(self, slot: int) -> None:
        """Play a stored plan: the rig homes, then plays it on its own."""
        self.send(Play(slot=slot))
        self.wait_acked()

    def stop(self) -> None:
        self.send(Stop())
        self.wait_acked()

    def _wait(self, done: Callable[[], bool], timeout_s: float, what: str) -> None:
        deadline = time.monotonic() + timeout_s
        with self._state:
            while not done():
                self._check()
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError(what)
                self._state.wait(left)
            self._check()

    def wait_ready(self, timeout_s: float) -> Telemetry:
        """Block until the device reports it is homed; raise Interrupted if ``interrupt``
        gives up first."""

        def ready() -> bool:
            return self._homed or self._interrupted

        self._wait(ready, timeout_s, "device did not report homed")
        if self._interrupted:
            raise Interrupted("stopped while the device was homing")
        return self.telemetry

    def interrupt(self) -> None:
        """Give up waiting for homing (from any thread): the performance was stopped."""
        with self._state:
            self._interrupted = True
            self._state.notify_all()

    def wait_acked(self) -> None:
        """Block until the device acknowledged everything sent (FR-D4)."""

        def what() -> str:
            return f"device did not acknowledge seq {sorted(self._unacked.values())[:5]}"

        try:
            self._wait(lambda: not self._unacked, self.timeout_s, "")
        except TimeoutError:
            raise TimeoutError(what()) from None
