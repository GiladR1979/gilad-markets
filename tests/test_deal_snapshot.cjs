"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const latest = require("../docs/deal-snapshot.js");

const host = "giladr1979.github.io";
const raw = "https://raw.githubusercontent.com/GiladR1979/gilad-markets/main/docs/deals.json";
function snapshot(checked, count) {
  return {
    version: 2, metric: "percentOfStartingEquity", unit: 1000, tag: "BTC90", commit: "abc", checked,
    deals: Array.from({ length: count }, (_, i) => ({
      market: "Market " + i, pnl: 475, closed: checked - i,
    })),
  };
}

function serve(t, pages, repo) {
  return t.mock.method(globalThis, "fetch", async (url) => {
    assert.ok(url === "deals.json" || url === raw);
    const body = url === raw ? repo : pages;
    if (body instanceof Error) throw body;
    return { ok: body !== null, json: async () => body };
  });
}

test("queued Pages deploy still shows every published BTC deal exactly once", async (t) => {
  const repo = snapshot(2000, 427);
  serve(t, snapshot(1000, 424), repo);
  assert.equal(await latest(host), repo);
});

test("newer Pages data wins over a stale mirror even when a provisional loss recovered", async (t) => {
  const pages = snapshot(2000, 1);
  const repo = snapshot(1000, 1);
  repo.provisional = [{
    market: "Recovered", markedAt: 1000, pnl: -100,
    priceRule: { outcome: "Up", dropPct: 100 },
  }];
  serve(t, pages, repo);
  assert.equal(await latest(host), pages);
});

test("rejects malformed newer data and keeps the valid copy", async (t) => {
  const pages = snapshot(1000, 2);
  const repo = snapshot(2000, 3);
  repo.deals[2].pnl = "unknown";
  serve(t, pages, repo);
  assert.equal(await latest(host), pages);
});

test("an unavailable Pages file does not hide a valid repository snapshot", async (t) => {
  const repo = snapshot(2000, 3);
  serve(t, null, repo);
  assert.equal(await latest(host), repo);
});

test("a network error reaching the repository leaves Pages usable", async (t) => {
  const pages = snapshot(1000, 2);
  serve(t, pages, new Error("timeout"));
  assert.equal(await latest(host), pages);
});

test("reports failure when neither source is valid", async (t) => {
  serve(t, null, { ...snapshot(1000, 2), unit: 100 });
  await assert.rejects(latest(host), /No valid snapshot/);
});

test("rejects legacy cash snapshots even when they have a newer timestamp", async (t) => {
  const safe = snapshot(1000, 2);
  serve(t, safe, { ...snapshot(2000, 3), version: 1, unit: 10000 });
  assert.equal(await latest(host), safe);
});

test("previews and forks only read their own data", async (t) => {
  const pages = snapshot(1000, 2);
  const request = serve(t, pages, snapshot(2000, 3));
  assert.equal(await latest("localhost"), pages);
  assert.equal(await latest("example.github.io"), pages);
  assert.equal(request.mock.callCount(), 2);
});
