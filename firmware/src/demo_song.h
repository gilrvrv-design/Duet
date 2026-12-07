// The xylophone demo's song and how it is played (pio run -e xylophone-demo): edit here.
#pragma once
#include "duet_config.hpp"
#include "duet_xylophone_demo.hpp"

constexpr duet::DemoNote DEMO_NOTES[] = {
    {0, 1}, {1, 1}, {2, 1}, {0, 1},  // Frère Jacques, on the first five bottles
    {0, 1}, {1, 1}, {2, 1}, {0, 1},
    {2, 1}, {3, 1}, {4, 2},
    {2, 1}, {3, 1}, {4, 2},
};

constexpr duet::DemoSong DEMO_SONG = {
    DEMO_NOTES,
    sizeof DEMO_NOTES / sizeof DEMO_NOTES[0],
    700000,   // one beat, in microseconds
    15.0f,    // from the home sensor to the first bar, mm
    28.0f,    // from one bar to the next, mm: assumed, as in bottles-v1.yaml
    200.0f,   // speed, mm/s
    1500.0f,  // acceleration, mm/s²
    80000,    // a strike, in microseconds: long enough for the bench's relay to close
};

inline duet::Config demo_config() {
  duet::Config c;
  c.max_pulse_us = DEMO_SONG.strike_us;
  // 100 mm/s. On the bench the motor only buzzed at half this rate (full steps, no load).
  c.homing_speed_steps_s = 8000;
  return c;
}
