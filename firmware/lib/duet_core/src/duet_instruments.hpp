// The rig's instruments, as one scheduler (docs/design/components.md; spec §5.10, FR-D6):
// it reads the Hub's commands, answers each, queues the timed ones and gives each to its
// instrument (the carriage and striker, the LED strip, MIDI out: duet_instrument.hpp)
// when its time comes. The rules for the whole rig are here: the e-stop latch, and the
// watchdog that stops what is moving or sounding when the Hub falls silent. Each
// instrument keeps its own hardware safe.
#pragma once
#include <cstddef>
#include <cstdint>
#include <string>

#include "duet_acks.hpp"
#include "duet_carriage_plan.hpp"
#include "duet_carriage_striker.hpp"
#include "duet_config.hpp"
#include "duet_hal.hpp"
#include "duet_instrument.hpp"
#include "duet_led_strip.hpp"
#include "duet_microphone.hpp"
#include "duet_midi_out.hpp"
#include "duet_protocol.hpp"
#include "duet_queue.hpp"

namespace duet {

// About 1 s of a dense piece: the Hub and stored plans send half a second ahead
// (LOOKAHEAD_US, kPlayLookaheadUs). Each slot is a Command, so a longer queue takes RAM
// the piano board needs for its ears and an encrypted link.
constexpr size_t kQueueSize = 256;

// Where replies (acks, pongs, faults, notes heard) go: a WebSocket, a serial port or a
// test buffer.
class Sink {
 public:
  virtual ~Sink() = default;
  virtual void send(const char* json) = 0;
  // The microphone's sound, when the Hub hears it itself: many messages a second, for
  // a link fast enough (a WebSocket; not a serial mirror of it).
  virtual void send_sound(const char* json) { send(json); }
  // A Hub is there to be sent the sound (`listen` with `sound` is refused otherwise).
  virtual bool carries_sound() const { return true; }
};

struct Stats {  // for the conformance CLI (tests/conformance/test_firmware.py)
  uint32_t executed = 0;
  // run later than Config::late_tolerance_us after their time, or, a bottle's note, planned
  // to sound that late: the carriage cannot be there sooner
  uint32_t late = 0;
  uint32_t faults = 0;
};

class Instruments : private Reporter, private HeardSink, private SoundSink {
 public:
  // ``channels``: what the board drives (board.h); timed commands must name one of them,
  // and each of its instruments is driven through ``hal``.
  Instruments(Hal& hal, Sink& sink, Channels channels, Config config = Config{});
  Instruments(const Instruments&) = delete;  // its instruments report to it
  Instruments& operator=(const Instruments&) = delete;

  void on_message(const char* json, int64_t now_us);  // parses it, then on_command
  void on_command(const Command& c, int64_t now_us);  // a message already parsed
  // Call instead of on_message when a frame or line was longer than kMaxMessage.
  void on_oversize(int64_t now_us);
  const Config& config() const { return cfg_; }
  bool has(ChannelKind kind) const { return channels_.any(kind); }
  void set_piano(const PianoSetup& piano) {  // at power-on, saved
    cfg_.piano = piano;
    strip_.piano_changed();
  }
  // The calibration lights over `piano`'s keys (the saved setup, or one being tried),
  // and lights off again: only while nothing plays.
  void calibrate_lights(const PianoSetup& piano) { strip_.calibrate(piano); }
  void light_key(const PianoSetup& piano, int midi) { strip_.light_key(piano, midi); }
  void lights_off() { strip_.cancel(); }
  void poll(int64_t now_us);  // call as often as possible (every loop iteration)

  // For commands that come from the device itself (playing a stored song) instead of
  // the Hub. Every safety rule still applies once a command is queued.
  bool submit(const Command& c, int64_t now_us);  // queue a timed command; false if refused
  bool has_room(const Command& c) const;  // whether the queue has, for what a timed command asks
  // How long after its time the bottle planned last sounds.
  int64_t behind_us() const { return carriage_plan_.behind_us(); }
  // a timed command for one of the board's channels that its instrument can play
  bool accepts(const Command& c) const { return refusal(c).empty(); }
  // Why it is not, for the person who made the plan ("no LED strip on channel 1");
  // empty when it is.
  std::string refusal(const Command& c) const;
  void start_homing(int64_t now_us);
  // On a board with a distance sensor: the carriage finds where its bottles stand.
  bool finds_bottles() const { return has(ChannelKind::CarriageStriker) && cfg_.bottle_near_mm > 0; }
  void find_bottles(int32_t wanted, int64_t now_us);
  const BottleFinder& finder() const { return carriage_.finder(); }
  void cancel();  // quiet, LEDs off, homing abandoned: a stopped song or performance
  void estop();   // quiet, and latched until power-off: nothing more plays
  void keepalive(int64_t now_us);  // the device is its own conductor: no watchdog stop

