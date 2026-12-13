"use strict";

async function readDealSnapshot(url) {
  const response = await fetch(url, {
    cache: "no-cache",
    credentials: "omit",
    referrerPolicy: "no-referrer",
    signal: AbortSignal.timeout?.(8000),
  });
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
    next.checked <= 0 ||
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
  return next;
}

async function latestDealSnapshot(hostname) {
  const sources = ["deals.json"];
  // A publisher commit can succeed while the Pages deploy is still queued.
  // Keep local previews and forks isolated from the production account.
  if (hostname === "giladr1979.github.io")
    sources.push(
      "https://raw.githubusercontent.com/GiladR1979/gilad-markets/main/docs/deals.json",
    );
  const responses = await Promise.allSettled(sources.map(readDealSnapshot));
  let latest;
  for (const result of responses) {
    if (
      result.status === "fulfilled" &&
      (!latest || result.value.checked > latest.checked)
    )
      latest = result.value;
  }
  if (!latest) throw Error("No valid snapshot available");
  return latest;
}

if (typeof module !== "undefined") module.exports = latestDealSnapshot;
