"use strict";

const byId = (id) => document.getElementById(id);
const ns = "http://www.w3.org/2000/svg";
const usd = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
});
const localCloseTime = new Intl.DateTimeFormat(undefined, {
  dateStyle: "medium",
  timeStyle: "short",
});
const preciseCloseTime = new Intl.DateTimeFormat(undefined, {
  dateStyle: "full",
  timeStyle: "long",
});
const shortDayFormat = new Intl.DateTimeFormat(undefined, {
  month: "short",
  day: "numeric",
});
const shortDayTimeFormat = new Intl.DateTimeFormat(undefined, {
  month: "short",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});
const day = 86400;
const pageSize = 10;

let data,
  results = [],
  eras = [],
  activeScope = "all",
  days = 0,
  windowEnd = null,
  page = 0,
  scoped = [],
  visible = [];
let inspection = null,
  activePoint = 0,
  hoveredEra = null,
  dragState = null,
  scrubberDrag = null,
  wheelApyTimer = null;

const fixedEraColors = {
  BTC90: "#b34012",
  OddsBot: "#0f766e",
  ShimonTennis: "#4f46e5",
  Successful8: "#2563eb",
  Successful7: "#b45309",
  Successful6: "#7c3aed",
  Successful5: "#c2410c",
  Successful4: "#4d7c0f",
};
const fallbackEraColors = ["#0369a1", "#be123c", "#0f766e", "#6d28d9"];

const iconPaths = {
  wallet:
    "M3 7.5h16a1.5 1.5 0 0 1 1.5 1.5v10H4.5A1.5 1.5 0 0 1 3 17.5v-11L17 3v4.5 M15.5 12h5v4h-5z",
  layers: "m12 3 9 5-9 5-9-5z M3 12l9 5 9-5 M3 16l9 5 9-5",
  book: "M5 3.5h12.5A1.5 1.5 0 0 1 19 5v15H6.5A2.5 2.5 0 0 1 4 17.5V5a1.5 1.5 0 0 1 1-1.5z M4 17.5A2.5 2.5 0 0 1 6.5 15H19 M8 7h7 M8 10h5",
  search: "M10.5 3a7.5 7.5 0 1 0 0 15 7.5 7.5 0 0 0 0-15z M16 16l5 5",
};
function svg(tag, fields, parent, content) {
  const node = document.createElementNS(ns, tag);
  for (const [key, value] of Object.entries(fields))
    node.setAttribute(key, value);
  if (content !== undefined) node.textContent = content;
  parent.append(node);
  return node;
}
for (const slot of document.querySelectorAll("[data-icon]")) {
  const icon = svg(
    "svg",
    {
      viewBox: "0 0 24 24",
      fill: "none",
      stroke: "currentColor",
      "stroke-width": 1.6,
      "stroke-linecap": "round",
      "stroke-linejoin": "round",
      "aria-hidden": true,
    },
    slot,
  );
  svg("path", { d: iconPaths[slot.dataset.icon] }, icon);
}

const clamp = (value, min, max) => Math.max(min, Math.min(max, value));
const signClass = (n) => (n > 0 ? "pos" : n < 0 ? "neg" : "");
function cash(units) {
  const x = Math.abs(units) / data.unit;
  const value = x > 0 && x < 0.005 ? "<$0.01" : usd.format(x);
  return (units < 0 ? "−" : units > 0 ? "+" : "") + value;
}
function dateAt(
  seconds,
  opts = { month: "short", day: "numeric", year: "numeric" },
) {
  return new Intl.DateTimeFormat("en-US", { ...opts, timeZone: "UTC" }).format(
    seconds * 1000,
  );
}
function span(tag, className, text) {
  const el = document.createElement(tag);
  el.className = className;
  el.textContent = text;
  return el;
}
function setMoney(id, amount) {
  const el = byId(id);
  el.textContent = cash(amount);
  el.classList.remove("pos", "neg");
  if (signClass(amount)) el.classList.add(signClass(amount));
}
const sum = (rows) => rows.reduce((total, r) => total + r.pnl, 0);
const endpointTime = (row) => row.markedAt ?? row.closed;
const resultTime = (row) => row.crashAt ?? endpointTime(row);

function eraColor(tag, index = 0) {
  return (
    fixedEraColors[tag] ?? fallbackEraColors[index % fallbackEraColors.length]
  );
}

function compactTagName(tag) {
  if (tag === "BTC 90¢") return "BTC";
  const m = /^Successful(\d+)$/.exec(tag);
  if (m) return "S" + m[1];
  if (tag === "ShimonTennis") return "Tennis";
  return tag;
}

function normalizedEras() {
  const rawScopes =
    data.releaseScopes?.length > 0
      ? data.releaseScopes
      : [...new Set(results.map((r) => r.releaseTag).filter(Boolean))].map(
          (tag) => ({ tag, openMarkets: 0 }),
        );
  const byTag = new Map();
  for (const r of results) {
    if (!r.releaseTag) continue;
    let list = byTag.get(r.releaseTag);
    if (!list) {
      list = [];
      byTag.set(r.releaseTag, list);
    }
    list.push(r);
  }
  const items = rawScopes.map((entry, idx) => {
    const deals = byTag.get(entry.tag) ?? [];
    const inferredSince = deals.length
      ? Math.min(...deals.map((d) => d.history?.opened ?? endpointTime(d)))
      : entry.tag === data.tag && data.methodSince != null
        ? data.methodSince
        : null;
    const since = Number.isFinite(entry.since) ? entry.since : inferredSince;
    return {
      tag: entry.tag,
      label: entry.label ?? entry.tag,
      family: entry.family ?? "",
      since,
      until: null,
      live: Boolean(entry.live),
      commit: entry.commit ?? "",
      release: entry.release ?? "",
      openMarkets: entry.openMarkets ?? 0,
      color: eraColor(entry.tag, idx),
      deals,
      pnl: sum(deals),
    };
  });
  items.sort((a, b) => (a.since ?? Infinity) - (b.since ?? Infinity));
  for (let i = 0; i < items.length; i++) {
    const current = items[i];
    if (current.since == null || current.live) continue;
    for (let j = i + 1; j < items.length; j++) {
      if (items[j].since != null && items[j].since > current.since) {
        current.until = items[j].since;
        break;
      }
    }
  }
  return items;
}

function eraByTag(tag) {
  return eras.find((e) => e.tag === tag) ?? null;
}

function eraAtTimestamp(t) {
  let match = null;
  for (const era of eras) {
    if (era.since != null && era.since <= t) match = era;
  }
  return match;
}

function activeOpenMarkets() {
  if (activeScope === "all" || activeScope === "verified") return 0;
  return eraByTag(activeScope)?.openMarkets ?? 0;
}

function openMarketLabel(tag) {
  const count = eraByTag(tag)?.openMarkets ?? 0;
  return count ? ` · ${count} open market${count === 1 ? "" : "s"}` : "";
}

