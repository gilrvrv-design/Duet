// Runs the firmware core against the simulated hardware for a stream of messages, so
// the Hub's tests can check that firmware and Hub agree (the conformance tests,
// tests/conformance/test_firmware.py).
//
// stdin:  one JSON message per line
// stdout: one JSON event per line ({"event":"strike","t_us":..,"position":..} and so on)
//
// Messages are delivered `lookahead_us` before their own time, like the conductor does,
// and a heartbeat arrives every `heartbeat_us`, like the Hub's DeviceGateway sends.
//
// --midi <file>: the duet the core makes of a MIDI file, as one JSON object (or
// {"error": reason}, exit status 1), for tests/conformance/test_midi_reader.py.
//
// --replay <start_steps> <carriage> [midi]: a performance, with or without the Hub, on the
// carriage instrument of that id. stdin: one line
// per thing that happened, after the time it did ("<arrival_us> <json>" for a message,
// "<t_us> press" for the play button); the carriage stands at start_steps before it is
// homed. With a MIDI file, the rig's own planner stores its plan in slot 0 first. stdout: what the core and its simulated hardware did, with times:
// the carriage every 10 ms, each move, strike and release, LED frame, MIDI message,
// fault, refusal and homing, for the Hub's animated view (duet.rig_sim.firmware).
//
// --hear <file>: what the rig's ears hear in a recording (16-bit samples at kHearingRate,
// little-endian), fed in blocks of 512 as the microphone reads them, from time 0. stdin:
// what the rig does meanwhile, one JSON line each, in time order: {"at_us":..,
// "strike_steps":..} (a strike at the carriage's position) or {"at_us":..,"expect":[..],
// "since_us":..}, each before the first block from its time on. stdout: each note heard,
// {"t_us":..,"pitch":..,"vel":..,"expected":..}, for tests/conformance/test_hearing.py.
//
// --plan <file> [instrument]: the plan Orchestrator Lite makes of a MIDI file for the rig (its
// carriage instrument, rig.h's PROFILE_ID unless named, and its KEYBOARD_ID), one command per
// line (or {"error": reason}, exit status 1), for tests/conformance/test_orchestrator_lite.py.
#include <algorithm>
#include <cinttypes>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <iterator>
#include <string>
#include <vector>

#include "duet_instruments.hpp"
#include "duet_setlist.hpp"
#include "duet_features.hpp"
#include "duet_hearing.hpp"
#include "duet_json.hpp"
#include "duet_midi.hpp"
#include "duet_plan.hpp"
#include "duet_player.hpp"
#include "rig_orchestrator.h"
#include "duet_sim_hal.hpp"
#include "duet_instrument_data.hpp"  // generated from the Hub's instrument files
#include "rig.h"

using namespace duet;

// The rig's channels, exactly as every board has them (src/rig.h).
static constexpr const Channels& kRig = BOARD_CHANNELS;

struct Print : Sink {
  void send(const char* json) override {
    if (std::string(json).find("\"fault\"") != std::string::npos ||
        std::string(json).find("\"status\":\"error") != std::string::npos)
      std::printf("{\"event\":\"fault\",\"message\":%s}\n", json);
  }
};

static constexpr int kRigInstrument = instrument_index(kCarriageInstruments, PROFILE_ID);
static_assert(kRigInstrument >= 0, "rig.h's PROFILE_ID names no carriage instrument");
static constexpr int kPiano = instrument_index(kKeyboardInstruments, KEYBOARD_ID);
static_assert(kPiano >= 0, "the rig's keyboard is not among the instruments");

static int refuse(const std::string& why) {
  std::printf("{\"error\":%s}\n", json_string(why).c_str());
  return 1;
}

static bool read_file(const char* path, MidiScore& score, std::string& why) {
  std::ifstream file(path, std::ios::binary);
  std::vector<uint8_t> bytes((std::istreambuf_iterator<char>(file)), {});
  return read_midi(bytes.data(), bytes.size(), score, why);
}

static int print_midi(const char* path) {
  MidiScore score;
  std::string why;
  if (!read_file(path, score, why)) return refuse(why);
  // %.17g: every double reads back exactly.
  std::printf("{\"tempo_bpm\":%.17g,\"time_signature\":[%d,%d],\"warnings\":[", score.tempo_bpm,
              score.beats_per_bar, score.beat_unit);
  for (size_t i = 0; i < score.warnings.size(); ++i)
    std::printf("%s%s", i ? "," : "", json_string(score.warnings[i]).c_str());
  std::printf("],\"events\":[");
  for (size_t i = 0; i < score.events.size(); ++i) {
    const ScoreEvent& e = score.events[i];
    std::printf("%s{\"part\":\"%s\",\"bar\":%d,\"beat\":%.17g,\"dur\":%.17g,\"pitch\":%d,"
                "\"vel\":%d}",
                i ? "," : "", part_name(e.part), static_cast<int>(e.bar), e.beat, e.dur, e.pitch,
                e.vel);
  }
  std::printf("]}\n");
  return 0;
}

