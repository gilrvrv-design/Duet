// The rig, whatever board drives it: identity, the LED strip, the home sensor, the link.
#pragma once
#include <cstdint>

#include "duet_channels.hpp"
#include "duet_config.hpp"
#include "duet_hearing.hpp"
#include "duet_instrument_data.hpp"
#include "xylophone_rig.h"

// Its name on the network (<id>.local) and to the Hub; a second board, such as the piano's
// own light board (env:esp32-lights), needs another.
#ifndef DUET_DEVICE_ID
#define DUET_DEVICE_ID "duet-rig-1"
#endif
constexpr const char* DEVICE_ID = DUET_DEVICE_ID;
// The instrument its carriage plays: the physical rig's, unless the board names another
// (DUET_PROFILE_ID in board.h).
#ifndef DUET_PROFILE_ID
#define DUET_PROFILE_ID "bottles-v1"
#endif
constexpr const char* PROFILE_ID = DUET_PROFILE_ID;
// That instrument, compiled in from the Hub's instrument files: what the rig says of its
// carriage, and for the Orchestrator Lite and the rig's ears. A rig whose instrument is not
// compiled in does not build.
constexpr int kRigRobot = duet::instrument_index(duet::kCarriageInstruments, PROFILE_ID);
static_assert(kRigRobot >= 0, "the rig's carriage instrument is not compiled in");
constexpr const duet::CarriageInstrument& RIG_INSTRUMENT = duet::kCarriageInstruments[kRigRobot];
constexpr const char* KEYBOARD_ID = "piano-88";   // the keyboard under its LED strip
constexpr uint16_t WS_PORT = 8765;   // the Hub's link
constexpr uint16_t HTTP_PORT = 80;  // the web app and device API
constexpr const char* SETUP_SSID = "Duet-setup";  // open; up only while no Wi-Fi is joined
constexpr uint32_t JOIN_TIMEOUT_MS = 20000;       // then the setup network opens too
// The piano under the LED strip until a person sets it up on the board's page: the
// board's own (DUET_PIANO in board.h), else 88 keys under 1.22 m of 144 LED/m strip.
#ifndef DUET_PIANO
#define DUET_PIANO {}
#endif
constexpr duet::PianoSetup PIANO DUET_PIANO;
// The microphone by the piano: its samples a second, on a board built with one wired
// (DUET_MICROPHONE, its pins in board.h); 0 on one without.
#ifdef DUET_MICROPHONE
constexpr int32_t MIC_RATE = duet::kHearingRate;
#else
constexpr int32_t MIC_RATE = 0;
#endif

// What the rig drives and hears, one channel each, whatever board drives it
// (docs/device-protocol.md): the carriage and its striker, unless the board has none
// (DUET_NO_CARRIAGE), the LED strip over the keys, MIDI out, the microphone by the piano.
constexpr duet::Channel RIG_CHANNELS[] = {
#ifndef DUET_NO_CARRIAGE
    {duet::ChannelKind::CarriageStriker, 0, &RIG_INSTRUMENT},
#endif
    {duet::ChannelKind::LedStrip, 0},  // its LEDs: the piano setup's (Config::piano)
    {duet::ChannelKind::MidiOut, 0},
    {duet::ChannelKind::Microphone, MIC_RATE},
};
static_assert(duet::at_most_one_carriage(RIG_CHANNELS), "one carriage per rig");
constexpr duet::Channels BOARD_CHANNELS{RIG_CHANNELS, sizeof RIG_CHANNELS / sizeof RIG_CHANNELS[0]};

// The core's settings on this rig: its defaults, and the distance sensor if it has one.
inline duet::Config rig_config() {
  duet::Config config;
  config.bottle_near_mm = BOTTLE_NEAR_MM;
  config.piano = PIANO;
  return config;
}

// The core's settings on an emulated board (QEMU, the native device): the limits are its
// instrument's, as there is no motor or solenoid to protect.
inline duet::Config emulated_config() {
  duet::Config config;
  config.max_speed_mm_s = static_cast<float>(RIG_INSTRUMENT.v_max_mm_s);
  config.max_accel_mm_s2 = static_cast<float>(RIG_INSTRUMENT.a_max_mm_s2);
  config.duty_limit = static_cast<float>(RIG_INSTRUMENT.duty_limit);
  config.duty_window_us = static_cast<int64_t>(RIG_INSTRUMENT.duty_window_s * 1e6);
  return config;
}

// Where a simulated carriage is at power-on (QEMU, Wokwi, the native device): away from
// home, so homing is exercised. Homing at 4000 steps/s takes about a second.
constexpr int32_t SIM_START_STEPS = 4000;
