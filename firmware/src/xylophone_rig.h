// The xylophone's side of the rig, whatever board drives it: the home sensor and the
// play button.
#pragma once
#include <cstdint>

constexpr bool HOME_ACTIVE_LOW = true;  // LJ12A3 NPN sensor: low when it sees the carriage
constexpr uint32_t PLAY_DEBOUNCE_MS = 30;
constexpr int NO_PIN = 255;  // a line the board does not drive (FastAccelStepper's PIN_UNDEFINED)
