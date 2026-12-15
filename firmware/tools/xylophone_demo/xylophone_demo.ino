// Duet xylophone demo: the carriage homes, finds the bottles, then plays the short
// song below, checking before every strike that it is under the right bottle.
// For showing and debugging the xylophone only.
//
// Arduino IDE: board "ESP32 Dev Module", Serial Monitor at 115200 baud.
// Library (Sketch > Include Library > Manage Libraries): "Adafruit VL53L1X".
//
//   joystick button     : home, then play the song; press again to stop it
//   stick left / right  : move the carriage by hand   (only while no song plays)
//   stick up / down     : one strike                  (only while no song plays)
// Until the carriage has been at the home sensor, the stick only moves it toward
// the sensor: before that, the sketch does not know where the far end is.
// Leave the stick alone while the board starts: its rest position is read then.
//
// How the song stays on the bottles:
//   1. The first play after power-up runs the carriage along the whole rail. The
//      distance sensor on the carriage shows where each bottle begins and ends,
//      and the strikes go to the middle of each.
//   2. On the way to each note the sketch counts the bottles the carriage goes under.
//   3. Before each strike the carriage must be under a bottle, and the count must be
//      the one expected. If not, the motor lost steps: the carriage homes again and
//      goes back to the note.

#include <Adafruit_VL53L1X.h>
#include <Wire.h>

// ---- Pins (the bench wiring) ------------------------------------------------
const int PIN_STEP   = 25;  // stepper driver STEP
const int PIN_DIR    = 27;  // stepper driver DIR   (EN is wired to GND)
const int PIN_RELAY  = 26;  // relay module S
const int PIN_SENSOR = 33;  // proximity sensor signal (home)
const int PIN_JOY_X  = 34;  // joystick VRx
const int PIN_JOY_Y  = 35;  // joystick VRy
const int PIN_JOY_SW = 32;  // joystick SW (button)
const int PIN_SDA    = 17;  // distance sensor SDA (blue)
const int PIN_SCL    = 16;  // distance sensor SCL (yellow)

// ---- The song: which bottle (0 is the one nearest home), and how many beats until the next --
struct Note {
  int bottle;
  float beats;
};
const Note SONG[] = {
  {0, 1}, {1, 1}, {2, 1}, {0, 1},  // Frere Jacques, on the first five bottles
  {0, 1}, {1, 1}, {2, 1}, {0, 1},
  {2, 1}, {3, 1}, {4, 2},
  {2, 1}, {3, 1}, {4, 2},
};
const int SONG_LENGTH = sizeof(SONG) / sizeof(SONG[0]);
const int BEAT_MS = 700;  // a note the carriage cannot reach in time sounds late

// ---- The xylophone -----------------------------------------------------------
const int BOTTLE_COUNT = 6;        // the scan must find exactly this many
const long RAIL_STEPS = 1143;      // measured: the last safe step before the far end
const float STEPS_PER_MM = 5.0;    // full steps: 200 per turn, 40 mm of belt per turn

// ---- Distance sensor (VL53L1X on the carriage, looking at the bottles) -------
const int BOTTLE_NEAR_MM = 200;        // closer than this is a bottle (measured: 80-90 mm
                                       // under a bottle, 330-340 mm beside one)
const int READING_MS = 20;             // one distance reading takes this long
const int STEPS_PER_SENSOR_CHECK = 4;  // while moving, ask the sensor every this many steps
const long MIN_BOTTLE_STEPS = 25;      // 5 mm: anything narrower is not a bottle
const long STRIKER_AHEAD_STEPS = 0;    // how far the striker sits from the distance sensor,
                                       // toward the far end (negative: toward home)

// ---- Motor ------------------------------------------------------------------
const int STEP_HALF_US = 1000;  // half the time of one step (500 steps a second)
const int AWAY_FROM_HOME = HIGH;  // DIR level that moves away from the home sensor;
                                  // change to LOW if homing runs the wrong way

// ---- Homing -----------------------------------------------------------------
const int SENSOR_ACTIVE_LEVEL = LOW;  // level on the pin when the sensor sees metal
const long HOME_BACKOFF_STEPS = 200;  // off the sensor first, at most this far, to approach it afresh
const long HOME_EXTRA_STEPS = 50;     // homing gives up this far past where the sensor should be

// ---- Relay ------------------------------------------------------------------
const int RELAY_ON_LEVEL = HIGH;  // change to LOW if the relay is on at rest
const int STRIKE_MS = 80;

