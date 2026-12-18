"use strict";

const apyPortraits = {
  commander:
    "Gilad in a suit commanding a Japanese spaceship alongside robot assistants, whisky and bundles of yen on the table.",
  tokyo: "Gilad exploring the streets of Tokyo in sunglasses.",
  programmer: "Gilad at his programming desk, listening to music on AirPods.",
  sweatpants:
    "Gilad working at his computer in worn clothes and training pants.",
  anime: "Gilad sitting in a dark room, watching anime on television.",
  unhoused: "Gilad living on the street with his belongings.",
  skeleton:
    "A skeleton sitting on a public bench with a sign reading “Will code for Hamburger”.",
};

function apyDuration(days) {
  if (days >= 1)
    return new Intl.NumberFormat(undefined, {
      style: "unit",
      unit: "day",
      unitDisplay: "long",
      maximumFractionDigits: 1,
    }).format(days);
  const hours = days * 24;
  if (hours < 1)
    return hours * 60 < 1
      ? "under a minute"
      : new Intl.NumberFormat(undefined, {
          style: "unit",
          unit: "minute",
          unitDisplay: "long",
          maximumFractionDigits: 0,
        }).format(hours * 60);
  return new Intl.NumberFormat(undefined, {
    style: "unit",
    unit: "hour",
    unitDisplay: "long",
    maximumFractionDigits: 1,
  }).format(hours);
}

function formatCompactPercent(percent, { signed = false } = {}) {
  if (percent == null || !Number.isFinite(percent)) return "—";
  if (percent === 0) return "0%";
  const sign = percent < 0 ? "\u2212" : signed ? "+" : "";
  const abs = Math.abs(percent);
  if (abs < 0.01) return `${sign}<0.01%`;
  if (abs < 999.995) {
    const num = Number(abs.toFixed(2));
    return `${sign}${num.toLocaleString("en-US", { maximumFractionDigits: 2 })}%`;
  }
  if (abs < 9999.5) {
    return `${sign}${Math.round(abs).toLocaleString("en-US")}%`;
  }
  const units = [
    [1e3, "K"],
    [1e6, "M"],
    [1e9, "B"],
    [1e12, "T"],
  ];
  for (let i = 0; i < units.length; i += 1) {
    const [div, suffix] = units[i];
    const scaled = abs / div;
    if (scaled < 999.5 || i === units.length - 1) {
      if (scaled >= 999.5 && i === units.length - 1) {
        return percent < 0 ? "<\u2212999T%" : signed ? "+>999T%" : ">999T%";
      }
      const rounded =
        scaled >= 100
          ? Math.round(scaled)
          : scaled >= 10
            ? Number(scaled.toFixed(1))
            : Number(scaled.toFixed(2));
      if (rounded >= 1000 && i < units.length - 1) continue;
      return `${sign}${rounded}${suffix}%`;
    }
  }
  return percent < 0 ? "<\u2212999T%" : signed ? "+>999T%" : ">999T%";
}

function formatApyDisplay(estimate) {
  if (!estimate) return "—";
  if (
    estimate.lossExceedsCapital ||
    estimate.text === "≈−100%" ||
    estimate.percent == null ||
    !Number.isFinite(estimate.percent)
  ) {
    return estimate.text ?? "—";
  }
  return formatCompactPercent(estimate.percent);
}

function formatPeriodDisplay(periodText) {
  if (periodText == null || periodText === "") return "";
  if (typeof periodText !== "string") return String(periodText);
  const normalized = periodText.trim().replace(/\u2212/g, "-").replace(/%$/, "");
  if (!/^[+-]?\d+(?:\.\d+)?(?:e[+-]?\d+)?$/i.test(normalized)) {
    return periodText;
  }
  const num = Number(normalized);
  if (!Number.isFinite(num)) return periodText;
  if (
    !periodText.includes("e") &&
    !periodText.includes("E") &&
    Math.abs(num) >= 0.01 &&
    Math.abs(num) < 1000
  ) {
    return periodText;
  }
  return formatCompactPercent(num, { signed: true });
}

