#include "duet_panel.hpp"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <set>
#include <tuple>
#include <utility>

#include "duet_instrument_data.hpp"
#include "duet_json.hpp"
#include "duet_keys.hpp"
#include "duet_midi.hpp"  // kMaxMidiBytes only: Orchestrator Lite is linked only if installed

namespace duet {

namespace {

constexpr int kPinTries = 5;                  // wrong PINs in a row before a lockout
constexpr int64_t kPinLockoutUs = 30000000;  // whole seconds: the refusal says how many
// GET /api/piano's answer: about 160 bytes with every field at its longest (piano_problem
// bounds them all).
constexpr size_t kPianoJson = 200;

int http_status(Refusal why) {
  switch (why) {
    case Refusal::NoPlan:
    case Refusal::BadSlot:
      return 404;
    case Refusal::BadTitle:
    case Refusal::BadLine:
    case Refusal::BadLength:
      return 400;
    case Refusal::StorageFull:
      return 507;
    case Refusal::StorageFailed:
      return 500;
    default:  // playing, stopped or busy: not now
      return 409;
  }
}

const Response kOk{200, "{\"ok\":true}"};
const Response kAnotherPage{403, "{\"error\":\"only the rig's own page may use its API\"}"};

// The slot in "/api/setlist/<k><rest>", or -1 if the path is not that.
int setlist_slot(const char* path, const char* rest) {
  const char* prefix = "/api/setlist/";
  size_t n = std::strlen(prefix);
  if (std::strncmp(path, prefix, n) != 0 || !std::isdigit(static_cast<unsigned char>(path[n])))
    return -1;
  char* end = nullptr;
  long slot = std::strtol(path + n, &end, 10);
  if (std::strcmp(end, rest) != 0 || slot < 0 || slot >= kSetlistSlots) return -1;
  return static_cast<int>(slot);
}

// The piano fields `f` over `p`: why they cannot be used, or nullptr.
const char* piano_fields(JsonObject& f, PianoSetup& p) {
  static const std::set<std::string> kNumbers{"low",        "high",       "strip_key",
                                              "nudge_mm",   "leds",       "leds_per_m",
                                              "brightness", "white_key_mm"};
  bool unknown = !f.strings.empty() || !f.lists.empty() ||
                 std::any_of(f.numbers.begin(), f.numbers.end(),
                             [](auto& kv) { return !kNumbers.count(kv.first); }) ||
                 f.flags.size() > f.flags.count("reversed");
  if (unknown) return "the piano's fields are numbers, and reversed true or false";
  // Whole numbers in their field's range, so none wraps round when stored.
  for (auto [name, field, top] :
       {std::tuple{"low", &p.low, 255}, std::tuple{"high", &p.high, 255},
        std::tuple{"strip_key", &p.strip_key, 255}, std::tuple{"brightness", &p.brightness, 255}}) {
    if (!f.numbers.count(name)) continue;
    double v = f.numbers[name];
    if (v != std::floor(v) || v < 0 || v > top) return "keys and brightness are whole numbers, 0-255";
    *field = static_cast<uint8_t>(v);
  }
  if (f.numbers.count("leds")) {
    double v = f.numbers["leds"];
    if (v != std::floor(v) || v < 1 || v > kMaxLeds) return strip_length_rule();
    p.leds = static_cast<int32_t>(v);
  }
  if (f.numbers.count("leds_per_m")) p.leds_per_m = static_cast<float>(f.numbers["leds_per_m"]);
  if (f.numbers.count("nudge_mm")) p.nudge_mm = static_cast<float>(f.numbers["nudge_mm"]);
  if (f.numbers.count("white_key_mm"))
    p.white_key_mm = static_cast<float>(f.numbers["white_key_mm"]);
  if (f.flags.count("reversed")) p.reversed = f.flags["reversed"];
  return piano_problem(p);
}

constexpr const char* kNotAnObject = "send the piano's fields as one JSON object";

// The body's piano fields over `p`: why they cannot be used, or nullptr. An empty body
// changes nothing.
const char* read_piano(const char* body, PianoSetup& p) {
  if (*body == '\0') return nullptr;
  JsonObject f;
  if (!read_object(body, f)) return kNotAnObject;
  return piano_fields(f, p);
}

// How many bottles the instrument can have: the notes its file has.
int32_t most_bottles(const CarriageInstrument& bottles) {
  const int filed = instrument_index(kCarriageInstruments, bottles.id);
  return static_cast<int32_t>(kCarriageInstruments[filed].note_count);
}

// The body's one field, `name`, a whole number from 1 to `most`; false if it is not.
bool read_count(const char* body, const char* name, int32_t most, int32_t& count) {
  JsonObject f;
  if (!read_object(body, f) || !f.numbers.count(name)) return false;
  const double n = f.numbers[name];
  if (n != std::floor(n) || n < 1 || n > most) return false;
  count = static_cast<int32_t>(n);
  return true;
}

const char* finder_state(BottleFinder::State state) {
  switch (state) {
    case BottleFinder::State::Idle: return "idle";
    case BottleFinder::State::Finding: return "finding";
    case BottleFinder::State::Found: return "found";
    case BottleFinder::State::Failed: return "failed";
  }
  return "";
}

std::string steps_json(const BottlePlaces& places) {
  std::string list = "[";
  for (int32_t i = 0; i < places.count; ++i) list += (i ? "," : "") + std::to_string(places.steps[i]);
  return list + "]";
}

// What its carriage plays and how soon, as the Hub takes it for a plan file (the `carriage`
// of POST /v1/songs/plan): the times `describe` gives, strike to strike [from][to].
std::string carriage_json(const CarriageInstrument& plays) {
  std::string pitches, home, jumps;
  for (size_t at = 0; at < plays.note_count; ++at) {
    const char* comma = at ? "," : "";
    pitches += comma + std::to_string(plays.notes[at].midi);
    home += comma + std::to_string(home_ms(plays, at));
    jumps += std::string(comma) + "[";
    for (size_t to = 0; to < plays.note_count; ++to)
      jumps += (to ? "," : "") + std::to_string(jump_ms(plays, at, to));
    jumps += "]";
  }
  char latency[32];
  std::snprintf(latency, sizeof latency, "%g", plays.latency_ms);
  return "{\"pitches\":[" + pitches + "],\"jump_ms\":[" + jumps + "],\"home_ms\":[" + home +
         "],\"latency_ms\":" + latency + "}";
}

// Whether a web page other than the rig's own sent the request.
bool another_page(const Caller& caller) {
  return !caller.origin.empty() && caller.origin != "http://" + caller.host;
}

}  // namespace

Response refused(int status, const std::string& why) {
  return {status, "{\"error\":" + json_string(why) + "}"};
}

Response refused(Refusal why) { return refused(http_status(why), refusal_text(why)); }

Route route(const char* method, const char* path) {
  if (std::strncmp(path, "/api/", 5) != 0) return Route::WebApp;
  bool put = std::strcmp(method, "PUT") == 0;
  return put && std::strncmp(path, "/api/setlist/", 13) == 0 ? Route::Upload : Route::Api;
}

bool Panel::Request::is(const char* m) const { return std::strcmp(method, m) == 0; }

std::optional<Response> Panel::Request::only(const char* m) const {
  if (is(m)) return std::nullopt;
  return refused(405, std::string("use ") + m);
}

Response Panel::handle(const char* method, const char* path, const char* body,
                       const Caller& caller, int64_t now_us) {
  if (another_page(caller)) return kAnotherPage;
  const Request r{method, path, body, caller, now_us};
  if (std::strcmp(path, "/api/info") == 0) {
    if (auto no = r.only("GET")) return *no;
    return info(caller, now_us);
  }
  if (std::strcmp(path, "/api/setlist") == 0) {
    if (auto no = r.only("GET")) return *no;
    return setlist();
  }
  if (std::strcmp(path, "/api/settings") == 0) return settings_route(r);
  if (std::strncmp(path, "/api/piano", 10) == 0) return piano_route(r);
  if (std::strncmp(path, "/api/bottles", 12) == 0) return bottles_route(r);
  if (std::strcmp(path, "/api/stop") == 0) {
    if (auto no = r.only("POST")) return *no;
    player_.stop();
    return kOk;
  }
  if (std::strcmp(path, "/api/estop") == 0) {
    if (auto no = r.only("POST")) return *no;
    player_.estop(now_us);
    return kOk;
  }
  if (int slot = setlist_slot(path, "/play"); slot >= 0) {
    if (auto no = r.only("POST")) return *no;
    Refusal why = player_.request_play(slot, now_us);
    return why == Refusal::None ? kOk : refused(why);
  }
  if (int slot = setlist_slot(path, ""); slot >= 0) {
    if (!r.is("DELETE")) return refused(405, "use PUT or DELETE");  // a PUT streams through begin_upload
    if (auto no = pin_refusal(caller.pin, now_us)) return *no;
    Refusal why = player_.delete_plan(slot);
    return why == Refusal::None ? kOk : refused(why);
  }
  return refused(404, "no such path");
}

Response Panel::settings_route(const Request& r) {
  if (r.is("GET")) return settings();
  if (!r.is("POST")) return refused(405, "use GET or POST");
  if (auto no = pin_refusal(r.caller.pin, r.now_us)) return *no;
  return save_settings(r.body);
}

Response Panel::begin_upload(const char* path, const std::string& title,
                             const Caller& caller, int64_t now_us) {
  if (another_page(caller)) return kAnotherPage;
  const std::string& pin = caller.pin;
  int midi_slot = setlist_slot(path, "/midi");
  int slot = midi_slot >= 0 ? midi_slot : setlist_slot(path, "");
  if (slot < 0) return refused(404, "no such path");
  if (auto no = pin_refusal(pin, now_us)) return *no;
  if (midi_slot >= 0 && !orchestrator_)
    return refused(404, "this board cannot plan MIDI files: it has no Orchestrator Lite");
  if (midi_slot >= 0 && !valid_title(title)) return refused(Refusal::BadTitle);
  if (player_.writing_plan()) return refused(Refusal::Busy);
  if (!player_.at_rest()) return refused(409, "the rig is busy playing");
  upload_slot_ = slot;
  upload_midi_ = midi_slot >= 0;
  midi_title_ = title;
  midi_.clear();
  upload_lines_ = 0;
  failed_status_ = 0;
  line_.clear();
  line_too_long_ = false;
  return kOk;
}

void Panel::upload_data(const char* data, size_t n) {
  if (upload_midi_) {
    if (midi_.size() + n > kMaxMidiBytes)
      upload_failed(413, ("the file is larger than " + std::to_string(kMaxMidiBytes) +
                          " bytes").c_str());
    else if (!failed_status_)
      midi_.insert(midi_.end(), data, data + n);
    return;
  }
  for (size_t i = 0; i < n; ++i) {
    char c = data[i];
    if (c == '\n') {
      upload_line();
    } else if (c != '\r') {
      if (line_.size() < kMaxMessage) line_ += c;
      else line_too_long_ = true;
    }
  }
}

void Panel::upload_line() {
  bool blank = line_.empty() && !line_too_long_;
  bool too_long = line_too_long_;
  std::string line;
  line.swap(line_);
  line_too_long_ = false;
  if (blank || failed_status_) return;
  if (++upload_lines_ == 1) {  // the title line
    std::string title;
    if (too_long || line.find("\"title\"") == std::string::npos ||
        !read_title(line.c_str(), title))
      return upload_failed(400, "a plan file starts with its title: {\"title\":\"..\"}");
    if (Refusal why = player_.begin_plan(upload_slot_, title); why != Refusal::None)
      upload_failed(http_status(why), refusal_text(why));
    return;
  }
  if (too_long) player_.plan_line_lost();
  else player_.plan_line(line.c_str());
}

void Panel::upload_failed(int status, const char* why) {
  failed_status_ = status;
  failed_why_ = why;
}

Response Panel::end_upload() {
  if (upload_midi_) {
    int slot = upload_slot_;
    upload_slot_ = -1;
    std::vector<uint8_t> midi;
    midi.swap(midi_);  // freed on return: Orchestrator Lite needs the room
    if (failed_status_) return refused(failed_status_, failed_why_);
    return orchestrator_->plan_midi(midi, midi_title_, slot);
  }
  if (!line_.empty() || line_too_long_) upload_line();  // the last line had no newline
  upload_slot_ = -1;
  if (failed_status_) return refused(failed_status_, failed_why_);
  if (upload_lines_ == 0) return refused(400, "the plan file is empty");
  Refusal why = player_.end_plan();
  if (why == Refusal::None) return kOk;
  if (why == Refusal::BadLine) {  // which line, for the person who made the file
    const BadLine& bad = player_.first_bad_line();
    // The file's line: the title is its first, and blank lines are not counted.
    return refused(400, "bad plan line " + std::to_string(bad.line + 1) + ": " + bad.why);
  }
  return refused(why);
}

void Panel::abort_upload() {
  if (upload_slot_ < 0) return;
  if (!upload_midi_ && !failed_status_ && upload_lines_ > 0) player_.abort_plan();
  std::vector<uint8_t>().swap(midi_);
  upload_slot_ = -1;
}

// The server the rig dials, as the page shows it, and how to practise on the rig through
// it: its rig:// link, and its key, which only a caller who could change the settings
// sees (no PIN set, or the right one).
std::string Panel::dial_view(const Caller& caller, int64_t now_us) {
  Settings s = settings_.load();
  const char* state = dial_ == Dial::Connected ? "connected"
                      : dial_ == Dial::Dialing ? "dialing"
                                               : "off";
  std::string view = std::string(",\"dial\":{\"state\":\"") + state +
                     "\",\"server\":" + json_string(s.dial) +
                     ",\"link\":" + json_string(std::string("rig://") + player_.identity().device_id);
  bool may_see = s.pin.empty() || (!caller.pin.empty() && !pin_refusal(caller.pin, now_us));
  if (may_see && !s.dial.empty()) view += ",\"key\":" + json_string(s.dial_key);
  return view + "}";
}

Response Panel::info(const Caller& caller, int64_t now_us) {
  std::string body;
  write_greeting(player_.identity(), player_.config(), [&body](const char* json, int ch) {
    if (ch < 0) body = std::string("{\"hello\":") + json + ",\"channels\":[";
    else body += (ch ? "," : "") + std::string(json);
  });
  body += "]";
  if (player_.identity().channels.any(ChannelKind::CarriageStriker))
    body += ",\"carriage\":" + carriage_json(player_.bottles());
  char buf[kMaxMessage + 1];
  std::snprintf(buf, sizeof buf,
                ",\"state\":\"%s\",\"slot\":%d,\"estopped\":%s,\"network\":\"%s\"",
                player_.state_name(), player_.slot(), player_.estopped() ? "true" : "false",
                network_ == Network::Setup ? "setup" : "station");
  std::string bottles = player_.finds_bottles() ? ",\"bottles\":" + bottles_view() : "";
  return {200, body + buf + bottles + ",\"link\":" + json_string(link_) +
                   dial_view(caller, now_us) + "}"};
}

std::optional<Response> Panel::pin_refusal(const std::string& pin, int64_t now_us) {
  const std::string saved = settings_.load().pin;
  if (saved.empty()) return std::nullopt;
  if (now_us < pins_locked_until_us_)
    return refused(429, "too many wrong PINs: wait " + std::to_string(kPinLockoutUs / 1000000) + " s");
  if (pin == saved) {
    wrong_pins_ = 0;
    return std::nullopt;
  }
  if (++wrong_pins_ >= kPinTries) {  // so a PIN cannot be found by trying them all
    wrong_pins_ = 0;
    pins_locked_until_us_ = now_us + kPinLockoutUs;
  }
  return refused(403, pin.empty() ? "this rig has a PIN: enter it to make changes"
                                  : "wrong PIN");
}

Response Panel::settings() const {
  Settings s = settings_.load();
  std::string body = "{\"wifi_ssid\":" + json_string(s.wifi_ssid) +
                     ",\"wifi_password_set\":" + (s.wifi_password.empty() ? "false" : "true") +
                     ",\"pin_set\":" + (s.pin.empty() ? "false" : "true") +
                     ",\"dial\":" + json_string(s.dial) +
                     ",\"dial_key_set\":" + (s.dial_key.empty() ? "false" : "true") +
                     ",\"servers\":[";
  for (size_t i = 0; i < s.servers.size(); ++i) body += (i ? "," : "") + json_string(s.servers[i]);
  return {200, body + "]}"};
}

Response Panel::save_settings(const char* body) {
  JsonObject fields;
  if (!read_object(body, fields) || !fields.strings.count("wifi_ssid") ||
      !fields.lists.count("servers"))
    return refused(400, "send wifi_ssid, servers and (to change it) wifi_password");
  Settings old = settings_.load();
  Settings next = old;
  next.wifi_ssid = fields.strings["wifi_ssid"];
  next.servers = fields.lists["servers"];
  // Left out: the saved one is kept. "" removes a PIN, or the server to dial.
  for (auto [name, field] : {std::pair{"wifi_password", &Settings::wifi_password},
                             std::pair{"pin", &Settings::pin}, std::pair{"dial", &Settings::dial},
                             std::pair{"dial_key", &Settings::dial_key}})
    if (fields.strings.count(name)) next.*field = fields.strings[name];
  if (const char* problem = settings_problem(next)) return refused(400, problem);
  if (!settings_.save(next)) return refused(500, "the settings could not be stored");
  // A new network, or a new server to dial: the board restarts to join or dial it.
  bool rejoin = next.wifi_ssid != old.wifi_ssid || next.wifi_password != old.wifi_password ||
                next.dial != old.dial || next.dial_key != old.dial_key;
  if (!rejoin) return kOk;
  return {200, "{\"ok\":true,\"restart\":true}", true};
}

Response Panel::bottles_route(const Request& r) {
  bool find = std::strcmp(r.path, "/api/bottles/find") == 0;
  if (!find && std::strcmp(r.path, "/api/bottles") != 0) return refused(404, "no such path");
  if (!player_.finds_bottles()) return refused(404, "this board has no distance sensor");
  if (auto no = r.only("POST")) return *no;
  if (find) return find_bottles(r);
  if (auto no = pin_refusal(r.caller.pin, r.now_us)) return *no;
  return save_bottles();
}

Response Panel::find_bottles(const Request& r) {
  const int32_t most = most_bottles(player_.bottles());
  int32_t wanted = bottles_wanted();
  if (*r.body && !read_count(r.body, "bottles", most, wanted))
    return refused(400, "bottles is a whole number, 1-" + std::to_string(most));
  Refusal why = player_.find_bottles(wanted, r.now_us);
  return why == Refusal::None ? kOk : refused(why);
}

// As many as were looked for last; until then, as many as the rig plays.
int32_t Panel::bottles_wanted() const {
  const BottleFinder& finder = player_.finder();
  return finder.state() == BottleFinder::State::Idle
             ? static_cast<int32_t>(player_.bottles().note_count)
             : finder.wanted();
}

std::string Panel::bottles_view() const {
  const BottleFinder& finder = player_.finder();
  return std::string("{\"state\":\"") + finder_state(finder.state()) +
         "\",\"why\":" + json_string(finder.why()) +
         ",\"needed\":" + std::to_string(bottles_wanted()) +
         ",\"most\":" + std::to_string(most_bottles(player_.bottles())) +
         ",\"found\":" + steps_json(finder.found()) +
         ",\"saved\":" + steps_json(settings_.load().bottles) +
         ",\"rail_steps\":" + std::to_string(player_.config().travel_steps) + "}";
}

Response Panel::save_bottles() {
  const BottlePlaces& found = player_.finder().found();
  const int32_t needed = bottles_wanted();
  if (player_.finder().state() != BottleFinder::State::Found)
    return refused(409, "the bottles have not been found yet");
  if (found.count != needed)
    return refused(409, "found " + std::to_string(found.count) + " bottles, not " +
                            std::to_string(needed));
  if (!player_.at_rest()) return refused(Refusal::AlreadyPlaying);  // it would restart mid-song
  Settings s = settings_.load();
  s.bottles = found;
  if (!settings_.save(s)) return refused(500, "the bottles' places could not be stored");
  return {200, "{\"ok\":true,\"restart\":true}", true};  // the Hub links again, and asks anew
}

Response Panel::piano_route(const Request& r) {
  bool setup = std::strcmp(r.path, "/api/piano") == 0;
  bool calibration = std::strcmp(r.path, "/api/piano/calibrate") == 0;
  bool spans = std::strcmp(r.path, "/api/piano/keys") == 0;
  bool one_key = std::strcmp(r.path, "/api/piano/light") == 0;
  if (!setup && !calibration && !spans && !one_key &&
      std::strcmp(r.path, "/api/piano/lights-off") != 0)
    return refused(404, "no such path");
  if (!player_.has_lights()) return refused(404, "this board has no LED strip");
  if (setup && r.is("GET")) return piano();
  if (!r.is("POST")) return refused(405, setup ? "use GET or POST" : "use POST");
  if (calibration) return calibrate(r.body);
  if (spans) return keys(r.body);
  if (one_key) return light_key(r.body);
  if (!setup) {
    player_.lights_off();
    return kOk;
  }
  if (auto no = pin_refusal(r.caller.pin, r.now_us)) return *no;
  return save_piano(r.body);
}

Response Panel::piano() const {
  const PianoSetup p = settings_.load().piano;
  char buf[kPianoJson];
  std::snprintf(buf, sizeof buf,
                "{\"low\":%d,\"high\":%d,\"strip_key\":%d,\"nudge_mm\":%g,\"leds\":%d,"
                "\"leds_per_m\":%g,\"reversed\":%s,\"brightness\":%d,\"white_key_mm\":%g}",
                p.low, p.high, p.strip_key, p.nudge_mm, static_cast<int>(p.leds), p.leds_per_m,
                p.reversed ? "true" : "false", p.brightness, p.white_key_mm);
  return {200, buf};
}

Response Panel::save_piano(const char* body) {
  Settings s = settings_.load();
  if (const char* problem = read_piano(body, s.piano)) return refused(400, problem);
  if (!settings_.save(s)) return refused(500, "the piano's setup could not be stored");
  return {200, "{\"ok\":true,\"restart\":true}", true};  // the strip starts again at its length
}

Response Panel::calibrate(const char* body) {
  PianoSetup p = settings_.load().piano;
  if (const char* problem = read_piano(body, p)) return refused(400, problem);
  Refusal why = player_.calibrate_lights(p);
  return why == Refusal::None ? kOk : refused(why);
}

Response Panel::light_key(const char* body) {
  JsonObject f;
  if (!read_object(body, f)) return refused(400, kNotAnObject);
  auto given = f.numbers.find("midi");
  if (given == f.numbers.end()) return refused(400, "send the key to light: midi");
  double midi = given->second;
  f.numbers.erase(given);
  PianoSetup p = settings_.load().piano;
  if (const char* problem = piano_fields(f, p)) return refused(400, problem);
  if (midi != std::floor(midi) || midi < p.low || midi > p.high)
    return refused(400, "the key is not on the piano");
  const int key = static_cast<int>(midi);
  Refusal why = player_.light_key(p, key);
  if (why != Refusal::None) return refused(why);
  const KeyboardInstrument keyboard = piano_keyboard(p);
  Span s = Keys(keyboard).span(static_cast<uint8_t>(key));
  return {200, "{\"first\":" + std::to_string(s.first) + ",\"count\":" +
                   std::to_string(s.count) + "}"};
}

Response Panel::keys(const char* body) const {
  PianoSetup p = settings_.load().piano;
  if (const char* problem = read_piano(body, p)) return refused(400, problem);
  const KeyboardInstrument keyboard = piano_keyboard(p);
  const Keys keys(keyboard);
  std::string out = "{\"low\":" + std::to_string(p.low) + ",\"keys\":[";
  for (int midi = p.low; midi <= p.high; ++midi) {
    Span s = keys.span(static_cast<uint8_t>(midi));
    out += (midi == p.low ? "[" : ",[") + std::to_string(s.first) + "," +
           std::to_string(s.count) + "]";
  }
  return {200, out + "]}"};
}

Response Panel::setlist() const {
  std::string body = "{\"slots\":" + std::to_string(kSetlistSlots) + ",\"plans\":[";
  bool first = true;
  for (int slot = 0; slot < kSetlistSlots; ++slot) {
    if (!player_.setlist().has(slot)) continue;
    body += (first ? "{\"slot\":" : ",{\"slot\":") + std::to_string(slot) +
            ",\"title\":" + json_string(player_.setlist().title(slot)) + "}";
    first = false;
  }
  return {200, body + "]}"};
}

}  // namespace duet
