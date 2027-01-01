import argparse
import asyncio
import dataclasses
import threading
import time
from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace

import pytest

from duet.clock import hub_now_us
from duet.conductor.boards import BoardLinks, Boards
from duet.conductor.link.clock import SyncSample, best_sync
from duet.conductor.link.gateway import DeviceFault, DeviceGateway, DeviceMismatch, OtherProtocol
from duet.conductor.link.limits import as_it_says
from duet.conductor.live import play_live
from duet.conductor.perform import VirtualClock, one_rig, perform
from duet.conductor.practices import Practices
from duet.conductor.rigs import LinkedRig
from duet.conductor.stopping import StoppableClock, Stopped
from duet.conductor.watcher import Watcher
from duet.instruments.instrument import Note
from duet.instruments.kinematics import reachability
from duet.instruments.lights import COLORS, StripLights
from duet.instruments.profile import (
    VIRTUAL_XYLOPHONE,
    RobotProfile,
    keyboard_profile,
    robot_profile,
)
from duet.music.song import load_song
from duet.orchestrator.fitting import for_the_rig
from duet.orchestrator.performers import in_use, piano_under
from duet.protocol import (
    PIANO_STRIP,
    PROTOCOL,
    Ack,
    Bottle,
    Channel,
    Estop,
    Expect,
    Fault,
    Greet,
    Heartbeat,
    Hello,
    Home,
    LedFrameAt,
    Light,
    LightAt,
    Listen,
    PlanUpload,
    Play,
    Reach,
    ReadyAt,
    RingAt,
    Stop,
    Telemetry,
    TimePing,
    TimePong,
    parse_message,
)
from duet.rig_sim.rig import SimulatedRig
from duet.rig_sim.server import SimulatedDevice
from duet.studio.cli.common import robot_on_device
from helpers import EXAMPLE, TWO_NOTES, bottles_on_a_carriage, eventually
from pinned import pinned


def test_offset_and_delay_maths():
    # Device clock is 1000 us ahead; 100 us each way on the wire; 10 us inside the device.
    sample = SyncSample(t1=0, t2=1100, t3=1110, t4=210)
    assert sample.offset_us == 1000 and sample.delay_us == 200
    noisy = SyncSample(t1=0, t2=1900, t3=1910, t4=1010)  # slow outbound leg
    sync = best_sync([noisy, sample])
    assert (sync.offset_us, sync.delay_us, sync.samples) == (1000, 200, 2)
    assert sync.to_hub(sync.to_device(5)) == 5 and sync.error_bound_us == 100
    with pytest.raises(ValueError):
        best_sync([])


@pytest.mark.parametrize(
    "msg",
    [
        Home(seq=1),
        ReadyAt(10, 77, seq=2, ch=0),
        RingAt(20, 72, 90, seq=3, ch=0),
        LedFrameAt(30, 4, 2, (255, 0, 0), seq=4, ch=1),
        LightAt(30, Light.PLAY, True, 60, seq=4, ch=1),
        LightAt(30, Light.COUNT_IN, False, seq=4, ch=1),
        Estop(),
        Hello(device_id="d", board="esp32-s3", profile="bottles-v1", features=("wifi", "flash")),
        Channel(ch=0, kind="carriage_striker", count=8, latency_ms=12.0),
        Reach(ch=0, pitch=72, home_ms=52, after_ms=(60, 111)),
        Channel(ch=1, kind="led_strip", count=176),
        Channel(ch=1, kind="led_strip", count=176, lights=True),
        TimePing(5),
        TimePong(5, 6, 7),
        Ack(seq=9, status="ok"),
        Fault(code="STALL", detail="lost steps"),
        Heartbeat(),
        Telemetry(homed=True, position=1200, queued=3),
    ],
)
def test_messages_round_trip(msg):
    assert parse_message(msg.to_json()) == msg


