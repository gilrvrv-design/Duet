// Duet calibrate: move the carriage with the joystick and read its position.
//
// Arduino IDE: board "ESP32 Dev Module", Serial Monitor at 115200 baud. No libraries.
//
//   stick X  : move the carriage
//   stick Y  : one strike
//
// The Serial Monitor shows the position when the carriage reaches the sensor
// and at each strike. Nothing stops the carriage at either end.

const int X_PIN = 34;
const int Y_PIN = 35;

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

long position = 0;  // in pulses from where the board started, up while DIR is HIGH
bool sensorWasOn = false;

void takeStep() {
  // Timing from the working motor test.
  digitalWrite(STEP_PIN, HIGH);
  delayMicroseconds(1000);
  digitalWrite(STEP_PIN, LOW);
  delayMicroseconds(1000);

  position += digitalRead(DIR_PIN) == HIGH ? 1 : -1;
}

void setup() {
  Serial.begin(115200);

  digitalWrite(RELAY_PIN, RELAY_OFF);
  pinMode(RELAY_PIN, OUTPUT);

  digitalWrite(STEP_PIN, LOW);
  pinMode(STEP_PIN, OUTPUT);

  digitalWrite(DIR_PIN, LOW);
  pinMode(DIR_PIN, OUTPUT);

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

  Serial.println("Ready: X=move, Y=strike.");
}

void loop() {
  int dx = analogRead(X_PIN) - centerX;
  int dy = analogRead(Y_PIN) - centerY;

  // X: move the stepper while tilted.
  if (abs(dx) > 500) {
    int direction = dx > 0 ? HIGH : LOW;

    if (digitalRead(DIR_PIN) != direction) {
      digitalWrite(DIR_PIN, direction);
      delay(10);
    }

    takeStep();
  } else {
    delay(2);
  }

  // Sensor: print once, at the point where it starts to see the carriage.
  bool sensorOn = digitalRead(SENSOR_PIN) == SENSOR_ON;
  if (sensorOn && !sensorWasOn) {
    Serial.printf("SENSOR at %ld\n", position);
  }
  sensorWasOn = sensorOn;

  // Solenoid: X must be centered, and Y must be tilted.
  if (readyToTap && abs(dx) < 250 && abs(dy) > 500) {
    Serial.printf("STRIKE at %ld\n", position);

    readyToTap = false;

    digitalWrite(RELAY_PIN, RELAY_ON);
    delay(80);
    digitalWrite(RELAY_PIN, RELAY_OFF);

    delay(500);
  }

  // Return Y to center before another strike.
  if (abs(dy) < 250) {
    readyToTap = true;
  }
}
