// The microphone by the piano (spec §5.6 FR-H1): while the Hub listens, the rig's ears
// (duet_hearing) hear the pianist in what it picks up, and the Hub is sent each note:
//
//   {"type":"listen","seq":S,"ch":3,"on":true}    start listening (false: stop)
//   {"type":"expect","seq":S,"ch":3,"t_us":T,"pitches":[60,64]}
//       wait mode: listen for these notes, pressed at device time T or later
//   {"type":"bottle","seq":S,"ch":3,"t_us":T,"pitch":72}
//       a bottle another board strikes sounds this note at device time T: the ears must
//       not take it for the pianist (ignored while not listening)
//   {"type":"heard","seq":0,"ch":3,"t_us":..,"pitch":..,"vel":..,"expected":..}
//       a note the pianist played (vel 0 for an expected one)
//
// Listening stops when the Hub falls silent or another Hub connects.
#pragma once
#include <cstddef>
#include <cstdint>

#include "duet_channels.hpp"
#include "duet_hal.hpp"
#include "duet_hearing.hpp"

namespace duet {

class Microphone {
 public:
  Microphone(MicrophoneHal& hal, HeardSink& hub) : hal_(hal), hub_(hub) {}

  // A board with a microphone wired gives it its ears.
  void install_ears(Hearing& ears) { ears_ = &ears; }

  // Start or stop listening on channel `mic`; why it cannot, or nullptr.
  const char* listen(bool on, const Channel& mic) {
    if (mic.count <= 0 || ears_ == nullptr) return "no microphone wired";
    if (!on) stop();
    else if (!listening_) {
      listening_ = true;
      ears_->start();
      hal_.mic_start();
    }
    return nullptr;
  }
  const char* expect(const uint8_t* pitches, size_t n, int64_t since_us) {
    if (!listening_) return "not listening";
    ears_->expect(pitches, n, since_us, hub_);
    return nullptr;
  }
  void stop() {
    if (!listening_) return;
    listening_ = false;
    hal_.mic_stop();
  }
  bool listening() const { return listening_; }

  // A strike, at the carriage's position: the ears must not take the bottle for the pianist.
  void bottle_struck(int64_t t_us, int32_t steps) {
    if (listening_) ears_->bottle_struck(t_us, steps);
  }
  // A bottle another board strikes, as the Hub tells: it sounds `pitch` at `t_us`.
  void bottle_sounds(int64_t t_us, uint8_t pitch) {
    if (listening_) ears_->bottle_sounds(t_us, pitch);
  }

  void poll() {
    if (!listening_) return;
    int16_t samples[256];
    int64_t first_us = 0;
    while (size_t n = hal_.mic_read(samples, sizeof samples / sizeof samples[0], first_us))
      ears_->feed(samples, n, first_us, hub_);
  }

 private:
  MicrophoneHal& hal_;
  HeardSink& hub_;  // where the notes heard go
  Hearing* ears_ = nullptr;
  bool listening_ = false;
};

}  // namespace duet