function renderApyCard(estimate, openMarkets = 0) {
  const { text, tier, reason, count, days, missingCount, provisionalCount } =
    estimate;
  const displayText = formatApyDisplay(estimate);
  const card = byId("apy"),
    image = byId("apy-image"),
    value = byId("apy-value");
  const funded = estimate.flowCount > 0;
  card.dataset.tier = tier ?? "unavailable";
  byId("apy-heading").textContent = funded
    ? "Money-weighted bankroll APY"
    : "Estimated bankroll APY";
  if (tier && image.dataset.tier !== tier) {
    image.src = "apy/" + tier + ".webp";
    image.alt = apyPortraits[tier];
    image.dataset.tier = tier;
  }
  image.hidden = !tier;
  value.textContent = displayText;
  value.title = displayText !== text ? text : "";
  if (tier) {
    value.style.setProperty(
      "--apy-value-size",
      Math.min(18, 125 / displayText.length) + "cqi",
    );
  } else {
    value.style.removeProperty("--apy-value-size");
  }

  const sample = byId("apy-sample");
  const deals =
    count.toLocaleString() + (count === 1 ? " closed deal" : " closed deals");
  if (reason === "no-closed-deals") {
    sample.textContent = provisionalCount
      ? "Only open positions match these filters. APY uses closed deals."
      : openMarkets > 0
        ? `${openMarkets.toLocaleString()} open market${openMarkets === 1 ? " is" : "s are"} still running. APY calculates once deals close.`
        : "No closed deals match these filters.";
  } else if (reason === "missing-history") {
    sample.textContent =
      "APY unavailable. Entry or closing records are missing for " +
      missingCount.toLocaleString() +
      " of " +
      deals +
      ".";
  } else if (reason === "missing-equity") {
    sample.textContent =
      estimate.start != null
        ? "Starting account equity unavailable for " +
          localCloseTime.format(estimate.start * 1000) +
          "."
        : "Starting account equity unavailable for these deals.";
  } else if (reason === "no-duration") {
    sample.textContent =
      "APY unavailable. The equity observation and final close have the same timestamp.";
  } else if (reason === "missing-flows") {
    sample.textContent =
      "APY unavailable. External funding could not be verified for the full period.";
  } else if (reason && estimate.lossExceedsCapital) {
    sample.textContent =
      estimate.pnl < 0
        ? "Losses exceed the opening bankroll plus net funding, so this return cannot be compounded."
        : "The selected deals and transfers imply a negative ending balance. APY is unavailable.";
  } else if (reason === "ambiguous-return") {
    sample.textContent =
      "The transfer dates and ending balance imply multiple annualized rates. There is no unique APY.";
  } else if (reason === "no-return") {
    sample.textContent =
      "APY unavailable. No annualized rate fits the dated transfers and estimated ending balance.";
  } else if (reason === "unresolved-return") {
    sample.textContent =
      "APY unavailable. A reliable annualized rate could not be established for these transfers.";
  } else if (reason) {
    sample.textContent =
      "APY unavailable. The combined return cannot be compounded.";
  } else {
    sample.textContent =
      (funded ? "Money-weighted return " : "Period return ") +
      formatPeriodDisplay(estimate.periodText) +
      " over " +
      apyDuration(days) +
      " · " +
      deals;
    const leadDays = (estimate.firstOpened - estimate.equityAt) / 86400;
    if (leadDays >= 1) {
      sample.textContent +=
        ". The opening balance was observed " + apyDuration(leadDays) +
        " before the first entry. APY includes that time.";
    }
  }
  const inputs = byId("apy-inputs");
  inputs.hidden = estimate.start == null && estimate.pnl == null;
  if (!inputs.hidden) {
    byId("apy-equity").textContent =
      estimate.equity == null
        ? "Unavailable"
        : contribution(estimate.equity, false);
    const observation = byId("apy-equity-at-row");
    observation.hidden = estimate.equity == null || estimate.equityAt == null;
    if (!observation.hidden) {
      const instant = new Date(estimate.equityAt * 1000);
      const time = byId("apy-equity-at");
      time.dateTime = instant.toISOString();
      time.textContent = localCloseTime.format(instant);
      time.title = preciseCloseTime.format(instant);
    }
    const entryRow = byId("apy-entry-row");
    entryRow.hidden = estimate.firstOpened == null || estimate.equityAt == null ||
      estimate.firstOpened === estimate.equityAt;
    if (!entryRow.hidden) {
      const instant = new Date(estimate.firstOpened * 1000);
      const entry = byId("apy-entry");
      entry.dateTime = instant.toISOString();
      entry.textContent = localCloseTime.format(instant);
      entry.title = preciseCloseTime.format(instant);
    }
    byId("apy-pnl").textContent =
      estimate.pnl == null ? "Unavailable" : contribution(estimate.pnl);
    byId("apy-funding").textContent =
      estimate.flowCount == null || estimate.netFlows == null
        ? "Unverified"
        : contribution(estimate.netFlows) +
          " · " +
          estimate.flowCount.toLocaleString() +
          (estimate.flowCount === 1 ? "\u00a0transfer" : "\u00a0transfers");
    byId("apy-return-label").textContent = funded
      ? "Money-weighted return"
      : "Period return";
    byId("apy-period-return-row").hidden = estimate.periodText == null;
    byId("apy-period-return").textContent = formatPeriodDisplay(
      estimate.periodText,
    );
    byId("apy-period-label").textContent =
      estimate.equityAt == null ? "Deal dates" : "Observed period";
    byId("apy-period").textContent =
      estimate.start == null || estimate.end == null
        ? "Unavailable"
        : localCloseTime.formatRange(
            estimate.start * 1000,
            estimate.end * 1000,
          );
  }
}
