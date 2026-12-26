// the score ----------------------------------------------------------------------------
// The song as the rig plays it, as the practice planned it ({"planned"}: repaired for the
// rig, its notes from bar 1 beat 1), or before Start as one would plan it (POST
// /v1/live/planned, all to come): the bottles' part(s) above, the piano's below, each
// note a bar (x: time, y: pitch in its lane). The playhead is where the practice is in it,
// on the practice's clock (Practice: its timings, from a moment on it a score time and a
// rate, 0 while the rig waits for the pianist). The pianist's notes take their grade: from
// the keys heard as they are played, then the teacher's at the end.
const BEAT_PX = 30;  // the score's scale
// The score's left gutter (px): each lane's name stays in it as the score scrolls, and the
// rest is drawn right of it (from START at the song's count-in), so no name covers a word,
// a note or the playhead
const GUTTER = 72, START = GUTTER + 8;
const score = {
  planned: null,
  practised: false,  // planned by the practice shown, which moves the playhead; else before one
  notes: [], piano: [],  // every note; the pianist's, in the order the teacher grades them
  low: 0, high: 0, keysLow: 0, keysHigh: 0,  // each lane's pitches
  heldUntil: 0, shown: "",
  track: 0, left: 0,  // the score's width and how far along it is scrolled (px)
};
// a grade's colour token (and its count in the legend): the single place grades are coloured
const GRADE = { come: "come", hit: "hit", early: "near", late: "near", missed: "miss", wrong: "miss" };
// each piano key's latest grade, shown on the key a moment as it comes (its colour token):
// a key pressed in its note's early window, which the rig takes, shows early
const KEY_GRADE_MS = 1500;
const keyGrades = new Map();  // MIDI pitch -> { token, until }
function gradeKey(pitch, result) {
  keyGrades.set(pitch, { token: GRADE[result], until: performance.now() + KEY_GRADE_MS });
  setTimeout(wake, KEY_GRADE_MS);
  wake();
}
function keyGrade(m) {  // the colour token of key m's grade while it shows, or null
  const g = keyGrades.get(m);
  return g && g.until > performance.now() ? g.token : null;
}
function planScore(planned, practised) {
  const lane = (part) => (planned.parts[part].instrument.startsWith("piano") ? "piano" : "bottles");
  showKeys();  // the boards that answered may have changed the piano's
  Object.assign(score, { planned, practised });
  score.notes = planned.notes.map((n) => ({ ...n, lane: lane(n.part), grade: planned.parts[n.part].performer === "human" ? "come" : null }));
  score.piano = score.notes.filter((n) => n.grade).sort((a, b) => a.at_ms - b.at_ms || a.pitch - b.pitch);
  const span = (lane, more) => {
    const pitches = [...more, ...score.notes.filter((n) => n.lane === lane).map((n) => n.pitch)];
    let low = Math.min(...pitches), high = Math.max(...pitches);
    while (high - low < 7) { low -= 1; high += 1; }
    return [low, high];
  };
  [score.low, score.high] = span("bottles", stage.rig.bottles.map((b) => b.midi));
  [score.keysLow, score.keysHigh] = span("piano", [lo, hi]);  // at least the keys shown
  const listened = score.piano.length > 0;
  for (const el of $("score-legend").querySelectorAll("[data-grade]")) el.hidden = (el.dataset.grade === "rig") === listened;
  $("score-fit").textContent = fitWords(planned.fit);
  score.track = Math.ceil(pxOf(planned.bars * planned.bar_ms)) + 24;
  $("score-track").style.width = `${score.track}px`;
  $("score-scroll").scrollLeft = score.left = 0;
  countGrades();
  wake();
}
// How the pianist's part was fitted onto the piano's keys ({"planned"}'s fit), in words:
// "Moved down an octave, 3 notes in another octave, to fit C3–C5"; "" when it was played as written.
function fitWords(fit) {
  const notes = (n) => `${n} note${n === 1 ? "" : "s"}`;
  return fit.map((f) => {
    const octaves = Math.abs(f.octaves) === 1 ? "an octave" : `${Math.abs(f.octaves)} octaves`;
    const changes = [
      ...(f.octaves ? [`moved ${f.octaves > 0 ? "up" : "down"} ${octaves}`] : []),
      ...(f.folded ? [`${notes(f.folded)} in another octave`] : []),
      ...(f.dropped ? [`${notes(f.dropped)} dropped`] : []),
    ];
    const words = `${changes.join(", ")}${changes.length > 1 ? "," : ""} to fit ${f.keys[0]}–${f.keys[1]}.`;
    return fit.length > 1 ? `The ${f.part} part: ${words}` : words[0].toUpperCase() + words.slice(1);
  }).join(" ");
}
function clearScore() {
  Object.assign(score, { planned: null, practised: false, notes: [], piano: [], left: 0 });
  $("score-fit").textContent = "";
  keyGrades.clear();
  $("score-track").style.width = "";
  countGrades();
  wake();
}
// a new practice: the score shown, all to come again, until the practice's own plan comes
// (none shown when the song could not be planned: Start says why)
function freshScore() {
  keyGrades.clear();
  if (score.planned) planScore(score.planned, false);
}
function heardScore(data) {
  if (data.planned) planScore(data.planned, true);
  if (data.graded) {  // the teacher's, as soon as it can no longer change
    const note = score.notes[data.graded.note];
    note.grade = data.graded.result;
    note.gradedAt = performance.now();  // as it was heard: the 3D score throws sparks for it
    gradeKey(note.pitch, note.grade);
    countGrades();
  }
  if (data.practice?.grades) {  // the teacher's, at the end
    data.practice.grades.forEach((g, i) => { score.piano[i].grade = g.result; });
    countGrades();
  }
}
// where the practice is in the song (ms from bar 1 beat 1), or null before it is known
function scoreAt(now) {
  const t = Math.min(now, practice.until) - practice.zero;
  const from = practice.timings.findLast((s) => s.at_ms <= t) ?? practice.timings[0];
  if (!from) return null;
  const P = score.planned;
  return Math.max(-P.bar_ms, Math.min(P.bars * P.bar_ms, from.score_ms + (t - from.at_ms) * from.rate));
}
const pxOf = (ms) => START + (ms + score.planned.bar_ms) * BEAT_PX * score.planned.beats_per_bar / score.planned.bar_ms;  // the count-in bar first
function countGrades() {
  const counts = { come: 0, hit: 0, near: 0, miss: 0 };
  for (const n of score.piano) counts[GRADE[n.grade]]++;
  for (const [grade, count] of Object.entries({ come: counts.come, hit: counts.hit, near: counts.near, missed: counts.miss }))
    $("score-legend").querySelector(`[data-grade=${grade}] b`).textContent = count;
}
// whether the rig waits for the pianist at ``now``, as the practice's timings say: never
// once it ended (an entry shown after its end may be timed before it)
const waitsAt = (now) => now < practice.until && practice.timings.findLast((s) => s.at_ms <= now - practice.zero)?.rate === 0;
function showBar(at) {  // "bar N of M", and the score described for a screen reader
  const P = score.planned, waits = at !== null && waitsAt(performance.now());
  const where = !P ? "" : at === null ? `${P.bars} bars` : at < 0 ? "count-in" : `bar <b>${Math.min(P.bars, Math.floor(at / P.bar_ms) + 1)}</b> of ${P.bars}`;
  const shown = (waits ? "waits for the pianist · " : "") + where;
  if (shown === score.shown) return;
  score.shown = shown;
  $("score-bar").innerHTML = shown;
  $("score-bar").classList.toggle("waits", waits);
  const bottles = score.notes.filter((n) => n.lane === "bottles").length;
  $("score").setAttribute("aria-label", P
    ? `The score: ${count(bottles, "bottle note")}, ${count(score.notes.length - bottles, "piano note")}; ${$("score-bar").textContent}`
    : "The score: shown once a song is chosen");
}

