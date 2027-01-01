// Native unit tests for the firmware core. Build and run: make -C firmware test
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#include "duet_driver_steps.hpp"
#include "duet_network_watch.hpp"
#include "duet_wifi_join.hpp"
#include "duet_panel.hpp"
#include "rig.h"
#include "duet_json.hpp"
#include "duet_player.hpp"
#include "duet_instruments.hpp"
#include "duet_features.hpp"
#include "duet_midi.hpp"
#include "duet_orchestrator_lite.hpp"
#include "duet_plan.hpp"
#include "duet_protocol.hpp"
#include "duet_queue.hpp"
#include "duet_sim_hal.hpp"
#include "duet_xylophone_demo.hpp"
#include "demo_song.h"
#include "duet_instrument_data.hpp"

using namespace duet;

// The rig's channels, exactly as every board has them (src/rig.h).
static constexpr const Channels& kRig = BOARD_CHANNELS;

static int failures = 0;
#define CHECK(cond)                                                    \
  do {                                                                 \
    if (!(cond)) {                                                     \
      std::printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);      \
      ++failures;                                                      \
    }                                                                  \
  } while (0)

struct Capture : Sink {
  std::vector<std::string> sent;
  bool fast = true;  // a link that carries the sound
  void send(const char* json) override { sent.emplace_back(json); }
  bool carries_sound() const override { return fast; }
  bool has(const char* text) const {
    for (auto& s : sent)
      if (s.find(text) != std::string::npos) return true;
    return false;
  }
};

static void test_parse() {
  Command c;
  CHECK(parse(R"({"type":"ready_at","seq":3,"ch":0,"t_us":1500,"pitch":76})", c));
  CHECK(c.type == Type::ReadyAt && c.seq == 3 && c.t_us == 1500 && c.pitch == 76);
  CHECK(parse(R"({"type":"led_frame_at","seq":4,"ch":1,"t_us":9,"first":10,"count":2,"rgb":[255,40,0]})", c));
  CHECK(c.type == Type::LedFrameAt && c.first == 10 && c.count == 2 && c.rgb[0] == 255 && c.rgb[1] == 40);
  CHECK(parse(R"({"type":"ring_at","seq":5,"ch":0,"t_us":123456789012,"pitch":76,"vel":90})", c));
  CHECK(c.type == Type::RingAt && c.t_us == 123456789012LL && c.pitch == 76 && c.vel == 90);
  CHECK(!parse(R"({"type":"ring_at","seq":5,"ch":0,"t_us":9,"pitch":76,"vel":0})", c));  // silent
  CHECK(!parse(R"({"type":"strike_at","seq":5,"ch":0,"t_us":9,"pulse_us":20000})", c));  // the rig's own
  CHECK(parse(R"({"type":"time_ping","seq":7,"t1":42})", c) && c.t1 == 42);
  CHECK(parse(R"({"type":"heartbeat","seq":0})", c) && c.type == Type::Heartbeat);
  CHECK(!parse(R"({"type":"dance"})", c));
  CHECK(!parse(R"({"type":"ring_at","seq":1})", c));  // missing fields
  CHECK(!parse(R"({"type":"led_frame_at","t_us":1,"first":0,"count":1,"rgb":[300,0,0]})", c));
}

static void test_queue_orders_by_time() {
  CommandQueue<8> q;
  int64_t times[] = {50, 10, 30, 10, 20};
  for (int i = 0; i < 5; ++i) {
    Command c;
    c.t_us = times[i];
    c.seq = i;
    CHECK(q.push(c));
  }
  int64_t prev_t = -1, prev_seq = -1;
  while (!q.empty()) {
    Command c = q.pop();
    CHECK(c.t_us > prev_t || (c.t_us == prev_t && c.seq > prev_seq));
    prev_t = c.t_us;
    prev_seq = c.seq;
  }
  CommandQueue<2> small;
  Command c;
  CHECK(small.push(c) && small.push(c) && !small.push(c));
}

static void run_until(Instruments& instruments, SimHal& hal, int64_t end_us) {
  for (; hal.now_us <= end_us; hal.now_us += 100) instruments.poll(hal.now_us);
}

// The carriage and striker's own commands, as a note's are queued: what their driver does
// with them, whatever asked.
static void move_at(Instruments& instruments, int64_t t_us, int32_t steps, float v = 500, float a = 5000) {
  Command c;
  c.type = Type::MoveAt;
  c.t_us = t_us;
  c.target_steps = steps;
  c.v_max_mm_s = v;
  c.a_max_mm_s2 = a;
  CHECK(instruments.submit(c, 0));
}

static void strike_at(Instruments& instruments, int64_t t_us, int32_t pulse_us = 20000) {
  Command c;
  c.type = Type::StrikeAt;
  c.t_us = t_us;
  c.pulse_us = pulse_us;
  CHECK(instruments.submit(c, 0));
}

static void test_a_bottle_rings_at_its_time() {
  SimHal hal;
  hal.set_position(5000);
  Capture out;
  Instruments instruments(hal, out, kRig);
  instruments.on_message(R"({"type":"home","seq":1})", 0);
  CHECK(!instruments.homed());
  run_until(instruments, hal, 3000000);
  CHECK(instruments.homed() && hal.position() == 0);
  CHECK(out.has(R"({"type":"telemetry","seq":0,"homed":true,"position":0,"queued":0})"));
  int64_t t0 = hal.now_us;
  char msg[200];
  std::snprintf(msg, sizeof msg, R"({"type":"ring_at","seq":2,"ch":0,"t_us":%lld,"pitch":76,"vel":90})", (long long)(t0 + 400000));
  instruments.on_message(msg, t0);
  CHECK(out.has(R"("seq":2,"status":"ok")") && instruments.queued() == 2);  // a move and a strike
  run_until(instruments, hal, t0 + 500000);
  CHECK(hal.events.size() == 1 && hal.events[0].a == 5680);  // the bottle of E5
  const int64_t fires = t0 + 400000 - 12000;  // it sounds 12 ms after the solenoid is told
  CHECK(hal.events[0].t_us >= fires && hal.events[0].t_us < fires + 200);
  CHECK(instruments.stats().faults == 0);
}

static void test_the_carriage_moves_as_the_stepper_driver_moves_it() {
  SimHal hal;
  hal.move_to(4000, 2000, 10000);  // 0.2 s up to 2000 steps/s (200 steps), along, 0.2 s down
  hal.now_us = 100000;
  CHECK(hal.position() == 50);  // a t^2 / 2
  hal.now_us = 1100000;  // halfway in time: halfway there
  CHECK(hal.position() == 2000);
  hal.now_us = 2200000;
  CHECK(!hal.is_moving() && hal.position() == 4000);
  CHECK(hal.moves.size() == 1 && hal.moves[0].from == 0 && hal.moves[0].to == 4000);
}

static void test_homing_finds_the_sensor_when_a_stepper_would() {
  // From 2500 steps at the firmware's homing speed and acceleration (4000 steps/s,
  // 16000 steps/s^2): 0.25 s and 500 steps to speed, then 2000 steps at speed, 0.5 s.
  // The Hub's model says the same (tests/test_rig_homing.py).
  SimHal hal;
  hal.set_position(2500);
  Capture out;
  Instruments instruments(hal, out, kRig);
  instruments.on_message(R"({"type":"home","seq":1})", 0);
  while (!instruments.homed()) instruments.poll(hal.now_us += 50);
  CHECK(hal.now_us >= 750000 && hal.now_us <= 750050);
}

static void test_leds_outside_the_strip_are_refused() {
  SimHal hal;
  Capture out;
  Instruments instruments(hal, out, kRig);  // 176 LEDs
  instruments.on_message(R"({"type":"led_frame_at","seq":1,"ch":1,"t_us":1000,"first":170,"count":6,"rgb":[9,9,9]})", 0);
  instruments.on_message(R"({"type":"led_frame_at","seq":2,"ch":1,"t_us":1000,"first":170,"count":7,"rgb":[9,9,9]})", 0);
  instruments.on_message(R"({"type":"led_frame_at","seq":3,"ch":1,"t_us":1000,"first":-1,"count":2,"rgb":[9,9,9]})", 0);
  CHECK(out.has(R"("seq":1,"status":"ok")"));
  CHECK(out.has(R"("seq":2,"status":"error: LEDs outside the strip")"));
  CHECK(out.has(R"("seq":3,"status":"error: LEDs outside the strip")"));
}

static void test_strike_before_arrival_is_refused() {
  SimHal hal;
  Capture out;
  Instruments instruments(hal, out, kRig);
  instruments.on_message(R"({"type":"home","seq":1})", 0);
  move_at(instruments, 1000, 16880);
  strike_at(instruments, 200000);
  run_until(instruments, hal, 300000);
  CHECK(out.has("NOT_ARRIVED"));
  CHECK(hal.events.empty());
}

static Config with_distance_sensor() {
  Config config;
  config.bottle_near_mm = 200;
  return config;
}

static void test_the_distance_sensor_refuses_a_strike_off_a_bottle() {
  SimHal hal;
  hal.bottles = {6400};
  Capture out;
  Instruments instruments(hal, out, kRig, with_distance_sensor());
  instruments.on_message(R"({"type":"home","seq":1})", 0);
  move_at(instruments, 1000, 6400);  // under the bottle
  strike_at(instruments, 1000000);
  move_at(instruments, 1100000, 12000);  // under nothing
  strike_at(instruments, 2100000);
  for (; hal.now_us <= 2200000; hal.now_us += 100) {  // the Hub keeps talking: no watchdog
    if (hal.now_us % 500000 == 0) instruments.on_message(R"({"type":"heartbeat","seq":0})", hal.now_us);
    instruments.poll(hal.now_us);
  }
  CHECK(out.has("OFF_BOTTLE") && !out.has("SENSOR_SILENT"));
  CHECK(hal.events.size() == 1 && hal.events[0].a == 6400);
}

static bool near(int32_t a, int32_t b, int32_t by) { return std::abs(a - b) <= by; }

static void test_the_carriage_finds_its_bottles() {
  SimHal hal;
  hal.set_position(3000);
  hal.bottles = {400, 6400, 12400, 17600};  // the outer two reach past the rail's ends
  Capture out;
  Instruments instruments(hal, out, kRig, with_distance_sensor());
  CHECK(instruments.finds_bottles() && instruments.finder().state() == BottleFinder::State::Idle);
  instruments.find_bottles(4, 0);
  CHECK(!instruments.at_rest());
  move_at(instruments, 1000, 6400);  // waits: nothing moves the carriage meanwhile
  while (instruments.finder().finding() && hal.now_us < 30000000) instruments.poll(hal.now_us += 100);
  CHECK(instruments.queued() == 1 && hal.position() == 0);
  CHECK(instruments.finder().state() == BottleFinder::State::Found);
  CHECK(instruments.homed() && hal.now_us > 9000000);  // the rail twice at 4000 steps/s
  const BottlePlaces& found = instruments.finder().found();
  CHECK(found.count == 4);
  CHECK(near(found.steps[1], 6400, 80) && near(found.steps[2], 12400, 80));  // 1 mm
  // Those at the rail's ends are seen only in part: their middle is of that part.
  CHECK(near(found.steps[0], 1200 / 2, 80) && near(found.steps[3], (16800 + 18288) / 2, 80));
  CHECK(hal.events.empty() && !out.has("fault"));  // nothing struck
}

// It turns back once it has passed as many as it was told of: the rail may end there.
static void test_the_carriage_goes_no_further_than_its_last_bottle() {
  SimHal hal;
  hal.bottles = {2000, 5000, 7200};  // the third begins 600 steps after the second ends
  Capture out;
  Instruments instruments(hal, out, kRig, with_distance_sensor());
  instruments.find_bottles(2, 0);
  int32_t furthest = 0;
  while (instruments.finder().finding() && hal.now_us < 30000000) {
    instruments.poll(hal.now_us += 100);
    furthest = std::max(furthest, hal.position());
  }
  const BottlePlaces& found = instruments.finder().found();
  CHECK(found.count == 2 && near(found.steps[0], 2000, 80) && near(found.steps[1], 5000, 80));
  CHECK(furthest < 6500 && hal.position() == 0);
}

static void test_finding_the_bottles_ends_when_stopped_or_held_up() {
  for (int how = 0; how < 3; ++how) {
    SimHal hal;
    hal.bottles = {12400};
    Capture out;
    Instruments instruments(hal, out, kRig, with_distance_sensor());
    instruments.find_bottles(1, 0);
    run_until(instruments, hal, 2000000);
    CHECK(instruments.finder().finding() && hal.is_moving());
    if (how == 0) instruments.cancel();
    if (how == 1) instruments.estop();
    if (how == 2) hal.slip = hal.position();  // jammed at the motor end: the sensor sees it
    run_until(instruments, hal, 2100000);
    CHECK(instruments.finder().state() == BottleFinder::State::Failed && !hal.is_moving());
    CHECK(instruments.finder().found().count == 0 && out.has("STALL") == (how == 2));
    CHECK(std::string(instruments.finder().why()) ==
          (how == 2 ? "the carriage was held up on the way" : "it was stopped"));
  }
}

static BottleFinder after_runs(const BottlePlaces& out, const BottlePlaces& back) {
  constexpr int32_t kEnd = 18288, kStep = 80;
  auto over = [](const BottlePlaces& b, int32_t at) {
    for (int32_t i = 0; i < b.count; ++i)
      if (std::abs(at - b.steps[i]) <= 1000) return true;
    return false;
  };
  BottleFinder finder;
  finder.start(3);
  finder.reading(true, 5000);  // while homing: not counted
  CHECK(finder.arrived(0, kEnd) == kEnd);
  for (int32_t at = 0; at <= kEnd; at += kStep) finder.reading(over(out, at), at);
  finder.reading(true, 9000);  // one stray reading, either way, changes nothing
  CHECK(finder.arrived(kEnd, kEnd) == 0);
  for (int32_t at = kEnd; at >= 0; at -= kStep) finder.reading(over(back, at), at);
  CHECK(!finder.arrived(0, kEnd));
  return finder;
}

static void test_the_two_runs_along_the_rail_must_agree() {
  BottleFinder both = after_runs({2, {4300, 9300}}, {2, {4100, 9100}});  // the sensor's lag
  CHECK(both.state() == BottleFinder::State::Found && both.found().count == 2);
  CHECK(near(both.found().steps[0], 4200, 40) && near(both.found().steps[1], 9200, 40));
  CHECK(after_runs({2, {4000, 9000}}, {1, {4000}}).state() == BottleFinder::State::Failed);
  CHECK(after_runs({2, {4000, 9000}}, {2, {4000, 10000}}).state() == BottleFinder::State::Failed);
  CHECK(after_runs({}, {}).found().count == 0);
}

static void test_found_bottles_are_saved_and_played_by() {
  PlacedCarriage carriage(kCarriageInstruments[0]);
  const Channel channels[] = {{ChannelKind::CarriageStriker, 0, &carriage.instrument}};
  const Channels board{channels, 1};
  SimHal hal;
  Capture out;
  Instruments instruments(hal, out, board, with_distance_sensor());
  MemorySetlist store;
  Player player(instruments, store, out, Identity{"duet-rig-1", "b", "bottles-v1", 0, board});
  MemorySettingsStore settings;
  Panel panel(player, settings);
  auto ask = [&](const char* method, const char* path, const char* body = "") {
    return panel.handle(method, path, body, Caller{}, hal.now_us);
  };
  auto find = [&](size_t bottles, const char* body = "") {
    hal.bottles.clear();
    for (size_t i = 0; i < bottles; ++i) hal.bottles.push_back(carriage.notes[i].steps + 320);
    CHECK(ask("POST", "/api/bottles/find", body).status == 200);
    CHECK(ask("GET", "/api/info").body.find(R"("state":"finding")") != std::string::npos);
    CHECK(ask("POST", "/api/bottles/find").body == R"({"error":"finding the bottles"})");
    while (!player.at_rest()) player.poll(hal.now_us += 100);
  };
  CHECK(ask("GET", "/api/bottles").status == 405 && ask("POST", "/api/bottles/x").status == 404);
  CHECK(ask("POST", "/api/bottles").body == R"({"error":"the bottles have not been found yet"})");
  find(7);
  CHECK(ask("POST", "/api/bottles").body == R"({"error":"found 7 bottles, not 8"})");
  find(8);
  Response saved = ask("POST", "/api/bottles");
  CHECK(saved.status == 200 && saved.restart);
  carriage.place(settings.load().bottles);  // as at power-on
  for (size_t i = 0; i < 8; ++i)
    CHECK(near(carriage.instrument.notes[i].steps, kCarriageInstruments[0].notes[i].steps + 320, 80));
  const int32_t first = carriage.instrument.notes[0].steps;
  player.describe();
  const size_t told = out.sent.size();
  CHECK(out.sent[told - 8].find(R"("pitch":72,"home_ms":)") != std::string::npos);  // each bottle
  carriage.place(BottlePlaces{});  // none saved: as it was
  CHECK(carriage.instrument.notes[0].steps == first);

  // Six stand there: saved, they are all the rig has, and no song asks for a seventh.
  for (const char* wrong : {R"({"bottles":0})", R"({"bottles":9})", R"({"bottles":2.5})", "{}", "6"})
    CHECK(ask("POST", "/api/bottles/find", wrong).body ==
          R"({"error":"bottles is a whole number, 1-8"})");
  find(6, R"({"bottles":6})");
  CHECK(ask("GET", "/api/info").body.find(R"("needed":6,"most":8)") != std::string::npos);
  CHECK(ask("POST", "/api/bottles").status == 200);
  carriage.place(settings.load().bottles);
  CHECK(carriage.instrument.note_count == 6);
  Command note;
  note.type = Type::RingAt;
  note.vel = 90;
  note.pitch = 81;  // the sixth
  CHECK(instruments.refusal(note).empty());
  note.pitch = 83;
  CHECK(instruments.refusal(note) == "no bottle sounds that note");
  // And back to eight.
  find(8, R"({"bottles":8})");
  CHECK(ask("POST", "/api/bottles").status == 200);
  carriage.place(settings.load().bottles);
  CHECK(carriage.instrument.note_count == 8);
  player.estop(hal.now_us);
  CHECK(ask("POST", "/api/bottles/find").body == R"({"error":"emergency stop"})");
}

static void test_a_strike_before_the_sensor_reads_again_is_not_judged() {
  // The carriage arrives under nothing and strikes at once, sooner than the sensor's
  // next reading: what it saw on the way says nothing about where it stopped.
  SimHal hal;
  hal.bottles = {6400};
  Capture out;
  Instruments instruments(hal, out, kRig, with_distance_sensor());
  instruments.on_message(R"({"type":"home","seq":1})", 0);
  move_at(instruments, 1000, 12000);
  run_until(instruments, hal, 1000);
  while (hal.is_moving()) instruments.poll(hal.now_us += 100);
  strike_at(instruments, hal.now_us + 1000);
  run_until(instruments, hal, hal.now_us + 2000);
  CHECK(!out.has("OFF_BOTTLE") && hal.events.size() == 1);
}

static void test_a_silent_distance_sensor_is_reported_once() {
  SimHal hal;  // no bottles: its sensor never reads
  Capture out;
  Instruments instruments(hal, out, kRig, with_distance_sensor());
  run_until(instruments, hal, 3000000);
  int reports = 0;
  for (auto& line : out.sent) reports += line.find("SENSOR_SILENT") != std::string::npos;
  CHECK(reports == 1);
}

static void test_a_move_waits_for_the_solenoid_to_let_go() {
  // Found by the fuzzer: a strike and a move due in the same poll started the carriage
  // with the hammer still out against the bottle.
  SimHal hal;
  Capture out;
  Instruments instruments(hal, out, kRig);
  instruments.on_message(R"({"type":"home","seq":1})", 0);
  strike_at(instruments, 1000);
  move_at(instruments, 1000, 6400);
  run_until(instruments, hal, 15000);  // inside the pulse
  CHECK(!hal.is_moving() && hal.position() == 0);
  run_until(instruments, hal, 35000);  // after it
  CHECK(hal.is_moving() && !out.has("fault"));
}

static void test_a_command_at_the_earliest_time_runs_late_without_overflow() {
  // Found by the fuzzer, under the undefined-behaviour sanitizer.
  SimHal hal;
  Capture out;
  Instruments instruments(hal, out, kRig);
  instruments.on_message(R"({"type":"led_frame_at","seq":1,"ch":1,"t_us":-9223372036854775808,"first":0,"count":1,"rgb":[9,9,9]})", 1000);
  run_until(instruments, hal, 2000);
  CHECK(instruments.stats().late == 1);
}

static void test_safety_rules() {
  SimHal hal;
  Capture out;
  Instruments instruments(hal, out, kRig);
  strike_at(instruments, 10);
  run_until(instruments, hal, 1000);
  CHECK(out.has("NOT_HOMED"));

  instruments.on_message(R"({"type":"home","seq":2})", hal.now_us);
  move_at(instruments, 2000, 99999);
  run_until(instruments, hal, 3000);
  CHECK(out.has("SOFT_LIMIT"));

  // Watchdog: a long move, then silence from the Hub.
  move_at(instruments, 4000, 16880, 20, 5000);
  run_until(instruments, hal, 1200000);
  CHECK(out.has("WATCHDOG") && !hal.is_moving() && !instruments.homed());

  // Emergency stop latches and refuses new commands.
  instruments.on_message(R"({"type":"estop","seq":5})", hal.now_us);
  instruments.on_message(R"({"type":"home","seq":6})", hal.now_us);
  CHECK(instruments.estopped() && out.has(R"("seq":6,"status":"error: emergency stop")"));
  instruments.on_message("garbage", hal.now_us);
  CHECK(out.has("cannot parse"));
}

static void test_duty_cycle_limit() {
  SimHal hal;
  Capture out;
  Instruments instruments(hal, out, kRig);
  instruments.on_message(R"({"type":"home","seq":1})", 0);
  // 50 ms pulses every 100 ms = 50% duty; the limit is 20% over 10 s (2 s on).
  for (int i = 0; i < 60; ++i) {
    strike_at(instruments, 1000 + i * 100000, 50000);
  }
  for (; hal.now_us <= 6100000; hal.now_us += 100) {
    if (hal.now_us % 500000 == 0) instruments.on_message(R"({"type":"time_ping","seq":0,"t1":0})", hal.now_us);
    instruments.poll(hal.now_us);
  }
  CHECK(hal.events.size() == 40);  // 40 * 50 ms = 2 s
  CHECK(out.has("DUTY_CYCLE"));
}

