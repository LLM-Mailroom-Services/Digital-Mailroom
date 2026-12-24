// board-site page behavior (DMR-121): runs the real script from index.html
// against a stub DOM and a stub API, so failed saves and failed reads are
// executed, not grepped.
//
// Run: node tests/page.test.js   (from board-site/)
"use strict";
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { LANES } = require("../lib/gh.js");

const html = fs.readFileSync(process.env.BOARD_INDEX || path.join(__dirname, "..", "index.html"), "utf8");
const script = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1]).find((s) => s.includes("window.__kanban"));

// An element that accepts any property or method the page uses, and remembers
// values, listeners and children.
function element() {
  const own = {
    value: "", textContent: "", innerHTML: "", className: "", style: {}, dataset: {}, options: [], children: [], listeners: {},
    classList: { toggle() {}, add() {}, remove() {}, contains: () => false },
    addEventListener(type, fn) { own.listeners[type] = fn; },
    appendChild(child) { own.children.push(child); return child; },
    querySelector: () => element(), querySelectorAll: () => [], getAttribute: () => null, closest: () => null,
  };
  return new Proxy(own, {
    get: (t, k) => (k in t ? t[k] : typeof k === "symbol" ? undefined : () => {}),
    set: (t, k, v) => { t[k] = v; if (k === "textContent") t.innerHTML = String(v); return true; },
  });
}

const settle = async () => { for (let i = 0; i < 20; i++) await new Promise((r) => setImmediate(r)); };
const card = (over = {}) => ({ id: "DMR-001", title: "task", desc: "", lane: "assigned", priority: "medium", agents: [], evidence: "", date: "2026-01-01", archived: false, ...over });

/** Load the page. `api(method, path, body, headers)` returns [status, json] or a promise of it. */
async function load(api, { key = "right", prompt = null } = {}) {
  const els = new Map();
  const byId = (sel) => { if (!els.has(sel)) els.set(sel, element()); return els.get(sel); };
  const store = new Map(key ? [["mailroom-board-key", key]] : []);
  store.set("mailroom-board-agent", "tester");
  const calls = [];
  const document = {
    querySelector: (s) => (s.startsWith("#") ? byId(s) : null), querySelectorAll: () => [], getElementById: (id) => byId("#" + id),
    createElement: element, createDocumentFragment: element, addEventListener() {}, body: element(), visibilityState: "visible", title: "",
  };
  const window = { mdToHtml: String, prompt: () => prompt, confirm: () => true, addEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }) };
  const localStorage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, String(v)), removeItem: (k) => store.delete(k) };
  const fetch = async (url, opts) => {
    // Browsers refuse header values outside ISO-8859-1 before sending.
    for (const v of Object.values(opts.headers)) if (/[^\x00-\xff]/.test(v)) throw new TypeError("String contains non ISO-8859-1 code point");
    const body = opts.body ? JSON.parse(opts.body) : undefined;
    calls.push({ method: opts.method, url, body });
    const [status, json] = await api(opts.method, url, body, opts.headers);
    return { ok: status < 400, status, text: async () => JSON.stringify(json) };
  };
  const quiet = { log() {}, warn() {}, error() {} };
  vm.runInNewContext(script, {
    window, document, localStorage, fetch, console: quiet, setInterval() {}, clearInterval() {}, setTimeout() {}, clearTimeout() {},
    requestAnimationFrame() {}, navigator: {}, location: { hash: "", search: "" }, URL, Blob, Event: class {},
  });
  await settle();
  return {
    k: window.__kanban, state: window.__kanban.state, calls, store, el: byId,
    lane: (id = "DMR-001") => window.__kanban.state.cards.find((c) => c.id === id)?.lane,
    toasts: () => byId("#toastContainer").children.map((c) => c.innerHTML),
    click: async (sel) => { byId(sel).listeners.click({ preventDefault() {}, stopPropagation() {}, target: byId(sel) }); await settle(); },
  };
}

/** A server holding one card. `fail` lists the lanes whose save is rejected; `gate` delays a lane's answer. */
function server({ fail = [], gate = {} } = {}) {
  const db = { cards: [card()], get: () => [200, { cards: db.cards.map((c) => ({ ...c })), canWrite: true }] };
  db.api = async (method, url, body, headers) => {
    if (method === "GET") { const [s, j] = db.get(); return [s, s === 200 ? { ...j, canWrite: headers["X-Board-Key"] === "right" } : j]; }
    if (body.lane !== undefined && !LANES.some((l) => l.id === body.lane)) return [400, { error: "invalid lane" }]; // as the API does
    if (gate[body.lane]) await gate[body.lane];
    if (method === "PATCH") {
      if (fail.includes(body.lane)) return [502, { error: "github down" }];
      Object.assign(db.cards[0], body);
      return [200, { ...db.cards[0] }];
    }
    return [201, card({ id: "DMR-002", title: body.title })];
  };
  return db;
}

let passed = 0;
async function check(name, fn) {
  try { await fn(); passed++; console.log("ok - " + name); }
  catch (err) { console.error("not ok - " + name + "\n  " + err.message); process.exitCode = 1; }
}
const deferred = () => { let open; const p = new Promise((r) => { open = r; }); return [p, open]; };

