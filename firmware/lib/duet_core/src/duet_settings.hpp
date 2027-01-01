// What a person sets on the device from its setup page: the Wi-Fi network to join, the
// servers the web app uses when they can be reached, a PIN that guards changes, a
// server the rig dials itself, and the piano under its LED strip (docs/device-api.md).
// Kept by the board: in NVS on the ESP32, in RAM on the native device.
#pragma once
#include <cstdint>
#include <string>
#include <vector>

#include "duet_bottles.hpp"
#include "duet_piano.hpp"

namespace duet {

constexpr size_t kMaxServers = 4;
constexpr size_t kMaxServerUrl = 128;

struct Settings {
  std::string wifi_ssid;      // empty: none yet, so the board opens its setup network
  std::string wifi_password;  // empty for an open network
  std::vector<std::string> servers;  // http:// or https:// base URLs
  std::string pin;  // empty: none; else 4-8 digits, needed to change settings or plans
  // A server this rig dials and keeps a link to (docs/device-api.md, "Dialing a server"):
  // its http:// or https:// base URL, empty for none, and the key it knows the rig by.
  std::string dial;
  std::string dial_key;
  PianoSetup piano;  // checked by piano_problem, saved apart from the rest (/api/piano)
  BottlePlaces bottles;  // where the rig found its bottles (/api/bottles); none until then

  bool has_wifi() const { return !wifi_ssid.empty(); }
};

// Where the rig dials ``server`` (an http:// or https:// base URL): its WebSocket
// /v1/rigs/link, over TLS for https://.
struct DialTarget {
  bool tls;
  std::string host;
  uint16_t port;
  std::string path;
};
DialTarget dial_target(const std::string& server);  // server: one settings_problem passes
constexpr const char* kDialPath = "/v1/rigs/link";

// Why the settings cannot be used, or nullptr if they can.
const char* settings_problem(const Settings& s);
bool server_url(const std::string& url);  // an http:// or https:// address the rig keeps

class SettingsStore {
 public:
  virtual ~SettingsStore() = default;
  virtual Settings load() const = 0;  // nothing saved: empty settings
  virtual bool save(const Settings& s) = 0;
};

class MemorySettingsStore : public SettingsStore {
 public:
  explicit MemorySettingsStore(const PianoSetup& piano = {}) { saved_.piano = piano; }
  Settings load() const override { return saved_; }
  bool save(const Settings& s) override {
    saved_ = s;
    return true;
  }

 private:
  Settings saved_;
};

}  // namespace duet
