// The microphone by the piano (spec §5.6 FR-H1): while the Hub listens, the rig sends it
// what it hears, stamped with the rig's own clock. Hearing the pianist in it is the Hub's
// work (duet.listener), as it knows when each bottle is struck and how it rings.
//
// The sound goes as binary frames, never as JSON (docs/device-protocol.md): the time the
// first sample was heard (int64, µs on the device clock), then up to kAudioFrameSamples
// samples (int16), all little-endian. A frame holds only sound heard without a break:
// after a gap, the next frame starts with its own time.
#pragma once
#include <cstddef>
#include <cstdint>

#include "duet_channels.hpp"
#include "duet_hal.hpp"

namespace duet {

constexpr size_t kAudioFrameSamples = 256;  // 11.6 ms at 22 050 a second
constexpr size_t kAudioHeaderBytes = 8;
constexpr size_t kAudioFrameBytes = kAudioHeaderBytes + 2 * kAudioFrameSamples;

// Where the sound goes: the WebSocket. A serial link is too slow for it, so the Hub
// listens over a WebSocket only (duet.conductor.link.gateway).
class AudioSink {
 public:
  virtual void send_audio(const uint8_t* frame, size_t n) = 0;

 protected:
  ~AudioSink() = default;
};

class Microphone {
 public:
  Microphone(MicrophoneHal& hal, AudioSink& sink) : hal_(hal), sink_(sink) {}

  // Start or stop sending what channel `mic` hears; why it cannot, or nullptr.
  const char* listen(bool on, const Channel& mic) {
    if (mic.count <= 0) return "no microphone wired";
    if (!on) stop();
    else if (!listening_) {
      listening_ = true;
      rate_ = mic.count;
      filled_ = 0;
      hal_.mic_start();
    }
    return nullptr;
  }
  void stop() {  // what is held but not yet sent is dropped: nobody listens to it
    if (!listening_) return;
    listening_ = false;
    hal_.mic_stop();
  }
  bool listening() const { return listening_; }

  void poll() {
    if (!listening_) return;
    while (true) {
      int64_t first_us = 0;
      size_t n = hal_.mic_read(samples_ + filled_, kAudioFrameSamples - filled_, first_us);
      if (n == 0) return;
      if (filled_ > 0 && !follows(first_us)) {  // a gap: what came before goes alone
        int16_t keep[kAudioFrameSamples];
        for (size_t i = 0; i < n; ++i) keep[i] = samples_[filled_ + i];
        send(filled_);
        for (size_t i = 0; i < n; ++i) samples_[i] = keep[i];
      }
      if (filled_ == 0) first_us_ = first_us;
      filled_ += n;
      if (filled_ == kAudioFrameSamples) send(filled_);
    }
  }

 private:
  // Whether sound heard at `t_us` comes right after the samples held, within a sample.
  bool follows(int64_t t_us) const {
    int64_t expected = first_us_ + static_cast<int64_t>(filled_) * 1000000 / rate_;
    int64_t off = t_us - expected;
    return off * rate_ <= 1000000 && -off * rate_ <= 1000000;
  }
  void send(size_t samples) {
    uint8_t frame[kAudioFrameBytes];
    for (size_t i = 0; i < kAudioHeaderBytes; ++i)
      frame[i] = static_cast<uint8_t>(static_cast<uint64_t>(first_us_) >> (8 * i));
    for (size_t i = 0; i < samples; ++i) {
      uint16_t s = static_cast<uint16_t>(samples_[i]);
      frame[kAudioHeaderBytes + 2 * i] = static_cast<uint8_t>(s);
      frame[kAudioHeaderBytes + 2 * i + 1] = static_cast<uint8_t>(s >> 8);
    }
    sink_.send_audio(frame, kAudioHeaderBytes + 2 * samples);
    filled_ = 0;
  }

  MicrophoneHal& hal_;
  AudioSink& sink_;
  bool listening_ = false;
  int32_t rate_ = 0;
  int16_t samples_[kAudioFrameSamples] = {};
  size_t filled_ = 0;
  int64_t first_us_ = 0;
};

}  // namespace duet
