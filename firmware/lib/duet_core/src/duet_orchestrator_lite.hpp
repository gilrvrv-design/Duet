// The optional Orchestrator Lite, installed in the device API (Panel::install_orchestrator) by a
// board built with DUET_ORCHESTRATOR_LITE: an uploaded MIDI file read (duet_midi.hpp), planned
// (duet_plan.hpp) and stored in the setlist, with no server.
#pragma once
#include "duet_panel.hpp"
#include "duet_player.hpp"
#include "duet_instrument_table.hpp"

namespace duet {

class OrchestratorLite : public Orchestrator {
 public:
  OrchestratorLite(Player& player, const CarriageInstrument& robot,
                   const KeyboardInstrument& keyboard)
      : player_(player), robot_(robot), keyboard_(keyboard) {}

  Response plan_midi(const std::vector<uint8_t>& midi, const std::string& title,
                     int slot) override;

 private:
  Player& player_;
  const CarriageInstrument& robot_;
  const KeyboardInstrument& keyboard_;
};

}  // namespace duet
