// ESP32 entry point: real hardware behind duet::Hal, the WebSocket and serial links, the
// web app and device API (docs/device-api.md), and the main loop. All decisions live in
// the tested core (lib/duet_core); this file only connects it to the hardware.
#include <Adafruit_NeoPixel.h>
#include <Arduino.h>
#include <DNSServer.h>
#include <ESPmDNS.h>
#include <WebServer.h>
#include <Uri.h>
#include <WebSocketsClient.h>
#include <WebSocketsServer.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <esp_timer.h>

#include "board.h"  // from boards/<name>/, chosen by the PlatformIO environment
#ifdef DUET_NO_CARRIAGE
#include "no_carriage.h"  // the piano's controller: the LED strip and the microphone
#else
#include "esp32_carriage.h"
#endif
#ifdef DUET_MICROPHONE
#include "esp32_microphone.h"
#include "rig_instrument.h"
#endif
#include "dial_roots.h"
#include "identity.h"
#include "rig.h"
#include "duet_panel.hpp"
#include "duet_player.hpp"
#include "duet_instruments.hpp"
#include "flash_setlist.h"
#include "duet_network_watch.hpp"
#include "duet_wifi_join.hpp"
#include "nvs_settings.h"
#include "play_button.h"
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

#ifdef DUET_NO_CARRIAGE
using CarriagePart = NoCarriage<duet::Hal>;
#elif defined(DUET_WOKWI)
using CarriagePart = WokwiCarriage<duet::Hal>;
#else
using CarriagePart = Esp32Carriage<duet::Hal>;
#endif
#ifdef DUET_MICROPHONE
using HearingPart = Esp32Microphone<CarriagePart>;
#else
using HearingPart = CarriagePart;
#endif

class Esp32Hal : public HearingPart {
 public:
  void begin(const duet::PianoSetup& piano) {
    begin_carriage();
    Serial2.begin(31250, SERIAL_8N1, -1, PIN_MIDI_TX);  // MIDI out: transmit only
    strip_.updateLength(piano.leds);
    strip_.begin();
    strip_.setBrightness(piano.brightness);
    strip_.clear();
    strip_.show();
  }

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
  Adafruit_NeoPixel strip_{static_cast<uint16_t>(PIANO.leds), PIN_LEDS, NEO_GRB + NEO_KHZ800};
};

WebSocketsServer server(WS_PORT);
int8_t client = -1;  // a Hub on the home network, which has the rig while it is connected
// The server this rig dials (Settings::dial), the Hub while no Hub on the network is.
WebSocketsClient dialer;
bool dialed = false;  // its link is open
bool dial_failed = false;  // a try failed, and none has linked since
duet::DialTarget dial_to;  // the server dialed, to say why a try failed
constexpr unsigned long REDIAL_MS = 5000;
// A link that goes quiet (a router dropped it) is closed after two pings unanswered.
constexpr uint32_t DIAL_PING_MS = 15000, DIAL_PONG_MS = 5000;

// One Hub at a time: the one on the home network, else the server the rig dialed.
bool send_to_hub(const char* json) {
  if (client >= 0) return server.sendTXT(static_cast<uint8_t>(client), json);
  if (dialed) return dialer.sendTXT(json);
  return false;
}

class Link : public duet::Sink {
 public:
  void send(const char* json) override {
    send_to_hub(json);
    Serial.println(json);  // serial mirror for bench work and as a fallback link
  }
  // The microphone's sound, when the Hub hears it itself: about 60 KB a second, which
  // the serial port cannot carry, so on a WebSocket alone.
  void send_sound(const char* json) override { send_to_hub(json); }
  bool carries_sound() const override { return client >= 0 || dialed; }
};