struct PrintLines : PlanSink {
  void line(const char* json) override { std::printf("%s\n", json); }
};

static int print_plan(const char* path, const char* instrument) {
  int robot = instrument_index(kCarriageInstruments, instrument);
  if (robot < 0) return refuse(std::string("no carriage instrument ") + instrument);
  MidiScore score;
  std::string why;
  PrintLines out;
  const KeyboardInstrument& piano = kKeyboardInstruments[kPiano];
  if (!read_file(path, score, why) ||
      !plan_song(score, kCarriageInstruments[robot], piano, kRig, out, why))
    return refuse(why);
  return 0;
}

// Faults, with the time they happened.
struct PrintTimed : Sink {
  const int64_t& now_us;
  explicit PrintTimed(const int64_t& now) : now_us(now) {}
  void send(const char* json) override {
    std::string text(json);
    if (text.find("\"fault\"") != std::string::npos)
      std::printf("{\"event\":\"fault\",\"t_us\":%" PRId64 ",\"message\":%s}\n", now_us, json);
    else if (text.find("\"status\":\"error") != std::string::npos)
      std::printf("{\"event\":\"refused\",\"t_us\":%" PRId64 ",\"message\":%s}\n", now_us, json);
  }
};

// A performance replayed on the core, through the player as on the device: messages
// from the Hub at the moments they arrived, "press" for the play button, and, with a
// MIDI file, the plan the rig's own planner (Orchestrator Lite) makes of it, stored in
// slot 0 before anything else happens.
static int replay(int32_t start_steps, const char* midi_path) {
  std::vector<std::pair<int64_t, std::string>> inbox;  // (arrival, message or "press")
  std::string line;
  int64_t end = 0;
  while (std::getline(std::cin, line)) {
    size_t space = line.find(' ');
    if (line.empty() || space == std::string::npos) continue;
    int64_t at = std::atoll(line.c_str());
    std::string json = line.substr(space + 1);
    Command c;
    parse(json.c_str(), c);
    end = std::max(end, c.timed() ? std::max(at, c.t_us) : at);
    inbox.emplace_back(at, json);
  }
  if (inbox.empty()) return 0;
  std::stable_sort(inbox.begin(), inbox.end(),
                   [](auto& a, auto& b) { return a.first < b.first; });
  const int64_t start = inbox.front().first, heartbeat = 250000, sample = 10000;
  const int64_t last = end + 2 * 3600 * 1000000LL;  // a stored plan lasts at most an hour
  SimHal hal;
  hal.set_position(start_steps);
  hal.now_us = start;
  PrintTimed out(hal.now_us);
  Instruments instruments(hal, out, kRig);
  MemorySetlist setlist;
  Player player(instruments, setlist, out, Identity{"duet-sim", "native", PROFILE_ID, 0, kRig});
  if (midi_path) {
    std::ifstream file(midi_path, std::ios::binary);
    std::vector<uint8_t> midi((std::istreambuf_iterator<char>(file)), {});
    Response r = rig_orchestrator(player, kKeyboardInstruments[kPiano]).plan_midi(midi, "", 0);
    std::printf("{\"event\":\"planned\",\"status\":%d,\"answer\":%s}\n", r.status, r.body.c_str());
  }
  bool live = std::any_of(inbox.begin(), inbox.end(), [](auto& m) { return m.second != "press"; });
  size_t next = 0;
  bool homed = false;
  for (; hal.now_us <= end + 2000000 || (player.playing() && hal.now_us < last);
       hal.now_us += 50) {
    for (; next < inbox.size() && inbox[next].first <= hal.now_us; ++next) {
      if (inbox[next].second == "press")
        player.button(hal.now_us);
      else
        player.on_message(inbox[next].second.c_str(), hal.now_us);
    }
    if (live && (hal.now_us - start) % heartbeat == 0)
      player.on_message("{\"type\":\"heartbeat\",\"seq\":0}", hal.now_us);  // the Hub's
    player.poll(hal.now_us);
    if (instruments.homed() != homed) {
      homed = instruments.homed();
      std::printf("{\"event\":\"%s\",\"t_us\":%" PRId64 "}\n", homed ? "homed" : "unhomed",
                  hal.now_us);
    }
    if ((hal.now_us - start) % sample == 0)
      std::printf("{\"event\":\"carriage\",\"t_us\":%" PRId64 ",\"steps\":%d,\"home\":%s}\n",
                  hal.now_us, hal.position(), hal.home_sensor() ? "true" : "false");
  }
  for (const SimMove& m : hal.moves)
    std::printf("{\"event\":\"move\",\"t_us\":%" PRId64 ",\"from\":%d,\"to\":%d,\"speed\":%.9g,"
                "\"accel\":%.9g}\n",
                m.t_us, m.from, m.to, m.speed, m.accel);
  for (int64_t t : hal.releases) std::printf("{\"event\":\"release\",\"t_us\":%" PRId64 "}\n", t);
  for (const SimEvent& e : hal.events) {
    if (e.kind[0] == 's')
      std::printf("{\"event\":\"strike\",\"t_us\":%" PRId64 ",\"position\":%d}\n", e.t_us, e.a);
    else if (e.kind[0] == 'l')
      std::printf("{\"event\":\"led\",\"t_us\":%" PRId64 ",\"first\":%d,\"count\":%d,"
                  "\"rgb\":[%u,%u,%u]}\n",
                  e.t_us, e.a, e.b, e.rgb >> 16, (e.rgb >> 8) & 0xFF, e.rgb & 0xFF);
    else if (e.kind[0] == 'c')
      std::printf("{\"event\":\"clear\",\"t_us\":%" PRId64 "}\n", e.t_us);
    else if (e.kind[0] == 'm')
      std::printf("{\"event\":\"midi\",\"t_us\":%" PRId64 ",\"status\":%d,\"data1\":%d,"
                  "\"data2\":%d}\n",
                  e.t_us, e.a >> 8, e.a & 0xFF, e.b);
  }
  const Stats& s = instruments.stats();
  std::printf("{\"event\":\"stats\",\"executed\":%u,\"late\":%u,\"faults\":%u}\n", s.executed,
              s.late, s.faults);
  return 0;
}

