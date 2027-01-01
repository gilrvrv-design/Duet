// The setup page's settings in the ESP32's NVS (non-volatile storage), so they survive
// power-off and firmware updates. The Wi-Fi password (and the key of the server the rig
// dials) is stored as ESP-IDF stores its own
// Wi-Fi credentials: in NVS, readable by anyone with the board and a USB cable (NVS
// encryption would change that; docs/device-api.md). The piano's setup is kept whole, as
// one blob; until one is saved, the board's own (PIANO) holds. So are the bottles' places.
#pragma once
#include <Preferences.h>

#include <cstddef>

#include "duet_settings.hpp"

class NvsSettingsStore : public duet::SettingsStore {
  static constexpr size_t kBeforeWhiteKey = offsetof(duet::PianoSetup, white_key_mm);
  static_assert(kBeforeWhiteKey == 20, "protocol 8's firmware saved a 20-byte piano setup");

 public:
  explicit NvsSettingsStore(const duet::PianoSetup& piano) : piano_(piano) {}

  duet::Settings load() const override {
    Preferences p;
    p.begin(kNamespace, true);
    duet::Settings s{p.getString("ssid", "").c_str(), p.getString("password", "").c_str(), {},
                     p.getString("pin", "").c_str(), p.getString("dial", "").c_str(),
                     p.getString("dial_key", "").c_str(), piano_, {}};
    // A blob saved before white_key_mm is the setup's first part: the rest keep the
    // board's own. One of another size was saved by another firmware: the board's own.
    size_t saved = p.getBytesLength("piano");
    if (saved == sizeof s.piano || saved == kBeforeWhiteKey) p.getBytes("piano", &s.piano, saved);
    if (p.getBytesLength("bottles") == sizeof s.bottles)
      p.getBytes("bottles", &s.bottles, sizeof s.bottles);
    String servers = p.getString("servers", "");  // one per line
    p.end();
    for (int start = 0; start < static_cast<int>(servers.length());) {
      int end = servers.indexOf('\n', start);
      if (end < 0) end = servers.length();
      s.servers.emplace_back(servers.substring(start, end).c_str());
      start = end + 1;
    }
    return s;
  }

  bool save(const duet::Settings& s) override {
    String servers;
    for (const std::string& url : s.servers) servers += String(servers.isEmpty() ? "" : "\n") + url.c_str();
    Preferences p;
    p.begin(kNamespace, false);
    bool ok = p.putString("ssid", s.wifi_ssid.c_str()) == s.wifi_ssid.size() &&
              p.putString("password", s.wifi_password.c_str()) == s.wifi_password.size() &&
              p.putString("servers", servers) == servers.length() &&
              p.putString("pin", s.pin.c_str()) == s.pin.size() &&
              p.putString("dial", s.dial.c_str()) == s.dial.size() &&
              p.putString("dial_key", s.dial_key.c_str()) == s.dial_key.size() &&
              p.putBytes("piano", &s.piano, sizeof s.piano) == sizeof s.piano &&
              p.putBytes("bottles", &s.bottles, sizeof s.bottles) == sizeof s.bottles;
    p.end();
    return ok;
  }

 private:
  static constexpr const char* kNamespace = "duet";
  duet::PianoSetup piano_;
};
