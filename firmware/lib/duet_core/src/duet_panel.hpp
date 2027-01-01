// The rig panel (docs/design/components.md): the device API, what the web app (and
// anything else on the network) asks the rig over HTTP. The transport is the board's
// (the ESP32's web server, the native device's socket); every answer is decided here, so
// all boards answer alike.
//
//   GET  /api/info                {"hello":{..},"channels":[{..},..],"state":..,"slot":..,
//                                  "estopped":..,"network":"station"|"setup","link":..}:
//                                  hello and channels as the Hub hears them; link: how a
//                                  Hub reaches the rig (ws://ip:port or tcp://ip:port);
//                                  with a carriage, "carriage": what it plays and how soon
//   GET  /api/setlist               {"slots":8,"plans":[{"slot":k,"title":".."},..]}
//   PUT  /api/setlist/<k>           store a song in slot k. The body is a song file: its
//                                 title line {"title":".."}, then one timed command per
//                                 line (t_us from 0), as the device keeps it in flash
//   PUT  /api/setlist/<k>/midi?title=..  plan a MIDI file into slot k, on a board with the
//                                 Orchestrator Lite: {"ok":true,"warnings":[..]}
//   DELETE /api/setlist/<k>         forget the song in slot k
//   POST /api/setlist/<k>/play      play stored song k
//   POST /api/stop                stop playing
//   POST /api/estop               emergency stop (latched, as the button)
//   GET  /api/settings            {"wifi_ssid":..,"wifi_password_set":bool,"servers":[..]}
//                                 (the password itself is never sent back)
//   POST /api/settings            {"wifi_ssid":..,"wifi_password":..,"servers":[..]}; leave
//                                 out wifi_password to keep the saved one. A new network
//                                 answers {"ok":true,"restart":true}: the board restarts
//                                 to join it.
//   GET  /api/piano               {"low":21,"high":108,"strip_key":36,"nudge_mm":0,"leds":60,
//                                 "leds_per_m":60,"reversed":false,"brightness":50,
//                                 "white_key_mm":23.5}: the
//                                 piano's keys and the LED strip over them (PianoSetup)
//   POST /api/piano               the same fields (any left out keep their saved value):
//                                 saved, {"ok":true,"restart":true}, the board restarts
//   POST /api/piano/calibrate     light each C the strip reaches, middle C white: the saved
//                                 setup, or with the body's fields tried over it, unsaved
//   POST /api/piano/light         {"midi":60,..}: only that key lit, white, for the saved
//                                 setup or the body's fields over it, unsaved; answers its
//                                 LEDs, {"first":20,"count":2} (count 0: none reach it)
//   POST /api/piano/lights-off    the calibration lights off
//   POST /api/piano/keys          {"low":36,"keys":[[0,1],[1,1],..]}: each key's LEDs from
//                                 the low one up, [first, count] (count 0: the strip does
//                                 not reach it), for the saved setup or the body's over it
//   POST /api/bottles/find        on a board with a distance sensor: the carriage runs
//                                 along the rail until it has passed {"bottles":6} (none
//                                 sent: as many as before), and back. /api/info then has
//                                 "bottles":{"state":"idle"|"finding"|"found"|"failed",
//                                 "why":"..","needed":6,"most":8,"found":[steps,..],"saved":[..]}
//   POST /api/bottles             save what was found: {"ok":true,"restart":true}, and the
//                                 board restarts to play by it
//
// A request from a web page other than the rig's own (its Origin header is not
// http://<its Host>) is refused, 403: another site's page in a browser on the rig's
// network cannot play, stop or change it. One without an Origin (not from a page: the
// Hub, curl) is not.
//
// Errors are {"error":"..."} with 400 (a bad request body), 403 (another site's page, no
// PIN or a wrong one), 404 (no such path or plan),
// 405 (wrong method), 409 (the device cannot do it now: already playing, emergency stop,
// busy), 413 (a MIDI file too large), 422 (a MIDI file Orchestrator Lite cannot plan),
// 500 (the device failed: flash, or an Orchestrator Lite bug) or 507 (no room to store
// it).
#pragma once
#include <cstdint>
#include <optional>
#include <string>
#include <vector>

#include "duet_player.hpp"
#include "duet_protocol.hpp"
#include "duet_settings.hpp"