function scopeDisplayName(scopeValue = activeScope) {
  if (scopeValue === "all") return "Entire account";
  if (scopeValue === "verified") return "All bots";
  return eraByTag(scopeValue)?.label ?? scopeValue;
}

function featuredEra() {
  const selected = eraByTag(activeScope);
  if (selected) return selected;
  return (
    [...eras].reverse().find((e) => e.live) ??
    eraByTag(data.tag) ??
    eras[eras.length - 1] ??
    null
  );
}

function updateSummary() {
  const featured = featuredEra();
  const featuredDeals = featured
    ? featured.deals
    : results.filter((r) => r.method);
  const marked = data.provisional ?? [];
  byId("ruleSummary").textContent = marked.length
    ? "Includes " + cash(sum(marked)) + " in provisional losses"
    : "All account activity";
  const accountTotal = sum(results);
  setMoney("total", accountTotal);
  const accountCard = byId("accountCard");
  if (accountCard) {
    accountCard.dataset.tone =
      accountTotal > 0 ? "pos" : accountTotal < 0 ? "neg" : "flat";
  }

  const heading = byId("latestHeading");
  const badge = byId("liveBadge");
  const latestCard = byId("latestCard");
  heading.textContent = featured?.live
    ? "Live bot P&L"
    : eraByTag(activeScope) ? "Selected bot P&L" : "Latest bot P&L";
  badge.hidden = !featured?.live;
  latestCard.classList.toggle("interactive", Boolean(featured));
  if (featured) {
    latestCard.tabIndex = 0;
    latestCard.setAttribute("role", "button");
    latestCard.setAttribute(
      "aria-label",
      `${heading.textContent}: ${featured.label}. Click to focus this bot version.`,
    );
  } else {
    latestCard.removeAttribute("tabindex");
    latestCard.removeAttribute("role");
  }

  const isPendingPrimary =
    (!featured || featured.tag === data.tag) && data.methodSince === null;
  if (isPendingPrimary) {
    const latestEl = byId("latest");
    latestEl.textContent = "Pending";
    latestEl.classList.remove("pos", "neg");
    latestCard.dataset.tone = "flat";
  } else {
    const featuredTotal = sum(featuredDeals);
    setMoney("latest", featuredTotal);
    latestCard.dataset.tone =
      featuredTotal > 0 ? "pos" : featuredTotal < 0 ? "neg" : "flat";
  }

  const label = featured ? featured.label : data.tag;
  const family = featured?.family ? ` · ${featured.family}` : "";
  byId("methodName").textContent = label + family;
  byId("methodCount").textContent =
    featuredDeals.length +
    (featuredDeals.length === 1 ? " deal" : " deals") +
    openMarketLabel(featured?.tag ?? data.tag);

  byId("count").textContent = results.length.toLocaleString("en-US");
  const countBar = byId("countBar");
  if (countBar) {
    countBar.replaceChildren();
    if (results.length) {
      const wCount = results.filter((r) => r.pnl > 0).length;
      const lCount = results.filter((r) => r.pnl < 0).length;
      const fCount = results.length - wCount - lCount;
      countBar.title = `${wCount} profitable · ${lCount} loss-making · ${fCount} break-even`;
      for (const [cls, n] of [
        ["win", wCount],
        ["loss", lCount],
        ["flat", fCount],
      ]) {
        if (!n) continue;
        const seg = span("span", `count-seg ${cls}`, "");
        seg.style.flexGrow = String(n);
        countBar.append(seg);
      }
    }
  }
  if (data.deals.length) {
    const earliest = Math.min(...data.deals.map((d) => d.closed));
    byId("firstClose").textContent =
      "First close · " + localCloseTime.format(earliest * 1000);
  } else {
    byId("firstClose").textContent = "Includes dust and settled holdings";
  }
  byId("updated").textContent =
    "Snapshot · " +
    dateAt(data.checked, { dateStyle: "medium", timeStyle: "short" }) +
    " UTC";
  const commitTag = data.commit ? ` (${data.commit.slice(0, 7)})` : "";
  const live = eras.filter((era) => era.live);
  if (live.length > 1) {
    byId("methodNotes").textContent = live.map((era) =>
      `${era.label}${era.commit ? " (" + era.commit.slice(0, 7) + ")" : ""} is live.`
    ).join(" ");
    return;
  }
  byId("methodNotes").textContent =
    data.methodSince === null
      ? data.tag +
        commitTag +
        " is waiting for its first deployment. Trades stay in the preceding period until that deployment."
      : data.tag +
        commitTag +
        " began on " +
        dateAt(data.methodSince, { dateStyle: "medium", timeStyle: "short" }) +
        " UTC.";
}

function renderScopeBar() {
  const bar = byId("scopeBar");
  bar.replaceChildren();
  const makeChip = (value, label, countText, { color, live } = {}) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "scope-chip";
    btn.dataset.scope = value;
    btn.setAttribute("aria-pressed", String(activeScope === value));
    if (color) btn.style.setProperty("--era-color", color);
    if (color) {
      const dot = span("span", "chip-dot", "");
      dot.setAttribute("aria-hidden", "true");
      btn.append(dot);
    }
    btn.append(span("span", "", label));
    if (live) btn.append(span("span", "live-tag", "LIVE"));
    if (countText) btn.append(span("span", "chip-count", countText));
    btn.addEventListener("click", () => {
      const target =
        activeScope === value && value !== "all" ? "all" : value;
      setScope(target, { autoFrame: true });
    });
    btn.addEventListener("pointerenter", () => {
      if (color) highlightEra(value);
    });
    btn.addEventListener("pointerleave", () => {
      if (hoveredEra === value) highlightEra(null);
    });
    return btn;
  };

  bar.append(
    makeChip("all", "Entire account", String(results.length)),
    makeChip(
      "verified",
      "All bots",
      String(results.filter((r) => r.verified).length),
    ),
  );
  if (eras.length) {
    const workers = document.createElement("div");
    workers.className = "scope-workers";
    bar.append(workers);
    for (const era of [...eras].reverse()) {
      const countParts = [];
      if (era.deals.length || !era.openMarkets) countParts.push(String(era.deals.length));
      if (era.openMarkets) countParts.push(`${era.openMarkets} open`);
      workers.append(
        makeChip(era.tag, era.label, countParts.join(" · "), {
          color: era.color,
          live: era.live,
        }),
      );
    }
  }
}

function updateVersionMeta() {
  const el = byId("versionMeta");
  if (activeScope === "all") {
    el.hidden = true;
    return;
  }
  if (activeScope === "verified") {
    el.textContent = "Ledger-matched across all bot versions";
    el.hidden = false;
    return;
  }
  const era = eraByTag(activeScope);
  if (!era) {
    el.hidden = true;
    return;
  }
  el.replaceChildren();
  if (era.live) {
    const dot = span("span", "live-dot", "");
    dot.setAttribute("aria-hidden", "true");
    el.append(dot);
  }
  const parts = [];
  if (era.family) parts.push(era.family);
  if (era.release) parts.push(era.release);
  if (era.since != null)
    parts.push("Since " + shortDayFormat.format(era.since * 1000));
  if (era.commit) parts.push(era.commit.slice(0, 7));
  if (era.openMarkets)
    parts.push(`${era.openMarkets} open`);
  el.append(document.createTextNode(parts.join(" · ") || era.label));
  el.hidden = false;
}

