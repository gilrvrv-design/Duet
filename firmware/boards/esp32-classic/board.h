// ESP32 DevKitC (ESP32-WROOM-32, 4 MB flash): the rig as wired in docs/rig-guide.md.
#pragma once
#include <cstdint>

#include "duet_channels.hpp"
#include "duet_features.hpp"
#include "rig.h"
#include "xylophone_pins.h"

#ifdef DUET_WOKWI
constexpr const char* BOARD = "wokwi";  // the same board, in the Wokwi simulator
#else
constexpr const char* BOARD = "esp32-classic";
#endif
// DUET_NO_ESTOP_BUTTON (env:esp32-bench): the bench build, with no emergency stop button
// wired. The firmware then claims none, and leaves the pin alone.
#ifdef DUET_NO_ESTOP_BUTTON
constexpr uint32_t ESTOP_FEATURE = 0;
#else
constexpr uint32_t ESTOP_FEATURE = duet::kEstopButton;
#endif
constexpr uint32_t FEATURES = duet::kWifi | duet::kFlash | duet::kPlayButton | ESTOP_FEATURE |
                              duet::kWeb | duet::kModules;  // + the optional modules installed

constexpr int PIN_LEDS = 13;      // through the 74AHCT125 to the strip
constexpr int PIN_ESTOP = 23;     // e-stop button to GND; internal pull-up

// MIDI out, 31250 baud. UART2's TX, GPIO 17, is free on a WROOM-32 DevKitC (WROVER
// modules use it for PSRAM); where the distance sensor is wired to 16 and 17, GPIO 4.
#ifdef DUET_BOTTLE_SENSOR
constexpr int PIN_MIDI_TX = 4;
#else
constexpr int PIN_MIDI_TX = 17;
#endif

