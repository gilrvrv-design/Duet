// bottle_test_2: checks the distance sensor and the striker, one bottle at a time.
// Changed from bottle_test: the sensor's bus runs at its normal speed, not the fast
// one, which a long cable may not carry.
//
// Press the joystick button. The carriage homes, then runs slowly along the rail.
// Each time the distance sensor has passed over a whole bottle, the carriage goes
// back to the middle of that bottle, strikes it once, and carries on to the next.
// One line per bottle in the Serial Monitor (115200).
//
// Library: "Adafruit VL53L1X" (Arduino IDE: Tools > Manage Libraries).

#include <Wire.h>
#include <Adafruit_VL53L1X.h>

// ---- Pins -------------------------------------------------------------------
const int PIN_STEP = 25;
const int PIN_DIR = 27;
const int PIN_RELAY = 26;
const int PIN_HOME = 33;    // home sensor: LOW when it sees the carriage
const int PIN_BUTTON = 32;  // joystick SW: LOW when pressed
const int PIN_SDA = 17;
const int PIN_SCL = 16;

// ---- Settings ---------------------------------------------------------------
const long RAIL_STEPS = 1143;      // the rail, in steps from the home sensor
const float STEPS_PER_MM = 5.0;
const int BOTTLE_NEAR_MM = 200;    // closer than this: the sensor is under a bottle
const float STRIKE_SHIFT_MM = 0;   // moves every strike: + away from home, - toward home
const int STEP_HALF_US = 2000;     // slow, so the sensor sees each edge within 2 mm
const int AWAY_FROM_HOME = HIGH;   // DIR level that moves away from the home sensor
const int STRIKE_MS = 80;
const int PAUSE_MS = 400;          // after each strike

const int SENSOR_ADDRESS = 0x29;
Adafruit_VL53L1X sensor;

long position = 0;         // steps from the home sensor
bool underBottle = false;  // what the last two readings agree on
bool lastNear = false;

bool atHome() { return digitalRead(PIN_HOME) == LOW; }
bool buttonDown() { return digitalRead(PIN_BUTTON) == LOW; }

void step(int direction) {
  digitalWrite(PIN_DIR, direction);
  delayMicroseconds(2);
  digitalWrite(PIN_STEP, HIGH);
  delayMicroseconds(STEP_HALF_US);
  digitalWrite(PIN_STEP, LOW);
  delayMicroseconds(STEP_HALF_US);
  position += direction == AWAY_FROM_HOME ? 1 : -1;
}

void moveTo(long target) {
  while (position != target) step(target > position ? AWAY_FROM_HOME : !AWAY_FROM_HOME);
}

void strike() {
  digitalWrite(PIN_RELAY, HIGH);
  delay(STRIKE_MS);
  digitalWrite(PIN_RELAY, LOW);
}

// The next reading the sensor makes, in mm; 0 when it ranges nothing.
int freshReading() {
  sensor.clearInterrupt();
  while (!sensor.dataReady()) delay(1);
  int mm = sensor.distance();
  sensor.clearInterrupt();
  return mm > 0 ? mm : 0;
}

bool isNear(int mm) { return mm > 0 && mm < BOTTLE_NEAR_MM; }

// While moving: takes a reading if one is ready. Two readings in a row must agree
// before underBottle changes, so one stray reading changes nothing.
void watchSensor() {
  if (!sensor.dataReady()) return;
  bool near = isNear(sensor.distance());
  sensor.clearInterrupt();
  if (near == lastNear) underBottle = near;
  lastNear = near;
}

// Off the home sensor, then back onto it: zero is always approached the same way.
bool home() {
  for (long i = 0; i < 200 && atHome(); i++) step(AWAY_FROM_HOME);
  for (long i = 0; i < RAIL_STEPS + 50 && !atHome(); i++) step(!AWAY_FROM_HOME);
  position = 0;
  return atHome();
}

void strikeBottle(int number, long from, long to) {
  long middle = (from + to) / 2 + lround(STRIKE_SHIFT_MM * STEPS_PER_MM);
  moveTo(middle);
  int mm = freshReading();
  strike();
  Serial.printf("Bottle %d: seen from %ld to %ld steps, struck at %ld, sensor reads %d mm (%s)\n",
                number, from, to, middle, mm, isNear(mm) ? "under the bottle" : "NOT under a bottle");
  delay(PAUSE_MS);
  moveTo(to);  // on from where the bottle ended
  sensor.clearInterrupt();
  underBottle = lastNear = false;
}

void run() {
  Serial.println("Homing...");
  if (!home()) {
    Serial.println("Stopped: the home sensor never saw the carriage");
    return;
  }
  underBottle = lastNear = false;
  sensor.clearInterrupt();
  int bottles = 0;
  long from = 0;
  while (position < RAIL_STEPS) {
    bool wasUnder = underBottle;
    step(AWAY_FROM_HOME);
    watchSensor();
    if (!wasUnder && underBottle) from = position;
    if (wasUnder && !underBottle) strikeBottle(++bottles, from, position);
  }
  Serial.printf("Done: %d bottles\n", bottles);
}

bool sensorAnswers() {
  Wire.beginTransmission(SENSOR_ADDRESS);
  return Wire.endTransmission() == 0;
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_RELAY, OUTPUT);
  pinMode(PIN_STEP, OUTPUT);
  pinMode(PIN_DIR, OUTPUT);
  pinMode(PIN_HOME, INPUT_PULLUP);
  pinMode(PIN_BUTTON, INPUT_PULLUP);

  Serial.println("bottle_test_2");
  Wire.begin(PIN_SDA, PIN_SCL);
  // Asked first: the library waits for ever on a sensor that does not answer.
  while (!sensorAnswers()) {
    Serial.printf("Distance sensor not answering on SDA %d, SCL %d\n", PIN_SDA, PIN_SCL);
    delay(2000);
  }
  sensor.begin(SENSOR_ADDRESS, &Wire);
  sensor.setTimingBudget(20);
  sensor.VL53L1X_SetInterMeasurementInMs(20);
  sensor.startRanging();
  Serial.println("Ready: press the joystick button");
}

void loop() {
  if (!buttonDown()) return;
  run();
  while (buttonDown()) delay(10);
}
