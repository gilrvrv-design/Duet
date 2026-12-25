#include "duet_piano.hpp"

#include <cmath>
#include <string>

#include "duet_keys.hpp"

namespace duet {

const char* strip_length_rule() {
  static const std::string rule = "a strip has 1-" + std::to_string(kMaxLeds) + " LEDs";
  return rule.c_str();
}

const char* white_key_rule() {
  static const std::string rule = "a white key is " +
                                  std::to_string(static_cast<int>(kMinWhiteKeyMm)) + "-" +
                                  std::to_string(static_cast<int>(kMaxWhiteKeyMm)) + " mm wide";
  return rule.c_str();
}

double strip_mm(const PianoSetup& p) { return p.leds * 1000.0 / p.leds_per_m; }

const char* piano_problem(const PianoSetup& p) {
  if (p.low < kStandardPiano.low || p.high > kStandardPiano.high || p.high - p.low < 11)
    return "the piano's keys are A0 to C8 at most, and an octave at least";
  if (is_black_key(p.low) || is_black_key(p.high)) return "a piano starts and ends on white keys";
  if (p.strip_key < p.low || p.strip_key > p.high || is_black_key(p.strip_key))
    return "the strip starts at a white key of the piano";
  if (p.leds < 1 || p.leds > kMaxLeds) return strip_length_rule();
  if (!(p.leds_per_m >= 10 && p.leds_per_m <= 400)) return "a strip has 10-400 LEDs a metre";
  if (!(std::fabs(p.nudge_mm) <= strip_mm(p))) return "the nudge is at most the strip's length";
  if (!(p.white_key_mm >= kMinWhiteKeyMm && p.white_key_mm <= kMaxWhiteKeyMm))
    return white_key_rule();
  if (p.brightness < 1) return "the brightness is 1-255";
  return nullptr;
}

KeyboardInstrument piano_keyboard(const PianoSetup& p) {
  int whites = 0;  // between the piano's lowest key and the strip's start
  for (int midi = p.low; midi < p.strip_key; ++midi) whites += !is_black_key(midi);
  const KeyboardInstrument& full = kStandardPiano;
  double w = p.white_key_mm;  // the rest scale with it, as strip_over on the Hub
  return {full.id,
          p.low,
          p.high,
          p.leds_per_m,
          w,
          full.black_key_mm * w / full.white_key_mm,
          full.key_gap_mm * w / full.white_key_mm,
          whites * w + p.nudge_mm,
          p.leds,
          full.white_key_leds,
          full.black_key_leds};
}

int32_t strip_index(const PianoSetup& p, int32_t first, int32_t count) {
  return p.reversed ? p.leds - first - count : first;
}

}  // namespace duet
