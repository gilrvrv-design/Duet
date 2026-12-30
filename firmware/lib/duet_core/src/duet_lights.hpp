// What a light tells the pianist (duet.protocol.Light), and the colour the strip shows it
// in (duet.instruments.lights.COLORS): one table, for the lights the Hub asks for
// (light_at) and those Orchestrator Lite plans. The conformance suite keeps the two sides
// the same.
#pragma once
#include <cstddef>
#include <cstdint>

namespace duet {

enum class Light : uint8_t { Play, Next, Early, CountIn, Finish, YourTurn };

struct LightKind {
  Light light;
  const char* name;
  bool of_a_key;  // else the whole strip's
  uint8_t rgb[3];
};
constexpr LightKind kLights[] = {
    {Light::Play, "play", true, {255, 255, 255}},
    {Light::Next, "next", true, {0, 30, 80}},
    {Light::Early, "early", true, {40, 40, 40}},
    {Light::CountIn, "count_in", false, {0, 80, 255}},
    {Light::Finish, "finish", false, {255, 255, 255}},
    {Light::YourTurn, "your_turn", false, {0, 40, 90}},
};
constexpr bool every_light_in_order() {
  size_t i = 0;
  for (const LightKind& k : kLights)
    if (static_cast<size_t>(k.light) != i++) return false;
  return i == static_cast<size_t>(Light::YourTurn) + 1;
}
static_assert(every_light_in_order(), "kLights has every light, in order");

constexpr const LightKind& light_kind(Light light) { return kLights[static_cast<size_t>(light)]; }
constexpr uint8_t kDarkRgb[3] = {0, 0, 0};

}  // namespace duet
