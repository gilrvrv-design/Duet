// The instrument the rig's carriage plays (PROFILE_ID), compiled in from the Hub's
// instrument files: for the Orchestrator Lite and the rig's ears. A rig whose instrument
// is not compiled in does not build.
#pragma once
#include "duet_instrument_data.hpp"
#include "rig.h"

constexpr int kRigRobot = duet::instrument_index(duet::kCarriageInstruments, PROFILE_ID);
static_assert(kRigRobot >= 0, "the rig's carriage instrument is not compiled in");
constexpr const duet::CarriageInstrument& RIG_INSTRUMENT = duet::kCarriageInstruments[kRigRobot];
