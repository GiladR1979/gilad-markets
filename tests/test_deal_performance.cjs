"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const series = require("../docs/deal-performance.js");
const dealScope = require("../docs/deal-scope.js");

const eras = [
  { tag: "A", label: "First", openMarkets: 2 },
  { tag: "B", label: "Second", openMarkets: 1 },
  { tag: "C", label: "Third", openMarkets: 3 },
];

test("tags toggle independently and the last removal resets to the account", () => {
  let scope = dealScope(eras, []);
  for (const value of ["A", "C", "B", "C"]) {
    scope = dealScope(eras, scope.toggle(value));
  }
  assert.deepEqual(scope.values, ["A", "B"]);
  assert.equal(scope.name, "First + Second");
  assert.equal(scope.openMarkets, 3);
  assert.ok(scope.isSelected("A") && scope.isSelected("B"));
  assert.ok(!scope.isSelected("all") && !scope.isSelected("C"));
  scope = dealScope(eras, scope.toggle("B"));
  assert.deepEqual(scope.values, ["A"]);
  scope = dealScope(eras, scope.toggle("A"));
  assert.ok(scope.isSelected("all") && scope.matches({}));
});

test("shared links and refreshed snapshots drop duplicates and unavailable tags", () => {
  const tags = new URLSearchParams("tag=A&tag=B&tag=missing&tag=A").getAll("tag");
  const scope = dealScope(eras, tags);
  assert.deepEqual(scope.values, ["A", "B"]);
  const rows = [
    { releaseTag: "A", closed: 3, pnl: 10 },
    { releaseTag: "C", closed: 2, pnl: 99 },
    { releaseTag: "B", markedAt: 1, pnl: -4 },
    { closed: 2, pnl: 20 },
  ];
  const combined = series(rows.filter(scope.matches), 0, 3);
  assert.equal(combined.total, 6);
  assert.deepEqual(combined.contributing, [rows[0], rows[2]]);
  assert.deepEqual(dealScope(eras.slice(1), scope.values).values, ["B"]);
  assert.equal(dealScope([], scope.values).mode, "all");
});

test("presets replace tag selections and keep untagged verified deals", () => {
  const scope = dealScope(eras, ["A", "B"]);
  const bots = dealScope(eras, scope.toggle("verified"));
  assert.deepEqual(bots.values, ["verified"]);
  assert.ok(bots.matches({ verified: true }));
  assert.ok(!bots.matches({}));
  assert.deepEqual(bots.toggle("C"), ["C"]);
  assert.deepEqual(bots.toggle("verified"), []);
  assert.deepEqual(scope.toggle("all"), []);
});

test("simultaneous workers contribute once per actual booking, including crashes", () => {
  const rows = [
    { releaseTag: "OddsBot", crashAt: 1, crashPnl: -8, closed: 3, pnl: -8 },
    { releaseTag: "BTC90", closed: 1, pnl: 10 },
    { releaseTag: "BTC90", closed: 3, pnl: 3 },
    { closed: 4, pnl: 5 },
  ];
  assert.deepEqual(series(rows, 1, 4).points, [
    { t: 1, v: 2, tags: ["BTC90", "OddsBot"] },
    { t: 3, v: 5, tags: ["BTC90"] },
    { t: 4, v: 10 },
  ]);
});

test("a measured crash and the final adjustment count as one deal", () => {
  const loss = { crashAt: 2, crashPnl: -75954, closed: 4, pnl: -76635 };
  const gain = { closed: 3, pnl: 2500 };
  const rows = [loss, gain];
  const all = series(rows, 0, 5);
  assert.deepEqual(all.points, [
    { t: 2, v: -75954 },
    { t: 3, v: -73454 },
    { t: 4, v: -74135 },
  ]);
  assert.equal(all.total, loss.pnl + gain.pnl);
  assert.deepEqual(all.contributing, rows);
  assert.equal(series(rows, 0, 2).total, -75954);
  const afterCrash = series(rows, 4, 5);
  assert.deepEqual(afterCrash.points, [{ t: 4, v: -681 }]);
  assert.deepEqual(afterCrash.contributing, [loss]);
});

test("an unknown crash amount enters the chart at the first valued endpoint", () => {
  for (const end of [{ closed: 3 }, { markedAt: 3 }]) {
    const loss = { crashAt: 1, ...end, pnl: -100 };
    assert.deepEqual(series([loss], 0, 2).contributing, []);
    assert.deepEqual(series([loss], 1, 3).points, [{ t: 3, v: -100 }]);
  }
});

test("a revalued open loss and a simultaneous close combine without duplication", () => {
  const open = { crashAt: 1, crashPnl: -100, markedAt: 3, pnl: -75 };
  const flat = { closed: 3, pnl: 0 };
  const unchanged = { crashAt: 1, crashPnl: -50, closed: 3, pnl: -50 };
  const result = series([open, flat, unchanged], 2, 3);
  assert.deepEqual(result.points, [{ t: 3, v: 25 }]);
  assert.deepEqual(result.contributing, [open, flat]);
  const all = series([open, flat, unchanged], 0, 3);
  assert.equal(all.total, -125);
  assert.equal(all.contributing.length, 3);
});

test("presets count every open market, tags only their own", () => {
  const open = [
    { releaseTag: "A", verified: true },
    { releaseTag: "A", verified: true },
    { verified: false },
  ];
  assert.equal(dealScope(eras, [], open).openMarkets, 3);
  assert.equal(dealScope(eras, ["verified"], open).openMarkets, 2);
  assert.equal(dealScope(eras, ["A"], open).openMarkets, 2);
});