Esp32Hal hal;
Link link;
duet::Instruments instruments(hal, link, BOARD_CHANNELS, rig_config());
FlashSetlist setlist;
duet::Player player(instruments, setlist, link, IDENTITY);  // plans in flash, played alone
NvsSettingsStore settings{PIANO};
PlayButton play_button;
duet::Panel panel(player, settings);
#ifdef DUET_ORCHESTRATOR_LITE
duet::KeyboardInstrument piano_keys = duet::piano_keyboard(PIANO);  // as saved: setup()
duet::OrchestratorLite orchestrator = rig_orchestrator(player, piano_keys);
#endif
WebServer web(HTTP_PORT);
DNSServer dns;  // on the setup network, every name leads to the setup page
bool setup_network = false;
bool has_saved_wifi = false;
duet::NetworkWatch network_watch;
int last_join_failure = 0;  // the reason last said (report_join_failure), 0 once joined
uint32_t restart_at_ms = 0;  // 0: none due
constexpr uint32_t RESTART_AFTER_MS = 500;
const char* kPinHeader = "X-Duet-PIN";  // the rig's PIN, when one is set (docs/device-api.md)

// Who sent the request being served: its PIN, the page it came from, the rig's name in it.
duet::Caller caller() {
  return {web.header(kPinHeader).c_str(), web.header("Origin").c_str(),
          web.hostHeader().c_str()};
}

const char* method_name(HTTPMethod method) {
  return method == HTTP_GET      ? "GET"
         : method == HTTP_POST   ? "POST"
         : method == HTTP_PUT    ? "PUT"
         : method == HTTP_DELETE ? "DELETE"
                                 : "";
}