def test_unknown_message():
    with pytest.raises(ValueError, match="unknown message type"):
        parse_message('{"type": "dance"}')


@pytest.fixture
def sim_device(request):
    options = dict(getattr(request, "param", {}))
    lines = options.pop("_lines", False)
    sim = SimulatedDevice(clock_offset_us=987_654_321, **options)
    loop = asyncio.new_event_loop()
    ready = threading.Event()
    port = {}

    def started(p):
        port["value"] = p
        ready.set()

    serve = sim.serve_lines if lines else sim.serve
    task = loop.create_task(serve(port=0, ready=started))
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    assert ready.wait(5)
    yield sim, f"{'tcp' if lines else 'ws'}://127.0.0.1:{port['value']}"

    async def stop():
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    asyncio.run_coroutine_threadsafe(stop(), loop).result(5)
    loop.call_soon_threadsafe(loop.stop)
    thread.join(5)
    loop.close()


def test_clock_sync_over_a_real_socket(sim_device):
    sim, url = sim_device
    with DeviceGateway(url) as gateway:
        assert gateway.hello.device_id == "sim-1"
        error = abs(gateway.sync.offset_us - sim.clock_offset_us)
        assert error < 2000, f"sync error {error} us"  # spec target: under 2 ms
        assert gateway.sync.samples == 16
        assert eventually(lambda: sim.heartbeats >= 2, 5)


def test_performance_over_the_socket_lands_on_time(sim_device):
    sim, url = sim_device
    robot, piano = robot_profile(), keyboard_profile()
    score = load_song(EXAMPLE)
    with DeviceGateway(url) as gateway:
        # Real Hub timestamps, but no waiting: the device queues commands (FR-D4).
        perf = perform(
            score,
            one_rig(score, [gateway]),
            VirtualClock(hub_now_us()),
            instruments=in_use(robot, piano),
        )
        gateway.wait_acked()
        assert gateway.errors == []
    sim.rig.run()
    assert sim.rig.faults == []
    planned = [p for p in perf.planned if p.performer == "bot"]
    heard = [s.t_us - sim.clock_offset_us for s in sim.rig.sounds]  # back to Hub time
    assert len(heard) == len(planned) == 9
    worst = max(abs(h - p.t_us) for h, p in zip(heard, planned, strict=True))
    assert worst < 2000, f"worst onset error {worst} us"
    # the strip goes dark at home, then the song's 14, then its finish's 6 (three flashes)
    assert len(sim.rig.led_frames) == 21


@pytest.mark.parametrize("sim_device", [{"lights": False}, {"lights": True}], indirect=True)
def test_a_board_is_sent_lights_only_if_its_firmware_takes_them(sim_device):
    """Firmware that does not say it takes ``light_at`` is sent the LED frames that show
    the lights, as before; and either way the same LEDs light."""
    sim, url = sim_device
    score, clock = load_song(EXAMPLE), VirtualClock(hub_now_us())
    playing = in_use(robot_profile(), keyboard_profile())
    model = SimulatedRig(robot_profile(), clock=VirtualClock())
    perform(score, one_rig(score, [model]), VirtualClock(), instruments=playing)
    with DeviceGateway(url) as gateway:
        perform(score, one_rig(score, [gateway]), clock, instruments=playing)
        gateway.wait_acked()
        assert gateway.errors == []
        sent = {type(m) for _, m in gateway.sent} & {LightAt, LedFrameAt}
    assert sent == {LightAt if sim.lights else LedFrameAt}
    sim.rig.run()
    model.run()
    lit, wanted = ([(f.first, f.count, f.rgb) for f in r.led_frames] for r in (sim.rig, model))
    assert lit == wanted