namespace duet {

struct Response {
  int status;
  std::string body;  // JSON
  bool restart = false;  // the board restarts once the answer is sent
};

// Refused: {"error":why} with this status.
Response refused(int status, const std::string& why);
// The device refused: its text, with the status of its kind (decided here only).
Response refused(Refusal why);

// The optional Orchestrator Lite (duet_orchestrator_lite.hpp). A board built with it
// installs one; the API knows only this interface, so a board without it links none of
// Orchestrator Lite.
class Orchestrator {
 public:
  // Plans the MIDI file into `slot`, titled `title`: 200 {"ok":true,"warnings":[..]},
  // or why it cannot.
  virtual Response plan_midi(const std::vector<uint8_t>& midi, const std::string& title,
                             int slot) = 0;

 protected:
  ~Orchestrator() = default;
};

// How the board is on the network: joined to the saved Wi-Fi ("station"), or serving
// its own setup network for a phone to connect to ("setup").
enum class Network { Station, Setup };

// The link to the server the rig dials (Settings::dial): none set, dialing, or open.
enum class Dial { Off, Dialing, Connected };

// Who asks: the request's X-Duet-PIN, Origin and Host headers (each empty without one).
struct Caller {
  std::string pin;
  std::string origin;
  std::string host;
};

// Where a request to the rig's web server goes, decided here so that every transport
// routes alike: the device API (Panel::handle), a plan file streamed into a slot (PUT
// /api/setlist/..: Panel::begin_upload, upload_data, end_upload), or a file of the web
// app (404 if there is none).
enum class Route { Api, Upload, WebApp };
Route route(const char* method, const char* path);

class Panel {
 public:
  Panel(Player& player, SettingsStore& settings) : player_(player), settings_(settings) {}

  void set_network(Network network) { network_ = network; }
  void set_link(const std::string& link) { link_ = link; }  // as the board serves it
  void set_dial(Dial dial) { dial_ = dial; }
  void install_orchestrator(Orchestrator& orchestrator) { orchestrator_ = &orchestrator; }
  // Changing the settings, storing or deleting a plan needs the caller's PIN once one is
  // set; play, stop and e-stop never do.
  Response handle(const char* method, const char* path, const char* body,
                  const Caller& caller, int64_t now_us);

  // PUT /api/setlist/<k> and /api/setlist/<k>/midi, streamed for transports that receive
  // the body in pieces (the ESP32 holds a 4000-line song in flash, not in RAM):
  // begin_upload with the path (and a MIDI song's title, from the query); if it answers
  // 200, upload_data for each piece, then end_upload (or abort_upload if the client goes
  // away). Every transport streams them so; handle() does not take them.
  Response begin_upload(const char* path, const std::string& title, const Caller& caller,
                        int64_t now_us);
  void upload_data(const char* data, size_t n);
  Response end_upload();
  void abort_upload();

 private:
  // A request to the device API, as handle() was given it.
  struct Request {
    const char* method;
    const char* path;
    const char* body;
    const Caller& caller;
    int64_t now_us;
    bool is(const char* m) const;  // its method
    std::optional<Response> only(const char* m) const;  // 405 "use <m>", unless it is m
  };
  // The routes with more to them than one method and one call.
  Response settings_route(const Request& r);
  Response piano_route(const Request& r);  // /api/piano and the paths under it

  Response bottles_route(const Request& r);  // /api/bottles and the path under it

  void upload_line();
  void upload_failed(int status, const char* why);
  Response info(const Caller& caller, int64_t now_us);
  std::string dial_view(const Caller& caller, int64_t now_us);
  Response find_bottles(const Request& r);
  int32_t bottles_wanted() const;
  std::string bottles_view() const;
  Response save_bottles();
  Response setlist() const;
  Response settings() const;
  Response save_settings(const char* body);
  Response piano() const;
  Response save_piano(const char* body);
  Response calibrate(const char* body);
  Response keys(const char* body) const;
  Response light_key(const char* body);
  // Why a request may not change the rig (no PIN, a wrong one, too many wrong ones),
  // or nothing if it may.
  std::optional<Response> pin_refusal(const std::string& pin, int64_t now_us);

  Player& player_;
  SettingsStore& settings_;
  Network network_ = Network::Station;
  std::string link_;
  Dial dial_ = Dial::Off;
  Orchestrator* orchestrator_ = nullptr;  // none installed
  int wrong_pins_ = 0;           // in a row
  int64_t pins_locked_until_us_ = 0;

  // The song being uploaded through the API: a song file, or a MIDI file to plan.
  int upload_slot_ = -1;  // none
  bool upload_midi_ = false;
  std::vector<uint8_t> midi_;  // the MIDI file, as it arrives
  std::string midi_title_;
  int upload_lines_ = 0;  // lines read, the title line included
  int failed_status_ = 0;  // the upload was refused before its end ...
  std::string failed_why_;  // ... and why
  std::string line_;
  bool line_too_long_ = false;
};

}  // namespace duet
