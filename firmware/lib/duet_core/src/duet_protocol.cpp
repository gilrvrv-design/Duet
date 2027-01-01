#include "duet_protocol.hpp"

#include "duet_config.hpp"
#include "duet_json.hpp"
#include "duet_features.hpp"
#include "duet_instrument_table.hpp"

#include <cinttypes>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace duet {
namespace {

bool get_int(const char* json, const char* key, int64_t& out) {
  const char* p = find_key(json, key);
  if (!p) return false;
  char* end = nullptr;
  long long v = std::strtoll(p, &end, 10);
  if (end == p) return false;
  out = v;
  return true;
}

bool get_float(const char* json, const char* key, float& out) {
  const char* p = find_key(json, key);
  if (!p) return false;
  char* end = nullptr;
  float v = std::strtof(p, &end);
  if (end == p) return false;
  out = v;
  return true;
}

// Whether the JSON string at `p` (its opening quote) is `text`.
bool text_is(const char* p, const char* text) {
  size_t len = std::strlen(text);
  return std::strncmp(p + 1, text, len) == 0 && p[1 + len] == '"';
}

bool type_is(const char* json, const char* name) {
  const char* p = find_key(json, "type");
  return p && *p == '"' && text_is(p, name);
}

// A whole number within [lo, hi].
bool get_in(const char* json, const char* key, int64_t lo, int64_t hi, int64_t& out) {
  return get_int(json, key, out) && out >= lo && out <= hi;
}

bool get_i32(const char* json, const char* key, int32_t& out) {
  int64_t v = 0;
  if (!get_in(json, key, INT32_MIN, INT32_MAX, v)) return false;
  out = static_cast<int32_t>(v);
  return true;
}

bool get_u8(const char* json, const char* key, int64_t hi, uint8_t& out) {
  int64_t v = 0;
  if (!get_in(json, key, 0, hi, v)) return false;
  out = static_cast<uint8_t>(v);
  return true;
}

bool get_bool(const char* json, const char* key, bool& out) {
  const char* p = find_key(json, key);
  if (!p) return false;
  if (std::strncmp(p, "true", 4) == 0) return out = true;
  out = false;
  return std::strncmp(p, "false", 5) == 0;
}

// A timed command: its channel and its time.
bool timed(const char* json, Command& c) {
  return get_i32(json, "ch", c.ch) && get_int(json, "t_us", c.t_us);
}

bool rgb(const char* json, uint8_t (&out)[3]) {
  const char* p = find_key(json, "rgb");
  if (!p || *p != '[') return false;
  ++p;
  for (uint8_t& c : out) {
    char* end = nullptr;
    long v = std::strtol(p, &end, 10);
    if (end == p || v < 0 || v > 255) return false;
    c = static_cast<uint8_t>(v);
    p = end;
    while (*p == ',' || *p == ' ') ++p;
  }
  return true;
}

bool no_fields(const char*, Command&) { return true; }

bool plan(const char* j, Command& c) {
  return get_i32(j, "slot", c.slot) && get_i32(j, "lines", c.lines);
}

bool play(const char* j, Command& c) { return get_i32(j, "slot", c.slot); }

bool time_ping(const char* j, Command& c) { return get_int(j, "t1", c.t1); }

bool listen(const char* j, Command& c) {
  bool sound_given = find_key(j, "sound") != nullptr;  // optional: the notes, by default
  return get_i32(j, "ch", c.ch) && get_bool(j, "on", c.on) &&
         (!sound_given || get_bool(j, "sound", c.sound));
}

// 1 to kMaxPitches notes, each 0-127: [60,64,67]
bool pitches(const char* json, Command& c) {
  const char* p = find_key(json, "pitches");
  if (!p || *p != '[') return false;
  ++p;
  while (*p == ' ') ++p;
  while (*p != ']') {
    char* end = nullptr;
    long v = std::strtol(p, &end, 10);
    if (end == p || v < 0 || v > 127 || c.pitch_count == kMaxPitches) return false;
    c.pitches[c.pitch_count++] = static_cast<uint8_t>(v);
    p = end;
    while (*p == ' ') ++p;
    if (*p == ',') ++p;
    else if (*p != ']') return false;
    while (*p == ' ') ++p;
  }
  return c.pitch_count > 0;
}

bool expect(const char* j, Command& c) { return timed(j, c) && pitches(j, c); }

bool bottle(const char* j, Command& c) { return timed(j, c) && get_u8(j, "pitch", 127, c.pitch); }

bool move_at(const char* j, Command& c) {
  return timed(j, c) && get_i32(j, "target_steps", c.target_steps) &&
         get_float(j, "v_max_mm_s", c.v_max_mm_s) && get_float(j, "a_max_mm_s2", c.a_max_mm_s2);
}

bool strike_at(const char* j, Command& c) {
  return timed(j, c) && get_i32(j, "pulse_us", c.pulse_us);
}

bool note_at(const char* j, Command& c) {
  return timed(j, c) && get_u8(j, "midi", 15, c.midi) && get_u8(j, "pitch", 127, c.pitch) &&
         get_u8(j, "vel", 127, c.vel);
}

bool led_frame_at(const char* j, Command& c) {
  return timed(j, c) && get_i32(j, "first", c.first) && get_i32(j, "count", c.count) &&
         rgb(j, c.rgb);
}

bool light_at(const char* j, Command& c) {
  const char* p = find_key(j, "light");
  if (!p || *p != '"') return false;
  for (const LightKind& kind : kLights) {
    if (!text_is(p, kind.name)) continue;
    c.light = kind.light;
    return timed(j, c) && get_bool(j, "on", c.on) &&
           (!kind.of_a_key || get_u8(j, "key", 127, c.pitch));
  }
  return false;
}

struct Kind {
  const char* name;
  Type type;
  bool (*fields)(const char* json, Command& out);
};

constexpr Kind KINDS[] = {
    {"home", Type::Home, no_fields},
    {"heartbeat", Type::Heartbeat, no_fields},
    {"estop", Type::Estop, no_fields},
    {"stop", Type::Stop, no_fields},
    {"greet", Type::Greet, no_fields},
    {"describe", Type::Describe, no_fields},
    {"plan", Type::Plan, plan},
    {"play", Type::Play, play},
    {"time_ping", Type::TimePing, time_ping},
    {"listen", Type::Listen, listen},
    {"expect", Type::Expect, expect},
    {"bottle", Type::Bottle, bottle},
    {"move_at", Type::MoveAt, move_at},
    {"strike_at", Type::StrikeAt, strike_at},
    {"note_at", Type::NoteAt, note_at},
    {"led_frame_at", Type::LedFrameAt, led_frame_at},
    {"light_at", Type::LightAt, light_at},
};

}  // namespace

