// The play button, to GND with the pin's internal pull-up: a press is the pin stable low
// for PLAY_DEBOUNCE_MS. The file that includes this brings the board's pins first.
#pragma once
#include <Arduino.h>

class PlayButton {
 public:
  void begin() { pinMode(PIN_PLAY, INPUT_PULLUP); }
  bool held() const { return digitalRead(PIN_PLAY) == LOW; }

  // True once for each press. Call it every loop.
  bool pressed() {
    bool low = held();
    uint32_t now = millis();
    if (low == down_) {
      changed_ms_ = now;
      return false;
    }
    if (now - changed_ms_ < PLAY_DEBOUNCE_MS) return false;
    down_ = low;
    return down_;
  }

 private:
  bool down_ = false;
  uint32_t changed_ms_ = 0;
};
