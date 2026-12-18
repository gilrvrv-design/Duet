// The xylophone's hardware on an ESP32: the stepper driver, the solenoid's switch, the
// home sensor and (DUET_BOTTLE_SENSOR) the distance sensor, behind duet::CarriageHal. Base is that interface, or a wider one that
// includes it (duet::Hal). The file that includes this brings the board's pins first.
#pragma once
#include <Arduino.h>
#include <FastAccelStepper.h>
#ifdef DUET_BOTTLE_SENSOR
#include <Adafruit_VL53L1X.h>
#include <Wire.h>
#endif

#include "duet_driver_steps.hpp"
#include "duet_hal.hpp"

static_assert(NO_PIN == PIN_UNDEFINED, "a board without a pin leaves it to FastAccelStepper");
static_assert(duet::divides_the_count(DRIVER_MICROSTEPS), "the count is in 1/16 steps");

template <class Base>
class Esp32Carriage : public Base {
 public:
  void begin_carriage() {
    engine_.init();
    stepper_ = engine_.stepperConnectToPin(PIN_STEP);
    stepper_->setDirectionPin(PIN_DIR);
    stepper_->setEnablePin(PIN_ENABLE);
    stepper_->setAutoEnable(true);
    pinMode(PIN_SOLENOID, OUTPUT);
    digitalWrite(PIN_SOLENOID, LOW);
    pinMode(PIN_HOME, HOME_INTERNAL_PULLUP ? INPUT_PULLUP : INPUT);
#ifdef DUET_BOTTLE_SENSOR
    Wire.begin(PIN_SENSOR_SDA, PIN_SENSOR_SCL, kSensorHz);
    start_sensor();
#endif
  }

  void move_to(int32_t steps, float speed, float accel) override {
    stepper_->setSpeedInHz(static_cast<uint32_t>(driver_.rate(speed)));
    stepper_->setAcceleration(static_cast<int32_t>(driver_.rate(accel)));
    stepper_->moveTo(driver_.aim(steps));
  }
  void stop() override { stepper_->forceStop(); }
  bool is_moving() const override { return stepper_->isRunning(); }
  int32_t position() const override { return driver_.count(stepper_->getCurrentPosition()); }
  void set_position(int32_t steps) override {
    int32_t step = driver_.aim(steps);
#ifdef DUET_WOKWI
    home_offset_ += stepper_->getCurrentPosition() - step;  // the carriage does not move
#endif
    stepper_->setCurrentPosition(step);
  }
  bool home_sensor() const override {
    bool level = digitalRead(PIN_HOME) == HIGH;
    bool sensed = HOME_ACTIVE_LOW ? !level : level;
#ifdef DUET_WOKWI
    // Nothing in the simulator trips the sensor, so the carriage's true distance from
    // the home end is tracked here, in driver steps. The home button in the diagram still
    // works too.
    sensed = sensed || stepper_->getCurrentPosition() + home_offset_ <= 0;
#endif
    return sensed;
  }
  void solenoid(bool on) override { digitalWrite(PIN_SOLENOID, on ? HIGH : LOW); }

#ifdef DUET_BOTTLE_SENSOR
  // Asked every kSensorAskMs, so the bus costs the loop little. A sensor that stops
  // giving readings (seen on the bench, mid-song) is started again.
  bool distance_reading(int32_t& mm) override {
    uint32_t now = millis();
    if (now - sensor_asked_ms_ < kSensorAskMs) return false;
    sensor_asked_ms_ = now;
    if (sensor_answers() && sensor_.dataReady()) {
      int16_t read = sensor_.distance();
      sensor_.clearInterrupt();
      sensor_read_ms_ = now;
      mm = read > 0 ? read : 0;
      return true;
    }
    if (now - sensor_read_ms_ > kSensorStoppedMs) {
      sensor_read_ms_ = now;
      start_sensor();
    }
    return false;
  }
#endif

 private:
#ifdef DUET_BOTTLE_SENSOR
  static constexpr uint32_t kSensorHz = 100000;  // the bench's wires are too long for 400 kHz
  static constexpr uint8_t kSensorAddress = 0x29;
  static constexpr uint16_t kSensorReadingMs = 20;
  static constexpr uint32_t kSensorAskMs = 5;
  static constexpr uint32_t kSensorStoppedMs = 200;

  bool sensor_answers() {
    Wire.beginTransmission(kSensorAddress);
    return Wire.endTransmission() == 0;
  }
  // Restarts the sensor, as if its power had been switched off and on, and sets it
  // ranging. Asked first whether it answers: the library waits for ever on one that
  // does not.
  void start_sensor() {
    if (!sensor_answers()) return;
    for (uint8_t value : {0, 1}) {
      Wire.beginTransmission(kSensorAddress);
      Wire.write(0x00);  // the restart register, 0x0000
      Wire.write(0x00);
      Wire.write(value);
      Wire.endTransmission();
      delay(2);
    }
    sensor_.begin(kSensorAddress, &Wire);
    sensor_.setTimingBudget(kSensorReadingMs);
    sensor_.VL53L1X_SetInterMeasurementInMs(kSensorReadingMs);
    sensor_.startRanging();
  }

  Adafruit_VL53L1X sensor_;
  uint32_t sensor_asked_ms_ = 0;
  uint32_t sensor_read_ms_ = 0;
#endif
  FastAccelStepperEngine engine_;
  FastAccelStepper* stepper_ = nullptr;
  duet::DriverSteps driver_{DRIVER_MICROSTEPS};  // the count, in the driver's own steps
#ifdef DUET_WOKWI
  // Power-on: the carriage is this far from home.
  int32_t home_offset_ = duet::DriverSteps(DRIVER_MICROSTEPS).aim(SIM_START_STEPS);
#endif
};
