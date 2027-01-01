#include "duet_instruments.hpp"

#include <cstdio>
#include <string>

namespace duet {

Instruments::Instruments(Hal& hal, Sink& sink, Channels channels, Config config)
    : sink_(sink), channels_(channels), cfg_(config), carriage_(hal, *this, cfg_), strip_(hal, cfg_.piano),
      midi_(hal), mic_(hal, *this, *this), mic_channel_(channels.first(ChannelKind::Microphone)),
      by_kind_{&carriage_, &strip_, &midi_} {
  // Stopped in this order: the carriage and striker first, then the piano's notes, then
  // the lights. An instrument the board lacks is never driven.
  for (ChannelKind kind : {ChannelKind::CarriageStriker, ChannelKind::MidiOut, ChannelKind::LedStrip})
    if (channels_.any(kind)) present_[present_count_++] = &for_kind(kind);
}

void Instruments::ack(int64_t seq, const char* status) {
  acks_.record(seq, status);
  char buf[kMaxMessage + 1];
  write_ack(buf, sizeof buf, seq, status);
  sink_.send(buf);
}

void Instruments::fault(const char* code, const char* detail) {
  char buf[kMaxMessage + 1];
  write_fault(buf, sizeof buf, code, detail);
  sink_.send(buf);
  ++stats_.faults;
}

void Instruments::report() {
  char buf[kMaxMessage + 1];
  write_telemetry(buf, sizeof buf, carriage_.homed(), carriage_.position(), queue_.size());
  sink_.send(buf);
}

void Instruments::on_oversize(int64_t now_us) {
  last_message_us_ = now_us;
  ack(0, "error: message too long");  // the seq is unknown: the frame was cut
}

void Instruments::on_message(const char* json, int64_t now_us) {
  Command c;
  if (!parse(json, c)) {
    last_message_us_ = now_us;
    ack(c.seq, "error: cannot parse");
    return;
  }
  on_command(c, now_us);
}

void Instruments::on_command(const Command& c, int64_t now_us) {
  last_message_us_ = now_us;
  if (answered_always(c, now_us)) return;
  if (estopped_) return ack(c.seq, "error: emergency stop");
  if (c.type == Type::Home) return on_home(c, now_us);
  // Plan, play and stop are handled by duet::Player, not here.
  if (!c.timed()) return ack(c.seq, "error: not supported");
  admit_timed(c, now_us);
}

bool Instruments::answered_always(const Command& c, int64_t now_us) {
  switch (c.type) {
    case Type::Heartbeat:
      return true;  // last_message_us_ is already updated
    case Type::TimePing:
      pong(c, now_us);
      return true;
    case Type::Estop:
      estop();
      ack(c.seq, "ok");
      return true;
    case Type::Listen:  // hearing is safe, even after an emergency stop
    case Type::Expect:
    case Type::Bottle:
      hear(c);
      return true;
    default:
      return false;
  }
}

void Instruments::pong(const Command& ping, int64_t now_us) {
  char buf[kMaxMessage + 1];
  write_pong(buf, sizeof buf, ping.seq, ping.t1, now_us, now_us);
  sink_.send(buf);
}

void Instruments::on_home(const Command& c, int64_t now_us) {
  if (!channels_.any(ChannelKind::CarriageStriker)) return ack(c.seq, "error: no such channel");
  ack(c.seq, "ok");
  start_homing(now_us);
}

void Instruments::admit_timed(const Command& c, int64_t now_us) {
  if (!channels_.has(c.ch, c.channel_kind())) {
    ack(c.seq, "error: no such channel");
    return;
  }
  // A plan made for another strip would light the wrong keys.
  if (const char* why = for_kind(c.channel_kind()).refuses(c, channels_.items[c.ch])) {
    refuse(c.seq, why);
    return;
  }
  if (!queue(c, now_us)) {
    ack(c.seq, "error: queue full");
    return;
  }
  ack(c.seq, "ok");
}

void Instruments::hear(const Command& c) {
  if (!channels_.has(c.ch, ChannelKind::Microphone)) {
    ack(c.seq, "error: no such channel");
    return;
  }
  const char* why = c.type == Type::Listen   ? listen(c)
                    : c.type == Type::Expect ? mic_.expect(c.pitches, c.pitch_count, c.t_us)
                                             : mic_.bottle_sounds(c.t_us, c.pitch);
  if (why) refuse(c.seq, why);
  else ack(c.seq, "ok");
}

const char* Instruments::listen(const Command& c) {
  if (c.on && c.sound && !sink_.carries_sound()) return "the sound needs a WebSocket";
  return mic_.listen(c.on, c.sound, channels_.items[c.ch]);
}

void Instruments::refuse(int64_t seq, const char* why) {
  char status[kMaxAckStatus];
  std::snprintf(status, sizeof status, "error: %s", why);
  ack(seq, status);
}

void Instruments::heard(const Heard& note) {
  char buf[kMaxMessage + 1];
  write_heard(buf, sizeof buf, mic_channel_, note.t_us, note.pitch, note.vel, note.expected);
  sink_.send(buf);
}

void Instruments::sound(const int16_t* samples, size_t n, int64_t first_us) {
  char buf[kSoundMessage + 1];
  write_sound(buf, sizeof buf, mic_channel_, first_us, samples, n);
  sink_.send_sound(buf);
}

void Instruments::start_homing(int64_t now_us) {
  empty_queue();  // with it, the note-offs of the notes sounding: silence them instead
  carriage_plan_.start_from_home();
  if (midi_.busy()) midi_.quiet();
  if (channels_.any(ChannelKind::CarriageStriker)) carriage_.start_homing(now_us);
}

std::string Instruments::refusal(const Command& c) const {
  if (!c.timed()) return "not a timed command";
  ChannelKind kind = c.channel_kind();
  if (!channels_.has(c.ch, kind))
    return std::string("no ") + kind_words(kind) + " on channel " + std::to_string(c.ch);
  return for_kind(kind).refusal(c, channels_.items[c.ch]);
}

bool Instruments::submit(const Command& c, int64_t now_us) {
  return !estopped_ && accepts(c) && queue(c, now_us);
}

bool Instruments::has_room(const Command& c) const {
  // one that waits is in the queue once, and leaves room for what it will ask for
  const size_t taken = queue_.size() + waiting_ * (CarriagePlan::kMostCommands - 1);
  return taken + (c.bottle_note() ? CarriagePlan::kMostCommands : 1) <= kQueueSize;
}

bool Instruments::queue(const Command& c, int64_t now_us) {
  if (!has_room(c)) return false;
  if (!c.bottle_note()) return queue_.push(c);
  if (waiting_ > 0 || carriage_.getting_ready()) {
    ++waiting_;
    return queue_.push(c);
  }
  plan(c, now_us);
  return true;
}

void Instruments::plan(const Command& c, int64_t now_us) {
  Command asked[CarriagePlan::kMostCommands];
  const size_t n = carriage_plan_.commands_for(c, *channels_.items[c.ch].plays, now_us, asked);
  for (size_t i = 0; i < n; ++i) queue_.push(asked[i]);
  if (c.type == Type::RingAt && behind_us() > cfg_.late_tolerance_us) ++stats_.late;
}

void Instruments::plan_waiting(int64_t now_us) {
  Command note;
  for (; waiting_ > 0; --waiting_) {
    queue_.take_earliest_sent([](const Command& c) { return c.bottle_note(); }, note);
    plan(note, now_us);
  }
}

void Instruments::empty_queue() {
  queue_.clear();
  waiting_ = 0;
}

void Instruments::forget_queued() {
  empty_queue();
  carriage_plan_.start_anew(carriage_.position());
}

void Instruments::find_bottles(int32_t wanted, int64_t now_us) {
  carriage_plan_.start_from_home();
  carriage_.find_bottles(wanted, now_us);
}

bool Instruments::at_rest() const {
  if (!queue_.empty()) return false;
  for (size_t i = 0; i < present_count_; ++i)
    if (!present_[i]->at_rest()) return false;
  return true;
}

void Instruments::quiet() {
  for (size_t i = 0; i < present_count_; ++i) present_[i]->quiet();
  forget_queued();
}

void Instruments::halt(const char* code, const char* detail) {
  quiet();  // first: the hardware stops before anything is sent
  for (size_t i = 0; i < present_count_; ++i) present_[i]->distrust();
  fault(code, detail);
  report();
}

void Instruments::cancel() {
  for (size_t i = 0; i < present_count_; ++i) present_[i]->cancel();
  forget_queued();
}

void Instruments::estop() {
  estopped_ = true;  // latched until power cycle: safety first
  quiet();
}

void Instruments::keepalive(int64_t now_us) { last_message_us_ = now_us; }

void Instruments::poll(int64_t now_us) {
  play(now_us);
  // Sound goes only to a Hub that is there: one silent past the watchdog hears no more.
  if (now_us - last_message_us_ > cfg_.watchdog_us) mic_.stop();
  mic_.poll();  // after what is due, which must not wait behind the ears' work
}

void Instruments::play(int64_t now_us) {
  for (size_t i = 0; i < present_count_; ++i) present_[i]->poll(now_us);
  if (estopped_) return;
  // While an instrument gets ready (the carriage homing, bounded by its own timeout, with
  // the Hub quietly waiting for it), nothing runs: homing silenced every note first.
  for (size_t i = 0; i < present_count_; ++i)
    if (present_[i]->check(now_us) == Readiness::Wait) return;
  bool busy = false;
  for (size_t i = 0; i < present_count_; ++i) busy = busy || present_[i]->busy();
  if (busy && now_us - last_message_us_ > cfg_.watchdog_us) {
    halt("WATCHDOG", "hub silent while playing");
    return;
  }
  plan_waiting(now_us);
  while (!queue_.empty() && queue_.top().t_us <= now_us) {
    Command c = queue_.pop();
    if (c.t_us < now_us - cfg_.late_tolerance_us) ++stats_.late;  // any t_us: no overflow
    ++stats_.executed;
    if (c.type == Type::StrikeAt) mic_.bottle_struck(c.t_us, carriage_.position());
    for_kind(c.channel_kind()).run(c, now_us);
  }
}

}  // namespace duet
