// The xylophone demo: the carriage homes, then plays a short sequence, alone, for showing
// and debugging the xylophone. It drives the carriage through CarriageStriker, so the
// soft limits, the strike rules and the solenoid's duty limit hold. The board gives it
// the hardware, the sequence and somewhere to log (src/main_demo.cpp); the native tests
// run it on the simulated carriage.
#pragma once
#include <cstddef>
#include <cstdint>

#include "duet_carriage_striker.hpp"
#include "duet_config.hpp"
#include "duet_hal.hpp"
#include "duet_instrument.hpp"

namespace duet {

struct DemoNote {
  int bar;      // 0 is the first
  float beats;  // until the next note
};

struct DemoSong {
  const DemoNote* notes;
  size_t count;
  int64_t beat_us;       // a note the carriage cannot reach in time sounds late
  float first_bar_mm;    // from the home sensor to the first bar
  float bar_spacing_mm;  // from one bar to the next
  float speed_mm_s;
  float accel_mm_s2;
  int32_t strike_us;
};

// Where the demo says what it does: one line at a time.
class DemoLog {
 public:
  virtual void line(const char* text) = 0;

 protected:
  ~DemoLog() = default;
};

class XylophoneDemo : private Reporter {
 public:
  XylophoneDemo(CarriageHal& hal, DemoLog& log, const Config& config, const DemoSong& song);

  void toggle(int64_t now_us);     // home, then the sequence; or stop what is running
  void home_only(int64_t now_us);  // stop what is running, then home
  void poll(int64_t now_us);       // every loop
  bool idle() const { return state_ == State::Idle; }

 private:
  enum class State { Idle, Homing, Moving, Sounding };

  // Reporter: the striker refused something, or the carriage is not where it should be.
  void fault(const char* code, const char* detail) override;
  void halt(const char* code, const char* detail) override;
  void report() override {}  // homed: poll() sees it

  void home(int64_t now_us);
  void move_to_next();
  void strike(int64_t now_us);
  void stop(const char* why);
  void say(const char* format, ...) __attribute__((format(printf, 2, 3)));

  CarriageHal& hal_;
  DemoLog& log_;
  const Config& config_;
  const DemoSong& song_;
  CarriageStriker striker_;
  State state_ = State::Idle;
  bool plays_ = false;    // after homing: the sequence
  bool faulted_ = false;  // a fault was reported since poll() last looked
  size_t next_ = 0;       // the note being moved to, or sounding
  int64_t due_us_ = 0;    // when it should sound
};

}  // namespace duet
