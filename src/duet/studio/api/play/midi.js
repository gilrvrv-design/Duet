// a MIDI keyboard ----------------------------------------------------------------------
// A MIDI keyboard plugged into the computer (Web MIDI: Chrome, Edge) plays the piano on
// screen as its keys do: a note-on a press, a note-off (or a note-on at velocity 0) a
// release, from any of its inputs. Asked for once a pianist at a real piano is chosen;
// the keyboards connected, followed as they are plugged in and out, are offered as what
// hears them (keyboardsChanged).
const keyboards = new Map();  // a connected MIDI input's id -> its port name
let midiAsked = false;
function heardMidi({ data: [status, pitch, velocity] }) {  // one MIDI message
  const kind = status & 0xf0;
  if (kind === 0x90 && velocity > 0) press(pitch);
  else if (kind === 0x80 || kind === 0x90) release(pitch);
}
function askMidi() {  // once, where the browser has Web MIDI
  if (midiAsked || !navigator.requestMIDIAccess) return;
  midiAsked = true;
  navigator.requestMIDIAccess().then((access) => {
    access.onstatechange = () => listKeyboards(access);
    listKeyboards(access);
  }, () => {});  // refused by the person: no keyboard offered
}
function listKeyboards(access) {
  keyboards.clear();
  for (const input of access.inputs.values()) {
    if (input.state !== "connected") continue;  // unplugged: listed until the page reloads
    input.onmidimessage = heardMidi;
    keyboards.set(input.id, input.name);
  }
  keyboardsChanged();
}
