// what the browser keeps ---------------------------------------------------------------
// Songs added on this page (POST /v1/songs/try, /v1/transcriptions/try, and described ones,
// compose.js), by their option's value: stored by no site, so a practice is sent the song
// itself. Kept in this browser with what made them (``made``: the file's fingerprint ``fp``
// and how it was asked to be made, ``asked``, a described song's with its words), so the
// same file asked for the same way is not arranged again. Every file added is made into its
// duet; one kept for the piano alone before 2026-12-25 is its original, and its duet is
// made when the bottles are chosen for it. A duet the rules made because ChatGPT could not
// is for this visit only: added again, ChatGPT is asked again.
const KEPT_SONGS = "play.songs";
const KEPT = "kept on this computer", THIS_VISIT = "this visit";
const tried = new Map();  // option value -> { ...the view, adjusted: its note, made, fp, asked }
// The MIDI each added file is, as it came, before any arranging (a recording: what the
// transcriber heard), by the file's fingerprint: {name, midi}, the bytes as base64. It is
// what a duet is made from again another way, and what the piano alone plays: the whole
// tune, not the duet's. Kept in this browser as long as a song made of it is.
const KEPT_ORIGINALS = "play.originals";
const originals = new Map(Object.entries(kept.get(KEPT_ORIGINALS, {})));
function originalFile(fp) {  // as a file, to send again
  const { name, midi } = originals.get(fp);
  return new File([Uint8Array.from(atob(midi), (c) => c.charCodeAt(0))], name, { type: "audio/midi" });
}
async function base64(file) {
  const bytes = new Uint8Array(await file.arrayBuffer());
  return btoa(Array.from(bytes, (b) => String.fromCharCode(b)).join(""));
}
const stem = (name) => name.replace(/\.[^.]*$/, "");  // a file's name, less its kind
const midiName = (file) => `${stem(file.name)}.mid`;  // its stem is the song's title
const triedId = (made) => `tried-${made}`;
const lasting = (t) => !/^the rules/.test(t.report?.arranger || "");  // made as it was asked
function listTried(t, where) {  // an added song in the list, where one made before was
  const id = triedId(t.made);
  tried.set(id, t);
  const option = optionOf(id) ?? $("song").appendChild(new Option("", id));
  option.text = [t.title, where].join(" · ");
}
const optionOf = (id) => [...$("song").options].find((o) => o.value === id);
function unlist(id) { optionOf(id)?.remove(); }
// The songs this browser keeps, listed, in today's form from now on.
function listKept() {
  for (const t of migrated(kept.get(KEPT_SONGS, []))) listTried(t, KEPT);
  keepTried();
  keepOriginals();
}
// Songs as an earlier version of the page kept them, as they are kept today. Until
// 2026-12-24 each way a song was played on the piano alone was a song of its own: a site
// song's go, and an added file's become the file, once, unless its duet is kept too (one
// whose original was not kept stays as it is).
function migrated(songs) {
  const duets = new Set(songs.filter(isDuet).map((t) => t.fp)), files = new Map();
  const others = songs.filter((t) => {
    if (isDuet(t)) return true;
    if (!originals.has(t.fp)) return t.song && !t.site;
    if (!duets.has(t.fp)) files.set(t.fp, { title: t.title, made: fileMade(t.fp), fp: t.fp, asked: t.asked, melody: t.melody });
    return false;
  });
  return [...others, ...files.values()];
}
// Whether the songs made as asked are kept, and then whether their originals are: a
// browser with its storage full keeps none.
function keepTried() { return kept.set(KEPT_SONGS, [...tried.values()].filter(lasting)); }
function keepOriginals() {
  const made = new Set([...tried.values()].filter(lasting).map((t) => t.fp));
  return kept.set(KEPT_ORIGINALS, Object.fromEntries([...originals].filter(([fp]) => made.has(fp))));
}
// Whether an added song is a duet; else the file alone, whose duet is made when asked for.
const isDuet = (t) => !(t.asked?.split in PIANO);
// The tunes found in an added song (``melody``, by the notes each was found in: the Hub's,
// duet.songwriter.melody.kept), kept in this browser as part of the song, so they are
// looked for once and go when it is forgotten. One kept before 2026-12-26 is given its own as it is played.
function keepMelody(t, melody) {
  if (Object.keys(melody).every((notes) => t.melody?.[notes])) return;
  t.melody = { ...t.melody, ...melody };
  keepTried();
}
// A file's fingerprint: its bytes' SHA-256 (where the page is not served securely, which
// has no hashing, its name, size and date).
async function fingerprint(file) {
  if (!crypto.subtle) return `${file.name}-${file.size}-${file.lastModified}`;
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", await file.arrayBuffer()));
  return [...digest].map((b) => b.toString(16).padStart(2, "0")).join("");
}
// What makes a song: the file (``fp``: the fingerprint of the one added), made into its duet.
// One kept before 2026-12-25 for the piano alone is the file itself, whichever way it is played.
const fileMade = (fp) => `${fp}-piano`;
const madeOf = (fp) => ({ made: `${fp}-${ARRANGER}`, fp, asked: AS_A_DUET });
