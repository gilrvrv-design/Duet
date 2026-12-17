// sensor_watch_2: asks the distance sensor ten times a second whether it is there,
// and counts every time it is not. Moves nothing. Serial Monitor at 115200.
//
// Slide the carriage by hand from one end of the rail to the other and watch:
// a line is printed only when something changes, plus a summary every 5 seconds.
// Changed from sensor_watch: it says each thing it is about to do at start-up, so a
// stall shows where it happened.

#include <Wire.h>

const int PIN_SDA = 16;
const int PIN_SCL = 17;
const int SENSOR_ADDRESS = 0x29;

unsigned long asked = 0;
unsigned long missed = 0;
bool answering = false;
unsigned long lastSummary = 0;

bool sensorAnswers() {
  Wire.beginTransmission(SENSOR_ADDRESS);
  return Wire.endTransmission() == 0;
}

void setup() {
  Serial.begin(115200);
  delay(500);  // lets the Serial Monitor catch the first line
  Serial.println("sensor_watch_2");
  Serial.println("Starting the bus...");
  Serial.flush();
  Wire.begin(PIN_SDA, PIN_SCL);
  Serial.println("Asking the sensor...");
  Serial.flush();
  answering = sensorAnswers();
  Serial.println(answering ? "Sensor ANSWERS" : "Sensor: NO ANSWER");
}

void loop() {
  bool now = sensorAnswers();
  asked++;
  if (!now) missed++;
  if (now != answering) {
    Serial.printf("%s  (at %lu s)\n", now ? "Sensor ANSWERS again" : "Sensor: NO ANSWER", millis() / 1000);
    answering = now;
  }
  if (millis() - lastSummary >= 5000) {
    lastSummary = millis();
    Serial.printf("So far: asked %lu times, no answer %lu times\n", asked, missed);
  }
  delay(100);
}
