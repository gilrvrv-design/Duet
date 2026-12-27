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
    row.append(input, el("b", "", words.label), Object.assign(el("small", "", has ? words.what : PIANISTS[pianist].without?.[way] ?? words.without), { id: `what-${way}` }));
    return row;
  }));
}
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
  const [low, high] = KEYS.heard[hearing], every = low <= KEYS.piano.low && high >= KEYS.piano.high;
  $("piano").classList.toggle("by-profile", hearing === "hub");  // marks the keys learned
  for (const key of $("piano").children) {
    const m = Number(key.dataset.pitch);
    key.classList.toggle("unheard", m < low || m > high);
  }
  $("range").textContent = every ? "Every key is listened for; the lowest and highest are heard less well."
    : `Heard from ${nameOf(low)} to ${nameOf(high)}; the shaded keys are not heard.`;
}
