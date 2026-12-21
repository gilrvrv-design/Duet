// One instrument on the rig: the xylophone's carriage and striker, the LED strip over the
// keys, MIDI out to a piano. Instruments (duet_instruments) keeps the time, the queue, the
// e-stop and the watchdog, and gives each instrument the commands for its channel when
// their time comes; the instrument runs them and keeps its own hardware safe.
#pragma once
#include <cstdint>
#include <string>

#include "duet_channels.hpp"
#include "duet_protocol.hpp"

namespace duet {

// Whether the rig may run commands now: Wait while an instrument gets ready (the carriage
// homing).
enum class Readiness { Ready, Wait };

// How an instrument tells the Hub what happened, and stops the rig when it must.
class Reporter {
 public:
  virtual void fault(const char* code, const char* detail) = 0;
  virtual void report() = 0;  // telemetry: homed, position, queue depth
  // Something is wrong for the whole rig (a stalled carriage): every instrument stops at
  // once, forgets what may be wrong, and only then is the Hub told why.
  virtual void halt(const char* code, const char* detail) = 0;

 protected:
  ~Reporter() = default;
};

class Instrument {
 public:
  virtual ~Instrument() = default;

  // Why it cannot play `c`, a timed command for `channel` (an LED frame off the strip, a
  // move at no sensible speed), or nullptr: a command it cannot play is refused when it
  // arrives, not when it is due.
  virtual const char* refuses(const Command& c, const Channel& channel) const = 0;
  // The same, for the person who made the plan, or empty: an instrument may say more
  // there than in the ack ("LEDs 0-175, this strip has 60").
  virtual std::string refusal(const Command& c, const Channel& channel) const {
    const char* why = refuses(c, channel);
    return why == nullptr ? std::string() : why;
  }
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
