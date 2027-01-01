// Wire messages (spec §5.10 FR-D3), as flat JSON objects, one per WebSocket frame or
// serial line. Times are microseconds on the device's own clock: the Hub converts.
#pragma once
#include <cstddef>
#include <cstdint>

#include "duet_channels.hpp"
#include "duet_lights.hpp"

namespace duet {

// Longest message either side may send, in bytes (the Hub checks this too:
// duet.protocol.MAX_MESSAGE_BYTES).
constexpr size_t kMaxMessage = 255;
// 9: the piano's keys and their width; 8: the LED strip's setup; 7: the microphone and listen; 6: the upload
// message is plan
constexpr int kProtocol = 9;

// Who the device is, for hello. `features` is a set of duet::Feature bits.
struct Identity {
  const char* device_id;
  const char* board;
  const char* profile;
  uint32_t features;
  Channels channels;
};

struct Config;

enum class Type : uint8_t {
  Invalid,
  Home,
  MoveAt,
  StrikeAt,
  LedFrameAt,
  LightAt,  // a key's light, or the whole strip's, on or out: the strip knows the LEDs
  NoteAt,  // a MIDI note on (vel > 0) or off (vel 0)
  Estop,
  TimePing,
  Heartbeat,  // proof of life from the Hub; keeps the watchdog quiet, never acked
  Plan,       // the next `lines` timed commands are a plan to store in `slot`
  Play,       // play the plan stored in `slot` from memory
  Stop,       // stop playing from memory
  Greet,      // say hello again: how a Hub starts a conversation on a serial link
  Describe,   // tell the Hub the carriage's speeds and positions
  Listen,     // tell the Hub the notes the microphone on channel `ch` hears (`on`), or stop
  Expect,     // wait mode: listen for `pitches`, pressed at `t_us` or later
  Bottle,     // a bottle another board strikes sounds `pitch` at `t_us`: not the pianist
};

constexpr size_t kMaxPitches = 10;  // in an expect message: one note for each finger

struct Command {
  // Widest fields first, so no padding: the rig's queue holds hundreds of these.
  int64_t seq = 0;
  int64_t t_us = 0;
  int64_t t1 = 0;
  int32_t ch = 0;  // timed commands: the channel that plays it
  int32_t target_steps = 0;
  float v_max_mm_s = 0;
  float a_max_mm_s2 = 0;
  int32_t pulse_us = 0;
  int32_t first = 0;
  int32_t count = 0;
  int32_t slot = 0;   // plan, play
  int32_t lines = 0;  // plan
  Type type = Type::Invalid;
  uint8_t rgb[3] = {0, 0, 0};
  uint8_t midi = 0;   // note_at: MIDI channel 0-15
  uint8_t pitch = 0;  // note_at, bottle, light_at (its key): 0-127
  uint8_t vel = 0;    // note_at: 0-127; 0 is note off
  bool on = false;    // listen, light_at
  bool sound = false; // listen: send the Hub the sound, not the notes
  uint8_t pitches[kMaxPitches] = {};  // expect
  uint8_t pitch_count = 0;
  Light light = Light::Play;  // light_at

  bool timed() const {
    return type == Type::MoveAt || type == Type::StrikeAt || type == Type::LedFrameAt ||
           type == Type::LightAt || type == Type::NoteAt;
  }
  ChannelKind channel_kind() const {  // timed commands only
    bool strip = type == Type::LedFrameAt || type == Type::LightAt;
    return strip                  ? ChannelKind::LedStrip
           : type == Type::NoteAt ? ChannelKind::MidiOut
                                  : ChannelKind::CarriageStriker;
  }
};

// Parse one message. Returns false (and type Invalid) if it is not a known message.
bool parse(const char* json, Command& out);

// Writers return the number of characters written (snprintf semantics).
// On connect the device sends hello (who it is, how many channels), then one channel
// message per channel. A carriage channel carries the safety limits it enforces, which
// the Hub checks against the instrument it plans with.
int write_hello(char* buf, size_t n, const Identity& id);
int write_channel(char* buf, size_t n, int ch, const Channel& channel, const Config& cfg);
// The carriage's own numbers, which the Hub fits songs to: the answer to describe.
int write_carriage(char* buf, size_t n, int ch, const CarriageInstrument& plays);

// The greeting a device sends when a Hub connects: hello, then each of its channels.
// ``emit(json, ch)`` gets each message in turn; ``ch`` is -1 for hello.
template <class Emit>
void write_greeting(const Identity& id, const Config& cfg, Emit emit) {
  char buf[kMaxMessage + 1];
  write_hello(buf, sizeof buf, id);
  emit(buf, -1);
  for (size_t ch = 0; ch < id.channels.count; ++ch) {
    write_channel(buf, sizeof buf, static_cast<int>(ch), id.channels.items[ch], cfg);
    emit(buf, static_cast<int>(ch));
  }
}
// The timed commands, as a plan's lines have them (Orchestrator Lite's plans; the Hub's
// are duet.protocol's), with the keys in the Hub's order. The speeds are JSON numbers as
// the Hub writes them ("250.0").
int write_move_at(char* buf, size_t n, int64_t seq, int64_t t_us, int32_t target_steps,
                  const char* v_max_mm_s, const char* a_max_mm_s2, int ch);
int write_strike_at(char* buf, size_t n, int64_t seq, int64_t t_us, int32_t pulse_us, int ch);
int write_led_frame_at(char* buf, size_t n, int64_t seq, int64_t t_us, int32_t first,
                       int32_t count, const uint8_t (&rgb)[3], int ch);
int write_ack(char* buf, size_t n, int64_t seq, const char* status);
int write_pong(char* buf, size_t n, int64_t seq, int64_t t1, int64_t t2, int64_t t3);
int write_fault(char* buf, size_t n, const char* code, const char* detail);
int write_telemetry(char* buf, size_t n, bool homed, int32_t position, size_t queued);
int write_heard(char* buf, size_t n, int ch, int64_t t_us, int pitch, int vel, bool expected);
constexpr size_t kSoundSamples = 256;  // in a sound message: 11.6 ms at 22 050 a second
constexpr size_t base64_size(size_t bytes) { return (bytes + 2) / 3 * 4; }
// The longest sound message, without its terminator: kSoundSamples samples, base64.
constexpr size_t kSoundMessage = 96 + base64_size(2 * kSoundSamples);
// -1 if the message does not fit in `n` bytes.
int write_sound(char* buf, size_t n, int ch, int64_t t_us, const int16_t* samples, size_t count);

}  // namespace duet
