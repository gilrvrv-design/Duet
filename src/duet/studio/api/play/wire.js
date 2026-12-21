// the wire ----------------------------------------------------------------------------
// What the Hub's conductor writes to the rig (→), each as soon as it is written, and what
// comes back (←): the rig's faults and what its hardware did. An acknowledged message is
// ticked; heartbeats and clock pings are only counted. The newest line is last; the log
// holds still while the pointer is over it or it is scrolled up.
const LOG_LINES = 200;
const wire = { queue: [], frame: 0, sent: 0, back: 0, beats: 0, pings: 0, hover: false, bottom: true, unseen: 0 };
const KIND = { strike_at: "strike", led_frame_at: "led", note_at: "note", move_at: "move",
  strike: "strike", led: "led", clear: "led", midi: "note", move: "move", stop: "move", position: "move" };
const swatch = (rgb) => rgb.some((v) => v)
  ? `<i class="sw" style="background:rgb(${rgb.join(",")})"></i>rgb ${rgb.join(",")}` : "off";
const SAYS = {  // what each message tells the rig, compactly
  move_at: (m) => `${m.target_steps} steps · ${Math.round(m.v_max_mm_s)} mm/s`,
  strike_at: (m) => `pulse ${(m.pulse_us / 1000).toFixed(1)} ms`,
  led_frame_at: (m) => `leds ${m.first}+${m.count} · ${swatch(m.rgb)}`,
  note_at: (m) => `${nameOf(m.pitch)} ${m.vel ? `on · vel ${m.vel}` : "off"}`,
  play: (m) => `slot ${m.slot}`,
  fault: (m) => `${esc(m.code)} ${esc(m.detail)}`,
  ack: (m) => `seq ${m.seq} · ${esc(m.status)}`,
  telemetry: (m) => `${m.homed ? "homed" : "not homed"} · ${m.position} steps · ${m.queued} queued`,
};
const DID = {  // what the rig's hardware did
  strike: (r) => `at ${r.position} steps`,
  move: (r) => `${r.from} → ${r.to} steps`,
  stop: (r) => `at ${r.position} steps`,
  position: (r) => `${r.steps} steps`,
  led: (r) => `leds ${r.first}+${r.count} · ${swatch(r.rgb)}`,
  clear: () => "every led",
  midi: ({ bytes: [status, pitch, vel] }) => (status & 0xf0) === 0xb0 ? "all notes off"
    : `${nameOf(pitch)} ${(status & 0xf0) === 0x90 && vel ? `on · vel ${vel}` : "off"}`,
};
function wireLine(at_ms, dir, type, says, kind, due = "") {
  const li = document.createElement("li");
  li.className = `ln ${dir === "→" ? "out" : "in"} k-${kind}`;
  li.innerHTML = `<span class="at">+${(at_ms / 1000).toFixed(3)} s</span><span class="dir">${dir}</span><span class="ty">${esc(type)}</span><span class="due">${due}</span><span class="fx">${says}</span>`;
  return li;
}
// one entry of the practice's stream as a line, or null: counted, or a tick on its message
function describeWire(entry, fresh) {
  if (entry.sent) {
    const { message: m, hub_us, at_ms } = entry.sent;
    if (m.type === "heartbeat") { wire.beats++; return null; }
    if (m.type === "time_ping") { wire.pings++; return null; }
    wire.sent++;
    const ahead = m.t_us - hub_us, due = "t_us" in m ? `due ${ahead > 0 ? `+${(ahead / 1e6).toFixed(2)} s` : "now"}` : "";
    const li = wireLine(at_ms, "→", m.type, SAYS[m.type]?.(m) ?? "", KIND[m.type] ?? "ctl", due);
    li.dataset.seq = m.seq;
    return li;
  }
  if (entry.reply) {
    const { message: m, at_ms } = entry.reply;
    if (m.type === "time_pong") return null;  // its ping's answer: counted with it
    wire.back++;
    if (m.type === "ack" && m.status === "ok") {
      const told = fresh.findLast((li) => li.dataset.seq == m.seq) ?? $("log").querySelector(`[data-seq="${m.seq}"]`);
      told?.classList.add("acked");
      return null;
    }
    return wireLine(at_ms, "←", m.type, SAYS[m.type]?.(m) ?? "", m.type === "fault" || m.type === "ack" ? "fault" : "ctl");
  }
  wire.back++;
  const r = entry.rig;
  return wireLine(r.at_ms, "←", r.kind, DID[r.kind](r), KIND[r.kind]);
}
function logWire(entry) {
  wire.queue.push(entry);
  wire.frame ||= requestAnimationFrame(flushWire);
}
function flushWire() {
  wire.frame = 0;
  const box = $("log"), fresh = [];
  for (const entry of wire.queue.splice(0)) {
    const li = describeWire(entry, fresh);
    if (li) fresh.push(li);
  }
  box.append(...fresh.slice(-LOG_LINES));
  const drop = box.children.length - LOG_LINES;
  const following = wire.bottom && !wire.hover;
  if (drop > 0) {
    const gone = box.children[drop].offsetTop - box.children[0].offsetTop;
    for (let i = 0; i < drop; i++) box.firstElementChild.remove();
    if (!following) box.scrollTop -= gone;  // the lines being read stay put
  }
  if (following) box.scrollTop = box.scrollHeight;
  else wire.unseen += fresh.length;
  showWireCount();
}
function showWireCount() {
  $("log-count").innerHTML = `<span><b>${wire.sent}</b> sent · <b>${wire.back}</b> back</span> · <span>${wire.beats} heartbeats · ${wire.pings} clock pings</span>`;
  $("log-more").hidden = !wire.unseen;
  $("log-more").textContent = `Paused · ${wire.unseen} new ↓`;
}
function clearWire() {
  Object.assign(wire, { queue: [], sent: 0, back: 0, beats: 0, pings: 0, unseen: 0 });
  $("log").replaceChildren();
  showWireCount();
}
function followWire() {
  $("log").scrollTop = $("log").scrollHeight;
  wire.bottom = true; wire.unseen = 0;
  showWireCount();
}
$("log").addEventListener("scroll", () => {
  const box = $("log");
  wire.bottom = box.scrollHeight - box.scrollTop - box.clientHeight < 8;
  if (wire.bottom) { wire.unseen = 0; showWireCount(); }
});
$("log").addEventListener("pointerenter", (e) => { wire.hover = e.pointerType === "mouse"; });
$("log").addEventListener("pointerleave", () => { wire.hover = false; if (wire.bottom) followWire(); });
$("log-more").onclick = followWire;
// shown on a wide screen, folded on a phone, or as last chosen
const SHOW_WIRE = "duet.play.wire";
function showWire(on) {
  $("log-body").hidden = !on;
  $("log-card").classList.toggle("shut", !on);
  $("log-toggle").setAttribute("aria-expanded", on);
  $("log-toggle").textContent = on ? "Hide" : "Show";
  if (on) followWire();
}
$("log-toggle").onclick = () => {
  showWire($("log-body").hidden);
  kept.set(SHOW_WIRE, !$("log-body").hidden);
};
showWire(kept.get(SHOW_WIRE, matchMedia("(min-width: 900px)").matches));
showWireCount();
