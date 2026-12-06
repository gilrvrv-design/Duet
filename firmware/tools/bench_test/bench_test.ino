// Duet bench test: stepper motor, relay and proximity sensor, one at a time,
// or all three by hand with a joystick.
//
// Arduino IDE: board "ESP32 Dev Module", Serial Monitor at 115200 baud.
// To skip a component, comment out its line below (put // in front).

#define TEST_STEPPER
#define TEST_RELAY
#define TEST_SENSOR

// Manual control: remove the // below and the joystick takes over from the tests above.
//   stick left / right : the motor turns, faster the further the stick is pushed
//   stick button       : one relay click
//   Serial Monitor     : the joystick's readings and the sensor, twice a second
// Leave the stick alone while the board starts: its rest position is read then.
// #define TEST_JOYSTICK

// ---- Pins (the bench wiring) ------------------------------------------------
const int PIN_STEP   = 25;  // stepper driver STEP
const int PIN_DIR    = 27;  // stepper driver DIR   (EN is wired to GND)
const int PIN_RELAY  = 26;  // relay module S
const int PIN_SENSOR = 33;  // proximity sensor signal (black wire, white at the ESP32)
const int PIN_JOY_X  = 34;  // joystick VRx
const int PIN_JOY_Y  = 35;  // joystick VRy (printed only)
const int PIN_JOY_SW = 32;  // joystick SW (button)

// ---- Stepper settings -------------------------------------------------------
const int STEPS_PER_MOVE = 800;   // steps each way
const int STEP_DELAY_US  = 1000;  // time between steps; larger = slower
                                  // (motor buzzes but does not turn: make it larger)

// ---- Relay settings ---------------------------------------------------------
const int RELAY_ON_LEVEL = HIGH;  // change to LOW if the relay is on at rest
const int RELAY_ON_MS    = 200;   // how long the relay stays on
const int RELAY_OFF_MS   = 1000;

// ---- Sensor settings --------------------------------------------------------
const int SENSOR_ACTIVE_LEVEL = LOW;  // level on the pin when metal is detected

// ---- Joystick settings ------------------------------------------------------
const int JOY_DEAD_ZONE = 300;   // readings this close to rest count as "not pushed"
const int JOY_SLOW_US   = 2000;  // time between steps with the stick barely pushed
                                 // (on the bench the motor only buzzed at slower rates)
const int JOY_FAST_US   = 600;   // time between steps with the stick fully pushed
const int JOY_FORWARD   = HIGH;  // change to LOW if the motor turns the wrong way

// ---- Stepper: a move one way, then the same move back -----------------------
#ifdef TEST_STEPPER
void moveSteps(int level) {
  digitalWrite(PIN_DIR, level);
  delay(5);
  for (int i = 0; i < STEPS_PER_MOVE; i++) {
    digitalWrite(PIN_STEP, HIGH);
    delayMicroseconds(10);
    digitalWrite(PIN_STEP, LOW);
    delayMicroseconds(STEP_DELAY_US);
  }
}

void testStepper() {
  Serial.println("Stepper: forward");
  moveSteps(HIGH);
  delay(500);
  Serial.println("Stepper: back");
  moveSteps(LOW);
  delay(500);
}
#endif

// ---- Relay: one click on, one click off -------------------------------------
#ifdef TEST_RELAY
void testRelay() {
  Serial.println("Relay: on");
  digitalWrite(PIN_RELAY, RELAY_ON_LEVEL);
  delay(RELAY_ON_MS);
  Serial.println("Relay: off");
  digitalWrite(PIN_RELAY, !RELAY_ON_LEVEL);
  delay(RELAY_OFF_MS);
}
#endif

// ---- Sensor: print what it sees ---------------------------------------------
#ifdef TEST_SENSOR
void testSensor() {
  bool detected = digitalRead(PIN_SENSOR) == SENSOR_ACTIVE_LEVEL;
  Serial.println(detected ? "Sensor: METAL DETECTED" : "Sensor: nothing");
}
#endif

// ---- Joystick: drive the motor and the relay by hand -------------------------
#ifdef TEST_JOYSTICK
int joyRest = 0;               // the X reading with the stick at rest
bool joyWasPressed = false;
unsigned long joyLastPrint = 0;

void manualControl() {
  int x = analogRead(PIN_JOY_X);
  int push = x - joyRest;

  if (abs(push) > JOY_DEAD_ZONE) {
    digitalWrite(PIN_DIR, push > 0 ? JOY_FORWARD : !JOY_FORWARD);
    // On 5 V the stick rests above the middle of the 0..4095 range, so each side has its own reach.
    int reach = push > 0 ? 4095 - joyRest : joyRest;
    int stepDelay = map(abs(push), JOY_DEAD_ZONE, reach, JOY_SLOW_US, JOY_FAST_US);
    stepDelay = constrain(stepDelay, JOY_FAST_US, JOY_SLOW_US);
    digitalWrite(PIN_STEP, HIGH);
    delayMicroseconds(10);
    digitalWrite(PIN_STEP, LOW);
    delayMicroseconds(stepDelay);
  }

  bool pressed = digitalRead(PIN_JOY_SW) == LOW;
  if (pressed && !joyWasPressed) {  // one click per press, however long it is held
    digitalWrite(PIN_RELAY, RELAY_ON_LEVEL);
    delay(RELAY_ON_MS);
    digitalWrite(PIN_RELAY, !RELAY_ON_LEVEL);
  }
  joyWasPressed = pressed;

  if (millis() - joyLastPrint > 500) {
    joyLastPrint = millis();
    Serial.print("Joystick X ");
    Serial.print(x);
    Serial.print("  Y ");
    Serial.print(analogRead(PIN_JOY_Y));
    Serial.print(pressed ? "  button DOWN" : "  button up");
    Serial.println(digitalRead(PIN_SENSOR) == SENSOR_ACTIVE_LEVEL ? "  sensor METAL" : "  sensor nothing");
  }
}
#endif

// ---- Arduino entry points ---------------------------------------------------
void setup() {
  Serial.begin(115200);
  delay(500);
  Serial.println("Duet bench test");

  pinMode(PIN_STEP, OUTPUT);
  pinMode(PIN_DIR, OUTPUT);
  digitalWrite(PIN_RELAY, !RELAY_ON_LEVEL);  // off before the pin becomes an output
  pinMode(PIN_RELAY, OUTPUT);
  pinMode(PIN_SENSOR, INPUT_PULLUP);  // an NPN sensor only pulls the pin low

#ifdef TEST_JOYSTICK
  pinMode(PIN_JOY_SW, INPUT_PULLUP);  // the button connects the pin to GND
  joyRest = analogRead(PIN_JOY_X);
  Serial.print("Joystick rest position: ");
  Serial.println(joyRest);
#endif
}

void loop() {
#ifdef TEST_JOYSTICK
  manualControl();
  return;
#endif

#ifdef TEST_STEPPER
  testStepper();
#endif

#ifdef TEST_RELAY
  testRelay();
#endif

#ifdef TEST_SENSOR
  testSensor();
#endif

  delay(500);
}
