// Exercise the exported script using the Node standard library and small DOM stubs.
// Run "python -m monitor export" first. These tests do not evaluate layout.
const { readFileSync } = require("node:fs");
const { runInNewContext } = require("node:vm");
const assert = require("node:assert/strict");
const test = require("node:test");

function dashboard() {
  const html = readFileSync("demo.html", "utf8");
  const nodes = new Map();
  for (const [, id] of html.matchAll(/ id="([^"]+)"/g)) {
    nodes.set(id, {
      id, value: id === "filter" ? "all" : "", clientWidth: 700,
      innerHTML: "", textContent: "",
      setAttribute() {}, removeAttribute() {},
      showModal() { this.open = true; },
      close() { this.open = false; },
    });
  }
  const get = id => {
    assert.ok(nodes.has(id), "Missing element " + id);
    return nodes.get(id);
  };
  const events = {};
  const context = {
    document: { getElementById: get, querySelectorAll: () => [] },
    location: { hash: "" },
    window: { addEventListener: (name, callback) => { events[name] = callback; } },
    clearInterval: () => { events.tick = null; },
    setInterval: callback => { events.tick = callback; return 1; },
  };
  for (const [, script] of html.matchAll(/<script>([\s\S]*?)<\/script>/g)) {
    runInNewContext(script, context);
  }
  return { get, events, context };
}

test("search and inspect a flagged update", async () => {
  const { get } = dashboard();
  await new Promise(setImmediate);
  assert.ok(get("notice").hidden);
  assert.equal(get("matchCount").textContent, 50);
  assert.match(get("chart").innerHTML, /10:45/);
  get("next").onclick();
  assert.equal(get("page").textContent, "2 / 7");
  get("filter").value = "flagged";
  get("filter").onchange();
  assert.equal(get("matchCount").textContent, 11);
  get("search").value = "sim-1045";
  get("search").oninput();
  assert.equal(get("matchCount").textContent, 1);
  get("rows").onclick({ target: { closest: () => ({ dataset: { index: 0 } }) } });
  assert.ok(get("details").open);
  assert.match(get("content").innerHTML, /no reference/);
  get("close").onclick();
  assert.ok(!get("details").open);
});

test("replay advances through twelve batches and restores the full report", async () => {
  const { get, events, context } = dashboard();
  await new Promise(setImmediate);
  await get("run").onclick();
  assert.equal(get("matchCount").textContent, 4);
  for (let i = 1; i < 12; i++) events.tick();
  assert.equal(get("matchCount").textContent, 50);
  context.location.hash = "#history";
  events.hashchange();
  assert.equal(get("history").hidden, false);
  assert.equal(get("polls").innerHTML.split("</tr>").length - 1, 12);
});

test("event labels are escaped before insertion", async () => {
  const { get, context } = dashboard();
  await new Promise(setImmediate);
  context.window.offlineReport.records[0].event = "<img src=bad>";
  get("search").oninput();
  assert.doesNotMatch(get("rows").innerHTML, /<img/);
  assert.match(get("rows").innerHTML, /&lt;img/);
});