bool parse(const char* json, Command& out) {
  out = Command{};
  get_int(json, "seq", out.seq);
  for (const Kind& kind : KINDS) {
    if (!type_is(json, kind.name)) continue;
    out.type = kind.type;
    return kind.fields(json, out);
  }
  return false;
}

int write_hello(char* buf, size_t n, const Identity& id) {
  char features[kFeaturesJsonMax] = "";  // every name fits: see duet_features.hpp
  size_t used = 0;
  for (const FeatureName& f : kFeatureNames) {
    if (!(id.features & f.feature)) continue;
    used += std::snprintf(features + used, sizeof features - used, "%s\"%s\"",
                          used ? "," : "", f.name);
  }
  return std::snprintf(buf, n,
                       "{\"type\":\"hello\",\"seq\":0,\"protocol\":%d,\"device_id\":\"%s\","
                       "\"board\":\"%s\",\"profile\":\"%s\",\"features\":[%s],\"channels\":%u}",
                       kProtocol, id.device_id, id.board, id.profile, features,
                       static_cast<unsigned>(id.channels.count));
}

int write_channel(char* buf, size_t n, int ch, const Channel& channel, const Config& cfg) {
  if (channel.kind == ChannelKind::CarriageStriker) {
    return std::snprintf(buf, n,
                         "{\"type\":\"channel\",\"seq\":0,\"ch\":%d,\"kind\":\"%s\","
                         "\"count\":%u,\"steps_per_mm\":%.3f,\"travel_steps\":%d,\"duty_limit\":%.3f,"
                         "\"duty_window_us\":%lld,\"max_pulse_us\":%d}",
                         ch, kind_name(channel.kind),
                         static_cast<unsigned>(channel.plays ? channel.plays->note_count : 0),
                         static_cast<double>(cfg.steps_per_mm),
                         static_cast<int>(cfg.travel_steps), static_cast<double>(cfg.duty_limit),
                         static_cast<long long>(cfg.duty_window_us),
                         static_cast<int>(cfg.max_pulse_us));
  }
  if (channel.kind == ChannelKind::LedStrip) {  // the strip as the piano's setup has it
    const PianoSetup& p = cfg.piano;
    return std::snprintf(buf, n,
                         "{\"type\":\"channel\",\"seq\":0,\"ch\":%d,\"kind\":\"%s\","
                         "\"count\":%d,\"strip_key\":%d,\"nudge_mm\":%g,\"leds_per_m\":%g,"
                         "\"white_key_mm\":%g,\"low\":%d,\"high\":%d,\"lights\":true}",
                         ch, kind_name(channel.kind), static_cast<int>(p.leds), p.strip_key,
                         static_cast<double>(p.nudge_mm), static_cast<double>(p.leds_per_m),
                         static_cast<double>(p.white_key_mm), p.low, p.high);
  }
  return std::snprintf(buf, n,
                       "{\"type\":\"channel\",\"seq\":0,\"ch\":%d,\"kind\":\"%s\","
                       "\"count\":%d}",
                       ch, kind_name(channel.kind), static_cast<int>(channel.count));
}

