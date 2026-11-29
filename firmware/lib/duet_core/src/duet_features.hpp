// What a board can do beyond the core, which every board has: the instruments and their
// safety rules, the serial link, and stored plans (in RAM if the board has no flash
// storage).
// A board lists its features in board.h; the device reports them in hello. The Hub
// keeps the same list (duet.conductor.link.features); a conformance test keeps them in
// step.
#pragma once
#include <cstddef>
#include <cstdint>

namespace duet {

enum Feature : uint32_t {
  kWifi = 1u << 0,         // the WebSocket link over Wi-Fi
  kFlash = 1u << 1,        // stored plans survive power-off
  kPlayButton = 1u << 2,   // a button that plays stored plans without the Hub
  kEstopButton = 1u << 3,  // a hardware emergency stop
  kWeb = 1u << 4,          // the web app and the device API over HTTP (docs/device-api.md)
  kOrchestratorLite = 1u << 5,  // the optional Orchestrator Lite: MIDI files planned on the rig
};

// The optional modules this build installs, as features: whoever builds the firmware
// chooses them (docs/device-api.md). A board adds kModules to its FEATURES.
#ifdef DUET_ORCHESTRATOR_LITE
constexpr uint32_t kModules = kOrchestratorLite;
#else
constexpr uint32_t kModules = 0;
#endif

struct FeatureName {
  Feature feature;
  const char* name;
};

constexpr FeatureName kFeatureNames[] = {
    {kWifi, "wifi"},
    {kFlash, "flash"},
    {kPlayButton, "play_button"},
    {kEstopButton, "estop_button"},
    {kWeb, "web"},
    {kOrchestratorLite, "orchestrator-lite"},
};

// Room for every feature at once in hello: `"name",` for each.
constexpr size_t features_json_length() {
  size_t total = 0;
  for (const FeatureName& f : kFeatureNames) {
    size_t len = 0;
    while (f.name[len] != '\0') ++len;
    total += len + 3;
  }
  return total;
}
constexpr size_t kFeaturesJsonMax = 96;
static_assert(features_json_length() < kFeaturesJsonMax, "feature names outgrew hello");

}  // namespace duet
