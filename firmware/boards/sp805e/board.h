// BTF-LIGHTING SP805E ("WLED-ESP32"): the piano's controller. An ESP32 with the LED strip
// over the keys and the microphone by the piano; no carriage (DUET_NO_CARRIAGE), so it
// leaves the xylophone to the rig. Its pins, as printed on the case:
//   DATA1 IO16  the LED strip          MIC IO36  its own analog microphone (ADC1)
//   DATA2 IO2   MIDI out               KEY IO0   its button: play
//   IO33, IR IO32, PWM IO25/26/27/14/12: not used
#pragma once
#include <cstdint>

#include "duet_channels.hpp"
#include "duet_features.hpp"

// The bench piano's strip, as KeyGlow has it: 60 LEDs at 60 a metre, the first at C2's
// left edge, brightness 50. A person changes it on the board's page.
#define DUET_PIANO {21, 108, 36, 0, 60, 60, false, 50}
#include "rig.h"

constexpr const char* BOARD = "sp805e";
constexpr uint32_t FEATURES = duet::kWifi | duet::kFlash | duet::kPlayButton | duet::kWeb |
                              duet::kModules;  // + the optional modules installed

constexpr int PIN_LEDS = 16;     // DATA1, level-shifted to 5 V on the board
constexpr int PIN_ESTOP = -1;    // none: no emergency stop button, as it drives no carriage
constexpr int PIN_MIDI_TX = 2;   // DATA2, level-shifted: a MIDI out's 5 V line
constexpr int PIN_MIC = 36;      // the board's microphone, through its amplifier
constexpr int PIN_PLAY = 0;      // KEY, to GND. Held at power-on it starts the ESP32's
                                 // download mode, so it cannot clear the PIN there.
