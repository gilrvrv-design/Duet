#include "duet_fft.hpp"

#include <cmath>
#include <initializer_list>
#include <utility>

namespace duet {
namespace {

constexpr double kTwoPi = 6.283185307179586;

// In-place radix-2 FFT of m complex values (m a power of two). Each stage's twiddles
// come from a recurrence in double precision: exact enough at 4096 points, without a
// table in RAM.
void fft(float* re, float* im, size_t m) {
  for (size_t i = 1, j = 0; i < m; ++i) {  // bit reversal
    size_t bit = m >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j |= bit;
    if (i < j) {
      std::swap(re[i], re[j]);
      std::swap(im[i], im[j]);
    }
  }
  for (size_t len = 2; len <= m; len <<= 1) {
    double step_re = std::cos(kTwoPi / static_cast<double>(len));
    double step_im = -std::sin(kTwoPi / static_cast<double>(len));
    double w_re = 1.0, w_im = 0.0;
    for (size_t j = 0; j < len / 2; ++j) {
      float wr = static_cast<float>(w_re), wi = static_cast<float>(w_im);
      for (size_t k = j; k < m; k += len) {
        size_t l = k + len / 2;
        float tr = re[l] * wr - im[l] * wi;
        float ti = re[l] * wi + im[l] * wr;
        re[l] = re[k] - tr;
        im[l] = im[k] - ti;
        re[k] += tr;
        im[k] += ti;
      }
      double next = w_re * step_re - w_im * step_im;
      w_im = w_re * step_im + w_im * step_re;
      w_re = next;
    }
  }
}

}  // namespace

void hann_magnitudes(const float* x, size_t len, size_t n, float* work, float* mag) {
  // The real signal as n/2 complex values (even samples real, odd imaginary), then split.
  size_t m = n / 2;
  float* re = work;
  float* im = work + m;
  // hanning(len)[i] = 0.5 - 0.5 cos(2 pi i / (len - 1)), its cosine by recurrence
  double c = 1.0, s = 0.0;
  double step_c = std::cos(kTwoPi / static_cast<double>(len - 1));
  double step_s = std::sin(kTwoPi / static_cast<double>(len - 1));
  for (size_t i = 0; i < n; ++i) {
    float v = 0.0f;
    if (i < len) {
      v = x[i] * static_cast<float>(0.5 - 0.5 * c);
      double next = c * step_c - s * step_s;
      s = c * step_s + s * step_c;
      c = next;
    }
    if (i % 2) im[i / 2] = v;
    else re[i / 2] = v;
  }
  fft(re, im, m);
  // X[k] = (Z[k] + conj(Z[m-k])) / 2 - i e^{-2 pi i k / n} (Z[k] - conj(Z[m-k])) / 2
  mag[0] = std::fabs(re[0] + im[0]);
  mag[m] = std::fabs(re[0] - im[0]);
  double w_c = 1.0, w_s = 0.0;  // e^{-2 pi i k / n} = w_c - i w_s
  double step_wc = std::cos(kTwoPi / static_cast<double>(n));
  double step_ws = std::sin(kTwoPi / static_cast<double>(n));
  for (size_t k = 1; k <= m / 2; ++k) {
    double next = w_c * step_wc - w_s * step_ws;
    w_s = w_c * step_ws + w_s * step_wc;
    w_c = next;
    for (size_t kk : {k, m - k}) {  // each pair gives both of its bins
      size_t j = m - kk;
      float er = 0.5f * (re[kk] + re[j]), ei = 0.5f * (im[kk] - im[j]);  // even part
      float orr = 0.5f * (im[kk] + im[j]), oi = -0.5f * (re[kk] - re[j]);  // odd part
      // the twiddle for bin kk: k itself, or m - k (cos -> -cos)
      float tc = static_cast<float>(kk == k ? w_c : -w_c);
      float ts = static_cast<float>(w_s);
      float xr = er + orr * tc + oi * ts;
      float xi = ei + oi * tc - orr * ts;
      mag[kk] = std::sqrt(xr * xr + xi * xi);
      if (kk == m - kk) break;  // the middle bin: once
    }
  }
}

}  // namespace duet