@pytest.mark.parametrize("sim_device", [{"lights": False}], indirect=True)
def test_a_stop_puts_out_the_lights_the_gateway_works_out(sim_device):
    """A key lit when a performance stops is not lit for the next one, on a strip whose
    neighbouring keys share an LED."""
    _, url = sim_device
    with DeviceGateway(url) as gateway:
        gateway._strip_lights = StripLights(piano_under(PIANO_STRIP, keyboard_profile()))
        gateway.send(LightAt(hub_now_us(), Light.PLAY, True, 61, ch=1))
        gateway.stop()
        gateway.send(LightAt(hub_now_us(), Light.NEXT, True, 62, ch=1))
        assert gateway.sent[-1][1].rgb == COLORS[Light.NEXT]


@pytest.mark.parametrize("sim_device", [{"lights": False}], indirect=True)
def test_a_light_past_the_strip_s_end_is_counted_and_not_sent(sim_device):
    """So that the Hub's count of what it sent agrees with the performance's."""
    sim, url = sim_device
    with DeviceGateway(url) as gateway:
        short = replace(PIANO_STRIP, count=4)
        gateway._strip_lights = StripLights(piano_under(short, keyboard_profile()))
        gateway.send(LightAt(hub_now_us(), Light.PLAY, True, 72, ch=1))
        gateway.wait_acked()
        assert gateway.sent == [] and gateway.unlit == 1


@pytest.mark.parametrize(("strip", "refused"), [
    ({"count": 60}, True), ({"count": 176}, False), ({"count": 60, "lights": True}, False),
])  # fmt: skip
def test_a_short_strip_that_does_not_say_how_it_is_set_up_is_refused_before_it_plays(
    strip, refused
):
    """On older firmware, which takes only LED frames: they would be past its end."""
    board = SimpleNamespace(
        strip=Channel(ch=1, kind="led_strip", **strip), hello=SimpleNamespace(device_id="old")
    )
    song = load_song(TWO_NOTES)
    playing = in_use(robot_profile(), keyboard_profile())
    with pytest.raises(DeviceMismatch, match="176 LEDs") if refused else nullcontext():
        Boards(board).check_lights(song, playing)


def test_cli_play_on_device(sim_device, capsys):
    from duet.studio.cli import main

    _, url = sim_device
    score = TWO_NOTES
    assert main(["play", str(score), "--device", url]) == 0
    out = capsys.readouterr().out
    # 12 for the song, 6 for its finish (three flashes), and the park at home after it;
    # errors would raise
    assert "connected to sim-1" in out and "played 17 commands" in out


def test_drift_estimate_maths():
    first = best_sync([SyncSample(0, 1000, 1000, 0)])
    # One second later the device is 1000 us further ahead: 1000 ppm fast.
    second = best_sync([SyncSample(1_000_000, 1_002_000, 1_002_000, 1_000_000)], previous=first)
    assert second.drift_ppm == pytest.approx(1000)
    assert second.to_device(2_000_000) == 2_000_000 + 2000 + 1000


@pytest.mark.parametrize("sim_device", [{"drift_ppm": 2000.0}], indirect=True)
def test_periodic_resync_tracks_a_drifting_clock(sim_device):
    sim, url = sim_device
    with DeviceGateway(url, resync_every_s=0.25) as gateway:

        def tracked():  # the sync, once its drift is the device's
            sync = gateway.sync
            return sync if sync.drift_ppm == pytest.approx(2000, rel=0.25) else None

        sync = eventually(tracked, 10)
        assert sync, f"drift {gateway.sync.drift_ppm:.0f} ppm"
        target = hub_now_us() + 1_000_000  # predict one second ahead
        error = abs(sync.to_device(target) - sim.true_device_time(target))
        # Without drift compensation the error here would be over 3 ms.
        assert error < 1000, f"prediction error {error:.0f} us"


