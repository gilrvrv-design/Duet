// The optional planner module, installed in the device API (Api::install_planner) by a
// board built with DUET_PLANNER: an uploaded MIDI file read (duet_midi.hpp), planned
// (duet_planner.hpp) and stored as a song, with no server.
#pragma once
#include "duet_api.hpp"
#include "duet_player.hpp"
#include "duet_instrument_table.hpp"

namespace duet {

class MidiPlanner : public Planner {
 public:
  MidiPlanner(Player& player, const CarriageInstrument& robot, const KeyboardInstrument& keyboard)
      : player_(player), robot_(robot), keyboard_(keyboard) {}

  Response plan_midi(const std::vector<uint8_t>& midi, const std::string& title,
                     int slot) override;

 private:
  Player& player_;
  const CarriageInstrument& robot_;
  const KeyboardInstrument& keyboard_;
};

}  // namespace duet
