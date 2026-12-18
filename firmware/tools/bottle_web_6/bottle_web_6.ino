// bottle_web_6: the bottles played from a web page, as well as by the joystick.
// Changed from bottle_web_5: with WIFI_NAME left empty the board goes straight to
// making its own network, without first trying to join one, and prints whether that
// network started.
//
// The board serves a page. On the page, a click on a bottle sends the carriage there
// and strikes it; other buttons find the bottles again and play the song.
//
// To reach the page, join the Wi-Fi "xylophone WIFI" on the computer or phone, then
// open http://192.168.4.1. That device has no internet meanwhile.
// To use an existing Wi-Fi instead, put its name and password in WIFI_NAME and
// WIFI_PASSWORD; the Serial Monitor at 115200 then prints the address to open.
//
// Stick left / right moves the carriage. Stick up / down strikes once.
// The joystick button homes, finds the bottles and plays SONG; press again to stop.
//
// Library: "Adafruit VL53L1X" (Arduino IDE: Tools > Manage Libraries).

#include <WiFi.h>
#include <WebServer.h>
#include <Wire.h>
#include <Adafruit_VL53L1X.h>

// ---- Wi-Fi ------------------------------------------------------------------
const char WIFI_NAME[] = "";      // empty: the board makes its own network
const char WIFI_PASSWORD[] = "";
const char OWN_WIFI_NAME[] = "xylophone WIFI";  // the network the board makes itself
const char OWN_WIFI_PASSWORD[] = "bottles123";  // at least 8 characters

// ---- Pins -------------------------------------------------------------------
const int PIN_STEP = 25;
const int PIN_DIR = 27;
const int PIN_RELAY = 26;
const int PIN_HOME = 33;    // home sensor: LOW when it sees the carriage
const int PIN_BUTTON = 32;  // joystick SW: LOW when pressed
const int PIN_STICK_X = 34;
const int PIN_STICK_Y = 35;
const int PIN_SDA = 16;
const int PIN_SCL = 17;

// ---- The song: which bottle (0 is the one nearest home), one beat each ----------
const int REST = -1;  // a beat with no strike
const int SONG[] = {  // Frere Jacques; the last line is changed to stay on six bottles
    0, 1, 2, 0,          0, 1, 2, 0,
    2, 3, 4, REST,       2, 3, 4, REST,
    4, 5, 4, 3, 2, 0,    4, 5, 4, 3, 2, 0,
    2, 1, 0, REST,       2, 1, 0};
const int SONG_LENGTH = sizeof(SONG) / sizeof(SONG[0]);
const int BEAT_MS = 700;  // a longer drive than this makes that one note late

// ---- Settings ---------------------------------------------------------------
const long RAIL_STEPS = 1143;      // the rail, in steps from the home sensor
const float STEPS_PER_MM = 5.0;
const int BOTTLE_NEAR_MM = 200;    // closer than this: the sensor is under a bottle
const float STRIKE_SHIFT_MM = 0;   // moves every strike: + away from home, - toward home
const int STEP_HALF_US = 1000;     // STEP high this long, then low this long
const int START_HALF_US = 2500;    // the same, for the first and last step of a drive
const int RAMP_STEPS = 25;         // steps to get from one to the other
const int AWAY_FROM_HOME = HIGH;   // DIR level that moves away from the home sensor
const int STRIKE_MS = 80;
const int MAX_BOTTLES = 8;
const int SENSOR_WAIT_MS = 200;  // a reading takes about 20
const int STICK_REST = 2700;    // what either axis reads when the stick is let go
const int STICK_PUSHED = 800;   // this far from rest counts as pushed
const int STICK_BACK = 400;     // back this close to rest before the next strike

const int SENSOR_ADDRESS = 0x29;
Adafruit_VL53L1X sensor;
WebServer server(80);

long position = 0;         // steps from the home sensor
long middleOut[MAX_BOTTLES];   // each bottle's middle, measured moving away from home
long middleBack[MAX_BOTTLES];  // the same, measured moving toward home
int bottles = 0;           // how many the last scan found
bool underBottle = false;  // what the last two readings agree on
bool lastNear = false;
long lastReadingAt = 0;    // where the carriage was at the reading before this one
int sensorJob = 0;         // which piece of the sensor's work the next step does
long edgeAt = 0;           // where it was at the first of the two readings that agreed

bool atHome() { return digitalRead(PIN_HOME) == LOW; }
bool buttonDown() { return digitalRead(PIN_BUTTON) == LOW; }

// One step, always the same length. work() runs inside it, so it costs no time
// as long as it is shorter than the step.
void step(int direction, void (*work)() = nullptr, unsigned long halfUs = STEP_HALF_US) {
  unsigned long start = micros();
  digitalWrite(PIN_DIR, direction);
  delayMicroseconds(2);
  digitalWrite(PIN_STEP, HIGH);
  position += direction == AWAY_FROM_HOME ? 1 : -1;
  if (work) work();
  while (micros() - start < halfUs) {}
  digitalWrite(PIN_STEP, LOW);
  while (micros() - start < 2 * halfUs) {}
}