@pytest.mark.parametrize("sim_device", [{"start_steps": 2500}], indirect=True)
def test_conductor_waits_for_slow_homing(sim_device):
    from duet.conductor.perform import RealClock

    sim, url = sim_device
    score = load_song(TWO_NOTES)
    with DeviceGateway(url) as gateway:
        sent_home = hub_now_us()
        perf = perform(
            score,
            one_rig(score, [gateway]),
            RealClock(),
            instruments=in_use(robot_profile(), keyboard_profile()),
        )
        gateway.wait_acked()
        assert gateway.telemetry.homed
    assert perf.start_us - sent_home > 750_000  # the count-in started after homing (0.75 s)
    assert sim.early_commands == 0


def test_messages_over_the_size_limit_are_refused():
    from duet.protocol import MAX_MESSAGE_BYTES

    with pytest.raises(ValueError, match="limit 255"):
        Fault(code="X", detail="y" * MAX_MESSAGE_BYTES).to_json()


def test_two_performances_with_the_same_plan_seqs_are_acked_apart(sim_device):
    """Plans number from 1 every time; the gateway's wire seqs keep acks apart."""
    sim, url = sim_device
    score = load_song(TWO_NOTES)
    with DeviceGateway(url, profile=robot_profile()) as gateway:
        for _ in range(2):
            perform(
                score,
                one_rig(score, [gateway]),
                VirtualClock(hub_now_us()),
                instruments=in_use(robot_profile(), keyboard_profile()),
            )
            gateway.wait_acked()
        assert gateway.errors == [] and not gateway._unacked
    assert sim.commands > 0


def test_an_error_ack_stops_the_performance(sim_device):
    sim, url = sim_device
    with DeviceGateway(url) as gateway:
        gateway.send(Estop())
        gateway.send(Home(seq=7))
        with pytest.raises(DeviceFault, match="seq 7: error: emergency stop"):
            gateway.wait_acked()
        with pytest.raises(DeviceFault):
            gateway.send(Home(seq=8))  # nothing more is sent once the device refused
    assert gateway.errors == ["seq 7: error: emergency stop"]


@pytest.mark.parametrize(
    "sim_device", [{"home_sensor": False, "homing_timeout_us": 100_000}], indirect=True
)
def test_a_homing_fault_wakes_wait_ready_at_once(sim_device):
    _, url = sim_device
    with DeviceGateway(url) as gateway:
        gateway.send(Home(seq=1))
        started = time.monotonic()
        with pytest.raises(DeviceFault, match="HOMING_TIMEOUT"):
            gateway.wait_ready(timeout_s=10)
        assert time.monotonic() - started < 2  # not the full ten seconds


def test_a_lost_connection_is_raised_not_hung_on(sim_device):
    sim, url = sim_device
    gateway = DeviceGateway(url, resync_every_s=None).connect()
    try:
        gateway._call(gateway._ws.close())  # as if the device rebooted
        with pytest.raises(DeviceFault, match="connection closed|stopped"):
            gateway.wait_ready(timeout_s=5)
    finally:
        gateway.close()


@pytest.mark.parametrize("sim_device", [{"profile": robot_profile("glock-v1")}], indirect=True)
def test_a_device_with_other_limits_is_refused_at_connect(sim_device):
    _, url = sim_device
    with pytest.raises(DeviceMismatch, match="profile: device glock-v1"):
        DeviceGateway(url, profile=robot_profile()).connect()


# A rig with a slow carriage, and the bottles as a Hub that asked it knows them.
CRAWLING = bottles_on_a_carriage(100, 1000)
SLOW = as_it_says(robot_profile(), reachability(CRAWLING))


@pytest.mark.parametrize("sim_device", [{"profile": CRAWLING}], indirect=True)
def test_songs_are_fitted_to_the_times_a_rig_gives_for_itself(sim_device):
    """Before it is greeted, its profile's; after, its own. A song fitted to others is not
    started on it."""
    _, url = sim_device
    practices, rig, profile = Practices({}), LinkedRig(url), robot_profile()
    assert practices.carriage_on(rig, profile) == profile
    practices.greet(rig, profile)
    assert practices.carriage_on(rig, profile) == SLOW
    song = load_song(EXAMPLE)
    assert for_the_rig(song, SLOW)[0].song != for_the_rig(song, profile)[0].song
    with DeviceGateway(url, profile=profile) as connected:
        with pytest.raises(DeviceMismatch, match="start again"):
            BoardLinks(url, profile).check_fitted(connected)
        BoardLinks(url, SLOW).check_fitted(connected)
    other = robot_profile("glock-v1")  # another instrument: those times are not its
    assert practices.carriage_on(rig, other) == other


