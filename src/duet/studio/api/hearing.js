// How a board's microphone hears the piano: each way in words, in the order a page offers
// them (the site says which it has for a board, GET /v1/live/inputs), and the one chosen on
// the Microphone page, kept in this browser (kept.js), which practices then use. Shared by
// that page and the Play page (duet.studio.api.routes.play.hearing_js).
const HEARINGS = {
  "hub-typical": { label: "Standard: any piano", what: "Duet's own method. Expects each key to sound like a typical piano's." },
  hub: { label: "Standard: this piano's profile", what: "The same method, using how each key of this piano sounds." },
  "basic-pitch": { label: "Basic Pitch (trial)", what: "Spotify's note model. It listens for every key, with nothing to learn.", without: "Not on this Hub yet." },
  rig: { label: "On the rig", what: "The standard method, run on the rig itself.", without: "Not for a rig linked to a Hub on the internet: too little memory is left on it." },
};
const HEARING_KEPT = "duet.hearing";
const micInputs = (board) => {  // the site's inputs, for the board whose microphone hears
  const link = board.lights ?? board.link;
  return api(`/v1/live/inputs${link ? `?board=${encodeURIComponent(link)}` : ""}`);
};
function defaultHearing(inputs) {  // the one chosen, if the site has it for this board, else the site's own
  const chosen = kept.get(HEARING_KEPT, null);
  return inputs.hearings.includes(chosen) ? chosen : inputs.hearing;
}