  // A board with no carriage has nothing to home: it is always ready to play.
  bool homed() const { return !channels_.any(ChannelKind::CarriageStriker) || carriage_.homed(); }
  bool homing() const { return carriage_.homing(); }
  // Nothing queued and nothing running: no move, no homing, no solenoid pulse.
  bool at_rest() const;
  bool estopped() const { return estopped_; }
  size_t queued() const { return queue_.size(); }
  const Stats& stats() const { return stats_; }

  // Every acknowledgement goes through here, so a repeated command can be answered as
  // the first time (AckLog).
  void ack(int64_t seq, const char* status);
  const char* answered(int64_t seq) const { return acks_.find(seq); }
  // A Hub has connected: its seqs start again, and it has not asked to listen.
  void forget_answers() {
    acks_.forget();
    mic_.stop();
  }
  bool listening() const { return mic_.listening(); }
  // A board with a microphone wired gives the rig its ears (duet_hearing).
  void install_ears(Hearing& ears) { mic_.install_ears(ears); }
  // Tells the Hub what went wrong, and counts it (Stats::faults): every fault goes here.
  void fault(const char* code, const char* detail) override;

 private:
  void report() override;  // telemetry: homed, position, queue depth
  void halt(const char* code, const char* detail) override;  // also the watchdog's
  void quiet();  // nothing more queued; each instrument quiet
  void forget_queued();  // and where the notes queued would have taken the carriage
  bool queue(const Command& c, int64_t now_us);  // what `c` asks for; false if there is no room
  void plan(const Command& note, int64_t now_us);  // a bottle's: its move and strike, queued
  // The bottles' notes that came while the carriage got ready, in the order they came: only
  // then is it known from when it can leave for them.
  void plan_waiting(int64_t now_us);
  void empty_queue();
  // A message answered whatever the state, an emergency stop's too (a heartbeat, the
  // clock, the stop itself, hearing): true if `c` was one, and is answered.
  bool answered_always(const Command& c, int64_t now_us);
  void pong(const Command& ping, int64_t now_us);  // the clock's answer: now, as the device has it
  void on_home(const Command& c, int64_t now_us);  // acked and started, on a board with a carriage
  void admit_timed(const Command& c, int64_t now_us);  // queued and acked "ok", or refused saying why
  void hear(const Command& c);  // listen, expect, bottle: for the microphone
  const char* listen(const Command& c);  // why it cannot, or nullptr
  void refuse(int64_t seq, const char* why);  // an error acknowledgement, saying why
  void play(int64_t now_us);  // the instruments, and the commands that are due
  void heard(const Heard& note) override;  // to the Hub
  void sound(const int16_t* samples, size_t n, int64_t first_us) override;  // to the Hub
  Instrument& for_kind(ChannelKind kind) const { return *by_kind_[static_cast<size_t>(kind)]; }

  Sink& sink_;
  Channels channels_;
  Config cfg_;
  CarriageStriker carriage_;
  LedStrip strip_;
  MidiOut midi_;
  Microphone mic_;  // not an instrument: it plays nothing, it hears
  int mic_channel_ = -1;
  Instrument* by_kind_[kPlayedKinds];  // by ChannelKind: who plays a command for that kind
  Instrument* present_[kPlayedKinds] = {};  // the board's instruments, in the order they stop
  size_t present_count_ = 0;
  CarriagePlan carriage_plan_;
  CommandQueue<kQueueSize> queue_;
  size_t waiting_ = 0;  // of the queued: bottles' notes still to be planned (plan_waiting)
  bool estopped_ = false;
  int64_t last_message_us_ = 0;
  Stats stats_;
  AckLog acks_;
};

}  // namespace duet
