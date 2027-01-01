#include "duet_carriage_plan.hpp"

#include <algorithm>
#include <cmath>

#include "duet_pymath.hpp"

// The doubles must come out the same as the Hub's to the last bit (it plans by the same
// numbers when no rig has told it its own), so every expression keeps Python's operations
// in Python's order.
namespace duet {
namespace {

int64_t whole_us(double ms) { return py_round(ms * 1000); }
int32_t whole_ms(double s) { return static_cast<int32_t>(std::ceil(s * 1000)); }

// Rounded up, so that a strike is never a microsecond ahead of the carriage.
int64_t move_us(const CarriageInstrument& plays, int32_t from, int32_t to) {
  return static_cast<int64_t>(std::ceil(move_s(plays, from, to) * 1000000));
}

// When the strike of a ring_at is to fire: its bottle sounds a little later.
int64_t fires_at(const Command& note, const CarriageInstrument& plays) {
  return note.t_us - whole_us(plays.latency_ms);
}

}  // namespace

double move_s(const CarriageInstrument& plays, int32_t from_steps, int32_t to_steps) {
  if (from_steps == to_steps) return 0.0;
  double distance = std::fabs((to_steps - from_steps) / plays.steps_per_mm);
  double v = plays.v_max_mm_s, a = plays.a_max_mm_s2;
  double travel =
      distance <= std::pow(v, 2) / a ? 2.0 * std::sqrt(distance / a) : distance / v + v / a;
  return travel + plays.settle_ms / 1000;
}

int32_t pulse_us(const CarriageInstrument& plays, uint8_t vel) {
  int32_t low = plays.pulse_min_us, high = plays.pulse_max_us;
  return static_cast<int32_t>(
      py_round(low + static_cast<double>((high - low) * (vel - 1)) / 126));
}

int32_t jump_ms(const CarriageInstrument& plays, size_t from, size_t to) {
  double move = move_s(plays, plays.notes[from].steps, plays.notes[to].steps);
  return whole_ms(std::max(plays.recovery_ms / 1000, plays.pulse_max_us / 1000000.0 + move));
}

int32_t home_ms(const CarriageInstrument& plays, size_t to) {
  return whole_ms(move_s(plays, 0, plays.notes[to].steps) + plays.latency_ms / 1000);
}

const CarriageNote* bottle_of(const CarriageInstrument& plays, uint8_t pitch) {
  for (size_t i = 0; i < plays.note_count; ++i)
    if (plays.notes[i].midi == pitch) return &plays.notes[i];
  return nullptr;
}

int64_t longest_jump_us(const CarriageInstrument& plays) {
  int32_t longest = 0;
  for (size_t to = 0; to < plays.note_count; ++to) {
    longest = std::max(longest, home_ms(plays, to));
    for (size_t from = 0; from < plays.note_count; ++from)
      longest = std::max(longest, jump_ms(plays, from, to));
  }
  return longest * int64_t{1000};
}

void CarriagePlan::start_from_home() { *this = CarriagePlan{}; }

void CarriagePlan::start_anew(int32_t at) {
  start_from_home();
  at_ = at;
  there_ = false;
}

size_t CarriagePlan::commands_for(const Command& note, const CarriageInstrument& plays,
                                  int64_t now_us, Command (&out)[kMostCommands]) {
  size_t n = 0;
  const int32_t to = bottle_of(plays, note.pitch)->steps;
  if (to != at_ || !there_) {
    const int64_t takes = move_us(plays, at_, to);
    const int64_t leave =
        note.type == Type::ReadyAt ? note.t_us : fires_at(note, plays) - takes;
    Command& move = out[n++] = note;
    move.type = Type::MoveAt;
    move.t_us = std::max({leave, free_us_, now_us});
    move.target_steps = to;
    move.v_max_mm_s = static_cast<float>(plays.v_max_mm_s);
    move.a_max_mm_s2 = static_cast<float>(plays.a_max_mm_s2);
    free_us_ = move.t_us + takes;
    at_ = to;
    there_ = true;
  }
  if (note.type == Type::ReadyAt) return n;
  Command& strike = out[n++] = note;
  strike.type = Type::StrikeAt;
  strike.t_us = std::max({fires_at(note, plays), free_us_, strikes_us_, now_us});
  behind_us_ = strike.t_us - fires_at(note, plays);
  strike.pulse_us = pulse_us(plays, note.vel);
  free_us_ = strike.t_us + strike.pulse_us;
  strikes_us_ = strike.t_us + whole_us(plays.recovery_ms);
  return n;
}

}  // namespace duet