static void test_duty_cannot_be_bypassed_with_short_pulses() {
  // Review finding: 1000 strikes of 5 ms, 10 ms apart, is 50% on-time. With a history of
  // only 256 strikes, the old check forgot the oldest strikes and let all of them fire.
  SimHal hal;
  Capture out;
  Instruments instruments(hal, out, kRig);
  instruments.on_message(R"({"type":"home","seq":1})", 0);
  int64_t fired_on_us = 0;
  for (int i = 0; i < 1000; ++i) {
    int64_t t = 1000 + i * 10000LL;
    hal.now_us = t - 500;
    strike_at(instruments, t, 5000);
    instruments.on_message(R"({"type":"heartbeat","seq":0})", hal.now_us);
    size_t before = hal.events.size();
    for (; hal.now_us <= t + 100; hal.now_us += 100) instruments.poll(hal.now_us);
    if (hal.events.size() > before) fired_on_us += 5000;
  }
  CHECK(fired_on_us <= 2000000);  // at most 20% of the 10 s window
  CHECK(out.has("DUTY_CYCLE"));
}

static void test_greeting_hello_then_channels_and_oversize_is_rejected() {
  {
    SimHal hal;
    Capture out;
    Instruments instruments(hal, out, kRig);
    MemorySetlist store;
    Player player(instruments, store, out,
               Identity{"duet-rig-1", "esp32-classic", "bottles-v1", kWifi | kPlayButton, kRig});
    player.greet();
    CHECK(out.sent.size() == 5);  // hello, then one message per channel
    CHECK(out.sent[0] ==
          R"({"type":"hello","seq":0,"protocol":9,"device_id":"duet-rig-1","board":"esp32-classic",)"
          R"("profile":"bottles-v1","features":["wifi","play_button"],"channels":4})");
    CHECK(out.sent[1].find(R"({"type":"channel","seq":0,"ch":0,"kind":"carriage_striker")") == 0);
    CHECK(out.sent[1].find(R"("latency_ms":12,)") != std::string::npos);
    CHECK(out.sent[1].find(R"("duty_limit":0.200)") != std::string::npos);
    CHECK(out.sent[2] == R"({"type":"channel","seq":0,"ch":1,"kind":"led_strip","count":176,"strip_key":21,"nudge_mm":0,"leds_per_m":144,"white_key_mm":23.5,"low":21,"high":108,"lights":true})");
    CHECK(out.sent[3] == R"({"type":"channel","seq":0,"ch":2,"kind":"midi_out","count":0})");
    // Built without a microphone wired: its channel says so, with no samples a second.
    CHECK(out.sent[4] == R"({"type":"channel","seq":0,"ch":3,"kind":"microphone","count":0})");
    // On a serial link the Hub asks for the greeting, and hears the same again.
    player.on_message(R"({"type":"greet","seq":0})", 0);
    CHECK(out.sent.size() == 10 && out.sent[5] == out.sent[0] && out.sent[9] == out.sent[4]);
  }
  {  // A carriage's channel says how many bottles, and describe tells of each.
    const Channel said[] = {{ChannelKind::CarriageStriker, 0, &kCarriageInstruments[0]}};
    const Channels channels{said, 1};
    SimHal hal;
    Capture out;
    Instruments instruments(hal, out, channels);
    MemorySetlist store;
    Player player(instruments, store, out,
                  Identity{"duet-rig-1", "esp32-classic", "bottles-v1", kWifi, channels});
    player.greet();
    CHECK(out.sent[1].find(R"("count":8,)") != std::string::npos);
    player.on_message(R"({"type":"describe","seq":0})", 0);
    CHECK(out.sent.size() == 2 + 8);
    CHECK(out.sent.back() == R"({"type":"reach","seq":0,"ch":0,"pitch":84,"home_ms":183,)"
                             R"("after_ms":[194,180,165,152,137,120,98,60]})");
  }
  for (const CarriageInstrument& plays : kCarriageInstruments) {  // each fits one message
    char text[kMaxMessage + 1];
    CHECK(static_cast<size_t>(write_reach(text, sizeof text, 0, plays, 0)) <= kMaxMessage);
  }
  // The longest hello possible (every feature, long names) still fits one message.
  char buf[kMaxMessage + 1];
  uint32_t all = 0;
  for (const FeatureName& f : kFeatureNames) all |= f.feature;
  int n = write_hello(buf, sizeof buf,
                      Identity{"a-device-id-of-32-characters-xxx", "a-board-name-24-chars-xx",
                               "a-profile-id-24-chars-xx", all, kRig});
  CHECK(n > 0 && n <= static_cast<int>(kMaxMessage));
  CHECK(write_channel(buf, sizeof buf, 0, RIG_CHANNELS[0], Config{}) <= int(kMaxMessage));
  SimHal hal;
  Capture out;
  Instruments instruments(hal, out, kRig);
  instruments.on_oversize(0);
  CHECK(out.has("error: message too long"));
}

static void test_time_ping() {
  SimHal hal;
  Capture out;
  Instruments instruments(hal, out, kRig);
  instruments.on_message(R"({"type":"time_ping","seq":9,"t1":111})", 5555);
  CHECK(out.has(R"({"type":"time_pong","seq":9,"t1":111,"t2":5555,"t3":5555})"));
}

// Play from memory -------------------------------------------------------------

struct Rig {
  SimHal hal;
  Capture out;
  Instruments instruments{hal, out, kRig};
  MemorySetlist store;
  Player player{instruments, store, out, Identity{"duet-rig-1", "native", "bottles-v1", kPlayButton, kRig}};

  void msg(const char* json) { player.on_message(json, hal.now_us); }
  void run_until(int64_t t_us) {
    for (; hal.now_us <= t_us; hal.now_us += 50) player.poll(hal.now_us);
  }
  int strikes() const {
    int n = 0;
    for (auto& e : hal.events) n += e.kind[0] == 's';
    return n;
  }
  const SimEvent* first_strike() const {
    for (auto& e : hal.events)
      if (e.kind[0] == 's') return &e;
    return nullptr;
  }
};

// FR-D4: a command the Hub sends twice is answered the same way and runs once; a Hub
// connecting starts a new count.
static void test_a_repeated_command_runs_once() {
  Rig r;
  r.msg(R"({"type":"home","seq":1})");
  r.run_until(1000);
  const char* strike = R"({"type":"ring_at","seq":2,"ch":0,"t_us":900000,"pitch":72,"vel":90})";
  r.msg(strike);
  r.msg(strike);  // a resend
  CHECK(r.instruments.queued() == 2);  // one move, one strike
  int oks = 0;
  for (auto& s : r.out.sent) oks += s == R"({"type":"ack","seq":2,"status":"ok"})";
  CHECK(oks == 2);
  r.run_until(950000);
  CHECK(r.strikes() == 1);

  r.msg(R"({"type":"play","seq":3,"slot":5})");  // refused: the answer is remembered too
  r.msg(R"({"type":"play","seq":3,"slot":5})");
  int refusals = 0;
  for (auto& s : r.out.sent) refusals += s.find(R"("seq":3,"status":"error: no plan)") != std::string::npos;
  CHECK(refusals == 2);

  r.msg(R"({"type":"greet","seq":0})");  // a new connection: seq 2 is a new command
  r.msg(R"({"type":"ring_at","seq":2,"ch":0,"t_us":1100000,"pitch":72,"vel":90})");
  r.run_until(1200000);
  CHECK(r.strikes() == 2);
}

// A stored plan that cannot be played is a fault like any other: sent, and counted.
static void test_a_stored_plan_that_fails_is_a_counted_fault() {
  Rig r;
  r.store.begin(0, "");
  r.store.append("not a command");  // written behind the player's back: never checked
  r.store.finish();
  r.msg(R"({"type":"play","seq":1,"slot":0})");
  r.run_until(1000000);
  CHECK(r.out.has("PLAN_CORRUPT") && r.instruments.stats().faults == 1 && !r.player.playing());
}

// Lost steps: homing finds them and recounts (LOST_STEPS); the sensor seeing the
// carriage where the count says it is far away stops everything (STALL).
static void test_lost_steps_are_found() {
  Rig r;
  r.msg(R"({"type":"home","seq":1})");
  r.run_until(1000);
  move_at(r.instruments, 2000, 6400);
  r.run_until(400000);
  CHECK(r.hal.position() == 6400 && !r.out.has("LOST_STEPS"));
  r.hal.slip = 300;  // the motor skipped 300 steps on the way out
  r.msg(R"({"type":"home","seq":3})");
  r.run_until(5000000);
  CHECK(r.instruments.homed() && r.hal.position() == 0);
  CHECK(r.out.has(R"("code":"LOST_STEPS","detail":"the carriage was 300 steps from its count)"));

  r.msg(R"({"type":"home","seq":4})");  // homing again finds no more lost
  r.run_until(6000000);
  int lost = 0;
  for (auto& s : r.out.sent) lost += s.find("LOST_STEPS") != std::string::npos;
  CHECK(lost == 1);

  r.msg(R"({"type":"heartbeat","seq":0})");
  move_at(r.instruments, 6100000, 6400);
  r.run_until(6600000);
  r.hal.slip = 6400;  // jammed at home while the count says 6400
  r.run_until(6601000);
  CHECK(r.out.has(R"("code":"STALL")") && !r.instruments.homed());
  strike_at(r.instruments, 6700000);
  r.run_until(6800000);
  CHECK(r.strikes() == 0 && r.out.has("NOT_HOMED"));  // nothing strikes until homed again
}

// A tiny plan: for the bottle of E5 (at 5680 steps) from 0.1 s, rung at 0.5 s, and a key lit.
static const char* kPlan[] = {
    R"({"type":"ready_at","seq":0,"ch":0,"t_us":100000,"pitch":76})",
    R"({"type":"ring_at","seq":1,"ch":0,"t_us":500000,"pitch":76,"vel":90})",
    R"({"type":"led_frame_at","seq":2,"ch":1,"t_us":500000,"first":10,"count":2,"rgb":[255,255,255]})",
};

static void upload(Rig& r, int slot, int seq = 7) {
  char header[96];
  std::snprintf(header, sizeof header, R"({"type":"plan","seq":%d,"slot":%d,"lines":3})", seq,
                slot);
  r.msg(header);
  r.msg(kPlan[0]);
  r.msg(R"({"type":"heartbeat","seq":0})");  // the Hub's heartbeats go on during uploads
  r.msg(kPlan[1]);
  size_t replies = r.out.sent.size();
  r.msg(kPlan[2]);
  CHECK(r.out.sent.size() == replies + 1);  // one ack, only after the last line
}

static void test_upload_then_play_from_memory() {
  Rig r;
  r.hal.set_position(4000);  // power-on: not homed, away from home
  upload(r, 2);
  CHECK(r.out.has(R"({"type":"ack","seq":7,"status":"ok"})"));
  CHECK(r.store.has(2) && !r.store.has(0));
  CHECK(r.strikes() == 0);  // stored, not played

  r.msg(R"({"type":"play","seq":8,"slot":2})");
  CHECK(r.out.has(R"({"type":"ack","seq":8,"status":"ok"})") && r.player.playing());
  while (!r.instruments.homed() && r.hal.now_us < 3000000) r.run_until(r.hal.now_us);
  int64_t homed_at = r.hal.now_us;
  r.run_until(5000000);
  CHECK(r.instruments.homed() && !r.player.playing());  // homed by itself, played, finished
  CHECK(r.strikes() == 1);
  const SimEvent* s = r.first_strike();
  CHECK(s && s->a == 5680);  // on the note's bottle
  // The plan's t_us 0 is the lead after homing; the bottle sounds at t_us 0.5 s.
  int64_t due = homed_at + kPlayLeadUs + 500000 - 12000;
  CHECK(s && s->t_us >= due && s->t_us <= due + 200);
  CHECK(!r.out.has("fault"));
}

static void test_a_plan_keeps_its_title() {
  Rig r;
  r.msg(R"({"type":"plan","seq":3,"slot":1,"lines":1,"title":"Rain \"on\" the Bottles \u00e9"})");
  r.msg(kPlan[0]);
  CHECK(r.out.has(R"({"type":"ack","seq":3,"status":"ok"})"));
  CHECK(r.store.title(1) == "Rain \"on\" the Bottles \xc3\xa9");
  r.msg("{\"type\":\"plan\",\"seq\":7,\"slot\":2,\"lines\":1,\"title\":\"Rain \xf0\x9f\x8e\xb5\"}");
  r.msg(kPlan[0]);  // UTF-8 as it is, beyond U+FFFF too (the Hub sends it so)
  CHECK(r.out.has(R"({"type":"ack","seq":7,"status":"ok"})"));
  CHECK(r.store.title(2) == "Rain \xf0\x9f\x8e\xb5");

  const char* bad[] = {
      R"({"type":"plan","seq":4,"slot":1,"lines":1,"title":"two\nlines"})",
      R"({"type":"plan","seq":4,"slot":1,"lines":1,"title":"x)"
      R"(xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"})",  // 65 bytes
      R"({"type":"plan","seq":4,"slot":1,"lines":1,"title":5})",
  };
  for (const char* header : bad) {
    r.out.sent.clear();
    r.msg(header);
    CHECK(r.out.has(R"({"type":"ack","seq":4,"status":"error: bad plan title"})"));
  }
  CHECK(r.store.title(1) == "Rain \"on\" the Bottles \xc3\xa9");  // the stored plan stays
}

static void test_a_key_is_never_read_from_inside_a_value() {
  // A title that reads like a key, before that key: the key's own value is read.
  Rig r;
  r.msg(R"({"type":"plan","seq":5,"title":"slot \"lines\": 9","slot":2,"lines":1})");
  r.msg(kPlan[0]);
  CHECK(r.out.has(R"({"type":"ack","seq":5,"status":"ok"})") && r.store.has(2));
  CHECK(r.store.title(2) == "slot \"lines\": 9");
  Command c;
  CHECK(parse(R"({"title":"type","type":"stop","seq":3})", c) && c.type == Type::Stop);
  CHECK(!parse(R"({"note":"\"type\":\"stop\""})", c));  // only inside a value: not a stop
}

static void test_a_bad_plan_is_refused_whole() {
  Rig r;
  r.msg(R"({"type":"plan","seq":3,"slot":0,"lines":2})");
  r.msg(kPlan[0]);
  r.msg(R"({"type":"ring_at","seq":1,"ch":0,"t_us":-5,"pitch":72,"vel":90})");  // before the start
  CHECK(r.out.has(R"({"type":"ack","seq":3,"status":"error: bad plan line"})"));
  CHECK(!r.store.has(0));
  r.msg(R"({"type":"play","seq":4,"slot":0})");
  CHECK(r.out.has(R"({"type":"ack","seq":4,"status":"error: no plan in that slot"})"));
  r.msg(R"({"type":"plan","seq":5,"slot":9,"lines":2})");
  CHECK(r.out.has(R"({"type":"ack","seq":5,"status":"error: bad plan slot"})"));
  r.msg(R"({"type":"plan","seq":6,"slot":1,"lines":0})");
  CHECK(r.out.has(R"({"type":"ack","seq":6,"status":"error: bad plan length"})"));
}

static void test_a_stalled_upload_is_dropped() {
  Rig r;
  r.msg(R"({"type":"plan","seq":3,"slot":0,"lines":3})");
  r.msg(kPlan[0]);
  r.run_until(kUploadTimeoutUs + 1000);
  CHECK(r.out.has(R"({"type":"ack","seq":3,"status":"error: upload stalled"})"));
  CHECK(!r.store.has(0));
  // Timed commands are live commands again, not plan lines.
  r.msg(R"({"type":"ring_at","seq":4,"ch":0,"t_us":99999999,"pitch":72,"vel":90})");
  CHECK(r.out.has(R"({"type":"ack","seq":4,"status":"ok"})") && r.instruments.queued() == 2);
}

static void test_the_button_plays_the_next_plan_and_stops() {
  Rig r;
  upload(r, 1, 7);
  upload(r, 4, 8);
  r.player.button(r.hal.now_us);
  CHECK(r.player.playing() && r.player.slot() == 1);
  r.run_until(r.hal.now_us + 200000);
  r.player.button(r.hal.now_us);  // a press while playing stops
  CHECK(!r.player.playing() && r.instruments.queued() == 0);
  bool cleared = false;
  for (auto& e : r.hal.events) cleared = cleared || e.kind[0] == 'c';
  CHECK(cleared);  // no key left lit
  r.player.button(r.hal.now_us);
  CHECK(r.player.playing() && r.player.slot() == 4);  // the next stored plan
  r.run_until(r.hal.now_us + 5000000);
  r.player.button(r.hal.now_us);
  CHECK(r.player.slot() == 1);  // and round again
}

static void test_stop_clears_what_the_hub_queued() {
  Rig r;
  r.hal.set_position(0);
  r.msg(R"({"type":"home","seq":1})");
  r.run_until(500000);
  CHECK(r.instruments.homed());
  // A live performance: a move now and strikes later, from the Hub.
  move_at(r.instruments, 600000, 6400);
  strike_at(r.instruments, 2000000);
  r.msg(R"({"type":"heartbeat","seq":0})");
  r.run_until(700000);
  CHECK(r.instruments.queued() == 1);
  r.msg(R"({"type":"stop","seq":4})");  // the page stopped the practice
  CHECK(r.out.has(R"({"type":"ack","seq":4,"status":"ok"})") && r.instruments.queued() == 0);
  r.run_until(3000000);
  CHECK(r.strikes() == 0);  // nothing more plays
}

// A carriage of 10 mm/s and the rest as the rig's: it takes 7 s to E5, 71 mm from home.
static CarriageInstrument a_slow_carriage() {
  CarriageInstrument slow = kCarriageInstruments[0];
  slow.v_max_mm_s = 10;
  return slow;
}

static void test_a_slow_carriage_plays_from_memory_in_time() {
  const CarriageInstrument slow = a_slow_carriage();
  const Channel channels[] = {{ChannelKind::CarriageStriker, 0, &slow}};
  SimHal hal;
  Capture out;
  Instruments instruments(hal, out, {channels, 1});
  MemorySetlist store;
  Player player(instruments, store, out, Identity{"duet-rig-1", "native", "bottles-v1", 0, {channels, 1}});
  auto run_until = [&](int64_t t_us) {
    for (; hal.now_us <= t_us; hal.now_us += 50) player.poll(hal.now_us);
  };
  for (const char* json : {R"({"type":"plan","seq":1,"slot":0,"lines":1})",
                           R"({"type":"ring_at","seq":0,"ch":0,"t_us":8000000,"pitch":76,"vel":90})",
                           R"({"type":"play","seq":2,"slot":0})"})
    player.on_message(json, hal.now_us);
  run_until(4000000);  // seconds with no Hub message, the carriage moving all along
  CHECK(hal.is_moving() && player.playing() && !out.has("WATCHDOG"));
  run_until(10000000);
  CHECK(!player.playing() && instruments.homed() && !out.has("fault"));
  const int64_t due = kPlayLeadUs + 8000000 - 12000;  // homed at once; it left in time
  CHECK(hal.events.size() == 1 && hal.events[0].a == 5680);
  CHECK(hal.events[0].t_us >= due && hal.events[0].t_us <= due + 200);
}

// A song made for a faster carriage: the bottles come late, and the rig says so, once.
static void test_a_song_too_fast_for_the_carriage_is_told_once() {
  const CarriageInstrument slow = a_slow_carriage();
  const Channel channels[] = {{ChannelKind::CarriageStriker, 0, &slow}};
  SimHal hal;
  Capture out;
  Instruments instruments(hal, out, {channels, 1});
  MemorySetlist store;
  Player player(instruments, store, out, Identity{"duet-rig-1", "native", "bottles-v1", 0, {channels, 1}});
  for (const char* json : {R"({"type":"plan","seq":1,"slot":0,"lines":3})",
                           R"({"type":"ring_at","seq":0,"ch":0,"t_us":8000000,"pitch":76,"vel":90})",
                           R"({"type":"ring_at","seq":1,"ch":0,"t_us":8100000,"pitch":72,"vel":90})",
                           R"({"type":"ring_at","seq":2,"ch":0,"t_us":8200000,"pitch":76,"vel":90})",
                           R"({"type":"play","seq":2,"slot":0})"})
    player.on_message(json, hal.now_us);
  for (; hal.now_us <= 30000000; hal.now_us += 50) player.poll(hal.now_us);
  CHECK(!player.playing() && hal.events.size() == 3);  // all struck
  CHECK(out.has("PLAYS_LATE") && instruments.stats().faults == 1 && instruments.stats().late == 2);
}

// More lights within the slow carriage's lookahead than the queue holds: the song waits for
// room, and every light and the bottle after them still come.
static void test_a_dense_song_plays_from_memory_to_its_end() {
  const CarriageInstrument slow = a_slow_carriage();
  const Channel channels[] = {{ChannelKind::CarriageStriker, 0, &slow}, kRig.items[1]};
  SimHal hal;
  Capture out;
  Instruments instruments(hal, out, {channels, 2});
  MemorySetlist store;
  Player player(instruments, store, out, Identity{"duet-rig-1", "native", "bottles-v1", 0, {channels, 2}});
  const int lights = static_cast<int>(2 * kQueueSize);
  const int64_t every_us = 5000;
  char line[200];
  std::snprintf(line, sizeof line, R"({"type":"plan","seq":1,"slot":0,"lines":%d})", lights + 1);
  player.on_message(line, 0);
  for (int i = 0; i < lights; ++i) {
    std::snprintf(line, sizeof line,
                  R"({"type":"led_frame_at","seq":%d,"ch":1,"t_us":%lld,"first":%d,"count":1,"rgb":[9,9,9]})", i,
                  static_cast<long long>(i * every_us), i % 50);
    player.on_message(line, 0);
  }
  player.on_message(R"({"type":"ring_at","seq":999,"ch":0,"t_us":9000000,"pitch":76,"vel":90})", 0);
  player.on_message(R"({"type":"play","seq":2,"slot":0})", 0);
  size_t most = 0;
  for (; hal.now_us <= 11000000; hal.now_us += 50) {
    player.poll(hal.now_us);
    most = std::max(most, instruments.queued());
  }
  CHECK(most == kQueueSize);  // it was full
  CHECK(!player.playing() && !out.has("fault"));
  int lit = 0, struck = 0;
  for (auto& e : hal.events) (e.kind[0] == 's' ? struck : lit) += 1;
  CHECK(lit == lights && struck == 1);
}