// ---- Joystick ---------------------------------------------------------------
const int JOY_PUSHED = 500;    // this far from rest counts as pushed
const int JOY_CENTERED = 250;  // back this close to rest before the next strike

Adafruit_VL53L1X distanceSensor;

int centerX, centerY;
long positionSteps = 0;  // where the carriage is, in steps from home; only true once homed
bool homed = false;
bool sensorSawCarriage = false;  // the home sensor, at the step before this one
bool readyToTap = true;

int distanceMm = 0;         // the last reading; 0 when the sensor saw nothing it could range
bool underBottle = false;   // true once two readings in a row are near, false once two are far
bool lastReadingNear = false;
int bottlesEntered = 0;     // times underBottle turned true since this was last set to 0
unsigned long longestStepUs = 0;  // the slowest step since this was last set to 0

bool scanned = false;
long bottleFrom[BOTTLE_COUNT];  // where the distance sensor starts to see each bottle,
long bottleTo[BOTTLE_COUNT];    // and where it stops, in steps from home

bool buttonDown() { return digitalRead(PIN_JOY_SW) == LOW; }
bool sensorSeesCarriage() { return digitalRead(PIN_SENSOR) == SENSOR_ACTIVE_LEVEL; }

void waitForButtonRelease() {
  while (buttonDown()) delay(10);
  delay(30);
}

// Takes a reading if the sensor has one. True if it had.
bool readDistance() {
  if (!distanceSensor.dataReady()) return false;
  int mm = distanceSensor.distance();  // -1: nothing it could range
  distanceSensor.clearInterrupt();
  distanceMm = mm > 0 ? mm : 0;
  bool near = mm > 0 && mm < BOTTLE_NEAR_MM;
  if (near == lastReadingNear && near != underBottle) {  // two in a row: one stray reading changes nothing
    underBottle = near;
    if (near) bottlesEntered++;
  }
  lastReadingNear = near;
  return true;
}

// Waits for this many new readings. False if the button stopped it.
bool waitForReadings(int count) {
  while (count > 0) {
    if (buttonDown()) return false;
    if (readDistance()) count--;
    else delay(1);
  }
  return true;
}

void setDirection(int level) {
  if (digitalRead(PIN_DIR) != level) {
    digitalWrite(PIN_DIR, level);
    delay(10);
  }
}

// One step, always in the same time whether or not the distance sensor is asked:
// the driver steps on the rising edge, and the sensor is asked while STEP is high.
void takeStep() {
  static int stepsSinceCheck = 0;
  unsigned long start = micros();
  digitalWrite(PIN_STEP, HIGH);
  if (++stepsSinceCheck >= STEPS_PER_SENSOR_CHECK) {
    stepsSinceCheck = 0;
    readDistance();
  }
  while (micros() - start < (unsigned long)STEP_HALF_US) {}
  digitalWrite(PIN_STEP, LOW);
  while (micros() - start < 2UL * STEP_HALF_US) {}
  longestStepUs = max(longestStepUs, micros() - start);

  bool towardHome = digitalRead(PIN_DIR) != AWAY_FROM_HOME;
  positionSteps += towardHome ? -1 : 1;

  // Arriving at the home sensor is step 0, whatever the count says: the motor lost steps.
  bool sees = sensorSeesCarriage();
  if (homed && towardHome && sees && !sensorSawCarriage) {
    Serial.printf("Home sensor reached at a count of %ld steps: corrected to 0\n", positionSteps);
    positionSteps = 0;
  }
  sensorSawCarriage = sees;
}

void strike() {
  digitalWrite(PIN_RELAY, RELAY_ON_LEVEL);
  delay(STRIKE_MS);
  digitalWrite(PIN_RELAY, !RELAY_ON_LEVEL);
}

// Off the home sensor if the carriage is on it, then toward it until it sees the
// carriage: zero is always the same point, approached from the same side.
// False if stopped or never seen.
bool home() {
  Serial.println("Homing...");
  setDirection(AWAY_FROM_HOME);
  for (long i = 0; i < HOME_BACKOFF_STEPS && sensorSeesCarriage(); i++) {
    if (buttonDown()) return false;
    takeStep();
  }
  if (sensorSeesCarriage()) {
    Serial.println("Homing FAILED: the home sensor still sees the carriage after backing off");
    return false;
  }
  // The sensor is at most this far away: the counted distance, or the whole rail.
  long limit = (homed ? positionSteps : RAIL_STEPS) + HOME_EXTRA_STEPS;
  homed = false;
  setDirection(!AWAY_FROM_HOME);
  for (long i = 0; i < limit && !sensorSeesCarriage(); i++) {
    if (buttonDown()) return false;
    takeStep();
  }
  if (!sensorSeesCarriage()) {
    Serial.println("Homing FAILED: the home sensor never saw the carriage");
    return false;
  }
  positionSteps = 0;
  homed = true;
  Serial.println("Homed");
  return true;
}