function getTimelineBounds() {
  const maxTs = Math.max(data.checked, ...results.map(endpointTime));
  const pool = scoped.length ? scoped : results;
  const times = pool.map(endpointTime);
  for (const r of pool) {
    if (r.history?.opened) times.push(r.history.opened);
  }
  for (const era of eras) {
    if (
      era.since != null &&
      (activeScope === "all" ||
        activeScope === "verified" ||
        era.tag === activeScope)
    )
      times.push(era.since);
  }
  const minTs = times.length ? Math.min(...times) : maxTs - 7 * day;
  return { minTs: Math.min(minTs, maxTs - day), maxTs };
}

function getWindow() {
  const bounds = getTimelineBounds();
  if (!days) {
    return {
      start: -Infinity,
      end: bounds.maxTs,
      span: 0,
      minEnd: bounds.maxTs,
      maxEnd: bounds.maxTs,
      isLatest: true,
      bounds,
    };
  }
  const spanSec = days * day;
  const minEnd = Math.min(bounds.maxTs, bounds.minTs + spanSec);
  const end = clamp(windowEnd ?? bounds.maxTs, minEnd, bounds.maxTs);
  return {
    start: end - spanSec,
    end,
    span: spanSec,
    minEnd,
    maxEnd: bounds.maxTs,
    isLatest: bounds.maxTs - end < 60,
    bounds,
  };
}

function setWindowEnd(nextEnd, { updateApyNow = true } = {}) {
  const win = getWindow();
  if (!days) return;
  windowEnd = clamp(nextEnd, win.minEnd, win.maxEnd);
  if (win.maxEnd - windowEnd < 60) windowEnd = null;
  draw();
  if (updateApyNow) updateApy();
}

function renderOutcomes(rows, win) {
  const won = rows.filter((r) => r.pnl > 0).length;
  const lost = rows.filter((r) => r.pnl < 0).length;
  const flat = rows.length - lost - won;
  const winPct = rows.length ? (100 * won) / rows.length : 0;
  let periodText = "All time";
  if (days) {
    periodText = win.isLatest
      ? `Past ${days === 1 ? "24 hours" : days + " days"}`
      : `${shortDayFormat.format(win.start * 1000)} – ${shortDayFormat.format(win.end * 1000)} (${days}D)`;
  }
  byId("outcomePeriod").textContent = periodText;
  byId("winRate").textContent = rows.length ? Math.round(winPct) + "%" : "—";
  byId("wins").textContent = won;
  byId("losses").textContent = lost;
  byId("flats").textContent = flat;
  const ringSvg = byId("ringSvg");
  if (!ringSvg) return;
  ringSvg.replaceChildren();
  const radius = 40;
  const circ = 2 * Math.PI * radius;
  svg(
    "circle",
    {
      cx: 50,
      cy: 50,
      r: radius,
      fill: "none",
      stroke: "#e1e6db",
      "stroke-width": 11,
    },
    ringSvg,
  );
  if (!rows.length) return;
  const group = svg("g", { transform: "rotate(-90 50 50)" }, ringSvg);
  let offset = 0;
  for (const [count, stroke] of [
    [won, "#247053"],
    [lost, "#bf4d3b"],
    [flat, "#c2c9b6"],
  ]) {
    if (!count) continue;
    const len = (count / rows.length) * circ;
    svg(
      "circle",
      {
        cx: 50,
        cy: 50,
        r: radius,
        fill: "none",
        stroke,
        "stroke-width": 11,
        "stroke-dasharray": `${len.toFixed(3)} ${circ.toFixed(3)}`,
        "stroke-dashoffset": (-offset).toFixed(3),
      },
      group,
    );
    offset += len;
  }
}

function renderScrubberSpark(bounds) {
  const spark = byId("scrubberSpark");
  if (!spark) return;
  spark.replaceChildren();
  const series = performanceSeries(scoped, -Infinity, bounds.maxTs).points;
  if (!series.length) return;
  const { minTs, maxTs } = bounds;
  const totalSpan = Math.max(1, maxTs - minTs);
  const pts = [{ t: minTs, v: 0 }, ...series, { t: maxTs, v: series[series.length - 1].v }];
  let low = 0;
  let high = 0;
  for (const p of pts) {
    low = Math.min(low, p.v);
    high = Math.max(high, p.v);
  }
  const range = Math.max(1, high - low);
  const sx = (t) => clamp(((t - minTs) / totalSpan) * 100, 0, 100);
  const sy = (v) => 21 - ((v - low) / range) * 18;
  const zy = sy(0);
  svg(
    "line",
    { x1: 0, x2: 100, y1: zy.toFixed(2), y2: zy.toFixed(2), class: "scrubber-zero" },
    spark,
  );
  const d = pts
    .map((p, i) => (i ? "L" : "M") + sx(p.t).toFixed(2) + " " + sy(p.v).toFixed(2))
    .join(" ");
  svg("path", { d, fill: "none", class: "scrubber-line" }, spark);
}

function renderWindowNav(win) {
  const nav = byId("windowNav");
  if (!days) {
    nav.hidden = true;
    return;
  }
  nav.hidden = false;
  const fmt = days <= 3 ? shortDayTimeFormat : shortDayFormat;
  byId("windowLabel").textContent = `${fmt.format(win.start * 1000)} – ${fmt.format(win.end * 1000)}`;
  byId("panLeft").disabled = win.end <= win.minEnd + 1;
  byId("panRight").disabled = win.isLatest;
  byId("panLatest").hidden = win.isLatest;

  const { minTs, maxTs } = win.bounds;
  const totalSpan = Math.max(1, maxTs - minTs);
  const erasEl = byId("scrubberEras");
  erasEl.replaceChildren();
  for (const era of eras) {
    if (era.since == null) continue;
    const s = clamp(era.since, minTs, maxTs);
    const u = clamp(era.until ?? maxTs, s, maxTs);
    if (u <= s) continue;
    const seg = span("span", "scrubber-era", "");
    seg.style.left = ((s - minTs) / totalSpan) * 100 + "%";
    seg.style.width = ((u - s) / totalSpan) * 100 + "%";
    seg.style.background = era.color;
    erasEl.append(seg);
  }
  renderScrubberSpark(win.bounds);
  const thumb = byId("scrubberThumb");
  const leftFrac = clamp((win.start - minTs) / totalSpan, 0, 1);
  const rightFrac = clamp((win.end - minTs) / totalSpan, 0, 1);
  thumb.style.left = leftFrac * 100 + "%";
  thumb.style.width = Math.max(3, (rightFrac - leftFrac) * 100) + "%";

  const scrubber = byId("scrubber");
  scrubber.setAttribute("aria-valuemin", String(Math.round(win.minEnd)));
  scrubber.setAttribute("aria-valuemax", String(Math.round(win.maxEnd)));
  scrubber.setAttribute("aria-valuenow", String(Math.round(win.end)));
  scrubber.setAttribute("aria-valuetext", byId("windowLabel").textContent);
}

