// The player (docs/design/components.md): plays a plan on the rig's own clock, streamed
// by the Hub's conductor or stored on the rig and played without the Hub ("play from
// memory"). Every message goes through here; anything that is not about stored plans
// passes to the instruments unchanged.
//
//   {"type":"plan","seq":S,"slot":k,"lines":N,"title":".."}  then N timed commands, t_us
//       from 0. The title is optional (at most kMaxTitle bytes).
//       Acked once, with seq S, after the last line (ok, or why it was refused).
//   {"type":"play","seq":S,"slot":k}   home, then play slot k
//   {"type":"stop","seq":S}            stop playing: a stored plan, or the Hub's queue
//
// A stored plan plays through the instruments' queue, half a second ahead, as the Hub's
// conductor sends it, so every safety rule (homing, travel, duty, e-stop) still applies.
#pragma once
#include <cstdint>
#include <string>

#include "duet_instruments.hpp"
#include "duet_setlist.hpp"

namespace duet {

constexpr int64_t kPlayLeadUs = 500000;      // from homed (or play) to the plan's t_us 0
// Stored commands are queued this far ahead, and by the carriage's longest jump besides, as
// far as the queue has room.
constexpr int64_t kPlayLookaheadUs = 500000;
constexpr int64_t kUploadTimeoutUs = 2000000;  // an upload that stalls this long is dropped

// Why the device will not do something (Refusal::None: it will). Its text is what an ack
// says ("error: <text>") and what the API answers; callers act on the kind, not the text.
enum class Refusal : uint8_t {
  None,
  AlreadyPlaying,
  FindingBottles,  // the carriage is on its way along the rail
  NoPlan,          // no plan in that slot
  EmergencyStop,
  Busy,            // another plan is being stored
  PlayingFromMemory,
  BadSlot,
  BadTitle,
  BadLine,         // a line of the plan: the whole plan is refused
  BadLength,
  StorageFull,
  StorageFailed,
  UploadReplaced,  // a new plan message came before this one's last line
  UploadStalled,
};
const char* refusal_text(Refusal why);

// The title in a plan message or a plan file's first line ({"title":".."}): optional,
// at most kMaxTitle bytes, one line. False if it is not that.
bool read_title(const char* json, std::string& title);
bool valid_title(const std::string& title);  // at most kMaxTitle bytes, one line

// A plan's first bad line, for its maker: its number among the plan's commands (from 1;
// 0: no bad line) and why it was refused ("time before the start").
struct BadLine {
  int32_t line = 0;
  std::string why;
};

class Player {
 public:
  Player(Instruments& instruments, Setlist& store, Sink& sink, const Identity& id)
      : instruments_(instruments), store_(store), sink_(sink), id_(id) {}

  // What a new Hub hears first: hello (who the device is), then its channels. Sent when
  // a WebSocket connects, and on a serial link when the Hub asks ({"type":"greet"}).
  void greet();
  // The bottles, when the Hub asks ({"type":"describe"}): a reach for each, as many as its
  // carriage's channel counts.
  void describe();
  void on_message(const char* json, int64_t now_us);
  void on_oversize(int64_t now_us);
  void poll(int64_t now_us);  // call every loop iteration, instead of instruments.poll
  void button(int64_t now_us);  // the play button: next stored plan, or stop

  Refusal request_play(int slot, int64_t now_us);  // play a stored plan
  void stop();  // stop playing: a stored plan, or the Hub's queued commands
  void estop(int64_t now_us);  // the emergency stop button, or the page's: latched
  Refusal delete_plan(int slot);
  bool has_lights() const { return instruments_.has(ChannelKind::LedStrip); }
  // The calibration lights over `piano`'s keys, only while nothing plays; lights off.
  Refusal calibrate_lights(const PianoSetup& piano);
  Refusal light_key(const PianoSetup& piano, int midi);  // one key, as calibrate_lights
  void lights_off() { instruments_.lights_off(); }
  // The carriage finds where its bottles stand, on a board that can, while nothing plays.
  bool finds_bottles() const { return instruments_.finds_bottles(); }
  Refusal find_bottles(int32_t wanted, int64_t now_us);
  const BottleFinder& finder() const { return instruments_.finder(); }
  const CarriageInstrument& bottles() const;  // what such a board's carriage plays

  // Storing a plan, from the Hub (the plan message) or the device API (a plan file), one
  // at a time: begin_plan, plan_line for each command, then end_plan or abort_plan. A
  // bad line spoils the whole plan: end_plan refuses it and the old plan stays.
  Refusal begin_plan(int slot, const std::string& title);
  void plan_line(const char* json);
  void plan_line_lost();             // one was too long to read
  const BadLine& first_bad_line() const { return first_bad_line_; }
  Refusal end_plan();                // None: stored
  void abort_plan();
  bool writing_plan() const { return writing_; }

  bool playing() const { return state_ != State::Idle; }
  bool at_rest() const { return !playing() && instruments_.at_rest(); }  // nothing moving or queued
  bool estopped() const { return instruments_.estopped(); }
  const char* state_name() const;  // "idle", "homing", "playing" or "finding" (bottles)
  int slot() const { return slot_; }  // the plan playing or last played; -1 before any
  const Setlist& setlist() const { return store_; }
  const Config& config() const { return instruments_.config(); }
  const Identity& identity() const { return id_; }

 private:
  enum class State { Idle, Homing, Playing };

  // A command sent twice, answered again as the first time: true if `c` was one.
  bool answer_repeat(const Command& c, int64_t now_us);
  // What the player does itself (greet; plan, play, stop; a timed command refused while
  // playing from memory): true if it took `c`, false if the instruments take it.
  bool player_command(const Command& c, const char* json, int64_t now_us);
  void begin_upload(const Command& c, const char* json, int64_t now_us);
  void receive_line(const char* json, int64_t now_us);
  void end_upload(Refusal stalled);  // None: the last line came
  std::string line_refusal(const char* json) const;  // why a plan line is bad, or empty
  void bad_line(const std::string& why);
  void play(int slot, int64_t now_us);
  void start_plan(int64_t now_us);
  void feed(int64_t now_us);
  void tell_if_late();  // once a song: it was made for a faster carriage
  void ack(int64_t seq, Refusal why);  // "ok", or "error: <why>"

  Instruments& instruments_;
  Setlist& store_;
  Sink& sink_;
  Identity id_;

  bool writing_ = false;  // a plan is being stored
  int32_t plan_lines_ = 0;
  BadLine first_bad_line_;

  bool receiving_ = false;  // ... from the Hub, in plan messages
  int64_t upload_seq_ = 0;
  int32_t upload_left_ = 0;
  int64_t upload_last_us_ = 0;

  State state_ = State::Idle;
  int slot_ = -1;
  int64_t base_us_ = 0;  // device time of the plan's t_us 0
  int64_t lookahead_us_ = 0;  // how far ahead its commands are queued
  bool have_next_ = false;
  bool told_late_ = false;
  Command next_;
};

}  // namespace duet
