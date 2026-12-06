// ESP32 DevKitC (ESP32-WROOM-32, 4 MB flash): the rig as wired in docs/rig-guide.md.
#pragma once
#include <cstdint>

#include "duet_channels.hpp"
#include "duet_driver_steps.hpp"
#include "duet_features.hpp"
#include "rig.h"

#ifdef DUET_WOKWI
constexpr const char* BOARD = "wokwi";  // the same board, in the Wokwi simulator
#else
constexpr const char* BOARD = "esp32-classic";
#endif
// DUET_NO_ESTOP_BUTTON (env:esp32-bench): the bench build, with no emergency stop button
// wired. GPIO 35 has no pull-up of its own, so unwired it floats and would trip the e-stop
// at random: the firmware then leaves it alone.
#ifdef DUET_NO_ESTOP_BUTTON
constexpr uint32_t ESTOP_FEATURE = 0;
#else
constexpr uint32_t ESTOP_FEATURE = duet::kEstopButton;
#endif
constexpr uint32_t FEATURES = duet::kWifi | duet::kFlash | duet::kPlayButton | ESTOP_FEATURE |
                              duet::kWeb | duet::kModules;  // + the optional modules installed

// The stepper driver's microstepping. DUET_DRIVER_MICROSTEPS (env:esp32-bench): the bench's
// DRV8825 has MS1, MS2 and MS3 off, which is full steps (1). The guide's TMC2209, and the
// DRV8825 with only MS3 on, give 1/16.
#ifndef DUET_DRIVER_MICROSTEPS
#define DUET_DRIVER_MICROSTEPS duet::kProtocolMicrosteps
#endif
constexpr int32_t DRIVER_MICROSTEPS = DUET_DRIVER_MICROSTEPS;

constexpr int PIN_STEP = 25;
constexpr int PIN_DIR = 27;
constexpr int PIN_ENABLE = NO_PIN;  // the driver's EN is tied to GND: always enabled
constexpr int PIN_SOLENOID = 26;    // high = strike: the signal of the bench's relay module,
                                    // or "In" of the Adafruit MOSFET Driver (#5648)
constexpr int PIN_HOME = 33;      // the home sensor's output, straight in or through its divider
constexpr bool HOME_INTERNAL_PULLUP = true;  // an NPN sensor only sinks: the pin needs a pull-up
constexpr int PIN_LEDS = 13;      // through the 74AHCT125 to the strip
constexpr int PIN_PLAY = 32;      // play button to GND; internal pull-up
constexpr int PIN_ESTOP = 35;     // e-stop button to GND; input-only, so an EXTERNAL
                                  // 10 kOhm pull-up to 3.3 V is required
constexpr bool ESTOP_NEEDS_EXTERNAL_PULLUP = true;

constexpr int PIN_MIDI_TX = 17;  // MIDI out, 31250 baud: UART2's TX; free on a WROOM-32 DevKitC (WROVER modules use it for PSRAM)

