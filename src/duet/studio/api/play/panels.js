// panels -------------------------------------------------------------------------------
// A card folded to one line, its heading and what is chosen in it: a press on the line
// opens it, and folds it again.
const folded = (card) => $(card).classList.contains("folded");
function foldCard(card, on) {
  $(card).classList.toggle("folded", on);
  $(card).querySelector(".change").setAttribute("aria-expanded", !on);
}
// The cards folded only by the viewer, each kept as last left; Song and Difficulty fold
// themselves once chosen (songs.js).
const FOLDING = ["score-card", "who-card", "how-card"];
const foldKey = (card) => `duet.play.folded.${card}`;
for (const card of FOLDING) {
  foldCard(card, kept.get(foldKey(card), false));
  $(card).querySelector(".change").onclick = () => {
    foldCard(card, !folded(card));
    kept.set(foldKey(card), folded(card));
  };
}
