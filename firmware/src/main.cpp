// ESP32 entry point: real hardware behind duet::Hal, the WebSocket and serial links, the
// web app and device API (docs/device-api.md), and the main loop. All decisions live in
// the tested core (lib/duet_core); this file only connects it to the hardware.
#include <Adafruit_NeoPixel.h>
#include <Arduino.h>
#include <DNSServer.h>
#include <ESPmDNS.h>
#include <FastAccelStepper.h>
#include <WebServer.h>
#include <uri/UriBraces.h>
#include <WebSocketsServer.h>
#include <WiFi.h>
#include <esp_timer.h>

#include "board.h"  // from boards/<name>/, chosen by the PlatformIO environment
#include "identity.h"
#include "rig.h"
#include "duet_panel.hpp"
#include "duet_player.hpp"
#include "duet_instruments.hpp"
#include "flash_setlist.h"
#include "duet_network_watch.hpp"
#include "nvs_settings.h"
#include "serial_link.h"
#include "web_assets.h"  // generated from firmware/web/ (tools/embed_web.py)
#ifdef DUET_ORCHESTRATOR_LITE
#include "rig_orchestrator.h"  // the optional Orchestrator Lite
#endif
#ifdef DUET_WOKWI
#include "wokwi.h"  // simulator build: Wokwi's open Wi-Fi and a virtual home sensor
#endif

namespace {

int64_t now_us() { return esp_timer_get_time(); }  // 64-bit microseconds since boot

static_assert(NO_PIN == PIN_UNDEFINED, "a board without a pin leaves it to FastAccelStepper");
static_assert(duet::divides_the_count(DRIVER_MICROSTEPS), "the count is in 1/16 steps");

class Esp32Hal : public duet::Hal {
 public:
  void begin() {
    engine_.init();
    stepper_ = engine_.stepperConnectToPin(PIN_STEP);
    stepper_->setDirectionPin(PIN_DIR);
    stepper_->setEnablePin(PIN_ENABLE);
    stepper_->setAutoEnable(true);
    pinMode(PIN_SOLENOID, OUTPUT);
    digitalWrite(PIN_SOLENOID, LOW);
    pinMode(PIN_HOME, HOME_INTERNAL_PULLUP ? INPUT_PULLUP : INPUT);
    Serial2.begin(31250, SERIAL_8N1, -1, PIN_MIDI_TX);  // MIDI out: transmit only
    strip_.begin();
    strip_.setBrightness(LED_BRIGHTNESS);
    strip_.clear();
    strip_.show();
  }

  void move_to(int32_t steps, float speed, float accel) override {
    stepper_->setSpeedInHz(static_cast<uint32_t>(driver_.rate(speed)));
    stepper_->setAcceleration(static_cast<int32_t>(driver_.rate(accel)));
    stepper_->moveTo(driver_.aim(steps));
  }
  void stop() override { stepper_->forceStop(); }
  bool is_moving() const override { return stepper_->isRunning(); }
  int32_t position() const override { return driver_.count(stepper_->getCurrentPosition()); }
  void set_position(int32_t steps) override {
    int32_t step = driver_.aim(steps);
#ifdef DUET_WOKWI
    home_offset_ += stepper_->getCurrentPosition() - step;  // the carriage does not move
#endif
    stepper_->setCurrentPosition(step);
  }
  bool home_sensor() const override {
    bool level = digitalRead(PIN_HOME) == HIGH;
    bool sensed = HOME_ACTIVE_LOW ? !level : level;
#ifdef DUET_WOKWI
    // Nothing in the simulator trips the sensor, so the carriage's true distance from
    // the home end is tracked here, in driver steps. The home button in the diagram still
    // works too.
    sensed = sensed || stepper_->getCurrentPosition() + home_offset_ <= 0;
#endif
    return sensed;
  }
  void solenoid(bool on) override { digitalWrite(PIN_SOLENOID, on ? HIGH : LOW); }
  void led_fill(int first, int count, uint8_t r, uint8_t g, uint8_t b) override {
    strip_.fill(Adafruit_NeoPixel::Color(r, g, b), first, count);
  }
  void led_show() override { strip_.show(); }
  void led_clear() override {
    strip_.clear();
    strip_.show();
  }
  void midi(uint8_t status, uint8_t data1, uint8_t data2) override {
    const uint8_t bytes[] = {status, data1, data2};
    Serial2.write(bytes, sizeof bytes);
  }

