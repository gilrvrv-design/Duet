// The LED strip over the piano's keys (spec §5.4): lights the keys the pianist plays
// next. A frame must fall on the strip: a plan made for another strip would light the
// wrong keys, so it is refused when it arrives.
#pragma once
#include "duet_hal.hpp"
#include "duet_instrument.hpp"

namespace duet {

class LedStrip : public Instrument {
 public:
  explicit LedStrip(LedStripHal& hal) : hal_(hal) {}

  const char* refuses(const Command& c, const Channel& strip) const override {
    bool on = c.first >= 0 && c.count >= 1 && c.first <= strip.count - c.count;
    return on ? nullptr : "LEDs outside the strip";
  }
  void run(const Command& c, int64_t) override {  // led_frame_at
    hal_.led_fill(c.first, c.count, c.rgb[0], c.rgb[1], c.rgb[2]);
    hal_.led_show();
  }
  void poll(int64_t) override {}
  Readiness check(int64_t) override { return Readiness::Ready; }
  bool busy() const override { return false; }  // a lit key is safe without the Hub
  bool at_rest() const override { return true; }
  void quiet() override {}  // a lit key stays lit, to show where the song stopped
  void cancel() override { hal_.led_clear(); }  // a stopped song must not leave a key lit
  void distrust() override {}

 private:
  LedStripHal& hal_;
};

}  // namespace duet
