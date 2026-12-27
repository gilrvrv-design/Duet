// The Microphone page's ways to hear the piano: which there are, the one tried, the one saved.
// The ways to hear the piano, one a row; the one this board does not have says why.
function drawWays() {
  $("ways").replaceChildren(...Object.entries(HEARINGS).map(([way, words]) => {
    const has = inputs.hearings.includes(way), row = el("label"), input = el("input");
    Object.assign(input, { type: "radio", name: "way", value: way, disabled: !has, checked: way === hearing });
    input.onchange = () => {
      hearing = way;
      offerWay();
      offerSaving();
    };
    row.append(input, el("b", "", `${words.label} · ${keysOf(way)}`), Object.assign(el("small", "", has ? words.what : PIANISTS[pianist].without?.[way] ?? words.without), { id: `what-${way}` }));
    return row;
  }));
}
// The keys a way hears, in words; and whether they are all of the piano's.
const hearsAll = (way) => KEYS.heard[way][0] <= KEYS.piano.low && KEYS.heard[way][1] >= KEYS.piano.high;
const keysOf = (way) => hearsAll(way) ? `all ${KEYS.piano.high - KEYS.piano.low + 1} keys`
  : `${KEYS.heard[way].map(nameOf).join(" to ")}${way === "hub" ? ", and the keys learned" : ""}`;
// whether the way chosen listens for a key: with a piano's profile, a learned key wherever it is
const listenedFor = (pitch) => (pitch >= KEYS.heard[hearing][0] && pitch <= KEYS.heard[hearing][1])
  || (hearing === "hub" && learnedKeys.includes(pitch));
// The way the Play page uses: the one saved, not the one tried. Of a real piano's rig, what
// it comes to there; else as saved.
function offerSaving() {
  const saved = kept.get(HEARING_KEPT, null), used = pianist === "real" ? defaultHearing(inputs) : saved;
  $("save").disabled = saved === hearing;
  $("saved").textContent = `The Play page uses: ${used === null ? "the Hub's own setting" : HEARINGS[used].label}.`;
}
$("save").onclick = () => {
  if (kept.set(HEARING_KEPT, hearing)) offerSaving();
  else $("saved").textContent = "Not saved: this browser keeps nothing (a private window, or its storage is off).";
};
// what goes with the way chosen: the keys it hears, and learning the keyboard, if it can
function offerWay() {
  const profile = hearing === "hub";
  $("piano").classList.toggle("by-profile", profile);  // marks the keys learned
  for (const key of $("piano").children) key.classList.toggle("unheard", !listenedFor(Number(key.dataset.pitch)));
  $("range").textContent = profile ? `Keys not learned are heard as a typical piano's: ${KEYS.heard.hub.map(nameOf).join(" to ")}.`
    : hearsAll(hearing) ? "Every key is listened for; the lowest and highest are heard less well."
    : `This method hears ${keysOf(hearing)}.${others()}`;
}
// where to turn for the keys the way chosen does not hear: the ways here that hear them all
function others() {
  const all = inputs.hearings.filter(hearsAll).map((way) => HEARINGS[way].label);
  return all.length ? ` For the other keys, choose ${all.join(" or ")}.` : "";
}
