// Keeping the board on its Wi-Fi. When the network drops, the board asks to rejoin at
// growing intervals (1 s, 2 s, 4 s, ... at most 30 s apart); if the network has not come
// back after 2 minutes, it also opens its setup network, so a person at the rig can see
// what is wrong (a changed password, a router that moved). While a phone is on the setup
// network the board does not try: its one radio would leave the setup network's channel
// to look for the router, and the phone would lose the setup page. Only the decisions are
// here, so the native tests can drive them; the board does the Wi-Fi.
#pragma once
#include <algorithm>
#include <cstdint>

namespace duet {

constexpr uint32_t kFirstRejoinMs = 1000;
constexpr uint32_t kMaxRejoinMs = 30000;
constexpr uint32_t kOpenSetupAfterMs = 120000;

class NetworkWatch {
 public:
  enum class Action { None, Rejoin, OpenSetup, Rejoined };

  // Call every loop with the time (ms, wrapping), whether the board is on its network, and
  // whether a phone is on its setup network.
  Action poll(uint32_t now_ms, bool connected, bool phone_on_setup = false) {
    if (connected) {
      bool back = lost_;
      lost_ = false;
      return back ? Action::Rejoined : Action::None;
    }
    if (!lost_) {  // just dropped
      lost_ = true;
      lost_at_ms_ = now_ms;
      wait_ms_ = kFirstRejoinMs;
      next_try_ms_ = now_ms + wait_ms_;
      setup_open_ = false;
      return Action::None;
    }
    if (!setup_open_ && since(now_ms, lost_at_ms_) >= static_cast<int32_t>(kOpenSetupAfterMs)) {
      setup_open_ = true;
      return Action::OpenSetup;
    }
    if (phone_on_setup) {  // the next try waits until the phone has left
      next_try_ms_ = now_ms + wait_ms_;
      return Action::None;
    }
    if (since(now_ms, next_try_ms_) >= 0) {
      wait_ms_ = std::min(wait_ms_ * 2, kMaxRejoinMs);
      next_try_ms_ = now_ms + wait_ms_;
      return Action::Rejoin;
    }
    return Action::None;
  }

 private:
  static int32_t since(uint32_t now, uint32_t then) { return static_cast<int32_t>(now - then); }

  bool lost_ = false;
  bool setup_open_ = false;
  uint32_t lost_at_ms_ = 0;
  uint32_t next_try_ms_ = 0;
  uint32_t wait_ms_ = kFirstRejoinMs;
};

}  // namespace duet
