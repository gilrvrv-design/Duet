#include "duet_hearing.hpp"

#include <algorithm>
#include <cmath>
#include <initializer_list>

namespace duet {
namespace {

constexpr double kRate = kHearingRate;

// MicListener (duet/listener/mic.py)
constexpr int64_t kRobotWindowUs = 50000;  // an attack this close to a strike may be the bottle
constexpr int64_t kMinGapUs = 80000;       // two attacks closer than this are one note
constexpr float kMaskSemitones = 0.6f;
constexpr size_t kSettle = 882;  // int(0.04 s * rate): named once the hammer noise fades
constexpr int64_t kReanchorUs = 20000;
constexpr float kFluxThreshold = 0.5f;
constexpr float kResidualRatio = 0.35f;

// ExpectedNotes (duet/listener/expected.py)
constexpr float kMatchRatio = 2.5f;
constexpr float kOctaveRatio = 10.0f;
constexpr float kOddRatio = 0.1f;
constexpr float kAttackRatio = 1.5f;
constexpr float kMinShare = 0.06f;
constexpr float kChordShare = 0.02f;
constexpr float kHiddenVsLearned = 2.0f;
constexpr float kHiddenDefault[3] = {3.5f, 0.6f, 0.25f};  // m = 2, 3, 4
constexpr int kHiddenFrames = 6;
constexpr int kPlayedFrames = 8;
constexpr float kSensitivity = 4.0f;
constexpr double kSemitone = 1.0594630943592953;  // 2 ** (1 / 12)
constexpr int64_t kBottleWindowUs = 80000;
constexpr int64_t kHistoryUs = 500000;
constexpr int64_t kLookHopUs = 64000;  // round(HOP_S * 1e6)
constexpr double kSharedCents = 0.012;
constexpr double kSameHz = 0.03;

// The ring holds what the listeners read back: wait mode's half second of looks, one look
// more and a hop, and what came since (one feed at most).
static_assert(Hearing::kRing >= kHearingRate * kHistoryUs / 1000000 + Hearing::kLook +
                                   Hearing::kLookHop + Hearing::kMaxFeed,
              "the ring must hold the looks wait mode judges again");

int64_t us_of(double samples) { return std::llround(samples / kRate * 1e6); }

}  // namespace

// The audio ---------------------------------------------------------------------------

bool Hearing::start() {
  s_ = State{};
  if (ring_.take(kRing) && work_.take(kMaxFft) && before_.take(kSpectrum) &&
      onset_.take(kOnsetFrame / 2 + 1) && prev_onset_.take(kOnsetFrame / 2 + 1) &&
      frame_.take(kLook))
    return true;
  stop();
  return false;
}

void Hearing::stop() {
  for (Buffer<float>* b : {&work_, &before_, &onset_, &prev_onset_, &frame_}) b->give_back();
  ring_.give_back();
}

void Hearing::read(int64_t from, size_t n, float* out) const {
  for (size_t i = 0; i < n; ++i) out[i] = sample(from + static_cast<int64_t>(i));
}

int64_t Hearing::time_of(int64_t sample) const {
  return s_.buffer_t0_ + us_of(static_cast<double>(sample));
}

void Hearing::feed(const int16_t* samples, size_t n, int64_t first_us, HeardSink& out) {
  out_ = &out;
  // MicListener._anchor: pin the clock to the first block, and again after lost audio
  if (s_.end_ == 0) s_.buffer_t0_ = first_us;
  else if (std::llabs(first_us - time_of(s_.end_)) > kReanchorUs) s_.buffer_t0_ += first_us - time_of(s_.end_);
  // ExpectedNotes.feed: after lost audio, what it kept is dropped, so its times stay right
  int64_t expected_us = s_.look_t0_ + us_of(static_cast<double>(s_.end_ - s_.look_start_));
  if (!s_.look_audio_ || std::llabs(first_us - expected_us) > kReanchorUs) {
    s_.look_audio_ = true;
    s_.look_start_ = s_.end_;
    s_.look_t0_ = first_us;
  }
  for (size_t i = 0; i < n; ++i) ring_[static_cast<size_t>(s_.end_ + static_cast<int64_t>(i)) % kRing] = samples[i];
  s_.end_ += static_cast<int64_t>(n);
  listen_onsets();
  look_ahead();
}

// Every note, named at its attack (MicListener) ----------------------------------------

void Hearing::listen_onsets() {
  while ((s_.frame_index_ + 1) * static_cast<int64_t>(kHop) + static_cast<int64_t>(kOnsetFrame) <= s_.end_) {
    int64_t start = s_.frame_index_ * static_cast<int64_t>(kHop);
    read(start, kOnsetFrame, frame_);
    hann_magnitudes(frame_, kOnsetFrame, kOnsetFrame, work_, onset_);
    if (s_.have_prev_) {
      float flux = attack_flux();
      if (flux > 0 && s_.pending_count_ < kPending) s_.pending_[s_.pending_count_++] = {attack_sample(start), flux};
    }
    std::copy_n(static_cast<float*>(onset_), kOnsetFrame / 2 + 1, static_cast<float*>(prev_onset_));
    s_.have_prev_ = true;
    ++s_.frame_index_;
    resolve_pending();
  }
}

float Hearing::attack_flux() {
  float flux = 0, energy = 0, prev_energy = 0;
  for (size_t k = 0; k <= kOnsetFrame / 2; ++k) {
    flux += std::max(0.0f, std::log1p(onset_[k]) - std::log1p(prev_onset_[k]));
    energy += onset_[k] * onset_[k];
    prev_energy += prev_onset_[k] * prev_onset_[k];
  }
  bool louder = energy > 1.1f * prev_energy;
  // the quietest level heard, rising slowly: compared first, so an attack cannot raise its bar
  bool above_room = !s_.have_floor_ || energy > 10 * s_.floor_;
  float quiet = std::max(energy, 1e-10f);
  s_.floor_ = s_.have_floor_ ? std::min(s_.floor_ * 1.002f, quiet) : quiet;
  s_.have_floor_ = true;
  float sorted[kNoteFluxKept];
  for (size_t i = 0; i < s_.note_flux_count_; ++i) {  // insertion sort: a few at most
    size_t j = i;
    for (; j > 0 && sorted[j - 1] > s_.note_flux_[i]; --j) sorted[j] = sorted[j - 1];
    sorted[j] = s_.note_flux_[i];
  }
  float median = s_.note_flux_count_ == 0 ? 0.0f
                 : s_.note_flux_count_ % 2 ? sorted[s_.note_flux_count_ / 2]
                                        : 0.5f * (sorted[s_.note_flux_count_ / 2 - 1] + sorted[s_.note_flux_count_ / 2]);
  bool attack = louder && above_room && flux > kFluxThreshold * median && flux > 5.0f;
  return attack ? flux : 0.0f;
}

int64_t Hearing::attack_sample(int64_t frame_start) {
  // the first sample above half of the level the attack reaches
  int64_t lo = std::max<int64_t>(0, frame_start - static_cast<int64_t>(kHop));
  size_t n = static_cast<size_t>(frame_start + static_cast<int64_t>(kOnsetFrame + kHop) - lo);
  float* region = work_;
  for (size_t i = 0; i < n; ++i) region[i] = std::fabs(sample(lo + static_cast<int64_t>(i)));
  float before = 0;
  if (n > kHop) {  // numpy's percentile 90, interpolated
    float* first = work_ + n;
    std::copy(region, region + kHop, first);
    std::sort(first, first + kHop);
    double at = 0.9 * (kHop - 1);
    size_t i = static_cast<size_t>(at);
    before = static_cast<float>(first[i] + (at - static_cast<double>(i)) * (first[i + 1] - first[i]));
  }
  float peak = *std::max_element(region, region + n);
  float threshold = before + 0.5f * (peak - before);
  size_t i = 0;
  while (region[i] < threshold) ++i;
  return lo + static_cast<int64_t>(i);
}

void Hearing::resolve_pending() {
  size_t kept = 0;
  for (size_t p = 0; p < s_.pending_count_; ++p) {
    Attack a = s_.pending_[p];
    if (a.start + static_cast<int64_t>(std::max(kSettle + kFrame, kHold + kLook)) > s_.end_) {
      s_.pending_[kept++] = a;
      continue;
    }
    Heard note;
    if (!name_note(a.start, note)) continue;
    s_.last_onset_us_ = note.t_us;
    if (!bottle_struck_near(note.t_us)) {  // the bottle's attack is no piano's
      s_.note_flux_[s_.note_flux_next_] = a.flux;
      s_.note_flux_next_ = (s_.note_flux_next_ + 1) % kNoteFluxKept;
      s_.note_flux_count_ = std::min(s_.note_flux_count_ + 1, kNoteFluxKept);
    }
    out_->heard(note);
  }
  s_.pending_count_ = kept;
}

bool Hearing::name_note(int64_t start, Heard& note) {
  int64_t t_us = time_of(start);
  if (t_us - s_.last_onset_us_ <= kMinGapUs) return false;  // the note just heard, still rising
  bool after_sound = start >= static_cast<int64_t>(kFrame);  // only what is new at this attack
  if (after_sound) {  // first: the spectrum below is computed in work_ itself
    read(start - static_cast<int64_t>(kFrame), kFrame, frame_);
    hann_magnitudes(frame_, kFrame, kMaxFft, work_, before_);
  }
  read(start + static_cast<int64_t>(kSettle), kFrame, frame_);
  double square = 0;
  for (size_t i = 0; i < kFrame; ++i) square += frame_[i] * frame_[i];
  float level = static_cast<float>(std::sqrt(square / kFrame));
  hann_magnitudes(frame_, kFrame, kMaxFft, work_, spectrum());
  if (after_sound)
    for (size_t k = 0; k < kSpectrum; ++k) spectrum()[k] = std::max(0.0f, spectrum()[k] - before_[k]);
  uint8_t pitch;
  if (bottle_struck_near(t_us)) {
    // the new energy includes the bottle: mask its partials and see what is left
    float full = best_pitch().salience;
    mask_ringing(t_us);
    Pitch left = best_pitch();
    pitch = left.pitch;
    if (left.salience < kResidualRatio * full && !holds(start, pitch)) return false;
  } else {
    pitch = best_pitch().pitch;
    if (!holds(start, pitch)) return false;  // speech, a knock, a cough: no piano note
  }
  int64_t heard_until = time_of(start + static_cast<int64_t>(kHold + kLook));
  if (struck_on(pitch, t_us, heard_until, 1, false)) return false;  // that bottle holds
  int vel = static_cast<int>(30 + 97 * std::min(1.0f, level / 0.3f));
  note = {t_us, pitch, static_cast<uint8_t>(std::clamp(vel, 1, 127)), false};
  return true;
}

float Hearing::peak(float hz) const {
  double lo = hz * std::pow(2.0, -0.5 / 12) * kMaxFft / kRate;
  double hi = hz * std::pow(2.0, 0.5 / 12) * kMaxFft / kRate;
  size_t k = static_cast<size_t>(std::ceil(lo));
  size_t last = std::min(static_cast<size_t>(std::floor(hi)), kSpectrum - 1);
  float best = 0;
  for (; k <= last; ++k) best = std::max(best, spectrum()[k]);
  return best;
}

Hearing::Pitch Hearing::best_pitch() const {
  float loudest = *std::max_element(spectrum(), spectrum() + kSpectrum);
  Pitch best{kPianoLow, 0.0f};
  for (int midi = kPianoLow; midi <= kPianoHigh; ++midi) {
    float f0 = static_cast<float>(midi_to_hz(midi));
    float fundamental = peak(f0);
    // a harmonic sum; a candidate with almost nothing at its own fundamental is discounted,
    // which stops a note from being heard an octave too low
    float salience = fundamental;
    for (int h = 2; h <= 5; ++h) salience += peak(f0 * h) / h;
    if (fundamental < 0.1f * loudest) salience *= 0.5f;
    if (salience > best.salience) best = {static_cast<uint8_t>(midi), salience};
  }
  // the fundamental can be cancelled (a bottle ringing on the same note): if the note an
  // octave down has its 3rd harmonic, which the higher note cannot make, it is the one
  int lower = best.pitch - 12;
  if (lower >= kPianoLow) {
    float f_low = static_cast<float>(midi_to_hz(lower));
    if (peak(3 * f_low) >= 0.3f * peak(static_cast<float>(midi_to_hz(best.pitch))) && peak(5 * f_low) > 0)
      return {static_cast<uint8_t>(lower), best.salience};
  }
  return best;
}

void Hearing::mask_ringing(int64_t t_us) {
  int64_t ring_us = static_cast<int64_t>(bot_.decay_ms * 1000);
  double lo = std::pow(2.0, -kMaskSemitones / 12), hi = std::pow(2.0, kMaskSemitones / 12);
  for (size_t i = 0; i < s_.strike_count_; ++i) {
    const Strike& s = s_.strikes_[i];
    if (!(s.t_us - kRobotWindowUs <= t_us && t_us <= s.t_us + ring_us)) continue;  // struck or ringing
    for (size_t p = 0; p < bot_.partial_count; ++p) {
      double centre = s.hz * bot_.partials[p];
      size_t k = static_cast<size_t>(std::ceil(centre * lo * kMaxFft / kRate));
      size_t last = std::min(static_cast<size_t>(std::floor(centre * hi * kMaxFft / kRate)), kSpectrum - 1);
      for (; k <= last; ++k) spectrum()[k] = 0;
    }
  }
}

bool Hearing::holds(int64_t start, uint8_t pitch) {
  // the note and its overtones stand clear at once and still a moment later: a string
  // holds its pitch; a voice glides and a knock is gone
  for (size_t at : {size_t{0}, kHold}) {
    read(start + static_cast<int64_t>(at), kLook, frame_);
    if (!is_note(frame_, pitch, time_of(start + static_cast<int64_t>(at + kLook)))) return false;
  }
  return true;
}

bool Hearing::bottle_struck_near(int64_t t_us) const {
  for (size_t i = 0; i < s_.strike_count_; ++i)
    if (std::llabs(s_.strikes_[i].t_us - t_us) <= kRobotWindowUs) return true;
  return false;
}

// The notes waited for (ExpectedNotes) -------------------------------------------------

float Hearing::centre_and_window(float* frame) const {
  double sum = 0;
  for (size_t i = 0; i < kLook; ++i) sum += frame[i];
  float mean = static_cast<float>(sum / kLook);
  double square = 0;
  Hann hann(kLook);
  for (size_t i = 0; i < kLook; ++i) {
    float centred = frame[i] - mean;
    square += centred * centred;
    frame[i] = centred * hann.next();
  }
  return static_cast<float>(square / kLook);
}

void Hearing::look_ahead() {
  while (s_.end_ - s_.look_start_ >= static_cast<int64_t>(kLook)) {
    look(s_.look_start_, s_.look_t0_ + us_of(kLook));
    s_.look_start_ += kLookHop;
    s_.look_t0_ += us_of(kLookHop);
  }
}

void Hearing::look(int64_t pos, int64_t end_us) {
  read(pos, kLook, frame_);
  float energy = centre_and_window(frame_);
  s_.look_floor_ = s_.look_floor_ <= 0 ? energy : std::min(energy, s_.look_floor_);
  if (energy > s_.look_floor_) s_.look_floor_ += (energy - s_.look_floor_) * 0.002f;  // down fast, up slowly
  bool loud = energy > kSensitivity * std::max(s_.look_floor_, 1e-9f);
  const Look* prev = s_.history_count_ ? &s_.history_[s_.history_count_ - 1] : nullptr;
  learn(frame_, energy, prev);
  if (prev) {
    read(prev->pos, kLook, work_);
    centre_and_window(work_);
    judge_all(frame_, energy, loud, end_us, work_, prev->energy);
  }
  // At most nine looks end within half a second; this one makes ten (kHistory: 12).
  s_.history_[s_.history_count_++] = {pos, energy, loud, end_us};
  size_t old = 0;
  while (old < s_.history_count_ && s_.history_[old].end_us < end_us - kHistoryUs) ++old;
  std::copy(s_.history_ + old, s_.history_ + s_.history_count_, s_.history_);
  s_.history_count_ -= old;
  s_.strikes_after_us_ = end_us - 1000000;
}

void Hearing::expect(const uint8_t* pitches, size_t n, int64_t since_us, HeardSink& out) {
  out_ = &out;
  s_.target_count_ = 0;
  for (size_t i = 0; i < n; ++i) {
    if (std::find(s_.targets_, s_.targets_ + s_.target_count_, pitches[i]) == s_.targets_ + s_.target_count_)
      s_.targets_[s_.target_count_++] = pitches[i];
  }
  std::sort(s_.targets_, s_.targets_ + s_.target_count_);
  s_.since_us_ = since_us;
  for (size_t t = 0; t < s_.target_count_; ++t) {
    s_.heard_[t] = false;
    s_.attack_[t] = -1;
  }
  for (size_t i = 1; i < s_.history_count_; ++i) {
    const Look& prev = s_.history_[i - 1];
    const Look& look = s_.history_[i];
    read(look.pos, kLook, frame_);
    centre_and_window(frame_);
    read(prev.pos, kLook, work_);
    centre_and_window(work_);
    judge_all(frame_, look.energy, look.loud, look.end_us, work_, prev.energy);
  }
}

void Hearing::judge_all(const float* frame, float energy, bool loud, int64_t end_us,
                        const float* prev, float prev_energy) {
  Rings rings;
  ringing(end_us, true, rings);
  for (size_t t = 0; t < s_.target_count_; ++t)
    if (!s_.heard_[t]) judge(t, frame, energy, loud, end_us, prev, prev_energy, rings);
}

void Hearing::judge(size_t target, const float* frame, float energy, bool loud, int64_t end_us,
                    const float* prev, float prev_energy, const Rings& rings) {
  uint8_t pitch = s_.targets_[target];
  bool ok = false, hidden = false, prev_ok = false, prev_hidden = false;
  float strength = evidence(frame, pitch, energy, rings, ok, hidden);
  float before = evidence(prev, pitch, prev_energy, rings, prev_ok, prev_hidden);
  int64_t pressed_us = end_us - kLookHopUs;  // the press came within the newest hop
  if (pressed_us < s_.since_us_) return;  // before the wait: the note before, still sounding
  if (loud && strength > kAttackRatio * before) s_.attack_[target] = 0;  // a fresh press
  else if (s_.attack_[target] >= 0) ++s_.attack_[target];
  int since = s_.attack_[target];
  if (since < 0 || since > (hidden ? kHiddenFrames : kPlayedFrames)) return;  // none, or long ago
  int64_t when = pressed_us - since * kLookHopUs;
  if (loud && ok && !struck_on(pitch, when, pressed_us, 3, true)) {
    s_.heard_[target] = true;
    out_->heard({when, pitch, 0, true});
    if (s_.target_count_ == 1) {  // heard alone: learn how this piano sounds it
      s_.learning_pitch_ = pitch;
      s_.learning_left_ = 5;
    }
  }
}

float Hearing::power(const float* frame, float hz) const {
  // the power of one frequency in the look (a sine of amplitude A: about A^2 / 2)
  if (hz < 25 || hz > 0.47 * kRate) return 0.0f;
  double step = -kTwoPi * hz / kRate;
  float re = 0, im = 0;
  for (size_t i = 0; i < kLook;) {  // the phasor, exact every 256 samples
    float c = static_cast<float>(std::cos(step * static_cast<double>(i)));
    float s = static_cast<float>(std::sin(step * static_cast<double>(i)));
    float dc = static_cast<float>(std::cos(step)), ds = static_cast<float>(std::sin(step));
    for (size_t end = std::min(kLook, i + 256); i < end; ++i) {
      re += frame[i] * c;
      im += frame[i] * s;
      float next = c * dc - s * ds;
      s = c * ds + s * dc;
      c = next;
    }
  }
  constexpr double window_sum = (kLook - 1) / 2.0;
  return static_cast<float>(2.0 * (static_cast<double>(re) * re + static_cast<double>(im) * im) /
                            (window_sum * window_sum));
}

float Hearing::evidence(const float* frame, uint8_t pitch, float energy, const Rings& rings,
                        bool& ok, bool& hidden) const {
  hidden = false;
  if (s_.target_count_ <= 1) {
    float on;
    ok = alone(frame, pitch, energy, rings, on);
    return on;
  }
  float shared;
  if (hidden_evidence(frame, pitch, energy, ok, shared)) {
    hidden = true;
    return shared;
  }
  return played_evidence(frame, pitch, energy, ok);
}

bool Hearing::hidden_evidence(const float* frame, uint8_t pitch, float energy, bool& ok,
                              float& shared) const {
  for (size_t t = 0; t < s_.target_count_; ++t) {
    uint8_t lower = s_.targets_[t];
    int d = pitch - lower;
    int m = d == 12 ? 2 : d == 19 ? 3 : d == 24 ? 4 : 0;
    if (!m) continue;
    float ratio = hidden_ratio(frame, lower, m, shared);
    float base = learned_ratio(lower, m);
    float need = base ? kHiddenVsLearned * base : kHiddenDefault[m - 2];
    ok = ratio > need && shared > kChordShare * energy;
    return true;
  }
  return false;
}

float Hearing::played_evidence(const float* frame, uint8_t pitch, float energy, bool& ok) const {
  float on = 0, side = 0, odd = 0, even = 0;
  int used = 0;
  bool any_odd = false;
  double f = midi_to_hz(pitch);
  for (int h = 1; h <= 5; ++h) {
    if (f * h > 0.45 * kRate || shared_overtone(pitch, h, pitch)) continue;
    float p = power(frame, static_cast<float>(f * h));
    on += p;
    ++used;
    side += std::max(power(frame, static_cast<float>(f * h * kSemitone)),
                     power(frame, static_cast<float>(f * h / kSemitone)));
    if (h % 2) {
      odd += p;
      any_odd = true;
    } else {
      even += p;
    }
  }
  bool odd_ok = !any_odd || odd > kOddRatio * even;
  ok = used > 0 && on > kChordShare * energy && on > kMatchRatio * side && odd_ok;
  return on;
}

bool Hearing::alone(const float* frame, uint8_t pitch, float energy, const Rings& rings,
                    float& on) const {
  // the note's power, its neighbouring semitones', the octave below's and its odd and
  // even overtones'; a bottle ringing is no evidence of another note
  auto other = [&](double hz) {
    for (size_t i = 0; i < rings.count; ++i)
      if (std::fabs(rings.hz[i] - hz) < kSameHz * hz) return 0.0f;
    return power(frame, static_cast<float>(hz));
  };
  double f = midi_to_hz(pitch);
  float p[6] = {};
  for (int h = 1; h <= 5; ++h) p[h] = power(frame, static_cast<float>(f * h));
  float side = 0;
  on = 0;
  for (int h = 1; h <= 3; ++h) {
    if (f * h > 0.45 * kRate) break;
    on += p[h];
    side += std::max(other(f * h * kSemitone), other(f * h / kSemitone));
  }
  float low = other(f * 0.5) + other(f * 1.5) + other(f * 2.5);
  float odd = p[1] + p[3] + p[5], even = p[2] + p[4];
  return on > kMinShare * energy && on > kMatchRatio * side && odd >= kOddRatio * even &&
         on >= kOctaveRatio * low;
}

bool Hearing::is_note(float* raw, uint8_t pitch, int64_t ringing_at) {
  float energy = centre_and_window(raw);
  Rings rings;
  ringing(ringing_at, false, rings);
  float on;
  return alone(raw, pitch, energy, rings, on);
}

bool Hearing::shared_overtone(uint8_t pitch, int h, uint8_t except) const {
  double fh = midi_to_hz(pitch) * h;
  for (size_t t = 0; t < s_.target_count_; ++t) {
    if (s_.targets_[t] == except) continue;
    for (int k = 1; k <= 10; ++k)
      if (std::fabs(midi_to_hz(s_.targets_[t]) * k - fh) < kSharedCents * fh) return true;
  }
  return false;
}

float Hearing::hidden_ratio(const float* frame, uint8_t lower, int m, float& shared) const {
  double f = midi_to_hz(lower);
  float own = 0;
  shared = 0;
  for (int k = 1; k <= 8; ++k) {
    if (f * k > 0.45 * kRate) break;
    (k % m == 0 ? shared : own) += power(frame, static_cast<float>(f * k));
  }
  return shared / (own + 1e-12f);
}

void Hearing::learn(const float* frame, float energy, const Look* prev) {
  if (s_.learning_pitch_ < 0) return;
  if (prev && energy > kAttackRatio * prev->energy) {  // a new key: stop learning
    s_.learning_pitch_ = -1;
    return;
  }
  for (int m = 2; m <= 4; ++m) {
    float shared;
    float ratio = hidden_ratio(frame, static_cast<uint8_t>(s_.learning_pitch_), m, shared);
    float& kept = s_.learned_[s_.learning_pitch_][m - 2];
    kept = std::max(kept, ratio);
  }
  if (--s_.learning_left_ == 0) s_.learning_pitch_ = -1;
}

float Hearing::learned_ratio(uint8_t pitch, int m) const {
  for (int d = 0; d < 4; ++d)
    for (int q : {pitch - d, pitch + d})
      if (q >= 0 && q < 128 && s_.learned_[q][m - 2]) return s_.learned_[q][m - 2];
  return 0.0f;
}

// The bottles -------------------------------------------------------------------------

void Hearing::bottle_struck(int64_t t_us, int32_t steps) {
  for (size_t i = 0; i < bot_.note_count; ++i)
    if (bot_.notes[i].steps == steps) return sounds(t_us + static_cast<int64_t>(bot_.latency_ms * 1000), bot_.notes[i]);
}

bool Hearing::bottle_sounds(int64_t t_us, uint8_t pitch) {
  for (size_t i = 0; i < bot_.note_count; ++i) {
    if (bot_.notes[i].midi != pitch) continue;
    sounds(t_us, bot_.notes[i]);
    return true;
  }
  return false;
}

void Hearing::sounds(int64_t t_us, const CarriageNote& note) {
  s_.strikes_[s_.strike_next_] = {t_us, static_cast<float>(note.hz)};
  s_.strike_next_ = (s_.strike_next_ + 1) % kStrikes;
  s_.strike_count_ = std::min(s_.strike_count_ + 1, kStrikes);
}

bool Hearing::counts(const Strike& s, bool waiting) const {
  return !waiting || s.t_us > s_.strikes_after_us_;
}

void Hearing::ringing(int64_t t_us, bool waiting, Rings& out) const {
  int64_t ring_us = static_cast<int64_t>(bot_.decay_ms * 1000);
  out.count = 0;
  for (size_t i = 0; i < s_.strike_count_; ++i) {
    const Strike& s = s_.strikes_[i];
    if (!counts(s, waiting) || t_us < s.t_us || t_us > s.t_us + ring_us) continue;
    for (size_t p = 0; p < bot_.partial_count; ++p)
      out.hz[out.count++] = static_cast<float>(s.hz * bot_.partials[p]);
  }
}

bool Hearing::struck_on(uint8_t pitch, int64_t from_us, int64_t to_us, int overtones, bool waiting) const {
  double f = midi_to_hz(pitch);
  for (size_t i = 0; i < s_.strike_count_; ++i) {
    const Strike& s = s_.strikes_[i];
    if (!counts(s, waiting) || s.t_us < from_us - kBottleWindowUs || s.t_us > to_us + kBottleWindowUs)
      continue;
    for (size_t p = 0; p < bot_.partial_count; ++p)
      for (int h = 1; h <= overtones; ++h)
        if (std::fabs(s.hz * bot_.partials[p] - f * h) < kSameHz * f * h) return true;
  }
  return false;
}

}  // namespace duet
