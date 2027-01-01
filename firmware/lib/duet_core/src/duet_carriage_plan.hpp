// How a note becomes what the carriage and striker do: the rig's own business. The Hub, or
// a stored plan, names a bottle by its note and says when it is to sound; here, from where
// the bottles are and how fast the carriage goes (CarriageInstrument), come the move and
// the strike that make it so. The Hub is told only which notes there are and how soon one
// can follow another (jump_ms, home_ms: the answer to describe).
#pragma once
#include <cstddef>
#include <cstdint>

#include "duet_instrument_table.hpp"
#include "duet_protocol.hpp"

namespace duet {

// Travel plus settle time between two carriage positions; 0 if they are the same
// (duet.instruments.kinematics.move_time_s).
double move_s(const CarriageInstrument& plays, int32_t from_steps, int32_t to_steps);
// How long the solenoid pulls for a note's velocity, 1-127 (Striker.pulse_for_velocity).
int32_t pulse_us(const CarriageInstrument& plays, uint8_t vel);
// The shortest time from a strike on note `from` to one on note `to` (their places in
// plays.notes), and from home to note `to` sounding: whole milliseconds, rounded up.
int32_t jump_ms(const CarriageInstrument& plays, size_t from, size_t to);
int32_t home_ms(const CarriageInstrument& plays, size_t to);
// The longest of them all: how long before its time a note must be known, whatever it is.
int64_t longest_jump_us(const CarriageInstrument& plays);
// The bottle that sounds `pitch`, or nullptr.
const CarriageNote* bottle_of(const CarriageInstrument& plays, uint8_t pitch);

// The carriage's way through the notes asked of it, in the order they come.
class CarriagePlan {
 public:
  void start_from_home();  // it homes, or has
  // What was planned is forgotten, the carriage told to stop near `at`: wherever the next
  // note is, it moves there.
  void start_anew(int32_t at);

  // What `note` (ring_at, ready_at), whose pitch has a bottle, asks of the carriage and
  // striker: a move, if it is elsewhere, just in time, and for ring_at a strike. As soon as
  // they can, if it is asked for too late. How many commands: at most kMostCommands.
  static constexpr size_t kMostCommands = 2;
  size_t commands_for(const Command& note, const CarriageInstrument& plays, int64_t now_us,
                      Command (&out)[kMostCommands]);

  // How long after it was to fire the last strike does: 0 when it is in time.
  int64_t behind_us() const { return behind_us_; }

 private:
  int32_t at_ = 0;                  // where what is planned so far leaves the carriage
  bool there_ = true;               // exactly
  int64_t free_us_ = INT64_MIN;     // and from when it may leave again
  int64_t strikes_us_ = INT64_MIN;  // and from when the solenoid, recovered, may strike
  int64_t behind_us_ = 0;
};

}  // namespace duet
