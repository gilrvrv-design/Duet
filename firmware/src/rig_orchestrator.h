// The optional Orchestrator Lite for this rig (DUET_ORCHESTRATOR_LITE): its carriage instrument and
// keyboard, compiled in from the Hub's instrument files. A rig whose instruments are not
// compiled in does not build.
#pragma once
#include "duet_instrument_data.hpp"
#include "duet_orchestrator_lite.hpp"
#include "rig_instrument.h"

constexpr int kRigKeyboard = duet::instrument_index(duet::kKeyboardInstruments, KEYBOARD_ID);
static_assert(kRigKeyboard >= 0, "the rig's keyboard is not compiled in");

inline duet::OrchestratorLite rig_orchestrator(duet::Player& player) {
  return duet::OrchestratorLite(player, RIG_INSTRUMENT,
                           duet::kKeyboardInstruments[kRigKeyboard]);
}