function highlightEra(tag) {
  hoveredEra = tag;
  for (const node of byId("plot").querySelectorAll("[data-era]")) {
    node.classList.toggle("hovered", Boolean(tag) && node.dataset.era === tag);
  }
}

function showEraTip(era, px) {
  const tip = byId("tip");
  const count = era.deals.length;
  const open = era.openMarkets
    ? ` · ${era.openMarkets} open`
    : "";
  const live = era.live ? "LIVE · " : "";
  const family = era.family ? `${era.family} · ` : "";
  tip.style.left = "0px";
  tip.textContent = `${live}${era.label} · ${family}${cash(era.pnl)} (${count} ${count === 1 ? "deal" : "deals"}${open})`;
  tip.hidden = false;
  const plotW = byId("plot").getBoundingClientRect().width;
  tip.style.left =
    Math.max(4, Math.min(plotW - tip.offsetWidth - 4, px - tip.offsetWidth / 2)) +
    "px";
  tip.style.top = "30px";
}

function layoutAndDrawEraTags(plot, visibleEras, { start, end, left, right, top, bottom, x }) {
  if (!visibleEras.length) return;
  const laneG = svg("g", { class: "era-annotations" }, plot);
  const defs = plot.querySelector("defs") ?? svg("defs", {}, plot);
  const clipId = "plot-era-clip";
  const clip = svg("clipPath", { id: clipId }, defs);
  svg("rect", { x: left, y: top, width: Math.max(0, right - left), height: Math.max(0, bottom - top) }, clip);
  const bandsG = svg("g", { "clip-path": `url(#${clipId})` }, laneG);

  const candidates = [];
  for (const era of visibleEras) {
    if (era.since == null) continue;
    const x1 = clamp(x(Math.max(start, era.since)), left, right);
    const x2 = clamp(x(Math.min(end, era.until ?? end)), left, right);
    const selected = activeScope === era.tag;
    const hovered = hoveredEra === era.tag;
    const stateCls = (selected ? " active" : "") + (hovered ? " hovered" : "");
    if (x2 > x1) {
      svg(
        "rect",
        {
          class: "era-band" + stateCls,
          "data-era": era.tag,
          x: x1,
          y: top,
          width: x2 - x1,
          height: bottom - top,
          fill: era.color,
        },
        bandsG,
      );
      svg(
        "line",
        {
          class: "era-rail" + stateCls,
          "data-era": era.tag,
          x1,
          x2,
          y1: top,
          y2: top,
          stroke: era.color,
        },
        bandsG,
      );
    }
    const inWindowStart = era.since >= start && era.since <= end;
    if (inWindowStart) {
      const px = x(era.since);
      svg(
        "line",
        {
          class: "era-guide" + stateCls,
          "data-era": era.tag,
          x1: px,
          x2: px,
          y1: top,
          y2: bottom,
          stroke: era.color,
          "stroke-dasharray": "3 3",
        },
        laneG,
      );
      svg(
        "circle",
        {
          cx: px,
          cy: top,
          r: selected || hovered ? 3.8 : 2.8,
          fill: era.color,
          stroke: "#fffefa",
          "stroke-width": 1.2,
        },
        laneG,
      );
      candidates.push({ era, anchorX: px, continuation: false });
    } else if (days > 0 && era.since < start && (!era.until || era.until > start)) {
      candidates.push({ era, anchorX: left, continuation: true });
    }
  }

  if (!candidates.length) return;
  candidates.sort((a, b) => a.anchorX - b.anchorX);
  const avail = right - left;
  const fullEst = candidates.reduce((acc, c) => acc + c.era.label.length * 6.4 + 26, 0);
  const compact = fullEst > avail * 0.88;

  const pillH = 20;
  const pillY = 3;
  const minGap = 4;
  const placed = [];
  let rightCursor = right;
  for (let i = candidates.length - 1; i >= 0; i--) {
    const c = candidates[i];
    const baseText = compact ? compactTagName(c.era.label) : c.era.label;
    const text = (c.continuation ? "← " : "") + baseText;
    const extraDot = c.era.live ? 10 : 0;
    const pw = Math.ceil(text.length * 6.3 + 16 + extraDot);
    const idealLeft = c.continuation ? left : c.anchorX - pw / 2;
    const px = Math.min(idealLeft, rightCursor - pw);
    const clampedX = Math.max(left, px);
    if (clampedX + pw > rightCursor + 0.5) continue;
    placed.push({ ...c, text, pw, px: clampedX });
    rightCursor = clampedX - minGap;
  }

  for (const item of placed.reverse()) {
    const { era, anchorX, px, pw, text } = item;
    const selected = activeScope === era.tag;
    const hovered = hoveredEra === era.tag;
    const stateCls = (selected ? " active" : "") + (hovered ? " hovered" : "");
    const cx = px + pw / 2;
    if (Math.abs(cx - anchorX) > 3 && !item.continuation) {
      svg(
        "path",
        {
          class: "era-leader" + stateCls,
          "data-era": era.tag,
          d: `M${cx} ${pillY + pillH} L${anchorX} ${top}`,
          fill: "none",
          stroke: era.color,
          "stroke-width": 1,
        },
        laneG,
      );
    }
    const g = svg(
      "g",
      {
        class: "era-pill" + stateCls,
        "data-era": era.tag,
        style: `--pill-color:${era.color}`,
        tabindex: "0",
        role: "button",
        "aria-pressed": String(selected),
        "aria-label": `${era.label}${era.live ? " (Live)" : ""}. Click to filter by this bot version.`,
      },
      laneG,
    );
    svg(
      "rect",
      {
        x: px,
        y: pillY,
        width: pw,
        height: pillH,
        rx: 10,
        "stroke-width": selected ? 1.5 : 1.15,
      },
      g,
    );
    let textX = px + pw / 2;
    if (era.live) {
      svg(
        "circle",
        {
          class: "era-pill-live",
          cx: px + 10,
          cy: pillY + pillH / 2,
          r: 3.2,
        },
        g,
      );
      textX += 5;
    }
    svg(
      "text",
      {
        x: textX,
        y: pillY + 13.5,
        "text-anchor": "middle",
      },
      g,
      text,
    );
    g.addEventListener("pointerdown", (e) => e.stopPropagation());
    g.addEventListener("pointerenter", () => {
      if (inspection) inspection.marker.setAttribute("visibility", "hidden");
      highlightEra(era.tag);
      showEraTip(era, cx);
    });
    g.addEventListener("pointerleave", () => {
      if (hoveredEra === era.tag) {
        highlightEra(null);
        hideTip();
      }
    });
    g.addEventListener("click", (e) => {
      e.stopPropagation();
      highlightEra(null);
      byId("tip").hidden = true;
      setScope(activeScope === era.tag ? "all" : era.tag, { autoFrame: true });
    });
    g.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" && e.key !== " ") return;
      e.preventDefault();
      highlightEra(null);
      byId("tip").hidden = true;
      setScope(activeScope === era.tag ? "all" : era.tag, { autoFrame: true });
    });
  }
}

