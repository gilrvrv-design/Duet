// The rig's ears (spec §5.6 FR-H1, FR-H2): what the microphone by the piano hears, as the
// notes the pianist plays. A port of the Hub's listeners, which stay the reference and
// are checked against this one (tests/conformance/test_hearing.py):
//
// - every note played, named at its attack (duet.listener.mic.MicListener), for follow
//   mode and the record;
// - the notes wait mode waits for, which also hears chords (duet.listener.expected,
//   KeyGlow's method).
//
// The bottles ring in the piano's range. The rig knows when it struck each one and how
// it sounds, so a bottle is not taken for the pianist.
//
// Its buffers are its own (about 100 KB), so a board has one only where a microphone is
// wired (DUET_MICROPHONE).
#pragma once
#include <cstddef>
#include <cstdint>
#include <memory>
#include <new>

#include "duet_fft.hpp"
#include "duet_instrument_table.hpp"

namespace duet {

constexpr int32_t kHearingRate = 22050;  // samples a second: enough for piano and bottles
constexpr uint8_t kPianoLow = 48, kPianoHigh = 84;  // duet.music.pitch.HEARD_RANGE (checked)
constexpr size_t kMaxExpected = 10;  // notes waited for at once: one for each finger

// A note heard: named at its attack, or one of the notes waited for (`expected`, with
// no velocity).
struct Heard {
  int64_t t_us;  // when it was pressed, on the device clock
  uint8_t pitch;
  uint8_t vel;  // 0 for an expected note
  bool expected;
};

class HeardSink {
 public:
  virtual void heard(const Heard& note) = 0;

 protected:
  ~HeardSink() = default;
};

// An array on the heap, taken while it is needed and given back after: read and written
// as the array it points to.
template <class T>
class Buffer {
 public:
  bool take(size_t n) {
    p_.reset(new (std::nothrow) T[n]());
    return p_ != nullptr;
  }
  void give_back() { p_.reset(); }
  operator T*() const { return p_.get(); }

 private:
  std::unique_ptr<T[]> p_;
};

class Hearing {
 public:
  explicit Hearing(const CarriageInstrument& bot) : bot_(bot) {}

  // A new listening: nothing heard before it counts. Its work space (about 100 KB) is
  // taken now, in pieces of at most 32 KB, and given back by stop(), so a board keeps it
  // only while it listens (an encrypted link needs some 40 KB meanwhile). False if the
  // memory is not there.
  bool start();
  void stop();  // gives the work space back
  // Samples heard from `first_us` on, at kHearingRate a second; each note heard goes to `out`.
  void feed(const int16_t* samples, size_t n, int64_t first_us, HeardSink& out);
  // The bot struck the note its carriage is at (`steps`), if it is at one, at `t_us`;
  // it sounds the striker's latency later.
  void bottle_struck(int64_t t_us, int32_t steps);
  // A bottle another board strikes, as the Hub tells: it sounds `pitch` at `t_us`. False
  // if no bottle sounds that note.
  bool bottle_sounds(int64_t t_us, uint8_t pitch);
  // Wait mode: listen for these notes, pressed at `since_us` or later. What was heard in
  // the last moments is judged again, so a press just before the wait began counts.
  void expect(const uint8_t* pitches, size_t n, int64_t since_us, HeardSink& out);

  // Lengths, in samples (the Python listeners' FRAME, ONSET_FRAME, HOP, ...).
  static constexpr size_t kFrame = 2048, kOnsetFrame = 1024, kHop = 256, kHold = 1024;
  static constexpr size_t kLook = 2822;     // round(0.128 s * rate): one look, wait mode
  static constexpr size_t kLookHop = 1411;  // round(0.064 s * rate)
  static constexpr size_t kRing = 16384;    // audio kept: 0.74 s
  // The most samples one feed() gives: the microphone reads kSoundSamples at a time, the
  // conformance CLI 512.
  static constexpr size_t kMaxFeed = 1024;

 private:
  struct Strike {
    int64_t t_us;  // when it sounds
    float hz;      // its note, as measured
  };
  struct Look {  // one look at the sound in wait mode
    int64_t pos;  // its first sample
    float energy;
    bool loud;
    int64_t end_us;
  };
  struct Pitch {
    uint8_t pitch;
    float salience;
  };
  // The last ones struck: more than ring at once, and those the Hub tells of ahead of time.
  static constexpr size_t kStrikes = 64;
  static constexpr size_t kPending = 16;   // attacks waiting to be named
  static constexpr size_t kNoteFluxKept = 5;  // the last notes' attacks: MicListener's
  static constexpr size_t kHistory = 12;   // looks kept: half a second, and the next
  static constexpr size_t kSpectrum = kMaxFft / 2 + 1;

  // the audio
  float sample(int64_t pos) const { return ring_[static_cast<size_t>(pos) % kRing] / 32768.0f; }
  void read(int64_t from, size_t n, float* out) const;
  int64_t time_of(int64_t sample) const;

