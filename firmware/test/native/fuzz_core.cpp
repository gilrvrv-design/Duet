// Fuzzing the core's untrusted inputs: protocol messages from a Hub, requests to the device
// API, plan files, MIDI files and settings. Valid examples are mutated (bytes flipped,
// cut, repeated, spliced, numbers made huge or negative) and fed to the core, which runs
// under AddressSanitizer and UndefinedBehaviorSanitizer. Beyond not crashing, the rig must
// keep its safety rules whatever it is sent:
//   - it strikes only when homed and with the carriage at rest;
//   - once homed, the carriage stays within 0 .. travel;
//   - nothing strikes after an emergency stop;
//   - the command queue never overflows.
//
// `fuzz_core [iterations]` runs a fixed, seeded number of cases (make test runs it);
// `fuzz_core <file>...` replays inputs libFuzzer saved (crash-..., or a corpus file).
// Built with clang's -fsanitize=fuzzer (make fuzz), the same targets run under libFuzzer
// for as long as wanted.
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <iterator>
#include <cstring>
#include <string>
#include <vector>

#include "duet_features.hpp"
#include "duet_instrument_data.hpp"
#include "duet_json.hpp"
#include "duet_midi.hpp"
#include "duet_orchestrator_lite.hpp"
#include "duet_panel.hpp"
#include "duet_player.hpp"
#include "duet_settings.hpp"
#include "duet_setlist.hpp"
#include "duet_sim_hal.hpp"
#include "rig.h"

using namespace duet;

namespace {

using Bytes = std::vector<uint8_t>;

[[noreturn]] void broken(const char* rule) {
  std::fprintf(stderr, "fuzz: the rig broke a rule: %s\n", rule);
  std::abort();
}

struct Quiet : Sink {
  void send(const char*) override {}
};

// One rig, as a board builds it, with Orchestrator Lite installed.
struct Rig {
  SimHal hal;
  Quiet out;
  Instruments instruments{hal, out, BOARD_CHANNELS};
  MemorySetlist store;
  Player player{instruments, store, out,
                Identity{"duet-rig-1", "fuzz", "bottles-v1", kPlayButton, BOARD_CHANNELS}};
  MemorySettingsStore settings;
  Panel panel{player, settings};
  OrchestratorLite lite{player,
                        kCarriageInstruments[instrument_index(kCarriageInstruments, "bottles-v1")],
                        kKeyboardInstruments[instrument_index(kKeyboardInstruments, "piano-88")]};
  size_t strikes_seen = 0;
  bool was_estopped = false;

  Rig() { panel.install_orchestrator(lite); }

  // Time passes; then the safety rules are checked.
  void advance(int64_t us) {
    for (int64_t end = hal.now_us + us; hal.now_us < end; hal.now_us += 250) {
      player.poll(hal.now_us);
      check();
    }
  }

