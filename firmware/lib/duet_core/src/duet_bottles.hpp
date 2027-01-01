// Where the bottles stand, as the rig itself finds them: the carriage runs the length of
// the rail and back with its distance sensor looking up, and each bottle's place is the
// middle of where the sensor sees it. A person starts it from the rig's page and saves what
// was found (/api/bottles, docs/device-api.md); from then on the rig plays by those places
// in place of the instrument file's.
#pragma once
#include <cstddef>
#include <cstdint>
#include <optional>

#include "duet_instrument_table.hpp"

namespace duet {

constexpr size_t kMaxBottles = 16;  // more than any rig's rail holds

// The bottles' middles, in carriage steps, from the home end on. None: none found.
struct BottlePlaces {
  int32_t count = 0;
  int32_t steps[kMaxBottles] = {};
};

// A carriage instrument whose bottles can be moved to where they were found.
struct PlacedCarriage {
  constexpr explicit PlacedCarriage(const CarriageInstrument& as_filed) { become(as_filed); }
  PlacedCarriage(const PlacedCarriage&) = delete;  // its instrument points to its notes
  PlacedCarriage& operator=(const PlacedCarriage&) = delete;

  // The bottles where the file has them.
  constexpr void become(const CarriageInstrument& as_filed) {
    instrument = as_filed;
    instrument.notes = notes;
    filed = static_cast<int32_t>(as_filed.note_count);
    for (size_t i = 0; i < as_filed.note_count; ++i) notes[i] = as_filed.notes[i];
  }

  // The lowest note is the bottle nearest home; fewer bottles than the file has are its
  // lowest notes, and the instrument has no more. No places, or more than the file has
  // notes (saved for another instrument), leave them where the file has them.
  void place(const BottlePlaces& places) {
    if (places.count < 1 || places.count > filed) return;
    instrument.note_count = static_cast<size_t>(places.count);
    for (size_t i = 0; i < instrument.note_count; ++i) notes[i].steps = places.steps[i];
  }

  CarriageNote notes[kMaxBottles] = {};
  CarriageInstrument instrument{};
  int32_t filed = 0;  // how many notes the file has
};

// One run along the rail: the middle of each bottle the sensor passes, in that order. Two
// readings in a row must agree before it counts as over a bottle, or off one, so a stray
// reading changes nothing.
class RailPass {
 public:
  void reading(bool near, int32_t at);
  int32_t passed() const { return seen_.count; }
  BottlePlaces end(int32_t at);  // at the rail's end, where a bottle still seen ends too

 private:
  void pass(int32_t until);  // a bottle, seen from from_ until there

  BottlePlaces seen_;
  bool over_ = false, last_near_ = false;
  int32_t last_at_ = 0, from_ = 0;
};

// Finding the bottles: out along the rail and back, once homed. It turns back as soon as it
// has passed as many as are wanted, so the carriage goes no further than it must; the rail's
// far end is where it turns if it has seen fewer. A reading is a
// little old by the time it is taken, which puts a bottle too far along on the way out and
// too near on the way back: its place is the middle of the two. The carriage and striker
// drive it (CarriageStriker): what it says of itself is for the page.
class BottleFinder {
 public:
  enum class State { Idle, Finding, Found, Failed };

  void start(int32_t wanted);  // how many stand there; the carriage is homing first
  void reading(bool near, int32_t at);
  bool passed_all() const { return leg_ == Leg::Out && pass_.passed() >= wanted_; }
  // The carriage stands still, or has passed them all, `at` there: where to go next, or nothing at the end.
  std::optional<int32_t> arrived(int32_t at, int32_t rail_end);
  void stopped(const char* why);  // before its end, if it is under way

  bool finding() const { return state_ == State::Finding; }
  State state() const { return state_; }
  int32_t wanted() const { return wanted_; }
  const char* why() const { return why_; }  // it failed, in words; empty otherwise
  const BottlePlaces& found() const { return found_; }  // none until State::Found

 private:
  enum class Leg { Homing, Out, Back };

  void conclude(const BottlePlaces& back);  // out_ and back made one, if they agree

  State state_ = State::Idle;
  Leg leg_ = Leg::Homing;
  const char* why_ = "";
  int32_t wanted_ = 0;
  int32_t turned_at_ = 0;  // on the way out: what lies further on is not looked at again
  RailPass pass_;
  BottlePlaces out_, found_;
};

}  // namespace duet
