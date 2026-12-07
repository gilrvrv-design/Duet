// Duet calibrate: move the carriage with the joystick and read its position.
//
// Arduino IDE: board "ESP32 Dev Module", Serial Monitor at 115200 baud. No libraries.
//
//   button   : home, moving towards the sensor until it sees the carriage
//   stick X  : move the carriage
//   stick Y  : one strike
//
// The Serial Monitor shows the position, in steps from the sensor, each time the
// carriage reaches the sensor and at each strike. Moving with the stick does
// not stop at the sensor or at the far end.

const int X_PIN = 34;
const int Y_PIN = 35;
const int BUTTON_PIN = 32;
const int SENSOR_PIN = 33;

const int STEP_PIN = 25;
const int DIR_PIN = 27;
const int RELAY_PIN = 26;

const int RELAY_ON = HIGH;
const int RELAY_OFF = LOW;

const int HOME_DIRECTION = LOW;
const int BACKOFF_DIRECTION = HIGH;
const int MAX_HOME_STEPS = 2000;
const int MAX_BACKOFF_STEPS = 200;

int centerX;
int centerY;
int previousSensorState;

long carriageSteps = 0;
long sensorZeroSteps = 0;
bool sensorReferenced = false;
bool readyToTap = true;

void printEvent(const char* event) {
  if (sensorReferenced) {
    Serial.printf("%s | carriage=%ld steps from sensor\n",
                  event, carriageSteps - sensorZeroSteps);
  } else {
    Serial.printf("%s | carriage position unknown (sensor not referenced)\n",
                  event);
  }
}

void checkProximitySensor() {
  int state = digitalRead(SENSOR_PIN);

  if (previousSensorState == HIGH && state == LOW) {
    if (!sensorReferenced) {
      sensorZeroSteps = carriageSteps;
      sensorReferenced = true;
    }

    printEvent("PROXIMITY HIT");
  }

  previousSensorState = state;
}

void delayWithSensorPolling(unsigned long durationMs) {
  unsigned long start = millis();

  while (millis() - start < durationMs) {
    checkProximitySensor();
    delay(1);
  }
}

void takeStep() {
  int stepDirection = digitalRead(DIR_PIN) == HIGH ? 1 : -1;

  digitalWrite(STEP_PIN, HIGH);
  delayMicroseconds(1000);
  digitalWrite(STEP_PIN, LOW);
  delayMicroseconds(1000);

  carriageSteps += stepDirection;
}

void homeCarriage() {
  digitalWrite(RELAY_PIN, RELAY_OFF);

  // Clear the sensor first if the carriage is already over it.
  if (digitalRead(SENSOR_PIN) == LOW) {
    digitalWrite(DIR_PIN, BACKOFF_DIRECTION);
    delay(10);

    for (int i = 0;
         i < MAX_BACKOFF_STEPS && digitalRead(SENSOR_PIN) == LOW;
         i++) {
      takeStep();
    }

    if (digitalRead(SENSOR_PIN) == LOW) {
      previousSensorState = LOW;
      Serial.printf("HOME FAILED | sensor still on after %d steps away from it\n",
                    MAX_BACKOFF_STEPS);
      return;
    }
  }

  previousSensorState = HIGH;
  digitalWrite(DIR_PIN, HOME_DIRECTION);
  delay(10);

  // Check before each pulse so the carriage stops when the sensor activates.
  for (int steps = 0; steps <= MAX_HOME_STEPS; steps++) {
    if (digitalRead(SENSOR_PIN) == LOW) {
      sensorZeroSteps = carriageSteps;
      sensorReferenced = true;
      previousSensorState = LOW;
      printEvent("PROXIMITY HIT");
      return;
    }

    if (steps == MAX_HOME_STEPS) {
      Serial.printf("HOME FAILED | sensor not reached in %d steps\n", MAX_HOME_STEPS);
      return;
    }

    takeStep();
  }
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

  // Keep the joystick centered during startup calibration.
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
  previousSensorState = digitalRead(SENSOR_PIN);
}

void loop() {
  // Home once per button press.
  if (digitalRead(BUTTON_PIN) == LOW) {
    delay(30);

    if (digitalRead(BUTTON_PIN) == LOW) {
      homeCarriage();

      while (digitalRead(BUTTON_PIN) == LOW) {
        delayWithSensorPolling(10);
      }

      // Resume manual control after both axes are centered.
      while (abs(analogRead(X_PIN) - centerX) > 250 ||
             abs(analogRead(Y_PIN) - centerY) > 250) {
        delayWithSensorPolling(10);
      }

      readyToTap = true;
      return;
    }
  }

  checkProximitySensor();

  int dx = analogRead(X_PIN) - centerX;
  int dy = analogRead(Y_PIN) - centerY;

  if (abs(dx) > 500) {
    int direction = dx > 0 ? HIGH : LOW;

    if (digitalRead(DIR_PIN) != direction) {
      digitalWrite(DIR_PIN, direction);
      delayWithSensorPolling(10);
    }

    takeStep();
  } else {
    delayWithSensorPolling(2);
  }

  // Tap only when X is centered and Y is tilted.
  if (readyToTap && abs(dx) < 250 && abs(dy) > 500) {
    readyToTap = false;
    printEvent("SOLENOID TRIGGER");

    digitalWrite(RELAY_PIN, RELAY_ON);
    delayWithSensorPolling(80);
    digitalWrite(RELAY_PIN, RELAY_OFF);

    delayWithSensorPolling(500);
  }

  if (abs(dy) < 250) {
    readyToTap = true;
  }
}