  void check() {
    size_t strikes = 0;
    for (const SimEvent& e : hal.events) strikes += e.kind[0] == 's';
    if (strikes > strikes_seen) {
      if (!instruments.homed()) broken("a strike while not homed");
      if (hal.is_moving()) broken("a strike while the carriage moves");
      if (was_estopped) broken("a strike after an emergency stop");
      strikes_seen = strikes;
    }
    if (instruments.homed() && !instruments.homing() &&
        (hal.position() < 0 || hal.position() > instruments.config().travel_steps))
      broken("the carriage outside its travel");
    if (instruments.queued() > kQueueSize) broken("the queue overflowed");
    was_estopped = was_estopped || instruments.estopped();
  }
};

// A small, seeded random source (xorshift64*), so every run is the same.
struct Random {
  uint64_t state;
  uint64_t next() {
    state ^= state >> 12;
    state ^= state << 25;
    state ^= state >> 27;
    return state * 2685821657736338717ULL;
  }
  size_t below(size_t n) { return n ? static_cast<size_t>(next() % n) : 0; }
};

const char* const kInteresting[] = {
    "0", "-1", "1", "255", "256", "65535", "2147483647", "-2147483648", "4294967296",
    "9223372036854775807", "-9223372036854775808", "99999999999999999999", "1e309", "-0",
    "0.5", "NaN", "\"\"", "null", "[]", "{}", "\"\\u0000\"", "\"\\ud83c\"",
};

// One mutation of ``in``, using ``other`` for splices.
Bytes mutate(const Bytes& in, const Bytes& other, Random& rnd) {
  Bytes out = in;
  int rounds = 1 + static_cast<int>(rnd.below(4));
  for (int r = 0; r < rounds; ++r) {
    size_t at = rnd.below(out.size() + 1);
    switch (rnd.below(7)) {
      case 0:  // flip a bit
        if (!out.empty()) out[rnd.below(out.size())] ^= static_cast<uint8_t>(1u << rnd.below(8));
        break;
      case 1:  // set a byte
        if (!out.empty()) out[rnd.below(out.size())] = static_cast<uint8_t>(rnd.next());
        break;
      case 2:  // cut
        out.resize(rnd.below(out.size() + 1));
        break;
      case 3: {  // delete a run
        size_t n = rnd.below(16);
        if (at < out.size()) out.erase(out.begin() + at, out.begin() + std::min(out.size(), at + n));
        break;
      }
      case 4: {  // repeat a run
        if (out.empty()) break;
        size_t from = rnd.below(out.size()), n = 1 + rnd.below(32);
        Bytes run(out.begin() + from, out.begin() + std::min(out.size(), from + n));
        out.insert(out.begin() + std::min(at, out.size()), run.begin(), run.end());
        break;
      }
      case 5: {  // splice from another example
        if (other.empty()) break;
        size_t from = rnd.below(other.size());
        out.insert(out.begin() + std::min(at, out.size()), other.begin() + from, other.end());
        break;
      }
      default: {  // a number or value at the edges
        const char* v = kInteresting[rnd.below(sizeof kInteresting / sizeof *kInteresting)];
        out.insert(out.begin() + std::min(at, out.size()), v, v + std::strlen(v));
        break;
      }
    }
  }
  return out;
}

std::string text(const Bytes& b) { return std::string(b.begin(), b.end()); }
Bytes bytes(const std::string& s) { return Bytes(s.begin(), s.end()); }

// Protocol messages, as a Hub (or anyone on the link) sends them.
const char* const kMessages[] = {
    R"({"type":"home","seq":1})",
    R"({"type":"move_at","seq":2,"ch":0,"t_us":20000,"target_steps":6400,"v_max_mm_s":500.0,"a_max_mm_s2":5000.0})",
    R"({"type":"strike_at","seq":3,"ch":0,"t_us":600000,"pulse_us":20000})",
    R"({"type":"led_frame_at","seq":4,"ch":1,"t_us":600000,"first":93,"count":2,"rgb":[255,255,255]})",
    R"({"type":"light_at","seq":4,"ch":1,"t_us":600000,"light":"play","on":true,"key":60})",
    R"({"type":"light_at","seq":4,"ch":1,"t_us":610000,"light":"finish","on":false})",
    R"({"type":"note_at","seq":5,"ch":2,"t_us":700000,"midi":0,"pitch":60,"vel":90})",
    R"({"type":"time_ping","seq":6,"t1":42})",
    R"({"type":"heartbeat","seq":0})",
    R"({"type":"plan","seq":7,"slot":2,"lines":2,"title":"Fuzz"})",
    R"({"type":"play","seq":8,"slot":2})",
    R"({"type":"stop","seq":9})",
    R"({"type":"greet","seq":0})",
    R"({"type":"describe","seq":0})",
    R"({"type":"estop","seq":0})",
    R"({"type":"listen","seq":10,"ch":3,"on":true})",
    R"({"type":"listen","seq":13,"ch":3,"on":true,"sound":true})",
    R"({"type":"expect","seq":11,"ch":3,"t_us":5000,"pitches":[60,64,67]})",
    R"({"type":"bottle","seq":12,"ch":3,"t_us":6000,"pitch":72})",
};
constexpr size_t kMessageCount = sizeof kMessages / sizeof *kMessages;

// A stream of messages, some mutated, with time passing between them.
void fuzz_link(const uint8_t* data, size_t size) {
  Rig rig;
  Random rnd{0x9E3779B97F4A7C15ULL ^ size};
  for (size_t i = 0; i < size; ++i) rnd.state = rnd.state * 31 + data[i];
  for (int i = 0; i < 40; ++i) {
    Bytes msg = bytes(kMessages[rnd.below(kMessageCount)]);
    if (rnd.below(3) == 0)
      msg = mutate(msg, bytes(kMessages[rnd.below(kMessageCount)]), rnd);
    if (msg.size() > kMaxMessage) {
      rig.player.on_oversize(rig.hal.now_us);
    } else {
      rig.player.on_message(text(msg).c_str(), rig.hal.now_us);
    }
    rig.check();
    rig.advance(static_cast<int64_t>(rnd.below(60000)));
  }
  rig.advance(2000000);
}

// The page's requests: settings, plan files (streamed in random pieces), MIDI files,
// play, stop and the e-stop.
const char* const kPaths[] = {
    "/api/info", "/api/setlist", "/api/settings", "/api/stop", "/api/estop",
    "/api/setlist/1/play", "/api/setlist/1", "/api/setlist/9", "/api/nowhere", "/api/setlist/-1",
    "/api/bottles", "/api/bottles/find", "/api/piano", "/api/piano/calibrate", "/api/piano/lights-off", "/api/piano/keys",
};
const char* const kMethods[] = {"GET", "POST", "PUT", "DELETE", ""};

std::string plan_file() {
  return std::string(R"({"title":"Fuzz"})") + "\n" + kMessages[1] + "\n" + kMessages[2] + "\n" +
         kMessages[3] + "\n";
}

Bytes midi_file() {  // two tracks: C5 D5 E5 over C3
  Bytes melody, bass;
  for (uint8_t p : {72, 74, 76}) melody.insert(melody.end(), {0x00, 0x90, p, 80, 0x83, 0x60, 0x80, p, 0});
  bass.insert(bass.end(), {0x00, 0x91, 48, 70, 0x83, 0x60, 0x81, 48, 0});
  Bytes out = {'M', 'T', 'h', 'd', 0, 0, 0, 6, 0, 1, 0, 2, 0x01, 0xE0};
  for (Bytes body : {melody, bass}) {
    body.insert(body.end(), {0x00, 0xFF, 0x2F, 0x00});
    uint32_t n = static_cast<uint32_t>(body.size());
    out.insert(out.end(), {'M', 'T', 'r', 'k', static_cast<uint8_t>(n >> 24),
                           static_cast<uint8_t>(n >> 16), static_cast<uint8_t>(n >> 8),
                           static_cast<uint8_t>(n)});
    out.insert(out.end(), body.begin(), body.end());
  }
  return out;
}

void upload(Rig& rig, const char* path, const Bytes& body, const std::string& pin, Random& rnd) {
  Response r = rig.panel.begin_upload(path, "Fuzz", Caller{pin, "", ""}, rig.hal.now_us);
  if (r.status != 200) return;
  for (size_t at = 0; at < body.size();) {
    size_t n = 1 + rnd.below(64);
    n = std::min(n, body.size() - at);
    rig.panel.upload_data(reinterpret_cast<const char*>(body.data() + at), n);
    at += n;
  }
  if (rnd.below(8) == 0) rig.panel.abort_upload();
  else rig.panel.end_upload();
}

void fuzz_panel(const uint8_t* data, size_t size) {
  Rig rig;
  Random rnd{0xD1B54A32D192ED03ULL ^ size};
  for (size_t i = 0; i < size; ++i) rnd.state = rnd.state * 131 + data[i];
  const std::string settings = R"({"wifi_ssid":"home","servers":["http://a"],"pin":"2468"})";
  std::string pin = rnd.below(2) ? "2468" : "";
  for (int i = 0; i < 25; ++i) {
    switch (rnd.below(4)) {
      case 0:
        upload(rig, rnd.below(2) ? "/api/setlist/1" : "/api/setlist/3/midi",
               mutate(rnd.below(2) ? bytes(plan_file()) : midi_file(), midi_file(), rnd), pin,
               rnd);
        break;
      case 1:
        rig.panel.handle("POST", "/api/settings",
                         text(mutate(bytes(settings), bytes(settings), rnd)).c_str(),
                         Caller{pin, "", ""},
                         rig.hal.now_us);
        break;
      default: {
        Bytes body = rnd.below(2) ? Bytes{} : mutate(bytes(settings), Bytes{}, rnd);
        rig.panel.handle(kMethods[rnd.below(5)], kPaths[rnd.below(std::size(kPaths))], text(body).c_str(),
                         Caller{rnd.below(4) ? pin : "0000", "", ""}, rig.hal.now_us);
      }
    }
    rig.check();
    rig.advance(static_cast<int64_t>(rnd.below(200000)));
  }
}

// MIDI files straight into the reader (the panel path above also plans them).
void fuzz_midi(const uint8_t* data, size_t size) {
  MidiScore score;
  std::string why;
  read_midi(data, size, score, why);
}

// Settings and other JSON objects.
void fuzz_json(const uint8_t* data, size_t size) {
  std::string s(reinterpret_cast<const char*>(data), size);
  JsonObject o;
  if (read_object(s.c_str(), o)) {
    Settings next{o.strings["wifi_ssid"], o.strings["wifi_password"], o.lists["servers"],
                  o.strings["pin"], o.strings["dial"], o.strings["dial_key"], {}, {}};
    settings_problem(next);
    if (!settings_problem(next) && !next.dial.empty()) dial_target(next.dial);
  }
  Command c;
  parse(s.c_str(), c);
}

void fuzz_one(const uint8_t* data, size_t size) {
  if (size == 0) return;
  switch (data[0] % 4) {
    case 0: fuzz_link(data + 1, size - 1); break;
    case 1: fuzz_panel(data + 1, size - 1); break;
    case 2: fuzz_midi(data + 1, size - 1); break;
    default: fuzz_json(data + 1, size - 1); break;
  }
}

}  // namespace