 private:
  FastAccelStepperEngine engine_;
  FastAccelStepper* stepper_ = nullptr;
  duet::DriverSteps driver_{DRIVER_MICROSTEPS};  // the count, in the driver's own steps
#ifdef DUET_WOKWI
  // Power-on: the carriage is this far from home.
  int32_t home_offset_ = duet::DriverSteps(DRIVER_MICROSTEPS).aim(SIM_START_STEPS);
#endif
  Adafruit_NeoPixel strip_{LED_COUNT, PIN_LEDS, NEO_GRB + NEO_KHZ800};
};

WebSocketsServer server(WS_PORT);
int8_t client = -1;  // one Hub at a time

class Link : public duet::Sink {
 public:
  void send(const char* json) override {
    if (client >= 0) server.sendTXT(static_cast<uint8_t>(client), json);
    Serial.println(json);  // serial mirror for bench work and as a fallback link
  }
};


Esp32Hal hal;
Link link;
duet::Instruments instruments(hal, link, BOARD_CHANNELS);
FlashSetlist setlist;
duet::Player player(instruments, setlist, link, IDENTITY);  // plans in flash, played alone
NvsSettingsStore settings;
duet::Panel panel(player, settings);
#ifdef DUET_ORCHESTRATOR_LITE
duet::OrchestratorLite orchestrator = rig_orchestrator(player);
#endif
WebServer web(HTTP_PORT);
DNSServer dns;  // on the setup network, every name leads to the setup page
bool setup_network = false;
bool has_saved_wifi = false;
duet::NetworkWatch network_watch;
uint32_t restart_at_ms = 0;  // 0: none due
constexpr uint32_t RESTART_AFTER_MS = 500;
const char* kPinHeader = "X-Duet-PIN";  // the rig's PIN, when one is set (docs/device-api.md)

// Who sent the request being served: its PIN, the page it came from, the rig's name in it.
duet::Caller caller() {
  return {web.header(kPinHeader).c_str(), web.header("Origin").c_str(),
          web.hostHeader().c_str()};
}

// Every request: the device API under /api/, else a file of the web app. Requests are
// small and quick (the page asks once a second), so the main loop is not held up.
void serve_web() {
  const String& path = web.uri();
  if (path.startsWith("/api/")) {
    const char* method = web.method() == HTTP_GET      ? "GET"
                         : web.method() == HTTP_POST   ? "POST"
                         : web.method() == HTTP_DELETE ? "DELETE"
                                                       : "";
    duet::Response r =
        panel.handle(method, path.c_str(), web.arg("plain").c_str(), caller(), now_us());
    web.sendHeader("Cache-Control", "no-store");
    web.send(r.status, "application/json", r.body.c_str());
    if (r.restart) {  // new Wi-Fi settings: the rig goes quiet, then restarts to join
      player.stop();
      restart_at_ms = millis() + RESTART_AFTER_MS;  // after the answer reaches the phone
    }
    return;
  }
  const duet::WebAsset* asset = duet::find_asset(duet::kWebAssets, path.c_str());
  if (asset == nullptr && setup_network) {  // a phone checking for a login page: show ours
    web.sendHeader("Location", "http://" + WiFi.softAPIP().toString() + "/");
    web.send(302, "text/plain", "");
    return;
  }
  if (asset == nullptr) {
    web.send(404, "text/plain", "not found");
    return;
  }
  web.sendHeader("Content-Encoding", "gzip");
  web.send_P(200, asset->type, reinterpret_cast<const char*>(asset->gzip), asset->size);
}

// PUT /api/setlist/<k> (and /api/setlist/<k>/midi, with Orchestrator Lite): the song file streams
// into flash as it arrives, a piece at a time, so a long song never has to fit in RAM.
duet::Response upload_answer{0, ""};

void receive_plan() {
  HTTPRaw& raw = web.raw();
  if (raw.status == RAW_START) {
    upload_answer =
        panel.begin_upload(web.uri().c_str(), web.arg("title").c_str(), caller(), now_us());
  } else if (raw.status == RAW_WRITE && upload_answer.status == 200) {
    panel.upload_data(reinterpret_cast<const char*>(raw.buf), raw.currentSize);
  } else if (raw.status == RAW_ABORTED) {
    panel.abort_upload();
    upload_answer = {0, ""};
  }
}

void plan_received() {
  duet::Response r = upload_answer.status == 200 ? panel.end_upload() : upload_answer;
  web.sendHeader("Cache-Control", "no-store");
  web.send(r.status, "application/json", r.body.c_str());
}

// The play button: a press (stable low for PLAY_DEBOUNCE_MS) plays the next stored song,
// or stops the one playing.
void read_play_button() {
  static bool pressed = false;
  static uint32_t changed_ms = 0;
  bool low = digitalRead(PIN_PLAY) == LOW;
  uint32_t now = millis();
  if (low == pressed) {
    changed_ms = now;
  } else if (now - changed_ms >= PLAY_DEBOUNCE_MS) {
    pressed = low;
    if (pressed) player.button(now_us());
  }
}

void on_ws_event(uint8_t num, WStype_t type, uint8_t* payload, size_t length) {
  switch (type) {
    case WStype_CONNECTED: {
      client = static_cast<int8_t>(num);
      player.greet();
      break;
    }
    case WStype_DISCONNECTED:
      if (client == static_cast<int8_t>(num)) client = -1;
      break;
    case WStype_TEXT: {
      if (length > duet::kMaxMessage) {  // never act on a cut-off message
        player.on_oversize(now_us());
        break;
      }
      char buf[duet::kMaxMessage + 1];
      memcpy(buf, payload, length);
      buf[length] = '\0';
      player.on_message(buf, now_us());
      break;
    }
    default:
      break;
  }
}

void open_setup_network();
void announce_link();

// Join the saved network, or (none saved, or it cannot be joined) open the setup network
// "Duet-setup" for a phone to connect to. With a saved network the board keeps trying it
// meanwhile, and closes the setup network once it has joined (loop()).
void start_network() {
  WiFi.setSleep(false);  // power saving adds tens of ms of latency
#ifdef DUET_WOKWI
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD, WIFI_CHANNEL);
  while (WiFi.status() != WL_CONNECTED) delay(100);
#else
  duet::Settings saved = settings.load();
  has_saved_wifi = saved.has_wifi();
  if (has_saved_wifi) {
    WiFi.mode(WIFI_STA);
    WiFi.begin(saved.wifi_ssid.c_str(), saved.wifi_password.c_str());
    for (uint32_t start = millis(); millis() - start < JOIN_TIMEOUT_MS;) {
      if (WiFi.status() == WL_CONNECTED) return;
      delay(100);
    }
  }
  open_setup_network();
  if (has_saved_wifi) WiFi.begin(saved.wifi_ssid.c_str(), saved.wifi_password.c_str());
#endif
}

