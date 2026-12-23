// What names the notes in the sound of a board's microphone: each way in words (the site
// says which it has for a board, GET /v1/live/inputs), and the one chosen as the default
// on the Microphone page, kept in this browser (kept.js), which practices then use. Shared
// by that page and the Play page (duet.studio.api.routes.play.hearing_js).
const HEARINGS = {
  rig: { label: "On the rig", by: "named on the rig", what: "The board listens to itself and sends only the notes.", without: "a rig linked to the website has too little memory left to listen." },
  hub: { label: "On the website", by: "named on the website", what: "The same method as on the rig, run on the website; it uses a learned keyboard." },
  "basic-pitch": { label: "Basic Pitch (trial)", by: "named by Basic Pitch", what: "Spotify's note model, run on the website: every key, with nothing to learn.", without: "not installed on this site." },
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
