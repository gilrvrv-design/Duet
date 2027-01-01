// The xylophone: a carriage on a rail that moves to a bottle, and a solenoid that strikes
// it (spec §5.10, FR-R5, FR-R6). Homing finds where the carriage is; until then nothing
// moves or strikes. Its safety rules: the soft limits of the rail, no strike before the
// carriage arrives, no strike where the distance sensor (if the carriage has one) sees no
// bottle, and the solenoid's duty limit; a stall stops the rig.
#pragma once
#include <cstddef>
#include <cstdint>
#include <optional>

#include "duet_bottles.hpp"
#include "duet_config.hpp"
#include "duet_hal.hpp"
#include "duet_instrument.hpp"

namespace duet {

constexpr size_t kDutySlots = 256;  // strike history; when full inside the window, refuse

class CarriageStriker : public Instrument {
 public:
  CarriageStriker(CarriageHal& hal, Reporter& reporter, const Config& config);

  void start_homing(int64_t now_us);  // toward the home sensor; done in check()
  // Home, then along the rail and back, to find the `wanted` bottles. Homing for anything else, or
  // stopping, ends it.
  void find_bottles(int32_t wanted, int64_t now_us);
  const BottleFinder& finder() const { return finder_; }
  bool homed() const { return homed_; }
  bool homing() const { return homing_; }
  bool getting_ready() const { return homing_ || finder_.finding(); }  // it plays nothing yet
  int32_t position() const { return hal_.position(); }

  const char* refuses(const Command& c, const Channel&) const override;  // a note it has no bottle for
  void run(const Command& c, int64_t now_us) override;  // a move, or a strike
  void poll(int64_t now_us) override;  // ends a strike's pulse, and then leaves if asked to
  Readiness check(int64_t now_us) override;  // homing, stalls, the distance sensor, finding
  bool busy() const override { return hal_.is_moving(); }
  bool at_rest() const override { return !getting_ready() && !hal_.is_moving() && pulse_end_us_ < 0; }
  void quiet() override;  // stopped where it is; a homing is abandoned
  void cancel() override { quiet(); }
  void distrust() override;  // the count may be wrong: home before moving again

 private:
  // What the distance sensor saw above the carriage since it stopped where it is.
  enum class Above { Unknown, Bottle, Nothing };

  void finish_homing();
  void let_go();  // the hammer back, and no move left waiting for it
  void watch_above(int64_t now_us);
  void run_the_rail();  // while finding the bottles: on, when this leg is done
  void move(const Command& c);
  void strike(const Command& c, int64_t now_us);
  bool duty_allows(int32_t pulse_us, int64_t now_us);

  CarriageHal& hal_;
  Reporter& reporter_;
  const Config& cfg_;
  bool homed_ = false;
  bool homing_ = false;
  bool was_homed_ = false;  // homing from a trusted count: check it for lost steps
  int64_t homing_started_us_ = 0;
  int64_t pulse_end_us_ = -1;
  std::optional<Command> leaves_;  // a move asked for during the pulse: once it ends
  int32_t target_steps_ = 0;
  Above above_ = Above::Unknown;
  BottleFinder finder_;
  int64_t last_reading_us_ = 0;
  bool sensor_silent_ = false;  // reported once, until it reads again
  int64_t duty_time_[kDutySlots] = {};
  int32_t duty_pulse_[kDutySlots] = {};
  size_t duty_next_ = 0;
};

}  // namespace duet
