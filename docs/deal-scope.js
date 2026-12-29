"use strict";

// The two presets are exclusive. Individual tags form a union, including
// releases that currently have only open positions.
function dealScope(eras, requested, openPositions = []) {
  const available = new Map(eras.map((era) => [era.tag, era]));
  const tags = new Set(requested.filter((tag) => available.has(tag)));
  const selected = Array.from(tags, (tag) => available.get(tag));
  const mode = tags.size ? "tags" : requested.includes("verified") ? "verified" : "all";
  const matches = (row) => {
    if (mode === "all") return true;
    if (mode === "verified") return Boolean(row.verified);
    return tags.has(row.releaseTag);
  };
  return {
    mode,
    selected,
    values: mode === "verified" ? ["verified"] : [...tags],
    name: mode === "all" ? "Entire account" : mode === "verified" ? "All bots"
      : selected.map((era) => era.label).join(" + "),
    openMarkets: mode === "tags"
      ? selected.reduce((sum, era) => sum + era.openMarkets, 0)
      : openPositions.filter(matches).length,
    isSelected(value) {
      return mode === "tags" ? tags.has(value) : mode === value;
    },
    matches,
    toggle(value) {
      if (value === "all") return [];
      if (value === "verified") return mode === "verified" ? [] : ["verified"];
      if (tags.has(value)) return [...tags].filter((tag) => tag !== value);
      return [...tags, value];
    },
  };
}

if (typeof module !== "undefined") module.exports = dealScope;