function draw() {
  if (!data) return;
  const plot = byId("plot");
  if (!hoveredEra) byId("tip").hidden = true;
  inspection = null;
  const win = getWindow();
  renderWindowNav(win);
  const { points: bookings, total, contributing } = performanceSeries(
    scoped,
    days ? win.start : -Infinity,
    win.end,
  );
  const start = days
    ? win.start
    : bookings.length
      ? bookings[0].t - 1
      : win.end - day;
  const end = win.end;
  renderOutcomes(contributing, win);
  const windowEl = byId("windowResult");
  windowEl.textContent = "Period P&L  " + cash(total);
  windowEl.classList.remove("pos", "neg");
  if (signClass(total)) windowEl.classList.add(signClass(total));
  const neg = total < 0;
  const lineKey = document.querySelector(".line-key");
  if (lineKey) lineKey.style.background = neg ? "#a44636" : "#367456";

  plot.classList.toggle("pannable", days > 0);
  const w = Math.round(plot.getBoundingClientRect().width),
    h = Math.round(plot.getBoundingClientRect().height);
  if (w < 1 || h < 1) return;
  plot.replaceChildren();
  plot.setAttribute("viewBox", `0 0 ${w} ${h}`);
  plot.setAttribute(
    "aria-label",
    `Cumulative profit. ${contributing.length} deals, period P&L ${cash(total)}. Use arrow keys to inspect dates.`,
  );

  const visibleEras = eras.filter((era) => {
    if (era.since == null) return false;
    if (activeScope !== "all" && activeScope !== "verified" && era.tag !== activeScope)
      return false;
    return era.since <= end && (era.until == null || era.until >= start);
  });

  if (!bookings.length) {
    const openCount = activeOpenMarkets();
    svg(
      "text",
      { x: w / 2, y: h / 2, "text-anchor": "middle", class: "empty-chart" },
      plot,
      !days && openCount > 0
        ? `No closed deals yet · ${openCount} open market${openCount === 1 ? "" : "s"}`
        : "No deals in this period",
    );
    return;
  }

  const tagsByTime = new Map();
  for (const deal of contributing) {
    const t = endpointTime(deal);
    if (deal.releaseTag && !tagsByTime.has(t)) tagsByTime.set(t, deal.releaseTag);
    if (deal.crashAt != null && !tagsByTime.has(deal.crashAt) && deal.releaseTag)
      tagsByTime.set(deal.crashAt, deal.releaseTag);
  }
  const points = [
    { t: start, v: 0, tag: eraAtTimestamp(start)?.tag ?? null },
    ...bookings.map((p) => ({
      ...p,
      tag: tagsByTime.get(p.t) ?? eraAtTimestamp(p.t)?.tag ?? null,
    })),
  ];
  const values = points.map((p) => p.v / data.unit);
  const min = Math.min(0, ...values),
    max = Math.max(0, ...values);
  const rough = Math.max((max - min) / 4, 0.01);
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 2.5, 5, 10].find((n) => n >= rough / power) * power;
  const low = min === max ? -step : Math.floor(min / step) * step;
  const high = min === max ? step : Math.ceil(max / step) * step;
  const yTicks = [];
  for (let v = low, i = 0; v <= high + step / 100 && i < 12; v += step, i++) {
    const labelText =
      (v < -1e-8 ? "−" : "") +
      "$" +
      Math.abs(v).toLocaleString("en-US", { maximumFractionDigits: 2 });
    yTicks.push({ v, labelText });
  }
  const maxLabelLen = Math.max(...yTicks.map((t) => t.labelText.length), 4);
  const left = Math.max(46, Math.ceil(maxLabelLen * 7.4 + 14)),
    right = w - 9,
    top = visibleEras.length ? 36 : 12,
    bottom = h - 27;
  const x = (t) =>
    left + ((right - left) * (t - start)) / Math.max(1, end - start);
  const y = (v) =>
    bottom - ((bottom - top) * (v / data.unit - low)) / (high - low);

  const defs = svg("defs", {}, plot);
  const zeroStop = clamp((y(0) - top) / Math.max(1, bottom - top), 0, 1);
  const zeroPct = (zeroStop * 100).toFixed(2) + "%";
  const grad = svg(
    "linearGradient",
    {
      id: "wash",
      x1: 0,
      y1: top,
      x2: 0,
      y2: bottom,
      gradientUnits: "userSpaceOnUse",
    },
    defs,
  );
  svg("stop", { offset: "0%", "stop-color": "#237356", "stop-opacity": 0.25 }, grad);
  svg("stop", { offset: zeroPct, "stop-color": "#237356", "stop-opacity": 0.04 }, grad);
  svg("stop", { offset: zeroPct, "stop-color": "#b54534", "stop-opacity": 0.04 }, grad);
  svg("stop", { offset: "100%", "stop-color": "#b54534", "stop-opacity": 0.24 }, grad);

  const lineGrad = svg(
    "linearGradient",
    {
      id: "lineGrad",
      x1: 0,
      y1: top,
      x2: 0,
      y2: bottom,
      gradientUnits: "userSpaceOnUse",
    },
    defs,
  );
  svg("stop", { offset: "0%", "stop-color": "#237356" }, lineGrad);
  svg("stop", { offset: zeroPct, "stop-color": "#237356" }, lineGrad);
  svg("stop", { offset: zeroPct, "stop-color": "#b54534" }, lineGrad);
  svg("stop", { offset: "100%", "stop-color": "#b54534" }, lineGrad);

  layoutAndDrawEraTags(plot, visibleEras, {
    start,
    end,
    left,
    right,
    top,
    bottom,
    x,
  });

  for (const { v, labelText } of yTicks) {
    const py = y(v * data.unit);
    svg(
      "line",
      {
        x1: left,
        x2: right,
        y1: py,
        y2: py,
        stroke: Math.abs(v) < 1e-8 ? "#aebead" : "#dce3d8",
        "stroke-dasharray": "3 4",
      },
      plot,
    );
    svg(
      "text",
      { x: left - 8, y: py + 4, "text-anchor": "end" },
      plot,
      labelText,
    );
  }
  const maxTicks = w < 400 ? 3 : 5;
  const duration = end - start;
  const intraday = duration < day;
  const ticks = intraday
    ? maxTicks
    : Math.min(maxTicks, Math.floor(duration / day) + 1);
  const tickDate = new Intl.DateTimeFormat(
    undefined,
    intraday
      ? { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }
      : { month: "short", day: "numeric" },
  );
  for (let i = 0; i < ticks; i++) {
    const t = start + (i * (end - start)) / Math.max(1, ticks - 1);
    svg(
      "text",
      {
        x: x(t),
        y: h - 4,
        "text-anchor": i === 0 ? "start" : i === ticks - 1 ? "end" : "middle",
      },
      plot,
      tickDate.format(t * 1000),
    );
  }
  const path =
    points
      .map((p, i) =>
        i === 0 ? `M${x(p.t)} ${y(p.v)}` : `H${x(p.t)}V${y(p.v)}`,
      )
      .join(" ") +
    "H" +
    right;
  svg("path", { d: path + `V${y(0)}H${left}Z`, fill: "url(#wash)" }, plot);
  svg(
    "path",
    {
      d: path,
      fill: "none",
      stroke: "url(#lineGrad)",
      "stroke-width": 2.6,
      "stroke-linejoin": "round",
      "stroke-linecap": "round",
    },
    plot,
  );
  if (win.isLatest) {
    svg(
      "circle",
      {
        class: "end-pulse",
        cx: right,
        cy: y(total),
        r: 9,
        fill: neg ? "#b54534" : "#237356",
        "fill-opacity": 0.2,
      },
      plot,
    );
  }
  svg(
    "circle",
    {
      cx: right,
      cy: y(total),
      r: 4.5,
      fill: neg ? "#a44636" : "#237356",
      stroke: "white",
      "stroke-width": 2,
    },
    plot,
  );
  const marker = svg("g", { visibility: "hidden" }, plot);
  const hair = svg(
    "line",
    { y1: top, y2: bottom, stroke: "#6c8978", "stroke-dasharray": "3 3" },
    marker,
  );
  const ball = svg(
    "circle",
    {
      r: 4,
      fill: neg ? "#923a2c" : "#244e40",
      stroke: "white",
      "stroke-width": 1.5,
    },
    marker,
  );
  inspection = {
    points,
    x,
    y,
    w,
    top,
    start,
    end,
    left,
    right,
    span: win.span,
    marker,
    hair,
    ball,
  };
  activePoint = points.length - 1;
}

