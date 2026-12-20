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
  // X[k] = (Z[k] + conj(Z[m-k])) / 2 - i e^{-2 pi i k / n} (Z[k] - conj(Z[m-k])) / 2.
  // Bins k and m - k come from Z[k] and Z[m-k] alone, which are read before either is
  // written: so `mag` may be `work`.
  float dc = std::fabs(re[0] + im[0]), nyquist = std::fabs(re[0] - im[0]);
  mag[0] = dc;
  mag[m] = nyquist;
  double w_c = 1.0, w_s = 0.0;  // e^{-2 pi i k / n} = w_c - i w_s
  double step_wc = std::cos(kTwoPi / static_cast<double>(n));
  double step_ws = std::sin(kTwoPi / static_cast<double>(n));
  for (size_t k = 1; k <= m / 2; ++k) {
    double next = w_c * step_wc - w_s * step_ws;
    w_s = w_c * step_ws + w_s * step_wc;
    w_c = next;
    const float z[2][2] = {{re[k], im[k]}, {re[m - k], im[m - k]}};  // Z[k], Z[m-k]
    float bins[2];
    for (size_t side : {0, 1}) {  // each pair gives both of its bins: k, then m - k
      const float* a = z[side];       // Z[kk]
      const float* b = z[1 - side];   // Z[m-kk]
      float er = 0.5f * (a[0] + b[0]), ei = 0.5f * (a[1] - b[1]);   // even part
      float orr = 0.5f * (a[1] + b[1]), oi = -0.5f * (a[0] - b[0]);  // odd part
      // the twiddle for bin kk: k itself, or m - k (cos -> -cos)
      float tc = static_cast<float>(side == 0 ? w_c : -w_c);
      float ts = static_cast<float>(w_s);
      float xr = er + orr * tc + oi * ts;
      float xi = ei + oi * tc - orr * ts;
      bins[side] = std::sqrt(xr * xr + xi * xi);
    }
    mag[k] = bins[0];
    mag[m - k] = bins[1];  // the middle bin, k == m - k: the same value twice
  }
}

}  // namespace duet
