// Duet rail measure: find the home direction, the rail's usable length and the
// position of each bar, by moving the carriage by hand and reading the numbers.
//
// Arduino IDE: board "ESP32 Dev Module", Serial Monitor at 115200 baud. No libraries.
//
//   stick left / right  : move the carriage, faster the further the stick is pushed
//   stick up / down     : one single step (0.2 mm) per push, for fine positioning
//   joystick button     : save the current position as a mark and print it
//   Serial Monitor  s   : one strike, to check the carriage is under a bar
//   Serial Monitor  p   : print every mark again
//
// How to measure:
//   1. Move the carriage until the sensor sees it. That point becomes 0 mm.
//      The sketch then refuses to move further that way.
//   2. Move to each bar, strike with "s" to check, press the button to mark it.
//   3. Move to the last safe point before the far end and mark that too.
// Nothing stops the carriage at the far end: watch it and go slowly there.
// Leave the stick alone while the board starts: its rest position is read then.

// ---- Pins (the bench wiring) ------------------------------------------------
const int PIN_STEP   = 25;  // stepper driver STEP
const int PIN_DIR    = 27;  // stepper driver DIR   (EN is wired to GND)
const int PIN_RELAY  = 26;  // relay module S
const int PIN_SENSOR = 33;  // proximity sensor signal
const int PIN_JOY_X  = 34;  // joystick VRx
const int PIN_JOY_Y  = 35;  // joystick VRy
const int PIN_JOY_SW = 32;  // joystick SW (button)

// ---- Settings ---------------------------------------------------------------
const float STEPS_PER_MM = 5.0;       // full steps: 200 per turn, 40 mm of belt per turn
const int SLOW_US = 4000;             // time between steps, stick barely pushed (50 mm a second)
const int FAST_US = 1000;             // time between steps, stick fully pushed (200 mm a second)
const int SENSOR_ACTIVE_LEVEL = LOW;  // level on the pin when the sensor sees metal
const int RELAY_ON_LEVEL = HIGH;      // change to LOW if the relay is on at rest
const int STRIKE_MS = 80;
const int JOY_DEAD_ZONE = 300;        // readings this close to rest count as "not pushed"
const int JOY_PUSHED = 1200;          // this far from rest counts as an up / down push
const int MAX_MARKS = 20;

int restX, restY;
long positionSteps = 0;   // steps from home, counted up while DIR is HIGH
bool homeFound = false;
int towardHome = LOW;     // the DIR level that ran into the sensor; set when home is found
long marks[MAX_MARKS];
int markCount = 0;
bool buttonWasDown = false;
bool nudgeArmed = true;   // one single step per up / down push

float mm(long steps) { return steps / STEPS_PER_MM; }

bool sensorSeesCarriage() { return digitalRead(PIN_SENSOR) == SENSOR_ACTIVE_LEVEL; }

void printPosition(const char* label) {
  Serial.print(label);
  Serial.print(positionSteps);
  Serial.print(" steps = ");
  Serial.print(mm(positionSteps), 1);
  Serial.println(homeFound ? " mm from home" : " mm from where the board started (home not found yet)");
}

void printMarks() {
  for (int i = 0; i < markCount; i++) {
    Serial.print("  mark ");
    Serial.print(i + 1);
    Serial.print(": ");
    Serial.print(mm(marks[i]), 1);
    Serial.print(" mm");
    if (i > 0) {
      Serial.print("   (");
      Serial.print(mm(marks[i] - marks[i - 1]), 1);
      Serial.print(" mm from the mark before)");
    }
    Serial.println();
  }
}

// One step in the given direction, unless it would push further into the sensor.
void step(int level, int waitUs) {
  if (sensorSeesCarriage() && homeFound && level == towardHome) return;
  if (digitalRead(PIN_DIR) != level) {
    digitalWrite(PIN_DIR, level);
    delay(2);
  }
  digitalWrite(PIN_STEP, HIGH);
  delayMicroseconds(10);
  digitalWrite(PIN_STEP, LOW);
  delayMicroseconds(waitUs);
  positionSteps += level == HIGH ? 1 : -1;

  if (sensorSeesCarriage() && !homeFound) {
    homeFound = true;
    towardHome = level;
    positionSteps = 0;
    markCount = 0;
    Serial.println("Home found: this point is 0 mm. Marks from before are dropped.");
    Serial.print("For the demo sketch: AWAY_FROM_HOME = ");
    Serial.println(towardHome == HIGH ? "LOW" : "HIGH");
  }
}

void strike() {
  digitalWrite(PIN_RELAY, RELAY_ON_LEVEL);
  delay(STRIKE_MS);
  digitalWrite(PIN_RELAY, !RELAY_ON_LEVEL);
}

void setup() {
  Serial.begin(115200);
  delay(500);
  pinMode(PIN_STEP, OUTPUT);
  pinMode(PIN_DIR, OUTPUT);
  digitalWrite(PIN_RELAY, !RELAY_ON_LEVEL);  // off before the pin becomes an output
  pinMode(PIN_RELAY, OUTPUT);
  pinMode(PIN_SENSOR, INPUT_PULLUP);
  pinMode(PIN_JOY_SW, INPUT_PULLUP);
  restX = analogRead(PIN_JOY_X);
  restY = analogRead(PIN_JOY_Y);
  Serial.println("Duet rail measure. Move the carriage to the sensor first.");
}

void loop() {
  int pushX = analogRead(PIN_JOY_X) - restX;
  int pushY = analogRead(PIN_JOY_Y) - restY;

  if (abs(pushX) > JOY_DEAD_ZONE) {
    int reach = pushX > 0 ? 4095 - restX : restX;  // on 5 V the stick rests above the middle
    int waitUs = constrain(map(abs(pushX), JOY_DEAD_ZONE, reach, SLOW_US, FAST_US), FAST_US, SLOW_US);
    step(pushX > 0 ? HIGH : LOW, waitUs);
    return;  // keep the step timing even: nothing else while the carriage moves
  }

  if (abs(pushY) > JOY_PUSHED && nudgeArmed) {
    nudgeArmed = false;
    step(pushY > 0 ? HIGH : LOW, SLOW_US);
    printPosition("Position: ");
  }
  if (abs(pushY) < JOY_DEAD_ZONE) nudgeArmed = true;

  bool buttonDown = digitalRead(PIN_JOY_SW) == LOW;
  if (buttonDown && !buttonWasDown && markCount < MAX_MARKS) {
    marks[markCount++] = positionSteps;
    printPosition("Marked: ");
    printMarks();
  }
  buttonWasDown = buttonDown;

  if (Serial.available()) {
    char key = Serial.read();
    if (key == 's') strike();
    if (key == 'p') { printPosition("Position: "); printMarks(); }
  }
  delay(10);  // settles the button's contact bounce
}