// The setup network "Duet-setup", beside the saved network if there is one (the board
// keeps trying that meanwhile). Nothing happens if it is open already.
void open_setup_network() {
  if (setup_network) return;
  WiFi.mode(has_saved_wifi ? WIFI_AP_STA : WIFI_AP);
  WiFi.softAP(SETUP_SSID);
  dns.start(53, "*", WiFi.softAPIP());
  setup_network = true;
  panel.set_network(duet::Network::Setup);
  Serial.printf("duet: no Wi-Fi; join \"%s\" and open http://%s\n", SETUP_SSID,
                WiFi.softAPIP().toString().c_str());
}

// The saved network dropped or came back: rejoin, open the setup network, or announce
// the rig's (perhaps new) address (duet_network_watch.hpp).
void watch_network() {
  if (!has_saved_wifi) return;  // nothing to rejoin: the setup network is all there is
  switch (network_watch.poll(millis(), WiFi.status() == WL_CONNECTED)) {
    case duet::NetworkWatch::Action::Rejoin:
      WiFi.reconnect();
      break;
    case duet::NetworkWatch::Action::OpenSetup:
      open_setup_network();
      break;
    case duet::NetworkWatch::Action::Rejoined:
      announce_link();
      Serial.println("duet: back on the Wi-Fi");
      break;
    case duet::NetworkWatch::Action::None:
      break;
  }
}

