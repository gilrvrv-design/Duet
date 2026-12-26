// The piano's keys: their names, and where they are across a width. Shared by the rig's view
// and the site's pages that draw a piano (duet.rig_sim.view.rig_scripts).
const NAMES = ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B"];
const black = (m) => [1, 3, 6, 8, 10].includes(m % 12);  // a black key's MIDI pitch
const nameOf = (m) => NAMES[m % 12] + (Math.floor(m / 12) - 1);  // a MIDI pitch's name: "C♯4"
// The piano's keys lo to hi across a width, as the site's key geometry has them (P: a
// stage's piano, GET /v1/live/rig; duet.rig_sim.view.stage): the white keys side by side,
// kw wide, each black key over them where it sits; and X, where along the width a place on
// the keyboard is (mm from the lowest key), at scale. Black keys first, as a press finds them.
function keysAcross(P, lo, hi, width) {
  const whites = [];
  for (let m = lo; m <= hi; m++) if (!black(m)) whites.push(m);
  const kw = width / whites.length, scale = kw / P.white_key_mm;
  let below = 0;  // the white keys under lo
  for (let m = P.low; m < lo; m++) if (!black(m)) below++;
  const X = (mm) => (mm - below * P.white_key_mm) * scale;
  const keys = whites.map((m, i) => ({ m, x: i * kw, w: kw, black: false }));
  for (let m = lo; m <= hi; m++) {
    if (!black(m)) continue;
    const [a, b] = P.keys[m - P.low].mm, w = P.black_key_mm * scale;
    keys.unshift({ m, x: X((a + b) / 2) - w / 2, w, black: true });
  }
  return { kw, scale, X, keys };
}
