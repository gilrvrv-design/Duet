#include "duet_piano.hpp"

#include <cmath>
#include <string>

#include "duet_instrument_data.hpp"
#include "duet_keys.hpp"

namespace duet {
namespace {

constexpr int kStandard = instrument_index(kKeyboardInstruments, "piano-88");
static_assert(kStandard >= 0, "the standard piano's key sizes are not compiled in");
constexpr const KeyboardInstrument& kSizes = kKeyboardInstruments[kStandard];

}  // namespace

const char* strip_length_rule() {
  static const std::string rule = "a strip has 1-" + std::to_string(kMaxLeds) + " LEDs";
  return rule.c_str();
}

const char* piano_problem(const PianoSetup& p) {
  if (p.low < kSizes.low || p.high > kSizes.high || p.high - p.low < 11)
    return "the piano's keys are A0 to C8 at most, and an octave at least";
  if (is_black_key(p.low) || is_black_key(p.high)) return "a piano starts and ends on white keys";
  if (p.strip_key < p.low || p.strip_key > p.high || is_black_key(p.strip_key))
    return "the strip starts at a white key of the piano";
  if (p.leds < 1 || p.leds > kMaxLeds) return strip_length_rule();
  if (!(p.leds_per_m >= 10 && p.leds_per_m <= 400)) return "a strip has 10-400 LEDs a metre";
  if (!(std::fabs(p.nudge_mm) <= 100)) return "the nudge is at most 100 mm either way";
  if (p.brightness < 1) return "the brightness is 1-255";
  return nullptr;
}

KeyboardInstrument piano_keyboard(const PianoSetup& p) {
  int whites = 0;  // between the piano's lowest key and the strip's start
  for (int midi = p.low; midi < p.strip_key; ++midi) whites += !is_black_key(midi);
  return {kSizes.id,
          p.low,
          p.high,
          p.leds_per_m,
          kSizes.white_key_mm,
          kSizes.black_key_mm,
          kSizes.key_gap_mm,
          whites * kSizes.white_key_mm + p.nudge_mm,
          p.leds};
}

int32_t strip_index(const PianoSetup& p, int32_t first, int32_t count) {
  return p.reversed ? p.leds - first - count : first;
}

}  // namespace duet
