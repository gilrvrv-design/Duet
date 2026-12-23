// The piano under the LED strip and the strip over it, as a person sets them on the
// board's page (as KeyGlow has them): the piano's keys and how wide they are, where the
// strip starts, how dense and how long it is, which way it runs and how bright it shines. The board keeps it in
// its settings and tells the Hub in its LED strip's channel; both light the keys by it.
#pragma once
#include <cstdint>

#include "duet_instrument_data.hpp"

namespace duet {

// The Hub's standard piano (its "piano-88" profile): a full-size piano's key sizes.
constexpr int kStandardPianoIndex = instrument_index(kKeyboardInstruments, "piano-88");
static_assert(kStandardPianoIndex >= 0, "the standard piano's key sizes are not compiled in");
inline constexpr const KeyboardInstrument& kStandardPiano = kKeyboardInstruments[kStandardPianoIndex];

struct PianoSetup {
  uint8_t low = 21, high = 108;  // the piano's lowest and highest keys (MIDI): A0-C8
  uint8_t strip_key = 21;        // the white key whose left edge the first LED starts at
  float nudge_mm = 0;  // calibration: how much further right the strip starts, up to its length
  int32_t leds = 176;            // on the strip
  float leds_per_m = 144;
  bool reversed = false;    // its first LED at the right-hand end
  uint8_t brightness = 80;  // 1-255: keeps the 5 V supply within budget (FR-L5)
  // A white key's width; the black keys and the gaps scale with it. Last: a setup saved
  // before it is this one's first part (NvsSettingsStore).
  float white_key_mm = static_cast<float>(kStandardPiano.white_key_mm);
};

// What piano_problem allows of a key's width (a 25-key mini keyboard's is about 20 mm).
constexpr float kMinWhiteKeyMm = 15, kMaxWhiteKeyMm = 30;  // whole mm: white_key_rule says them
const char* white_key_rule();  // "a white key is 15-30 mm wide"

constexpr int32_t kMaxLeds = 600;  // 1.8 KB of pixels: plenty for any piano
const char* strip_length_rule();  // "a strip has 1-<kMaxLeds> LEDs"

// The strip's length: the furthest it can be nudged either way.
double strip_mm(const PianoSetup& p);

// Why `p` cannot be used, or nullptr if it can.
const char* piano_problem(const PianoSetup& p);

// The keyboard as `p` sets it up: its keys, and the strip over them, with the standard
// piano's key sizes scaled to `p`'s white key.
KeyboardInstrument piano_keyboard(const PianoSetup& p);

// Where the strip's LED `first` (of `count`) really is: from the other end on a strip
// whose first LED is at the right.
int32_t strip_index(const PianoSetup& p, int32_t first, int32_t count);

}  // namespace duet