@pytest.mark.parametrize("sim_device", [{"profile": CRAWLING}], indirect=True)
def test_a_practice_refused_for_a_rig_s_own_times_starts_the_next_time(sim_device):
    """A rig's own page starts one without greeting it first: the first one learns them."""
    _, url = sim_device
    practices, rig, profile = Practices({}), LinkedRig(url), robot_profile()
    song = load_song(EXAMPLE)
    robot = practices.carriage_on(rig, profile)
    practice = practices.start(song, rig, robot, in_use(robot, keyboard_profile()), "play", None)
    practices._threads[practice.id].join(10)
    assert practice.state == "failed" and "start again" in practice.detail
    assert practices.carriage_on(rig, profile) == SLOW


def test_a_practice_on_a_rig_given_more_bottles_starts_the_next_time(sim_device):
    """Its bottles were found again since it was greeted: two more than it had."""
    _, url = sim_device
    practices, rig, profile = Practices({}), LinkedRig(url), robot_profile()
    inst = profile.instrument
    bot = inst.bot.revised({"positions": inst.bot.positions[:-2]})
    fewer = RobotProfile(inst.revised({"notes": inst.notes[:-2], "bot": bot}))
    practices._keep_carriage(rig, profile, reachability(fewer))
    robot = practices.carriage_on(rig, profile)
    assert robot.pitches == fewer.pitches
    song = for_the_rig(load_song(EXAMPLE), robot)[0].song
    practice = practices.start(song, rig, robot, in_use(robot, keyboard_profile()), "play", None)
    practices._threads[practice.id].join(10)
    assert practice.state == "failed" and "start again" in practice.detail
    assert practices.carriage_on(rig, profile).pitches == profile.pitches


@pytest.mark.parametrize("sim_device", [{"profile": CRAWLING}], indirect=True)
def test_the_command_line_plays_by_the_rig_s_own_times(sim_device):
    _, url = sim_device
    assert robot_on_device(argparse.Namespace(robot="bottles-v1", device=url)) == SLOW


def test_a_bottle_renamed_by_calibrating_is_refused_with_what_to_do(sim_device):
    """The rig's notes are its own: it still has the old name until it is told."""
    _, url = sim_device
    inst = robot_profile().instrument
    renamed = RobotProfile(inst.revised({"notes": (Note(name="B4", hz=493.9), *inst.notes[1:])}))
    with pytest.raises(DeviceMismatch, match="the rig's C5.*rig-guide.md, A renamed bottle"):
        DeviceGateway(url, profile=renamed).connect()


def test_a_song_fitted_to_the_profile_plays_on_a_rig_that_is_as_it_says(sim_device):
    _, url = sim_device
    with DeviceGateway(url, profile=robot_profile()) as connected:
        BoardLinks(url, robot_profile()).check_fitted(connected)


def test_a_rig_whose_firmware_does_not_say_what_it_can_play_is_to_be_updated(
    sim_device, monkeypatch
):
    """It would not know the notes it is sent either."""
    _, url = sim_device
    monkeypatch.setattr(
        "duet.rig_sim.server.carriage_channel", lambda robot, ch: Channel(ch, "carriage_striker")
    )
    with pytest.raises(OtherProtocol, match="update"):
        DeviceGateway(url, profile=robot_profile()).connect()
    with DeviceGateway(url) as lights:  # connected only to light the keys: it need not
        assert lights.said is None


