// The microphone by the piano (spec §5.6 FR-H1): while the Hub listens, the rig's ears
// (duet_hearing) hear the pianist in what it picks up, and the Hub is sent each note:
//
//   {"type":"listen","seq":S,"ch":3,"on":true}    start listening (false: stop)
//   {"type":"listen","seq":S,"ch":3,"on":true,"sound":true}
//       the Hub hears the pianist itself: the rig sends it what it hears, as sound
//   {"type":"sound","seq":0,"ch":3,"t_us":T,"pcm":"<base64>"}
//       up to kSoundSamples samples heard from device time T on, without a break:
//       16-bit little-endian, at the channel's samples a second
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
#include "duet_protocol.hpp"

namespace duet {

// Where the sound goes, when the Hub hears the pianist itself.
class SoundSink {
 public:
  virtual void sound(const int16_t* samples, size_t n, int64_t first_us) = 0;

 protected:
  ~SoundSink() = default;
};

class Microphone {
 public:
  Microphone(MicrophoneHal& hal, HeardSink& notes, SoundSink& sound)
      : hal_(hal), hub_(notes), sound_(sound) {}

  // A board with a microphone wired gives it its ears.
  void install_ears(Hearing& ears) { ears_ = &ears; }

  // Start or stop listening on channel `mic`: the ears name the notes, or (`sound`) the
  // Hub is sent the sound to hear them itself. Why it cannot, or nullptr.
  const char* listen(bool on, bool sound, const Channel& mic) {
    if (mic.count <= 0 || ears_ == nullptr) return "no microphone wired";
    if (!on) {
      stop();
      return nullptr;
    }
    if (listening_ && sound == sending_) return nullptr;
    if (!sound) ears_->start();
    if (!listening_) hal_.mic_start();
    listening_ = true;
    sending_ = sound;
    return nullptr;
  }
  const char* expect(const uint8_t* pitches, size_t n, int64_t since_us) {
    if (!listening_ || sending_) return "not listening";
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
    if (listening_ && !sending_) ears_->bottle_struck(t_us, steps);
  }
  // A bottle another board strikes, as the Hub tells: it sounds `pitch` at `t_us`.
  void bottle_sounds(int64_t t_us, uint8_t pitch) {
    if (listening_ && !sending_) ears_->bottle_sounds(t_us, pitch);
  }

  void poll() {
    if (!listening_) return;
    int16_t samples[kSoundSamples];
    int64_t first_us = 0;
    while (size_t n = hal_.mic_read(samples, kSoundSamples, first_us)) {
      if (sending_) sound_.sound(samples, n, first_us);
      else ears_->feed(samples, n, first_us, hub_);
    }
  }

 private:
  MicrophoneHal& hal_;
  HeardSink& hub_;     // where the notes heard go
  SoundSink& sound_;  // where the sound goes, when the Hub hears it itself
  Hearing* ears_ = nullptr;
  bool listening_ = false;
  bool sending_ = false;  // the sound, not the notes
};

}  // namespace duet
