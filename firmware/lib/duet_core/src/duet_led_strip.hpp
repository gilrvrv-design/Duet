// The LED strip over the piano's keys (spec §5.4): lights the keys the pianist plays
// next. A frame must fall on the strip: a plan made for another strip would light the
// wrong keys, so it is refused when it arrives. The strip is as long, and runs the way,
// the piano setup says; the Hub counts its LEDs from the left. A light_at names the key
// alone: which LEDs are over it, and the light's colour, are the strip's to know.
#pragma once
#include <cstdint>
#include <string>
#include <vector>

#include "duet_hal.hpp"
#include "duet_instrument.hpp"
#include "duet_keys.hpp"
#include "duet_lights.hpp"
#include "duet_piano.hpp"

namespace duet {

constexpr int kMiddleC = 60;

class LedStrip : public Instrument {
 public:
  LedStrip(LedStripHal& hal, const PianoSetup& piano) : hal_(hal), piano_(piano) {
    piano_changed();
  }

  // The LEDs over each key, worked out once: the ESP32 does doubles in software.
  void piano_changed() {
    const KeyboardInstrument keyboard = piano_keyboard(piano_);  // Keys keeps a reference
    Keys keys(keyboard);
    spans_.clear();
    for (int midi = piano_.low; midi <= piano_.high; ++midi) spans_.push_back(keys.span(midi));
    all_out();
  }

  const char* refuses(const Command& c, const Channel&) const override {
    if (c.type == Type::LightAt) {
      bool off = light_kind(c.light).of_a_key && !on_the_piano(c.pitch);
      return off ? "the key is not on the piano" : nullptr;
    }
    bool on = c.first >= 0 && c.count >= 1 && c.first <= piano_.leds - c.count;
    return on ? nullptr : "LEDs outside the strip";
  }
  // A refused frame's LEDs and the strip's.
  std::string refusal(const Command& c, const Channel& channel) const override {
    const char* why = refuses(c, channel);
    if (why == nullptr) return {};
    if (c.type == Type::LightAt) return why;
    int64_t last = int64_t{c.first} + c.count - 1;
    return "LEDs " + std::to_string(c.first) + "-" + std::to_string(last) + ", this strip has " +
           std::to_string(piano_.leds);
  }
  void run(const Command& c, int64_t) override {
    if (c.type == Type::LightAt) return light(c);
    fill({c.first, c.count}, c.rgb);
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
  void cancel() override {  // a stopped song must not leave a key lit
    all_out();
    hal_.led_clear();
  }
  void distrust() override {}

 private:
  struct Shown {
    bool on = false;
    Light light = Light::Play;
    uint32_t turn = 0;  // when it came on, among the others
  };

  bool on_the_piano(int key) const { return piano_.low <= key && key <= piano_.high; }
  void all_out() { lit_.assign(spans_.size(), Shown{}); }

  // light_at: the light on, or out (duet.instruments.lights.StripLights).
  void light(const Command& c) {
    const LightKind& kind = light_kind(c.light);
    if (!kind.of_a_key) {
      all_out();
      return fill({0, piano_.leds}, c.on ? kind.rgb : kDarkRgb);
    }
    const size_t key = c.pitch - piano_.low;
    lit_[key] = {c.on, c.light, ++turn_};
    if (spans_[key].count > 0) fill(spans_[key], shown_over(spans_[key]));
  }

  // The colour over `span`: on a sparse strip two keys may share an LED, which shows the
  // key to play before any other light, then the newest, and is dark once all are out.
  const uint8_t (&shown_over(const Span& span) const)[3] {
    const Shown* shown = nullptr;
    for (size_t i = 0; i < spans_.size(); ++i) {
      if (!lit_[i].on || spans_[i].first != span.first || spans_[i].count != span.count) continue;
      if (lit_[i].light == Light::Play) return light_kind(Light::Play).rgb;
      if (!shown || lit_[i].turn > shown->turn) shown = &lit_[i];
    }
    return shown ? light_kind(shown->light).rgb : kDarkRgb;
  }

  void fill(const Span& span, const uint8_t (&rgb)[3]) {
    hal_.led_fill(strip_index(piano_, span.first, span.count), span.count, rgb[0], rgb[1], rgb[2]);
    hal_.led_show();
  }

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
  std::vector<Span> spans_;  // each of the piano's keys, from the lowest: its LEDs
  std::vector<Shown> lit_;   // and its light
  uint32_t turn_ = 0;        // counts the lights, to know the newest
};

}  // namespace duet
