// The rig, whatever board drives it: identity, the LED strip, the home sensor, the link.
#pragma once
#include <cstdint>

#include "duet_channels.hpp"
#include "duet_config.hpp"
#include "duet_hearing.hpp"
#include "rig_instrument.h"
#include "xylophone_rig.h"

// Its name on the network (<id>.local) and to the Hub; a second board, such as the piano's
// own light board (env:esp32-lights), needs another.
#ifndef DUET_DEVICE_ID
#define DUET_DEVICE_ID "duet-rig-1"
#endif
constexpr const char* DEVICE_ID = DUET_DEVICE_ID;
constexpr const char* KEYBOARD_ID = "piano-88";   // the keyboard under its LED strip
constexpr uint16_t WS_PORT = 8765;   // the Hub's link
constexpr uint16_t HTTP_PORT = 80;  // the web app and device API
// Its setup network: open; up only while no Wi-Fi is joined. The bottle rig's has a name of
// its own (env:esp32-bench), so a phone can tell it from the piano rig's.
#ifndef DUET_SETUP_SSID
#define DUET_SETUP_SSID "Duet-setup"
#endif
constexpr const char* SETUP_SSID = DUET_SETUP_SSID;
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
    {duet::ChannelKind::CarriageStriker, 0, SAID_OF_CARRIAGE},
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

// Where a simulated carriage is at power-on (QEMU, Wokwi, the native device): away from
// home, so homing is exercised. Homing at 4000 steps/s takes about a second.
constexpr int32_t SIM_START_STEPS = 4000;
