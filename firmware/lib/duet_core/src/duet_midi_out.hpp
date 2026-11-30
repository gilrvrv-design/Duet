// MIDI out, to a digital piano: the bot playing the piano. It knows which notes are
// sounding, so the watchdog can stop a note the Hub never released, and quiet() sends
// All Notes Off on every MIDI channel.
#pragma once
#include <cstdint>

#include "duet_hal.hpp"
#include "duet_instrument.hpp"

namespace duet {

class MidiOut : public Instrument {
 public:
  explicit MidiOut(MidiOutHal& hal) : hal_(hal) {}

  const char* refuses(const Command&, const Channel&) const override { return nullptr; }
  void run(const Command& c, int64_t) override {  // note_at: on, or off (velocity 0)
    uint16_t bit = static_cast<uint16_t>(1u << c.midi);
    bool was = notes_[c.pitch] & bit;
    if (c.vel && !was) ++sounding_;
    if (!c.vel && was) --sounding_;
    notes_[c.pitch] = c.vel ? (notes_[c.pitch] | bit) : (notes_[c.pitch] & ~bit);
    hal_.midi(static_cast<uint8_t>((c.vel ? 0x90 : 0x80) | c.midi), c.pitch, c.vel);
  }
  void poll(int64_t) override {}
  Readiness check(int64_t) override { return Readiness::Ready; }
  bool busy() const override { return sounding_ > 0; }
  bool at_rest() const override { return true; }
  void quiet() override {
    for (uint8_t ch = 0; ch < 16; ++ch) hal_.midi(static_cast<uint8_t>(0xB0 | ch), 123, 0);
    for (uint16_t& n : notes_) n = 0;
    sounding_ = 0;
  }
  void cancel() override { quiet(); }
  void distrust() override {}

 private:
  MidiOutHal& hal_;
  uint16_t notes_[128] = {};  // per pitch, a bit per MIDI channel sounding it
  uint32_t sounding_ = 0;     // how many notes are sounding
};

}  // namespace duet
