// Duet bench test: stepper motor, relay and proximity sensor, one at a time.
//
// Arduino IDE: board "ESP32 Dev Module", Serial Monitor at 115200 baud.
// To skip a component, comment out its line below (put // in front).

#define TEST_STEPPER
#define TEST_RELAY
#define TEST_SENSOR

// ---- Pins (the bench wiring) ------------------------------------------------
const int PIN_STEP   = 25;  // stepper driver STEP
const int PIN_DIR    = 27;  // stepper driver DIR   (EN is wired to GND)
const int PIN_RELAY  = 26;  // relay module S
const int PIN_SENSOR = 33;  // proximity sensor signal (black wire, white at the ESP32)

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

// ---- Arduino entry points ---------------------------------------------------
void setup() {
  Serial.begin(115200);
  delay(500);
  Serial.println("Duet bench test");

#ifdef TEST_STEPPER
  pinMode(PIN_STEP, OUTPUT);
  pinMode(PIN_DIR, OUTPUT);
#endif

#ifdef TEST_RELAY
  digitalWrite(PIN_RELAY, !RELAY_ON_LEVEL);  // off before the pin becomes an output
  pinMode(PIN_RELAY, OUTPUT);
#endif

#ifdef TEST_SENSOR
  pinMode(PIN_SENSOR, INPUT_PULLUP);  // an NPN sensor only pulls the pin low
#endif
}

void loop() {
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