int write_carriage(char* buf, size_t n, int ch, const CarriageInstrument& plays) {
  int used = std::snprintf(buf, n,
                           "{\"type\":\"carriage\",\"seq\":0,\"ch\":%d,\"v_max_mm_s\":%g,"
                           "\"a_max_mm_s2\":%g,\"settle_ms\":%g,\"recovery_ms\":%g,"
                           "\"latency_ms\":%g,\"positions\":[",
                           ch, plays.v_max_mm_s, plays.a_max_mm_s2, plays.settle_ms,
                           plays.recovery_ms, plays.latency_ms);
  for (size_t i = 0; i < plays.note_count; ++i)
    used += std::snprintf(buf + used, n - used, "%s%" PRId32, i ? "," : "", plays.notes[i].steps);
  return used + std::snprintf(buf + used, n - used, "]}");
}

int write_move_at(char* buf, size_t n, int64_t seq, int64_t t_us, int32_t target_steps,
                  const char* v_max_mm_s, const char* a_max_mm_s2, int ch) {
  return std::snprintf(buf, n,
                       "{\"type\":\"move_at\",\"seq\":%" PRId64 ",\"t_us\":%" PRId64
                       ",\"target_steps\":%" PRId32 ",\"v_max_mm_s\":%s,\"a_max_mm_s2\":%s,"
                       "\"ch\":%d}",
                       seq, t_us, target_steps, v_max_mm_s, a_max_mm_s2, ch);
}

int write_strike_at(char* buf, size_t n, int64_t seq, int64_t t_us, int32_t pulse_us, int ch) {
  return std::snprintf(buf, n,
                       "{\"type\":\"strike_at\",\"seq\":%" PRId64 ",\"t_us\":%" PRId64
                       ",\"pulse_us\":%" PRId32 ",\"ch\":%d}",
                       seq, t_us, pulse_us, ch);
}

