#include "duet_carriage_striker.hpp"

#include <cstdio>
#include <cstdlib>

namespace duet {

CarriageStriker::CarriageStriker(CarriageHal& hal, Reporter& reporter, const Config& config)
    : hal_(hal), reporter_(reporter), cfg_(config) {
  for (size_t i = 0; i < kDutySlots; ++i) duty_time_[i] = INT64_MIN / 2;
}

void CarriageStriker::find_bottles(int32_t wanted, int64_t now_us) {
  start_homing(now_us);
  finder_.start(wanted);
}

void CarriageStriker::start_homing(int64_t now_us) {
  finder_.stopped("something else was asked of the rig");
  above_ = Above::Unknown;
  was_homed_ = homed_;
  homed_ = false;
  homing_ = true;
  homing_started_us_ = now_us;
  if (hal_.home_sensor()) {
    finish_homing();
  } else {
    hal_.move_to(-cfg_.travel_steps * 2, cfg_.homing_speed_steps_s, cfg_.homing_accel_steps_s2);
  }
}

void CarriageStriker::finish_homing() {
  hal_.stop();
  int32_t off = hal_.position();  // where the count has the sensor: 0 if no step was lost
  hal_.set_position(0);
  homing_ = false;
  homed_ = true;
  target_steps_ = 0;
  reporter_.report();
  if (was_homed_ && std::abs(off) > cfg_.lost_steps_tolerance) {
    char detail[kMaxMessage + 1];  // within a fault message
    std::snprintf(detail, sizeof detail, "the carriage was %ld steps from its count; recounted",
                  static_cast<long>(off));
    reporter_.fault("LOST_STEPS", detail);
  }
}

void CarriageStriker::poll(int64_t now_us) {
  if (pulse_end_us_ >= 0 && now_us >= pulse_end_us_) {
    hal_.solenoid(false);
    pulse_end_us_ = -1;
  }
}

// Takes the distance sensor's readings. One made while the carriage stands still says
// what is above it there; a move forgets that, so a strike just after arriving, before
// the sensor has read again, is not judged by what it passed on the way.
void CarriageStriker::watch_above(int64_t now_us) {
  int32_t mm = 0;
  if (hal_.distance_reading(mm)) {
    last_reading_us_ = now_us;
    sensor_silent_ = false;
    const bool bottle = mm > 0 && mm < cfg_.bottle_near_mm;
    finder_.reading(bottle, hal_.position());
    if (!hal_.is_moving()) above_ = bottle ? Above::Bottle : Above::Nothing;
  } else if (cfg_.bottle_near_mm > 0 && !sensor_silent_ &&
             now_us - last_reading_us_ > cfg_.sensor_silent_us) {
    sensor_silent_ = true;
    reporter_.fault("SENSOR_SILENT", "the distance sensor gives no readings");
  }
}

void CarriageStriker::run_the_rail() {
  if (hal_.is_moving() && !finder_.passed_all()) return;
  above_ = Above::Unknown;
  if (auto next = finder_.arrived(hal_.position(), cfg_.travel_steps)) {
    hal_.move_to(*next, cfg_.homing_speed_steps_s, cfg_.homing_accel_steps_s2);
  }
}

Readiness CarriageStriker::check(int64_t now_us) {
  watch_above(now_us);
  if (homing_) {
    if (hal_.home_sensor()) {
      finish_homing();
    } else if (now_us - homing_started_us_ > cfg_.homing_timeout_us) {
      hal_.stop();
      homing_ = false;
      finder_.stopped("the home sensor never saw the carriage");
      reporter_.fault("HOMING_TIMEOUT", "home sensor never triggered");
    }
    return Readiness::Wait;
  }
  if (homed_ && hal_.home_sensor() && hal_.position() > cfg_.home_window_steps) {
    finder_.stopped("the carriage was held up on the way");
    reporter_.halt("STALL", "the home sensor sees the carriage where its count is far from home");
  }
  if (finder_.finding()) {
    run_the_rail();
    return Readiness::Wait;
  }
  return Readiness::Ready;
}

const char* CarriageStriker::refuses(const Command& c, const Channel& channel) const {
  // Past the last bottle there is nothing to play, and the rail may end.
  if (c.type == Type::MoveAt && channel.plays &&
      c.target_steps > channel.plays->notes[channel.plays->note_count - 1].steps)
    return "past the last bottle";
  // Written so that a speed that is not a number (NaN) is refused too.
  bool sensible = c.type != Type::MoveAt ||
                  (c.v_max_mm_s > 0 && c.v_max_mm_s <= cfg_.max_speed_mm_s &&
                   c.a_max_mm_s2 > 0 && c.a_max_mm_s2 <= cfg_.max_accel_mm_s2);
  return sensible ? nullptr : "speed out of range";
}

void CarriageStriker::run(const Command& c, int64_t now_us) {
  if (c.type == Type::MoveAt) {
    move(c);
  } else {
    strike(c, now_us);
  }
}

void CarriageStriker::move(const Command& c) {
  if (!homed_) {
    reporter_.fault("NOT_HOMED", "move before homing");
    return;
  }
  if (c.target_steps < 0 || c.target_steps > cfg_.travel_steps) {
    reporter_.fault("SOFT_LIMIT", "target outside travel");
    return;
  }
  if (pulse_end_us_ >= 0) {  // the hammer is out against the bottle: moving would drag it
    reporter_.fault("STRIKING", "move while the solenoid strikes");
    return;
  }
  if (hal_.is_moving()) {
    reporter_.fault("MOVE_OVERLAP", "move started before the last one ended");
  }
  target_steps_ = c.target_steps;
  above_ = Above::Unknown;
  hal_.move_to(c.target_steps, c.v_max_mm_s * cfg_.steps_per_mm, c.a_max_mm_s2 * cfg_.steps_per_mm);
}

void CarriageStriker::strike(const Command& c, int64_t now_us) {
  if (!homed_) {
    reporter_.fault("NOT_HOMED", "strike before homing");
    return;
  }
  if (hal_.is_moving() || hal_.position() != target_steps_) {
    reporter_.fault("NOT_ARRIVED", "strike before the carriage arrived");
    return;
  }
  if (above_ == Above::Nothing) {
    reporter_.fault("OFF_BOTTLE", "the distance sensor sees no bottle above the carriage");
    return;
  }
  int32_t pulse = c.pulse_us > cfg_.max_pulse_us ? cfg_.max_pulse_us : c.pulse_us;
  if (pulse <= 0) return;
  if (!duty_allows(pulse, now_us)) {
    reporter_.fault("DUTY_CYCLE", "solenoid duty limit reached");
    return;
  }
  hal_.solenoid(true);
  pulse_end_us_ = now_us + pulse;
}

bool CarriageStriker::duty_allows(int32_t pulse_us, int64_t now_us) {
  // The history holds kDutySlots strikes. If the slot we would overwrite is still inside
  // the window, older strikes there are no longer counted, so refuse: never undercount.
  if (now_us - duty_time_[duty_next_] < cfg_.duty_window_us) return false;
  int64_t on = pulse_us;
  for (size_t i = 0; i < kDutySlots; ++i) {
    if (now_us - duty_time_[i] < cfg_.duty_window_us) on += duty_pulse_[i];
  }
  if (on > static_cast<int64_t>(cfg_.duty_limit * cfg_.duty_window_us)) return false;
  duty_time_[duty_next_] = now_us;  // ring buffer of recent strikes
  duty_pulse_[duty_next_] = pulse_us;
  duty_next_ = (duty_next_ + 1) % kDutySlots;
  return true;
}

void CarriageStriker::quiet() {
  hal_.stop();
  hal_.solenoid(false);
  pulse_end_us_ = -1;
  homing_ = false;  // an e-stop or a fault while homing: it is not homing any more
  finder_.stopped("it was stopped");
}

void CarriageStriker::distrust() { homed_ = false; }

}  // namespace duet