// Every request but a plan upload (PlanUploads): the device API, else a file of the web
// app, as the core routes them. Requests are small and quick (the page asks once a
// second), so the main loop is not held up.
void serve_web() {
  const String& path = web.uri();
  const char* method = method_name(web.method());
  if (duet::route(method, path.c_str()) == duet::Route::Api) {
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

// The paths whose PUT streams (duet::Route::Upload), for the web server.
class PlanUploads : public Uri {
 public:
  PlanUploads() : Uri("/api/setlist/") {}
  Uri* clone() const override { return new PlanUploads(); }
  bool canHandle(const String& uri, std::vector<String>&) override {
    return duet::route("PUT", uri.c_str()) == duet::Route::Upload;
  }
};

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

// A message from the Hub, as it came over a WebSocket.
void received(const uint8_t* payload, size_t length) {
  if (length > duet::kMaxMessage) {  // never act on a cut-off message
    player.on_oversize(now_us());
    return;
  }
  char buf[duet::kMaxMessage + 1];
  memcpy(buf, payload, length);
  buf[length] = '\0';
  player.on_message(buf, now_us());
}

void on_ws_event(uint8_t num, WStype_t type, uint8_t* payload, size_t length) {
  switch (type) {
    case WStype_CONNECTED:
      client = static_cast<int8_t>(num);
      player.greet();
      break;
    case WStype_DISCONNECTED:
      if (client == static_cast<int8_t>(num)) client = -1;
      break;
    case WStype_TEXT:
      received(payload, length);
      break;
    default:
      break;
  }
}

// Why a dial failed, as far as the board can tell. The library says nothing when the
// server's name cannot be looked up, nor why a TLS connection failed; so the board looks
// the name up itself, and tries a TLS connection of its own for its error.
void report_dial_failure() {
  const char* host = dial_to.host.c_str();
  IPAddress ip;
  if (!WiFi.hostByName(host, ip)) {
    Serial.printf("duet: could not look up %s (the network's DNS server: %s)\n", host,
                  WiFi.dnsIP().toString().c_str());
  } else if (dial_to.tls) {
    WiFiClientSecure probe;
    probe.setCACert(kDialRoots);
    char why[100] = "";
    if (probe.connect(host, dial_to.port)) {
      probe.stop();
      Serial.printf("duet: %s answers over TLS but did not take the link: check the key on "
                    "the rig and on the server\n", host);
    } else {
      int code = probe.lastError(why, sizeof why);
      Serial.printf("duet: no TLS connection to %s (%s): %d %s (free memory %u KB, largest "
                    "block %u KB)\n", host, ip.toString().c_str(), code, why,
                    ESP.getFreeHeap() / 1024, ESP.getMaxAllocHeap() / 1024);
    }
  } else {
    Serial.printf("duet: %s (%s) did not take the link: check the address and the key\n",
                  host, ip.toString().c_str());
  }
  Serial.printf("duet: trying again every %u s\n", REDIAL_MS / 1000);
}

// The link to the server the rig dialed. The server greets first, as over a serial port;
// while a Hub on the home network has the rig, what the server says is not heard.
void on_dial_event(WStype_t type, uint8_t* payload, size_t length) {
  switch (type) {
    case WStype_CONNECTED:
      dialed = true;
      dial_failed = false;
      panel.set_dial(duet::Dial::Connected);
      Serial.println("duet: linked to the server it dialed");
      break;
    case WStype_DISCONNECTED:
      if (dialed) Serial.println("duet: the server it dialed hung up; dialing again");
      // Said once until a link is made: the library tries again every REDIAL_MS.
      else if (!dial_failed)
        report_dial_failure();
      dial_failed = !dialed;
      dialed = false;
      panel.set_dial(duet::Dial::Dialing);
      break;
    case WStype_TEXT:
      if (client < 0) received(payload, length);
      break;
    default:
      break;
  }
}

// Dial the saved server (Settings::dial), if one is set; the library dials again every
// REDIAL_MS until it answers, and whenever the link drops.
void start_dialing(const duet::Settings& saved) {
  if (saved.dial.empty()) return;
  duet::DialTarget target = duet::dial_target(saved.dial);
  dial_to = target;
  std::string headers =
      std::string("X-Duet-Rig: ") + DEVICE_ID + "\r\nAuthorization: Bearer " + saved.dial_key;
  if (target.tls)
    dialer.beginSslWithCA(target.host.c_str(), target.port, target.path.c_str(), kDialRoots);
  else
    dialer.begin(target.host.c_str(), target.port, target.path.c_str());
  dialer.setExtraHeaders(headers.c_str());
  dialer.onEvent(on_dial_event);
  dialer.setReconnectInterval(REDIAL_MS);
  dialer.enableHeartbeat(DIAL_PING_MS, DIAL_PONG_MS, 2);
  panel.set_dial(duet::Dial::Dialing);
  Serial.printf("duet: dialing %s (free memory %u KB, largest block %u KB)\n",
                saved.dial.c_str(), ESP.getFreeHeap() / 1024, ESP.getMaxAllocHeap() / 1024);
}

void open_setup_network();
void announce_link();
void report_join_failure(WiFiEvent_t, WiFiEventInfo_t info);

// Join the saved network, or (none saved, or it cannot be joined) open the setup network
// (SETUP_SSID) for a phone to connect to. With a saved network the board keeps trying it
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
  WiFi.setAutoReconnect(false);  // the network watch decides when to try again
  WiFi.onEvent(report_join_failure, ARDUINO_EVENT_WIFI_STA_DISCONNECTED);
  if (has_saved_wifi) {
    WiFi.mode(WIFI_STA);
    WiFi.begin(saved.wifi_ssid.c_str(), saved.wifi_password.c_str());
    for (uint32_t start = millis(); millis() - start < JOIN_TIMEOUT_MS;) {
      if (WiFi.status() == WL_CONNECTED) return;
      delay(100);
    }
    WiFi.disconnect();  // stop trying, so the setup network keeps its channel
  }
  open_setup_network();  // the network watch tries the saved network again meanwhile
#endif
}

// Say why the saved network could not be joined, once for each new reason.
void report_join_failure(WiFiEvent_t, WiFiEventInfo_t info) {
  int reason = info.wifi_sta_disconnected.reason;
  std::string why = duet::join_failure(reason);
  if (why.empty() || reason == last_join_failure) return;
  last_join_failure = reason;
  Serial.printf("duet: could not join the Wi-Fi: %s\n", why.c_str());
}

// The setup network (SETUP_SSID), beside the saved network if there is one (the board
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
  bool phone_on_setup = setup_network && WiFi.softAPgetStationNum() > 0;
  switch (network_watch.poll(millis(), WiFi.status() == WL_CONNECTED, phone_on_setup)) {
    case duet::NetworkWatch::Action::Rejoin:
      WiFi.reconnect();
      break;
    case duet::NetworkWatch::Action::OpenSetup:
      open_setup_network();
      break;
    case duet::NetworkWatch::Action::Rejoined:
      announce_link();
      last_join_failure = 0;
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
  last_join_failure = 0;
  panel.set_network(duet::Network::Station);
  announce_link();
  Serial.printf("duet: joined; the app on http://%s.local\n", DEVICE_ID);
}

}  // namespace

