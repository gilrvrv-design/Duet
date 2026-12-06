#include "duet_xylophone_demo.hpp"

#include <cmath>
#include <cstdarg>
#include <cstdio>

namespace duet {

XylophoneDemo::XylophoneDemo(CarriageHal& hal, DemoLog& log, const Config& config,
                             const DemoSong& song)
    : hal_(hal), log_(log), config_(config), song_(song), striker_(hal, *this, config) {}

void XylophoneDemo::toggle(int64_t now_us) {
  if (state_ == State::Idle) {
    say("homing, then the sequence");
    plays_ = true;
    home(now_us);
  } else {
    stop("stopped");
  }
}

void XylophoneDemo::home_only(int64_t now_us) {
  if (state_ != State::Idle) stop("stopped");  // never a move while the hammer is out
  say("homing");
  plays_ = false;
  home(now_us);
}

void XylophoneDemo::poll(int64_t now_us) {
  striker_.poll(now_us);
  if (state_ == State::Idle) return;
  striker_.check(now_us);  // homing; a stall or a timeout arrives as fault() or halt()
  // Homed, and at a standstill: the stepper takes a moment to stop at the sensor.
  if (state_ == State::Homing && striker_.homed() && !hal_.is_moving()) {
    say("homed");
    if (plays_) {
      next_ = 0;
      due_us_ = now_us;  // the first note: as soon as the carriage is there
      move_to_next();
    } else {
      state_ = State::Idle;
    }
  } else if (state_ == State::Moving && !hal_.is_moving() && now_us >= due_us_) {
    strike(now_us);
  } else if (state_ == State::Sounding && striker_.at_rest()) {
    if (++next_ == song_.count) {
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

void XylophoneDemo::fault(const char* code, const char* detail) {
  say("FAULT %s: %s", code, detail);
  faulted_ = true;  // poll() stops the demo
}

void XylophoneDemo::halt(const char* code, const char* detail) {
  striker_.distrust();
  fault(code, detail);
}

void XylophoneDemo::home(int64_t now_us) {
  striker_.distrust();  // every play homes afresh: the old count is not checked against
  state_ = State::Homing;
  striker_.start_homing(now_us);
}

void XylophoneDemo::move_to_next() {
  Command c;
  c.type = Type::MoveAt;
  c.target_steps = static_cast<int32_t>(std::lround(
      (song_.first_bar_mm + static_cast<float>(song_.notes[next_].bar) * song_.bar_spacing_mm) *
      config_.steps_per_mm));
  c.v_max_mm_s = song_.speed_mm_s;
  c.a_max_mm_s2 = song_.accel_mm_s2;
  state_ = State::Moving;
  striker_.run(c, 0);
}

void XylophoneDemo::strike(int64_t now_us) {
  if (next_ == 0) due_us_ = now_us;  // the song's clock starts as its first note sounds
  say("note %u, bar %d, %ld ms late", static_cast<unsigned>(next_ + 1), song_.notes[next_].bar,
      static_cast<long>((now_us - due_us_) / 1000));
  Command c;
  c.type = Type::StrikeAt;
  c.pulse_us = song_.strike_us;
  // From when it was due, not from when it sounded: a late note does not delay the rest.
  due_us_ += static_cast<int64_t>(song_.notes[next_].beats * static_cast<float>(song_.beat_us));
  state_ = State::Sounding;
  striker_.run(c, now_us);
}

void XylophoneDemo::stop(const char* why) {
  striker_.quiet();
  state_ = State::Idle;
  say("%s", why);
}

void XylophoneDemo::say(const char* format, ...) {
  char text[120];
  va_list args;
  va_start(args, format);
  std::vsnprintf(text, sizeof text, format, args);
  va_end(args);
  log_.line(text);
}

}  // namespace duet
