// bench_check: prints what the joystick, the home sensor and the distance sensor
// say, twice a second. Moves nothing. Serial Monitor at 115200.

#include <Wire.h>

const int PIN_JOY_X = 34;
const int PIN_JOY_Y = 35;
const int PIN_BUTTON = 32;
const int PIN_HOME = 33;
const int SENSOR_ADDRESS = 0x29;

// True if the distance sensor answers with its data wires on these two pins.
bool sensorAnswers(int sda, int scl) {
  Wire.begin(sda, scl);
  Wire.beginTransmission(SENSOR_ADDRESS);
  bool answered = Wire.endTransmission() == 0;
  Wire.end();
  return answered;
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_BUTTON, INPUT_PULLUP);
  pinMode(PIN_HOME, INPUT_PULLUP);
}

void loop() {
  const char* distance = sensorAnswers(17, 16)   ? "ANSWERS (SDA 17, SCL 16)"
                         : sensorAnswers(16, 17) ? "ANSWERS (SDA 16, SCL 17)"
                                                 : "no answer";
  Serial.printf("X=%4d  Y=%4d  button=%-4s  home=%-7s  distance sensor: %s\n",
                analogRead(PIN_JOY_X), analogRead(PIN_JOY_Y),
                digitalRead(PIN_BUTTON) == LOW ? "down" : "up",
                digitalRead(PIN_HOME) == LOW ? "sees it" : "clear", distance);
  delay(500);
}