@pytest.mark.parametrize(
    "wrong",
    [
        {"after_ms": (60,)},
        {"after_ms": (-1,) * 8},
        {"home_ms": "soon"},
        {"pitch": 73},
    ],
    ids=["a time missing", "less than no time", "no number", "a note with no bottle"],
)
def test_an_answer_no_rig_can_play_by_is_refused_at_connect(sim_device, monkeypatch, wrong):
    from duet.conductor.link.limits import reaches_of

    def answer(robot, ch):
        first, *rest = reaches_of(robot, ch)
        return [replace(first, **wrong), *rest]

    monkeypatch.setattr("duet.rig_sim.server.reaches_of", answer)
    _, url = sim_device
    with pytest.raises(DeviceMismatch, match="device sim-1|no bottle for the rig's C#5"):
        DeviceGateway(url, profile=robot_profile()).connect()


def test_a_real_board_is_not_driven_at_the_virtual_xylophone_s_speeds(sim_device):
    """Only an emulated board, which says it is the physical rig, plays as the virtual one."""
    _, url = sim_device  # a board that is no emulator, as far as its hello says
    with pytest.raises(DeviceMismatch, match="device bottles-v1, Hub bottles-virtual"):
        DeviceGateway(url, profile=robot_profile(VIRTUAL_XYLOPHONE)).connect()


def test_the_simulated_device_reports_the_firmware_s_duty_limit():
    from duet.conductor.link.limits import DutyLimit, mismatches

    hello, carriage, strip, midi, mic = SimulatedDevice().greeting()
    assert hello.board == "sim"
    assert hello.channels == 4 and strip.kind == "led_strip" and midi.kind == "midi_out"
    assert mic.kind == "microphone" and mic.count == 0  # none wired, as on the bench
    assert mismatches(DutyLimit.from_channel(carriage), robot_profile()) == []


@pytest.mark.parametrize("sim_device", [{"_lines": True}], indirect=True)
def test_a_serial_line_link_plays_like_the_websocket(sim_device):
    """tcp:// is a serial port as lines (QEMU, ser2net); boot noise goes to the console."""
    sim, url = sim_device
    score = load_song(EXAMPLE)
    with DeviceGateway(url, profile=robot_profile()) as gateway:
        assert gateway.hello.device_id == "sim-1"
        assert abs(gateway.sync.offset_us - sim.clock_offset_us) < 2000
        perform(
            score,
            one_rig(score, [gateway]),
            VirtualClock(hub_now_us()),
            instruments=in_use(robot_profile(), keyboard_profile()),
        )
        gateway.wait_acked()
        assert gateway.errors == []
        assert any("POWERON_RESET" in line for line in gateway.console)
    sim.rig.run()
    assert sim.rig.faults == [] and len(sim.rig.sounds) == 9


def test_line_links_need_a_host_and_port():

    from duet.conductor.link.lines import LineLink

    with pytest.raises(ValueError, match="tcp://host:port"):
        asyncio.run(LineLink.open("tcp://nohost"))


@pytest.mark.parametrize("sim_device", [{"protocol": 2}], indirect=True)
def test_a_device_on_another_protocol_is_refused_at_connect(sim_device):
    _, url = sim_device
    with pytest.raises(ConnectionError, match=f"protocol 2; this Hub speaks {PROTOCOL}"):
        DeviceGateway(url).connect()


def test_a_repeated_command_runs_once_on_the_simulator_as_on_the_firmware():
    """FR-D4 (the firmware's test_a_repeated_command_runs_once): a resend is answered
    the same way and runs once; a Hub greeting starts a new count."""
    sim = SimulatedDevice()
    sim.handle(Home(seq=1))
    strike = RingAt(10**12, 72, 90, seq=2, ch=0)
    assert [m for _, m in sim.handle(strike)] == [m for _, m in sim.handle(strike)]
    assert sim.commands == 2  # the home and the one note
    refused = [m for _, m in sim.handle(Play(seq=3, slot=5))]
    assert [m for _, m in sim.handle(Play(seq=3, slot=5))] == refused
    sim.handle(Greet())
    sim.handle(RingAt(2 * 10**12, 72, 90, seq=2, ch=0))
    assert sim.commands == 3


