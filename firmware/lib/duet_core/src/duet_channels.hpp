// What a board can drive or hear, one channel each: a carriage with a striker, an LED
// strip, MIDI out, a microphone.
// The board lists its channels (board.h); the device describes them on connect; every
// timed command names its channel, and a command for a channel that does not exist or
// is of the wrong kind is refused.
#pragma once
#include <cstddef>
#include <cstdint>

namespace duet {

struct CarriageInstrument;  // duet_instrument_table.hpp

enum class ChannelKind : uint8_t {
  CarriageStriker,  // move_at, strike_at
  LedStrip,         // led_frame_at, light_at
  MidiOut,          // note_at: a MIDI out port (31250 baud), e.g. to a digital piano
  Microphone,       // listen: the rig's ears by the piano; sound to the Hub (duet_microphone)
};
constexpr size_t kPlayedKinds = 3;  // the kinds a timed command plays on: all but the microphone

struct Channel {
  ChannelKind kind;
  int32_t count;  // LED strip: number of LEDs; microphone: samples per second, 0 for none
                  // wired; otherwise 0
  // A carriage: what it plays, for the Hub that asks (describe). None: it does not say,
  // and the Hub plans with its own profile's numbers.
  const CarriageInstrument* plays = nullptr;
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

// Each kind's names, in ChannelKind's order: its name in the protocol ("led_strip"), and
// in words, for a person ("no LED strip on channel 1").
struct KindNames {
  ChannelKind kind;
  const char* name;
  const char* words;
};
constexpr KindNames kKindNames[] = {
    {ChannelKind::CarriageStriker, "carriage_striker", "carriage"},
    {ChannelKind::LedStrip, "led_strip", "LED strip"},
    {ChannelKind::MidiOut, "midi_out", "MIDI out"},
    {ChannelKind::Microphone, "microphone", "microphone"},
};
constexpr bool every_kind_in_order() {
  size_t i = 0;
  for (const KindNames& k : kKindNames)
    if (static_cast<size_t>(k.kind) != i++) return false;
  return i == static_cast<size_t>(ChannelKind::Microphone) + 1;
}
static_assert(every_kind_in_order(), "kKindNames has every channel kind, in order");

constexpr const char* kind_name(ChannelKind kind) {
  return kKindNames[static_cast<size_t>(kind)].name;
}
constexpr const char* kind_words(ChannelKind kind) {
  return kKindNames[static_cast<size_t>(kind)].words;
}

// The instruments drive one carriage: a board may have at most one carriage channel.
template <size_t N>
constexpr bool at_most_one_carriage(const Channel (&channels)[N]) {
  size_t carriages = 0;
  for (const Channel& c : channels) carriages += c.kind == ChannelKind::CarriageStriker;
  return carriages <= 1;
}

}  // namespace duet
