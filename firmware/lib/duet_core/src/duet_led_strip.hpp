// The LED strip over the piano's keys (spec §5.4): lights the keys the pianist plays
// next. A frame must fall on the strip: a plan made for another strip would light the
// wrong keys, so it is refused when it arrives. The strip is as long, and runs the way,
// the piano setup says; the Hub counts its LEDs from the left.
#pragma once
#include <cstdint>
#include <string>

#include "duet_hal.hpp"
#include "duet_instrument.hpp"
#include "duet_keys.hpp"
#include "duet_piano.hpp"

namespace duet {

constexpr int kMiddleC = 60;

class LedStrip : public Instrument {
 public:
  LedStrip(LedStripHal& hal, const PianoSetup& piano) : hal_(hal), piano_(piano) {}

  const char* refuses(const Command& c, const Channel&) const override {
    bool on = c.first >= 0 && c.count >= 1 && c.first <= piano_.leds - c.count;
    return on ? nullptr : "LEDs outside the strip";
  }
  // A refused frame's LEDs and the strip's.
  std::string refusal(const Command& c, const Channel& channel) const override {
    if (refuses(c, channel) == nullptr) return {};
    int64_t last = int64_t{c.first} + c.count - 1;
    return "LEDs " + std::to_string(c.first) + "-" + std::to_string(last) + ", this strip has " +
           std::to_string(piano_.leds);
  }
  void run(const Command& c, int64_t) override {  // led_frame_at
    hal_.led_fill(strip_index(piano_, c.first, c.count), c.count, c.rgb[0], c.rgb[1], c.rgb[2]);
    hal_.led_show();
  }
  // Every C red and middle C white over the keys of `p` (the saved setup, or one being
  // tried), to line the strip up with the keys, as the Hub's calibration_frames.
  void calibrate(const PianoSetup& p) {
    light(p, [](int midi) { return midi % 12 != 0 ? kDark : midi == kMiddleC ? kWhite : kRed; });
  }
  // Only `key` (white or black) lit white over the keys of `p`: where its LEDs fall.
  void light_key(const PianoSetup& p, int key) {
    light(p, [key](int midi) { return midi == key ? kWhite : kDark; });
  }
  void poll(int64_t) override {}
  Readiness check(int64_t) override { return Readiness::Ready; }
  bool busy() const override { return false; }  // a lit key is safe without the Hub
  bool at_rest() const override { return true; }
  void quiet() override {}  // a lit key stays lit, to show where the song stopped
  void cancel() override { hal_.led_clear(); }  // a stopped song must not leave a key lit
  void distrust() override {}

 private:
  enum Glow { kDark, kRed, kWhite };
  // The strip cleared, then each key of `p` lit as `glow` says.
  template <class GlowOf>
  void light(const PianoSetup& p, GlowOf glow) {
    const KeyboardInstrument keyboard = piano_keyboard(p);  // Keys keeps a reference
    Keys keys(keyboard);
    hal_.led_clear();
    for (int midi = p.low; midi <= p.high; ++midi) {
      Glow g = glow(midi);
      if (g == kDark || !keys.lit(midi)) continue;
      Span span = keys.span(midi);
      uint8_t gb = g == kWhite ? 255 : 0;
      hal_.led_fill(strip_index(p, span.first, span.count), span.count, 255, gb, gb);
    }
    hal_.led_show();
  }

  LedStripHal& hal_;
  const PianoSetup& piano_;
};

}  // namespace duet