function inspect(index) {
  if (!inspection || hoveredEra) return;
  const { points, x, y, w, top, marker, hair, ball } = inspection;
  activePoint = Math.max(0, Math.min(index, points.length - 1));
  const p = points[activePoint],
    px = x(p.t),
    py = y(p.v),
    tip = byId("tip");
  marker.setAttribute("visibility", "visible");
  hair.setAttribute("x1", px);
  hair.setAttribute("x2", px);
  ball.setAttribute("cx", px);
  ball.setAttribute("cy", py);
  const tagSuffix = p.tag ? " · " + p.tag : "";
  tip.style.left = "0px";
  tip.textContent =
    localCloseTime.format(p.t * 1000) + " · " + cash(p.v) + tagSuffix;
  tip.hidden = false;
  tip.style.left =
    Math.max(4, Math.min(w - tip.offsetWidth - 4, px - tip.offsetWidth / 2)) + "px";
  tip.style.top = (py < top + 36 ? py + 12 : py - 36) + "px";
}
function hideTip() {
  if (inspection) inspection.marker.setAttribute("visibility", "hidden");
  if (!hoveredEra) byId("tip").hidden = true;
}
function plotPointer(e) {
  if (!inspection || hoveredEra) return;
  const { points, x } = inspection,
    px = e.clientX - byId("plot").getBoundingClientRect().left;
  let i = 0;
  while (i + 1 < points.length && x(points[i + 1].t) <= px) i++;
  inspect(i);
}

const plotEl = byId("plot");
plotEl.addEventListener("pointerdown", (e) => {
  if (e.button !== 0 || !inspection || !days) {
    plotPointer(e);
    return;
  }
  const { left, right } = inspection;
  const win = getWindow();
  dragState = {
    pointerId: e.pointerId,
    startX: e.clientX,
    startEnd: win.end,
    pxSpan: Math.max(1, right - left),
    winSpan: win.span,
    moved: false,
    raf: 0,
    lastEnd: win.end,
  };
  plotEl.setPointerCapture(e.pointerId);
});
plotEl.addEventListener("pointermove", (e) => {
  if (dragState && e.pointerId === dragState.pointerId) {
    const dx = e.clientX - dragState.startX;
    if (!dragState.moved && Math.abs(dx) > 4) {
      dragState.moved = true;
      plotEl.classList.add("dragging");
      hideTip();
    }
    if (dragState.moved) {
      const dt = -(dx / dragState.pxSpan) * dragState.winSpan;
      dragState.lastEnd = dragState.startEnd + dt;
      if (!dragState.raf) {
        dragState.raf = requestAnimationFrame(() => {
          if (!dragState) return;
          dragState.raf = 0;
          setWindowEnd(dragState.lastEnd, { updateApyNow: false });
        });
      }
    }
    return;
  }
  plotPointer(e);
});
function endPlotDrag(e) {
  if (!dragState || e.pointerId !== dragState.pointerId) return;
  if (dragState.raf) cancelAnimationFrame(dragState.raf);
  const wasMoved = dragState.moved;
  const finalEnd = dragState.lastEnd;
  dragState = null;
  plotEl.classList.remove("dragging");
  if (wasMoved) {
    setWindowEnd(finalEnd, { updateApyNow: true });
  } else {
    plotPointer(e);
  }
}
plotEl.addEventListener("pointerup", endPlotDrag);
plotEl.addEventListener("pointercancel", (e) => {
  if (dragState && e.pointerId === dragState.pointerId) {
    if (dragState.raf) cancelAnimationFrame(dragState.raf);
    dragState = null;
    plotEl.classList.remove("dragging");
  }
  hideTip();
});
plotEl.addEventListener("pointerleave", (e) => {
  if (!dragState && e.pointerType !== "touch") {
    if (hoveredEra) highlightEra(null);
    hideTip();
  }
});
plotEl.addEventListener(
  "wheel",
  (e) => {
    if (!days || !data) return;
    const delta =
      Math.abs(e.deltaX) > Math.abs(e.deltaY)
        ? e.deltaX
        : e.shiftKey
          ? e.deltaY
          : 0;
    if (!delta) return;
    e.preventDefault();
    const win = getWindow();
    const pxSpan = inspection ? Math.max(1, inspection.right - inspection.left) : 500;
    setWindowEnd(win.end + (delta / pxSpan) * win.span, { updateApyNow: false });
    clearTimeout(wheelApyTimer);
    wheelApyTimer = setTimeout(updateApy, 150);
  },
  { passive: false },
);
plotEl.addEventListener("focus", () => inspect(activePoint));
plotEl.addEventListener("blur", hideTip);
plotEl.addEventListener("keydown", (e) => {
  if (e.key === "Escape") return hideTip();
  if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return;
  e.preventDefault();
  if (e.key === "Home") inspect(0);
  else if (e.key === "End") inspect(inspection ? inspection.points.length - 1 : 0);
  else inspect(activePoint + (e.key === "ArrowRight" ? 1 : -1));
});

