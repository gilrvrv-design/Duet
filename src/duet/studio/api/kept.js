// What a page keeps in this browser between visits (localStorage), as JSON: a setting, a
// draft. A browser that keeps nothing (a private window, storage off) has it for the visit
// only. Shared by the pages that keep something (duet.studio.api.routes.play.kept_js).
const kept = {
  get(key, otherwise) { try { return JSON.parse(localStorage.getItem(key)) ?? otherwise; } catch { return otherwise; } },
  set(key, value) { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* kept for this visit only */ } },
};
