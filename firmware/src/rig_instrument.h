// The instrument the rig's carriage plays, compiled in from the Hub's instrument files: for
// the Orchestrator Lite and the rig's ears, and what the rig says of its carriage. A rig
// whose instrument is not compiled in does not build.
#pragma once
#include "duet_bottles.hpp"
#include "duet_instrument_data.hpp"

constexpr const char* PROFILE_ID = "bottles-v1";

constexpr int kRigRobot = duet::instrument_index(duet::kCarriageInstruments, PROFILE_ID);
static_assert(kRigRobot >= 0, "the rig's carriage instrument is not compiled in");

// DUET_BENCH_CARRIAGE (env:esp32-bench): the bench's motor in full steps, as fast as its
// sketches drive it (firmware/tools/bottle_song_10: 500 steps/s, and a gentler start than
// theirs); the file's speeds are only the firmware's limits. Such a build gives the Hub
// its numbers (describe), and songs are fitted to them.
#ifdef DUET_BENCH_CARRIAGE
constexpr duet::CarriageInstrument as_built(duet::CarriageInstrument carriage) {
  carriage.v_max_mm_s = 100.0;
  carriage.a_max_mm_s2 = 800.0;
  carriage.v_max_json = "100.0";
  carriage.a_max_json = "800.0";
  return carriage;
}
constexpr bool SAYS_ITS_CARRIAGE = true;
#else
constexpr duet::CarriageInstrument as_built(const duet::CarriageInstrument& carriage) { return carriage; }
constexpr bool SAYS_ITS_CARRIAGE = false;  // the Hub's file holds
#endif

// Its bottles are where the file has them until the rig has found them
// (rig_carriage.place, at power-on).
inline duet::PlacedCarriage rig_carriage{as_built(duet::kCarriageInstruments[kRigRobot])};
constexpr const duet::CarriageInstrument& RIG_INSTRUMENT = rig_carriage.instrument;
constexpr const duet::CarriageInstrument* SAID_OF_CARRIAGE =
    SAYS_ITS_CARRIAGE ? &RIG_INSTRUMENT : nullptr;