#ifdef DUET_LIBFUZZER
extern "C" int LLVMFuzzerTestOneInput(const uint8_t* data, size_t size) {
  fuzz_one(data, size);
  return 0;
}
#else
Bytes read_file(const char* path) {
  Bytes data;
  if (FILE* f = std::fopen(path, "rb")) {
    for (int c; (c = std::fgetc(f)) != EOF;) data.push_back(static_cast<uint8_t>(c));
    std::fclose(f);
  }
  return data;
}

int main(int argc, char** argv) {
  if (argc > 1 && std::strspn(argv[1], "0123456789") != std::strlen(argv[1])) {
    for (int i = 1; i < argc; ++i) {
      Bytes input = read_file(argv[i]);
      fuzz_one(input.data(), input.size());
      std::printf("fuzz: %s kept every rule\n", argv[i]);
    }
    return 0;
  }
  int iterations = argc > 1 ? std::atoi(argv[1]) : 400;
  Random rnd{20261129};
  const Bytes seeds[] = {bytes(kMessages[2]), bytes(plan_file()), midi_file(),
                         bytes(R"({"wifi_ssid":"home","servers":[],"pin":"1234"})")};
  for (int i = 0; i < iterations; ++i) {
    for (uint8_t target = 0; target < 4; ++target) {
      Bytes input = mutate(seeds[target], seeds[rnd.below(4)], rnd);
      for (int extra = 0; extra < 3; ++extra) input.push_back(static_cast<uint8_t>(rnd.next()));
      input.insert(input.begin(), target);
      fuzz_one(input.data(), input.size());
    }
  }
  std::printf("fuzz: %d cases on each of 4 targets, every rule kept\n", iterations);
  return 0;
}
#endif
