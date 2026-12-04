"use strict";

(() => {
  let solData = null;
  let solDays = 0;
  let solPage = 0;
  const solPageSize = 8;
  let solVisible = [];
  let solInspection = null;
  let solActivePoint = 0;

  const usdPrecise = new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });

  function unitScale() {
    return solData?.unit ?? 10000;
  }

  function solCash(units) {
    const x = Math.abs(units) / unitScale();
    const val = x > 0 && x < 0.005 ? "<$0.01" : usdPrecise.format(x);
    return (units < 0 ? "−" : units > 0 ? "+" : "") + val;
  }

  function fmtSol(amount, { signed = false } = {}) {
    if (amount == null || Number.isNaN(amount)) return "—";
    const abs = Math.abs(amount);
    const digits = abs > 0 && abs < 0.01 ? 5 : abs < 1 ? 4 : 3;
    const num = abs.toLocaleString("en-US", { maximumFractionDigits: digits });
    const prefix = signed ? (amount > 0 ? "+" : amount < 0 ? "−" : "") : amount < 0 ? "−" : "";
    return `${prefix}${num} SOL`;
  }

  function fmtTokenPrice(price) {
    if (price == null || !Number.isFinite(price) || price <= 0) return "—";
    if (price >= 1)
      return "$" + price.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 3 });
    if (price >= 0.01)
      return "$" + price.toLocaleString("en-US", { minimumFractionDigits: 4, maximumFractionDigits: 4 });
    return "$" + price.toPrecision(3);
  }

  function fmtQty(qty) {
    if (qty == null || !Number.isFinite(qty)) return "—";
    const abs = Math.abs(qty);
    if (abs >= 1e6) return (qty / 1e6).toFixed(2) + "M";
    if (abs >= 1e3) return (qty / 1e3).toFixed(1) + "K";
    return qty.toLocaleString("en-US", { maximumFractionDigits: abs < 10 ? 2 : 0 });
  }

  function fmtPct(pct) {
    if (pct == null || !Number.isFinite(pct)) return "—";
    const s = pct > 0 ? "+" : pct < 0 ? "−" : "";
    return s + Math.abs(pct).toLocaleString("en-US", { maximumFractionDigits: 2 }) + "%";
  }

  function fmtHold(seconds) {
    const s = Math.max(0, Math.round(seconds || 0));
    if (s < 60) return `${s}s`;
    const mins = Math.floor(s / 60);
    if (mins < 60) return `${mins}m`;
    const hrs = Math.floor(mins / 60);
    const remM = mins % 60;
    if (hrs < 24) return remM ? `${hrs}h ${remM}m` : `${hrs}h`;
    const d = Math.floor(hrs / 24);
    const remH = hrs % 24;
    return remH ? `${d}d ${remH}h` : `${d}d`;
  }

  function setSolMoney(id, units) {
    const el = byId(id);
    if (!el) return;
    el.textContent = solCash(units);
    el.classList.remove("pos", "neg");
    if (signClass(units)) el.classList.add(signClass(units));
  }

  function solDealsInWindow(allDeals) {
    if (!solDays) return allDeals;
    const end = Math.max(solData.checked, ...allDeals.map((d) => d.closed));
    const start = end - solDays * 86400;
    return allDeals.filter((d) => d.closed >= start && d.closed <= end);
  }

  function updateSolSummary() {
    const w = solData.wallet ?? {};
    const deals = solData.deals ?? [];
    const open = solData.openPositions ?? [];
    const realized = sum(deals);
    const realizedSol = deals.reduce((acc, d) => acc + (d.pnlSol ?? 0), 0);
    const unrealized = open.reduce(
      (acc, p) => (p.unrealizedPnl != null ? acc + p.unrealizedPnl : acc),
      0,
    );
    const combinedPnl = realized + unrealized;

    setSolMoney("solPnl", combinedPnl);
    byId("solPnlCard").dataset.tone =
      combinedPnl > 0 ? "pos" : combinedPnl < 0 ? "neg" : "flat";

    const pnlParts = [];
    if (deals.length) pnlParts.push(`Realized ${solCash(realized)} (${fmtSol(realizedSol, { signed: true })})`);
    else pnlParts.push("No closed trades yet");
    if (open.length) pnlParts.push(`Open ${solCash(unrealized)}`);
    if (w.fundedUsd) pnlParts.push(`Funded $${w.fundedUsd.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`);
    byId("solPnlSub").textContent = pnlParts.join(" · ");

    byId("solEquity").textContent =
      w.equityUsd != null ? usdPrecise.format(w.equityUsd) : "—";
    byId("solEquityCard").dataset.tone =
      (w.equityUsd ?? 0) > 0 ? "pos" : "flat";
    const solSpotStr =
      w.solPriceUsd != null ? `$${w.solPriceUsd.toFixed(2)}/SOL` : "SOL";
    byId("solEquitySub").textContent =
      `${fmtSol(w.solBalance)} free · ${fmtSol(w.fundedSol)} net funded @ ${solSpotStr}`;

    byId("solCount").textContent = deals.length.toLocaleString("en-US");
    const countBar = byId("solCountBar");
    countBar.replaceChildren();
    if (deals.length) {
      const wins = deals.filter((d) => d.pnl > 0).length;
      const losses = deals.filter((d) => d.pnl < 0).length;
      const flats = deals.length - wins - losses;
      countBar.title = `${wins} profitable · ${losses} loss-making · ${flats} break-even`;
      for (const [cls, n] of [
        ["win", wins],
        ["loss", losses],
        ["flat", flats],
      ]) {
        if (!n) continue;
        const seg = span("span", `count-seg ${cls}`, "");
        seg.style.flexGrow = String(n);
        countBar.append(seg);
      }
      const earliest = Math.min(...deals.map((d) => d.closed));
      byId("solCountSub").textContent =
        `First SOL close · ${localCloseTime.format(earliest * 1000)}`;
    } else {
      byId("solCountSub").textContent = w.firstFundedAt
        ? `Wallet funded · ${localCloseTime.format(w.firstFundedAt * 1000)}`
        : "Waiting for first closed SOL deal";
    }

    const badge = byId("solLiveBadge");
    if (badge) badge.hidden = !solData.live;
    const statusParts = [solData.bot ?? "Grok Night Desk", "Solana mainnet"];
    if (open.length) statusParts.push(`${open.length} open`);
    if (w.solBalance != null) statusParts.push(`${fmtSol(w.solBalance)}`);
    statusParts.push(
      "Updated " + dateAt(solData.checked, { dateStyle: "medium", timeStyle: "short" }) + " UTC",
    );
    byId("solStatusMeta").textContent = statusParts.join(" · ");
  }

  function renderSolOutcomes(rows) {
    const won = rows.filter((r) => r.pnl > 0).length;
    const lost = rows.filter((r) => r.pnl < 0).length;
    const flat = rows.length - won - lost;
    const winPct = rows.length ? (100 * won) / rows.length : 0;

    byId("solOutcomePeriod").textContent = solDays
      ? `Past ${solDays === 1 ? "24 hours" : solDays + " days"}`
      : "All time";
    byId("solWinRate").textContent = rows.length ? Math.round(winPct) + "%" : "—";
    byId("solWins").textContent = won;
    byId("solLosses").textContent = lost;
    byId("solFlats").textContent = flat;

    const ringSvg = byId("solRingSvg");
    ringSvg.replaceChildren();
    const radius = 40;
    const circ = 2 * Math.PI * radius;
    svg(
      "circle",
      { cx: 50, cy: 50, r: radius, fill: "none", stroke: "#e1e6db", "stroke-width": 11 },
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

  function renderSolApyCard(estimate, openCount = 0) {
    const { text, tier, reason, count, days, missingCount } = estimate;
    const card = byId("solApy");
    const image = byId("sol-apy-image");
    const value = byId("sol-apy-value");
    const funded = estimate.flowCount > 0;
    card.dataset.tier = tier ?? "unavailable";
    byId("sol-apy-heading").textContent = funded
      ? "Money-weighted SOL APY"
      : "Estimated SOL bankroll APY";
    if (tier && image.dataset.tier !== tier) {
      image.src = "apy/" + tier + ".webp";
      image.alt = apyPortraits[tier] ?? "";
      image.dataset.tier = tier;
    }
    image.hidden = !tier;
    value.textContent = text;
    if (tier) {
      value.style.setProperty(
        "--apy-value-size",
        Math.min(18, 125 / text.length) + "cqi",
      );
    } else {
      value.style.removeProperty("--apy-value-size");
    }

    const sample = byId("sol-apy-sample");
    const dealsLabel =
      count.toLocaleString() + (count === 1 ? " closed SOL deal" : " closed SOL deals");
    if (reason === "no-closed-deals") {
      sample.textContent =
        openCount > 0
          ? `${openCount.toLocaleString()} open SOL position${openCount === 1 ? "" : "s"} running. APY calculates once deals close.`
          : "Wallet funded & standing by. APY calculates once the first SOL deal closes.";
    } else if (reason === "missing-history") {
      sample.textContent = `APY unavailable. Entry/close timestamps missing for ${missingCount} of ${dealsLabel}.`;
    } else if (reason === "missing-equity") {
      sample.textContent =
        estimate.start != null
          ? `Starting SOL wallet equity unavailable for ${localCloseTime.format(estimate.start * 1000)}.`
          : "Starting SOL wallet equity unavailable for these deals.";
    } else if (reason === "no-duration") {
      sample.textContent =
        "APY unavailable. Opening equity and final close share the same timestamp.";
    } else if (reason === "missing-flows") {
      sample.textContent =
        "APY unavailable. External SOL transfers could not be verified.";
    } else if (reason && estimate.lossExceedsCapital) {
      sample.textContent =
        "Losses exceed the opening SOL bankroll plus net funding, so APY cannot be compounded.";
    } else if (reason) {
      sample.textContent = "APY unavailable for the selected Solana deals.";
    } else {
      sample.textContent =
        (funded ? "Money-weighted return " : "Period return ") +
        estimate.periodText +
        " over " +
        apyDuration(days) +
        " · " +
        dealsLabel;
    }

    const inputs = byId("sol-apy-inputs");
    inputs.hidden = estimate.start == null && estimate.pnl == null;
    if (!inputs.hidden) {
      const unit = unitScale();
      byId("sol-apy-equity").textContent =
        estimate.equity == null ? "Unavailable" : usdPrecise.format(estimate.equity / unit);
      const eqRow = byId("sol-apy-equity-at-row");
      eqRow.hidden = estimate.equity == null || estimate.equityAt == null;
      if (!eqRow.hidden) {
        const instant = new Date(estimate.equityAt * 1000);
        const timeEl = byId("sol-apy-equity-at");
        timeEl.dateTime = instant.toISOString();
        timeEl.textContent = localCloseTime.format(instant);
        timeEl.title = preciseCloseTime.format(instant);
      }
      byId("sol-apy-pnl").textContent =
        estimate.pnl == null ? "Unavailable" : solCash(estimate.pnl);
      byId("sol-apy-funding").textContent =
        estimate.flowCount == null || estimate.netFlows == null
          ? "Unverified"
          : `${solCash(estimate.netFlows)} · ${estimate.flowCount.toLocaleString()} ${estimate.flowCount === 1 ? "transfer" : "transfers"}`;
      byId("sol-apy-return-label").textContent = funded
        ? "Money-weighted return"
        : "Period return";
      byId("sol-apy-period-return-row").hidden = estimate.periodText == null;
      byId("sol-apy-period-return").textContent = estimate.periodText ?? "";
      byId("sol-apy-period-label").textContent =
        estimate.equityAt == null ? "Deal dates" : "Observed period";
      byId("sol-apy-period").textContent =
        estimate.start == null || estimate.end == null
          ? "Unavailable"
          : localCloseTime.formatRange(estimate.start * 1000, estimate.end * 1000);
    }
  }

  function drawSolChart() {
    if (!solData) return;
    const plot = byId("solPlot");
    byId("solTip").hidden = true;
    solInspection = null;

    const deals = solData.deals ?? [];
    const end = deals.length ? Math.max(solData.checked, ...deals.map((d) => d.closed)) : solData.checked;
    const windowDeals = solDealsInWindow(deals)
      .slice()
      .sort((a, b) => a.closed - b.closed);
    const total = sum(windowDeals);

    renderSolOutcomes(windowDeals);
    renderSolApyCard(
      dealApy.calculate(windowDeals, solData.externalFlows ?? []),
      (solData.openPositions ?? []).length,
    );

    const winEl = byId("solWindowResult");
    winEl.textContent = "Period P&L  " + solCash(total);
    winEl.classList.remove("pos", "neg");
    if (signClass(total)) winEl.classList.add(signClass(total));
    const lineKey = document.querySelector(".sol-line-key");
    if (lineKey) lineKey.style.background = total < 0 ? "#b54534" : "#237356";

    const w = Math.round(plot.getBoundingClientRect().width);
    const h = Math.round(plot.getBoundingClientRect().height);
    if (w < 1 || h < 1) return;
    plot.replaceChildren();
    plot.setAttribute("viewBox", `0 0 ${w} ${h}`);

    if (!windowDeals.length) {
      const openCnt = (solData.openPositions ?? []).length;
      const msg = openCnt
        ? `${openCnt} open SOL position${openCnt === 1 ? "" : "s"} · No closes yet`
        : "No closed SOL deals yet · Standing by";
      svg(
        "text",
        { x: w / 2, y: h / 2, "text-anchor": "middle", class: "empty-chart" },
        plot,
        msg,
      );
      return;
    }

    const start = solDays
      ? end - solDays * 86400
      : Math.min(windowDeals[0].opened ?? windowDeals[0].closed - 60, windowDeals[0].closed - 60);
    const points = [{ t: start, v: 0, label: "Start" }];
    let running = 0;
    for (const d of windowDeals) {
      running += d.pnl;
      points.push({ t: d.closed, v: running, label: d.symbol });
    }

    const unit = unitScale();
    const values = points.map((p) => p.v / unit);
    const min = Math.min(0, ...values);
    const max = Math.max(0, ...values);
    const rough = Math.max((max - min) / 4, 0.05);
    const power = 10 ** Math.floor(Math.log10(rough));
    const step = [1, 2, 2.5, 5, 10].find((n) => n >= rough / power) * power;
    const low = min === max ? -step : Math.floor(min / step) * step;
    const high = min === max ? step : Math.ceil(max / step) * step;

    const yTicks = [];
    for (let v = low, i = 0; v <= high + step / 100 && i < 12; v += step, i++) {
      yTicks.push({
        v,
        labelText:
          (v < -1e-8 ? "−" : "") +
          "$" +
          Math.abs(v).toLocaleString("en-US", { maximumFractionDigits: 2 }),
      });
    }
    const maxLabelLen = Math.max(...yTicks.map((t) => t.labelText.length), 4);
    const left = Math.max(46, Math.ceil(maxLabelLen * 7.4 + 14));
    const right = w - 9;
    const top = 14;
    const bottom = h - 27;
    const x = (t) => left + ((right - left) * (t - start)) / Math.max(1, end - start);
    const y = (v) => bottom - ((bottom - top) * (v / unit - low)) / (high - low);

    const defs = svg("defs", {}, plot);
    const zeroPct = (clamp((y(0) - top) / Math.max(1, bottom - top), 0, 1) * 100).toFixed(2) + "%";
    const wash = svg(
      "linearGradient",
      { id: "solWash", x1: 0, y1: top, x2: 0, y2: bottom, gradientUnits: "userSpaceOnUse" },
      defs,
    );
    svg("stop", { offset: "0%", "stop-color": "#237356", "stop-opacity": 0.25 }, wash);
    svg("stop", { offset: zeroPct, "stop-color": "#237356", "stop-opacity": 0.04 }, wash);
    svg("stop", { offset: zeroPct, "stop-color": "#b54534", "stop-opacity": 0.04 }, wash);
    svg("stop", { offset: "100%", "stop-color": "#b54534", "stop-opacity": 0.24 }, wash);

    const lineGrad = svg(
      "linearGradient",
      { id: "solLineGrad", x1: 0, y1: top, x2: 0, y2: bottom, gradientUnits: "userSpaceOnUse" },
      defs,
    );
    svg("stop", { offset: "0%", "stop-color": "#237356" }, lineGrad);
    svg("stop", { offset: zeroPct, "stop-color": "#237356" }, lineGrad);
    svg("stop", { offset: zeroPct, "stop-color": "#b54534" }, lineGrad);
    svg("stop", { offset: "100%", "stop-color": "#b54534" }, lineGrad);

    for (const { v, labelText } of yTicks) {
      const py = y(v * unit);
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
      svg("text", { x: left - 8, y: py + 4, "text-anchor": "end" }, plot, labelText);
    }

    const duration = Math.max(1, end - start);
    const maxTicks = w < 400 ? 3 : 5;
    const intraday = duration < 2 * 86400;
    const ticks = intraday ? maxTicks : Math.min(maxTicks, Math.floor(duration / 86400) + 1);
    const tickDate = new Intl.DateTimeFormat(
      undefined,
      intraday ? { hour: "2-digit", minute: "2-digit", hourCycle: "h23" } : { month: "short", day: "numeric" },
    );
    for (let i = 0; i < ticks; i++) {
      const t = start + (i * duration) / Math.max(1, ticks - 1);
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
        .map((p, i) => (i === 0 ? `M${x(p.t)} ${y(p.v)}` : `H${x(p.t)}V${y(p.v)}`))
        .join(" ") +
      "H" +
      right;
    svg("path", { d: path + `V${y(0)}H${left}Z`, fill: "url(#solWash)" }, plot);
    svg(
      "path",
      {
        d: path,
        fill: "none",
        stroke: "url(#solLineGrad)",
        "stroke-width": 2.6,
        "stroke-linejoin": "round",
        "stroke-linecap": "round",
      },
      plot,
    );
    svg(
      "circle",
      {
        cx: right,
        cy: y(total),
        r: 4.5,
        fill: total < 0 ? "#a44636" : "#237356",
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
      { r: 4, fill: total < 0 ? "#923a2c" : "#244e40", stroke: "white", "stroke-width": 1.5 },
      marker,
    );
    solInspection = { points, x, y, w, top, marker, hair, ball };
    solActivePoint = points.length - 1;
  }

  function inspectSol(index) {
    if (!solInspection) return;
    const { points, x, y, w, top, marker, hair, ball } = solInspection;
    solActivePoint = clamp(index, 0, points.length - 1);
    const p = points[solActivePoint];
    const px = x(p.t);
    const py = y(p.v);
    const tip = byId("solTip");
    marker.setAttribute("visibility", "visible");
    hair.setAttribute("x1", px);
    hair.setAttribute("x2", px);
    ball.setAttribute("cx", px);
    ball.setAttribute("cy", py);
    const suffix = p.label ? " · " + p.label : "";
    tip.textContent = localCloseTime.format(p.t * 1000) + " · " + solCash(p.v) + suffix;
    tip.hidden = false;
    tip.style.left =
      Math.max(4, Math.min(w - tip.offsetWidth - 4, px - tip.offsetWidth / 2)) + "px";
    tip.style.top = (py < top + 36 ? py + 12 : py - 36) + "px";
  }

  function renderSolOpenPositions() {
    const rowsEl = byId("solOpenRows");
    const emptyEl = byId("solOpenEmpty");
    const metaEl = byId("solOpenMeta");
    const open = solData.openPositions ?? [];
    rowsEl.replaceChildren();

    if (!open.length) {
      rowsEl.hidden = true;
      emptyEl.hidden = false;
      const w = solData.wallet ?? {};
      metaEl.textContent = "0 open positions";
      emptyEl.replaceChildren(
        span(
          "strong",
          "",
          `Wallet funded (${fmtSol(w.solBalance)} · ${w.equityUsd != null ? usdPrecise.format(w.equityUsd) : "—"}) & standing by`,
        ),
        span(
          "span",
          "sol-standby-sub",
          "No active token positions are open right now. Every executed buy, sell, and closed trade appears here automatically.",
        ),
      );
      return;
    }

    rowsEl.hidden = false;
    emptyEl.hidden = true;
    metaEl.textContent = `${open.length} active ${open.length === 1 ? "position" : "positions"}`;

    for (const pos of open) {
      const card = span("li", "open-card sol-open-card", "");
      const head = span("div", "open-card-head", "");
      const source = span("div", "open-source", "");
      source.append(
        span("span", "sol-badge-dot", ""),
        document.createTextNode(pos.mintShort),
        span("span", "live-tag", "OPEN"),
      );
      const opened = span(
        "span",
        "open-since",
        `Opened ${localCloseTime.format(pos.opened * 1000)} (${fmtHold(solData.checked - pos.opened)})`,
      );
      head.append(source, opened);

      const titleRow = span("div", "sol-card-title-row", "");
      const title = span("h4", "open-market", pos.symbol);
      if (pos.name && pos.name !== pos.symbol) {
        title.append(span("span", "sol-token-name", " · " + pos.name));
      }
      const uPnl = pos.unrealizedPnl;
      const pnlEl = span(
        "strong",
        "sol-open-pnl " + (uPnl != null ? signClass(uPnl) : ""),
        uPnl != null ? solCash(uPnl) : "Cost $" + pos.costUsd.toFixed(2),
      );
      titleRow.append(title, pnlEl);

      const pillRow = span("div", "deal-positions", "");
      const longBadge = span("span", "pos-badge pos-long is-open", "");
      longBadge.append(
        span("strong", "pos-side", "▲ LONG"),
        span(
          "span",
          "pos-meta",
          `${fmtTokenPrice(pos.entryPrice)} → ${fmtTokenPrice(pos.markPrice)} · ${fmtQty(pos.remainingQty)} tokens`,
        ),
      );
      pillRow.append(longBadge);

      const meta = span("div", "sol-metrics", "");
      meta.append(
        span("span", "", `Cost ${fmtSol(pos.costSol)} ($${pos.costUsd.toFixed(2)})`),
        span(
          "span",
          "",
          pos.markValueUsd != null
            ? `Mark $${pos.markValueUsd.toFixed(2)}${pos.returnPct != null ? " (" + fmtPct(pos.returnPct) + ")" : ""}`
            : `Fills ${pos.buys}B / ${pos.sells}S`,
        ),
      );

      card.append(head, titleRow, pillRow, meta);
      rowsEl.append(card);
    }
  }

  function renderSolDeals() {
    const list = byId("solRows");
    list.replaceChildren();
    const start = solPage * solPageSize;
    const items = solVisible.slice(start, start + solPageSize);

    if (!items.length) {
      const msg = (solData.deals ?? []).length
        ? "No Solana deals match these filters."
        : "No closed Solana trades yet — completed deals will appear here with full entry, exit, hold time, and P&L details.";
      const empty = span("li", "empty", msg);
      if ((solData.deals ?? []).length) {
        const reset = document.createElement("button");
        reset.type = "button";
        reset.className = "reset-filters";
        reset.textContent = "Reset filters";
        reset.addEventListener("click", () => {
          byId("solSearch").value = "";
          byId("solResult").value = "all";
          filterSolDeals();
        });
        empty.append(document.createElement("br"), reset);
      }
      list.append(empty);
    } else {
      for (const deal of items) {
        const card = span("li", "sol-deal deal", "");
        card.dataset.outcome = deal.pnl > 0 ? "win" : deal.pnl < 0 ? "loss" : "flat";

        const head = span("div", "sol-deal-head", "");
        const leftHead = span("div", "sol-deal-title-col", "");
        const source = span("div", "deal-source", "");
        source.append(
          span("span", "sol-badge-dot", ""),
          document.createTextNode(`${deal.mintShort} · ${deal.buys}B / ${deal.sells}S`),
        );
        const h4 = span("h4", "market-name sol-market", deal.symbol);
        if (deal.name && deal.name !== deal.symbol) {
          h4.append(span("span", "sol-token-name", " · " + deal.name));
        }
        leftHead.append(source, h4);

        const rightHead = span("div", "sol-deal-pnl-col", "");
        rightHead.append(
          span("strong", "pnl " + signClass(deal.pnl), solCash(deal.pnl)),
          span(
            "span",
            "sol-pnl-sub",
            `${fmtSol(deal.pnlSol, { signed: true })} (${fmtPct(deal.returnPct)})`,
          ),
        );
        head.append(leftHead, rightHead);

        const badges = span("div", "deal-positions", "");
        const sideBadge = span(
          "span",
          "pos-badge " + (deal.pnl >= 0 ? "pos-yes" : "pos-no"),
          "",
        );
        sideBadge.append(
          span("strong", "pos-side", "▲ LONG"),
          span(
            "span",
            "pos-meta",
            `${fmtTokenPrice(deal.entryPrice)} → ${fmtTokenPrice(deal.exitPrice)} · ${fmtQty(deal.qty)}`,
          ),
        );
        badges.append(sideBadge);

        const metrics = span("div", "sol-metrics-grid", "");
        for (const [label, val] of [
          ["Invested", `${fmtSol(deal.costSol)} ($${deal.costUsd.toFixed(2)})`],
          ["Proceeds", `${fmtSol(deal.proceedsSol)} ($${deal.proceedsUsd.toFixed(2)})`],
          ["Hold time", fmtHold(deal.holdSec)],
          ["Network fees", fmtSol(deal.feesSol)],
        ]) {
          const cell = span("div", "", "");
          cell.append(span("span", "sol-metric-label", label), span("strong", "", val));
          metrics.append(cell);
        }

        const dates = span("div", "deal-dates", "");
        const openCell = span("div", "", "");
        openCell.append(
          span("span", "", "Opened"),
          document.createTextNode(localCloseTime.format(deal.opened * 1000)),
        );
        const closeCell = span("div", "", "");
        closeCell.append(
          span("span", "", "Closed"),
          document.createTextNode(localCloseTime.format(deal.closed * 1000)),
        );
        dates.append(openCell, closeCell);

        card.append(head, badges, metrics, dates);
        list.append(card);
      }
    }

    byId("solPrev").disabled = solPage === 0;
    byId("solNext").disabled = (solPage + 1) * solPageSize >= solVisible.length;
    byId("solPageInfo").textContent = items.length
      ? `${start + 1}–${start + items.length} of ${solVisible.length} SOL deals`
      : "0 deals";
  }

  function filterSolDeals(preservePage = false) {
    if (!solData) return;
    const deals = solData.deals ?? [];
    const term = byId("solSearch").value.toLocaleLowerCase().trim();
    const filter = byId("solResult").value;
    solVisible = deals.filter((d) => {
      const textMatch =
        d.symbol.toLocaleLowerCase().includes(term) ||
        (d.name ?? "").toLocaleLowerCase().includes(term) ||
        (d.mintShort ?? "").toLocaleLowerCase().includes(term);
      if (!textMatch) return false;
      if (filter === "win") return d.pnl > 0;
      if (filter === "loss") return d.pnl < 0;
      if (filter === "flat") return d.pnl === 0;
      return true;
    });
    const maxPage = Math.max(0, Math.ceil(solVisible.length / solPageSize) - 1);
    solPage = preservePage === true ? Math.min(solPage, maxPage) : 0;
    renderSolDeals();
  }

  byId("solSearch").addEventListener("input", () => filterSolDeals(false));
  byId("solResult").addEventListener("change", () => filterSolDeals(false));
  byId("solPrev").addEventListener("click", () => {
    solPage = Math.max(0, solPage - 1);
    renderSolDeals();
  });
  byId("solNext").addEventListener("click", () => {
    solPage++;
    renderSolDeals();
  });

  for (const btn of document.querySelectorAll("[data-sol-days]")) {
    btn.addEventListener("click", () => {
      solDays = Number(btn.dataset.solDays);
      for (const other of document.querySelectorAll("[data-sol-days]")) {
        other.setAttribute("aria-pressed", String(other === btn));
      }
      drawSolChart();
    });
  }

  const solPlotEl = byId("solPlot");
  solPlotEl.addEventListener("pointermove", (e) => {
    if (!solInspection) return;
    const { points, x } = solInspection;
    const px = e.clientX - solPlotEl.getBoundingClientRect().left;
    let i = 0;
    while (i + 1 < points.length && x(points[i + 1].t) <= px) i++;
    inspectSol(i);
  });
  solPlotEl.addEventListener("pointerleave", () => {
    if (solInspection) solInspection.marker.setAttribute("visibility", "hidden");
    byId("solTip").hidden = true;
  });
  solPlotEl.addEventListener("keydown", (e) => {
    if (!solInspection) return;
    if (e.key === "Escape") {
      solInspection.marker.setAttribute("visibility", "hidden");
      byId("solTip").hidden = true;
      return;
    }
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return;
    e.preventDefault();
    if (e.key === "Home") inspectSol(0);
    else if (e.key === "End") inspectSol(solInspection.points.length - 1);
    else inspectSol(solActivePoint + (e.key === "ArrowRight" ? 1 : -1));
  });

  let solPlotWidth = 0;
  new ResizeObserver(() => {
    if (!solData) return;
    const w = Math.round(solPlotEl.getBoundingClientRect().width);
    if (w > 0 && w !== solPlotWidth) {
      solPlotWidth = w;
      drawSolChart();
    }
  }).observe(solPlotEl);

  async function loadSolana() {
    try {
      const response = await fetch("solana.json", { cache: "no-cache" });
      if (!response.ok) throw new Error(String(response.status));
      solData = await response.json();
    } catch {
      byId("solStatusMeta").textContent = "Solana snapshot pending";
      byId("solEquitySub").textContent = "Waiting for first Solana snapshot publish";
      byId("solOpenMeta").textContent = "Standby";
      byId("solPageInfo").textContent = "Snapshot unavailable";
      return;
    }
    updateSolSummary();
    drawSolChart();
    renderSolOpenPositions();
    filterSolDeals(false);
  }

  loadSolana();
})();