// A drive that starts and stops gently: slow near either end, full speed between.
void moveTo(long target) {
  long from = position;
  while (position != target) {
    long fromEnd = min(labs(position - from), labs(target - position) - 1);
    long slowBy = (START_HALF_US - STEP_HALF_US) * max(RAMP_STEPS - fromEnd, 0L) / RAMP_STEPS;
    step(target > position ? AWAY_FROM_HOME : !AWAY_FROM_HOME, nullptr, STEP_HALF_US + slowBy);
  }
}

void strike() {
  digitalWrite(PIN_RELAY, HIGH);
  delay(STRIKE_MS);
  digitalWrite(PIN_RELAY, LOW);
}

bool sensorAnswers() {
  Wire.beginTransmission(SENSOR_ADDRESS);
  return Wire.endTransmission() == 0;
}

// Restarts the sensor, as if its power had been switched off and on, and sets it
// ranging. False when it does not answer. Asked first: the library waits for ever
// on a sensor that does not answer.
bool startSensor() {
  if (!sensorAnswers()) return false;
  for (int value = 0; value <= 1; value++) {
    Wire.beginTransmission(SENSOR_ADDRESS);
    Wire.write(0x00);  // the restart register, 0x0000
    Wire.write(0x00);
    Wire.write(value);
    Wire.endTransmission();
    delay(2);
  }
  sensor.begin(SENSOR_ADDRESS, &Wire);
  sensor.setTimingBudget(20);
  sensor.VL53L1X_SetInterMeasurementInMs(20);
  sensor.startRanging();
  return true;
}

// Waits for the next reading the sensor makes. False when none comes.
bool readingReady() {
  sensor.clearInterrupt();
  unsigned long asked = millis();
  while (!sensor.dataReady()) {
    if (millis() - asked > SENSOR_WAIT_MS) return false;
    delay(1);
  }
  return true;
}

// The next reading, in mm; 0 when it ranges nothing. A sensor that has stopped
// giving readings is started again.
int freshReading() {
  if (!readingReady()) {
    Serial.println("The distance sensor stopped: starting it again");
    if (!startSensor() || !readingReady()) return 0;
  }
  int mm = sensor.distance();
  sensor.clearInterrupt();
  return mm > 0 ? mm : 0;
}

bool isNear(int mm) { return mm > 0 && mm < BOTTLE_NEAR_MM; }

// While moving, one piece per step so that no step is stretched: ask whether a
// reading is ready, then take it, then tell the sensor it was taken. Two readings in
// a row must agree before underBottle changes, so one stray reading changes nothing.
void watchSensor() {
  if (sensorJob == 0) {
    if (sensor.dataReady()) sensorJob = 1;
  } else if (sensorJob == 1) {
    bool near = isNear(sensor.distance());
    if (near == lastNear && near != underBottle) {
      underBottle = near;
      edgeAt = lastReadingAt;
    }
    lastNear = near;
    lastReadingAt = position;
    sensorJob = 2;
  } else {
    sensor.clearInterrupt();
    sensorJob = 0;
  }
}

// Off the home sensor, then back onto it: zero is always approached the same way.
bool home() {
  for (long i = 0; i < 200 && atHome(); i++) step(AWAY_FROM_HOME);
  for (long i = 0; i < RAIL_STEPS + 50 && !atHome(); i++) step(!AWAY_FROM_HOME);
  position = 0;
  return atHome();
}

// One pass along the rail, in one direction: the middle of every bottle the sensor
// passes, in the order it passes them. Returns how many.
int scan(int direction, long middles[]) {
  underBottle = lastNear = isNear(freshReading());
  sensorJob = 0;
  int found = 0;
  long from = position;
  long end = direction == AWAY_FROM_HOME ? RAIL_STEPS : 0;
  while (position != end && found < MAX_BOTTLES) {
    bool wasUnder = underBottle;
    step(direction, watchSensor);
    if (!wasUnder && underBottle) from = edgeAt;
    if (wasUnder && !underBottle) middles[found++] = (from + edgeAt) / 2;
  }
  // A bottle that reaches the end of the rail ends there.
  if (underBottle && found < MAX_BOTTLES) middles[found++] = (from + position) / 2;
  return found;
}

// Out and back. False when the two passes do not count the same bottles.
bool findBottles() {
  long backward[MAX_BOTTLES];
  bottles = scan(AWAY_FROM_HOME, middleOut);
  int back = scan(!AWAY_FROM_HOME, backward);
  if (back != bottles) {
    Serial.printf("Stopped: %d bottles on the way out, %d on the way back\n", bottles, back);
    return false;
  }
  for (int i = 0; i < bottles; i++) {
    middleBack[i] = backward[bottles - 1 - i];
    Serial.printf("Bottle %d: middle at %ld out, %ld back\n", i, middleOut[i], middleBack[i]);
  }
  return true;
}

