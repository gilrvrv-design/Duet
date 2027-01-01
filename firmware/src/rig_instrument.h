// The instrument the rig's carriage plays, compiled in from the Hub's instrument files: for
// what the carriage plays and how (the Hub asks it: describe), the Orchestrator Lite and the
// rig's ears. A rig whose instrument is not compiled in does not build.
#pragma once
#include "duet_bottles.hpp"
#include "duet_instrument_data.hpp"

constexpr const char* PROFILE_ID = "bottles-v1";

constexpr int kRigRobot = duet::instrument_index(duet::kCarriageInstruments, PROFILE_ID);
static_assert(kRigRobot >= 0, "the rig's carriage instrument is not compiled in");

// DUET_BENCH_CARRIAGE (env:esp32-bench): the bench's motor in full steps, as fast as its
// sketches drive it (firmware/tools/bottle_song_10: 500 steps/s, and a gentler start than
// theirs), where the file has the motor's with microsteps.
#ifdef DUET_BENCH_CARRIAGE
constexpr duet::CarriageInstrument as_built(duet::CarriageInstrument carriage) {
  carriage.v_max_mm_s = 100.0;
  carriage.a_max_mm_s2 = 800.0;
  return carriage;
}
#else
constexpr duet::CarriageInstrument as_built(const duet::CarriageInstrument& carriage) { return carriage; }
#endif

// Its bottles are where the file has them until the rig has found them
// (rig_carriage.place, at power-on).
inline duet::PlacedCarriage rig_carriage{as_built(duet::kCarriageInstruments[kRigRobot])};
constexpr const duet::CarriageInstrument& RIG_INSTRUMENT = rig_carriage.instrument;

// A simulated rig may play another carriage instrument, such as the virtual xylophone: the
// one with this id, before anything else is made. False: none is compiled in.
inline bool play_as(const char* id) {
  const int found = duet::instrument_index(duet::kCarriageInstruments, id);
  if (found >= 0) rig_carriage.become(duet::kCarriageInstruments[found]);
  return found >= 0;
}
