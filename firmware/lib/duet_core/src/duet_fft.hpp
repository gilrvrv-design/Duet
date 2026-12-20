// The spectrum of a stretch of sound, for the rig's ears (duet_hearing): numpy's
// abs(rfft(x * hanning(len(x)), n)), in single precision, as the ESP32's FPU has.
#pragma once
#include <cstddef>

namespace duet {

constexpr size_t kMaxFft = 8192;  // the longest spectrum the ears take

// |rfft(x[0..len) * hanning(len), n)|: n / 2 + 1 magnitudes into `mag`, x zero-padded
// to n (a power of two, at most kMaxFft, at least len). `work` holds n floats; `mag`
// may be `work` itself.
void hann_magnitudes(const float* x, size_t len, size_t n, float* work, float* mag);

}  // namespace duet