function drawScore(now) {
  const [ctx, W, H] = fit($("score")), P = score.planned, at = score.practised ? scoreAt(now) : null;
  ctx.clearRect(0, 0, W, H);
  showBar(at);
  if (!P) {
    ctx.fillStyle = css.muted; ctx.font = "13px system-ui, sans-serif"; ctx.textAlign = "center";
    ctx.fillText("The score shows here once a song is chosen.", W / 2, H / 2, W - 24);
    return;
  }
  const view = { ctx, ...scoreView(now, at, W, H) };
  ctx.save(); ctx.beginPath(); ctx.rect(GUTTER, 0, W - GUTTER, H); ctx.clip();  // right of the gutter
  drawSections(view, P);
  drawBars(view, P);
  drawNotes(view, at);
  if (at !== null) drawPlayhead(view, at);
  ctx.restore();
  const words = scoreWords(view, P, (word) => {
    ctx.font = `${SCORE_FONT[word.kind]} system-ui, sans-serif`;
    return ctx.measureText(word.text).width + (word.kind === "lane" ? 2 * LANE_PAD : 0);
  });
  drawWords(ctx, words);
  marked($("score"), "words", JSON.stringify(wordBoxes(view, words, at)));
}
// The score across a view W × H, however it is drawn (here, or in 3D: score3d.js), scrolled
// to keep the playhead (at) in sight unless read by hand: where along it a moment is (X,
// px), the band over the bars, their foot, and the line between the lanes
function scoreView(now, at, W, H) {
  if (at !== null && now > score.heldUntil) {  // the playhead in view; as far as it scrolls, not read back
    score.left = Math.round(Math.max(0, Math.min(score.track - W, pxOf(at) - W * 0.3)));
    $("score-scroll").scrollLeft = score.left;
  }
  const left = score.left, band = score.planned.sections.length ? 34 : 18, bottom = H - 10;
  return { W, X: (ms) => pxOf(ms) - left, band, bottom, split: band + (bottom - band) * 0.42 };
}
// a note's box on the score (px; null when out of view), in its lane at its pitch
function noteBox(n, { W, X, band, bottom, split }) {
  const x = X(n.at_ms), w = Math.max(4, X(n.at_ms + n.dur_ms) - x - 2);
  if (x + w < GUTTER || x > W) return null;
  const lanes = { bottles: [band + 16, split - 6, score.low, score.high], piano: [split + 8, bottom - 4, score.keysLow, score.keysHigh] };
  const [top, foot, low, high] = lanes[n.lane], h = Math.max(3, Math.min(7, (foot - top) / (high - low + 1)));
  return { x, y: top + (foot - top - h) * (high - n.pitch) / (high - low), w, h };
}
// How a note looks with the playhead at ``at``: its colour token (the pianist's in their
// grade, the bottles', or a part the rig plays), faint while ahead and not yet graded, and
// whether it sounds now
function noteLook(n, at) {
  const ahead = at === null || n.at_ms > at;
  return {
    token: n.grade ? GRADE[n.grade] : n.lane === "bottles" ? "bot" : "played",
    faint: !n.grade && ahead,
    sounding: !ahead && at < n.at_ms + n.dur_ms,
  };
}
// The count-in bar (px across, from x0 to x1) and each section over its bars: its name,
// its pill from x0 to x1, its colour token and how strongly it shows (0 to 1)
function sectionsAcross({ X }, P) {
  return {
    countIn: { x0: X(-P.bar_ms), x1: X(0), name: "count-in" },
    sections: P.sections.map((s, i) => ({
      name: s.name, x0: X((s.bars[0] - 1) * P.bar_ms) + 1, x1: X(s.bars[1] * P.bar_ms) - 1,
      token: ["line", "bot", "line", "you"][i % 4], amount: i % 2 ? 0.2 : 0.7,
    })),
  };
}
const SECTION = { top: 4, high: 16 };  // a section's pill: its top and height (px)
// Each bar's line in view (px across) and its number (none for the line closing the
// last bar), and each of its beats after the first, a fainter line from BEAT_FROM under
// the band down
const BEAT_FROM = 14;
function barsAcross({ W, X }, P) {
  const bars = [], beats = [];
  for (let b = 0; b <= P.bars; b++) {
    const x = Math.round(X(b * P.bar_ms)) + 0.5;
    if (x < -40 || x > W + 40) continue;
    bars.push({ x, number: b < P.bars ? b + 1 : null });
    for (let beat = 1; beat < P.beats_per_bar && b < P.bars; beat++) beats.push(Math.round(X((b + beat / P.beats_per_bar) * P.bar_ms)));
  }
  return { bars, beats };
}
function drawSections(view, P) {  // the count-in bar shaded, then each section's pill over its bars
  const { ctx, band, bottom } = view, { countIn, sections } = sectionsAcross(view, P);
  ctx.fillStyle = css.line; ctx.globalAlpha = 0.45; ctx.fillRect(countIn.x0, band, countIn.x1 - countIn.x0, bottom - band); ctx.globalAlpha = 1;
  for (const { x0, x1, token, amount } of sections) {
    ctx.fillStyle = css[token]; ctx.globalAlpha = amount;
    ctx.beginPath(); ctx.roundRect(x0, SECTION.top, x1 - x0, SECTION.high, 4); ctx.fill(); ctx.globalAlpha = 1;
  }
}
function drawBars(view, P) {  // each bar's line, its beats faintly; the lanes' divide
  const { ctx, W, band, bottom, split } = view, { bars, beats } = barsAcross(view, P);
  ctx.fillStyle = css.line;
  for (const { x } of bars) ctx.fillRect(x - 0.5, band, 1, bottom - band);
  ctx.globalAlpha = 0.4;
  for (const x of beats) ctx.fillRect(x, band + BEAT_FROM, 1, bottom - band - BEAT_FROM);
  ctx.globalAlpha = 1;
  ctx.fillRect(0, Math.round(split), W, 1);
}
function drawNotes(view, at) {  // the bottles' sounding as they ring, the pianist's in their grades
  const { ctx } = view;
  for (const n of score.notes) {
    const box = noteBox(n, view);
    if (!box) continue;
    const { x, y, w, h } = box, { token, faint, sounding } = noteLook(n, at);
    ctx.fillStyle = css[token];
    ctx.globalAlpha = faint ? 0.45 : 1;
    if (sounding) { ctx.save(); ctx.shadowColor = ctx.fillStyle; ctx.shadowBlur = 8; }
    ctx.beginPath(); ctx.roundRect(x, y, w, h, h / 2); ctx.fill();
    if (sounding) ctx.restore();
    ctx.globalAlpha = 1;
  }
}
// each lane's name, its place (px from the score's top) and its colour token
const laneNames = ({ band, split }) => [["Bottles", band + 4, "bot"], ["Piano", split + 4, "w-led"]];
const SCORE_FONT = { lane: "600 10.5px", section: "500 10.5px", countIn: "500 10px", bar: "500 10px" };  // each kind of word's
const LANE_PAD = 6;  // a lane's name in its pill: the pill's padding each side (px)
// Every word on the score and its box (px from the score's top left; the text from its
// left, its baseline base under its top), wide(word) giving the box's width: each lane's
// name in its pill in the gutter, the count-in's at its bar's end, each section's in its
// pill, held right of the gutter as the section scrolls past it, and each bar's number;
// none that would reach into the gutter, nor a section's that does not fit its pill
function scoreWords(view, P, wide) {
  const { band } = view, { countIn, sections } = sectionsAcross(view, P), { bars } = barsAcross(view, P);
  const words = [], add = (word, x) => { const w = wide(word); return Object.assign(word, { x: x(w), w }); };
  laneNames(view).forEach(([text, y, token], i) => words.push(add({ key: `lane ${i}`, kind: "lane", text, token, y, h: 16, base: 11.5 }, () => 6)));
  const right = [add({ key: "count-in", kind: "countIn", text: countIn.name, token: "muted", y: band + 2, h: 10, base: 9 }, (w) => countIn.x1 - 5 - w)];
  sections.forEach(({ name, x0, x1 }, i) => {
    const word = add({ key: `section ${i}`, kind: "section", text: name, token: "fg", y: SECTION.top, h: SECTION.high, base: 11.5 }, () => Math.max(x0 + 6, GUTTER + 6));
    if (word.x + word.w <= x1 - 4) right.push(word);
  });
  for (const { x, number } of bars) if (number) right.push(add({ key: `bar ${number}`, kind: "bar", text: `${number}`, token: "muted", y: band + 2, h: 10, base: 9 }, () => x + 4));
  return [...words, ...right.filter((word) => word.x >= GUTTER)];
}
function drawWords(ctx, words) {  // each word in its colour; a lane's name in its pill
  ctx.textAlign = "left";
  for (const { kind, text, token, x, y, w, h, base } of words) {
    ctx.font = `${SCORE_FONT[kind]} system-ui, sans-serif`;
    if (kind === "lane") { ctx.fillStyle = css.panel; ctx.globalAlpha = 0.9; ctx.beginPath(); ctx.roundRect(x, y, w, h, h / 2); ctx.fill(); ctx.globalAlpha = 1; }
    ctx.fillStyle = css[token];
    ctx.fillText(text, x + (kind === "lane" ? LANE_PAD : 0), y + base);
  }
}
// the boxes of the words and of the playhead's pointer (px, rounded: kind text x y w h),
// for a test to see that none covers another
function wordBoxes({ X, band }, words, at) {
  const boxes = words.map(({ kind, text, x, y, w, h }) => [kind, text, ...[x, y, w, h].map(Math.round)]);
  if (at !== null && X(at) >= GUTTER) boxes.push(["playhead", "", Math.round(X(at)) - PLAYHEAD_TIP, band - PLAYHEAD_TIP, 2 * PLAYHEAD_TIP, PLAYHEAD_TIP]);
  return boxes;
}
const playheadToken = () => (score.shown.startsWith("waits") ? "you" : "fg");  // the pianist's green while the rig waits for them
const PLAYHEAD_TIP = 6;  // the playhead's pointer over the band: as tall, and twice as wide (px)
function drawPlayhead({ ctx, X, band, bottom }, at) {
  const x = Math.round(X(at)), tip = PLAYHEAD_TIP;
  ctx.fillStyle = css[playheadToken()];
  ctx.fillRect(x - 1, band - 2, 2, bottom - band + 2);
  ctx.beginPath(); ctx.moveTo(x - tip + 1, band - tip); ctx.lineTo(x + tip - 1, band - tip); ctx.lineTo(x, band); ctx.fill();
}
for (const type of ["wheel", "pointerdown", "touchstart"])  // read by hand: it stops following the playhead a while
  $("score-scroll").addEventListener(type, () => { score.heldUntil = performance.now() + 4000; }, { passive: true });
$("score-scroll").addEventListener("scroll", () => { score.left = $("score-scroll").scrollLeft; wake(); }, { passive: true });