const scrubberEl = byId("scrubber");
function scrubberEndFromClientX(clientX, offsetFrac = 0.5) {
  const rect = scrubberEl.getBoundingClientRect();
  const { bounds, span: winSpan } = getWindow();
  const totalSpan = Math.max(1, bounds.maxTs - bounds.minTs);
  const frac = clamp((clientX - rect.left) / Math.max(1, rect.width), 0, 1);
  return bounds.minTs + frac * totalSpan + (1 - offsetFrac) * winSpan;
}
scrubberEl.addEventListener("pointerdown", (e) => {
  if (e.button !== 0 || !days || !data) return;
  const thumb = byId("scrubberThumb").getBoundingClientRect();
  let offsetFrac = 0.5;
  if (e.clientX >= thumb.left && e.clientX <= thumb.right) {
    offsetFrac = (e.clientX - thumb.left) / Math.max(1, thumb.width);
  }
  scrubberDrag = { pointerId: e.pointerId, offsetFrac };
  scrubberEl.classList.add("dragging");
  scrubberEl.setPointerCapture(e.pointerId);
  setWindowEnd(scrubberEndFromClientX(e.clientX, offsetFrac), {
    updateApyNow: false,
  });
});
scrubberEl.addEventListener("pointermove", (e) => {
  if (!scrubberDrag || e.pointerId !== scrubberDrag.pointerId) return;
  setWindowEnd(scrubberEndFromClientX(e.clientX, scrubberDrag.offsetFrac), {
    updateApyNow: false,
  });
});
function endScrubberDrag(e) {
  if (!scrubberDrag || e.pointerId !== scrubberDrag.pointerId) return;
  scrubberDrag = null;
  scrubberEl.classList.remove("dragging");
  updateApy();
}
scrubberEl.addEventListener("pointerup", endScrubberDrag);
scrubberEl.addEventListener("pointercancel", endScrubberDrag);
scrubberEl.addEventListener("keydown", (e) => {
  if (!days || !data) return;
  if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return;
  e.preventDefault();
  const win = getWindow();
  if (e.key === "Home") setWindowEnd(win.minEnd);
  else if (e.key === "End") setWindowEnd(win.maxEnd);
  else setWindowEnd(win.end + (e.key === "ArrowRight" ? 0.25 : -0.25) * win.span);
});

byId("panLeft").addEventListener("click", () => {
  const win = getWindow();
  setWindowEnd(win.end - win.span * 0.5);
});
byId("panRight").addEventListener("click", () => {
  const win = getWindow();
  setWindowEnd(win.end + win.span * 0.5);
});
byId("panLatest").addEventListener("click", () => {
  windowEnd = null;
  draw();
  updateApy();
});

function renderList() {
  const items = visible.slice(page * pageSize, (page + 1) * pageSize);
  const list = byId("rows");
  const key = document.querySelector(".history-key");
  if (key) key.hidden = !items.length;
  list.replaceChildren();
  list.start = page * pageSize + 1;
  for (const deal of items) list.append(renderDealCard(deal));
  if (!items.length) {
    const resultVal = byId("result").value;
    const searchVal = byId("search").value;
    const openCount = activeOpenMarkets();
    let msg;
    if (resultVal === "provisional") {
      msg = "No open positions meet the 99% loss rule in this view.";
    } else if (!scoped.length && resultVal === "all" && !searchVal) {
      msg =
        openCount > 0
          ? `${openCount} open market${openCount === 1 ? " is" : "s are"} currently running. Deals appear here once closed or if a 99% loss triggers.`
          : "No closed deals or provisional losses in this view yet.";
    } else {
      msg = "No deals match these filters.";
    }
    const emptyItem = span("li", "empty", msg);
    if (scoped.length > 0) {
      const reset = document.createElement("button");
      reset.type = "button";
      reset.className = "reset-filters";
      reset.textContent = "Reset filters";
      reset.addEventListener("click", () => {
        byId("search").value = "";
        byId("result").value = "all";
        filterList();
      });
      emptyItem.append(document.createElement("br"), reset);
    }
    list.append(emptyItem);
  }
  byId("prev").disabled = page === 0;
  byId("next").disabled = (page + 1) * pageSize >= visible.length;
  byId("pageInfo").textContent = items.length
    ? `${page * pageSize + 1}–${page * pageSize + items.length} of ${visible.length} deals`
    : "0 deals";
}

function renderOpenPositions() {
  const panel = byId("openPanel");
  const rowsEl = byId("openRows");
  if (!panel || !rowsEl) return;
  const allOpen = data?.openPositions ?? [];
  const items = allOpen.filter((item) => {
    if (activeScope === "all") return true;
    if (activeScope === "verified") return item.verified;
    return item.releaseTag === activeScope;
  });
  panel.hidden = !items.length;
  rowsEl.replaceChildren();
  if (!items.length) return;
  let totalRealized = 0;
  let totalUnrealized = 0;
  let hasUnrealized = false;
  for (const item of items) {
    if (item.realizedPnl) totalRealized += item.realizedPnl;
    if (item.unrealizedPnl != null) {
      totalUnrealized += item.unrealizedPnl;
      hasUnrealized = true;
    }
  }
  const subParts = [scopeDisplayName(activeScope), "Entry, live mark & active shares"];
  if (totalRealized) subParts.push(`${cash(totalRealized)} realized on open markets`);
  if (hasUnrealized) subParts.push(`${cash(totalUnrealized)} open`);
  byId("openSubtitle").textContent = subParts.join(" · ");
  byId("openMeta").textContent =
    `${items.length} open ${items.length === 1 ? "market" : "markets"}`;
  for (const item of items) rowsEl.append(renderOpenPositionCard(item));
}

function filterList(preservePage = false) {
  if (!data) return;
  const term = byId("search").value.toLocaleLowerCase().trim(),
    result = byId("result").value;
  visible = scoped.filter(
    (r) =>
      r.market.toLocaleLowerCase().includes(term) &&
      (result === "all" ||
        (result === "crash" && r.crashAt != null) ||
        (result === "provisional" && r.markedAt != null) ||
        (result === "final" && r.closed != null) ||
        (result === "settled" &&
          r.closed != null &&
          closeReason(r) === "settlement") ||
        (result === "win" && r.pnl > 0) ||
        (result === "loss" && r.pnl < 0) ||
        (result === "flat" && r.pnl === 0) ||
        (result === "yes" &&
          r.positions?.some(
            (p) => classifyOutcome(p.outcome).kind === "pos-yes",
          )) ||
        (result === "no" &&
          r.positions?.some(
            (p) => classifyOutcome(p.outcome).kind === "pos-no",
          )) ||
        (result === "paired" && (r.positions?.length ?? r.legs) > 1)),
  );
  const maxPage = Math.max(0, Math.ceil(visible.length / pageSize) - 1);
  page = preservePage === true ? Math.min(page, maxPage) : 0;
  renderList();
  updateApy();
}