// How a Hub reaches this rig, for the page to tell a server (/api/info "link").
void announce_link() {
  IPAddress ip = setup_network && WiFi.status() != WL_CONNECTED ? WiFi.softAPIP() : WiFi.localIP();
  panel.set_link(std::string("ws://") + ip.toString().c_str() + ":" + std::to_string(WS_PORT));
}

void leave_setup_network_once_joined() {
  if (!setup_network || WiFi.status() != WL_CONNECTED) return;
  dns.stop();
  WiFi.softAPdisconnect(true);
  WiFi.mode(WIFI_STA);
  setup_network = false;
  panel.set_network(duet::Network::Station);
  announce_link();
  Serial.printf("duet: joined; the app on http://%s.local\n", DEVICE_ID);
}

}  // namespace

// A forgotten PIN: hold the play button while the rig powers on, and the PIN is gone.
// Only someone at the rig can do that.
void forget_pin_if_play_is_held() {
  delay(50);  // the pull-up settles
  if (digitalRead(PIN_PLAY) != LOW) return;
  duet::Settings s = settings.load();
  if (s.pin.empty()) return;
  s.pin.clear();
  Serial.println(settings.save(s) ? "duet: the PIN was removed (play held at power-on)"
                                  : "duet: the PIN could not be removed");
}

void setup() {
  Serial.begin(115200);
  hal.begin();
  if (FEATURES & duet::kEstopButton)
    pinMode(PIN_ESTOP, ESTOP_NEEDS_EXTERNAL_PULLUP ? INPUT : INPUT_PULLUP);
  pinMode(PIN_PLAY, INPUT_PULLUP);
  forget_pin_if_play_is_held();
  if (!setlist.begin_fs()) Serial.println("duet: flash storage failed; plans cannot be stored");
  start_network();
  announce_link();
  MDNS.begin(DEVICE_ID);
  MDNS.addService("duet", "tcp", WS_PORT);  // the Hub finds the rig as _duet._tcp
  MDNS.addService("http", "tcp", HTTP_PORT);
  // A web page's WebSocket always carries an Origin; the Hub's never does. Refusing it
  // keeps any page a browser on the network opens from driving the rig over the link.
  server.onValidateHttpHeader(
      [](String name, String) { return !name.equalsIgnoreCase("Origin"); }, nullptr, 0);
  server.begin();
  server.onEvent(on_ws_event);
  web.on(UriBraces("/api/setlist/{}"), HTTP_PUT, plan_received, receive_plan);
  web.on(UriBraces("/api/setlist/{}/midi"), HTTP_PUT, plan_received, receive_plan);
#ifdef DUET_ORCHESTRATOR_LITE
  panel.install_orchestrator(orchestrator);
#endif
  web.onNotFound(serve_web);
  const char* headers[] = {kPinHeader, "Origin"};
  web.collectHeaders(headers, 2);
  web.begin();
  if (!setup_network)
    Serial.printf("duet: %s on ws://%s:%u, the app on http://%s.local\n", DEVICE_ID,
                  WiFi.localIP().toString().c_str(), WS_PORT, DEVICE_ID);
}

void loop() {
  if (restart_at_ms && static_cast<int32_t>(millis() - restart_at_ms) >= 0) ESP.restart();
  server.loop();
  web.handleClient();
  if (setup_network) dns.processNextRequest();
  leave_setup_network_once_joined();
  watch_network();
  read_serial(player, now_us());
  read_play_button();
  // Only where a button is wired: an unwired input-only pin floats.
  if ((FEATURES & duet::kEstopButton) && digitalRead(PIN_ESTOP) == LOW &&
      !instruments.estopped()) {
    player.estop(now_us());  // also ends a song
  }
  player.poll(now_us());
}
