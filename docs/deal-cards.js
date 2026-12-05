"use strict";

let miniPlotSeq = 0;

const moodLabels = {
  smooth: "Smooth",
  troubling: "Troubling",
  "nerve-wracking": "Nerve-wracking",
  losing: "Losing",
  unrated: "Unrated",
};

function classifyOutcome(outcome) {
  const normalized = String(outcome ?? "")
    .trim()
    .toLowerCase();
  if (/^yes(\b|$)/.test(normalized)) return { kind: "pos-yes", glyph: "check" };
  if (/^(over|up)(\b|$)/.test(normalized))
    return { kind: "pos-yes", glyph: "up" };
  if (/^no(\b|$)/.test(normalized)) return { kind: "pos-no", glyph: "cross" };
  if (/^(under|down)(\b|$)/.test(normalized))
    return { kind: "pos-no", glyph: "down" };
  return { kind: "pos-pick", glyph: "pick" };
}

function directionIcon(glyph) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  el.setAttribute("class", "pos-icon");
  el.setAttribute("width", "12");
  el.setAttribute("height", "12");
  el.setAttribute("viewBox", "0 0 12 12");
  el.setAttribute("aria-hidden", "true");
  let d = "M6 2L10 6L6 10L2 6Z";
  let isStroke = false;
  if (glyph === "check") {
    d = "M2.3 6.4L4.9 9L9.7 3.3";
    isStroke = true;
  } else if (glyph === "cross") {
    d = "M3 3L9 9M9 3L3 9";
    isStroke = true;
  } else if (glyph === "up") {
    d = "M6 2.2L10.3 9.2H1.7Z";
  } else if (glyph === "down") {
    d = "M6 9.8L10.3 2.8H1.7Z";
  }
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", d);
  if (isStroke) {
    path.setAttribute("fill", "none");
    path.setAttribute("stroke", "currentColor");
    path.setAttribute("stroke-width", "1.9");
    path.setAttribute("stroke-linecap", "round");
    path.setAttribute("stroke-linejoin", "round");
  } else {
    path.setAttribute("fill", "currentColor");
  }
  el.append(path);
  return el;
}

function fmtCents(price) {
  if (price == null) return null;
  const cents = price * 100;
  return (
    new Intl.NumberFormat(undefined, {
      maximumFractionDigits: cents > 0 && cents < 1 ? 3 : 1,
    }).format(cents) + "¢"
  );
}

function fmtShares(shares) {
  if (shares == null || shares <= 0) return null;
  return (
    new Intl.NumberFormat(undefined, {
      maximumFractionDigits: shares < 10 ? 2 : 1,
    }).format(shares) + " sh"
  );
}

function renderPositionBadges(positions, { isOpen = false } = {}) {
  if (!positions?.length) return null;
  const wrap = span("div", "deal-positions", "");
  if (positions.length > 1) {
    wrap.append(
      span("span", "pos-paired-tag", `Paired · ${positions.length} sides`),
    );
  }
  for (const pos of positions) {
    const { kind, glyph } = classifyOutcome(pos.outcome);
    const badge = span(
      "span",
      `pos-badge ${kind}${isOpen ? " is-open" : ""}`,
      "",
    );
    badge.append(directionIcon(glyph), span("strong", "pos-side", pos.outcome));
    const meta = [];
    const entryText = fmtCents(pos.entry);
    const markText = fmtCents(pos.mark);
    if (entryText && markText) meta.push(`${entryText} → ${markText}`);
    else if (entryText) meta.push(`@ ${entryText}`);
    const sharesText = fmtShares(pos.shares);
    if (sharesText) meta.push(sharesText);
    if (!isOpen) {
      if (pos.payout != null && (pos.payout >= 0.999 || pos.payout <= 0.001)) {
        meta.push(pos.payout >= 0.999 ? "Won ($1)" : "Settled $0");
      } else if (positions.length > 1 && pos.pnl != null) {
        meta.push(cash(pos.pnl));
      }
    }
    if (meta.length) badge.append(span("span", "pos-meta", meta.join(" · ")));
    wrap.append(badge);
  }
  return wrap;
}

