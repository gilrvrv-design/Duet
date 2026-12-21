// Why the board could not join its Wi-Fi, in words for the serial monitor, from the
// reason ESP-IDF gives when the station is disconnected (wifi_err_reason_t in
// esp_wifi_types.h). Only the words are here, so the native tests can check them.
#pragma once
#include <string>

namespace duet {

constexpr int kWifiReasonAssocLeave = 8;  // the board itself stopped trying
constexpr int kWifiReason4WayHandshakeTimeout = 15;
constexpr int kWifiReasonNoApFound = 201;
constexpr int kWifiReasonAuthFail = 202;
constexpr int kWifiReasonHandshakeTimeout = 204;
constexpr int kWifiReasonNoApWithCompatibleSecurity = 210;

// Nothing for a disconnect the board asked for itself.
inline std::string join_failure(int reason) {
  switch (reason) {
    case kWifiReasonAssocLeave:
      return "";
    case kWifiReasonNoApFound:
      return "the network was not found: check its name, and that it is 2.4 GHz (the board "
             "cannot see 5 GHz)";
    case kWifiReasonAuthFail:
    case kWifiReasonHandshakeTimeout:
    case kWifiReason4WayHandshakeTimeout:
      return "the network refused the password";
    case kWifiReasonNoApWithCompatibleSecurity:
      return "the network uses a security the board cannot join (WPA3 only?)";
    default:
      return "the network did not answer (reason " + std::to_string(reason) + ")";
  }
}

}  // namespace duet