// To a position on the rail. False if the button stopped it.
bool moveTo(long target) {
  while (positionSteps != target) {
    if (buttonDown()) return false;
    // Chosen at every step: a correction at the home sensor can put the target on the other side.
    setDirection(target > positionSteps ? AWAY_FROM_HOME : !AWAY_FROM_HOME);
    takeStep();
  }
  return true;
}

// One stretch where the distance sensor saw something near: a bottle, if wide enough.
// Returns how many bottles are found so far.
int noteBottle(int found, long from, long to) {
  if (to - from < MIN_BOTTLE_STEPS) return found;
  Serial.printf("  bottle %d: %ld to %ld steps\n", found, from, to);
  if (found < BOTTLE_COUNT) {
    bottleFrom[found] = from;
    bottleTo[found] = to;
  }
  return found + 1;
}

// From home to the far end, noting where the distance sensor starts and stops seeing
// each bottle. False if stopped, or if it did not find BOTTLE_COUNT bottles.
bool scanBottles() {
  Serial.println("Scanning the rail for bottles...");
  if (!waitForReadings(3)) return false;  // what the sensor sees here, standing still
  int found = 0;
  bool inBottle = underBottle;
  long from = positionSteps;
  setDirection(AWAY_FROM_HOME);
  while (positionSteps < RAIL_STEPS) {
    if (buttonDown()) return false;
    takeStep();
    if (underBottle == inBottle) continue;
    inBottle = underBottle;
    if (inBottle) from = positionSteps;
    else found = noteBottle(found, from, positionSteps);
  }
  if (inBottle) found = noteBottle(found, from, positionSteps);  // a bottle over the far end
  if (found != BOTTLE_COUNT) {
    Serial.printf("Scan FAILED: found %d bottles, BOTTLE_COUNT is %d\n", found, BOTTLE_COUNT);
    return false;
  }
  scanned = true;
  return true;
}

// Where the carriage stands to strike a bottle: the striker under its middle.
long strikePosition(int bottle) {
  return (bottleFrom[bottle] + bottleTo[bottle]) / 2 - STRIKER_AHEAD_STEPS;
}

// How many bottles the distance sensor comes under on the way from one position to
// another: going out, each bottle whose near edge is passed; coming back, each far edge.
int bottlesOnTheWay(long from, long to) {
  int count = 0;
  for (int i = 0; i < BOTTLE_COUNT; i++) {
    if (to > from && bottleFrom[i] > from && bottleFrom[i] <= to) count++;
    if (to < from && bottleTo[i] < from && bottleTo[i] >= to) count++;
  }
  return count;
}

// To a bottle, and sure of it: under a bottle, having come under as many as lie on the
// way. If not, home again and try once more. False if stopped, or still wrong after that.
bool goToBottle(int bottle) {
  long target = strikePosition(bottle);
  for (int attempt = 0; attempt < 2; attempt++) {
    int expected = bottlesOnTheWay(positionSteps, target);
    bottlesEntered = 0;
    if (!moveTo(target) || !waitForReadings(3)) return false;  // three readings standing still
    if (underBottle && bottlesEntered == expected) return true;
    Serial.printf("Bottle %d MISSED: %s, came under %d bottles on the way, expected %d\n", bottle,
                  underBottle ? "under a bottle" : "not under a bottle", bottlesEntered, expected);
    if (attempt == 0 && !home()) return false;
  }
  Serial.println("Still not on the bottle after homing again");
  return false;
}

// Until a time on the millis() clock. False if the button stopped it.
bool waitUntil(unsigned long due) {
  while ((long)(millis() - due) < 0) {
    if (buttonDown()) return false;
    delay(1);
  }
  return true;
}

bool playNotes() {
  if (!home()) return false;
  if (!scanned && !scanBottles()) return false;
  if (!goToBottle(SONG[0].bottle)) return false;
  unsigned long due = millis();  // the song's clock starts with the carriage at the first note
  for (int i = 0; i < SONG_LENGTH; i++) {
    if (!goToBottle(SONG[i].bottle) || !waitUntil(due) || buttonDown()) return false;
    Serial.printf("Note %d: bottle %d at %ld steps, %d mm, %ld ms late\n", i + 1, SONG[i].bottle,
                  positionSteps, distanceMm, (long)(millis() - due));
    strike();
    due += SONG[i].beats * BEAT_MS;
  }
  return true;
}

