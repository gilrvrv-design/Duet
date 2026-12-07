// Duet xylophone demo: the carriage homes, then plays the short song below.
// For showing and debugging the xylophone only.
//
// Arduino IDE: board "ESP32 Dev Module", Serial Monitor at 115200 baud. No libraries.
//
//   joystick button     : home, then play the song; press again to stop it
//   stick left / right  : move the carriage by hand   (only while no song plays)
//   stick up / down     : one strike                  (only while no song plays)
// Until the carriage has been at the home sensor, the stick only moves it toward
// the sensor: before that, the sketch does not know where the far end is.
// If the carriage reaches the sensor when the count says it is elsewhere, the count
// is corrected to 0 and the difference is printed: that is how many steps were lost.
// Leave the stick alone while the board starts: its rest position is read then.

// ---- Pins (the bench wiring) ------------------------------------------------
const int PIN_STEP   = 25;  // stepper driver STEP
const int PIN_DIR    = 27;  // stepper driver DIR   (EN is wired to GND)
const int PIN_RELAY  = 26;  // relay module S
const int PIN_SENSOR = 33;  // proximity sensor signal
const int PIN_JOY_X  = 34;  // joystick VRx
const int PIN_JOY_Y  = 35;  // joystick VRy
const int PIN_JOY_SW = 32;  // joystick SW (button)

// ---- The song: which bottle (0 is the first), and how many beats until the next --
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

// ---- The xylophone: where its bottles are --------------------------------------
// One entry per bottle, in steps from the home sensor; bottle 0 is the first entry.
// Six bottles. Assumed for now: the first at 15 mm, then every 40 mm. Replace each
// with the position the calibrate sketch prints over that bottle.
const long BOTTLE_STEPS[] = {75, 275, 475, 675, 875, 1075};
const long RAIL_STEPS = 1143;      // measured: the last safe step before the far end
const float STEPS_PER_MM = 5.0;    // full steps: 200 per turn, 40 mm of belt per turn

// ---- Motor ------------------------------------------------------------------
const int STEP_HALF_US = 1000;  // STEP high this long, then low this long (500 steps a second)
const int AWAY_FROM_HOME = HIGH;  // DIR level that moves away from the sensor;
                                  // change to LOW if homing runs the wrong way

// ---- Homing -----------------------------------------------------------------
// true : the carriage runs toward the sensor until the sensor sees it.
// false: no homing; put the carriage at the home position by hand before pressing play.
const bool USE_HOME_SENSOR = true;
const int SENSOR_ACTIVE_LEVEL = LOW;  // level on the pin when the sensor sees metal
const long HOME_BACKOFF_STEPS = 200;  // off the sensor first, at most this far, to approach it afresh
const long HOME_EXTRA_STEPS = 50;     // homing gives up this far past where the sensor should be

// ---- Relay ------------------------------------------------------------------
const int RELAY_ON_LEVEL = HIGH;  // change to LOW if the relay is on at rest
const int STRIKE_MS = 80;

// ---- Joystick ---------------------------------------------------------------
const int JOY_PUSHED = 500;    // this far from rest counts as pushed
const int JOY_CENTERED = 250;  // this close to rest counts as centered

int centerX, centerY;
long positionSteps = 0;  // where the carriage is, in steps from home; only true once homed
bool homed = false;
bool sensorSawCarriage = false;  // at the step before this one
bool readyToTap = true;

bool buttonDown() { return digitalRead(PIN_JOY_SW) == LOW; }
bool sensorSeesCarriage() { return digitalRead(PIN_SENSOR) == SENSOR_ACTIVE_LEVEL; }

void waitForButtonRelease() {
  while (buttonDown()) delay(10);
  delay(30);
}

void setDirection(int level) {
  if (digitalRead(PIN_DIR) != level) {
    digitalWrite(PIN_DIR, level);
    delay(10);
  }
}

void takeStep() {
  digitalWrite(PIN_STEP, HIGH);
  delayMicroseconds(STEP_HALF_US);
  digitalWrite(PIN_STEP, LOW);
  delayMicroseconds(STEP_HALF_US);
  bool towardHome = digitalRead(PIN_DIR) != AWAY_FROM_HOME;
  positionSteps += towardHome ? -1 : 1;

  // Arriving at the sensor is step 0, whatever the count says: the motor lost steps.
  bool sees = sensorSeesCarriage();
  if (homed && towardHome && sees && !sensorSawCarriage) {
    Serial.printf("Sensor reached at a count of %ld steps: corrected to 0\n", positionSteps);
    positionSteps = 0;
  }
  sensorSawCarriage = sees;
}