function renderOpenPositionCard(item) {
  const card = span("li", "open-card", "");
  const head = span("div", "open-card-head", "");
  const source = span("div", "open-source", "");
  const era = item.releaseTag ? eraByTag(item.releaseTag) : null;
  if (item.releaseTag) {
    const dot = span("span", "deal-era-dot", "");
    dot.setAttribute("aria-hidden", "true");
    dot.style.background = era?.color ?? eraColor(item.releaseTag);
    source.append(dot);
  }
  source.append(
    document.createTextNode(
      item.releaseTag ?? (item.verified ? "Bot ledger" : "Account history"),
    ),
  );
  if (era?.live) source.append(span("span", "live-tag", "LIVE"));
  const opened = span(
    "span",
    "open-since",
    "Opened " + localCloseTime.format(item.opened * 1000),
  );
  head.append(source, opened);
  const title = span("h3", "open-market", item.market);
  card.append(head, title);
  const badges = renderPositionBadges(item.positions, { isOpen: true });
  const closedWrap = item.closedPositions?.length
    ? renderPositionBadges(item.closedPositions, { isOpen: false })
    : null;
  if (badges || closedWrap) {
    const combined = badges ?? span("div", "deal-positions", "");
    if (closedWrap) {
      for (const el of closedWrap.querySelectorAll(".pos-badge")) {
        el.classList.add("is-closed-leg");
        const meta = el.querySelector(".pos-meta");
        if (meta) meta.textContent += " · Closed";
        else el.append(span("span", "pos-meta", "Closed"));
        combined.append(el);
      }
    }
    card.append(combined);
  }
  if (item.realizedPnl || item.unrealizedPnl != null) {
    const pnlRow = span("div", "open-pnl-row", "");
    if (item.unrealizedPnl != null) {
      const chip = span(
        "span",
        "open-pnl-chip " + signClass(item.unrealizedPnl),
        `${cash(item.unrealizedPnl)} open`,
      );
      pnlRow.append(chip);
    }
    if (item.realizedPnl) {
      const chip = span(
        "span",
        "open-pnl-chip " + signClass(item.realizedPnl),
        `${cash(item.realizedPnl)} realized`,
      );
      pnlRow.append(chip);
    }
    card.append(pnlRow);
  }
  return card;
}

function axisMoney(units) {
  const dollars = Math.abs(units) / data.unit;
  return (
    (units < 0 ? "−" : "") +
    "$" +
    Number(dollars.toFixed(4)).toLocaleString(undefined, {
      maximumFractionDigits: 4,
    })
  );
}

function dealTime(seconds) {
  const date = new Date(seconds * 1000);
  const time = span("time", "", localCloseTime.format(date));
  time.dateTime = date.toISOString();
  time.title = preciseCloseTime.format(date);
  return time;
}

function closeReason(deal) {
  if (deal.closeReason) return deal.closeReason;
  if (deal.settled) return "settlement";
  return deal.dust ? "dust" : "exit";
}

function plotScale(samples) {
  let low = 0,
    high = 0;
  for (const [, value] of samples) {
    low = Math.min(low, value);
    high = Math.max(high, value);
  }
  const rough = Math.max(1, (high - low) / 3);
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 5, 10].find((n) => n * power >= rough) * power;
  low = Math.floor(low / step) * step;
  high = Math.ceil(high / step) * step;
  if (low === high) high = step;
  const ticks = [];
  for (let v = low; v <= high; v += step) ticks.push(v);
  return { low, high, ticks };
}