def test_the_simulator_answers_greet_and_stop_as_the_firmware_does():
    sim = SimulatedDevice()
    assert [m for _, m in sim.handle(Greet())] == sim.greeting()  # no ack: the greeting
    sim.rig.send(RingAt(10**12, 72, 90, ch=0))
    assert [m for _, m in sim.handle(Stop(seq=4))] == [Ack(seq=4)]
    assert sim.rig.received == []  # what was queued is dropped (protocol 5)


def test_a_practice_stops_on_the_simulator_too(sim_device):
    _, url = sim_device
    clock = StoppableClock()
    rain = load_song(EXAMPLE)

    class StopsSoon(Watcher):
        def connected(self, gateway) -> None:
            threading.Timer(0.5, clock.stop).start()

    with pytest.raises(Stopped):  # stopped, not failed: the simulator takes the stop
        play_live(
            rain, BoardLinks(url, robot_profile()), in_use(robot_profile(), keyboard_profile()),
            mode="play", ears=None, clock=clock, watcher=StopsSoon(),
        )  # fmt: skip


def test_titles_travel_as_utf8_as_the_firmware_reads_them():
    text = PlanUpload(slot=1, lines=2, title="Rain 🎵").to_json()
    assert "🎵" in text and "\\u" not in text
    assert parse_message(text) == PlanUpload(slot=1, lines=2, title="Rain 🎵")


def test_the_simulator_refuses_an_upload_whole_as_the_firmware_does():
    sim = SimulatedDevice()
    assert sim.handle(PlanUpload(seq=3, slot=0, lines=2)) == []
    assert sim.handle(RingAt(1_000, 72, 90, ch=0)) == []  # a line of the plan, not played
    (reply,) = sim.handle(RingAt(2_000, 72, 90, ch=0))
    assert reply[1] == Ack(seq=3, status="error: not supported by the simulator")
    assert sim.rig.received == []


def test_the_simulator_has_no_microphone_wired_as_the_bench_rig():
    sim = SimulatedDevice()
    sim.handle(Estop(seq=1))  # hearing is refused for the microphone, not the stop
    for msg in [Listen(on=True, seq=2), Expect(t_us=0, pitches=(60,), seq=3), Bottle(seq=4)]:
        ((_, reply),) = sim.handle(msg)
        assert reply == Ack(seq=msg.seq, status="error: no microphone wired")


@pytest.mark.parametrize(
    "strip",
    [
        {"strip_key": 10**18},  # would count white keys for ever
        {"nudge_mm": float("nan")},
        {"leds_per_m": float("inf")},
        {"strip_key": "C2"},
        {"count": 10**9},
        {"leds_per_m": 1000},
        {"nudge_mm": 1000.1},  # past the end of its metre of LEDs
        {"white_key_mm": 0},  # a board that does not say: before protocol 9
        {"white_key_mm": 31},
        {"low": 200, "high": 220},
        {"low": 60, "high": 48},
        {"low": 48, "high": 58},  # less than an octave: a note off it has nowhere to fold
        {"high": "C8"},
    ],
)
def test_a_strip_set_up_beyond_what_a_board_accepts_is_refused(strip):
    from duet.conductor.link.limits import strip_problem

    bench = Channel(
        ch=1,
        kind="led_strip",
        count=60,
        strip_key=36,
        leds_per_m=60,
        white_key_mm=23.5,
        low=21,
        high=108,
    )
    assert strip_problem(bench) is None
    assert strip_problem(Channel(ch=1, kind="led_strip", count=176)) is None  # no setup
    assert strip_problem(dataclasses.replace(bench, **strip)) is not None
    assert strip_problem(dataclasses.replace(bench, nudge_mm=-1000)) is None  # its length