function updateApy() {
  const win = getWindow();
  const rows = days
    ? visible.filter((r) => {
        const t = endpointTime(r);
        return t >= win.start && t <= win.end;
      })
    : visible;
  const openCount =
    byId("result").value === "all" && !byId("search").value && win.isLatest
      ? activeOpenMarkets()
      : 0;
  renderApyCard(dealApy.calculate(rows, data.externalFlows), openCount);
}

function syncUrlTag(scopeValue) {
  try {
    const url = new URL(location.href);
    if (scopeValue === "all") url.searchParams.delete("tag");
    else url.searchParams.set("tag", scopeValue);
    history.replaceState(null, "", url);
  } catch {}
}

function setScope(nextScope, { preservePage = false, autoFrame = false } = {}) {
  if (!data) return;
  if (
    nextScope !== "all" &&
    nextScope !== "verified" &&
    !eraByTag(nextScope)
  )
    nextScope = "all";
  activeScope = nextScope;
  updateSummary();
  if (activeScope === "all") scoped = results;
  else if (activeScope === "verified")
    scoped = results.filter((r) => r.verified);
  else scoped = results.filter((r) => r.releaseTag === activeScope);

  if (autoFrame && days > 0) {
    const win = getWindow();
    const hasDealInWindow = scoped.some((r) => {
      const t = endpointTime(r);
      return t >= win.start && t <= win.end;
    });
    if (!hasDealInWindow) {
      const latestTs = scoped.length
        ? Math.max(...scoped.map(endpointTime))
        : eraByTag(activeScope)?.since ?? win.maxEnd;
      const targetEnd = clamp(
        latestTs + win.span * 0.12,
        win.minEnd,
        win.maxEnd,
      );
      windowEnd = win.maxEnd - targetEnd < 60 ? null : targetEnd;
    }
  }

  for (const chip of byId("scopeBar").querySelectorAll(".scope-chip")) {
    const selected = chip.dataset.scope === activeScope;
    chip.setAttribute("aria-pressed", String(selected));
    const strip = chip.parentElement;
    if (selected && strip.classList.contains("scope-workers")) {
      const left = chip.offsetLeft - strip.scrollLeft;
      if (left < 0 || left + chip.offsetWidth > strip.clientWidth) {
        strip.scrollLeft = chip.offsetLeft - (strip.clientWidth - chip.offsetWidth) / 2;
      }
    }
  }
  updateVersionMeta();
  byId("ledgerDesc").textContent =
    `${scopeDisplayName(activeScope)} · ${scoped.length} counted${openMarketLabel(activeScope)} · Newest first · Your local time`;
  syncUrlTag(activeScope);
  draw();
  renderOpenPositions();
  filterList(preservePage === true);
}

byId("latestCard").addEventListener("click", () => {
  const featured = featuredEra();
  if (!featured) return;
  const next = activeScope === featured.tag ? "all" : featured.tag;
  setScope(next, { autoFrame: true });
  byId("performance").scrollIntoView({ behavior: "smooth", block: "start" });
});
byId("latestCard").addEventListener("keydown", (e) => {
  if (e.key !== "Enter" && e.key !== " ") return;
  e.preventDefault();
  byId("latestCard").click();
});
byId("search").addEventListener("input", () => filterList(false));
byId("result").addEventListener("change", () => filterList(false));
function turnPage(delta) {
  page += delta;
  renderList();
  byId("ledger-title").focus({ preventScroll: true });
  byId("ledger").scrollIntoView({ block: "start", behavior: "instant" });
}
byId("prev").addEventListener("click", () => turnPage(-1));
byId("next").addEventListener("click", () => turnPage(1));
for (const button of document.querySelectorAll("[data-days]"))
  button.addEventListener("click", () => {
    days = Number(button.dataset.days);
    if (!days) windowEnd = null;
    for (const other of document.querySelectorAll("[data-days]"))
      other.setAttribute("aria-pressed", String(button === other));
    if (data) {
      draw();
      updateApy();
    }
  });
byId("about").addEventListener("click", () => byId("notes").showModal());
byId("close").addEventListener("click", () => byId("notes").close());
byId("notes").addEventListener("click", (e) => {
  if (e.target === byId("notes")) {
    const r = byId("notes").getBoundingClientRect();
    if (
      e.clientX < r.left ||
      e.clientX > r.right ||
      e.clientY < r.top ||
      e.clientY > r.bottom
    )
      byId("notes").close();
  }
});
new ResizeObserver(draw).observe(byId("plotWrap"));
function notice(text) {
  byId("notice").textContent = text;
  byId("notice").hidden = !text;
}
async function loadSnapshot() {
  try {
    const response = await fetch("deals.json", { cache: "no-cache" });
    if (!response.ok) throw Error("Snapshot unavailable");
    const next = await response.json();
    const marked = next.provisional ?? [];
    if (
      next.version !== 1 ||
      next.unit !== 10000 ||
      typeof next.tag !== "string" ||
      typeof next.commit !== "string" ||
      !Array.isArray(next.deals) ||
      !Number.isSafeInteger(next.checked) ||
      !Array.isArray(marked) ||
      !marked.every(
        (r) =>
          Number.isSafeInteger(r.markedAt) &&
          r.markedAt === next.checked &&
          Number.isSafeInteger(r.pnl) &&
          r.pnl < 0 &&
          typeof r.market === "string" &&
          r.priceRule &&
          typeof r.priceRule.outcome === "string" &&
          Number.isFinite(r.priceRule.entry) &&
          r.priceRule.entry > 0 &&
          Number.isFinite(r.priceRule.mark),
      ) ||
      !next.deals.every(
        (r) =>
          Number.isSafeInteger(r.pnl) &&
          Number.isSafeInteger(r.closed) &&
          typeof r.market === "string",
      )
    )
      throw Error("Invalid snapshot");
    if (!data || data.checked !== next.checked) {
      const firstLoad = !data;
      const wasLatest = firstLoad || !days || getWindow().isLatest;
      data = next;
      results = [...marked, ...next.deals].sort(
        (a, b) => resultTime(b) - resultTime(a),
      );
      eras = normalizedEras();
      if (wasLatest) windowEnd = null;
      renderScopeBar();
      let initialScope = activeScope;
      if (firstLoad) {
        const tag = new URLSearchParams(location.search).get("tag");
        if (tag === "verified" || eraByTag(tag)) initialScope = tag;
      }
      setScope(initialScope, { preservePage: !firstLoad });
    }
    notice(
      Date.now() / 1000 - data.checked > 8 * 3600
        ? "The publisher’s last snapshot is over eight hours old. The figures below are from the time shown in the footer."
        : "",
    );
  } catch {
    notice(
      data
        ? "Refresh unavailable. Showing the last loaded snapshot."
        : "The performance snapshot is unavailable. Please try again shortly.",
    );
    if (!data) {
      byId("pageInfo").textContent = "Data unavailable";
      byId("updated").textContent = "Snapshot unavailable";
      byId("apy-sample").textContent =
        "The performance snapshot is unavailable.";
    }
  }
}
loadSnapshot();
setInterval(
  () => {
    if (!document.hidden) loadSnapshot();
  },
  5 * 60 * 1000,
);