function dealPlot(deal, history) {
  const crashed = deal.crashAt != null;
  const end = deal.crashAt ?? endpointTime(deal);
  const start = history.opened ?? end;
  const duration = end - start;
  let segments = history.segments;
  let endValue = deal.pnl;
  if (crashed) {
    endValue = deal.crashPnl ?? null;
    segments = [];
    for (const segment of history.segments) {
      const visible = segment.filter(([t]) => t <= duration);
      if (!visible.length) continue;
      const last = visible.at(-1);
      if (last[0] === duration) {
        endValue ??= last[1];
        visible[visible.length - 1] = [duration, endValue];
      } else if (endValue != null && segment.at(-1)[0] >= duration - 1) {
        // A compressed segment spans the crash, or ends one second before exit.
        visible.push([duration, endValue]);
      }
      segments.push(visible);
    }
  }
  const samples = segments.flat().filter(([t]) => t !== duration);
  samples.push([duration, endValue]);
  const { low, high, ticks } = plotScale(samples.filter(([, v]) => v != null));
  const endLabel = crashed ? "At crash" : deal.priceRule ? "Marked" : "Closed";
  const endText =
    endLabel + " · " + (endValue == null ? "P&L unavailable" : cash(endValue));
  const width = 400,
    height = 100,
    inset = 7;
  const x = (t) =>
    duration ? inset + ((width - 2 * inset) * t) / duration : width - inset;
  const y = (v) => inset + ((height - 2 * inset) * (high - v)) / (high - low);
  const frame = span("div", "deal-plot", "");
  const scale = span("div", "deal-axis", "");
  scale.setAttribute("aria-hidden", "true");
  scale.dataset.width = ticks
    .map(axisMoney)
    .sort((a, b) => b.length - a.length)[0];
  const field = span("div", "deal-field", "");
  frame.append(scale, field);
  const chart = svg(
    "svg",
    {
      viewBox: "0 0 " + width + " " + height,
      preserveAspectRatio: "none",
      tabindex: 0,
      role: "img",
      "aria-label":
        deal.market +
        ". " +
        (segments.length
          ? "Estimated open P&L. "
          : "Only the endpoint is available. ") +
        endText +
        ". Use left and right arrows to inspect samples.",
    },
    field,
  );
  for (const v of ticks) {
    const label = span("span", "", axisMoney(v));
    label.style.top = y(v) + "%";
    scale.append(label);
    svg(
      "line",
      {
        class: v === 0 ? "grid-zero" : "grid-line",
        x1: 0,
        x2: width,
        y1: y(v),
        y2: y(v),
      },
      chart,
    );
  }
  const gradSuffix = ++miniPlotSeq;
  const zeroStop = Math.max(0, Math.min(1, y(0) / height));
  const zeroPct = (zeroStop * 100).toFixed(2) + "%";
  const areaGradId = "card-area-" + gradSuffix;
  const lineGradId = "card-line-" + gradSuffix;
  const defs = svg("defs", {}, chart);
  const areaGrad = svg(
    "linearGradient",
    {
      id: areaGradId,
      gradientUnits: "userSpaceOnUse",
      x1: 0,
      y1: 0,
      x2: 0,
      y2: height,
    },
    defs,
  );
  svg("stop", { offset: "0%", "stop-color": "#2b7a5a", "stop-opacity": 0.25 }, areaGrad);
  svg("stop", { offset: zeroPct, "stop-color": "#2b7a5a", "stop-opacity": 0.03 }, areaGrad);
  svg("stop", { offset: zeroPct, "stop-color": "#b54534", "stop-opacity": 0.03 }, areaGrad);
  svg("stop", { offset: "100%", "stop-color": "#b54534", "stop-opacity": 0.25 }, areaGrad);

  const lineGrad = svg(
    "linearGradient",
    {
      id: lineGradId,
      gradientUnits: "userSpaceOnUse",
      x1: 0,
      y1: 0,
      x2: 0,
      y2: height,
    },
    defs,
  );
  svg("stop", { offset: "0%", "stop-color": "#237356" }, lineGrad);
  svg("stop", { offset: zeroPct, "stop-color": "#237356" }, lineGrad);
  svg("stop", { offset: zeroPct, "stop-color": "#b54534" }, lineGrad);
  svg("stop", { offset: "100%", "stop-color": "#b54534" }, lineGrad);

  for (const segment of segments) {
    if (!segment.length) continue;
    const first = segment[0];
    if (segment.length === 1) {
      svg(
        "circle",
        {
          class: "sample-dot",
          cx: x(first[0]),
          cy: y(first[1]),
          r: 2.2,
          fill: first[1] < 0 ? "#b54534" : "#237356",
        },
        chart,
      );
      continue;
    }
    const path = segment
      .map(
        ([t, v], i) =>
          (i ? "L" : "M") + x(t).toFixed(2) + "," + y(v).toFixed(2),
      )
      .join(" ");
    svg(
      "path",
      {
        class: "sample-area",
        fill: `url(#${areaGradId})`,
        d: path + " V" + y(0) + " H" + x(first[0]) + " Z",
      },
      chart,
    );
    svg(
      "path",
      { class: "sample-line", stroke: `url(#${lineGradId})`, d: path },
      chart,
    );
  }
  const endX = x(duration);
  if (crashed) {
    const line = svg(
      "line",
      {
        class: "crash-guide",
        x1: endX,
        x2: endX,
        y1: inset,
        y2: height - inset,
      },
      chart,
    );
    svg(
      "title",
      {},
      line,
      "99% drop first observed · " +
        preciseCloseTime.format(deal.crashAt * 1000),
    );
  }
  let diamond = null;
  if (endValue != null) {
    diamond = span(
      "span",
      "close-diamond-dot" + (endValue < 0 ? " neg" : endValue > 0 ? " pos" : ""),
      "",
    );
    diamond.setAttribute("aria-hidden", "true");
    diamond.style.left = (endX / width) * 100 + "%";
    diamond.style.top = (y(endValue) / height) * 100 + "%";
    field.append(diamond);
  }
  const cursor = span("span", "sample-cursor-dot", "");
  cursor.setAttribute("aria-hidden", "true");
  cursor.hidden = true;
  field.append(cursor);
  const readout = span("output", "sample-readout", "");
  readout.hidden = true;
  field.append(readout);
  let active = samples.length - 1;
  function inspect(index) {
    active = Math.max(0, Math.min(index, samples.length - 1));
    const [t, value] = samples[active];
    const px = x(t);
    if (value != null) {
      cursor.style.left = (px / width) * 100 + "%";
      cursor.style.top = (y(value) / height) * 100 + "%";
      cursor.hidden = false;
    } else {
      cursor.hidden = true;
    }
    const atEnd = active === samples.length - 1;
    const formatter = crashed && atEnd ? preciseCloseTime : localCloseTime;
    readout.textContent =
      (atEnd ? endText : "Estimate " + cash(value)) +
      " · " +
      formatter.format((start + t) * 1000);
    readout.classList.toggle("align-left", px > width / 2);
    readout.hidden = false;
  }
  function nearest(event) {
    const box = chart.getBoundingClientRect();
    const target = (width * (event.clientX - box.left)) / box.width;
    let best = 0;
    for (let i = 1; i < samples.length; i++)
      if (
        Math.abs(x(samples[i][0]) - target) <=
        Math.abs(x(samples[best][0]) - target)
      )
        best = i;
    inspect(best);
  }
  function hide() {
    cursor.hidden = true;
    readout.hidden = true;
  }
  chart.addEventListener("pointermove", nearest);
  chart.addEventListener("pointerdown", nearest);
  chart.addEventListener("pointerleave", (event) => {
    if (event.pointerType !== "touch") hide();
  });
  chart.addEventListener("pointercancel", hide);
  chart.addEventListener("focus", () => inspect(active));
  chart.addEventListener("blur", hide);
  chart.addEventListener("keydown", (event) => {
    if (event.key === "Escape") return hide();
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    if (event.key === "Home") inspect(0);
    else if (event.key === "End") inspect(samples.length - 1);
    else inspect(active + (event.key === "ArrowRight" ? 1 : -1));
  });
  return frame;
}

