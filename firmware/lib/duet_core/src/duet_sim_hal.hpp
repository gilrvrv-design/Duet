// A simulated carriage, solenoid, distance sensor, LED strip, MIDI out and microphone: for the native tests, and as the hardware
// of the QEMU build (src/main_qemu.cpp). The carriage moves as the ESP32's stepper driver
// (FastAccelStepper) moves it: up to speed at the acceleration asked, along, and down
// again; the Hub times moves with the same model (duet.instruments.kinematics).
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <iterator>
#include <vector>

#include "duet_hal.hpp"
#include "duet_pymath.hpp"

namespace duet {

struct SimEvent {
  const char* kind;  // "strike", "led", "clear" or "midi"
  int64_t t_us;
  int32_t a;  // strike: position; led: first
  int32_t b;  // led: count
  uint32_t rgb = 0;  // led: 0xRRGGBB
};

struct SimMove {  // the motor told to go somewhere (a move, or homing)
  int64_t t_us;
  int32_t from, to;
  float speed, accel;  // steps/s, steps/s^2
};

// A piano-like note `t_s` seconds after its key went down, as a fraction of full scale:
// harmonics falling as 1/k, a fast attack and a decay; kPianoNoteS long.
constexpr float kPianoNoteS = 0.6f;
inline float piano_note(int midi, float t_s) {
  if (t_s < 0 || t_s >= kPianoNoteS) return 0;
  float hz = static_cast<float>(midi_to_hz(midi)), v = 0;
  for (int k = 1; k <= 6; ++k) v += std::sin(static_cast<float>(kTwoPi) * hz * k * t_s) / k;
  return v * 0.25f * std::exp(-t_s / 0.4f) * std::min(1.0f, t_s / 0.003f) *
         std::min(1.0f, (kPianoNoteS - t_s) / 0.02f);
}

// A pianist who plays C4, E4 and G4 from when the microphone starts, then nothing: the
// sound computed sample by sample, at `rate` samples a second, for a build with too little
// memory to hold it.
struct ScriptedPianist {
  struct Key {
    uint8_t pitch;
    float at_s;  // after the microphone starts
  };
  static constexpr Key kKeys[] = {{60, 0.5f}, {64, 1.1f}, {67, 1.7f}};

  static size_t length(int32_t rate) {
    return static_cast<size_t>((kKeys[std::size(kKeys) - 1].at_s + kPianoNoteS) * rate);
  }
  static int16_t sample(size_t i, int32_t rate) {
    float t = static_cast<float>(i) / rate, v = 0;
    for (const Key& k : kKeys) v += piano_note(k.pitch, t - k.at_s);
    return static_cast<int16_t>(v * 32767);
  }
};

class SimHal : public Hal {
 public:
  int64_t now_us = 0;
  int32_t slip = 0;  // steps the motor lost: the carriage is this far behind its count
  std::vector<SimEvent> events;
  std::vector<SimMove> moves;
  std::vector<int64_t> releases;  // when the solenoid let go
  // The distance sensor, on a carriage that has bottles above it: one reading every
  // kReadingUs, a bottle within kBottleHalfSteps of its middle.
  std::vector<int32_t> bottles;  // their middles, in steps; empty: no sensor
  static constexpr int64_t kReadingUs = 20000;
  static constexpr int32_t kBottleHalfSteps = 800;  // 10 mm: eight on the rail stand 28 mm apart
  static constexpr int32_t kBottleMm = 120;          // how far above the carriage a bottle is
  // The microphone: it hears `heard`, at `mic_rate` a second from when it starts.
  int32_t mic_rate = 0;
  std::vector<int16_t> heard;
  bool mic_on = false;