# What the simulated device answers to every kind of message, in a conversation that goes
# through an upload it refuses, hearing, a stop, an emergency stop and a new greeting:
# pinned, on a clock that ticks 10 µs each time it is read.
CONVERSATION = [
    Greet(),
    TimePing(5, seq=1),
    Heartbeat(),
    Home(seq=2),
    ReadyAt(10, 77, seq=3, ch=0),  # before homing ends: early
    RingAt(9_000_000_000, 72, 90, seq=4, ch=0),
    Home(seq=2),  # sent again: answered as the first time
    LedFrameAt(9_000_100_000, 0, 3, (255, 255, 255), seq=5, ch=1),
    PlanUpload(slot=1, lines=2, title="x", seq=6),
    RingAt(1, 72, 90, seq=7, ch=0),  # the upload's lines
    RingAt(2, 72, 90, seq=8, ch=0),
    PlanUpload(slot=1, lines=0, seq=9),
    Play(slot=1, seq=10),
    Listen(ch=3, on=True, seq=11),
    Expect(ch=3, t_us=5, pitches=(60,), seq=12),
    Bottle(ch=3, t_us=5, pitch=72, seq=13),
    Stop(seq=14),
    Estop(seq=15),
    RingAt(9_000_200_000, 72, 90, seq=16, ch=0),
    Listen(ch=3, on=False, seq=17),
    Greet(),
    Home(seq=2),  # a new conversation: answered anew
]


def conversation(device: SimulatedDevice, messages) -> dict:
    """Each message's replies (with their delays), and what the device counted."""
    replies = [
        [m.to_json(), [[delay, r.to_json()] for delay, r in device.handle(m)]] for m in messages
    ]
    counted = {
        "commands": device.commands,
        "heartbeats": device.heartbeats,
        "early_commands": device.early_commands,
        "estopped": device.estopped,
        "refusing": device.refusing,
        "queued": len(device.rig.received),
    }
    return {"replies": replies, "counted": counted}


def test_the_simulated_device_s_replies_are_as_pinned(monkeypatch):
    ticks = iter(range(1_000_000, 10**12, 10))
    monkeypatch.setattr("duet.rig_sim.server.hub_now_us", lambda: next(ticks))
    talks = {
        "every kind": conversation(SimulatedDevice(), CONVERSATION),
        "homing from afar": conversation(SimulatedDevice(start_steps=8000), [Home(seq=1)]),
        "no home sensor": conversation(SimulatedDevice(home_sensor=False), [Home(seq=1)]),
    }
    now, then = pinned("simulated-device-replies", talks)
    assert now == then


def test_a_refused_upload_takes_its_lines_and_is_answered_once_at_the_last():
    device = SimulatedDevice()
    assert device.handle(PlanUpload(slot=0, lines=3, seq=4)) == []
    lines = [device.handle(RingAt(i, 72, 90, seq=5 + i, ch=0)) for i in range(3)]
    assert lines[:2] == [[], []] and [a.seq for _, a in lines[2]] == [4]
    assert "not supported" in lines[2][0][1].status
    assert not device.rig.received and device.commands == 0  # none reached the rig
    assert [a.seq for _, a in device.handle(RingAt(9, 72, 90, seq=8, ch=0))] == [8]  # run


def test_homing_is_answered_when_it_ends():
    far = SimulatedDevice(start_steps=8000)
    (_, ack), (after_s, told) = far.handle(Home(seq=1))
    homing = far.rig.homings[-1]
    assert ack.status == "ok" and isinstance(told, Telemetry) and told.homed
    assert after_s == (homing.end_us - homing.start_us) / 1e6 > 0
    (_, ack), (_, told) = SimulatedDevice(home_sensor=False).handle(Home(seq=1))
    assert isinstance(told, Fault) and told.code == "HOMING_TIMEOUT"
