// The optional Orchestrator Lite for this rig (DUET_ORCHESTRATOR_LITE): its carriage instrument and
// keyboard, compiled in from the Hub's instrument files. A rig whose instruments are not
// compiled in does not build.
#pragma once
#include "duet_instrument_data.hpp"
#include "duet_orchestrator_lite.hpp"
#include "rig_instrument.h"

// `keyboard`: the piano as set up on the board (duet::piano_keyboard), kept as long as
// the Orchestrator Lite.
inline duet::OrchestratorLite rig_orchestrator(duet::Player& player,
                                               const duet::KeyboardInstrument& keyboard) {
  return duet::OrchestratorLite(player, RIG_INSTRUMENT, keyboard);
}
