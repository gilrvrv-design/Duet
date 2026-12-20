#include "duet_settings.hpp"

#include <algorithm>
#include <cstdlib>

namespace duet {

const char* settings_problem(const Settings& s) {
  // 802.11 limits: an SSID is 1-32 bytes; a WPA2 passphrase is 8-63 characters.
  if (s.wifi_ssid.empty() || s.wifi_ssid.size() > 32) return "the network name must be 1-32 bytes";
  if (!s.wifi_password.empty() && (s.wifi_password.size() < 8 || s.wifi_password.size() > 63))
    return "a Wi-Fi password is 8-63 characters, or empty for an open network";
  if (s.servers.size() > kMaxServers) return "at most 4 servers";
  bool digits = s.pin.find_first_not_of("0123456789") == std::string::npos;
  if (!s.pin.empty() && (!digits || s.pin.size() < 4 || s.pin.size() > 8))
    return "a PIN is 4-8 digits, or empty for none";
  for (const std::string& url : s.servers)
    if (!server_url(url)) return "a server is an http:// or https:// address of at most 128 characters";
  if (!s.dial.empty() && !server_url(s.dial))
    return "the server to dial is an http:// or https:// address of at most 128 characters";
  // The key goes in a request header: printable, and no space, quote or line break.
  bool printable = std::all_of(s.dial_key.begin(), s.dial_key.end(),
                               [](char c) { return c > ' ' && c < 127 && c != '"'; });
  if (!s.dial.empty() && (!printable || s.dial_key.size() < 8 || s.dial_key.size() > 64))
    return "dialing a server needs its key: 8-64 characters, no spaces";
  return nullptr;
}

bool server_url(const std::string& url) {
  bool scheme = url.rfind("http://", 0) == 0 || url.rfind("https://", 0) == 0;
  return scheme && url.size() <= kMaxServerUrl &&
         url.find_first_of(" \"\\\n\r") == std::string::npos;
}

DialTarget dial_target(const std::string& server) {
  bool tls = server.rfind("https://", 0) == 0;
  std::string rest = server.substr(tls ? 8 : 7);
  size_t slash = rest.find('/');
  std::string authority = rest.substr(0, slash);
  std::string base = slash == std::string::npos ? "" : rest.substr(slash);
  while (!base.empty() && base.back() == '/') base.pop_back();
  size_t colon = authority.rfind(':');
  uint16_t port = tls ? 443 : 80;
  if (colon != std::string::npos) {
    port = static_cast<uint16_t>(std::atoi(authority.c_str() + colon + 1));
    authority.resize(colon);
  }
  return {tls, authority, port, base + kDialPath};
}

}  // namespace duet