int write_led_frame_at(char* buf, size_t n, int64_t seq, int64_t t_us, int32_t first,
                       int32_t count, const uint8_t (&rgb)[3], int ch) {
  return std::snprintf(buf, n,
                       "{\"type\":\"led_frame_at\",\"seq\":%" PRId64 ",\"t_us\":%" PRId64
                       ",\"first\":%" PRId32 ",\"count\":%" PRId32
                       ",\"rgb\":[%d,%d,%d],\"ch\":%d}",
                       seq, t_us, first, count, rgb[0], rgb[1], rgb[2], ch);
}

int write_ack(char* buf, size_t n, int64_t seq, const char* status) {
  return std::snprintf(buf, n, "{\"type\":\"ack\",\"seq\":%" PRId64 ",\"status\":\"%s\"}", seq,
                       status);
}

int write_pong(char* buf, size_t n, int64_t seq, int64_t t1, int64_t t2, int64_t t3) {
  return std::snprintf(buf, n,
                       "{\"type\":\"time_pong\",\"seq\":%" PRId64 ",\"t1\":%" PRId64
                       ",\"t2\":%" PRId64 ",\"t3\":%" PRId64 "}",
                       seq, t1, t2, t3);
}

int write_fault(char* buf, size_t n, const char* code, const char* detail) {
  return std::snprintf(buf, n,
                       "{\"type\":\"fault\",\"seq\":0,\"code\":\"%s\",\"detail\":\"%s\"}", code,
                       detail);
}

int write_heard(char* buf, size_t n, int ch, int64_t t_us, int pitch, int vel, bool expected) {
  return std::snprintf(buf, n,
                       "{\"type\":\"heard\",\"seq\":0,\"ch\":%d,\"t_us\":%" PRId64
                       ",\"pitch\":%d,\"vel\":%d,\"expected\":%s}",
                       ch, t_us, pitch, vel, expected ? "true" : "false");
}

// The samples, 16-bit little-endian, as base64 from `out` on: past its end.
static char* base64_encode(const int16_t* samples, size_t count, char* out) {
  static constexpr char kDigits[] =
      "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
  size_t bytes = 2 * count;
  auto byte = [&](size_t i) -> uint32_t {
    auto v = static_cast<uint16_t>(samples[i / 2]);
    return i % 2 ? v >> 8 : v & 0xff;
  };
  for (size_t i = 0; i < bytes; i += 3) {
    uint32_t v = byte(i) << 16 | (i + 1 < bytes ? byte(i + 1) << 8 : 0) | (i + 2 < bytes ? byte(i + 2) : 0);
    *out++ = kDigits[v >> 18 & 63];
    *out++ = kDigits[v >> 12 & 63];
    *out++ = i + 1 < bytes ? kDigits[v >> 6 & 63] : '=';
    *out++ = i + 2 < bytes ? kDigits[v & 63] : '=';
  }
  return out;
}

int write_sound(char* buf, size_t n, int ch, int64_t t_us, const int16_t* samples, size_t count) {
  int at = std::snprintf(buf, n, "{\"type\":\"sound\",\"seq\":0,\"ch\":%d,\"t_us\":%" PRId64 ",\"pcm\":\"", ch, t_us);
  if (at < 0 || static_cast<size_t>(at) + base64_size(2 * count) + 3 > n) return -1;  // "}\0
  char* out = base64_encode(samples, count, buf + at);
  *out++ = '"';
  *out++ = '}';
  *out = '\0';
  return static_cast<int>(out - buf);
}

int write_telemetry(char* buf, size_t n, bool homed, int32_t position, size_t queued) {
  return std::snprintf(buf, n,
                       "{\"type\":\"telemetry\",\"seq\":0,\"homed\":%s,\"position\":%d,"
                       "\"queued\":%u}",
                       homed ? "true" : "false", static_cast<int>(position),
                       static_cast<unsigned>(queued));
}

}  // namespace duet
