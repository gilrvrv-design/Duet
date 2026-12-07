// Duet calibrate: move the carriage with the joystick and read its position.
//
// Arduino IDE: board "ESP32 Dev Module", Serial Monitor at 115200 baud. No libraries.
//
//   stick left / right : move the carriage
//   joystick button    : call the current position 0
//
// Each time the carriage stops, the Serial Monitor shows its position in steps
// and whether the sensor sees it. Nothing stops the carriage at either end.

const int PIN_STEP   = 25;  // stepper driver STEP
const int PIN_DIR    = 27;  // stepper driver DIR
const int PIN_SENSOR = 33;  // proximity sensor signal
const int PIN_JOY_X  = 34;  // joystick VRx
const int PIN_JOY_SW = 32;  // joystick SW (button)

const int STEP_WAIT_US = 2000;  // time between steps: 100 mm a second
const int JOY_PUSHED = 500;     // this far from rest counts as pushed

int restX;
long position = 0;  // in steps, counted up while DIR is HIGH
bool moved = false;

void setup() {
  Serial.begin(115200);
  pinMode(PIN_STEP, OUTPUT);
  pinMode(PIN_DIR, OUTPUT);
  pinMode(PIN_SENSOR, INPUT_PULLUP);
  pinMode(PIN_JOY_SW, INPUT_PULLUP);
  restX = analogRead(PIN_JOY_X);  // leave the stick alone while the board starts
}

void loop() {
  int push = analogRead(PIN_JOY_X) - restX;

  if (abs(push) > JOY_PUSHED) {
    digitalWrite(PIN_DIR, push > 0 ? HIGH : LOW);
    digitalWrite(PIN_STEP, HIGH);
    delayMicroseconds(10);
    digitalWrite(PIN_STEP, LOW);
    delayMicroseconds(STEP_WAIT_US);
    position += push > 0 ? 1 : -1;
    moved = true;
    return;
  }

  if (digitalRead(PIN_JOY_SW) == LOW && position != 0) {
    position = 0;
    moved = true;
  }

  if (moved) {
    moved = false;
    Serial.print("position ");
    Serial.print(position);
    Serial.print(" steps, DIR ");
    Serial.print(digitalRead(PIN_DIR) == HIGH ? "HIGH" : "LOW");
    Serial.println(digitalRead(PIN_SENSOR) == LOW ? ", sensor sees the carriage" : "");
  }
}