(async () => {
  await check("a saved move keeps the new lane", async () => {
    const db = server();
    const page = await load(db.api);
    page.k.moveCard("DMR-001", "in-progress");
    await settle();
    assert.strictEqual(page.lane(), "in-progress");
    assert.strictEqual(db.cards[0].lane, "in-progress");
    assert.ok(page.toasts().some((t) => t.includes("moved to In Progress")), page.toasts().join());
  });

  await check("a failed move returns to the old lane and is not announced as moved", async () => {
    const page = await load(server({ fail: ["in-progress"] }).api);
    page.k.moveCard("DMR-001", "in-progress");
    assert.strictEqual(page.lane(), "in-progress", "the move shows immediately");
    await settle();
    assert.strictEqual(page.lane(), "assigned");
    assert.ok(page.toasts().some((t) => t.includes("save failed")));
    assert.ok(!page.toasts().some((t) => t.includes("moved to")));
  });

  await check("a late failure does not undo a newer move that was saved", async () => {
    const [slow, release] = deferred();
    const db = server({ fail: ["in-progress"], gate: { "in-progress": slow } });
    const page = await load(db.api);
    page.k.moveCard("DMR-001", "in-progress");
    page.k.moveCard("DMR-001", "needs-attention");
    await settle();
    release();
    await settle();
    assert.strictEqual(db.cards[0].lane, "needs-attention");
    assert.strictEqual(page.lane(), "needs-attention");
  });

  await check("two overlapping failed moves end on the saved lane", async () => {
    const [slow, release] = deferred();
    const db = server({ fail: ["in-progress", "needs-attention"], gate: { "needs-attention": slow } });
    const page = await load(db.api);
    page.k.moveCard("DMR-001", "in-progress");
    page.k.moveCard("DMR-001", "needs-attention");
    await settle();
    db.get = () => [503, { error: "rate limited", rateLimited: true }]; // the follow-up read fails too
    release();
    await settle();
    assert.strictEqual(page.lane(), "assigned");
  });

  await check("the right key unlocks editing and a wrong one is forgotten", async () => {
    for (const [typed, want] of [["right", true], ["wrong", false]]) {
      const page = await load(server().api, { key: null, prompt: typed });
      await page.click("#btnWriteMode");
      assert.strictEqual(page.state.canWrite, want);
      assert.strictEqual(page.store.has("mailroom-board-key"), want);
    }
  });

  await check("a key entered while the board is unreachable is kept, not called wrong", async () => {
    const db = server();
    const page = await load(db.api, { key: null, prompt: "right" });
    const ok = db.get;
    db.get = () => [503, { error: "rate limited", rateLimited: true }];
    await page.click("#btnWriteMode");
    assert.strictEqual(page.store.get("mailroom-board-key"), "right");
    assert.ok(!page.toasts().some((t) => t.includes("not accepted")), page.toasts().join());
    db.get = ok;
    await page.k.refreshBoard();
    assert.strictEqual(page.state.canWrite, true);
  });

  await check("locking works while the board is unreachable", async () => {
    const db = server();
    const page = await load(db.api);
    assert.strictEqual(page.state.canWrite, true);
    db.get = () => [502, { error: "down" }];
    await page.click("#btnWriteMode");
    assert.strictEqual(page.state.canWrite, false);
    assert.strictEqual(page.store.has("mailroom-board-key"), false);
  });

  await check("a key that cannot be sent is refused without losing the board", async () => {
    const page = await load(server().api, { key: null, prompt: "\u043a\u043b\u044e\u0447" });
    await page.click("#btnWriteMode");
    assert.strictEqual(page.state.cards.length, 1);
    assert.strictEqual(page.store.has("mailroom-board-key"), false);
    assert.ok(page.toasts().some((t) => t.includes("not accepted")));
  });

  await check("saving an edit after a failed refresh updates the card, never creates one", async () => {
    const db = server();
    const page = await load(db.api);
    page.state.editingCardId = "DMR-001";
    page.el("#formId").value = "DMR-001";
    page.el("#formTitle").value = "new title";
    page.el("#formLane").value = "assigned";
    page.el("#formPriority").value = "medium";
    page.el("#formOwner").value = "unclaimed";
    db.get = () => [502, { error: "down" }];
    await page.k.refreshBoard();
    await page.click("#modalSave");
    const writes = page.calls.filter((c) => c.method !== "GET").map((c) => `${c.method} ${c.url}`);
    assert.deepStrictEqual(writes, ["PATCH /api/board/DMR-001"]);
    assert.strictEqual(db.cards[0].title, "new title");
  });

  await check("a slow read sent before unlocking does not lock the board again", async () => {
    const [slow, release] = deferred();
    const db = server();
    let reads = 0;
    const page = await load(async (...req) => {
      const answer = await db.api(...req);
      if (req[0] === "GET" && ++reads === 1) await slow; // the page's first read, without a key
      return answer;
    }, { key: null, prompt: "right" });
    await page.click("#btnWriteMode");
    assert.strictEqual(page.state.canWrite, true);
    release();
    await settle();
    assert.strictEqual(page.state.canWrite, true);
  });

  await check("a slow read does not undo a move made while it was on its way", async () => {
    // The save finishes before the old read arrives, or is still running when it does.
    for (const saveFinishesFirst of [true, false]) {
      const [slowRead, releaseRead] = deferred();
      const [slowSave, releaseSave] = deferred();
      const db = server({ gate: { done: slowSave } });
      let hold = false;
      const page = await load(async (...req) => {
        const answer = await db.api(...req);
        if (req[0] === "GET" && hold) { hold = false; await slowRead; }
        return answer;
      });
      hold = true;
      page.k.refreshBoard();
      await settle();
      page.k.moveCard("DMR-001", "done");
      for (const release of saveFinishesFirst ? [releaseSave, releaseRead] : [releaseRead, releaseSave]) {
        release();
        await settle();
        assert.strictEqual(page.lane(), "done", `save finishes first: ${saveFinishesFirst}`);
      }
      assert.strictEqual(db.cards[0].lane, "done");
      assert.strictEqual(page.calls.at(-1).method, "GET", "the skipped read is repeated");
    }
  });

  if (!process.exitCode) console.log(`\n${passed} checks passed`);
})();
