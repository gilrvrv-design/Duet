// A board without a carriage (DUET_NO_CARRIAGE), behind duet::CarriageHal: the piano's
// controller (boards/sp805e). The motor never moves and the home sensor never trips, as
// on a board whose carriage is not wired, so homing it ends in a fault; the Hub never
// homes it. Base is the rest of the board's HAL.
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