// Where to stop for a bottle: the middle measured while moving the way the carriage
// will now move. Already there: stay.
long middleFor(int bottle) {
  if (position == middleOut[bottle] || position == middleBack[bottle]) return position;
  return position < middleOut[bottle] ? middleOut[bottle] : middleBack[bottle];
}

void reach(int bottle) { moveTo(middleFor(bottle) + lround(STRIKE_SHIFT_MM * STEPS_PER_MM)); }

// To a bottle, with the sensor seeing it. If it does not, the count has drifted:
// home again and retry once. False if the sensor still does not see the bottle.
bool reachBottle(int bottle) {
  reach(bottle);
  if (isNear(freshReading())) return true;
  Serial.printf("Not under bottle %d: homing again\n", bottle);
  if (!home()) return false;
  reach(bottle);
  return isNear(freshReading());
}

void play() {
  unsigned long due = 0;
  for (int i = 0; i < SONG_LENGTH; i++) {
    if (SONG[i] == REST) {
      due += BEAT_MS;
      continue;
    }
    if (!reachBottle(SONG[i])) {
      Serial.printf("Stopped at note %d: the sensor does not see bottle %d\n", i + 1, SONG[i]);
      return;
    }
    while (i > 0 && (long)(millis() - due) < 0) delay(1);
    if (buttonDown()) {
      Serial.println("Stopped by the button");
      return;
    }
    long late = i == 0 ? 0 : (long)(millis() - due);  // the first note starts the clock
    Serial.printf("Note %d: bottle %d, %ld ms late\n", i + 1, SONG[i], late);
    due = millis() + BEAT_MS;
    strike();
  }
  Serial.println("Song finished");
  while (!atHome() && position > -50) step(!AWAY_FROM_HOME);
  Serial.printf("Count off by %ld steps after the song\n", position);
  position = 0;
}

// Homes and finds the bottles. The reason it could not, or nullptr.
const char* prepare() {
  bottles = 0;
  Serial.println("Homing...");
  if (!home()) return "The home sensor never saw the carriage";
  if (!findBottles()) return "The way out and the way back found different bottles";
  return nullptr;
}

// The song, if the bottles it needs were found.
const char* playSong() {
  int needed = 0;
  for (int i = 0; i < SONG_LENGTH; i++) needed = max(needed, SONG[i] + 1);
  if (bottles < needed) return "The song needs more bottles than were found";
  while (buttonDown()) delay(10);  // the press that started it
  play();
  return "Song done";
}

