// The xylophone's side of the rig, whatever board drives it: the home sensor, the
// distance sensor and the play button.
#pragma once
#include <cstdint>

constexpr bool HOME_ACTIVE_LOW = true;  // LJ12A3 NPN sensor: low when it sees the carriage
constexpr uint32_t PLAY_DEBOUNCE_MS = 30;
// The distance sensor on the carriage, looking up (VL53L1X), on a board built with
// DUET_BOTTLE_SENSOR: nearer than this is a bottle. 0: the board has no such sensor.
#ifdef DUET_BOTTLE_SENSOR
#ifndef DUET_BENCH_CARRIAGE
#error "a rig that finds its bottles must tell the Hub where they are: DUET_BENCH_CARRIAGE"
#endif
constexpr int32_t BOTTLE_NEAR_MM = 200;
#else
constexpr int32_t BOTTLE_NEAR_MM = 0;
#endif
constexpr int NO_PIN = 255;  // a line the board does not drive (FastAccelStepper's PIN_UNDEFINED)