static void test_playing_from_memory_keeps_the_rig_safe() {
  Rig r;
  upload(r, 0);
  r.msg(R"({"type":"play","seq":8,"slot":0})");
  r.msg(R"({"type":"ring_at","seq":9,"ch":0,"t_us":1,"pitch":72,"vel":90})");  // the Hub interrupts
  CHECK(r.out.has(R"({"type":"ack","seq":9,"status":"error: playing from memory"})"));
  r.msg(R"({"type":"play","seq":10,"slot":0})");
  CHECK(r.out.has(R"({"type":"ack","seq":10,"status":"error: already playing"})"));
  r.msg(R"({"type":"estop","seq":11})");
  CHECK(!r.player.playing() && r.instruments.estopped());
  r.msg(R"({"type":"play","seq":12,"slot":0})");
  CHECK(r.out.has(R"({"type":"ack","seq":12,"status":"error: emergency stop"})"));
}

static void test_commands_must_name_a_channel_of_their_kind() {
  SimHal hal;
  Capture out;
  Instruments instruments(hal, out, kRig);
  instruments.on_message(R"({"type":"ring_at","seq":1,"t_us":5,"pitch":72,"vel":90})", 0);  // no ch
  CHECK(out.has(R"({"type":"ack","seq":1,"status":"error: cannot parse"})"));
  instruments.on_message(R"({"type":"ring_at","seq":2,"ch":1,"t_us":5,"pitch":72,"vel":90})", 0);
  CHECK(out.has(R"({"type":"ack","seq":2,"status":"error: no such channel"})"));  // a strip
  instruments.on_message(R"({"type":"led_frame_at","seq":3,"ch":7,"t_us":5,"first":0,"count":1,"rgb":[1,2,3]})", 0);
  CHECK(out.has(R"({"type":"ack","seq":3,"status":"error: no such channel"})"));
  instruments.on_message(R"({"type":"led_frame_at","seq":4,"ch":1,"t_us":5,"first":0,"count":1,"rgb":[1,2,3]})", 0);
  CHECK(out.has(R"({"type":"ack","seq":4,"status":"ok"})") && instruments.queued() == 1);
}

// Every kind of message the instruments answer, in turn: on the rig's board, and on a
// board with no carriage and no microphone (a strip on channel 0); what each sent back,
// pinned. An emergency stop part way: after it only hearing is still answered.
static const char* const kEveryCommand[] = {
    R"({"type":"heartbeat","seq":0})",
    R"({"type":"time_ping","seq":1,"t1":5})",
    R"({"type":"home","seq":2})",
    R"({"type":"ready_at","seq":3,"ch":0,"t_us":900000,"pitch":76})",
    R"({"type":"ring_at","seq":4,"ch":0,"t_us":2000000,"pitch":76,"vel":90})",
    R"({"type":"led_frame_at","seq":5,"ch":1,"t_us":5,"first":0,"count":1,"rgb":[1,2,3]})",
    R"({"type":"led_frame_at","seq":6,"ch":0,"t_us":5,"first":0,"count":1,"rgb":[1,2,3]})",
    R"({"type":"note_at","seq":7,"ch":2,"t_us":5,"midi":0,"pitch":60,"vel":90})",
    R"({"type":"plan","seq":8,"slot":1,"lines":2,"title":"x"})",
    R"({"type":"play","seq":9,"slot":1})",
    R"({"type":"stop","seq":10})",
    R"({"type":"listen","seq":11,"ch":3,"on":true,"sound":false})",
    R"({"type":"expect","seq":12,"ch":3,"t_us":5,"pitches":[60]})",
    R"({"type":"bottle","seq":13,"ch":3,"t_us":5,"pitch":72})",
    R"({"type":"listen","seq":14,"ch":0,"on":true,"sound":false})",
    R"({"type":"estop","seq":15})",
    R"({"type":"ring_at","seq":16,"ch":0,"t_us":3000000,"pitch":76,"vel":90})",
    R"({"type":"home","seq":17})",
    R"({"type":"plan","seq":18,"slot":1,"lines":2,"title":"x"})",
    R"({"type":"listen","seq":19,"ch":3,"on":false,"sound":false})",
    R"({"type":"time_ping","seq":20,"t1":6})",
    R"({"type":"heartbeat","seq":0})",
};

static std::string answered(const Channels& channels) {
  SimHal hal;
  Capture out;
  Instruments instruments(hal, out, channels);
  int64_t now = 1000;
  for (const char* json : kEveryCommand) instruments.on_message(json, now += 1000);
  std::string text;
  for (const std::string& line : out.sent) text += line + "\n";
  return text;
}

static const char* const kRigAnswers = R"({"type":"time_pong","seq":1,"t1":5,"t2":3000,"t3":3000}
{"type":"ack","seq":2,"status":"ok"}
{"type":"telemetry","seq":0,"homed":true,"position":0,"queued":0}
{"type":"ack","seq":3,"status":"ok"}
{"type":"ack","seq":4,"status":"ok"}
{"type":"ack","seq":5,"status":"ok"}
{"type":"ack","seq":6,"status":"error: no such channel"}
{"type":"ack","seq":7,"status":"ok"}
{"type":"ack","seq":8,"status":"error: not supported"}
{"type":"ack","seq":9,"status":"error: not supported"}
{"type":"ack","seq":10,"status":"error: not supported"}
{"type":"ack","seq":11,"status":"error: no microphone wired"}
{"type":"ack","seq":12,"status":"error: not listening"}
{"type":"ack","seq":13,"status":"ok"}
{"type":"ack","seq":14,"status":"error: no such channel"}
{"type":"ack","seq":15,"status":"ok"}
{"type":"ack","seq":16,"status":"error: emergency stop"}
{"type":"ack","seq":17,"status":"error: emergency stop"}
{"type":"ack","seq":18,"status":"error: emergency stop"}
{"type":"ack","seq":19,"status":"error: no microphone wired"}
{"type":"time_pong","seq":20,"t1":6,"t2":22000,"t3":22000}
)";
static const char* const kStripAnswers = R"({"type":"time_pong","seq":1,"t1":5,"t2":3000,"t3":3000}
{"type":"ack","seq":2,"status":"error: no such channel"}
{"type":"ack","seq":3,"status":"error: no such channel"}
{"type":"ack","seq":4,"status":"error: no such channel"}
{"type":"ack","seq":5,"status":"error: no such channel"}
{"type":"ack","seq":6,"status":"ok"}
{"type":"ack","seq":7,"status":"error: no such channel"}
{"type":"ack","seq":8,"status":"error: not supported"}
{"type":"ack","seq":9,"status":"error: not supported"}
{"type":"ack","seq":10,"status":"error: not supported"}
{"type":"ack","seq":11,"status":"error: no such channel"}
{"type":"ack","seq":12,"status":"error: no such channel"}
{"type":"ack","seq":13,"status":"error: no such channel"}
{"type":"ack","seq":14,"status":"error: no such channel"}
{"type":"ack","seq":15,"status":"ok"}
{"type":"ack","seq":16,"status":"error: emergency stop"}
{"type":"ack","seq":17,"status":"error: emergency stop"}
{"type":"ack","seq":18,"status":"error: emergency stop"}
{"type":"ack","seq":19,"status":"error: no such channel"}
{"type":"time_pong","seq":20,"t1":6,"t2":22000,"t3":22000}
)";

static void test_every_command_answers_as_pinned() {
  const std::string rig = answered(kRig);
  if (rig != kRigAnswers) std::printf("rig answers:\n%s", rig.c_str());
  CHECK(rig == kRigAnswers);
  static constexpr Channel kStrip[] = {{ChannelKind::LedStrip, 0}};
  const std::string strip = answered(Channels{kStrip, 1});
  if (strip != kStripAnswers) std::printf("strip answers:\n%s", strip.c_str());
  CHECK(strip == kStripAnswers);
}

static int midi_count(const SimHal& hal, int status_and_data1) {
  int n = 0;
  for (auto& e : hal.events) n += e.kind[0] == 'm' && e.a == status_and_data1;
  return n;
}

static void test_midi_notes_play_and_are_silenced_when_the_hub_goes_quiet() {
  SimHal hal;
  Capture out;
  Instruments instruments(hal, out, kRig);
  instruments.on_message(R"({"type":"note_at","seq":1,"ch":2,"t_us":1000,"midi":0,"pitch":60,"vel":90})", 0);
  CHECK(out.has(R"({"type":"ack","seq":1,"status":"ok"})"));  // no homing needed
  hal.now_us = 1000;
  instruments.poll(1000);
  CHECK(midi_count(hal, 0x90 << 8 | 60) == 1);  // note on, MIDI channel 1
  // The note is held and the Hub goes silent: the watchdog stops everything.
  for (hal.now_us = 1000; hal.now_us < 1'200'000; hal.now_us += 1000) instruments.poll(hal.now_us);
  CHECK(out.has("WATCHDOG"));
  CHECK(midi_count(hal, 0xB0 << 8 | 123) == 1);   // All Notes Off on MIDI channel 1...
  CHECK(midi_count(hal, 0xBF << 8 | 123) == 1);   // ...and on channel 16
}

static void test_midi_notes_off_and_estop_and_boards_without_midi() {
  SimHal hal;
  Capture out;
  Instruments instruments(hal, out, kRig);
  instruments.on_message(R"({"type":"note_at","seq":1,"ch":2,"t_us":0,"midi":3,"pitch":64,"vel":80})", 0);
  instruments.on_message(R"({"type":"note_at","seq":2,"ch":2,"t_us":5,"midi":3,"pitch":64,"vel":0})", 0);
  instruments.poll(10);
  CHECK(midi_count(hal, 0x93 << 8 | 64) == 1 && midi_count(hal, 0x83 << 8 | 64) == 1);
  // A note released in time: silence for a whole second does not trip the watchdog.
  for (hal.now_us = 10; hal.now_us < 2'000'000; hal.now_us += 1000) instruments.poll(hal.now_us);
  CHECK(!out.has("WATCHDOG"));
  instruments.on_message(R"({"type":"estop","seq":3})", hal.now_us);
  CHECK(midi_count(hal, 0xB3 << 8 | 123) == 1);  // the e-stop silences MIDI too
  instruments.on_message(R"({"type":"note_at","seq":4,"ch":2,"t_us":0,"midi":0,"pitch":99,"vel":200})", 0);
  CHECK(out.has(R"({"type":"ack","seq":4,"status":"error: cannot parse"})"));  // vel > 127

  static constexpr Channel kNoMidi[] = {{ChannelKind::CarriageStriker, 0, &kCarriageInstruments[0]}};
  SimHal hal2;
  Capture out2;
  Instruments plain(hal2, out2, Channels{kNoMidi, 1});
  plain.on_message(R"({"type":"note_at","seq":5,"ch":2,"t_us":0,"midi":0,"pitch":60,"vel":90})", 0);
  CHECK(out2.has(R"({"type":"ack","seq":5,"status":"error: no such channel"})"));
  plain.on_message(R"({"type":"estop","seq":6})", 0);
  CHECK(midi_count(hal2, 0xB0 << 8 | 123) == 0);  // no MIDI port: nothing sent to it
}

// The device API ------------------------------------------------------------------

