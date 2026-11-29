// Rig constants the firmware needs to keep the hardware safe. Musical facts (bottle
// positions, pitches) stay on the Hub, except in Orchestrator Lite, which compiles in the
// instrument table (duet_instrument_table.hpp).
#pragma once
#include <cstdint>

namespace duet {

struct Config {
  float steps_per_mm = 80.0f;         // GT2 belt, 20T pulley, 1/16 microstepping
  int32_t travel_steps = 48000;       // soft limit: 0 .. travel_steps
  // Homing: toward the motor end until the home sensor triggers, then stop at once.
  int32_t homing_speed_steps_s = 4000;
  float homing_accel_steps_s2 = 16000.0f;
  int64_t homing_timeout_us = 20000000;
  int64_t watchdog_us = 1000000;      // stop moving if the Hub is silent this long (FR-D6)
  int64_t duty_window_us = 10000000;  // solenoid on-time limit window (FR-R6)
  float duty_limit = 0.2f;
  int32_t max_pulse_us = 50000;
  int64_t late_tolerance_us = 5000;   // later than this counts as late (Stats::late)
};

}  // namespace duet
