#include "duet_midi_planner.hpp"

#include "duet_json.hpp"
#include "duet_midi.hpp"
#include "duet_planner.hpp"

namespace duet {

namespace {

// The planned commands go straight into the song being stored, one at a time.
struct IntoSong : SongSink {
  explicit IntoSong(Player& player) : player(player) {}
  void line(const char* json) override { player.song_line(json); }
  Player& player;
};

}  // namespace

Response MidiPlanner::plan_midi(const std::vector<uint8_t>& midi, const std::string& title,
                                int slot) {
  MidiScore score;
  std::string why;
  if (!read_midi(midi.data(), midi.size(), score, why)) return refused(400, why);
  if (Refusal busy = player_.begin_song(slot, title); busy != Refusal::None) return refused(busy);
  IntoSong into(player_);
  if (!plan_song(score, robot_, keyboard_, player_.identity().channels, into, why)) {
    player_.abort_song();
    return refused(422, why);  // the Hub refuses the same score (SONG_INVALID)
  }
  Refusal failed = player_.end_song();
  if (failed == Refusal::BadLine)  // the planner made a line the device refuses: a bug
    return refused(500, "the planner made a song line the rig refuses");
  if (failed != Refusal::None) return refused(failed);
  std::string body = "{\"ok\":true,\"warnings\":[";
  for (size_t i = 0; i < score.warnings.size(); ++i)
    body += (i ? "," : "") + json_string(score.warnings[i]);
  return {200, body + "]}"};
}

}  // namespace duet
