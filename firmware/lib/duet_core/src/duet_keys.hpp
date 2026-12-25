// The keyboard and the LED strip over it (duet.orchestrator.timelines.key_span_mm,
// led_span, led_count): each key lights the LEDs over its visible part, a black key where
// it sits, at most the profile's number of them for a white or black key (the middle
// ones; the highest key all); a key the strip does not reach stays dark. Orchestrator
// Lite plans the lights by it, and the board's calibration lights the C keys by it.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <vector>

#include "duet_instrument_table.hpp"
#include "duet_pymath.hpp"

namespace duet {

inline bool is_black_key(int midi) {
  int k = midi % 12;
  return k == 1 || k == 3 || k == 6 || k == 8 || k == 10;
}

struct Span {
  int32_t first, count;
};

class Keys {
 public:
  explicit Keys(const KeyboardInstrument& kb) : kb_(kb), spans_(kb.high - kb.low + 1) {
    int whites = 0;
    for (int midi = kb.low; midi <= kb.high; ++midi) whites += !is_black_key(midi);
    double length = whites * kb.white_key_mm - kb.first_led_mm;
    total_ = kb.leds ? kb.leds : static_cast<int32_t>(py_round(length * kb.leds_per_m / 1000));
    for (int midi = kb.low; midi <= kb.high; ++midi) {
      double a, b;
      lit_mm(midi, a, b);
      a -= kb.first_led_mm;  // the strip starts this far past the lowest key's left edge
      b -= kb.first_led_mm;
      double pitch_mm = 1000 / kb.leds_per_m;
      auto first = static_cast<int64_t>(std::ceil(a / pitch_mm - 0.5));
      auto last = static_cast<int64_t>(std::floor(b / pitch_mm - 0.5));
      if (first > last) first = last = static_cast<int64_t>(std::floor((a + b) / 2 / pitch_mm));
      int64_t n = key_leds(midi);
      if (n && last - first + 1 > n) {  // the n whose centres are nearest its middle
        auto middle = static_cast<int64_t>(std::floor((a + b) / 2 / pitch_mm - n / 2.0 + 0.5));
        first = std::min(std::max(middle, first), last - n + 1);
        last = first + n - 1;
      }
      first = std::max<int64_t>(first, 0);
      last = std::min<int64_t>(last, total_ - 1);
      spans_[midi - kb.low] = {static_cast<int32_t>(first),
                               static_cast<int32_t>(std::max<int64_t>(0, last - first + 1))};
    }
  }

  bool contains(uint8_t midi) const { return kb_.low <= midi && midi <= kb_.high; }
  Span span(uint8_t midi) const { return spans_[midi - kb_.low]; }  // count 0: unlit
  bool lit(uint8_t midi) const { return span(midi).count > 0; }  // the strip reaches it
  int32_t total() const { return total_; }

 private:
  // How many LEDs a key lights; 0: all over it, as the highest key does.
  int64_t key_leds(int midi) const {
    if (midi == kb_.high) return 0;
    return is_black_key(midi) ? kb_.black_key_leds : kb_.white_key_leds;
  }
  // From the left edge of MIDI 0's octave: black keys split C-E into 5 and F-B into 7.
  double white_left(int midi) const {
    static constexpr int kWhitesBelow[12] = {0, 0, 1, 1, 2, 3, 3, 4, 4, 5, 5, 6};
    return midi / 12 * 7 * kb_.white_key_mm + kWhitesBelow[midi % 12] * kb_.white_key_mm;
  }
  void black(int midi, double& a, double& b) const {
    double w = kb_.white_key_mm, ce = 3 * w / 5, fb = 4 * w / 7;
    double in_octave[12] = {0, 1.5 * ce, 0, 3.5 * ce, 0, 0, 3 * w + 1.5 * fb, 0,
                            3 * w + 3.5 * fb, 0, 3 * w + 5.5 * fb, 0};
    double centre = in_octave[midi % 12] + midi / 12 * 7 * w;
    a = centre - kb_.black_key_mm / 2;
    b = centre + kb_.black_key_mm / 2;
  }
  // The lit part of a key, in mm from the lowest key's left edge, gaps taken off.
  void lit_mm(int midi, double& a, double& b) const {
    double l, r;
    if (is_black_key(midi)) {
      black(midi, a, b);
    } else {
      a = white_left(midi);
      b = a + kb_.white_key_mm;
      if (midi > kb_.low && is_black_key(midi - 1)) a = std::max(a, (black(midi - 1, l, r), r));
      if (midi < kb_.high && is_black_key(midi + 1)) b = std::min(b, (black(midi + 1, l, r), l));
    }
    double origin = white_left(kb_.low);
    a = a - origin + kb_.key_gap_mm / 2;
    b = b - origin - kb_.key_gap_mm / 2;
  }

  const KeyboardInstrument& kb_;
  std::vector<Span> spans_;
  int32_t total_;
};

}  // namespace duet
