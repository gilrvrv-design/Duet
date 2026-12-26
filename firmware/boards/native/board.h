// The firmware as a Linux process (host/duet_device.cpp), for tests: stubbed hardware,
// the serial link over TCP, the web app over HTTP, songs in RAM, and "press" on stdin as
// the play button.
#pragma once
#include <cstdint>

#include "duet_channels.hpp"
#include "duet_features.hpp"
#ifdef DUET_NO_CARRIAGE  // built as the piano's own board (duet_device_piano): its strip
#include "../sp805e/piano.h"
#endif
#define DUET_PROFILE_ID "bottles-virtual"  // the virtual xylophone
#include "rig.h"

constexpr const char* BOARD = "native";
constexpr uint32_t FEATURES = duet::kPlayButton | duet::kWeb | duet::kModules;

