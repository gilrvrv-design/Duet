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

static_assert(kSoundSamples <= Hearing::kMaxFeed, "the ears' ring holds one read");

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
    if (mic.count <= 0) return "no microphone wired";
    if (!on) {
      stop();
      return nullptr;
    }
    Mode mode = sound ? Mode::Sound : Mode::Notes;
    if (mode == Mode::Notes && ears_ == nullptr) return "no ears to name the notes";
    if (mode == mode_) return nullptr;
    if (mode == Mode::Notes && !ears_->start()) return "not enough memory to listen";
    if (mode_ == Mode::Notes) ears_->stop();  // the Hub hears the sound now
    if (mode_ == Mode::Off) hal_.mic_start();
    mode_ = mode;
    return nullptr;
  }
  const char* expect(const uint8_t* pitches, size_t n, int64_t since_us) {
    if (mode_ != Mode::Notes) return "not listening";
    ears_->expect(pitches, n, since_us, hub_);
    return nullptr;
  }
  void stop() {
    if (mode_ == Mode::Off) return;
    if (mode_ == Mode::Notes) ears_->stop();
    mode_ = Mode::Off;
    hal_.mic_stop();
  }
  bool listening() const { return mode_ != Mode::Off; }

  // A strike, at the carriage's position: the ears must not take the bottle for the pianist.
  void bottle_struck(int64_t t_us, int32_t steps) {
    if (mode_ == Mode::Notes) ears_->bottle_struck(t_us, steps);
  }
  // A bottle another board strikes, as the Hub tells: it sounds `pitch` at `t_us`.
  // Ignored while the ears do not listen. Why it cannot, or nullptr.
  const char* bottle_sounds(int64_t t_us, uint8_t pitch) {
    if (mode_ != Mode::Notes || ears_->bottle_sounds(t_us, pitch)) return nullptr;
    return "no bottle sounds that note";
  }

  void poll() {
    if (mode_ == Mode::Off) return;
    int16_t samples[kSoundSamples];
    int64_t first_us = 0;
    while (size_t n = hal_.mic_read(samples, kSoundSamples, first_us)) {
      if (mode_ == Mode::Sound) sound_.sound(samples, n, first_us);
      else ears_->feed(samples, n, first_us, hub_);
    }
  }

 private:
  enum class Mode { Off, Notes, Sound };  // Notes: the ears name them; Sound: the Hub does

  MicrophoneHal& hal_;
  HeardSink& hub_;     // where the notes heard go
  SoundSink& sound_;  // where the sound goes, when the Hub hears it itself
  Hearing* ears_ = nullptr;
  Mode mode_ = Mode::Off;
};

}  // namespace duet