// A forgotten PIN: hold the play button while the rig powers on, and the PIN is gone.
// Only someone at the rig can do that.
void forget_pin_if_play_is_held() {
  delay(50);  // the pull-up settles
  if (!play_button.held()) return;
  duet::Settings s = settings.load();
  if (s.pin.empty()) return;
  s.pin.clear();
  Serial.println(settings.save(s) ? "duet: the PIN was removed (play held at power-on)"
                                  : "duet: the PIN could not be removed");
}

// Free memory, said at startup and whenever its lowest falls by another 4 KB: a board
// short of memory stops answering on the network without a word.
void report_memory() {
  static uint32_t reported = UINT32_MAX;
  uint32_t lowest = ESP.getMinFreeHeap();
  if (reported != UINT32_MAX && lowest + 4096 > reported) return;
  reported = lowest;
  Serial.printf("duet: free memory %u KB (lowest %u KB, largest block %u KB)\n",
                ESP.getFreeHeap() / 1024, lowest / 1024, ESP.getMaxAllocHeap() / 1024);
}

// The board's own hardware, set up as saved (its piano, where its bottles stand): the ears, the carriage and the strip, the
// buttons, and the setlist in flash.
void start_hardware(const duet::Settings& saved) {
  const duet::PianoSetup& piano = saved.piano;
  rig_carriage.place(saved.bottles);
#ifdef DUET_MICROPHONE
  // The ears take their work space only while the board listens (duet::Hearing::start).
  instruments.install_ears(*new duet::Hearing(RIG_INSTRUMENT));
#endif
  instruments.set_piano(piano);
#ifdef DUET_ORCHESTRATOR_LITE
  piano_keys = duet::piano_keyboard(piano);
#endif
  hal.begin(piano);
  if (FEATURES & duet::kEstopButton) pinMode(PIN_ESTOP, INPUT_PULLUP);
  play_button.begin();
  forget_pin_if_play_is_held();
  if (!setlist.begin_fs()) Serial.println("duet: flash storage failed; plans cannot be stored");
}

// How a Hub reaches the rig: the network, the server it dials, its name on the network
// and the WebSocket server.
void start_hub_link() {
  start_network();
  announce_link();
  start_dialing(settings.load());
  MDNS.begin(DEVICE_ID);
  MDNS.addService("duet", "tcp", WS_PORT);  // the Hub finds the rig as _duet._tcp
  MDNS.addService("http", "tcp", HTTP_PORT);
  // A web page's WebSocket always carries an Origin; the Hub's never does. Refusing it
  // keeps any page a browser on the network opens from driving the rig over the link.
  server.onValidateHttpHeader(
      [](String name, String) { return !name.equalsIgnoreCase("Origin"); }, nullptr, 0);
  server.begin();
  server.onEvent(on_ws_event);
}

// The rig's page and its device API.
void start_web() {
  web.on(PlanUploads(), HTTP_PUT, plan_received, receive_plan);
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

void setup() {
  Serial.begin(115200);
#ifdef DEBUG_ESP_PORT
  Serial.setDebugOutput(true);  // the dial-debug build: the libraries' [E] lines too
#endif
  start_hardware(settings.load());
  start_hub_link();
  start_web();
  report_memory();
}

void loop() {
  report_memory();
  if (restart_at_ms && static_cast<int32_t>(millis() - restart_at_ms) >= 0) ESP.restart();
  server.loop();
  dialer.loop();
  web.handleClient();
  if (setup_network) dns.processNextRequest();
  leave_setup_network_once_joined();
  watch_network();
  read_serial(player, now_us());
  // A press plays the next stored song, or stops the one playing.
  if (play_button.pressed()) player.button(now_us());
  // Only where a button is wired.
  if ((FEATURES & duet::kEstopButton) && digitalRead(PIN_ESTOP) == LOW &&
      !instruments.estopped()) {
    player.estop(now_us());  // also ends a song
  }
  player.poll(now_us());
}
