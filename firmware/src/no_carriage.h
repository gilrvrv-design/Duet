// The carriage's part of the HAL on a board without one (DUET_NO_CARRIAGE): the piano's
// controller (boards/sp805e). The board announces no carriage channel, so the core never
// moves, homes or strikes it; this only fills the HAL in. Base is the rest of the HAL.
#pragma once
#include <cstdint>

#include "duet_hal.hpp"

template <class Base>
class NoCarriage : public Base {
 public:
  void begin_carriage() {}
  void move_to(int32_t, float, float) override {}
  void stop() override {}
  bool is_moving() const override { return false; }
  int32_t position() const override { return position_; }
  void set_position(int32_t steps) override { position_ = steps; }
  bool home_sensor() const override { return false; }
  void solenoid(bool) override {}

 private:
  int32_t position_ = 0;
};
