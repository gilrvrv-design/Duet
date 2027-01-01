// What a page keeps in this browser between visits (localStorage), as JSON: a setting, a
// draft. A browser that keeps nothing (a private window, storage off, or full) has it for
// the visit only: ``set`` says whether it was kept. Shared by the pages that keep something
// (duet.studio.api.pages.shared_scripts).
const kept = {
  get(key, otherwise) { try { return JSON.parse(localStorage.getItem(key)) ?? otherwise; } catch { return otherwise; } },
  set(key, value) { try { localStorage.setItem(key, JSON.stringify(value)); return true; } catch { return false; } },
  forget(key) { try { localStorage.removeItem(key); } catch { /* it keeps nothing */ } },
};
