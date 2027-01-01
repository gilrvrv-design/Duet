#include "duet_player.hpp"

#include <cstdio>
#include <cstring>
#include <string>

#include "duet_json.hpp"

namespace duet {

void Player::on_message(const char* json, int64_t now_us) {
  Command c;
  if (!parse(json, c)) {
    instruments_.on_message(json, now_us);  // the instruments say it cannot be parsed
    return;
  }
  if (receiving_ && c.timed()) {  // heartbeats and pings still pass during uploads
    receive_line(json, now_us);
    return;
  }
  if (answer_repeat(c, now_us) || player_command(c, json, now_us)) return;
  instruments_.on_command(c, now_us);  // parsed once
}

bool Player::answer_repeat(const Command& c, int64_t now_us) {
  // A ping is answered with a pong, every time.
  const char* answer = c.type == Type::TimePing ? nullptr : instruments_.answered(c.seq);
  if (answer == nullptr) return false;
  instruments_.keepalive(now_us);
  instruments_.ack(c.seq, answer);
  return true;
}

bool Player::player_command(const Command& c, const char* json, int64_t now_us) {
  if (c.type == Type::Greet) {
    greet();
    return true;
  }
  if (c.type == Type::Describe) {
    describe();
    return true;
  }
  if (c.type == Type::Home || c.type == Type::Estop) {
    stop();  // the Hub takes over: the instruments home or stop
    return false;
  }
  bool refused_while_playing = c.timed() && playing();
  if (c.type != Type::Plan && c.type != Type::Play && c.type != Type::Stop && !refused_while_playing)
    return false;
  instruments_.keepalive(now_us);
  if (c.type == Type::Plan) {
    begin_upload(c, json, now_us);
  } else if (c.type == Type::Play) {
    ack(c.seq, request_play(c.slot, now_us));
  } else if (c.type == Type::Stop) {
    stop();
    ack(c.seq, Refusal::None);
  } else {
    ack(c.seq, Refusal::PlayingFromMemory);
  }
  return true;
}

void Player::estop(int64_t now_us) {
  stop();
  instruments_.keepalive(now_us);
  instruments_.estop();
}

void Player::greet() {
  instruments_.forget_answers();  // a Hub is starting a conversation: its seqs start again
  write_greeting(id_, instruments_.config(), [this](const char* json, int) { sink_.send(json); });
}

const CarriageInstrument& Player::bottles() const {
  return *id_.channels.items[id_.channels.first(ChannelKind::CarriageStriker)].plays;
}

void Player::describe() {
  const int ch = id_.channels.first(ChannelKind::CarriageStriker);
  if (ch < 0) return;  // none to tell of, as its greeting said
  char buf[kMaxMessage + 1];
  for (size_t note = 0; note < bottles().note_count; ++note) {
    write_reach(buf, sizeof buf, ch, bottles(), note);
    sink_.send(buf);
  }
}

void Player::on_oversize(int64_t now_us) {
  if (receiving_) {
    plan_line_lost();  // the plan would have a hole in it
    if (--upload_left_ == 0) end_upload(Refusal::None);
    return;
  }
  instruments_.on_oversize(now_us);
}

// A plan's title: optional; short, and no control characters (it is shown as one line).
bool valid_title(const std::string& title) {
  if (title.size() > kMaxTitle) return false;
  for (char ch : title)
    if (static_cast<unsigned char>(ch) < 0x20) return false;
  return true;
}

bool read_title(const char* json, std::string& title) {
  title.clear();
  if (find_key(json, "title") && !string_field(json, "title", title)) return false;
  return valid_title(title);
}

const char* refusal_text(Refusal why) {
  switch (why) {
    case Refusal::None: return "ok";
    case Refusal::AlreadyPlaying: return "already playing";
    case Refusal::FindingBottles: return "finding the bottles";
    case Refusal::NoPlan: return "no plan in that slot";
    case Refusal::EmergencyStop: return "emergency stop";
    case Refusal::Busy: return "another plan is being stored";
    case Refusal::PlayingFromMemory: return "playing from memory";
    case Refusal::BadSlot: return "bad plan slot";
    case Refusal::BadTitle: return "bad plan title";
    case Refusal::BadLine: return "bad plan line";
    case Refusal::BadLength: return "bad plan length";
    case Refusal::StorageFull: return "storage full";
    case Refusal::StorageFailed: return "storage failed";
    case Refusal::UploadReplaced: return "upload replaced";
    case Refusal::UploadStalled: return "upload stalled";
  }
  return "refused";  // unreachable: every kind is above (-Wswitch checks it)
}

Refusal Player::calibrate_lights(const PianoSetup& piano) {
  if (!at_rest()) return Refusal::AlreadyPlaying;
  instruments_.calibrate_lights(piano);
  return Refusal::None;
}

Refusal Player::light_key(const PianoSetup& piano, int midi) {
  if (!at_rest()) return Refusal::AlreadyPlaying;
  instruments_.light_key(piano, midi);
  return Refusal::None;
}

Refusal Player::find_bottles(int32_t wanted, int64_t now_us) {
  if (estopped()) return Refusal::EmergencyStop;
  if (finder().finding()) return Refusal::FindingBottles;
  if (!at_rest()) return Refusal::AlreadyPlaying;
  instruments_.find_bottles(wanted, now_us);
  return Refusal::None;
}

Refusal Player::begin_plan(int slot, const std::string& title) {
  if (writing_) return Refusal::Busy;
  if (playing()) return Refusal::PlayingFromMemory;
  if (!store_.begin(slot, title)) return Refusal::BadSlot;
  writing_ = true;
  plan_lines_ = 0;
  first_bad_line_ = BadLine{};
  return Refusal::None;
}

void Player::plan_line(const char* json) {
  ++plan_lines_;
  std::string why = line_refusal(json);
  if (why.empty() && !store_.append(json)) why = "storage full";
  if (!why.empty()) bad_line(why);
}

std::string Player::line_refusal(const char* json) const {
  Command c;
  if (plan_lines_ > kMaxPlanLines) return "over " + std::to_string(kMaxPlanLines) + " lines";
  if (!parse(json, c)) return "not a command";
  if (c.t_us < 0) return "time before the start";
  if (c.t_us > kMaxPlanUs) return "time past an hour";
  return instruments_.refusal(c);
}

void Player::plan_line_lost() {
  ++plan_lines_;
  bad_line("line too long");
}

void Player::bad_line(const std::string& why) {
  if (first_bad_line_.line == 0) first_bad_line_ = BadLine{plan_lines_, why};
}

Refusal Player::end_plan() {
  writing_ = false;
  Refusal why = first_bad_line_.line > 0 ? Refusal::BadLine
                : plan_lines_ == 0         ? Refusal::BadLength
                : !store_.finish()         ? Refusal::StorageFull
                                           : Refusal::None;
  if (why != Refusal::None) store_.abort();
  return why;
}

void Player::abort_plan() {
  if (!writing_) return;
  store_.abort();
  writing_ = false;
}

void Player::begin_upload(const Command& c, const char* json, int64_t now_us) {
  if (receiving_) {
    abort_plan();
    ack(upload_seq_, Refusal::UploadReplaced);
    receiving_ = false;
  }
  std::string title;
  Refusal why = c.lines < 1 || c.lines > kMaxPlanLines ? Refusal::BadLength
                : !read_title(json, title)       ? Refusal::BadTitle
                                                      : begin_plan(c.slot, title);
  if (why != Refusal::None) {
    ack(c.seq, why);
    return;
  }
  receiving_ = true;
  upload_seq_ = c.seq;
  upload_left_ = c.lines;
  upload_last_us_ = now_us;
}

void Player::receive_line(const char* json, int64_t now_us) {
  instruments_.keepalive(now_us);
  upload_last_us_ = now_us;
  plan_line(json);
  if (--upload_left_ == 0) end_upload(Refusal::None);
}

void Player::end_upload(Refusal stalled) {
  receiving_ = false;
  if (stalled != Refusal::None) {
    abort_plan();
    ack(upload_seq_, stalled);
    return;
  }
  ack(upload_seq_, end_plan());
}

Refusal Player::delete_plan(int slot) {
  if (playing() && slot == slot_) return Refusal::PlayingFromMemory;
  if (!store_.has(slot)) return Refusal::NoPlan;
  return store_.remove(slot) ? Refusal::None : Refusal::StorageFailed;
}

Refusal Player::request_play(int slot, int64_t now_us) {
  if (playing()) return Refusal::AlreadyPlaying;
  if (!store_.has(slot)) return Refusal::NoPlan;
  if (instruments_.estopped()) return Refusal::EmergencyStop;
  if (finder().finding()) return Refusal::FindingBottles;
  play(slot, now_us);
  return Refusal::None;
}

const char* Player::state_name() const {
  if (finder().finding()) return "finding";
  return state_ == State::Idle ? "idle" : state_ == State::Homing ? "homing" : "playing";
}

void Player::play(int slot, int64_t now_us) {
  slot_ = slot;
  // Always home: a song is compiled from the home position, and the carriage may be
  // wherever the last song left it.
  state_ = State::Homing;
  instruments_.start_homing(now_us);
}

void Player::start_plan(int64_t now_us) {
  if (!store_.open(slot_)) {
    state_ = State::Idle;
    return;
  }
  state_ = State::Playing;
  base_us_ = now_us + kPlayLeadUs;
  // A note of the bottles must be known before the carriage is to leave for it.
  lookahead_us_ = kPlayLookaheadUs + (instruments_.has(ChannelKind::CarriageStriker) ? longest_jump_us(bottles()) : 0);
  have_next_ = false;
  told_late_ = false;
  feed(now_us);
}

void Player::feed(int64_t now_us) {
  for (;;) {
    if (!have_next_) {
      char line[kMaxMessage + 1];
      if (!store_.next(line, sizeof line)) return;  // the whole song is queued
      if (!parse(line, next_) || !next_.timed()) {
        stop();
        instruments_.fault("PLAN_CORRUPT", "a stored plan cannot be read: store the song again");
        return;
      }
      next_.t_us += base_us_;
      have_next_ = true;
    }
    if (next_.t_us > now_us + lookahead_us_) return;
    if (!instruments_.has_room(next_)) return;  // a dense piece: once what is due has played
    if (!instruments_.submit(next_, now_us)) {
      stop();
      instruments_.fault("PLAY_FAILED", "a stored command was refused");
      return;
    }
    if (next_.type == Type::RingAt) tell_if_late();
    have_next_ = false;
  }
}

void Player::tell_if_late() {
  if (told_late_ || instruments_.behind_us() <= config().late_tolerance_us) return;
  told_late_ = true;
  instruments_.fault("PLAYS_LATE", "the carriage is too slow for this song: store it again");
}

void Player::poll(int64_t now_us) {
  if (receiving_ && now_us - upload_last_us_ > kUploadTimeoutUs) {
    end_upload(Refusal::UploadStalled);
  }
  if (state_ != State::Idle && instruments_.estopped()) state_ = State::Idle;
  if (state_ == State::Homing) {
    instruments_.keepalive(now_us);
    if (instruments_.homed()) {
      start_plan(now_us);
    } else if (!instruments_.homing()) {
      state_ = State::Idle;  // homing failed; the instruments sent HOMING_TIMEOUT
    }
  } else if (state_ == State::Playing) {
    instruments_.keepalive(now_us);
    feed(now_us);
    // feed() leaves no line pending only when the store has none left. The song ends
    // when its last move and strike have finished, not when they leave the queue.
    if (state_ == State::Playing && !have_next_ && instruments_.at_rest()) state_ = State::Idle;
  }
  instruments_.poll(now_us);
}

void Player::button(int64_t now_us) {
  if (playing()) {
    stop();
    return;
  }
  for (int i = 1; i <= kSetlistSlots; ++i) {  // the next stored song after the last one
    int slot = (slot_ + i + kSetlistSlots) % kSetlistSlots;
    if (store_.has(slot)) {
      request_play(slot, now_us);  // refused under an emergency stop, or finding the bottles
      return;
    }
  }
}

void Player::stop() {
  state_ = State::Idle;
  have_next_ = false;
  instruments_.cancel();  // a stored song, or what the Hub has queued: the rig goes quiet
}

void Player::ack(int64_t seq, Refusal why) {
  char status[kMaxAckStatus];
  std::snprintf(status, sizeof status, why == Refusal::None ? "%s" : "error: %s",
                refusal_text(why));
  instruments_.ack(seq, status);
}

}  // namespace duet
