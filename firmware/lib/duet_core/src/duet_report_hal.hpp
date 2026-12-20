// Simulated hardware that reports what it does as console lines, for the builds that run
// without a rig (QEMU and the native device process). Tests read these lines:
//   # strike t_us=<device us> position=<steps>
//   # led t_us=<device us> first=<led> count=<n> rgb=<r>,<g>,<b>
//   # midi t_us=<device us> bytes=<status>,<data1>,<data2>
//   # move t_us=<device us> from=<steps> to=<steps> speed=<steps/s> accel=<steps/s²>
//   # stop t_us=<device us> position=<steps>     (a moving carriage stopped there)
//   # position t_us=<device us> steps=<steps>    (its count set: homing found home)
// The carriage always arrives and the home sensor trips at the motor end: stubs that
// assume the hardware works, so the loop tests the logic, not the parts. The microphone
// hears a pianist play kPianist from when it starts listening, then silence.
#pragma once
#include <cstdio>
#include <iterator>

#include "duet_hearing.hpp"
#include "duet_sim_hal.hpp"

namespace duet {

class ReportingHal : public SimHal {
 public:
  using Out = void (*)(const char* line);
  explicit ReportingHal(Out out) : out_(out) { mic_rate = kHearingRate; }

  struct Key {
    uint8_t pitch;
    float at_s;  // after the microphone starts
  };
  static constexpr Key kPianist[] = {{60, 0.5f}, {64, 1.1f}, {67, 1.7f}};  // C4 E4 G4

  void move_to(int32_t steps, float speed, float accel) override {
    int32_t from = position();
    SimHal::move_to(steps, speed, accel);
    char line[128];
    std::snprintf(line, sizeof line, "# move t_us=%lld from=%ld to=%ld speed=%.0f accel=%.0f",
                  (long long)now_us, (long)from, (long)steps, speed, accel);
    out_(line);
  }
  void stop() override {
    bool moving = is_moving();
    SimHal::stop();
    if (!moving) return;
    char line[64];
    std::snprintf(line, sizeof line, "# stop t_us=%lld position=%ld", (long long)now_us,
                  (long)position());
    out_(line);
  }
  void set_position(int32_t steps) override {
    SimHal::set_position(steps);
    char line[64];
    std::snprintf(line, sizeof line, "# position t_us=%lld steps=%ld", (long long)now_us,
                  (long)steps);
    out_(line);
  }
  void solenoid(bool on) override {
    if (!on) return;
    char line[80];
    std::snprintf(line, sizeof line, "# strike t_us=%lld position=%ld", (long long)now_us,
                  (long)position());
    out_(line);
  }
  void led_fill(int first, int count, uint8_t r, uint8_t g, uint8_t b) override {
    char line[96];
    std::snprintf(line, sizeof line, "# led t_us=%lld first=%d count=%d rgb=%u,%u,%u",
                  (long long)now_us, first, count, r, g, b);
    out_(line);
  }
  void midi(uint8_t status, uint8_t data1, uint8_t data2) override {
    char line[64];
    std::snprintf(line, sizeof line, "# midi t_us=%lld bytes=%u,%u,%u", (long long)now_us,
                  status, data1, data2);
    out_(line);
  }
  void led_clear() override {
    char line[48];
    std::snprintf(line, sizeof line, "# led clear t_us=%lld", (long long)now_us);
    out_(line);
  }

 protected:
  size_t sound_length() const override {
    return static_cast<size_t>((kPianist[std::size(kPianist) - 1].at_s + kPianoNoteS) * kHearingRate);
  }
  int16_t sound(size_t i) const override {
    float t = static_cast<float>(i) / kHearingRate, v = 0;
    for (const Key& k : kPianist) v += piano_note(k.pitch, t - k.at_s);
    return static_cast<int16_t>(v * 32767);
  }

 private:
  Out out_;
};

}  // namespace duet