// ---- The web page -----------------------------------------------------------
const char PAGE_START[] = R"HTML(<!doctype html><meta name=viewport content="width=device-width,initial-scale=1">
<title>Bottles</title>
<style>
body{font-family:sans-serif;margin:0;padding:16px;text-align:center;background:#10202b;color:#e8f1f5}
#bottles{display:flex;justify-content:center;align-items:flex-end;gap:6px;margin:20px 0}
.bottle{flex:1;max-width:90px;padding:0;border:0;background:none;color:inherit;font-size:1.3rem;cursor:pointer}
.bottle svg{width:100%;display:block}
.glass{fill:#1d3646;stroke:#9cc3d5;stroke-width:1.5}
.water{fill:#3fa7d6}
.struck .water{fill:#ffd166}
.plain{font-size:1.1rem;padding:12px 16px;margin:6px;border-radius:10px;border:1px solid #9cc3d5;background:#1d3646;color:inherit}
</style>
<h2>Bottles</h2>
<div id=bottles></div>
<div><button class=plain onclick="go('/scan')">Find bottles</button>
<button class=plain onclick="go('/song')">Play song</button></div>
<p id=says>Click a bottle, or press its letter or number key.</p>
<script>
const count = )HTML";

const char PAGE_END[] = R"HTML(;
const NAMES = ['C', 'D', 'E', 'F', 'G', 'A', 'B', 'C'];  // bottle nearest home first
const SHAPE = 'M15 2h10v22c0 8 11 10 11 20v50a4 4 0 0 1-4 4H8a4 4 0 0 1-4-4V44c0-10 11-12 11-20z';
for (let i = 0; i < count; i++) {
  const top = 30 + i * 8;  // a higher note has less water
  bottles.insertAdjacentHTML('beforeend', `<button class=bottle onclick="hit(${i})">
    <svg viewBox="0 0 40 100"><clipPath id=c${i}><path d="${SHAPE}"/></clipPath>
    <path class=glass d="${SHAPE}"/>
    <rect class=water clip-path="url(#c${i})" x=0 y=${top} width=40 height=100 /></svg>
    ${NAMES[i]}</button>`);
}
let busy = false;
async function go(path) {
  if (busy) return;
  busy = true;
  says.textContent = 'Working...';
  const reply = await fetch(path);
  says.textContent = await reply.text();
  busy = false;
  if (path == '/scan') location.reload();
}
async function hit(i) {
  if (i < 0 || i >= count) return;
  const bottle = bottles.children[i];
  bottle.classList.add('struck');
  await go('/hit?bottle=' + i);
  bottle.classList.remove('struck');
}
onkeydown = e => {
  if (e.key >= '1' && e.key <= '8') hit(e.key - 1);
  else hit(NAMES.indexOf(e.key.toUpperCase()));
};
</script>)HTML";

void sendPage() { server.send(200, "text/html", PAGE_START + String(bottles) + PAGE_END); }

void say(const char* text) { server.send(200, "text/plain", text); }

// The bottles are found the first time they are needed.
const char* prepareOnce() { return bottles > 0 ? nullptr : prepare(); }

void webScan() {
  const char* problem = prepare();
  say(problem ? problem : "Bottles found");
}

void webHit() {
  int bottle = server.arg("bottle").toInt();
  const char* problem = prepareOnce();
  if (problem) return say(problem);
  if (bottle < 0 || bottle >= bottles) return say("No such bottle");
  if (!reachBottle(bottle)) return say("The sensor does not see that bottle");
  strike();
  say("Struck");
}

void webSong() {
  const char* problem = prepareOnce();
  say(problem ? problem : playSong());
}

// Joins the Wi-Fi named in WIFI_NAME. False when there is none or it does not join.
bool joinWifi() {
  if (WIFI_NAME[0] == 0) return false;
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_NAME, WIFI_PASSWORD);
  for (int i = 0; i < 30 && WiFi.status() != WL_CONNECTED; i++) delay(500);
  if (WiFi.status() == WL_CONNECTED) return true;
  Serial.printf("Could not join \"%s\"\n", WIFI_NAME);
  WiFi.disconnect(true);
  delay(500);
  return false;
}

// Joins the Wi-Fi, or failing that makes its own, and starts serving the page.
void startWifi() {
  if (joinWifi()) {
    Serial.printf("Open http://%s\n", WiFi.localIP().toString().c_str());
  } else {
    WiFi.mode(WIFI_AP);
    bool started = WiFi.softAP(OWN_WIFI_NAME, OWN_WIFI_PASSWORD);
    Serial.printf("Own Wi-Fi \"%s\" %s. Join it (password %s), then open http://%s\n", OWN_WIFI_NAME,
                  started ? "started" : "DID NOT START", OWN_WIFI_PASSWORD,
                  WiFi.softAPIP().toString().c_str());
  }
  server.on("/", sendPage);
  server.on("/scan", webScan);
  server.on("/hit", webHit);
  server.on("/song", webSong);
  server.begin();
}

// The stick, while no song plays: X moves the carriage, Y strikes once per push.
// Only the axis pushed further counts: pushing one way also shifts the other's reading.
void stick() {
  static bool readyToStrike = true;
  int dx = analogRead(PIN_STICK_X) - STICK_REST;
  int dy = analogRead(PIN_STICK_Y) - STICK_REST;
  bool sideways = abs(dx) >= abs(dy);
  bool towardHome = dx < 0;
  if (sideways && abs(dx) > STICK_PUSHED && !(towardHome && atHome())) {
    step(towardHome ? !AWAY_FROM_HOME : AWAY_FROM_HOME);
  }
  if (readyToStrike && !sideways && abs(dy) > STICK_PUSHED) {
    readyToStrike = false;
    strike();
  }
  if (abs(dy) < STICK_BACK) readyToStrike = true;
}

const char READY[] = "Ready: stick moves and strikes, button plays the song";

void setup() {
  Serial.begin(115200);
  pinMode(PIN_RELAY, OUTPUT);
  pinMode(PIN_STEP, OUTPUT);
  pinMode(PIN_DIR, OUTPUT);
  pinMode(PIN_HOME, INPUT_PULLUP);
  pinMode(PIN_BUTTON, INPUT_PULLUP);

  Serial.println("bottle_web_6");
  Wire.begin(PIN_SDA, PIN_SCL);
  while (!startSensor()) {
    Serial.printf("Distance sensor not answering on SDA %d, SCL %d\n", PIN_SDA, PIN_SCL);
    delay(2000);
  }
  startWifi();
  Serial.println(READY);
}

void loop() {
  server.handleClient();
  if (!buttonDown()) {
    stick();
    return;
  }
  const char* problem = prepare();
  Serial.println(problem ? problem : playSong());
  while (buttonDown()) delay(10);
  Serial.println(READY);
}