struct PrintHeard : HeardSink {
  void heard(const Heard& n) override {
    std::printf("{\"t_us\":%" PRId64 ",\"pitch\":%d,\"vel\":%d,\"expected\":%s}\n", n.t_us,
                n.pitch, n.vel, n.expected ? "true" : "false");
  }
};

static int64_t number_at(const std::string& line, const char* key) {
  const char* p = find_key(line.c_str(), key);
  return p ? std::strtoll(p, nullptr, 10) : -1;
}

static int hear(const char* path) {
  std::ifstream in(path, std::ios::binary);
  std::vector<char> bytes((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
  std::vector<int16_t> audio(bytes.size() / 2);
  for (size_t i = 0; i < audio.size(); ++i)
    audio[i] = static_cast<int16_t>(static_cast<uint8_t>(bytes[2 * i]) | static_cast<uint8_t>(bytes[2 * i + 1]) << 8);
  std::vector<std::string> events;
  for (std::string line; std::getline(std::cin, line);) events.push_back(line);
  static PrintHeard out;
  static Hearing ears(kCarriageInstruments[kRigInstrument]);  // large: not on the stack
  ears.start();
  size_t next = 0;
  constexpr size_t kBlock = 512;
  static_assert(kBlock <= Hearing::kMaxFeed, "the ears' ring holds one feed");
  for (size_t start = 0; start < audio.size(); start += kBlock) {
    int64_t t0 = std::llround(static_cast<double>(start) / kHearingRate * 1e6);
    for (; next < events.size() && number_at(events[next], "at_us") <= t0; ++next) {
      const std::string& e = events[next];
      if (find_key(e.c_str(), "strike_steps")) {
        ears.bottle_struck(number_at(e, "at_us"), static_cast<int32_t>(number_at(e, "strike_steps")));
        continue;
      }
      uint8_t pitches[kMaxExpected];
      size_t n = 0;
      for (const char* p = find_key(e.c_str(), "expect") + 1; *p != ']'; ++n) {
        char* end = nullptr;
        pitches[n] = static_cast<uint8_t>(std::strtol(p, &end, 10));
        p = *end == ',' ? end + 1 : end;
      }
      ears.expect(pitches, n, number_at(e, "since_us"), out);
    }
    ears.feed(audio.data() + start, std::min(kBlock, audio.size() - start), t0, out);
  }
  return 0;
}

int main(int argc, char** argv) {
  if (argc > 2 && std::string(argv[1]) == "--hear") return hear(argv[2]);
  if (argc > 3 && std::string(argv[1]) == "--replay")
    return play_as(argv[3]) ? replay(std::atoi(argv[2]), argc > 4 ? argv[4] : nullptr)
                            : refuse(std::string("no carriage instrument ") + argv[3]);
  if (argc > 2 && std::string(argv[1]) == "--midi") return print_midi(argv[2]);
  if (argc > 2 && std::string(argv[1]) == "--plan")
    return print_plan(argv[2], argc > 3 ? argv[3] : PROFILE_ID);
  if (argc > 1 && std::string(argv[1]) == "--channels") {  // the rig's channels and limits
    char buf[kMaxMessage + 1];
    for (size_t ch = 0; ch < kRig.count; ++ch) {
      write_channel(buf, sizeof buf, static_cast<int>(ch), kRig.items[ch], Config{});
      std::printf("%s\n", buf);
    }
    return 0;
  }
  if (argc > 1 && std::string(argv[1]) == "--constants") {  // what the Hub mirrors
    std::printf(
        "{\"protocol\":%d,\"max_message\":%zu,\"max_title\":%zu,\"setlist_slots\":%d,"
        "\"max_plan_lines\":%d,\"max_plan_us\":%lld,\"duty_slots\":%zu,\"watchdog_us\":%lld,"
        "\"homing_speed_steps_s\":%d,\"homing_accel_steps_s2\":%.0f,\"homing_timeout_us\":%lld,"
        "\"play_lead_us\":%lld,\"play_lookahead_us\":%lld,\"max_leds\":%d,"
        "\"white_key_mm\":[%g,%g]}\n",
        kProtocol, kMaxMessage, kMaxTitle, kSetlistSlots, static_cast<int>(kMaxPlanLines),
        static_cast<long long>(kMaxPlanUs), kDutySlots, static_cast<long long>(Config{}.watchdog_us),
        static_cast<int>(Config{}.homing_speed_steps_s),
        static_cast<double>(Config{}.homing_accel_steps_s2),
        static_cast<long long>(Config{}.homing_timeout_us), static_cast<long long>(kPlayLeadUs),
        static_cast<long long>(kPlayLookaheadUs), static_cast<int>(kMaxLeds),
        static_cast<double>(kMinWhiteKeyMm), static_cast<double>(kMaxWhiteKeyMm));
    return 0;
  }
  if (argc > 1 && std::string(argv[1]) == "--features") {  // every feature it knows
    for (const FeatureName& f : kFeatureNames) std::printf("%s\n", f.name);
    return 0;
  }
  int64_t lookahead = argc > 1 ? std::atoll(argv[1]) : 500000;
  int64_t heartbeat = argc > 2 ? std::atoll(argv[2]) : 250000;  // 0 = no heartbeats
  std::vector<std::pair<int64_t, std::string>> inbox;
  std::string line;
  int64_t first = INT64_MAX, last = 0;
  while (std::getline(std::cin, line)) {
    if (line.empty()) continue;
    Command c;
    parse(line.c_str(), c);
    int64_t t = c.timed() ? c.t_us : 0;
    if (c.timed()) {
      first = std::min(first, c.t_us);
      last = std::max(last, c.t_us);
    }
    inbox.emplace_back(t, line);
  }
  if (inbox.empty()) return 0;
  int64_t start = first == INT64_MAX ? 0 : first - lookahead - 1000;
  for (auto& m : inbox) m.first = m.first ? std::max(start, m.first - lookahead) : start;
  std::stable_sort(inbox.begin(), inbox.end(),
                   [](auto& a, auto& b) { return a.first < b.first; });

  SimHal hal;
  Print out;
  Instruments instruments(hal, out, kRig);
  MemorySetlist setlist;
  Player player(instruments, setlist, out, Identity{"duet-sim", "native", PROFILE_ID, 0, kRig});
  size_t next = 0;
  for (hal.now_us = start; hal.now_us <= last + 1000000; hal.now_us += 50) {
    while (next < inbox.size() && inbox[next].first <= hal.now_us)
      player.on_message(inbox[next++].second.c_str(), hal.now_us);
    if (heartbeat > 0 && (hal.now_us - start) % heartbeat == 0)
      player.on_message("{\"type\":\"heartbeat\",\"seq\":0}", hal.now_us);
    player.poll(hal.now_us);
  }
  for (auto& e : hal.events) {
    if (e.kind[0] == 's')
      std::printf("{\"event\":\"strike\",\"t_us\":%" PRId64 ",\"position\":%d}\n", e.t_us, e.a);
    else if (e.kind[0] == 'l')
      std::printf("{\"event\":\"led\",\"t_us\":%" PRId64 ",\"first\":%d,\"count\":%d}\n", e.t_us,
                  e.a, e.b);
    else if (e.kind[0] == 'c')
      std::printf("{\"event\":\"clear\",\"t_us\":%" PRId64 "}\n", e.t_us);
  }
  const Stats& s = instruments.stats();
  std::printf("{\"event\":\"stats\",\"executed\":%u,\"late\":%u,\"faults\":%u}\n", s.executed,
              s.late, s.faults);
  return 0;
}
