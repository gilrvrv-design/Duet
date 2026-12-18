// ESP32 DevKitC: the pins of the xylophone (carriage, striker, home sensor) and of the
// play button, as wired in docs/rig-guide.md.
#pragma once
#include <cstdint>

#include "duet_driver_steps.hpp"
#include "xylophone_rig.h"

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
// The distance sensor (DUET_BOTTLE_SENSOR), on I2C at 100 kHz.
constexpr int PIN_SENSOR_SDA = 16;
constexpr int PIN_SENSOR_SCL = 17;
constexpr int PIN_PLAY = 32;      // play button to GND; internal pull-up
