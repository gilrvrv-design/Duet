// One instrument on the rig: the xylophone's carriage and striker, the LED strip over the
// keys, MIDI out to a piano. Instruments (duet_instruments) keeps the time, the queue, the
// e-stop and the watchdog, and gives each instrument the commands for its channel when
// their time comes; the instrument runs them and keeps its own hardware safe.
#pragma once
#include <cstdint>

#include "duet_channels.hpp"
#include "duet_protocol.hpp"

namespace duet {

// Whether the rig may run commands now: Wait while an instrument gets ready (the carriage
// homing); Halt when one found something wrong (it has said what): the rig stops.
enum class Readiness { Ready, Wait, Halt };

// How an instrument tells the Hub what happened.
class Reporter {
 public:
  virtual void fault(const char* code, const char* detail) = 0;
  virtual void report() = 0;  // telemetry: homed, position, queue depth

 protected:
  ~Reporter() = default;
};

class Instrument {
 public:
  virtual ~Instrument() = default;

  // Whether `c`, a timed command for `channel`, is one it can play (an LED frame on the
  // strip); a command it cannot is refused when it arrives, not when it is due.
  virtual bool fits(const Command& c, const Channel& channel) const = 0;
  virtual void run(const Command& c, int64_t now_us) = 0;  // a command whose time has come

  virtual void poll(int64_t now_us) = 0;  // every loop, even after an e-stop
  virtual Readiness check(int64_t now_us) = 0;  // every loop, until an e-stop
  virtual bool busy() const = 0;     // moving or sounding: the watchdog guards it
  virtual bool at_rest() const = 0;  // nothing moving, getting ready or striking

  virtual void quiet() = 0;     // stop at once: nothing moving, struck or sounding
  virtual void cancel() = 0;    // a stopped song: quiet, and nothing of it left showing
  virtual void distrust() = 0;  // the rig stopped on a fault: forget what may be wrong
};

}  // namespace duet