// The song is edited by hand: every note on one of the bottles.
bool songFitsTheBottles() {
  bool fits = true;
  for (int i = 0; i < SONG_LENGTH; i++) {
    if (SONG[i].bottle < 0 || SONG[i].bottle >= BOTTLE_COUNT) {
      Serial.printf("SONG: note %d is on bottle %d; the bottles are 0 to %d\n", i + 1,
                    SONG[i].bottle, BOTTLE_COUNT - 1);
      fits = false;
    }
  }
  return fits;
}

void playSong() {
  if (!songFitsTheBottles()) {
    Serial.println("Song: not played");
    waitForButtonRelease();
    return;
  }
  Serial.println("Song: start");
  waitForButtonRelease();
  longestStepUs = 0;
  bool finished = playNotes();
  digitalWrite(PIN_RELAY, !RELAY_ON_LEVEL);
  Serial.println(finished ? "Song: finished" : "Song: stopped");
  // Every step should take the same time; a longer one is the distance sensor being slow.
  Serial.printf("Steps took %d us each; the longest took %lu us\n", 2 * STEP_HALF_US, longestStepUs);
  waitForButtonRelease();
}

// The stick, while no song plays: X moves the carriage, Y strikes once per push.
// Only the axis pushed further counts: pushing one way also shifts the other's reading.
void manualControl() {
  int dx = analogRead(PIN_JOY_X) - centerX;
  int dy = analogRead(PIN_JOY_Y) - centerY;
  bool sideways = abs(dx) >= abs(dy);

  bool towardHome = dx < 0;
  bool atHome = sensorSeesCarriage();  // no further: the rail ends there
  if (atHome && !homed) {
    positionSteps = 0;
    homed = true;
    Serial.println("At the home sensor: the stick now moves both ways");
  }
  bool mayMove = towardHome ? !atHome : homed && positionSteps < RAIL_STEPS;
  if (sideways && abs(dx) > JOY_PUSHED && mayMove) {
    setDirection(towardHome ? !AWAY_FROM_HOME : AWAY_FROM_HOME);
    takeStep();
  } else {
    readDistance();
    delay(2);
  }

  if (readyToTap && !sideways && abs(dy) > JOY_PUSHED) {
    Serial.printf("Strike at %ld steps: %d mm, %s (stick X %d, Y %d from rest)\n", positionSteps,
                  distanceMm, underBottle ? "under a bottle" : "not under a bottle", dx, dy);
    readyToTap = false;
    strike();
  }
  if (abs(dy) < JOY_CENTERED) readyToTap = true;
}

void setup() {
  Serial.begin(115200);

  digitalWrite(PIN_RELAY, !RELAY_ON_LEVEL);  // off before the pin becomes an output
  pinMode(PIN_RELAY, OUTPUT);
  pinMode(PIN_STEP, OUTPUT);
  pinMode(PIN_DIR, OUTPUT);
  pinMode(PIN_SENSOR, INPUT_PULLUP);  // an NPN sensor only pulls the pin low
  pinMode(PIN_JOY_SW, INPUT_PULLUP);  // the button connects the pin to GND

  Wire.begin(PIN_SDA, PIN_SCL);
  Wire.setClock(400000);  // a reading must fit inside one step
  while (!distanceSensor.begin(0x29, &Wire)) {
    Serial.printf("Distance sensor not found on SDA %d, SCL %d: check PIN_SDA and PIN_SCL\n",
                  PIN_SDA, PIN_SCL);
    delay(2000);
  }
  distanceSensor.setTimingBudget(READING_MS);
  distanceSensor.VL53L1X_SetInterMeasurementInMs(READING_MS);  // one reading after another
  distanceSensor.startRanging();

  Serial.println("Duet xylophone demo. Keep the joystick centered...");
  delay(2000);
  long sumX = 0, sumY = 0;
  for (int i = 0; i < 40; i++) {
    sumX += analogRead(PIN_JOY_X);
    sumY += analogRead(PIN_JOY_Y);
    delay(5);
  }
  centerX = sumX / 40;
  centerY = sumY / 40;
  sensorSawCarriage = sensorSeesCarriage();
  Serial.println("Ready. Button: home and play the song. Stick: left/right moves, up/down strikes.");
}

void loop() {
  if (buttonDown()) {
    delay(30);  // a real press, not a bounce
    if (buttonDown()) playSong();
    return;
  }
  manualControl();
}
