// The carriage's count, between the protocol's unit and the stepper driver's.
//
// The Hub, the plans and the core count the carriage in 1/16 microsteps (80 per mm,
// docs/device-protocol.md), whatever the driver on a board is set to. A board states its
// driver's microstepping, and its HAL passes every count and rate through this.
#pragma once
#include <cstdint>

namespace duet {

constexpr int32_t kProtocolMicrosteps = 16;  // the count's unit: 1/16 of a full step

// True for a microstepping a driver can be set to that the count divides into evenly.
constexpr bool divides_the_count(int32_t driver_microsteps) {
  return driver_microsteps > 0 && kProtocolMicrosteps % driver_microsteps == 0;
}

class DriverSteps {
 public:
  constexpr explicit DriverSteps(int32_t driver_microsteps)
      : per_step_(kProtocolMicrosteps / driver_microsteps) {}

  // The driver step nearest to a count: where the carriage is sent, or set to be.
  int32_t aim(int32_t count) {
    aimed_ = count;
    return nearest(count);
  }
  // The count at a driver step. A coarser driver stops beside the count it was sent to,
  // by less than a step of its own; there the count is the one that was asked for, so
  // the core finds the carriage where it sent it.
  int32_t count(int32_t driver_step) const {
    return driver_step == nearest(aimed_) ? aimed_ : driver_step * per_step_;
  }
  // A speed or an acceleration, in driver steps.
  float rate(float count_rate) const { return count_rate / static_cast<float>(per_step_); }

 private:
  int32_t nearest(int32_t count) const {
    int32_t shifted = count + per_step_ / 2;
    int32_t step = shifted / per_step_;
    return shifted % per_step_ < 0 ? step - 1 : step;  // floor: C++ division truncates
  }

  int32_t per_step_;   // counts in one driver step
  int32_t aimed_ = 0;  // the count last sent to, or set
};

}  // namespace duet
