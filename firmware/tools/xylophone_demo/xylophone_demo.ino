// Duet xylophone demo: the carriage homes, then plays the short song below.
// For showing and debugging the xylophone only.
//
// Arduino IDE: board "ESP32 Dev Module", Serial Monitor at 115200 baud. No libraries.
//
//   joystick button     : play the song; press again to stop it
//   stick left / right  : move the carriage by hand   (only while no song plays)
//   stick up / down     : one strike                  (only while no song plays)
// Leave the stick alone while the board starts: its rest position is read then.

// ---- Pins (the bench wiring) ------------------------------------------------
const int PIN_STEP   = 25;  // stepper driver STEP
const int PIN_DIR    = 27;  // stepper driver DIR   (EN is wired to GND)
const int PIN_RELAY  = 26;  // relay module S
const int PIN_SENSOR = 33;  // proximity sensor signal
const int PIN_JOY_X  = 34;  // joystick VRx
const int PIN_JOY_Y  = 35;  // joystick VRy
const int PIN_JOY_SW = 32;  // joystick SW (button)

// ---- The song: which bar (0 is the first), and how many beats until the next --
struct Note {
  int bar;
  float beats;
};
const Note SONG[] = {
  {0, 1}, {1, 1}, {2, 1}, {0, 1},  // Frere Jacques, on the first five bars
  {0, 1}, {1, 1}, {2, 1}, {0, 1},
  {2, 1}, {3, 1}, {4, 2},
  {2, 1}, {3, 1}, {4, 2},
};
const int SONG_LENGTH = sizeof(SONG) / sizeof(SONG[0]);
const int BEAT_MS = 700;  // a note the carriage cannot reach in time sounds late

// ---- The xylophone: where its bars are ----------------------------------------
const float FIRST_BAR_MM   = 15.0;  // from the home position to the first bar
const float BAR_SPACING_MM = 40.0;  // from one bar to the next
const float STEPS_PER_MM   = 5.0;   // full steps: 200 per turn, 40 mm of belt per turn

// ---- Motor ------------------------------------------------------------------
const int STEP_HALF_US = 1000;  // STEP high this long, then low this long (500 steps a second)
const int AWAY_FROM_HOME = HIGH;  // DIR level that moves away from the sensor;
                                  // change to LOW if homing runs the wrong way

// ---- Homing -----------------------------------------------------------------
// true : the carriage runs toward the sensor until the sensor sees it.
// false: no homing; put the carriage at the home position by hand before pressing play.
const bool USE_HOME_SENSOR = true;
const int SENSOR_ACTIVE_LEVEL = LOW;  // level on the pin when the sensor sees metal
const float HOME_GIVE_UP_MM = 700.0;  // stop homing after this far with no sensor

// ---- Relay ------------------------------------------------------------------
const int RELAY_ON_LEVEL = HIGH;  // change to LOW if the relay is on at rest
const int STRIKE_MS = 80;

// ---- Joystick ---------------------------------------------------------------
const int JOY_PUSHED = 500;    // this far from rest counts as pushed
const int JOY_CENTERED = 250;  // this close to rest counts as centered

int centerX, centerY;
long positionSteps = 0;  // where the carriage is, in steps from home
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
  positionSteps += digitalRead(PIN_DIR) == AWAY_FROM_HOME ? 1 : -1;
}

void strike() {
  digitalWrite(PIN_RELAY, RELAY_ON_LEVEL);
  delay(STRIKE_MS);
  digitalWrite(PIN_RELAY, !RELAY_ON_LEVEL);
}

// Toward the sensor until it sees the carriage. False if stopped or never seen.
bool home() {
  if (!USE_HOME_SENSOR) {
    Serial.println("Home: where the carriage is now");
    positionSteps = 0;
    return true;
  }
  Serial.println("Homing...");
  setDirection(!AWAY_FROM_HOME);
  long limit = HOME_GIVE_UP_MM * STEPS_PER_MM;
  for (long i = 0; i < limit && !sensorSeesCarriage(); i++) {
    if (buttonDown()) return false;
    takeStep();
  }
  if (!sensorSeesCarriage()) {
    Serial.println("Homing FAILED: the sensor never saw the carriage");
    return false;
  }
  positionSteps = 0;
  Serial.println("Homed");
  return true;
}

// To a bar. False if the button stopped it.
bool moveToBar(int bar) {
  long target = lround((FIRST_BAR_MM + bar * BAR_SPACING_MM) * STEPS_PER_MM);
  setDirection(target > positionSteps ? AWAY_FROM_HOME : !AWAY_FROM_HOME);
  while (positionSteps != target) {
    if (buttonDown()) return false;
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
  if (!home()) return false;
  unsigned long due = millis();
  for (int i = 0; i < SONG_LENGTH; i++) {
    if (!moveToBar(SONG[i].bar) || !waitUntil(due)) return false;
    Serial.printf("Note %d: bar %d, %ld ms late\n", i + 1, SONG[i].bar, (long)(millis() - due));
    strike();
    due += SONG[i].beats * BEAT_MS;
  }
  return true;
}

void playSong() {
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
  if (abs(dx) > JOY_PUSHED && !(towardHome && atHome)) {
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
  Serial.println("Ready. Button: play the song. Stick: left/right moves, up/down strikes.");
}

void loop() {
  if (buttonDown()) {
    delay(30);  // a real press, not a bounce
    if (buttonDown()) playSong();
    return;
  }
  manualControl();
}
