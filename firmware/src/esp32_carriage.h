// The xylophone's hardware on an ESP32: the stepper driver, the solenoid's switch and the
// home sensor, behind duet::CarriageHal. Base is that interface, or a wider one that
// includes it (duet::Hal). The file that includes this brings the board's pins first.
#pragma once
#include <Arduino.h>
#include <FastAccelStepper.h>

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

 private:
  FastAccelStepperEngine engine_;
  FastAccelStepper* stepper_ = nullptr;
  duet::DriverSteps driver_{DRIVER_MICROSTEPS};  // the count, in the driver's own steps
#ifdef DUET_WOKWI
  // Power-on: the carriage is this far from home.
  int32_t home_offset_ = duet::DriverSteps(DRIVER_MICROSTEPS).aim(SIM_START_STEPS);
#endif
};