static void test_the_api_reports_the_device_and_plays_its_setlist() {
  Rig r;
  r.hal.set_position(4000);
  MemorySettingsStore settings;
  Panel panel(r.player, settings);
  Response info = panel.handle("GET", "/api/info", "", Caller{}, r.hal.now_us);
  CHECK(info.status == 200);
  CHECK(info.body.find(R"({"hello":{"type":"hello")") == 0);  // as the Hub hears it
  CHECK(info.body.find(R"("features":["play_button"])") != std::string::npos);
  CHECK(info.body.find(R"("kind":"midi_out")") != std::string::npos);
  CHECK(info.body.find(R"("state":"idle","slot":-1,"estopped":false,"network":"station","link":"",)"
                       R"("dial":{"state":"off","server":"","link":"rig://duet-rig-1"}})") != std::string::npos);

  CHECK(panel.handle("GET", "/api/setlist", "", Caller{}, 0).body == R"({"slots":8,"plans":[]})");
  upload(r, 2);
  upload(r, 5, 9);
  CHECK(panel.handle("GET", "/api/setlist", "", Caller{}, 0).body ==
        R"({"slots":8,"plans":[{"slot":2,"title":""},{"slot":5,"title":""}]})");

  Response none = panel.handle("POST", "/api/setlist/0/play", "", Caller{}, r.hal.now_us);
  CHECK(none.status == 404 && none.body == R"({"error":"no plan in that slot"})");
  CHECK(panel.handle("POST", "/api/setlist/2/play", "", Caller{}, r.hal.now_us).status == 200);
  CHECK(r.player.playing() && r.player.slot() == 2);
  CHECK(panel.handle("POST", "/api/setlist/5/play", "", Caller{}, r.hal.now_us).body ==
        R"({"error":"already playing"})");
  CHECK(panel.handle("GET", "/api/info", "", Caller{}, 0).body.find(R"("state":"homing","slot":2)") !=
        std::string::npos);
  CHECK(panel.handle("POST", "/api/stop", "", Caller{}, r.hal.now_us).status == 200 && !r.player.playing());

  CHECK(panel.handle("POST", "/api/estop", "", Caller{}, r.hal.now_us).status == 200 && r.player.estopped());
  CHECK(panel.handle("POST", "/api/setlist/2/play", "", Caller{}, r.hal.now_us).body ==
        R"({"error":"emergency stop"})");
}

// Every transport sends a request where the core says: a PUT under /api/setlist/ streams.
static void test_requests_are_routed_alike_on_every_transport() {
  CHECK(route("GET", "/api/info") == Route::Api);
  CHECK(route("DELETE", "/api/setlist/3") == Route::Api);
  CHECK(route("PUT", "/api/settings") == Route::Api);
  CHECK(route("PUT", "/api/setlist/3") == Route::Upload);
  CHECK(route("PUT", "/api/setlist/3/midi") == Route::Upload);
  CHECK(route("PUT", "/api/setlist/x") == Route::Upload);  // refused by begin_upload: 404
  CHECK(route("GET", "/") == Route::WebApp && route("PUT", "/app.js") == Route::WebApp);
}

static void test_the_api_refuses_unknown_paths_and_wrong_methods() {
  Rig r;
  MemorySettingsStore settings;
  Panel panel(r.player, settings);
  CHECK(panel.handle("GET", "/api/nothing", "", Caller{}, 0).status == 404);
  CHECK(panel.handle("POST", "/api/setlist/8/play", "", Caller{}, 0).status == 404);  // slots are 0-7
  CHECK(panel.handle("POST", "/api/setlist/x/play", "", Caller{}, 0).status == 404);
  CHECK(panel.handle("POST", "/api/setlist/1/playx", "", Caller{}, 0).status == 404);
  CHECK(panel.handle("POST", "/api/info", "", Caller{}, 0).status == 405);
  CHECK(panel.handle("GET", "/api/stop", "", Caller{}, 0).status == 405);
  CHECK(panel.handle("GET", "/api/setlist/1/play", "", Caller{}, 0).status == 405);
  CHECK(!r.player.estopped());
}

// Every route of the device API, in turn on one rig with a plan in slot 2 and a PIN set:
// each request's status, and its body (whole, or how it starts where it is long),
// pinned. Each request may change what the next one finds: a play, a stop, a delete.
struct Asked {
  const char* method;
  const char* path;
  const char* body;
  const char* pin;
  const char* origin;
  int status;
  const char* answer;  // the body, or how it starts (ending in "..")
};

static const Asked kEveryRoute[] = {
    {"GET", "/api/info", "", "", "", 200, R"({"hello":{"type":"hello"..)"},
    {"POST", "/api/info", "", "", "", 405, R"({"error":"use GET"})"},
    {"GET", "/api/setlist", "", "", "", 200, R"({"slots":8,"plans":[{"slot":2,"title":""}]})"},
    {"DELETE", "/api/setlist", "", "", "", 405, R"({"error":"use GET"})"},
    {"GET", "/api/settings", "", "", "", 200, R"({"wifi_ssid":"","wifi_password_set":false,"pin_set":true,"dial":"","dial_key_set":false,"servers":[]})"},
    {"PUT", "/api/settings", "", "", "", 405, R"({"error":"use GET or POST"})"},
    {"POST", "/api/settings", R"({"wifi_ssid":"home","servers":[]})", "", "", 403, R"({"error":"this rig has a PIN: enter it to make changes"})"},
    {"POST", "/api/settings", R"({"wifi_ssid":"home","servers":[]})", "9", "", 403, R"({"error":"wrong PIN"})"},
    {"POST", "/api/settings", R"({"servers":[]})", "1234", "", 400, R"({"error":"send wifi_ssid, servers and (to change it) wifi_password"})"},
    {"POST", "/api/settings", R"({"wifi_ssid":"home","servers":[]})", "1234", "", 200, R"({"ok":true,"restart":true})"},
    {"GET", "/api/piano", "", "", "", 200, R"({"low":21,"high":108,"strip_key":21,"nudge_mm":0,"leds":176,"leds_per_m":144,"reversed":false,"brightness":80,"white_key_mm":23.5})"},
    {"PUT", "/api/piano", "", "", "", 405, R"({"error":"use GET or POST"})"},
    {"POST", "/api/piano", R"({"brightness":50})", "", "", 403, R"({"error":"this rig has a PIN: enter it to make changes"})"},
    {"POST", "/api/piano", R"({"brightness":500})", "1234", "", 400, R"({"error":"keys and brightness are whole numbers, 0-255"})"},
    {"POST", "/api/piano", R"({"brightness":50})", "1234", "", 200, R"({"ok":true,"restart":true})"},
    {"GET", "/api/piano/calibrate", "", "", "", 405, R"({"error":"use POST"})"},
    {"POST", "/api/piano/calibrate", "", "", "", 200, R"({"ok":true})"},
    {"POST", "/api/piano/lights-off", "", "", "", 200, R"({"ok":true})"},
    {"GET", "/api/piano/keys", "", "", "", 405, R"({"error":"use POST"})"},
    {"POST", "/api/piano/keys", "", "", "", 200, R"({"low":21,"keys":[[0,3],..)"},
    {"GET", "/api/piano/light", "", "", "", 405, R"({"error":"use POST"})"},
    {"POST", "/api/piano/light", "", "", "", 400, R"({"error":"send the piano's fields as one JSON object"})"},
    {"POST", "/api/piano/light", R"({"leds":60})", "", "", 400, R"({"error":"send the key to light: midi"})"},
    {"POST", "/api/piano/light", R"({"midi":20})", "", "", 400, R"({"error":"the key is not on the piano"})"},
    {"POST", "/api/piano/light", R"({"midi":60.5})", "", "", 400, R"({"error":"the key is not on the piano"})"},
    {"POST", "/api/piano/light", R"({"midi":60,"leds":0})", "", "", 400, R"({"error":"a strip has 1-600 LEDs"})"},
    {"POST", "/api/piano/light", R"({"midi":61})", "", "", 200, R"({"first":..)"},
    {"POST", "/api/piano/tune", "", "", "", 404, R"({"error":"no such path"})"},
    {"POST", "/api/bottles/find", "", "", "", 404, R"({"error":"this board has no distance sensor"})"},
    {"GET", "/api/stop", "", "", "", 405, R"({"error":"use POST"})"},
    {"POST", "/api/stop", "", "", "", 200, R"({"ok":true})"},
    {"GET", "/api/setlist/2/play", "", "", "", 405, R"({"error":"use POST"})"},
    {"POST", "/api/setlist/0/play", "", "", "", 404, R"({"error":"no plan in that slot"})"},
    {"POST", "/api/setlist/2/play", "", "", "", 200, R"({"ok":true})"},
    {"POST", "/api/setlist/2/play", "", "", "", 409, R"({"error":"already playing"})"},
    {"POST", "/api/piano/light", R"({"midi":60})", "", "", 409, R"({"error":"already playing"})"},
    {"DELETE", "/api/setlist/2", "", "", "", 403, R"({"error":"this rig has a PIN: enter it to make changes"})"},
    {"DELETE", "/api/setlist/2", "", "1234", "", 409, R"({"error":"playing from memory"})"},
    {"POST", "/api/stop", "", "", "", 200, R"({"ok":true})"},
    {"DELETE", "/api/setlist/2", "", "1234", "", 200, R"({"ok":true})"},
    {"DELETE", "/api/setlist/2", "", "1234", "", 404, R"({"error":"no plan in that slot"})"},
    {"POST", "/api/setlist/2", "", "", "", 405, R"({"error":"use PUT or DELETE"})"},
    {"PUT", "/api/setlist/2", "", "", "", 405, R"({"error":"use PUT or DELETE"})"},
    {"GET", "/api/setlist/9", "", "", "", 404, R"({"error":"no such path"})"},
    {"POST", "/api/setlist/x/play", "", "", "", 404, R"({"error":"no such path"})"},
    {"GET", "/api/nothing", "", "", "", 404, R"({"error":"no such path"})"},
    {"POST", "/api/estop", "", "", "http://elsewhere", 403, R"({"error":"only the rig's own page may use its API"})"},
    {"POST", "/api/estop", "", "", "http://rig.local", 200, R"({"ok":true})"},
    {"GET", "/api/estop", "", "", "", 405, R"({"error":"use POST"})"},
    {"POST", "/api/setlist/0/play", "", "", "", 404, R"({"error":"no plan in that slot"})"},
    {"POST", "/api/settings", "", "1", "", 403, R"({"error":"wrong PIN"})"},
    {"POST", "/api/settings", "", "2", "", 403, R"({"error":"wrong PIN"})"},
    {"POST", "/api/settings", "", "3", "", 403, R"({"error":"wrong PIN"})"},
    {"POST", "/api/settings", "", "4", "", 403, R"({"error":"wrong PIN"})"},
    {"POST", "/api/settings", "", "5", "", 403, R"({"error":"wrong PIN"})"},
    {"POST", "/api/settings", "", "1234", "", 429, R"({"error":"too many wrong PINs: wait 30 s"})"},
};

static bool answers(const Response& got, const Asked& asked) {
  std::string want = asked.answer;
  bool starts = want.size() >= 2 && want.compare(want.size() - 2, 2, "..") == 0;
  if (starts) want.resize(want.size() - 2);
  return got.status == asked.status &&
         (starts ? got.body.rfind(want, 0) == 0 : got.body == want);
}

static void test_every_route_answers_as_pinned() {
  Rig r;
  upload(r, 2);
  MemorySettingsStore settings;
  Settings with_pin;
  with_pin.pin = "1234";
  settings.save(with_pin);
  Panel panel(r.player, settings);
  for (const Asked& a : kEveryRoute) {
    Caller caller{a.pin, a.origin, "rig.local"};
    Response got = panel.handle(a.method, a.path, a.body, caller, r.hal.now_us);
    if (!answers(got, a))
      std::printf("ROUTE {\"%s\", \"%s\", %d, %s}\n", a.method, a.path, got.status, got.body.c_str());
    CHECK(answers(got, a));
  }
}

static std::string plan_file(const char* title) {
  std::string file = std::string(R"({"title":")") + title + "\"}\n";
  for (const char* line : kPlan) file += std::string(line) + "\r\n";  // any line ending
  return file;
}

// A PUT of a whole body, through the streaming upload as the transports do it.
static Response put(Panel& panel, const char* path, const std::string& body,
                    const std::string& pin = "") {
  Response accepted = panel.begin_upload(path, "", Caller{pin, "", ""}, 0);
  if (accepted.status != 200) return accepted;
  panel.upload_data(body.data(), body.size());
  return panel.end_upload();
}

// A plan made for another board is refused saying why, on the line it names: the rig's
// plan on the piano's own board (its strip on channel 0, of 60 LEDs; no carriage).
static void test_a_plan_for_another_board_is_refused_saying_why() {
  static constexpr Channel kPianoBoard[] = {{ChannelKind::LedStrip, 0}, {ChannelKind::MidiOut, 0}};
  const Channels piano_board{kPianoBoard, 2};
  SimHal hal;
  Capture out;
  Config config;
  config.piano.leds = 60;
  Instruments instruments(hal, out, piano_board, config);
  MemorySetlist store;
  Player player(instruments, store, out, Identity{"piano", "native", "", kPlayButton, piano_board});
  MemorySettingsStore settings;
  Panel panel(player, settings);
  auto stored = [&](const char* line) {
    return put(panel, "/api/setlist/0", std::string(R"({"title":"Lullaby"})") + "\n" + line + "\n");
  };
  CHECK(stored(R"({"type":"led_frame_at","seq":0,"ch":1,"t_us":0,"first":0,"count":176,"rgb":[0,0,255]})")
            .body == R"({"error":"bad plan line 2: no LED strip on channel 1"})");
  CHECK(stored(R"({"type":"led_frame_at","seq":0,"ch":0,"t_us":0,"first":0,"count":176,"rgb":[0,0,255]})")
            .body == R"({"error":"bad plan line 2: LEDs 0-175, this strip has 60"})");
  CHECK(stored(kPlan[0]).body == R"({"error":"bad plan line 2: no carriage on channel 0"})");
  CHECK(stored(R"({"type":"led_frame_at","seq":0,"ch":0,"t_us":0,"first":0,"count":60,"rgb":[0,0,255]})")
            .status == 200);
  CHECK(store.title(0) == "Lullaby");
}

static void test_the_api_stores_a_plan_file() {
  Rig r;
  MemorySettingsStore settings;
  Panel panel(r.player, settings);
  Response stored = put(panel, "/api/setlist/6", plan_file("Rain"));
  CHECK(stored.status == 200);
  CHECK(r.store.has(6) && r.store.title(6) == "Rain");
  CHECK(panel.handle("GET", "/api/setlist", "", Caller{}, 0).body ==
        R"({"slots":8,"plans":[{"slot":6,"title":"Rain"}]})");

  // In pieces, as the ESP32's web server hands them over: the same plan.
  std::string file = plan_file("In pieces");
  CHECK(panel.begin_upload("/api/setlist/2", "", Caller{}, 0).status == 200);
  for (size_t at = 0; at < file.size(); at += 7)
    panel.upload_data(file.c_str() + at, std::min<size_t>(7, file.size() - at));
  CHECK(panel.end_upload().status == 200 && r.store.title(2) == "In pieces");

  // It plays like a plan from the Hub.
  CHECK(panel.handle("POST", "/api/setlist/2/play", "", Caller{}, r.hal.now_us).status == 200);
  r.run_until(5000000);
  CHECK(r.strikes() == 1 && !r.out.has("fault"));

  CHECK(panel.handle("DELETE", "/api/setlist/6", "", Caller{}, 0).status == 200 && !r.store.has(6));
  CHECK(panel.handle("DELETE", "/api/setlist/6", "", Caller{}, 0).status == 404);
}

static void test_the_api_refuses_a_bad_plan_file_whole() {
  Rig r;
  MemorySettingsStore settings;
  Panel panel(r.player, settings);
  CHECK(put(panel, "/api/setlist/1", plan_file("Old")).status == 200);
  std::string bad_line = plan_file("New") +
                         R"({"type":"ring_at","seq":1,"ch":0,"t_us":-5,"pitch":72,"vel":90})";
  Response refused = put(panel, "/api/setlist/1", bad_line);
  CHECK(refused.status == 400 &&
        refused.body == R"({"error":"bad plan line 5: time before the start"})");
  // The player numbers the plan's commands; the file's title is its line 1.
  CHECK(r.player.first_bad_line().line == 4 &&
        r.player.first_bad_line().why == "time before the start");
  CHECK(r.store.title(1) == "Old");  // the stored plan stays

  std::string no_title = std::string(kPlan[0]) + "\n";
  CHECK(put(panel, "/api/setlist/1", no_title).body ==
        R"({"error":"a plan file starts with its title: {\"title\":\"..\"}"})");
  CHECK(put(panel, "/api/setlist/1", "").body == R"({"error":"the plan file is empty"})");
  CHECK(put(panel, "/api/setlist/1", R"({"title":"only a title"})").status == 400);
  std::string too_long = plan_file("Long") + std::string(300, 'x') + "\n";
  CHECK(put(panel, "/api/setlist/1", too_long).body ==
        R"({"error":"bad plan line 5: line too long"})");
  CHECK(put(panel, "/api/setlist/9", plan_file("x")).status == 404);
  CHECK(panel.handle("POST", "/api/setlist/1", "", Caller{}, 0).status == 405);
  CHECK(r.store.title(1) == "Old" && !r.player.writing_plan());

  // Not while a plan plays, nor while the Hub is storing one.
  CHECK(panel.handle("POST", "/api/setlist/1/play", "", Caller{}, 0).status == 200);
  CHECK(put(panel, "/api/setlist/2", plan_file("x")).body ==
        R"({"error":"the rig is busy playing"})");
  CHECK(panel.handle("DELETE", "/api/setlist/1", "", Caller{}, 0).status == 409);
  r.player.stop();
  r.msg(R"({"type":"plan","seq":3,"slot":0,"lines":3})");  // the Hub starts an upload
  CHECK(put(panel, "/api/setlist/2", plan_file("x")).body ==
        R"({"error":"another plan is being stored"})");
  CHECK(panel.begin_upload("/api/setlist/2", "", Caller{}, 0).status == 409);
}

static void test_json_objects_of_strings_and_lists() {
  JsonObject o;
  CHECK(read_object(R"( {"a":"x\"y\\zé\n", "list":["1", "2"], "empty":[]} )", o));
  CHECK(o.strings["a"] == "x\"y\\z\xc3\xa9\n");
  CHECK((o.lists["list"] == std::vector<std::string>{"1", "2"}) && o.lists["empty"].empty());
  CHECK(read_object("{}", o) && o.strings.empty());
  CHECK(read_object(R"({"n":-1.5e1, "k":60, "on":true, "off":false})", o) &&
        o.numbers["n"] == -15 && o.numbers["k"] == 60 && o.flags["on"] && !o.flags["off"]);
  CHECK(!read_object(R"({"a":inf})", o) && !read_object(R"({"a":nul})", o));
  CHECK(!read_object(R"({"a":"x"} trailing)", o));  // exactly one object
  CHECK(!read_object(R"({"a":"x)", o));
  CHECK(!read_object(R"({"a":"\ud83c"})", o));     // surrogate pairs: refused, not mangled
  CHECK(read_object(R"({"a":"\u00e9"})", o) && o.strings["a"] == "\xc3\xa9");
  CHECK(!read_object(R"({"a":"\u+123"})", o));     // four hex digits, no sign
  CHECK(!read_object("{\"a\":\"\\u", o));        // the text ends inside \u: found by libFuzzer
  CHECK(!read_object("{\"a\":\"\\u12", o));
  CHECK(!read_object("", o));
  CHECK(json_string("say \"hi\"\\\n") == R"("say \"hi\"\\\u000a")");
}

// The piano's setup on the board's page: read, tried (calibration lights, unsaved), saved
// with the PIN, and refused when it cannot be.
static void test_the_piano_is_set_up_and_calibrated_through_the_api() {
  Rig r;
  MemorySettingsStore settings;
  Settings pinned;
  pinned.pin = "1234";
  settings.save(pinned);
  Panel panel(r.player, settings);
  CHECK(panel.handle("GET", "/api/piano", "", Caller{}, 0).body ==
        R"({"low":21,"high":108,"strip_key":21,"nudge_mm":0,"leds":176,"leds_per_m":144,)"
        R"("reversed":false,"brightness":80,"white_key_mm":23.5})");
  const char* bench = R"({"strip_key":36,"leds":60,"leds_per_m":60,"brightness":50})";
  CHECK(panel.handle("POST", "/api/piano/calibrate", bench, Caller{}, 0).status == 200);
  int lit = 0;
  for (auto& e : r.hal.events) lit += std::string(e.kind) == "led";
  CHECK(lit == 7);  // C2 .. C8, tried without saving
  CHECK(settings.load().piano.leds == 176);
  CHECK(panel.handle("POST", "/api/piano/lights-off", "", Caller{}, 0).status == 200);
  CHECK(std::string(r.hal.events.back().kind) == "clear");
  CHECK(panel.handle("POST", "/api/piano", bench, Caller{}, 0).status == 403);  // its PIN
  Response saved = panel.handle("POST", "/api/piano", bench, Caller{"1234", "", ""}, 0);
  CHECK(saved.status == 200 && saved.restart);
  CHECK(settings.load().piano.strip_key == 36 && settings.load().piano.brightness == 50);
  CHECK(settings.load().pin == "1234");  // the rest kept
  for (const char* bad : {R"({"leds":0})", R"({"low":300})", R"({"low":22})", R"({"nudge_mm":1500})",
                          R"({"leds_per_m":"60"})", R"({"white_key_mm":14.9})",
                          R"({"white_key_mm":30.1})", "[1]"})
    CHECK(panel.handle("POST", "/api/piano", bad, Caller{"1234", "", ""}, 0).status == 400);
  CHECK(settings.load().piano.leds == 60);
  CHECK(panel.handle("PUT", "/api/piano", "", Caller{}, 0).status == 405);
  CHECK(panel.handle("GET", "/api/piano/tune", "", Caller{}, 0).status == 404);
  // Each key's LEDs, as the page draws them: A0 to B1 dark, C2 the first LED, C8 the last.
  std::string keys = panel.handle("POST", "/api/piano/keys", "", Caller{}, 0).body;
  CHECK(keys.rfind(R"({"low":21,"keys":[[0,0],)", 0) == 0);
  size_t c2 = keys.find("[0,1]");  // the 16th key from A0
  CHECK(c2 != std::string::npos && std::count(keys.begin(), keys.begin() + c2, '[') == 16);
  CHECK(keys.size() > 7 && keys.compare(keys.size() - 9, 9, ",[59,1]]}") == 0);
  CHECK(panel.handle("POST", "/api/piano/keys", R"({"leds":0})", Caller{}, 0).status == 400);
  CHECK(panel.handle("GET", "/api/piano/keys", "", Caller{}, 0).status == 405);
}

static void test_settings_are_saved_and_the_password_never_leaves() {
  Rig r;
  MemorySettingsStore store;
  Panel panel(r.player, store);
  panel.set_network(Network::Setup);
  CHECK(panel.handle("GET", "/api/info", "", Caller{}, 0).body.find(R"("network":"setup")") !=
        std::string::npos);
  CHECK(panel.handle("GET", "/api/settings", "", Caller{}, 0).body ==
        R"({"wifi_ssid":"","wifi_password_set":false,"pin_set":false,"dial":"","dial_key_set":false,"servers":[]})");

  Response joined = panel.handle(
      "POST", "/api/settings",
      R"({"wifi_ssid":"Home \"5\"","wifi_password":"correct horse","servers":["https://duet.example"]})", Caller{},
      0);
  CHECK(joined.status == 200 && joined.restart);  // a new network: restart to join it
  CHECK(store.load().wifi_password == "correct horse");
  CHECK(panel.handle("GET", "/api/settings", "", Caller{}, 0).body ==
        R"({"wifi_ssid":"Home \"5\"","wifi_password_set":true,"pin_set":false,"dial":"","dial_key_set":false,"servers":["https://duet.example"]})");

  // Only the servers change: the password is kept, and there is no restart.
  Response servers = panel.handle(
      "POST", "/api/settings", R"({"wifi_ssid":"Home \"5\"","servers":["http://10.0.0.2:8000"]})", Caller{}, 0);
  CHECK(servers.status == 200 && !servers.restart);
  CHECK(store.load().wifi_password == "correct horse");
  CHECK(store.load().servers == std::vector<std::string>{"http://10.0.0.2:8000"});
}

// The server the rig dials (docs/device-api.md, "Dialing a server"): set with its key, which
// never comes back in the settings; the rig restarts to dial it; its page sees the rig's
// link and key in /api/info, unless a PIN is set and the caller does not give it.
static void test_the_rig_dials_a_server_with_its_key() {
  Rig r;
  MemorySettingsStore store;
  Panel panel(r.player, store);
  const char* no_key = R"({"wifi_ssid":"home","servers":[],"dial":"https://duet.example"})";
  CHECK(panel.handle("POST", "/api/settings", no_key, Caller{}, 0).body ==
        R"({"error":"dialing a server needs its key: 8-64 characters, no spaces"})");
  const char* bad_key = R"({"wifi_ssid":"home","servers":[],"dial":"https://duet.example","dial_key":"a b\r\nX: y"})";
  CHECK(panel.handle("POST", "/api/settings", bad_key, Caller{}, 0).status == 400);
  const char* dial = R"({"wifi_ssid":"home","servers":[],"dial":"https://duet.example","dial_key":"a-long-secret"})";
  Response set = panel.handle("POST", "/api/settings", dial, Caller{}, 0);
  CHECK(set.status == 200 && set.restart);  // a new server to dial: restart to dial it
  std::string settings = panel.handle("GET", "/api/settings", "", Caller{}, 0).body;
  CHECK(settings.find(R"("dial":"https://duet.example","dial_key_set":true)") != std::string::npos);
  CHECK(settings.find("a-long-secret") == std::string::npos);

  panel.set_dial(Dial::Connected);
  CHECK(panel.handle("GET", "/api/info", "", Caller{}, 0).body.find(
            R"("dial":{"state":"connected","server":"https://duet.example","link":"rig://duet-rig-1","key":"a-long-secret"})") !=
        std::string::npos);
  // Only the servers change: the server to dial and its key are kept, with no restart.
  Response servers = panel.handle("POST", "/api/settings", R"({"wifi_ssid":"home","servers":["http://a"]})",
                                  Caller{}, 0);
  CHECK(servers.status == 200 && !servers.restart && store.load().dial_key == "a-long-secret");

  CHECK(panel.handle("POST", "/api/settings", R"({"wifi_ssid":"home","servers":[],"pin":"2468"})",
                     Caller{}, 0).status == 200);
  CHECK(panel.handle("GET", "/api/info", "", Caller{}, 0).body.find("a-long-secret") == std::string::npos);
  CHECK(panel.handle("GET", "/api/info", "", Caller{"2468", "", ""}, 0).body.find("a-long-secret") !=
        std::string::npos);

  Response off = panel.handle("POST", "/api/settings", R"({"wifi_ssid":"home","servers":[],"dial":""})",
                              Caller{"2468", "", ""}, 0);
  CHECK(off.status == 200 && off.restart && store.load().dial.empty());
}

// Where the rig dials a server: its WebSocket /v1/rigs/link, over TLS for https://.
static void test_where_the_rig_dials() {
  DialTarget fly = dial_target("https://duet-p8mykg.fly.dev/");
  CHECK(fly.tls && fly.host == "duet-p8mykg.fly.dev" && fly.port == 443 && fly.path == "/v1/rigs/link");
  DialTarget home = dial_target("http://192.168.1.20:8000/duet");
  CHECK(!home.tls && home.host == "192.168.1.20" && home.port == 8000 && home.path == "/duet/v1/rigs/link");
}

// A PIN guards changes (settings, storing and deleting plans), never play, stop or the
// e-stop; five wrong ones lock changes for 30 s; it never leaves the rig.
static void test_a_pin_guards_changes() {
  Rig r;
  MemorySettingsStore store;
  Panel panel(r.player, store);
  const char* home = R"({"wifi_ssid":"home","servers":[],"pin":"2468"})";
  CHECK(panel.handle("POST", "/api/settings", home, Caller{}, 0).status == 200);  // none yet
  CHECK(panel.handle("GET", "/api/settings", "", Caller{}, 0).body.find(R"("pin_set":true)") !=
        std::string::npos);
  CHECK(panel.handle("GET", "/api/settings", "", Caller{}, 0).body.find("2468") == std::string::npos);

  const char* servers = R"({"wifi_ssid":"home","servers":["http://a"]})";
  Response no_pin = panel.handle("POST", "/api/settings", servers, Caller{}, 0);
  CHECK(no_pin.status == 403 && no_pin.body == R"({"error":"this rig has a PIN: enter it to make changes"})");
  CHECK(panel.handle("POST", "/api/settings", servers, Caller{"2468", "", ""}, 0).status == 200);
  CHECK(put(panel, "/api/setlist/1", plan_file("x")).status == 403);
  CHECK(put(panel, "/api/setlist/1", plan_file("x"), "2468").status == 200);
  CHECK(panel.handle("DELETE", "/api/setlist/1", "", Caller{"1111", "", ""}, 0).status == 403);
  CHECK(panel.handle("POST", "/api/setlist/1/play", "", Caller{}, 0).status == 200);  // no PIN
  CHECK(panel.handle("POST", "/api/stop", "", Caller{}, 0).status == 200);
  CHECK(panel.handle("POST", "/api/estop", "", Caller{}, 0).status == 200);

  for (int i = 0; i < 4; ++i)  // with the one above, five wrong PINs in a row
    CHECK(panel.handle("DELETE", "/api/setlist/1", "", Caller{"1111", "", ""}, 1000).body ==
          R"({"error":"wrong PIN"})");
  Response locked = panel.handle("DELETE", "/api/setlist/1", "", Caller{"2468", "", ""}, 2000);
  CHECK(locked.status == 429);  // even the right PIN, for 30 s
  CHECK(panel.handle("DELETE", "/api/setlist/1", "", Caller{"2468", "", ""}, 30002000).status == 200);

  const char* no_more = R"({"wifi_ssid":"home","servers":[],"pin":""})";
  CHECK(panel.handle("POST", "/api/settings", no_more, Caller{"2468", "", ""}, 30003000).status == 200);
  CHECK(store.load().pin.empty());
  CHECK(panel.handle("DELETE", "/api/setlist/7", "", Caller{}, 30004000).status == 404);  // no PIN needed
}

// Only the rig's own page may use the API: another site's page, in a browser on the rig's
// network, can neither play nor change it. A request from no page (the Hub, curl) may.
static void test_only_the_rigs_own_page_uses_the_api() {
  Rig r;
  upload(r, 1);
  MemorySettingsStore store;
  Panel panel(r.player, store);
  const Caller own{"", "http://192.168.1.5", "192.168.1.5"};
  const Caller local{"", "http://127.0.0.1:8080", "127.0.0.1:8080"};
  const Caller other{"", "https://evil.example", "192.168.1.5"};
  const Caller sandboxed{"", "null", "192.168.1.5"};
  const Caller other_port{"", "http://192.168.1.5:8000", "192.168.1.5"};
  CHECK(panel.handle("GET", "/api/info", "", own, 0).status == 200);
  CHECK(panel.handle("GET", "/api/info", "", local, 0).status == 200);
  for (const Caller& page : {other, sandboxed, other_port}) {
    Response no = panel.handle("POST", "/api/setlist/1/play", "", page, r.hal.now_us);
    CHECK(no.status == 403 && no.body == R"({"error":"only the rig's own page may use its API"})");
    CHECK(panel.handle("POST", "/api/stop", "", page, 0).status == 403);
    CHECK(panel.handle("GET", "/api/settings", "", page, 0).status == 403);
    CHECK(panel.begin_upload("/api/setlist/2", "", page, 0).status == 403);
  }
  CHECK(!r.player.playing());
  CHECK(panel.handle("POST", "/api/setlist/1/play", "", Caller{}, r.hal.now_us).status == 200);
}

// Wi-Fi lost: rejoin at 1, 2, 4 ... at most 30 s apart; the setup network opens after
// 2 minutes; back on the network, once. The clock wraps without harm.
static void test_the_board_rejoins_its_wifi() {
  using A = NetworkWatch::Action;
  NetworkWatch w;
  uint32_t t0 = 0xFFFFF000u;  // near the wrap of millis()
  CHECK(w.poll(t0, true) == A::None);
  CHECK(w.poll(t0 + 10, false) == A::None);  // just dropped
  std::vector<uint32_t> tries;
  bool setup = false;
  for (uint32_t ms = 20; ms <= 130000; ms += 10) {
    A a = w.poll(t0 + ms, false);
    if (a == A::Rejoin) tries.push_back(ms);
    if (a == A::OpenSetup) {
      CHECK(!setup && ms >= 120010);
      setup = true;
    }
  }
  CHECK(setup);
  CHECK(tries.size() >= 7 && tries[0] == 1010 && tries[1] == 3010 && tries[2] == 7010);
  for (size_t i = 1; i < tries.size(); ++i) CHECK(tries[i] - tries[i - 1] <= kMaxRejoinMs);
  CHECK(w.poll(t0 + 130010, true) == A::Rejoined);
  CHECK(w.poll(t0 + 130020, true) == A::None);
  CHECK(w.poll(t0 + 130030, false) == A::None);  // a new drop starts again at 1 s
  CHECK(w.poll(t0 + 131030, false) == A::Rejoin);
}

// A phone on the setup network holds the tries: the board's one radio would leave the
// setup network's channel to look for the router. Once the phone leaves, they go on.
static void test_the_board_does_not_try_while_a_phone_is_on_its_setup_network() {
  using A = NetworkWatch::Action;
  NetworkWatch w;
  CHECK(w.poll(0, false) == A::None);  // just dropped: the first try in 1 s
  for (uint32_t ms = 10; ms <= 60000; ms += 10) CHECK(w.poll(ms, false, true) != A::Rejoin);
  CHECK(w.poll(60010, false) == A::None);  // the phone left: the wait starts again
  bool tried = false;
  for (uint32_t ms = 60020; ms <= 61010 && !tried; ms += 10) tried = w.poll(ms, false) == A::Rejoin;
  CHECK(tried);
}

// Why the Wi-Fi could not be joined, in words; nothing when the board stopped trying.
static void test_a_failed_join_says_why() {
  CHECK(join_failure(kWifiReasonNoApFound).find("2.4 GHz") != std::string::npos);
  CHECK(join_failure(kWifiReasonAuthFail).find("password") != std::string::npos);
  CHECK(join_failure(kWifiReason4WayHandshakeTimeout).find("password") != std::string::npos);
  CHECK(join_failure(kWifiReasonAssocLeave).empty());
  CHECK(join_failure(1).find("reason 1") != std::string::npos);
}

static void test_bad_settings_are_refused_and_nothing_is_saved() {
  Rig r;
  MemorySettingsStore store;
  Panel panel(r.player, store);
  const char* bad[] = {
      R"({"wifi_ssid":"","servers":[]})",
      R"({"wifi_ssid":"123456789012345678901234567890123","servers":[]})",
      R"({"wifi_ssid":"home","wifi_password":"short","servers":[]})",
      R"({"wifi_ssid":"home","servers":["ftp://x"]})",
      R"({"wifi_ssid":"home","servers":["http://a","http://b","http://c","http://d","http://e"]})",
      R"({"wifi_ssid":"home"})",
      R"({"wifi_ssid":"home","servers":[],"pin":"123"})",
      R"({"wifi_ssid":"home","servers":[],"pin":"12a4"})",
      R"(not json)",
  };
  for (const char* body : bad) CHECK(panel.handle("POST", "/api/settings", body, Caller{}, 0).status == 400);
  CHECK(!store.load().has_wifi());
  CHECK(panel.handle("POST", "/api/settings", R"({"wifi_ssid":"open cafe","servers":[]})", Caller{}, 0).status ==
        200);  // an open network needs no password
}

// A MIDI file of format 1 (or 0 for one track): header, then each track's events.
using Bytes = std::vector<uint8_t>;
static Bytes smf(std::vector<Bytes> tracks, uint16_t division = 480, uint16_t format = 1) {
  Bytes out = {'M', 'T', 'h', 'd', 0, 0, 0, 6, 0, static_cast<uint8_t>(format), 0,
               static_cast<uint8_t>(tracks.size()), static_cast<uint8_t>(division >> 8),
               static_cast<uint8_t>(division & 0xFF)};
  for (const Bytes& t : tracks) {
    Bytes body = t;
    body.insert(body.end(), {0x00, 0xFF, 0x2F, 0x00});  // end of track
    uint32_t n = static_cast<uint32_t>(body.size());
    out.insert(out.end(), {'M', 'T', 'r', 'k', static_cast<uint8_t>(n >> 24),
                           static_cast<uint8_t>(n >> 16), static_cast<uint8_t>(n >> 8),
                           static_cast<uint8_t>(n)});
    out.insert(out.end(), body.begin(), body.end());
  }
  return out;
}

static bool import(const Bytes& file, MidiScore& score) {
  std::string why;
  return read_midi(file.data(), file.size(), score, why);
}

static std::string refusal(const Bytes& file) {
  MidiScore score;
  std::string why;
  return read_midi(file.data(), file.size(), score, why) ? "" : why;
}

static void test_midi_running_status_and_note_on_releases() {
  // One status byte, then data bytes only; a note on of velocity 0 releases.
  Bytes track = {0x00, 0x90, 60, 100, 0x60, 60, 0, 0x00, 62, 80, 0x81, 0x70, 62, 0};
  MidiScore s;
  CHECK(import(smf({track}, 480, 0), s));
  CHECK(s.events.size() == 2 && s.warnings.empty());
  CHECK(s.tempo_bpm == 120.0 && s.beats_per_bar == 4 && s.beat_unit == 4);  // MIDI's defaults
  const ScoreEvent& a = s.events[0];
  CHECK(a.pitch == 60 && a.vel == 100 && a.bar == 1 && a.beat == 1.0 && a.dur == 0.2);
  const ScoreEvent& b = s.events[1];  // 0x81 0x70: 240 ticks, half a beat
  CHECK(b.pitch == 62 && b.vel == 80 && b.beat == 1.2 && b.dur == 0.5);
  CHECK(refusal(smf({{0x00, 60, 100}})) == "track 0 uses running status with no status before it");
}

static void test_midi_truncated_or_malformed_is_refused() {
  Bytes file = smf({{0x00, 0xFF, 0x51, 0x03, 0x07, 0xA1, 0x20, 0x00, 0x90, 60, 100, 0x60, 0x80,
                     60, 0}});
  MidiScore s;
  CHECK(import(file, s));
  for (size_t n = 0; n < file.size(); ++n) {  // every cut is refused, none read past it
    Bytes cut(file.begin(), file.begin() + static_cast<long>(n));
    CHECK(!refusal(cut).empty());
  }
  Bytes tail = file;  // the track says it is a byte longer than the file
  tail[21] += 1;      // the low byte of its length, after MThd (14 bytes) and MTrk
  CHECK(refusal(tail) == "track 0 runs past the end of the file");
  CHECK(refusal(Bytes(kMaxMidiBytes + 1, 0)).find("larger than") != std::string::npos);
  CHECK(refusal({'R', 'I', 'F', 'F', 0, 0, 0, 6, 0, 0, 0, 0, 0, 0}) ==
        "not a MIDI file: no MThd header");
  CHECK(refusal(smf({{0x00, 0x90, 60, 100}}, 0xE728)).find("SMPTE") != std::string::npos);
  CHECK(refusal(smf({{0x00, 0x90, 60, 200}})) == "track 0 has a data byte above 127");
  CHECK(refusal(smf({{0x00, 0xF1, 0x00}})).find("0xF1") != std::string::npos);
  CHECK(refusal(smf({{0x00, 0xFF, 0x58, 0x04, 5, 5, 24, 8}})) ==
        "unsupported time signature 5/32");
  CHECK(refusal(smf({{0x00, 0xFF, 0x51, 0x02, 0x07, 0xA1}})).find("tempo") != std::string::npos);
  CHECK(refusal(smf({{0x00, 0x90, 60, 100}})) == "the file has no notes");  // never released
  CHECK(refusal(smf({{0x00, 0x90, 60, 100}}, 480, 2)).find("format 2") != std::string::npos);
}

static void test_midi_tracks_by_mean_pitch() {
  Bytes low = {0x00, 0x90, 48, 70, 0x83, 0x60, 0x80, 48, 0,   // C3 for a beat
               0x00, 0x90, 50, 70, 0x83, 0x60, 0x80, 50, 0};  // D3
  Bytes high = {0x00, 0x91, 72, 90, 0x83, 0x60, 0x81, 72, 0};  // C5 on its own channel
  MidiScore s;
  CHECK(import(smf({low, high}), s) && s.events.size() == 3);
  for (const ScoreEvent& e : s.events)
    CHECK(e.part == (e.pitch == 72 ? DuoPart::Bot : DuoPart::Human));
  CHECK(s.events[0].pitch == 48 && s.events[1].pitch == 72);  // by start, then pitch
  CHECK(s.events[2].pitch == 50 && s.events[2].beat == 2.0);
}

static void test_midi_named_tracks_win_over_pitch() {
  Bytes robot = {0x00, 0xFF, 0x03, 0x07, ' ', 'R', 'o', 'B', 'o', 't', '\t',
                 0x00, 0x90, 40, 70, 0x60, 0x80, 40, 0};
  Bytes pianist = {0x00, 0xFF, 0x03, 0x07, 'P', 'I', 'A', 'N', 'I', 'S', 'T',
                   0x00, 0x90, 90, 70, 0x60, 0x80, 90, 0};
  Bytes other = {0x00, 0xFF, 0x03, 0x04, 'L', 'e', 'a', 'd',
                 0x00, 0x90, 100, 70, 0x60, 0x80, 100, 0};
  MidiScore s;
  CHECK(import(smf({robot, pianist, other}), s) && s.events.size() == 3);
  for (const ScoreEvent& e : s.events)
    CHECK(e.part == (e.pitch == 40 ? DuoPart::Bot : DuoPart::Human));
  CHECK(std::string(part_name(DuoPart::Bot)) == "robot");
}

static void test_midi_one_track_is_split_by_skyline() {
  // A C major chord, then G4 alone, in 3/4 at 60 bpm.
  Bytes track = {0x00, 0xFF, 0x58, 0x04, 3, 2, 24, 8, 0x00, 0xFF, 0x51, 0x03, 0x0F, 0x42, 0x40,
                 0x00, 0x90, 60, 70, 0x00, 64, 70, 0x00, 67, 70,
                 0x83, 0x60, 60, 0, 0x00, 64, 0, 0x00, 67, 0,
                 0x00, 67, 70, 0x83, 0x60, 67, 0};
  MidiScore s;
  CHECK(import(smf({track}), s) && s.events.size() == 4);
  CHECK(s.beats_per_bar == 3 && s.beat_unit == 4 && s.tempo_bpm == 60.0);
  CHECK(s.events[0].part == DuoPart::Human && s.events[1].part == DuoPart::Human);
  CHECK(s.events[2].pitch == 67 && s.events[2].part == DuoPart::Bot);
  CHECK(s.events[3].pitch == 67 && s.events[3].part == DuoPart::Bot && s.events[3].beat == 2.0);
}

static void test_midi_warns_of_what_a_score_cannot_hold() {
  Bytes track = {0x00, 0xFF, 0x51, 0x03, 0x00, 0x30, 0xD4,  // 12500 us: 4800 bpm
                 0x00, 0x90, 60, 70, 0x60, 0x80, 60, 0,
                 0x00, 0xFF, 0x51, 0x03, 0x07, 0xA1, 0x20,  // a later tempo
                 0x00, 0x90, 62, 70};                       // never released
  MidiScore s;
  CHECK(import(smf({track}), s) && s.tempo_bpm == 300.0);
  CHECK(s.warnings == std::vector<std::string>({
                          "1 later tempo change(s) ignored: one tempo per score",
                          "1 note(s) never released were left out",
                          "tempo 4800 bpm is outside what a score allows; using 300",
                      }));
}

// Orchestrator Lite, on the rig's instruments: bottles-v1 (C5..C6, a diatonic octave) and
// piano-88 under a 176-LED strip.
static const CarriageInstrument& kBottles =
    kCarriageInstruments[instrument_index(kCarriageInstruments, "bottles-v1")];
static const KeyboardInstrument& kPiano88 =
    kKeyboardInstruments[instrument_index(kKeyboardInstruments, "piano-88")];

// The cases of Lite's rules (a note moved to the next grid point, one dropped, a slower
// tempo) are played on bottles-v1 with a fixed, slow carriage: 500 mm/s and 5000 mm/s2.
// The shipped carriage's limits are its profile's to change, set from the rig; a case
// built on them would stop being one. (The Hub's tests have the same: tests/helpers.py.)
static CarriageInstrument with_slow_carriage(CarriageInstrument bottles) {
  bottles.v_max_mm_s = 500.0;
  bottles.a_max_mm_s2 = 5000.0;
  return bottles;
}
static const CarriageInstrument kSlowBottles = with_slow_carriage(kBottles);

struct PlanLines : PlanSink {
  std::vector<Command> commands;
  void line(const char* json) override {
    Command c;
    CHECK(std::strlen(json) <= kMaxMessage && parse(json, c));
    commands.push_back(c);
  }
  std::vector<Command> of(Type type) const {
    std::vector<Command> out;
    for (const Command& c : commands)
      if (c.type == type) out.push_back(c);
    return out;
  }
};

static MidiScore duet_score(double tempo_bpm, int beats_per_bar = 4) {
  MidiScore s;
  s.tempo_bpm = tempo_bpm;
  s.beats_per_bar = beats_per_bar;
  return s;
}

static void bot(MidiScore& s, int32_t bar, double beat, uint8_t pitch, uint8_t vel = 80) {
  s.events.push_back({beat, 0.25, bar, pitch, vel, DuoPart::Bot});
}

static void human(MidiScore& s, int32_t bar, double beat, uint8_t pitch) {
  s.events.push_back({beat, 1.0, bar, pitch, 70, DuoPart::Human});
}

static PlanLines plan(const MidiScore& s, const Channels& channels = kRig) {
  PlanLines lines;
  std::string why;
  CHECK(plan_song(s, kSlowBottles, kPiano88, channels, lines, why));
  CHECK(why.empty());
  return lines;
}

static std::string plan_refusal(const MidiScore& s, const Channels& channels = kRig) {
  PlanLines lines;
  std::string why;
  CHECK(!plan_song(s, kSlowBottles, kPiano88, channels, lines, why));
  CHECK(lines.commands.empty());
  return why;
}

static void test_lite_counts_in_then_plays_in_time_order() {
  MidiScore s = duet_score(120, 3);
  bot(s, 1, 1.0, 72);  // C5, the first bottle
  PlanLines lines = plan(s);
  const std::vector<Command>& c = lines.commands;
  for (size_t i = 0; i < c.size(); ++i) {
    CHECK(c[i].seq == static_cast<int64_t>(i));
    CHECK(i == 0 || c[i - 1].t_us <= c[i].t_us);
    CHECK(c[i].ch == (c[i].type == Type::LedFrameAt ? 1 : 0));
  }
  CHECK(c[0].type == Type::LedFrameAt && c[0].t_us == 0);  // the count-in starts the song
  // A bar's count-in in 3/4 at 120 bpm: the whole strip, a beat apart, half a beat each.
  std::vector<Command> leds = lines.of(Type::LedFrameAt);
  std::vector<Command> count_in;
  for (const Command& l : leds)
    if (l.first == 0 && l.count == 176 && l.rgb[2] == 255) count_in.push_back(l);
  CHECK(count_in.size() == 3);
  for (size_t i = 1; i < count_in.size(); ++i)
    CHECK(count_in[i].t_us - count_in[i - 1].t_us == 500000);
  std::vector<Command> rings = lines.of(Type::RingAt);
  CHECK(rings.size() == 1);
  CHECK(rings[0].t_us - count_in[0].t_us == 1500000);  // bar 1 beat 1, a bar after it starts
  CHECK(rings[0].pitch == 72 && rings[0].vel == 80);
}

static void test_lite_gives_the_carriage_time_for_the_first_note() {
  // With no count-in lit, the plan starts as the carriage must leave home: 15 mm, a
  // triangular move, 15 ms to settle, and the strike sounds 12 ms after it fires: 137 ms.
  MidiScore s = duet_score(120);
  bot(s, 1, 1.0, 72);
  static constexpr Channel kNoLeds[] = {{ChannelKind::CarriageStriker, 0, &kCarriageInstruments[0]}};
  PlanLines lines = plan(s, Channels{kNoLeds, 1});
  CHECK(lines.commands.size() == 1 && lines.commands[0].t_us == 137000);
}

static void test_lite_folds_notes_onto_bottles() {
  MidiScore s = duet_score(60);
  bot(s, 1, 1.0, 61);  // C#4: no bottle has a C#, so the nearest one, C5
  bot(s, 2, 1.0, 96);  // C7: the same pitch class an octave down, C6
  bot(s, 3, 1.0, 76);  // E5 is a bottle
  std::vector<Command> rings = plan(s).of(Type::RingAt);
  CHECK(rings.size() == 3);
  CHECK(rings[0].pitch == 72 && rings[1].pitch == 84 && rings[2].pitch == 76);
}

static void test_lite_moves_a_too_fast_note_to_the_next_grid_point() {
  // C5 to E5 takes 0.267 s; half a beat at 120 bpm is 0.25 s, so E5 waits a quarter beat.
  MidiScore s = duet_score(120);
  bot(s, 1, 1.0, 72);
  bot(s, 1, 1.5, 76);
  std::vector<Command> strikes = plan(s).of(Type::RingAt);
  CHECK(strikes.size() == 2 && strikes[1].t_us - strikes[0].t_us == 375000);
}

static void test_lite_drops_a_note_it_cannot_reach() {
  // C6 a quarter beat after C5 at 120 bpm: the carriage needs over a second, too far to
  // move it; one drop in five notes is not enough to slow the piece down.
  MidiScore s = duet_score(120);
  for (int beat = 1; beat <= 4; ++beat) bot(s, 1, beat, 72);
  bot(s, 1, 4.25, 84);
  PlanLines lines = plan(s);
  CHECK(lines.of(Type::RingAt).size() == 4);
  for (const Command& ring : lines.of(Type::RingAt)) CHECK(ring.pitch == 72);  // never C6
}

static void test_lite_drops_strikes_over_the_duty_limit() {
  // G5 at full force every 0.125 s: the solenoid may be on 20% of any 10 s, which is 66
  // pulses of 30 ms.
  MidiScore s = duet_score(120);
  for (int i = 0; i < 120; ++i) bot(s, 1 + i / 16, 1 + (i % 16) * 0.25, 79, 127);
  std::vector<Command> strikes = plan(s).of(Type::RingAt);
  CHECK(strikes.size() < 120);
  for (size_t i = 0; i < strikes.size(); ++i) {
    CHECK(strikes[i].vel == 127);
    size_t in_window = 0;
    for (size_t j = i; j < strikes.size() && strikes[j].t_us - strikes[i].t_us < 10000000; ++j)
      ++in_window;
    CHECK(in_window <= 66);
  }
}

static void test_lite_slows_down_rather_than_drop_many_notes() {
  // A scale in half beats at 160 bpm: every step comes too soon, and moving them drops
  // too many, so the piece plays at the tempo that fits them all: 146 bpm.
  MidiScore s = duet_score(160);
  const uint8_t scale[] = {72, 74, 76, 77, 79, 81, 83, 84};
  for (int i = 0; i < 8; ++i) bot(s, 1 + i / 8, 1 + (i % 8) * 0.5, scale[i]);
  PlanLines lines = plan(s);
  std::vector<Command> strikes = lines.of(Type::RingAt);
  CHECK(strikes.size() == 8);
  for (size_t i = 1; i < strikes.size(); ++i) {
    int64_t gap = strikes[i].t_us - strikes[i - 1].t_us;
    CHECK(gap >= 205479 && gap <= 205480);  // half a beat at 146 bpm
  }
  CHECK(lines.of(Type::LedFrameAt)[2].t_us - lines.of(Type::LedFrameAt)[0].t_us == 410959);
}

// plan_song's whole output, pinned (before its steps were split into functions, they
// must come out the same): a song with every repair, a fold, a note moved later, one
// dropped, a chord's lower notes; and one played slower rather than drop many notes.
struct PlanText : PlanSink {
  std::string text;
  void line(const char* json) override { text += std::string(json) + "\n"; }
};

static std::string planned_text(const MidiScore& s) {
  PlanText out;
  std::string why;
  CHECK(plan_song(s, kSlowBottles, kPiano88, kRig, out, why) && why.empty());
  return out.text;
}

static const char* const kEveryRepairPlan = R"({"type":"led_frame_at","seq":0,"t_us":0,"first":0,"count":176,"rgb":[0,80,255],"ch":1}
{"type":"led_frame_at","seq":1,"t_us":250000,"first":0,"count":176,"rgb":[0,0,0],"ch":1}
{"type":"led_frame_at","seq":2,"t_us":500000,"first":0,"count":176,"rgb":[0,80,255],"ch":1}
{"type":"led_frame_at","seq":3,"t_us":750000,"first":0,"count":176,"rgb":[0,0,0],"ch":1}
{"type":"led_frame_at","seq":4,"t_us":1000000,"first":0,"count":176,"rgb":[0,80,255],"ch":1}
{"type":"led_frame_at","seq":5,"t_us":1250000,"first":0,"count":176,"rgb":[0,0,0],"ch":1}
{"type":"led_frame_at","seq":6,"t_us":1500000,"first":0,"count":176,"rgb":[0,80,255],"ch":1}
{"type":"led_frame_at","seq":7,"t_us":1750000,"first":0,"count":176,"rgb":[0,0,0],"ch":1}
{"type":"led_frame_at","seq":8,"t_us":1750000,"first":78,"count":2,"rgb":[40,40,40],"ch":1}
{"type":"ring_at","seq":9,"t_us":2000000,"pitch":72,"vel":80,"ch":0}
{"type":"led_frame_at","seq":10,"t_us":2000000,"first":78,"count":2,"rgb":[0,0,0],"ch":1}
{"type":"led_frame_at","seq":11,"t_us":2000000,"first":78,"count":2,"rgb":[255,255,255],"ch":1}
{"type":"ring_at","seq":12,"t_us":2375000,"pitch":76,"vel":80,"ch":0}
{"type":"led_frame_at","seq":13,"t_us":2500000,"first":78,"count":2,"rgb":[0,0,0],"ch":1}
{"type":"led_frame_at","seq":14,"t_us":2500000,"first":86,"count":2,"rgb":[40,40,40],"ch":1}
{"type":"ring_at","seq":15,"t_us":3000000,"pitch":79,"vel":80,"ch":0}
{"type":"led_frame_at","seq":16,"t_us":3000000,"first":86,"count":2,"rgb":[0,0,0],"ch":1}
{"type":"led_frame_at","seq":17,"t_us":3000000,"first":86,"count":2,"rgb":[255,255,255],"ch":1}
{"type":"led_frame_at","seq":18,"t_us":3500000,"first":86,"count":2,"rgb":[0,0,0],"ch":1}
{"type":"led_frame_at","seq":19,"t_us":3500000,"first":0,"count":3,"rgb":[40,40,40],"ch":1}
{"type":"ring_at","seq":20,"t_us":4000000,"pitch":74,"vel":127,"ch":0}
{"type":"led_frame_at","seq":21,"t_us":4000000,"first":0,"count":3,"rgb":[0,0,0],"ch":1}
{"type":"led_frame_at","seq":22,"t_us":4000000,"first":0,"count":3,"rgb":[255,255,255],"ch":1}
{"type":"led_frame_at","seq":23,"t_us":4500000,"first":0,"count":3,"rgb":[0,0,0],"ch":1}
{"type":"ring_at","seq":24,"t_us":6000000,"pitch":72,"vel":80,"ch":0}
{"type":"ring_at","seq":25,"t_us":6500000,"pitch":72,"vel":80,"ch":0}
{"type":"ring_at","seq":26,"t_us":7000000,"pitch":72,"vel":80,"ch":0}
{"type":"ring_at","seq":27,"t_us":7500000,"pitch":72,"vel":80,"ch":0}
{"type":"ring_at","seq":28,"t_us":8000000,"pitch":72,"vel":80,"ch":0}
{"type":"ring_at","seq":29,"t_us":8500000,"pitch":72,"vel":80,"ch":0}
{"type":"ring_at","seq":30,"t_us":9000000,"pitch":72,"vel":80,"ch":0}
{"type":"ring_at","seq":31,"t_us":9500000,"pitch":72,"vel":80,"ch":0}
)";
static const char* const kSlowerPlan = R"({"type":"led_frame_at","seq":0,"t_us":0,"first":0,"count":176,"rgb":[0,80,255],"ch":1}
{"type":"led_frame_at","seq":1,"t_us":205480,"first":0,"count":176,"rgb":[0,0,0],"ch":1}
{"type":"led_frame_at","seq":2,"t_us":410959,"first":0,"count":176,"rgb":[0,80,255],"ch":1}
{"type":"led_frame_at","seq":3,"t_us":616439,"first":0,"count":176,"rgb":[0,0,0],"ch":1}
{"type":"led_frame_at","seq":4,"t_us":821918,"first":0,"count":176,"rgb":[0,80,255],"ch":1}
{"type":"led_frame_at","seq":5,"t_us":1027398,"first":0,"count":176,"rgb":[0,0,0],"ch":1}
{"type":"led_frame_at","seq":6,"t_us":1232877,"first":0,"count":176,"rgb":[0,80,255],"ch":1}
{"type":"led_frame_at","seq":7,"t_us":1438357,"first":0,"count":176,"rgb":[0,0,0],"ch":1}
{"type":"ring_at","seq":8,"t_us":1643836,"pitch":72,"vel":80,"ch":0}
{"type":"led_frame_at","seq":9,"t_us":1643836,"first":54,"count":2,"rgb":[40,40,40],"ch":1}
{"type":"ring_at","seq":10,"t_us":1849315,"pitch":74,"vel":80,"ch":0}
{"type":"ring_at","seq":11,"t_us":2054795,"pitch":76,"vel":80,"ch":0}
{"type":"led_frame_at","seq":12,"t_us":2054795,"first":54,"count":2,"rgb":[0,0,0],"ch":1}
{"type":"led_frame_at","seq":13,"t_us":2054795,"first":54,"count":2,"rgb":[255,255,255],"ch":1}
{"type":"ring_at","seq":14,"t_us":2260274,"pitch":77,"vel":80,"ch":0}
{"type":"ring_at","seq":15,"t_us":2465754,"pitch":79,"vel":80,"ch":0}
{"type":"led_frame_at","seq":16,"t_us":2465754,"first":54,"count":2,"rgb":[0,0,0],"ch":1}
{"type":"ring_at","seq":17,"t_us":2671233,"pitch":81,"vel":80,"ch":0}
{"type":"ring_at","seq":18,"t_us":2876713,"pitch":83,"vel":80,"ch":0}
{"type":"ring_at","seq":19,"t_us":3082192,"pitch":84,"vel":80,"ch":0}
)";

static void test_lite_plans_as_pinned() {
  MidiScore s = duet_score(120);
  bot(s, 1, 1.0, 61);   // C#4: folded onto C5
  bot(s, 1, 1.5, 76);   // E5 half a beat later: too soon, moved a quarter beat later
  bot(s, 1, 1.75, 84);  // C6 a quarter beat after that: too far, dropped
  bot(s, 1, 3.0, 76);   // a chord: G5 kept, E5 dropped
  bot(s, 1, 3.0, 79);
  bot(s, 2, 1.0, 74, 127);
  for (int beat = 1; beat <= 8; ++beat) bot(s, 3 + (beat - 1) / 4, 1 + (beat - 1) % 4, 72);
  human(s, 1, 1.0, 60);
  human(s, 1, 3.0, 64);
  human(s, 2, 1.0, 21);
  const std::string every = planned_text(s);
  if (every != kEveryRepairPlan) std::printf("every repair:\n%s", every.c_str());
  CHECK(every == kEveryRepairPlan);
  MidiScore scale = duet_score(160);
  const uint8_t notes[] = {72, 74, 76, 77, 79, 81, 83, 84};
  for (int i = 0; i < 8; ++i) bot(scale, 1 + i / 8, 1 + (i % 8) * 0.5, notes[i]);
  human(scale, 1, 2.0, 48);
  const std::string slower = planned_text(scale);
  if (slower != kSlowerPlan) std::printf("slower:\n%s", slower.c_str());
  CHECK(slower == kSlowerPlan);
}

static void test_lite_lights_the_keys_at_both_ends_of_the_keyboard() {
  MidiScore s = duet_score(100);
  human(s, 1, 1.0, 21);   // A0
  human(s, 1, 3.0, 108);  // C8
  std::vector<Command> keys;
  for (const Command& c : plan(s).of(Type::LedFrameAt))
    if (c.count != 176) keys.push_back(c);
  // Each key: a dim cue a beat ahead, off, white while it sounds, off.
  CHECK(keys.size() == 8);
  for (const Command& c : keys) {
    bool low = c.first == 0 && c.count == 3;    // A0: nothing to its left
    bool high = c.first == 173 && c.count == 3;  // C8: the strip's last three LEDs
    CHECK(low || high);
  }
  CHECK(keys[0].rgb[0] == 40 && keys[1].rgb[0] == 0 && keys[2].rgb[0] == 255);
  CHECK(keys[1].t_us == keys[2].t_us);  // at the same time, the dim cue's end comes first
  CHECK(plan_refusal([] {
          MidiScore off = duet_score(100);
          human(off, 1, 2.0, 109);
          human(off, 1, 1.0, 20);  // the first in time is the one named
          return off;
        }()) == "key 20 is not on the keyboard");
}

// A board plays the parts it has a channel for: a piano's own board (a strip, no
// carriage) only lights the keys; a carriage with no strip only plays the bottles.
static void test_lite_plans_only_the_parts_the_board_plays() {
  MidiScore s = duet_score(100);
  bot(s, 1, 1.0, 72);
  human(s, 1, 1.0, 109);  // off the keyboard: no matter with no strip to light it
  static constexpr Channel kNoLeds[] = {{ChannelKind::CarriageStriker, 0, &kCarriageInstruments[0]}};
  PlanLines bottles = plan(s, Channels{kNoLeds, 1});
  CHECK(bottles.of(Type::LedFrameAt).empty() && !bottles.of(Type::RingAt).empty());
  MidiScore t = duet_score(100);
  bot(t, 1, 1.0, 72);
  human(t, 1, 1.0, 60);
  static constexpr Channel kPianoBoard[] = {{ChannelKind::LedStrip, 176}};  // channel 0
  PlanLines lights = plan(t, Channels{kPianoBoard, 1});
  CHECK(lights.of(Type::LedFrameAt).size() == lights.commands.size());
  CHECK(lights.commands.front().t_us == 0 && lights.commands.front().ch == 0);
}

static void test_lite_refuses_what_the_rig_cannot_store_or_play() {
  MidiScore s = duet_score(200);
  for (int i = 0; i < 1001; ++i) human(s, 1 + i / 4, 1 + i % 4, 60);
  CHECK(plan_refusal(s) == "4012 commands; a stored plan holds at most 4000");
  static constexpr Channel kMidiOnly[] = {{ChannelKind::MidiOut, 0}};
  MidiScore one = duet_score(100);
  bot(one, 1, 1.0, 72);
  CHECK(plan_refusal(one, Channels{kMidiOnly, 1}) ==
        "the rig has no channel for any part: they need carriage_striker, led_strip");
  static constexpr Channel kNoLeds[] = {{ChannelKind::CarriageStriker, 0, &kCarriageInstruments[0]}};
  CHECK(plan_refusal(duet_score(100), Channels{kNoLeds, 1}) == "the song has nothing to play");
  MidiScore long_one = duet_score(100);  // 6000 beats is an hour at 100 bpm
  bot(long_one, 1, 1.0, 72);
  bot(long_one, 1600, 1.0, 74);
  CHECK(plan_refusal(long_one) == "the plan lasts over an hour: a stored plan holds at most one");
}

// Orchestrator Lite, as a board installs it in the device API.
static Bytes two_tracks() {  // the bot's C5 D5 E5, the pianist's C3: a quarter each
  Bytes melody, bass;
  for (uint8_t p : {72, 74, 76}) melody.insert(melody.end(), {0x00, 0x90, p, 80, 0x83, 0x60, 0x80, p, 0});
  bass.insert(bass.end(), {0x00, 0x91, 48, 70, 0x83, 0x60, 0x81, 48, 0});
  return smf({melody, bass});
}

static void test_the_api_plans_a_midi_file_with_orchestrator_lite_installed() {
  Rig r;
  MemorySettingsStore settings;
  Panel panel(r.player, settings);
  Bytes file = two_tracks();
  CHECK(panel.begin_upload("/api/setlist/3/midi", "Three notes", Caller{}, 0).body ==
        R"({"error":"this board cannot plan MIDI files: it has no Orchestrator Lite"})");

  OrchestratorLite orchestrator(r.player, kBottles, kPiano88);
  panel.install_orchestrator(orchestrator);
  CHECK(panel.begin_upload("/api/setlist/3/midi", "Three notes", Caller{}, 0).status == 200);
  for (size_t at = 0; at < file.size(); at += 5)  // in pieces, as a web server hands it over
    panel.upload_data(reinterpret_cast<const char*>(file.data()) + at,
                    std::min<size_t>(5, file.size() - at));
  Response planned = panel.end_upload();
  CHECK(planned.status == 200 && planned.body == R"({"ok":true,"warnings":[]})");
  CHECK(r.store.has(3) && r.store.title(3) == "Three notes");

  CHECK(panel.handle("POST", "/api/setlist/3/play", "", Caller{}, r.hal.now_us).status == 200);
  r.run_until(12000000);
  CHECK(r.strikes() == 3 && !r.out.has("fault"));  // the bot's three notes

  // Refused, and the stored plan stays: not MIDI, a bad title, a key off the keyboard.
  CHECK(panel.begin_upload("/api/setlist/3/midi", "x", Caller{}, 0).status == 200);
  panel.upload_data("not a midi file", 15);
  CHECK(panel.end_upload().status == 400);
  CHECK(panel.begin_upload("/api/setlist/3/midi", "two\nlines", Caller{}, 0).status == 400);
  Bytes low = smf({{0x00, 0x90, 72, 80, 0x83, 0x60, 0x80, 72, 0},
                   {0x00, 0x91, 10, 70, 0x83, 0x60, 0x81, 10, 0}});
  CHECK(panel.begin_upload("/api/setlist/3/midi", "low", Caller{}, 0).status == 200);
  panel.upload_data(reinterpret_cast<const char*>(low.data()), low.size());
  CHECK(panel.end_upload().body == R"({"error":"key 10 is not on the keyboard"})");
  Bytes huge(kMaxMidiBytes + 1, 0);
  CHECK(panel.begin_upload("/api/setlist/3/midi", "huge", Caller{}, 0).status == 200);
  panel.upload_data(reinterpret_cast<const char*>(huge.data()), huge.size());
  CHECK(panel.end_upload().status == 413);
  CHECK(r.store.title(3) == "Three notes" && !r.player.writing_plan());
}

// Each instrument on its own, through only its own hardware -----------------------

struct Faults : Reporter {  // what an instrument reports, without the scheduler
  std::vector<std::string> codes;
  int reports = 0;
  void fault(const char* code, const char*) override { codes.emplace_back(code); }
  void report() override { ++reports; }
  void halt(const char* code, const char*) override { codes.emplace_back(std::string("halt ") + code); }
};

static Command timed(Type type) {
  Command c;
  c.type = type;
  return c;
}

static void test_the_led_strip_alone() {
  struct Strip : LedStripHal {
    std::vector<std::string> calls;
    void led_fill(int first, int count, uint8_t r, uint8_t, uint8_t) override {
      calls.push_back("fill " + std::to_string(first) + "+" + std::to_string(count) + " r" +
                      std::to_string(r));
    }
    void led_show() override { calls.push_back("show"); }
    void led_clear() override { calls.push_back("clear"); }
  } hal;
  PianoSetup piano;
  piano.leds = 10;
  LedStrip strip(hal, piano);
  Channel channel{ChannelKind::LedStrip, 0};
  Command frame = timed(Type::LedFrameAt);
  frame.first = 7;
  frame.count = 3;
  frame.rgb[0] = 9;
  // Ends on the last LED.
  CHECK(!strip.refuses(frame, channel) && strip.refusal(frame, channel).empty());
  frame.count = 4;
  CHECK(std::string(strip.refuses(frame, channel)) == "LEDs outside the strip");  // one past it
  CHECK(strip.refusal(frame, channel) == "LEDs 7-10, this strip has 10");  // for the plan's maker
  frame.count = 3;
  strip.run(frame, 0);
  CHECK((hal.calls == std::vector<std::string>{"fill 7+3 r9", "show"}));
  strip.quiet();  // an e-stop leaves the keys lit, to show where it stopped
  CHECK(hal.calls.size() == 2 && !strip.busy());
  strip.cancel();  // a stopped song does not
  CHECK(hal.calls.back() == "clear");
  piano.reversed = true;  // its first LED at the right: the Hub's LEDs 7-9 are its 0-2
  strip.run(frame, 0);
  CHECK(hal.calls[hal.calls.size() - 2] == "fill 0+3 r9");
}

// A light names its key, not its LEDs: the strip works them out by the piano as set up,
// and the colour. Two keys that share an LED (C#4 and D4 on a strip of 60 a metre): it
// shows the one to play, and goes out with the last (tests/test_lights.py, on the Hub).
static void test_a_light_is_shown_by_the_piano_as_it_is_set_up() {
  SimHal hal;
  Capture out;
  Instruments instruments(hal, out, kRig);
  PianoSetup bench;
  bench.strip_key = 36;
  bench.leds = 60;
  bench.leds_per_m = 60;
  bench.reversed = true;
  bench.low = 24;
  instruments.set_piano(bench);
  auto show = [&](const char* light, bool on, int key) {
    char json[160];
    std::snprintf(json, sizeof json,
                  R"({"type":"light_at","seq":1,"ch":1,"t_us":%lld,"light":"%s","on":%s,"key":%d})",
                  static_cast<long long>(hal.now_us), light, on ? "true" : "false", key);
    size_t before = hal.events.size();
    instruments.on_message(json, hal.now_us);
    instruments.poll(hal.now_us += 50);
    return hal.events.size() == before ? SimEvent{"none", 0, 0, 0} : hal.events.back();
  };
  const Span shared = Keys(piano_keyboard(bench)).span(61);
  SimEvent e = show("play", true, 61);
  CHECK(e.a == 60 - shared.first - shared.count && e.b == shared.count && e.rgb == 0xFFFFFF);
  CHECK(show("next", true, 62).rgb == 0xFFFFFF);  // the same LED: still the key to play
  CHECK(show("play", false, 61).rgb == 0x001E50);
  CHECK(show("next", false, 62).rgb == 0);
  CHECK(std::string(show("play", true, 24).kind) == "none");  // C1: past the strip, dark
  CHECK(show("play", true, 62).rgb == 0xFFFFFF);
  e = show("count_in", true, 0);
  CHECK(e.a == 0 && e.b == 60 && e.rgb == 0x0050FF);
  CHECK(show("play", false, 61).rgb == 0);  // the whole strip's light put D4's out
  CHECK(!out.has("error"));
  show("play", true, 23);
  CHECK(out.has("error: the key is not on the piano"));
}

static void test_a_light_that_cannot_be_read_is_refused() {
  Command c;
  CHECK(parse(R"({"type":"light_at","seq":4,"ch":1,"t_us":9,"light":"next","on":true,"key":60})", c));
  CHECK(c.type == Type::LightAt && c.light == Light::Next && c.on && c.pitch == 60 && c.timed());
  CHECK(parse(R"({"type":"light_at","ch":1,"t_us":9,"light":"finish","on":false})", c) && !c.on);
  CHECK(!parse(R"({"type":"light_at","ch":1,"t_us":9,"light":"play","on":true})", c));  // no key
  CHECK(!parse(R"({"type":"light_at","ch":1,"t_us":9,"light":"plays","on":true,"key":60})", c));
  CHECK(!parse(R"({"type":"light_at","ch":1,"t_us":9,"light":"play","key":60})", c));
}

// KeyGlow's bench strip: 60 LEDs at 60/m, its first over C2's left edge. Calibration
// lights each C the strip reaches, middle C white, as the Hub's calibration_frames.
static void test_the_calibration_lights_each_c_the_strip_reaches() {
  struct Strip : LedStripHal {
    std::vector<std::string> calls;
    void led_fill(int first, int count, uint8_t, uint8_t g, uint8_t) override {
      calls.push_back(std::to_string(first) + "+" + std::to_string(count) + (g ? " white" : " red"));
    }
    void led_show() override { calls.push_back("show"); }
    void led_clear() override { calls.push_back("clear"); }
  } hal;
  PianoSetup bench;
  bench.strip_key = 36;
  bench.leds = 60;
  bench.leds_per_m = 60;
  CHECK(piano_problem(bench) == nullptr);
  CHECK(piano_keyboard(bench).first_led_mm == 9 * 23.5);  // A0 to B1: nine white keys
  LedStrip strip(hal, bench);
  strip.calibrate(bench);
  CHECK((hal.calls == std::vector<std::string>{"clear", "0+1 red", "10+1 red", "20+1 white",
                                               "30+1 red", "39+1 red", "49+1 red", "59+1 red",
                                               "show"}));  // C2 .. C8, as calibration_frames
  bench.strip_key = 37;
  CHECK(std::string(piano_problem(bench)) == "the strip starts at a white key of the piano");
}

// A 25-key mini keyboard, C3 to C5, its white keys 20 mm wide: the black keys and the
// gaps shrink with them, so its octave is 140 mm of strip, not a full-size piano's 164.5.
static void test_a_narrower_keyboard_lights_narrower_keys() {
  PianoSetup mini;
  mini.low = 48;
  mini.high = 72;
  mini.strip_key = 48;
  mini.leds = 44;
  mini.leds_per_m = 144;
  mini.white_key_mm = 20;
  CHECK(piano_problem(mini) == nullptr);
  const KeyboardInstrument keyboard = piano_keyboard(mini);
  CHECK(keyboard.white_key_mm == 20 && keyboard.first_led_mm == 0);
  CHECK(keyboard.black_key_mm == 11.0 * 20 / 23.5 && keyboard.key_gap_mm == 1.5 * 20 / 23.5);
  Keys keys(keyboard);
  // LED i's centre is (i + 0.5) * 6.94 mm along: C3's lit part is 0.6-12.7 mm, C4's
  // starts at 140.6 mm, C5's at 280.6 mm.
  CHECK(keys.span(48).first == 0 && keys.span(48).count == 2);
  CHECK(keys.span(60).first == 20 && keys.span(72).first == 40);
  CHECK(keys.span(49).count == 1);  // C#3: 9.4 mm wide, one LED
  PianoSetup full = mini;
  full.white_key_mm = 23.5;
  const KeyboardInstrument wide = piano_keyboard(full);
  CHECK(Keys(wide).span(60).first == 24);  // a full-size octave further on
  for (float width : {14.9f, 30.1f}) {
    mini.white_key_mm = width;
    CHECK(std::string(piano_problem(mini)) == "a white key is 15-30 mm wide");
  }
  for (float width : {15.0f, 30.0f}) {
    mini.white_key_mm = width;
    CHECK(piano_problem(mini) == nullptr);
  }
}

// On a dense strip (101 LEDs at 332 a metre over a 25-key board, C3 to C5) every white
// key lights 3 LEDs and every black key 2, as the piano's profile has it
// (test_every_key_lights_as_many_leds_as_the_others_of_its_colour in
// tests/test_timelines.py); the highest key, C5, lights all 6 over it.
static void test_every_key_lights_as_many_leds_as_the_others_of_its_colour() {
  PianoSetup mini;
  mini.low = 48;
  mini.high = 72;
  mini.strip_key = 48;
  mini.leds = 101;
  mini.leds_per_m = 332;
  mini.white_key_mm = 19.5;
  CHECK(piano_problem(mini) == nullptr);
  const KeyboardInstrument keyboard = piano_keyboard(mini);
  CHECK(keyboard.white_key_leds == 3 && keyboard.black_key_leds == 2);
  Keys keys(keyboard);
  for (int midi = 48; midi < 72; ++midi)
    CHECK(keys.span(midi).count == (is_black_key(midi) ? 2 : 3));
  CHECK(keys.span(48).first == 1 && keys.span(49).first == 5);
  CHECK(keys.span(72).first == 91 && keys.span(72).count == 6);
}

// The strip can be nudged as far as its own length either way: 44 LEDs at 144 a metre
// are 305.6 mm, so the white light can be put over any key it reaches.
static void test_the_nudge_reaches_as_far_as_the_strip_is_long() {
  PianoSetup mini;
  mini.leds = 44;
  mini.leds_per_m = 144;
  CHECK(strip_mm(mini) == 44 * 1000.0 / 144);
  for (float nudge : {305.5f, -305.5f, 150.0f}) {
    mini.nudge_mm = nudge;
    CHECK(piano_problem(mini) == nullptr);
  }
  for (float nudge : {305.7f, -305.7f}) {
    mini.nudge_mm = nudge;
    CHECK(std::string(piano_problem(mini)) == "the nudge is at most the strip's length");
  }
}

// The width set on the page is kept, given back, and told to the Hub.
static void test_the_white_key_width_round_trips_through_the_api() {
  Rig r;
  MemorySettingsStore settings;
  Panel panel(r.player, settings);
  const char* mini = R"({"low":48,"high":72,"strip_key":48,"leds":44,"white_key_mm":20})";
  CHECK(panel.handle("POST", "/api/piano", mini, Caller{}, 0).status == 200);
  CHECK(settings.load().piano.white_key_mm == 20);
  CHECK(panel.handle("GET", "/api/piano", "", Caller{}, 0).body.find(R"("white_key_mm":20})") !=
        std::string::npos);
  std::string keys = panel.handle("POST", "/api/piano/keys", "", Caller{}, 0).body;
  CHECK(keys.rfind(R"({"low":48,"keys":[[0,2],)", 0) == 0);
  Config config;
  config.piano = settings.load().piano;
  char buf[kMaxMessage + 1];
  write_channel(buf, sizeof buf, 1, Channel{ChannelKind::LedStrip, 44}, config);
  CHECK(std::string(buf) ==
        R"({"type":"channel","seq":0,"ch":1,"kind":"led_strip","count":44,"strip_key":48,)"
        R"("nudge_mm":0,"leds_per_m":144,"white_key_mm":20,"low":48,"high":72,"lights":true})");
  // A key tapped on the page: only its LEDs lit, white, and which they are.
  CHECK(panel.handle("POST", "/api/piano/light", R"({"midi":60})", Caller{}, 0).body ==
        R"({"first":20,"count":2})");
  const SimEvent& lit = r.hal.events.back();
  CHECK(std::string(lit.kind) == "led" && lit.a == 20 && lit.b == 2 && lit.rgb == 0xFFFFFF);
  CHECK(std::string(r.hal.events[r.hal.events.size() - 2].kind) == "clear");
  // Tried over the saved setup: reversed, the strip's own LEDs 22-23 (44 from the right).
  CHECK(panel.handle("POST", "/api/piano/light", R"({"midi":60,"reversed":true})", Caller{}, 0)
            .body == R"({"first":20,"count":2})");
  CHECK(r.hal.events.back().a == 22);
  CHECK(panel.handle("POST", "/api/piano/light", R"({"midi":61})", Caller{}, 0).body ==
        R"({"first":22,"count":1})");  // C#4, a black key
  CHECK(settings.load().piano.reversed == false);  // tried, not saved
  CHECK(panel.handle("POST", "/api/piano", R"({"white_key_mm":40})", Caller{}, 0).body ==
        R"({"error":"a white key is 15-30 mm wide"})");
  CHECK(settings.load().piano.white_key_mm == 20);
}

static void test_midi_out_alone() {
  struct Port : MidiOutHal {
    std::vector<int> sent;  // status << 16 | data1 << 8 | data2
    void midi(uint8_t status, uint8_t d1, uint8_t d2) override { sent.push_back(status << 16 | d1 << 8 | d2); }
  } hal;
  MidiOut out(hal);
  Command on = timed(Type::NoteAt);
  on.midi = 2;
  on.pitch = 60;
  on.vel = 90;
  out.run(on, 0);
  CHECK(out.busy() && hal.sent.back() == (0x92 << 16 | 60 << 8 | 90));  // sounding: guarded
  Command off = on;
  off.vel = 0;
  out.run(off, 0);
  CHECK(!out.busy() && hal.sent.back() == (0x82 << 16 | 60 << 8));
  out.run(on, 0);
  out.quiet();  // All Notes Off on every MIDI channel
  CHECK(!out.busy() && hal.sent.size() == 3 + 16 && hal.sent.back() == (0xBF << 16 | 123 << 8));
}

static void test_the_carriage_and_striker_alone() {
  SimHal hal;  // only its carriage, home sensor and solenoid are used
  hal.set_position(4000);
  Faults faults;
  Config cfg;
  CarriageStriker carriage(hal, faults, cfg);
  Command strike = timed(Type::StrikeAt);
  strike.pulse_us = 20000;
  carriage.run(strike, 0);
  CHECK((faults.codes == std::vector<std::string>{"NOT_HOMED"}) && hal.events.empty());
  carriage.start_homing(0);
  CHECK(carriage.check(0) == Readiness::Wait && carriage.busy());  // homing: run nothing yet
  while (carriage.homing()) carriage.check(hal.now_us += 1000);
  CHECK(carriage.homed() && hal.position() == 0 && faults.reports == 1);
  CHECK(carriage.check(hal.now_us) == Readiness::Ready && carriage.at_rest());
  carriage.run(strike, hal.now_us);  // at home, where it was told to be: it strikes
  CHECK(hal.events.size() == 1 && hal.events[0].kind == std::string("strike") &&
        !carriage.at_rest());
  carriage.poll(hal.now_us + 20000);
  CHECK(hal.releases.size() == 1 && carriage.at_rest());
  carriage.distrust();  // after a fault elsewhere: home again before moving
  CHECK(!carriage.homed());
}

// What the code review found -------------------------------------------------------

// A fault stops the hardware first, and only then is the Hub told: sending can block.
static void test_a_fault_stops_the_hardware_before_it_is_sent() {
  struct Watching : Sink {
    SimHal* hal = nullptr;
    bool moving_when_told = true;
    void send(const char* json) override {
      if (std::strstr(json, "WATCHDOG")) moving_when_told = hal->is_moving();
    }
  };
  SimHal hal;
  Watching out;
  out.hal = &hal;
  Instruments instruments(hal, out, kRig);
  instruments.on_message(R"({"type":"home","seq":1})", 0);
  run_until(instruments, hal, 1000);
  move_at(instruments, 2000, 16880, 20, 5000);
  run_until(instruments, hal, 1200000);  // the Hub falls silent while the carriage moves
  CHECK(!out.moving_when_told);
}

// What a note asks of the carriage and striker (duet_carriage_plan) ---------------------

static Command note_for(Type type, int64_t t_us, uint8_t pitch) {
  Command c = timed(type);
  c.t_us = t_us;
  c.pitch = pitch;
  c.vel = 127;
  return c;
}

static void test_a_note_asked_too_late_sounds_as_soon_as_it_can() {
  const CarriageInstrument& plays = kSlowBottles;
  CarriagePlan plan;
  Command out[CarriagePlan::kMostCommands];
  // In good time: it leaves so as to arrive as the strike is due, 12 ms before it sounds.
  CHECK(plan.commands_for(note_for(Type::RingAt, 2000000, 72), plays, 0, out) == 2);
  CHECK(out[0].type == Type::MoveAt && out[0].target_steps == 1200 && out[0].v_max_mm_s == 500);
  CHECK(out[1].type == Type::StrikeAt && out[1].t_us == 1988000 && out[1].pulse_us == 30000);
  CHECK(out[1].t_us - out[0].t_us == 124545);
  // The same bottle at once: when the solenoid has recovered. C6 then: after the pulse.
  CHECK(plan.commands_for(note_for(Type::RingAt, 2000001, 72), plays, 0, out) == 1);
  CHECK(out[0].t_us == 1988000 + 60000);
  CHECK(plan.commands_for(note_for(Type::RingAt, 2100000, 84), plays, 0, out) == 2);
  CHECK(out[0].t_us == 2048000 + 30000);
  CHECK(out[1].t_us == out[0].t_us + 507000);  // 196 mm
  // Asked after its time: it leaves now.
  CHECK(plan.commands_for(note_for(Type::RingAt, 3000000, 72), plays, 9000000, out) == 2);
  CHECK(out[0].t_us == 9000000 && out[1].t_us == 9507000);
}

static void test_the_carriage_gets_ready_for_a_note() {
  CarriagePlan plan;
  Command out[CarriagePlan::kMostCommands];
  CHECK(plan.commands_for(note_for(Type::ReadyAt, 1000000, 76), kSlowBottles, 0, out) == 1);
  CHECK(out[0].type == Type::MoveAt && out[0].t_us == 1000000 && out[0].target_steps == 5680);
  CHECK(plan.commands_for(note_for(Type::ReadyAt, 1000000, 76), kSlowBottles, 0, out) == 0);
  CHECK(plan.commands_for(note_for(Type::RingAt, 3000000, 76), kSlowBottles, 0, out) == 1);
  plan.start_anew(5680);  // told to stop, about there: it moves, to stand there exactly
  CHECK(plan.commands_for(note_for(Type::RingAt, 5000000, 76), kSlowBottles, 0, out) == 2);
}

static void test_a_ring_no_bottle_sounds_is_refused() {
  SimHal hal;
  Capture out;
  Instruments instruments(hal, out, kRig);
  instruments.on_message(R"({"type":"ring_at","seq":1,"ch":0,"t_us":9,"pitch":73,"vel":90})", 0);
  CHECK(out.has(R"({"type":"ack","seq":1,"status":"error: no bottle sounds that note"})"));
  CHECK(instruments.queued() == 0);
}

static void test_a_note_after_a_stop_is_played_from_wherever_the_carriage_is() {
  Rig r;
  r.msg(R"({"type":"home","seq":1})");
  r.run_until(1000);
  r.msg(R"({"type":"ring_at","seq":2,"ch":0,"t_us":400000,"pitch":84,"vel":90})");
  while (!r.hal.is_moving()) r.run_until(r.hal.now_us);
  r.run_until(r.hal.now_us + 50000);
  r.msg(R"({"type":"stop","seq":3})");  // on its way
  CHECK(r.hal.position() > 0 && r.hal.position() < 16880 && r.instruments.queued() == 0);
  r.msg(R"({"type":"ring_at","seq":4,"ch":0,"t_us":800000,"pitch":74,"vel":90})");
  r.run_until(900000);
  CHECK(r.strikes() == 1 && r.first_strike()->a == 3440 && !r.out.has("fault"));
}

// A board with no carriage (a lights board) has nothing to home: a song plays at once.
static void test_a_board_with_no_carriage_never_homes() {
  static constexpr Channel kLights[] = {{ChannelKind::LedStrip, 10}};
  SimHal hal;
  Capture out;
  Instruments instruments(hal, out, Channels{kLights, 1});
  CHECK(instruments.homed());
  instruments.start_homing(0);  // as the Player does before a stored song
  CHECK(!instruments.homing() && hal.moves.empty());
}

// Homing empties the queue, note-offs too: the notes sounding are silenced instead.
static void test_homing_silences_the_notes_left_sounding() {
  SimHal hal;
  Capture out;
  Instruments instruments(hal, out, kRig);
  instruments.on_message(R"({"type":"note_at","seq":1,"ch":2,"t_us":0,"midi":0,"pitch":60,"vel":90})", 0);
  instruments.on_message(R"({"type":"note_at","seq":2,"ch":2,"t_us":500000,"midi":0,"pitch":60,"vel":0})", 0);
  run_until(instruments, hal, 100000);
  instruments.on_message(R"({"type":"home","seq":3})", hal.now_us);
  CHECK(midi_count(hal, 0xB0 << 8 | 123) == 1);  // All Notes Off
}

// An e-stop while homing ends the homing: the rig is stopped, not busy for ever.
static void test_an_estop_while_homing_ends_the_homing() {
  SimHal hal;
  hal.set_position(40000);
  Capture out;
  Instruments instruments(hal, out, kRig);
  instruments.on_message(R"({"type":"home","seq":1})", 0);
  run_until(instruments, hal, 200000);
  CHECK(instruments.homing());
  instruments.on_message(R"({"type":"estop","seq":2})", hal.now_us);
  CHECK(!instruments.homing() && instruments.at_rest() && !hal.is_moving());
}

// While the carriage homes, with the Hub silent as it waits, nothing can sound: homing
// silenced the notes, and nothing more plays until it ends.
static void test_nothing_sounds_while_the_carriage_homes() {
  SimHal hal;
  hal.set_position(40000);  // ten seconds from home
  Capture out;
  Instruments instruments(hal, out, kRig);
  instruments.on_message(R"({"type":"note_at","seq":1,"ch":2,"t_us":0,"midi":0,"pitch":60,"vel":90})", 0);
  run_until(instruments, hal, 1000);
  instruments.on_message(R"({"type":"home","seq":2})", hal.now_us);
  instruments.on_message(R"({"type":"note_at","seq":3,"ch":2,"t_us":2000000,"midi":0,"pitch":62,"vel":90})", hal.now_us);
  run_until(instruments, hal, 5000000);  // the Hub silent; the carriage still homing
  CHECK(instruments.homing() && !out.has("WATCHDOG"));
  CHECK(midi_count(hal, 0x90 << 8 | 62) == 0 && midi_count(hal, 0xB0 << 8 | 123) == 1);
}

// The bench test of docs/rig-guide.md, pasted in one go.
static void test_bottles_asked_for_while_the_carriage_homes_ring_once_it_has() {
  SimHal hal;
  hal.set_position(10000);  // seconds from home
  Capture out;
  Instruments instruments(hal, out, kRig);
  for (const char* json : {R"({"type":"home","seq":1})",
                           R"({"type":"ready_at","seq":2,"ch":0,"t_us":0,"pitch":79})",
                           R"({"type":"ring_at","seq":3,"ch":0,"t_us":0,"pitch":79,"vel":90})",
                           R"({"type":"ring_at","seq":4,"ch":0,"t_us":0,"pitch":76,"vel":90})"})
    instruments.on_message(json, 0);
  CHECK(instruments.homing() && instruments.queued() == 3);
  while (!instruments.homed()) {
    instruments.poll(hal.now_us);
    hal.now_us += 100;
  }
  instruments.on_message(R"({"type":"heartbeat","seq":0})", hal.now_us);
  run_until(instruments, hal, hal.now_us + 900000);
  CHECK(!out.has("fault") && hal.events.size() == 2);
  CHECK(hal.events[0].a == bottle_of(kCarriageInstruments[0], 79)->steps);
  CHECK(hal.events[1].a == bottle_of(kCarriageInstruments[0], 76)->steps);

  // What waits leaves room for the move and the strike each asks for.
  instruments.on_message(R"({"type":"home","seq":5})", hal.now_us);
  Command ring;
  CHECK(parse(R"({"type":"ring_at","seq":6,"ch":0,"t_us":0,"pitch":79,"vel":90})", ring));
  size_t taken = 0;
  while (instruments.submit(ring, hal.now_us)) ++taken;
  CHECK(taken == kQueueSize / CarriagePlan::kMostCommands);
}

// The next note's ready_at is when the carriage may leave, a little before the bottle it
// leaves is to sound: planned by time, the carriage would leave without striking it.
static void test_bottles_that_waited_for_homing_are_planned_as_they_came() {
  SimHal hal;
  hal.set_position(2000);
  Capture out;
  Instruments instruments(hal, out, kRig);
  for (const char* json : {R"({"type":"home","seq":1})",
                           R"({"type":"ring_at","seq":2,"ch":0,"t_us":2000000,"pitch":79,"vel":90})",
                           R"({"type":"ready_at","seq":3,"ch":0,"t_us":1998000,"pitch":76})",
                           R"({"type":"ring_at","seq":4,"ch":0,"t_us":2300000,"pitch":76,"vel":90})"})
    instruments.on_message(json, 0);
  for (; hal.now_us <= 2400000; hal.now_us += 100) {
    instruments.keepalive(hal.now_us);
    instruments.poll(hal.now_us);
  }
  CHECK(!out.has("fault") && hal.events.size() == 2 && instruments.stats().late == 0);
  CHECK(hal.events[0].a == bottle_of(kCarriageInstruments[0], 79)->steps);
}

// The loop held (a web answer, a write to flash) past three bottles: those it is too late for
// are skipped, each said, and none is struck in another's place.
static void test_a_loop_held_up_strikes_no_other_bottle() {
  SimHal hal;
  Capture out;
  Instruments instruments(hal, out, kRig);
  for (const char* json : {R"({"type":"home","seq":1})",
                           R"({"type":"ring_at","seq":2,"ch":0,"t_us":1000000,"pitch":72,"vel":90})",
                           R"({"type":"ring_at","seq":3,"ch":0,"t_us":1110000,"pitch":74,"vel":90})",
                           R"({"type":"ring_at","seq":4,"ch":0,"t_us":1220000,"pitch":76,"vel":90})",
                           R"({"type":"ring_at","seq":5,"ch":0,"t_us":1500000,"pitch":76,"vel":90})"})
    instruments.on_message(json, 0);
  auto play_to = [&](int64_t end_us) {
    for (; hal.now_us < end_us; hal.now_us += 50) {
      instruments.keepalive(hal.now_us);
      instruments.poll(hal.now_us);
    }
  };
  play_to(987900);
  hal.now_us += 115000;
  play_to(1600000);
  CHECK(out.has("NOT_ARRIVED"));
  CHECK(hal.events.size() == 2);
  CHECK(hal.events.front().a == bottle_of(kCarriageInstruments[0], 72)->steps);
  CHECK(hal.events.back().a == bottle_of(kCarriageInstruments[0], 76)->steps);
}

static void test_homing_forgets_a_move_waiting_for_the_hammer() {
  SimHal hal;
  Capture out;
  Instruments instruments(hal, out, kRig);
  instruments.on_message(R"({"type":"home","seq":1})", 0);
  run_until(instruments, hal, 1000);
  CHECK(instruments.homed());
  strike_at(instruments, 2000);
  move_at(instruments, 3000, 6400);  // during the pulse
  run_until(instruments, hal, 4000);
  instruments.start_homing(hal.now_us);  // the play button
  run_until(instruments, hal, 100000);
  CHECK(instruments.homed() && hal.position() == 0 && !hal.is_moving() && !out.has("fault"));
}

void test_a_coarser_driver_keeps_the_protocols_count() {
  // A 1/16 driver: the count is the driver's own.
  DriverSteps fine(16);
  CHECK(fine.aim(1234) == 1234 && fine.count(1234) == 1234 && fine.count(-7) == -7);
  CHECK(fine.rate(4000.0f) == 4000.0f);

  // Full steps: 16 counts to a driver step, sent to the nearest one.
  DriverSteps full(1);
  CHECK(divides_the_count(1) && divides_the_count(16) && !divides_the_count(3) && !divides_the_count(32));
  CHECK(full.aim(0) == 0 && full.aim(7) == 0 && full.aim(8) == 1 && full.aim(6400) == 400);
  CHECK(full.aim(-96000) == -6000 && full.aim(-9) == -1 && full.aim(-8) == 0);
  CHECK(full.rate(4000.0f) == 250.0f);

  // On the way the count follows the driver; at the step it was sent to, the count is
  // the one asked for, so the core sees the carriage arrive.
  CHECK(full.aim(6407) == 400);
  CHECK(full.count(399) == 6384 && full.count(400) == 6407 && full.count(401) == 6416);
  // Homing: sent far past home, stopped at the sensor, then set to zero.
  full.aim(-96000);
  CHECK(full.count(-3) == -48);
  CHECK(full.aim(0) == 0 && full.count(0) == 0);
}

// ---- The xylophone demo (duet_xylophone_demo): the song of src/demo_song.h, as the
// xylophone-demo firmware plays it, on the simulated carriage. -------------------------

struct DemoRun : DemoLog {
  SimHal hal;
  Config config = demo_config();
  XylophoneDemo demo{hal, *this, config, DEMO_SONG};
  std::vector<std::string> lines;

  DemoRun() { hal.set_position(4000); }  // away from home, so homing is real
  void line(const char* text) override { lines.emplace_back(text); }
  bool said(const char* text) const {
    return std::any_of(lines.begin(), lines.end(),
                       [&](const std::string& l) { return l.find(text) != std::string::npos; });
  }
  void run_until(int64_t end_us) {
    for (; hal.now_us <= end_us; hal.now_us += 100) demo.poll(hal.now_us);
  }
  void run_until_idle() {
    for (int64_t end = hal.now_us + 60000000; !demo.idle() && hal.now_us < end; hal.now_us += 100)
      demo.poll(hal.now_us);
  }
  static int32_t bar_steps(int bar) {
    return static_cast<int32_t>(
        std::lround((DEMO_SONG.first_bar_mm + bar * DEMO_SONG.bar_spacing_mm) * 80.0f));
  }
};

static void test_the_demo_homes_then_plays_its_song_in_time() {
  DemoRun r;
  r.demo.toggle(0);
  r.run_until_idle();
  CHECK(r.said("homed") && r.said("the sequence is over") && !r.said("FAULT"));
  CHECK(r.hal.moves[0].to < 0);  // first of all, toward the home sensor
  CHECK(r.hal.events.size() == DEMO_SONG.count && r.hal.releases.size() == DEMO_SONG.count);
  int64_t due = r.hal.events[0].t_us;  // the first note sounds once the carriage is there
  for (size_t i = 0; i < DEMO_SONG.count; ++i) {
    const SimEvent& strike = r.hal.events[i];
    CHECK(std::string(strike.kind) == "strike" && strike.a == DemoRun::bar_steps(DEMO_NOTES[i].bar));
    CHECK(strike.t_us >= due && strike.t_us < due + 200);  // each note on its beat
    CHECK(r.hal.releases[i] - strike.t_us >= DEMO_SONG.strike_us);
    CHECK(r.hal.releases[i] - strike.t_us < DEMO_SONG.strike_us + 200);
    due += static_cast<int64_t>(DEMO_NOTES[i].beats * static_cast<float>(DEMO_SONG.beat_us));
  }
  CHECK(!r.hal.is_moving());
}

static void test_the_demo_stops_at_once_when_toggled_again() {
  DemoRun r;
  r.demo.toggle(0);
  while (r.hal.events.empty()) r.demo.poll(r.hal.now_us += 100);  // the first note sounds
  r.demo.toggle(r.hal.now_us);
  CHECK(r.demo.idle() && !r.hal.is_moving() && r.hal.releases.size() == 1);
  size_t moves = r.hal.moves.size();
  r.run_until(r.hal.now_us + 3000000);
  CHECK(r.hal.events.size() == 1 && r.hal.moves.size() == moves && r.said("stopped"));
}

// A note the carriage cannot reach by its beat sounds late; the notes after it keep to
// the beats they were due on.
static void test_a_late_note_in_the_demo_does_not_delay_the_rest() {
  static constexpr DemoNote kNotes[] = {{0, 1}, {4, 1}, {4, 1}, {4, 1}};
  DemoSong song = DEMO_SONG;
  song.notes = kNotes;
  song.count = 4;
  song.beat_us = 600000;  // bar 0 to bar 4 takes longer than this
  struct Quiet : DemoLog {
    void line(const char*) override {}
  } quiet;
  SimHal hal;
  Config config = demo_config();
  XylophoneDemo demo(hal, quiet, config, song);
  demo.toggle(0);
  for (int64_t end = 30000000; !demo.idle() && hal.now_us < end; hal.now_us += 100) demo.poll(hal.now_us);
  CHECK(hal.events.size() == 4);
  int64_t start = hal.events[0].t_us;
  CHECK(hal.events[1].t_us > start + song.beat_us + 100000);  // late
  CHECK(hal.events[3].t_us >= start + 3 * song.beat_us && hal.events[3].t_us < start + 3 * song.beat_us + 200);
}

// The home sensor never sees the carriage: the demo gives up, says why, and is idle.
static void test_the_demo_gives_up_when_homing_finds_no_sensor() {
  DemoRun r;
  r.hal.slip = -1000000;  // the sensor is out of the carriage's reach
  r.demo.toggle(0);
  r.run_until_idle();
  CHECK(r.demo.idle() && r.said("FAULT HOMING_TIMEOUT") && r.said("stopped on a fault"));
  CHECK(!r.hal.is_moving() && r.hal.events.empty());
}

// Homing asked for while the hammer is out: the solenoid lets go before the carriage moves.
static void test_the_demo_never_homes_with_the_hammer_out() {
  DemoRun r;
  r.demo.toggle(0);
  while (r.hal.events.empty()) r.demo.poll(r.hal.now_us += 100);
  size_t moves = r.hal.moves.size();
  r.demo.home_only(r.hal.now_us);
  CHECK(r.hal.releases.size() == 1 && r.hal.moves.size() == moves + 1);
  CHECK(r.hal.releases[0] <= r.hal.moves.back().t_us);
  r.run_until_idle();
  CHECK(r.said("homed") && r.hal.position() == 0 && r.hal.events.size() == 1);
}

// A second play homes afresh: a count that drifted since the first is no fault.
static void test_the_demo_plays_again_after_the_carriage_slipped() {
  DemoRun r;
  r.demo.toggle(0);
  r.run_until_idle();
  r.hal.slip = 300;  // the motor lost steps: the carriage is not where the count has it
  r.demo.toggle(r.hal.now_us);
  r.run_until_idle();
  CHECK(!r.said("FAULT") && r.hal.events.size() == 2 * DEMO_SONG.count);
}

// The microphone ------------------------------------------------------------------

// A rig with a microphone on channel 1, and its ears.
struct HearingRig {
  static constexpr Channel kChannels[] = {{ChannelKind::CarriageStriker, 0, &kCarriageInstruments[0]},
                                          {ChannelKind::Microphone, kHearingRate}};
  SimHal hal;
  Capture out;
  Instruments instruments{hal, out, Channels{kChannels, 2}};
  Hearing ears{kCarriageInstruments[0]};
  explicit HearingRig(double seconds) {
    hal.mic_rate = kHearingRate;
    hal.heard.assign(static_cast<size_t>(seconds * kHearingRate), 0);
    instruments.install_ears(ears);
  }
  void piano(int midi, double at_s) {
    size_t start = static_cast<size_t>(at_s * kHearingRate);
    for (size_t i = 0; i < static_cast<size_t>(kPianoNoteS * kHearingRate) && start + i < hal.heard.size(); ++i)
      hal.heard[start + i] = static_cast<int16_t>(
          hal.heard[start + i] + piano_note(midi, static_cast<float>(i) / kHearingRate) * 32767);
  }
  // A bottle: its partials (bottles-v1: 1, 2, 3), struck and ringing out.
  void bottle(double hz, double at_s) {
    size_t start = static_cast<size_t>(at_s * kHearingRate);
    for (size_t i = 0; start + i < hal.heard.size(); ++i) {
      double t = static_cast<double>(i) / kHearingRate, v = 0;
      for (int k = 1; k <= 3; ++k) v += std::sin(2 * M_PI * hz * k * t) / k;
      v *= 0.25 * std::exp(-t / 0.5) * std::min(1.0, t / 0.001);
      hal.heard[start + i] = static_cast<int16_t>(hal.heard[start + i] + v * 32767);
    }
  }
  void run_until(int64_t end_us) {  // the Hub's heartbeats keep it listening
    for (int64_t t = hal.now_us; t <= end_us; t += 10000) {
      hal.now_us = t;
      instruments.keepalive(t);
      instruments.poll(t);
    }
  }
};

static std::vector<std::string> heard(const Capture& out) {
  std::vector<std::string> notes;
  for (const auto& s : out.sent)
    if (s.find(R"("type":"heard")") != std::string::npos) notes.push_back(s);
  return notes;
}

static void test_listen_and_expect_parse() {
  Command c;
  CHECK(parse(R"({"type":"listen","seq":4,"ch":3,"on":true})", c));
  CHECK(c.type == Type::Listen && c.ch == 3 && c.on);
  CHECK(parse(R"({"type":"listen","seq":5,"ch":3,"on":false})", c) && !c.on);
  CHECK(!parse(R"({"type":"listen","seq":6,"ch":3,"on":1})", c));
  CHECK(!parse(R"({"type":"listen","seq":7,"on":true})", c));
  CHECK(parse(R"({"type":"expect","seq":8,"ch":3,"t_us":5,"pitches":[60, 64,67]})", c));
  CHECK(c.type == Type::Expect && c.t_us == 5 && c.pitch_count == 3 && c.pitches[1] == 64);
  CHECK(!parse(R"({"type":"expect","seq":9,"ch":3,"t_us":5,"pitches":[]})", c));
  CHECK(!parse(R"({"type":"expect","seq":9,"ch":3,"t_us":5,"pitches":[128]})", c));
  CHECK(!parse(R"({"type":"expect","seq":9,"ch":3,"t_us":5,"pitches":[1,2,3,4,5,6,7,8,9,10,11]})", c));
}

static void test_the_rig_tells_the_hub_the_notes_it_hears() {
  HearingRig rig(2.0);
  rig.piano(60, 0.5);
  rig.instruments.on_message(R"({"type":"listen","seq":1,"ch":1,"on":true})", 0);
  CHECK(rig.out.has(R"("seq":1,"status":"ok")") && rig.hal.mic_on);
  rig.instruments.on_message(R"({"type":"expect","seq":2,"ch":1,"t_us":0,"pitches":[60]})", 0);
  CHECK(rig.out.has(R"("seq":2,"status":"ok")"));
  rig.run_until(2000000);
  std::vector<std::string> notes = heard(rig.out);
  CHECK(notes.size() == 2);  // named at its attack, and the note waited for
  bool named = false, expected = false;
  for (const auto& n : notes) {
    named = named || (n.find(R"("ch":1,"t_us":50)") != std::string::npos &&
                      n.find(R"("pitch":60)") != std::string::npos &&
                      n.find(R"("expected":false)") != std::string::npos);
    expected = expected || (n.find(R"("pitch":60,"vel":0,"expected":true)") != std::string::npos);
  }
  CHECK(named && expected);
}

static void test_the_rig_stops_listening_when_asked_or_the_hub_is_gone() {
  HearingRig rig(0.1);
  rig.instruments.on_message(R"({"type":"listen","seq":1,"ch":1,"on":true})", 0);
  rig.instruments.on_message(R"({"type":"listen","seq":2,"ch":1,"on":false})", 0);
  CHECK(!rig.instruments.listening() && !rig.hal.mic_on);
  rig.instruments.on_message(R"({"type":"expect","seq":3,"ch":1,"t_us":0,"pitches":[60]})", 0);
  CHECK(rig.out.has(R"("seq":3,"status":"error: not listening")"));
  rig.instruments.on_message(R"({"type":"listen","seq":4,"ch":1,"on":true})", 0);
  rig.hal.now_us = 2000000;
  rig.instruments.poll(2000000);  // nothing from the Hub for longer than the watchdog
  CHECK(!rig.instruments.listening());
  rig.instruments.on_message(R"({"type":"listen","seq":5,"ch":1,"on":true})", 2000000);
  rig.instruments.forget_answers();  // another Hub connects: it has not asked
  CHECK(!rig.instruments.listening());
}

static void test_a_bottle_the_hub_tells_of_is_not_the_pianist() {
  // The piano's own board, apart from the xylophone's: it hears the bottles but does not
  // strike them, so the Hub tells it when each sounds.
  for (bool told : {false, true}) {
    HearingRig rig(2.0);
    rig.bottle(523.25, 0.5);  // C5, the first bottle
    rig.instruments.on_message(R"({"type":"listen","seq":1,"ch":1,"on":true})", 0);
    if (told) {
      rig.instruments.on_message(R"({"type":"bottle","seq":2,"ch":1,"t_us":500000,"pitch":72})", 0);
      CHECK(rig.out.has(R"("seq":2,"status":"ok")"));
    }
    rig.run_until(2000000);
    CHECK(heard(rig.out).size() == (told ? 0u : 1u));
  }
}

static void test_a_note_no_bottle_sounds_is_refused() {
  HearingRig rig(0.1);
  rig.instruments.on_message(R"({"type":"listen","seq":1,"ch":1,"on":true})", 0);
  rig.instruments.on_message(R"({"type":"bottle","seq":2,"ch":1,"t_us":5,"pitch":20})", 0);
  CHECK(rig.out.has(R"("seq":2,"status":"error: no bottle sounds that note")"));
}

static void test_a_bottle_is_ignored_while_not_listening() {
  HearingRig rig(0.1);
  Command c;
  CHECK(parse(R"({"type":"bottle","seq":1,"ch":1,"t_us":5,"pitch":72})", c));
  CHECK(c.type == Type::Bottle && c.t_us == 5 && c.pitch == 72);
  CHECK(!parse(R"({"type":"bottle","seq":1,"ch":1,"t_us":5,"pitch":128})", c));
  rig.instruments.on_message(R"({"type":"bottle","seq":1,"ch":1,"t_us":5,"pitch":72})", 0);
  CHECK(rig.out.has(R"("seq":1,"status":"ok")"));
  rig.instruments.on_message(R"({"type":"bottle","seq":2,"ch":0,"t_us":5,"pitch":72})", 0);
  CHECK(rig.out.has(R"("seq":2,"status":"error: no such channel")"));
}

// The samples in a sound message's "pcm": base64 of 16-bit little-endian.
static std::vector<int16_t> pcm(const std::string& msg) {
  static const std::string digits =
      "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
  size_t from = msg.find(R"("pcm":")") + 7;
  std::string text = msg.substr(from, msg.find('"', from) - from);
  std::vector<uint8_t> bytes;
  for (size_t i = 0; i + 3 < text.size(); i += 4) {
    uint32_t v = 0;
    for (size_t k = 0; k < 4; ++k)
      v = v << 6 | (text[i + k] == '=' ? 0 : static_cast<uint32_t>(digits.find(text[i + k])));
    bytes.push_back(static_cast<uint8_t>(v >> 16));
    if (text[i + 2] != '=') bytes.push_back(static_cast<uint8_t>(v >> 8));
    if (text[i + 3] != '=') bytes.push_back(static_cast<uint8_t>(v));
  }
  std::vector<int16_t> samples;
  for (size_t i = 0; i + 1 < bytes.size(); i += 2)
    samples.push_back(static_cast<int16_t>(bytes[i] | bytes[i + 1] << 8));
  return samples;
}

static void test_the_hub_can_hear_the_sound_itself() {
  HearingRig rig(0.1);
  for (size_t i = 0; i < rig.hal.heard.size(); ++i)
    rig.hal.heard[i] = static_cast<int16_t>(i * 37 - 30000);  // every byte value, both signs
  rig.instruments.on_message(R"({"type":"listen","seq":1,"ch":1,"on":true,"sound":true})", 0);
  CHECK(rig.out.has(R"("seq":1,"status":"ok")") && rig.hal.mic_on);
  rig.instruments.on_message(R"({"type":"expect","seq":2,"ch":1,"t_us":0,"pitches":[60]})", 0);
  CHECK(rig.out.has(R"("seq":2,"status":"error: not listening")"));  // the ears do not listen
  rig.run_until(100000);
  std::vector<int16_t> sent;
  size_t frames = 0;
  for (const auto& m : rig.out.sent) {
    if (m.find(R"("type":"sound")") == std::string::npos) continue;
    char at[48];
    std::snprintf(at, sizeof at, R"("ch":1,"t_us":%lld,)",
                  static_cast<long long>(sent.size() * 1000000 / kHearingRate));
    CHECK(m.find(at) != std::string::npos);  // each frame says when its first sample was heard
    std::vector<int16_t> samples = pcm(m);
    CHECK(!samples.empty() && samples.size() <= kSoundSamples);
    sent.insert(sent.end(), samples.begin(), samples.end());
    ++frames;
  }
  CHECK(frames > 1 && sent.size() == rig.hal.heard.size());
  CHECK(std::equal(sent.begin(), sent.end(), rig.hal.heard.begin()));
  CHECK(heard(rig.out).empty());
  rig.instruments.on_message(R"({"type":"listen","seq":3,"ch":1,"on":true})", 100000);
  rig.instruments.on_message(R"({"type":"expect","seq":4,"ch":1,"t_us":0,"pitches":[60]})", 100000);
  CHECK(rig.out.has(R"("seq":4,"status":"ok")"));  // the ears again
  Command c;
  CHECK(parse(R"({"type":"listen","seq":5,"ch":1,"on":true})", c) && !c.sound);
  CHECK(!parse(R"({"type":"listen","seq":5,"ch":1,"on":true,"sound":1})", c));
}

static void test_the_sound_is_refused_on_a_slow_link() {
  HearingRig rig(0.1);
  rig.out.fast = false;  // a serial port: too slow for the sound
  rig.instruments.on_message(R"({"type":"listen","seq":1,"ch":1,"on":true,"sound":true})", 0);
  CHECK(rig.out.has(R"("seq":1,"status":"error: the sound needs a WebSocket")") && !rig.hal.mic_on);
  rig.instruments.on_message(R"({"type":"listen","seq":2,"ch":1,"on":true})", 0);
  CHECK(rig.out.has(R"("seq":2,"status":"ok")") && rig.hal.mic_on);  // the notes need little
}

static void test_listening_is_refused_without_a_microphone() {
  SimHal hal;
  Capture out;
  Instruments rig(hal, out, BOARD_CHANNELS);  // rig.h, built without DUET_MICROPHONE
  rig.on_message(R"({"type":"listen","seq":1,"ch":3,"on":true})", 0);
  CHECK(out.has(R"("seq":1,"status":"error: no microphone wired")"));
  rig.on_message(R"({"type":"listen","seq":2,"ch":1,"on":true})", 0);
  CHECK(out.has(R"("seq":2,"status":"error: no such channel")"));
  CHECK(!rig.listening());
}

static void test_a_timed_command_for_the_microphone_channel_is_refused() {
  HearingRig rig(0.1);
  rig.instruments.on_message(R"({"type":"ring_at","seq":1,"ch":1,"t_us":9,"pitch":72,"vel":90})", 0);
  CHECK(rig.out.has(R"("seq":1,"status":"error: no such channel")"));
}

int main() {
  test_parse();
  test_the_carriage_finds_its_bottles();
  test_the_carriage_goes_no_further_than_its_last_bottle();
  test_finding_the_bottles_ends_when_stopped_or_held_up();
  test_the_two_runs_along_the_rail_must_agree();
  test_found_bottles_are_saved_and_played_by();
  test_a_coarser_driver_keeps_the_protocols_count();
  test_the_led_strip_alone();
  test_a_light_is_shown_by_the_piano_as_it_is_set_up();
  test_a_light_that_cannot_be_read_is_refused();
  test_the_calibration_lights_each_c_the_strip_reaches();
  test_a_narrower_keyboard_lights_narrower_keys();
  test_every_key_lights_as_many_leds_as_the_others_of_its_colour();
  test_the_nudge_reaches_as_far_as_the_strip_is_long();
  test_the_white_key_width_round_trips_through_the_api();
  test_midi_out_alone();
  test_the_carriage_and_striker_alone();
  test_a_fault_stops_the_hardware_before_it_is_sent();
  test_a_note_asked_too_late_sounds_as_soon_as_it_can();
  test_the_carriage_gets_ready_for_a_note();
  test_a_ring_no_bottle_sounds_is_refused();
  test_a_note_after_a_stop_is_played_from_wherever_the_carriage_is();
  test_a_board_with_no_carriage_never_homes();
  test_homing_silences_the_notes_left_sounding();
  test_an_estop_while_homing_ends_the_homing();
  test_nothing_sounds_while_the_carriage_homes();
  test_queue_orders_by_time();
  test_a_bottle_rings_at_its_time();
  test_the_carriage_moves_as_the_stepper_driver_moves_it();
  test_homing_finds_the_sensor_when_a_stepper_would();
  test_leds_outside_the_strip_are_refused();
  test_a_repeated_command_runs_once();
  test_a_stored_plan_that_fails_is_a_counted_fault();
  test_lost_steps_are_found();
  test_strike_before_arrival_is_refused();
  test_the_distance_sensor_refuses_a_strike_off_a_bottle();
  test_a_strike_before_the_sensor_reads_again_is_not_judged();
  test_a_silent_distance_sensor_is_reported_once();
  test_a_move_waits_for_the_solenoid_to_let_go();
  test_a_command_at_the_earliest_time_runs_late_without_overflow();
  test_safety_rules();
  test_duty_cycle_limit();
  test_duty_cannot_be_bypassed_with_short_pulses();
  test_greeting_hello_then_channels_and_oversize_is_rejected();
  test_time_ping();
  test_commands_must_name_a_channel_of_their_kind();
  test_every_command_answers_as_pinned();
  test_midi_notes_play_and_are_silenced_when_the_hub_goes_quiet();
  test_midi_notes_off_and_estop_and_boards_without_midi();
  test_upload_then_play_from_memory();
  test_a_plan_keeps_its_title();
  test_a_key_is_never_read_from_inside_a_value();
  test_a_bad_plan_is_refused_whole();
  test_a_stalled_upload_is_dropped();
  test_the_button_plays_the_next_plan_and_stops();
  test_stop_clears_what_the_hub_queued();
  test_a_slow_carriage_plays_from_memory_in_time();
  test_a_dense_song_plays_from_memory_to_its_end();
  test_a_song_too_fast_for_the_carriage_is_told_once();
  test_bottles_asked_for_while_the_carriage_homes_ring_once_it_has();
  test_bottles_that_waited_for_homing_are_planned_as_they_came();
  test_a_loop_held_up_strikes_no_other_bottle();
  test_homing_forgets_a_move_waiting_for_the_hammer();
  test_playing_from_memory_keeps_the_rig_safe();
  test_the_api_reports_the_device_and_plays_its_setlist();
  test_requests_are_routed_alike_on_every_transport();
  test_the_api_refuses_unknown_paths_and_wrong_methods();
  test_every_route_answers_as_pinned();
  test_the_api_stores_a_plan_file();
  test_a_plan_for_another_board_is_refused_saying_why();
  test_the_api_refuses_a_bad_plan_file_whole();
  test_the_api_plans_a_midi_file_with_orchestrator_lite_installed();
  test_json_objects_of_strings_and_lists();
  test_the_piano_is_set_up_and_calibrated_through_the_api();
  test_settings_are_saved_and_the_password_never_leaves();
  test_a_pin_guards_changes();
  test_only_the_rigs_own_page_uses_the_api();
  test_the_board_rejoins_its_wifi();
  test_the_board_does_not_try_while_a_phone_is_on_its_setup_network();
  test_a_failed_join_says_why();
  test_bad_settings_are_refused_and_nothing_is_saved();
  test_midi_running_status_and_note_on_releases();
  test_midi_truncated_or_malformed_is_refused();
  test_midi_tracks_by_mean_pitch();
  test_midi_named_tracks_win_over_pitch();
  test_midi_one_track_is_split_by_skyline();
  test_midi_warns_of_what_a_score_cannot_hold();
  test_lite_counts_in_then_plays_in_time_order();
  test_lite_gives_the_carriage_time_for_the_first_note();
  test_lite_folds_notes_onto_bottles();
  test_lite_moves_a_too_fast_note_to_the_next_grid_point();
  test_lite_drops_a_note_it_cannot_reach();
  test_lite_drops_strikes_over_the_duty_limit();
  test_lite_slows_down_rather_than_drop_many_notes();
  test_lite_plans_as_pinned();
  test_lite_lights_the_keys_at_both_ends_of_the_keyboard();
  test_lite_plans_only_the_parts_the_board_plays();
  test_lite_refuses_what_the_rig_cannot_store_or_play();
  test_the_demo_homes_then_plays_its_song_in_time();
  test_the_demo_stops_at_once_when_toggled_again();
  test_a_late_note_in_the_demo_does_not_delay_the_rest();
  test_the_demo_gives_up_when_homing_finds_no_sensor();
  test_the_demo_never_homes_with_the_hammer_out();
  test_the_demo_plays_again_after_the_carriage_slipped();
  test_listen_and_expect_parse();
  test_the_rig_tells_the_hub_the_notes_it_hears();
  test_the_rig_stops_listening_when_asked_or_the_hub_is_gone();
  test_a_bottle_the_hub_tells_of_is_not_the_pianist();
  test_a_bottle_is_ignored_while_not_listening();
  test_a_note_no_bottle_sounds_is_refused();
  test_the_hub_can_hear_the_sound_itself();
  test_the_sound_is_refused_on_a_slow_link();
  test_listening_is_refused_without_a_microphone();
  test_a_timed_command_for_the_microphone_channel_is_refused();
  test_the_rig_dials_a_server_with_its_key();
  test_where_the_rig_dials();
  if (failures) {
    std::printf("%d check(s) failed\n", failures);
    return 1;
  }
  std::printf("firmware core: all checks passed\n");
  return 0;
}
