// What each instrument needs from the hardware, one interface per instrument, so each
// sees only its own. A board implements them all in one class (Hal); the ESP32 build
// with real drivers, the native builds with a simulator.
#pragma once
#include <cstddef>
#include <cstdint>

namespace duet {

// The xylophone: a carriage on a rail driven by a stepper motor, a home sensor at the
// motor end, and a solenoid striker on the carriage. Some carriages also carry a distance
// sensor that looks up at the bottles.
class CarriageHal {
 public:
  virtual ~CarriageHal() = default;
  virtual void move_to(int32_t steps, float speed_steps_s, float accel_steps_s2) = 0;
  virtual void stop() = 0;  // stop the carriage now
  virtual bool is_moving() const = 0;
  virtual int32_t position() const = 0;          // current step count
  virtual void set_position(int32_t steps) = 0;  // after homing
  virtual bool home_sensor() const = 0;          // true at the motor end
  virtual void solenoid(bool on) = 0;
  // The distance sensor's next reading: mm to what is above the carriage, 0 for nothing
  // in range. False when it has made none since the last call; a carriage without the
  // sensor never has one.
  virtual bool distance_reading(int32_t& /*mm*/) { return false; }
};

// The LED strip over the piano's keys.
class LedStripHal {
 public:
  virtual ~LedStripHal() = default;
  virtual void led_fill(int first, int count, uint8_t r, uint8_t g, uint8_t b) = 0;
  virtual void led_show() = 0;
  virtual void led_clear() = 0;  // every LED off, shown at once
};

// A MIDI out port, to a digital piano.
class MidiOutHal {
 public:
  virtual ~MidiOutHal() = default;
  virtual void midi(uint8_t status, uint8_t data1, uint8_t data2) = 0;  // one MIDI message
};

// The microphone by the piano. A board without one wired never has a sample.
class MicrophoneHal {
 public:
  virtual ~MicrophoneHal() = default;
  virtual void mic_start() {}  // at the rate its channel gives (board.h)
  virtual void mic_stop() {}
  // Up to `max` samples heard since the last call, and in `first_us` the device time the
  // first of them was heard: 0 when none have come.
  virtual size_t mic_read(int16_t* /*out*/, size_t /*max*/, int64_t& /*first_us*/) { return 0; }
};

// A board's hardware: all of it, as one object.
class Hal : public CarriageHal, public LedStripHal, public MidiOutHal, public MicrophoneHal {};

}  // namespace duet
