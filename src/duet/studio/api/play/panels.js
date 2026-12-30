// panels -------------------------------------------------------------------------------
// A card folded to one line, its heading and what is chosen in it: a press on the line
// opens it, and folds it again.
const folded = (card) => $(card).classList.contains("folded");
function foldCard(card, on) {
  $(card).classList.toggle("folded", on);
  $(card).querySelector(".change").setAttribute("aria-expanded", !on);
}
// The cards folded only by the viewer, each kept as last left; Song and Difficulty fold
// themselves once chosen (songs.js). The bottles' panel folds itself too while they are
// off: opened then, it is open only until they are on again.
const FOLDING = ["rig-stage", "score-card", "who-card", "how-card"];
const foldKey = (card) => `duet.play.folded.${card}`;
for (const card of FOLDING) {
  foldCard(card, kept.get(foldKey(card), false));
  $(card).querySelector(".change").onclick = () => {
    foldCard(card, !folded(card));
    if (card !== "rig-stage" || !alone()) kept.set(foldKey(card), folded(card));
  };
}
let bottlesOff = false;  // as the bottles' panel last showed them
function showBottles(words) {  // on its line, who plays them; folded as they go off, as last left as they come on
  $("bottles-sum").textContent = words;
  if (alone() !== bottlesOff) foldCard("rig-stage", alone() || kept.get(foldKey("rig-stage"), false));
  bottlesOff = alone();
}