function renderDealCard(deal) {
  const h = deal.history ?? {
    coverage: "close",
    segments: [],
    mood: deal.pnl < 0 ? "losing" : "unrated",
  };
  const moodKey = Object.hasOwn(moodLabels, h.mood)
    ? h.mood
    : deal.pnl < 0
      ? "losing"
      : "unrated";
  const card = span("li", "deal", "");
  card.dataset.outcome =
    deal.pnl > 0 ? "win" : deal.pnl < 0 ? "loss" : "flat";
  card.dataset.mood = moodKey;
  const top = span("div", "deal-top", "");
  const heading = span("div", "deal-heading", "");
  const attribution = deal.releaseTag ?? (deal.method
    ? data.tag
    : deal.verified
      ? "Bot ledger"
      : "Account history");
  const source = span("div", "deal-source", "");
  if (deal.releaseTag) {
    const dot = span("span", "deal-era-dot", "");
    dot.setAttribute("aria-hidden", "true");
    dot.style.background = eraColor(deal.releaseTag);
    source.append(dot);
  }
  source.append(
    document.createTextNode(
      attribution +
        " · " +
        deal.legs +
        (deal.legs === 1 ? " outcome" : " outcomes"),
    ),
  );
  heading.append(source, span("h3", "market-name", deal.market));
  const posStrip = renderPositionBadges(deal.positions);
  if (posStrip) heading.append(posStrip);
  const result = span("div", "deal-result", "");
  result.append(
    span("strong", "pnl " + signClass(deal.pnl), cash(deal.pnl)),
    span(
      "span",
      "result-label",
      deal.priceRule
        ? "Provisional loss · position open"
        : closeReason(deal) === "settlement"
          ? "Settlement P&L"
          : deal.bookedAt > deal.closed
            ? "Final P&L"
            : "Realized P&L",
    ),
  );
  heading.append(result);
  if (deal.priceRule) {
    const { outcome, entry, mark } = deal.priceRule;
    const cents = new Intl.NumberFormat(undefined, {
      maximumFractionDigits: 5,
    });
    heading.append(
      span(
        "p",
        "deal-mark",
        outcome +
          " · " +
          cents.format(entry * 100) +
          "¢ entry → " +
          cents.format(mark * 100) +
          "¢ now · " +
          ((1 - mark / entry) * 100).toLocaleString(undefined, {
            maximumFractionDigits: 2,
          }) +
          "% drop",
      ),
    );
  }
  const face = span("div", "deal-face", "");
  const photo = document.createElement("img");
  photo.src = "moods/" + moodKey + ".webp";
  photo.width = photo.height = 78;
  photo.alt = "";
  photo.decoding = "async";
  const mood = span("span", "deal-mood", moodLabels[moodKey]);
  mood.setAttribute("aria-label", "Deal mood: " + moodLabels[moodKey]);
  face.append(photo, mood);
  top.append(heading, face);

  const info = span("div", "deal-chart-head", "");
  info.append(
    span(
      "span",
      "plot-name",
      deal.crashAt != null ? "P&L through crash" : "P&L history",
    ),
  );
  const coverage =
    h.coverage === "full"
      ? (deal.crashAt != null ? "Full-deal pullback " : "Max pullback ") +
        h.pullback.toLocaleString(undefined, { maximumFractionDigits: 2 }) +
        "%"
      : h.coverage === "partial"
        ? "Partial history"
        : deal.crashAt != null
          ? deal.crashPnl == null
            ? "Crash time only"
            : "Crash mark only"
          : deal.priceRule
            ? "Current mark only"
            : "Close only";
  const detail = span("span", "plot-detail", coverage);
  detail.title =
    h.coverage === "full"
      ? "Largest drop from a previous high as a share of total dollars invested"
      : h.coverage === "partial"
        ? "Some open-position prices are missing or too sparse to rate the ride."
        : "Open-position prices are unavailable.";
  info.append(detail);
  const dates = span("div", "deal-dates", "");
  const opened = span("div", "", "");
  opened.append(
    span("span", "", "Opened"),
    h.opened ? dealTime(h.opened) : span("div", "", "Unavailable"),
  );
  const closed = span("div", "", "");
  closed.append(
    span(
      "span",
      "",
      deal.priceRule
        ? "Last marked"
        : closeReason(deal) === "settlement"
          ? "Settled"
          : closeReason(deal) === "dust"
            ? "Closed with dust"
            : "Closed",
    ),
    dealTime(endpointTime(deal)),
  );
  dates.append(opened, closed);
  card.append(top, info, dealPlot(deal, h));
  if (deal.crashAt != null) {
    const crossing = span("div", "crash-clock", "");
    crossing.append(
      span("span", "", "99% drop first observed"),
      dealTime(deal.crashAt),
    );
    card.append(crossing);
  }
  card.append(dates);
  if (
    deal.bookedAt > deal.closed &&
    deal.bookedAt - deal.closed >= 60 &&
    localCloseTime.format(deal.bookedAt * 1000) !==
      localCloseTime.format(deal.closed * 1000)
  ) {
    const booking = span("div", "deal-booking", "");
    booking.append("Last booking ", dealTime(deal.bookedAt));
    card.append(booking);
  }
  return card;
}
