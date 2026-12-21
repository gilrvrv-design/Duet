// The piano under the LED strip and the strip over it, as a person sets them on the
// board's page (as KeyGlow has them): the piano's keys, where the strip starts, how dense
// and how long it is, which way it runs and how bright it shines. The board keeps it in
// its settings and tells the Hub in its LED strip's channel; both light the keys by it.
#pragma once
#include <cstdint>

#include "duet_instrument_table.hpp"

namespace duet {

struct PianoSetup {
  uint8_t low = 21, high = 108;  // the piano's lowest and highest keys (MIDI): A0-C8
  uint8_t strip_key = 21;        // the white key whose left edge the first LED starts at
  float nudge_mm = 0;            // calibration: how much further right the strip starts
  int32_t leds = 176;            // on the strip
  float leds_per_m = 144;
  bool reversed = false;    // its first LED at the right-hand end
  uint8_t brightness = 80;  // 1-255: keeps the 5 V supply within budget (FR-L5)
};

constexpr int32_t kMaxLeds = 600;  // 1.8 KB of pixels: plenty for any piano
const char* strip_length_rule();  // "a strip has 1-<kMaxLeds> LEDs"

// Why `p` cannot be used, or nullptr if it can.
const char* piano_problem(const PianoSetup& p);

// The keyboard as `p` sets it up: its keys, and the strip over them, with the key sizes
// of the Hub's standard piano (its "piano-88" profile).
KeyboardInstrument piano_keyboard(const PianoSetup& p);

// Where the strip's LED `first` (of `count`) really is: from the other end on a strip
// whose first LED is at the right.
int32_t strip_index(const PianoSetup& p, int32_t first, int32_t count);

}  // namespace duet
