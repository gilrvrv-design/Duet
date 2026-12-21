// Settings for the Wokwi simulator build (pio run -e wokwi), and its carriage. See
// firmware/WOKWI.md.
#pragma once
#include <cstdint>

#include "duet_driver_steps.hpp"
#include "esp32_carriage.h"
#include "rig.h"

// Wokwi's virtual access point: open, on channel 6 (docs.wokwi.com/guides/esp32-wifi).
constexpr const char* WIFI_SSID = "Wokwi-GUEST";
constexpr const char* WIFI_PASSWORD = "";
constexpr int32_t WIFI_CHANNEL = 6;

// The ESP32's carriage in the simulator, where nothing trips the home sensor: the
// carriage's true distance from the home end is tracked here, in driver steps, and the
// sensor sees it at home. The home button in the diagram still works too.
template <class Base>
class WokwiCarriage : public Esp32Carriage<Base> {
 public:
  void set_position(int32_t steps) override {
    int32_t before = this->driver_position();
    Esp32Carriage<Base>::set_position(steps);
    home_offset_ += before - this->driver_position();  // the carriage does not move
  }
  bool home_sensor() const override {
    return Esp32Carriage<Base>::home_sensor() || this->driver_position() + home_offset_ <= 0;
  }

 private:
  // Power-on: the carriage is this far from home.
  int32_t home_offset_ = duet::DriverSteps(DRIVER_MICROSTEPS).aim(SIM_START_STEPS);
};
