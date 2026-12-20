// The Hub's API from its pages: an answer's JSON, or its problem thrown as an Error with
// the problem's code; and long work answered as it goes (duet.studio.api.streams), a JSON
// line a stage, the last its result or what stopped it. Shared by the pages that call it
// (duet.studio.api.routes.play.calls_js).
async function api(path, options = {}) { return answered(await fetch(path, options)); }
async function answered(reply) {  // a reply's JSON body, or its problem thrown
  const body = reply.status === 204 ? null : await reply.json();
  if (!reply.ok) {
    const detail = Array.isArray(body?.detail) ? body.detail.map((d) => d.msg).join("; ") : body?.detail;
    throw Object.assign(new Error(detail || reply.statusText), { code: body?.code });
  }
  return body;
}
async function streamed(path, options, stage) {  // the result; stage(name, fraction) as it goes
  const reply = await fetch(path, options);
  if (!reply.ok) return answered(reply);  // refused before it began
  const reader = reply.body.pipeThrough(new TextDecoderStream()).getReader();
  let text = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) throw new Error("the server stopped before it answered");
    text += value;
    const lines = text.split("\n");
    text = lines.pop();
    for (const line of lines.map((l) => JSON.parse(l))) {
      if (line.result) return line.result;
      if (line.problem) throw Object.assign(new Error(line.problem.detail), { code: line.problem.code });
      stage(line.stage, line.progress);
    }
  }
}
