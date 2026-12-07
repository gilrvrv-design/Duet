// Duet calibrate: move the carriage with the joystick and read its position.
//
// Arduino IDE: board "ESP32 Dev Module", Serial Monitor at 115200 baud. No libraries.
//
//   stick X  : move the carriage
//   stick Y  : one strike
//   button   : motor test, 100 pulses forward and 100 back
//
// The Serial Monitor shows the position each time the carriage stops, and the
// position where the sensor starts and stops seeing the carriage.
// Nothing stops the carriage at either end.

const int X_PIN = 34;
const int Y_PIN = 35;
const int BUTTON_PIN = 32;

const int STEP_PIN = 25;
const int DIR_PIN = 27;
const int RELAY_PIN = 26;
const int SENSOR_PIN = 33;

const int RELAY_ON = HIGH;
const int RELAY_OFF = LOW;
const int SENSOR_ON = LOW;  // level on the pin when the sensor sees metal

int centerX;
int centerY;
bool readyToTap = true;
unsigned long lastDebug = 0;

long position = 0;  // in pulses from where the board started, up while DIR is HIGH
bool wasMoving = false;
bool sensorWasOn = false;

void printPosition(const char* label) {
  Serial.printf("%s | position=%ld | sensor=%s\n", label, position, sensorWasOn ? "ON" : "off");
}

void checkSensor() {
  bool sensorOn = digitalRead(SENSOR_PIN) == SENSOR_ON;
  if (sensorOn != sensorWasOn) {
    sensorWasOn = sensorOn;
    printPosition(sensorOn ? "SENSOR ON" : "SENSOR OFF");
  }
}

void takeStep() {
  // Timing from the working motor test.
  digitalWrite(STEP_PIN, HIGH);
  delayMicroseconds(1000);
  digitalWrite(STEP_PIN, LOW);
  delayMicroseconds(1000);

  position += digitalRead(DIR_PIN) == HIGH ? 1 : -1;
  checkSensor();
}

void move100Pulses(int direction) {
  digitalWrite(DIR_PIN, direction);
  delay(10);

  for (int i = 0; i < 100; i++) {
    takeStep();
  }
}

void testMotor() {
  digitalWrite(RELAY_PIN, RELAY_OFF);

  Serial.println("Forward: sending 100 pulses");
  move100Pulses(HIGH);
  printPosition("Forward pulses complete");
  delay(1000);

  Serial.println("Backward: sending 100 pulses");
  move100Pulses(LOW);
  printPosition("Backward pulses complete");
  delay(1000);

  Serial.println("Test finished. Release button and center joystick.");
}

void setup() {
  Serial.begin(115200);

  digitalWrite(RELAY_PIN, RELAY_OFF);
  pinMode(RELAY_PIN, OUTPUT);

  digitalWrite(STEP_PIN, LOW);
  pinMode(STEP_PIN, OUTPUT);

  digitalWrite(DIR_PIN, LOW);
  pinMode(DIR_PIN, OUTPUT);

  pinMode(BUTTON_PIN, INPUT_PULLUP);
  pinMode(SENSOR_PIN, INPUT_PULLUP);
  analogReadResolution(12);

  Serial.println("Keep joystick centered...");
  delay(2000);

  long sumX = 0;
  long sumY = 0;

  for (int i = 0; i < 40; i++) {
    sumX += analogRead(X_PIN);
    sumY += analogRead(Y_PIN);
    delay(5);
  }

  centerX = sumX / 40;
  centerY = sumY / 40;

  Serial.printf("Center: X=%d, Y=%d\n", centerX, centerY);
  Serial.println("Ready: X=move, Y=tap, button=motor test.");
  checkSensor();
}

void loop() {
  // Button: run the motor test once per press.
  if (digitalRead(BUTTON_PIN) == LOW) {
    delay(30);

    if (digitalRead(BUTTON_PIN) == LOW) {
      testMotor();

      // Wait until the button is released.
      while (digitalRead(BUTTON_PIN) == LOW) {
        delay(10);
      }

      // Wait until both axes are centered.
      while (abs(analogRead(X_PIN) - centerX) > 250 ||
             abs(analogRead(Y_PIN) - centerY) > 250) {
        delay(10);
      }

      readyToTap = true;
      Serial.println("Joystick control resumed.");
      return;
    }
  }

  int x = analogRead(X_PIN);
  int y = analogRead(Y_PIN);

  int dx = x - centerX;
  int dy = y - centerY;

  // Debug readings every 300 ms while off-center.
  if ((abs(dx) > 500 || abs(dy) > 500) &&
      millis() - lastDebug >= 300) {
    lastDebug = millis();

    Serial.printf(
      "OFF CENTER | X=%d (offset=%d) | Y=%d (offset=%d)\n",
      x, dx, y, dy
    );
  }

  // X: move the stepper while tilted.
  if (abs(dx) > 500) {
    int direction = dx > 0 ? HIGH : LOW;

    if (digitalRead(DIR_PIN) != direction) {
      digitalWrite(DIR_PIN, direction);
      delay(10);
    }

    takeStep();
    wasMoving = true;
  } else {
    if (wasMoving) {
      wasMoving = false;
      printPosition("STOPPED");
    }
    checkSensor();
    delay(2);
  }

  // Solenoid: X MUST be centered, and Y must be tilted.
  if (readyToTap && abs(dx) < 250 && abs(dy) > 500) {
    Serial.printf(
      "SOLENOID TRIGGER | X=%d (offset=%d) | Y=%d (offset=%d)\n",
      x, dx, y, dy
    );
    printPosition("STRIKE");

    readyToTap = false;

    digitalWrite(RELAY_PIN, RELAY_ON);
    delay(80);
    digitalWrite(RELAY_PIN, RELAY_OFF);

    delay(500);
  }

  // Return Y to center before another tap.
  if (abs(dy) < 250) {
    readyToTap = true;
  }
}