void strike() {
  digitalWrite(PIN_RELAY, RELAY_ON_LEVEL);
  delay(STRIKE_MS);
  digitalWrite(PIN_RELAY, !RELAY_ON_LEVEL);
}

// Off the sensor if the carriage is on it, then toward the sensor until it sees the
// carriage: zero is always the same point, approached from the same side.
// False if stopped or never seen.
bool home() {
  if (!USE_HOME_SENSOR) {
    Serial.println("Home: where the carriage is now");
    positionSteps = 0;
    homed = true;
    return true;
  }
  Serial.println("Homing...");
  setDirection(AWAY_FROM_HOME);
  for (long i = 0; i < HOME_BACKOFF_STEPS && sensorSeesCarriage(); i++) {
    if (buttonDown()) return false;
    takeStep();
  }
  if (sensorSeesCarriage()) {
    Serial.println("Homing FAILED: the sensor still sees the carriage after backing off");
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
    Serial.println("Homing FAILED: the sensor never saw the carriage");
    return false;
  }
  positionSteps = 0;
  homed = true;
  Serial.println("Homed");
  return true;
}

// To a bottle. False if the button stopped it.
bool moveToBottle(int bottle) {
  long target = BOTTLE_STEPS[bottle];
  while (positionSteps != target) {
    if (buttonDown()) return false;
    // Chosen at every step: a correction at the sensor can put the target on the other side.
    setDirection(target > positionSteps ? AWAY_FROM_HOME : !AWAY_FROM_HOME);
    takeStep();
  }
  return true;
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
  if (!home() || !moveToBottle(SONG[0].bottle)) return false;
  unsigned long due = millis();  // the song's clock starts with the carriage at the first note
  for (int i = 0; i < SONG_LENGTH; i++) {
    if (!moveToBottle(SONG[i].bottle) || !waitUntil(due) || buttonDown()) return false;
    Serial.printf("Note %d: bottle %d at %ld steps, %ld ms late\n", i + 1, SONG[i].bottle,
                  positionSteps, (long)(millis() - due));
    strike();
    due += SONG[i].beats * BEAT_MS;
  }
  return true;
}

// The song and the bottle list are edited by hand: every note on a listed bottle, and
// every bottle on the rail. Says what is wrong, if anything is.
bool songFitsTheRail() {
  const int bottles = sizeof(BOTTLE_STEPS) / sizeof(BOTTLE_STEPS[0]);
  bool fits = true;
  for (int i = 0; i < bottles; i++) {
    if (BOTTLE_STEPS[i] < 0 || BOTTLE_STEPS[i] > RAIL_STEPS) {
      Serial.printf("BOTTLE_STEPS: bottle %d is at %ld steps; the rail is 0 to %ld\n", i,
                    BOTTLE_STEPS[i], RAIL_STEPS);
      fits = false;
    }
  }
  for (int i = 0; i < SONG_LENGTH; i++) {
    if (SONG[i].bottle < 0 || SONG[i].bottle >= bottles) {
      Serial.printf("SONG: note %d is on bottle %d; BOTTLE_STEPS lists bottles 0 to %d\n", i + 1,
                    SONG[i].bottle, bottles - 1);
      fits = false;
    }
  }
  return fits;
}

void playSong() {
  if (!songFitsTheRail()) {
    Serial.println("Song: not played");
    waitForButtonRelease();
    return;
  }
  Serial.println("Song: start");
  waitForButtonRelease();
  bool finished = playNotes();
  digitalWrite(PIN_RELAY, !RELAY_ON_LEVEL);
  Serial.println(finished ? "Song: finished" : "Song: stopped");
  waitForButtonRelease();
}

// The stick, while no song plays: X moves the carriage, Y strikes once per push.
void manualControl() {
  int dx = analogRead(PIN_JOY_X) - centerX;
  int dy = analogRead(PIN_JOY_Y) - centerY;

  bool towardHome = dx < 0;
  bool atHome = USE_HOME_SENSOR && sensorSeesCarriage();  // no further: the rail ends there
  if (atHome && !homed) {
    positionSteps = 0;
    homed = true;
    Serial.println("At the sensor: the stick now moves both ways");
  }
  bool mayMove = towardHome ? !atHome : homed && positionSteps < RAIL_STEPS;
  if (abs(dx) > JOY_PUSHED && mayMove) {
    setDirection(towardHome ? !AWAY_FROM_HOME : AWAY_FROM_HOME);
    takeStep();
  } else {
    delay(2);
  }

  if (readyToTap && abs(dx) < JOY_CENTERED && abs(dy) > JOY_PUSHED) {
    Serial.printf("Strike (carriage at %ld steps, sensor %s)\n", positionSteps,
                  sensorSeesCarriage() ? "sees it" : "sees nothing");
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
