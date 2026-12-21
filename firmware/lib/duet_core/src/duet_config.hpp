// Rig constants the firmware needs to keep the hardware safe. Musical facts (bottle
// positions, pitches) stay on the Hub, except in Orchestrator Lite, which compiles in the
// instrument table (duet_instrument_table.hpp).
#pragma once
#include <cstdint>

#include "duet_piano.hpp"

namespace duet {

struct Config {
  float steps_per_mm = 80.0f;         // GT2 belt, 20T pulley, counted in 1/16 steps (duet_driver_steps.hpp)
  int32_t travel_steps = 18288;       // soft limit: 0 .. travel_steps. Measured: 1143 full steps, 229 mm
  // Homing: toward the motor end until the home sensor triggers, then stop at once.
  int32_t homing_speed_steps_s = 4000;
  float homing_accel_steps_s2 = 16000.0f;
  int64_t homing_timeout_us = 20000000;
  // Lost steps (the carriage jammed or the motor skipped): homing finds the sensor
  // further than this from where the count says it is (LOST_STEPS), or the sensor sees
  // the carriage while the count says it is further away than home_window (STALL).
  int32_t lost_steps_tolerance = 80;  // 1 mm: the sensor's repeatability, with margin
  int32_t home_window_steps = 800;    // 10 mm: past the sensor's reach
  // The distance sensor on the carriage: a reading nearer than bottle_near_mm is a bottle.
  // 0: the board has no such sensor. With one, a strike where it sees no bottle is
  // refused (OFF_BOTTLE), and a sensor that gives no reading for sensor_silent_us is
  // reported (SENSOR_SILENT).
  int32_t bottle_near_mm = 0;
  int64_t sensor_silent_us = 1000000;
  int64_t watchdog_us = 1000000;      // stop moving and sounding if the Hub is silent this long (FR-D6)
  int64_t duty_window_us = 10000000;  // solenoid on-time limit window (FR-R6)
  float duty_limit = 0.2f;
  int32_t max_pulse_us = 50000;
  // The fastest a move may ask for: past these, a move_at is refused (the profiles ask
  // for at most 800 mm/s and 8000 mm/s²).
  float max_speed_mm_s = 2000.0f;
  float max_accel_mm_s2 = 100000.0f;
  int64_t late_tolerance_us = 5000;   // later than this counts as late (Stats::late)
  PianoSetup piano;  // the piano and the LED strip over it, as the board's page sets them
};

}  // namespace duet