  void move_to(int32_t steps, float v, float a) override {
    from_ = position();
    to_ = steps;
    depart_ = now_us;
    double d = std::fabs(static_cast<double>(to_ - from_));
    peak_ = std::min(static_cast<double>(v), std::sqrt(d * a));
    accel_ = a;
    ramp_ = peak_ > 0 ? peak_ / a : 0;
    double t = peak_ > 0 ? 2 * ramp_ + std::max(0.0, d - peak_ * ramp_) / peak_ : 0;
    arrive_ = now_us + static_cast<int64_t>(t * 1e6);
    moves.push_back({now_us, from_, to_, v, a});
  }
  void stop() override {
    from_ = to_ = position();
    arrive_ = now_us;
  }
  bool is_moving() const override { return now_us < arrive_; }
  int32_t position() const override {
    if (!is_moving()) return to_;
    double t = static_cast<double>(now_us - depart_) / 1e6;
    double total = static_cast<double>(arrive_ - depart_) / 1e6;
    double up = std::min(t, ramp_), down = std::max(0.0, t - (total - ramp_));
    double gone = 0.5 * accel_ * up * up + peak_ * std::max(0.0, t - ramp_ - down) +
                  peak_ * down - 0.5 * accel_ * down * down;
    int32_t steps = static_cast<int32_t>(gone);
    return to_ >= from_ ? from_ + steps : from_ - steps;
  }
  void set_position(int32_t s) override {  // the carriage is at s: counted and real agree
    from_ = to_ = s;
    slip = 0;
  }
  bool home_sensor() const override { return position() - slip <= 0; }  // the motor end
  void solenoid(bool on) override {
    if (on) events.push_back({"strike", now_us, position(), 0});
    if (!on && on_) releases.push_back(now_us);
    on_ = on;
  }
  bool distance_reading(int32_t& mm) override {
    if (bottles.empty() || now_us - read_us_ < kReadingUs) return false;
    read_us_ = now_us;
    int32_t at = position() - slip;
    bool under = std::any_of(bottles.begin(), bottles.end(), [at](int32_t middle) {
      return std::abs(at - middle) <= kBottleHalfSteps;
    });
    mm = under ? kBottleMm : 0;
    return true;
  }
  void led_fill(int first, int count, uint8_t r, uint8_t g, uint8_t b) override {
    events.push_back({"led", now_us, first, count, uint32_t{r} << 16 | uint32_t{g} << 8 | b});
  }
  void led_show() override {}
  void led_clear() override { events.push_back({"clear", now_us, 0, 0}); }
  void midi(uint8_t status, uint8_t data1, uint8_t data2) override {
    events.push_back({"midi", now_us, status << 8 | data1, data2});
  }

  void mic_start() override {
    mic_on = true;
    mic_start_us_ = now_us;
    mic_pos_ = 0;
  }
  void mic_stop() override { mic_on = false; }
  size_t mic_read(int16_t* out, size_t max, int64_t& first_us) override {
    size_t due = std::min(sound_length(), static_cast<size_t>((now_us - mic_start_us_) * mic_rate / 1000000));
    size_t n = std::min(max, due > mic_pos_ ? due - mic_pos_ : 0);
    if (n == 0) return 0;
    first_us = mic_start_us_ + static_cast<int64_t>(mic_pos_) * 1000000 / mic_rate;
    for (size_t i = 0; i < n; ++i) out[i] = sound(mic_pos_ + i);
    mic_pos_ += n;
    return n;
  }

 protected:
  // What the microphone hears, sample by sample from when it starts: `heard`.
  virtual size_t sound_length() const { return heard.size(); }
  virtual int16_t sound(size_t i) const { return heard[i]; }

 private:
  int64_t mic_start_us_ = 0;
  size_t mic_pos_ = 0;
  int32_t from_ = 0, to_ = 0;
  int64_t depart_ = 0, arrive_ = 0;
  double peak_ = 0, accel_ = 1, ramp_ = 0;  // the move's top speed, acceleration, ramp time
  bool on_ = false;
  int64_t read_us_ = 0;  // when the distance sensor last read
};

}  // namespace duet
