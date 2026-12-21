// What a board can drive or hear, one channel each: a carriage with a striker, an LED
// strip, MIDI out, a microphone.
// The board lists its channels (board.h); the device describes them on connect; every
// timed command names its channel, and a command for a channel that does not exist or
// is of the wrong kind is refused.
#pragma once
#include <cstddef>
#include <cstdint>

namespace duet {

enum class ChannelKind : uint8_t {
  CarriageStriker,  // move_at, strike_at
  LedStrip,         // led_frame_at
  MidiOut,          // note_at: a MIDI out port (31250 baud), e.g. to a digital piano
  Microphone,       // listen: the rig's ears by the piano; sound to the Hub (duet_microphone)
};
constexpr size_t kPlayedKinds = 3;  // the kinds a timed command plays on: all but the microphone

struct Channel {
  ChannelKind kind;
  int32_t count;  // LED strip: number of LEDs; microphone: samples per second, 0 for none
                  // wired; otherwise 0
};

struct Channels {
  const Channel* items;
  size_t count;

  bool has(int32_t ch, ChannelKind kind) const {
    return ch >= 0 && static_cast<size_t>(ch) < count && items[ch].kind == kind;
  }
  int first(ChannelKind kind) const {  // the first channel of this kind, or -1
    for (size_t i = 0; i < count; ++i)
      if (items[i].kind == kind) return static_cast<int>(i);
    return -1;
  }
  bool any(ChannelKind kind) const { return first(kind) >= 0; }
};

constexpr const char* kind_name(ChannelKind kind) {
  return kind == ChannelKind::CarriageStriker ? "carriage_striker"
         : kind == ChannelKind::LedStrip      ? "led_strip"
         : kind == ChannelKind::MidiOut       ? "midi_out"
                                              : "microphone";
}

// The kind in words, for a person: "no LED strip on channel 1".
constexpr const char* kind_words(ChannelKind kind) {
  return kind == ChannelKind::CarriageStriker ? "carriage"
         : kind == ChannelKind::LedStrip      ? "LED strip"
         : kind == ChannelKind::MidiOut       ? "MIDI out"
                                              : "microphone";
}

// The instruments drive one carriage: a board may have at most one carriage channel.
template <size_t N>
constexpr bool at_most_one_carriage(const Channel (&channels)[N]) {
  size_t carriages = 0;
  for (const Channel& c : channels) carriages += c.kind == ChannelKind::CarriageStriker;
  return carriages <= 1;
}

}  // namespace duet
