// The spectrum of a stretch of sound, for the rig's ears (duet_hearing): numpy's
// abs(rfft(x * hanning(len(x)), n)), in single precision, as the ESP32's FPU has.
#pragma once
#include <cmath>
#include <cstddef>

#include "duet_pymath.hpp"

namespace duet {

constexpr size_t kMaxFft = 8192;  // the longest spectrum the ears take

// numpy's hanning(len), one value after another: 0.5 - 0.5 cos(2 pi i / (len - 1)), its
// cosine by a recurrence in double precision, without a table in RAM.
class Hann {
 public:
  explicit Hann(size_t len)
      : step_c_(std::cos(kTwoPi / static_cast<double>(len - 1))),
        step_s_(std::sin(kTwoPi / static_cast<double>(len - 1))) {}
  float next() {
    float v = static_cast<float>(0.5 - 0.5 * c_);
    double c = c_ * step_c_ - s_ * step_s_;
    s_ = c_ * step_s_ + s_ * step_c_;
    c_ = c;
    return v;
  }

 private:
  double step_c_, step_s_;
  double c_ = 1.0, s_ = 0.0;
};

// |rfft(x[0..len) * hanning(len), n)|: n / 2 + 1 magnitudes into `mag`, x zero-padded
// to n (a power of two, at most kMaxFft, at least len). `work` holds n floats; `mag`
// may be `work` itself.
void hann_magnitudes(const float* x, size_t len, size_t n, float* work, float* mag);

}  // namespace duet
