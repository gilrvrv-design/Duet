// The xylophone demo (pio run -e xylophone-demo): the carriage homes, then plays the
// short sequence below, alone. For showing and debugging the xylophone only: no Wi-Fi, no
// Hub, no stored songs. It drives the carriage through the same code as the rig's
// firmware (esp32_carriage.h, duet::CarriageStriker), so the soft limits, the strike
// rules and the solenoid's duty limit hold here too.
//
// Start or stop it with the play button, or from the Serial Monitor (115200 baud):
//   p  play the sequence, or stop it        h  home only
// Every step and every fault is printed there.
#include <Arduino.h>
#include <cmath>
#include <esp_timer.h>

#include "xylophone_pins.h"  // from boards/<name>/, chosen by the PlatformIO environment
#include "esp32_carriage.h"
#include "play_button.h"
#include "duet_carriage_striker.hpp"

namespace {

// ---- The xylophone: where its bars are ----------------------------------------------
constexpr float FIRST_BAR_MM = 15.0f;    // from the home sensor to the first bar
constexpr float BAR_SPACING_MM = 40.0f;  // from one bar to the next

// ---- The sequence: which bar (0 is the first), and how many beats until the next -----
struct Note {
  int bar;
  float beats;
};
constexpr Note SEQUENCE[] = {
    {0, 1}, {1, 1}, {2, 1}, {0, 1},  // Frère Jacques, on the first five bars
    {0, 1}, {1, 1}, {2, 1}, {0, 1},
    {2, 1}, {3, 1}, {4, 2},
    {2, 1}, {3, 1}, {4, 2},
};
constexpr int64_t BEAT_US = 700000;  // a note that cannot be reached in time sounds late

// ---- How it moves and strikes --------------------------------------------------------
constexpr float SPEED_MM_S = 200.0f;
constexpr float ACCEL_MM_S2 = 1500.0f;
constexpr int32_t STRIKE_US = 80000;  // long enough for the bench's relay to close

duet::Config demo_config() {
  duet::Config c;
  c.max_pulse_us = STRIKE_US;
  // 100 mm/s. On the bench the motor only buzzed at half this rate (full steps, no load).
  c.homing_speed_steps_s = 8000;
  return c;
}

int64_t now_us() { return esp_timer_get_time(); }

enum class State { Idle, Homing, Moving, Sounding };

class Demo : public duet::Reporter {
 public:
  void begin() {
    hal_.begin_carriage();
    button_.begin();
  }

  void toggle(int64_t now) {
    if (state_ == State::Idle) {
      Serial.println("demo: homing, then the sequence");
      plays_ = true;
      home(now);
    } else {
      stop("stopped");
    }
  }

  void home_only(int64_t now) {
    if (state_ != State::Idle) stop("stopped");  // never a move while the hammer is out
    Serial.println("demo: homing");
    plays_ = false;
    home(now);
  }

  void poll(int64_t now) {
    if (button_.pressed()) toggle(now);
    striker_.poll(now);
    if (state_ == State::Idle) return;
    striker_.check(now);  // homing; a stall or a timeout arrives as fault() or halt()
    // Homed, and at a standstill: the stepper takes a moment to stop at the sensor.
    if (state_ == State::Homing && striker_.homed() && !hal_.is_moving()) {
      Serial.println("demo: homed");
      if (plays_) {
        next_ = 0;
        due_us_ = now;
        move_to_next();
      } else {
        state_ = State::Idle;
      }
    } else if (state_ == State::Moving && !hal_.is_moving() && now >= due_us_) {
      strike(now);
    } else if (state_ == State::Sounding && striker_.at_rest()) {
      if (++next_ == std::size(SEQUENCE)) {
        stop("the sequence is over");
      } else {
        move_to_next();
      }
    }
    if (faulted_) {  // only now, with the striker's own work for this turn done
      faulted_ = false;
      stop("stopped on a fault");
    }
  }

  // duet::Reporter: the striker refused something, or the carriage is not where it should be.
  void fault(const char* code, const char* detail) override {
    Serial.printf("demo: FAULT %s: %s\n", code, detail);
    faulted_ = true;  // poll() stops the demo
  }
  void halt(const char* code, const char* detail) override {
    striker_.distrust();  // the count may be wrong: the next play homes first anyway
    fault(code, detail);
  }
  void report() override {}  // homed: poll() sees it

 private:
  void home(int64_t now) {
    striker_.distrust();  // every play homes afresh: the old count is not checked against
    state_ = State::Homing;
    striker_.start_homing(now);
  }

  void move_to_next() {
    duet::Command c;
    c.type = duet::Type::MoveAt;
    c.target_steps = static_cast<int32_t>(std::lround(
        (FIRST_BAR_MM + static_cast<float>(SEQUENCE[next_].bar) * BAR_SPACING_MM) *
        config_.steps_per_mm));
    c.v_max_mm_s = SPEED_MM_S;
    c.a_max_mm_s2 = ACCEL_MM_S2;
    state_ = State::Moving;
    striker_.run(c, 0);
  }

  void strike(int64_t now) {
    Serial.printf("demo: note %u, bar %d, %ld ms late\n", static_cast<unsigned>(next_),
                  SEQUENCE[next_].bar, static_cast<long>((now - due_us_) / 1000));
    duet::Command c;
    c.type = duet::Type::StrikeAt;
    c.pulse_us = STRIKE_US;
    // From when it was due, not from when it sounded: a late note does not delay the rest.
    due_us_ += static_cast<int64_t>(SEQUENCE[next_].beats * static_cast<float>(BEAT_US));
    state_ = State::Sounding;
    striker_.run(c, now);
  }

  void stop(const char* why) {
    striker_.quiet();
    state_ = State::Idle;
    Serial.printf("demo: %s\n", why);
  }

  Esp32Carriage<duet::CarriageHal> hal_;
  PlayButton button_;
  duet::Config config_ = demo_config();
  duet::CarriageStriker striker_{hal_, *this, config_};
  State state_ = State::Idle;
  bool plays_ = false;  // after homing: the sequence
  bool faulted_ = false;  // a fault was reported since poll() last looked
  size_t next_ = 0;     // the note being moved to, or sounding
  int64_t due_us_ = 0;  // when it should sound
};

Demo demo;

}  // namespace

void setup() {
  Serial.begin(115200);
  demo.begin();
  Serial.println("demo: the xylophone demo. Play button or p: play / stop. h: home.");
}

void loop() {
  int64_t now = now_us();
  int key = Serial.read();
  if (key == 'p') demo.toggle(now);
  if (key == 'h') demo.home_only(now);
  demo.poll(now);
}