  // every note, named at its attack
  void listen_onsets();
  float attack_flux();
  int64_t attack_sample(int64_t frame_start);
  void resolve_pending();
  bool name_note(int64_t start, Heard& note);
  Pitch best_pitch() const;
  float peak(float hz) const;
  void mask_ringing(int64_t t_us);
  bool holds(int64_t start, uint8_t pitch);
  bool bottle_struck_near(int64_t t_us) const;
  void sounds(int64_t t_us, const CarriageNote& note);  // a bottle, at `t_us`

  // the notes waited for
  void look_ahead();
  void look(int64_t pos, int64_t end_us);
  struct Rings {  // the frequencies of the bottles ringing
    float hz[kStrikes * kMaxPartials];
    size_t count;
  };
  void judge_all(const float* frame, float energy, bool loud, int64_t end_us, const float* prev,
                 float prev_energy);
  void judge(size_t target, const float* frame, float energy, bool loud, int64_t end_us,
             const float* prev, float prev_energy, const Rings& rings);
  // How strongly `pitch` is in the frame (ExpectedNotes._evidence); in `ok` whether it
  // counts as played there, in `hidden` whether it hides in a lower expected note's
  // overtones.
  float evidence(const float* frame, uint8_t pitch, float energy, const Rings& rings, bool& ok,
                 bool& hidden) const;
  // Whether `pitch` is an octave, a twelfth or two octaves above another expected note,
  // hidden in its overtones: then the power they share in `shared`, and in `ok` whether
  // it counts as played.
  bool hidden_evidence(const float* frame, uint8_t pitch, float energy, bool& ok,
                       float& shared) const;
  // A note among others expected: the power of its overtones that no other shares, and
  // in `ok` whether that counts as played (above its neighbours, odd overtones present).
  float played_evidence(const float* frame, uint8_t pitch, float energy, bool& ok) const;
  bool alone(const float* frame, uint8_t pitch, float energy, const Rings& rings, float& on) const;
  bool is_note(float* raw, uint8_t pitch, int64_t ringing_at);
  float power(const float* frame, float hz) const;
  float hidden_ratio(const float* frame, uint8_t lower, int m, float& shared) const;
  bool shared_overtone(uint8_t pitch, int h, uint8_t except) const;
  void learn(const float* frame, float energy, const Look* prev);
  float learned_ratio(uint8_t pitch, int m) const;
  float centre_and_window(float* frame) const;  // its energy

  // the bottles
  // The bottles ringing at t_us; `waiting`: those wait mode still knows of.
  void ringing(int64_t t_us, bool waiting, Rings& out) const;
  bool struck_on(uint8_t pitch, int64_t from_us, int64_t to_us, int overtones, bool waiting) const;
  bool counts(const Strike& s, bool waiting) const;  // a strike wait mode still knows of

  const CarriageInstrument& bot_;
  HeardSink* out_ = nullptr;  // where the notes heard now go

  Buffer<int16_t> ring_;  // kRing
  struct Attack {
    int64_t start;
    float flux;
  };
  // What one listening has heard: start() begins it again.
  struct State {
    int64_t end_ = 0;  // absolute position after the last sample

    // named notes (MicListener)
    int64_t buffer_t0_ = 0;
    int64_t frame_index_ = 0;
    bool have_prev_ = false;
    bool have_floor_ = false;
    float floor_ = 0;
    float note_flux_[kNoteFluxKept] = {};
    size_t note_flux_count_ = 0, note_flux_next_ = 0;
    int64_t last_onset_us_ = INT64_MIN / 2;
    Attack pending_[kPending] = {};
    size_t pending_count_ = 0;

    // expected notes (ExpectedNotes)
    bool look_audio_ = false;  // audio since the last anchor
    int64_t look_start_ = 0;   // the next look's first sample
    int64_t look_t0_ = 0;      // its time
    float look_floor_ = 0;
    Look history_[kHistory] = {};
    size_t history_count_ = 0;
    int64_t strikes_after_us_ = INT64_MIN / 2;  // wait mode forgets strikes before this
    uint8_t targets_[kMaxExpected] = {};
    size_t target_count_ = 0;
    int64_t since_us_ = 0;
    bool heard_[kMaxExpected] = {};
    int attack_[kMaxExpected] = {};  // looks since its press; -1: none
    float learned_[128][3] = {};     // by pitch and m - 2: a note's overtone balance, alone
    int learning_pitch_ = -1;
    int learning_left_ = 0;

    Strike strikes_[kStrikes] = {};
    size_t strike_count_ = 0, strike_next_ = 0;
  };
  State s_;

  // work space. work_ is shared, one use at a time: the FFT's scratch, a look's frame
  // before (wait mode), and the spectrum a note is named from, which the FFT computes in
  // place (spectrum_). A buffer each would cost another 32 KB.
  Buffer<float> work_;  // kMaxFft
  float* spectrum() const { return work_; }
  Buffer<float> before_;      // kSpectrum: the sound before its attack
  Buffer<float> onset_;       // kOnsetFrame / 2 + 1
  Buffer<float> prev_onset_;  // kOnsetFrame / 2 + 1
  Buffer<float> frame_;       // kLook
};

}  // namespace duet
