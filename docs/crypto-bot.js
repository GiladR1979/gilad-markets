"use strict";

(() => {
  const usdPrecise = new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });

  function fmtTokenPrice(price) {
    if (price == null || !Number.isFinite(price) || price <= 0) return "—";
    if (price >= 1)
      return "$" + price.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 3 });
    if (price >= 0.01)
      return "$" + price.toLocaleString("en-US", { minimumFractionDigits: 4, maximumFractionDigits: 4 });
    const exp = Math.floor(Math.log10(price));
    let zeroCount = Math.max(0, -exp - 1);
    let sig = Math.round(price * Math.pow(10, zeroCount + 3));
    if (sig >= 1000) {
      sig = Math.round(sig / 10);
      zeroCount = Math.max(0, zeroCount - 1);
    }
    if (zeroCount <= 4) {
      return "$" + price.toFixed(zeroCount + 3).replace(/\.?0+$/, "");
    }
    const sub = String(zeroCount).replace(/\d/g, (d) =>
      String.fromCharCode(0x2080 + Number(d)),
    );
    const sigStr = String(sig).replace(/0+$/, "") || "0";
    return `$0.0${sub}${sigStr}`;
  }

  function fmtQty(qty) {
    if (qty == null || !Number.isFinite(qty)) return "—";
    const abs = Math.abs(qty);
    if (abs >= 1e12) return Number((qty / 1e12).toFixed(2)) + "T";
    if (abs >= 1e9) return Number((qty / 1e9).toFixed(2)) + "B";
    if (abs >= 1e6) return Number((qty / 1e6).toFixed(2)) + "M";
    if (abs >= 1e3) return Number((qty / 1e3).toFixed(1)) + "K";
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

  function mountCryptoBot(cfg) {
    const p = cfg.prefix;
    const sym = cfg.nativeSymbol;
    let botData = null;
    let rangeDays = 0;
    let page = 0;
    const pageSize = 8;
    let visible = [];
    let inspection = null;
    let activePoint = 0;

    const unitScale = () => botData?.unit ?? 10000;
    const walletInfo = () => botData?.wallet ?? {};
    const nativeBalance = (w) => w.nativeBalance ?? w.solBalance;
    const nativePrice = (w) => w.nativePriceUsd ?? w.solPriceUsd;
    const fundedNative = (w) => w.fundedNative ?? w.fundedSol;
    const dealPnlNative = (d) => d.pnlNative ?? d.pnlSol ?? 0;
    const dealCostNative = (d) => d.costNative ?? d.costSol;
    const dealProceedsNative = (d) => d.proceedsNative ?? d.proceedsSol;
    const dealFeesNative = (d) => d.feesNative ?? d.feesSol;
    const dealShortAddr = (d) => d.tokenShort ?? d.mintShort ?? "";

    function botCash(units) {
      const x = Math.abs(units) / unitScale();
      const val = x > 0 && x < 0.005 ? "<$0.01" : usdPrecise.format(x);
      return (units < 0 ? "−" : units > 0 ? "+" : "") + val;
    }

    function fmtNative(amount, { signed = false } = {}) {
      if (amount == null || Number.isNaN(amount)) return "—";
      const abs = Math.abs(amount);
      const digits = abs > 0 && abs < 0.01 ? 5 : abs < 1 ? 4 : 3;
      const num = abs.toLocaleString("en-US", { maximumFractionDigits: digits });
      const prefix = signed ? (amount > 0 ? "+" : amount < 0 ? "−" : "") : amount < 0 ? "−" : "";
      return `${prefix}${num} ${sym}`;
    }

    function setMoney(id, units) {
      const el = byId(id);
      if (!el) return;
      el.textContent = botCash(units);
      el.classList.remove("pos", "neg");
      if (signClass(units)) el.classList.add(signClass(units));
    }

    function dealsInWindow(allDeals) {
      if (!rangeDays) return allDeals;
      const end = Math.max(botData.checked, ...allDeals.map((d) => d.closed));
      const start = end - rangeDays * 86400;
      return allDeals.filter((d) => d.closed >= start && d.closed <= end);
    }

    function updateSummary() {
      const w = walletInfo();
      const deals = botData.deals ?? [];
      const open = botData.openPositions ?? [];
      const realized = sum(deals);
      const realizedNative = deals.reduce((acc, d) => acc + dealPnlNative(d), 0);
      const unrealized = open.reduce(
        (acc, row) => (row.unrealizedPnl != null ? acc + row.unrealizedPnl : acc),
        0,
      );
      const combinedPnl = realized + unrealized;

      setMoney(`${p}Pnl`, combinedPnl);
      byId(`${p}PnlCard`).dataset.tone =
        combinedPnl > 0 ? "pos" : combinedPnl < 0 ? "neg" : "flat";

      const pnlParts = [];
      if (deals.length)
        pnlParts.push(`Realized ${botCash(realized)} (${fmtNative(realizedNative, { signed: true })})`);
      else pnlParts.push("No closed trades yet");
      if (open.length) pnlParts.push(`Open ${botCash(unrealized)}`);
      if (w.fundedUsd)
        pnlParts.push(`Funded $${w.fundedUsd.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`);
      byId(`${p}PnlSub`).textContent = pnlParts.join(" · ");

      byId(`${p}Equity`).textContent =
        w.equityUsd != null ? usdPrecise.format(w.equityUsd) : "—";
      byId(`${p}EquityCard`).dataset.tone =
        (w.equityUsd ?? 0) > 0 ? "pos" : "flat";
      const px = nativePrice(w);
      const spotStr = px != null ? `$${px.toFixed(2)}/${sym}` : sym;
      byId(`${p}EquitySub`).textContent =
        `${fmtNative(nativeBalance(w))} free · ${fmtNative(fundedNative(w))} net funded @ ${spotStr}`;

      byId(`${p}Count`).textContent = deals.length.toLocaleString("en-US");
      const countBar = byId(`${p}CountBar`);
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
        byId(`${p}CountSub`).textContent =
          `First ${sym} close · ${localCloseTime.format(earliest * 1000)}`;
      } else {
        byId(`${p}CountSub`).textContent = w.firstFundedAt
          ? `Wallet funded · ${localCloseTime.format(w.firstFundedAt * 1000)}`
          : `Waiting for first closed ${sym} deal`;
      }

      const badge = byId(`${p}LiveBadge`);
      if (badge) badge.hidden = !botData.live;
      const bal = nativeBalance(w);
      const statusParts = [botData.bot ?? cfg.defaultBot, cfg.chainLabel];
      if (open.length) statusParts.push(`${open.length} open`);
      if (bal != null) statusParts.push(fmtNative(bal));
      statusParts.push(
        "Updated " + dateAt(botData.checked, { dateStyle: "medium", timeStyle: "short" }) + " UTC",
      );
      byId(`${p}StatusMeta`).textContent = statusParts.join(" · ");
    }

    function renderOutcomes(rows) {
      const won = rows.filter((r) => r.pnl > 0).length;
      const lost = rows.filter((r) => r.pnl < 0).length;
      const flat = rows.length - won - lost;
      const winPct = rows.length ? (100 * won) / rows.length : 0;

      byId(`${p}OutcomePeriod`).textContent = rangeDays
        ? `Past ${rangeDays === 1 ? "24 hours" : rangeDays + " days"}`
        : "All time";
      byId(`${p}WinRate`).textContent = rows.length ? Math.round(winPct) + "%" : "—";
      byId(`${p}Wins`).textContent = won;
      byId(`${p}Losses`).textContent = lost;
      byId(`${p}Flats`).textContent = flat;

      const ringSvg = byId(`${p}RingSvg`);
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

    function renderApyCardLocal(estimate, openCount = 0) {
      const { text, tier, reason, count, days, missingCount } = estimate;
      const card = byId(`${p}Apy`);
      const image = byId(`${p}-apy-image`);
      const value = byId(`${p}-apy-value`);
      const funded = estimate.flowCount > 0;
      card.dataset.tier = tier ?? "unavailable";
      byId(`${p}-apy-heading`).textContent = funded
        ? `Money-weighted ${sym} APY`
        : `Estimated ${sym} bankroll APY`;
      if (tier && image.dataset.tier !== tier) {
        image.src = "apy/" + tier + ".webp";
        image.alt = apyPortraits[tier] ?? "";
        image.dataset.tier = tier;
      }
      const displayText =
        typeof formatApyDisplay === "function"
          ? formatApyDisplay(estimate)
          : text;
      const periodDisplay =
        typeof formatPeriodDisplay === "function"
          ? formatPeriodDisplay(estimate.periodText)
          : (estimate.periodText ?? "");
      image.hidden = !tier;
      value.textContent = displayText;
      value.title = displayText !== text ? text : "";
      if (tier) {
        value.style.setProperty("--apy-value-size", Math.min(18, 125 / displayText.length) + "cqi");
      } else {
        value.style.removeProperty("--apy-value-size");
      }

      const sample = byId(`${p}-apy-sample`);
      const dealsLabel =
        count.toLocaleString() + (count === 1 ? ` closed ${sym} deal` : ` closed ${sym} deals`);
      if (reason === "no-closed-deals") {
        sample.textContent =
          openCount > 0
            ? `${openCount.toLocaleString()} open ${sym} position${openCount === 1 ? "" : "s"} running. APY calculates once deals close.`
            : `Wallet funded & standing by. APY calculates once the first ${sym} deal closes.`;
      } else if (reason === "missing-history") {
        sample.textContent = `APY unavailable. Entry/close timestamps missing for ${missingCount} of ${dealsLabel}.`;
      } else if (reason === "missing-equity") {
        sample.textContent =
          estimate.start != null
            ? `Starting ${sym} wallet equity unavailable for ${localCloseTime.format(estimate.start * 1000)}.`
            : `Starting ${sym} wallet equity unavailable for these deals.`;
      } else if (reason === "no-duration") {
        sample.textContent =
          "APY unavailable. Opening equity and final close share the same timestamp.";
      } else if (reason === "missing-flows") {
        sample.textContent =
          `APY unavailable. External ${sym} transfers could not be verified.`;
      } else if (reason && estimate.lossExceedsCapital) {
        sample.textContent =
          `Losses exceed the opening ${sym} bankroll plus net funding, so APY cannot be compounded.`;
      } else if (reason) {
        sample.textContent = `APY unavailable for the selected ${sym} deals.`;
      } else {
        sample.textContent =
          (funded ? "Money-weighted return " : "Period return ") +
          periodDisplay +
          " over " +
          apyDuration(days) +
          " · " +
          dealsLabel;
      }

      const inputs = byId(`${p}-apy-inputs`);
      inputs.hidden = estimate.start == null && estimate.pnl == null;
      if (!inputs.hidden) {
        const unit = unitScale();
        byId(`${p}-apy-equity`).textContent =
          estimate.equity == null ? "Unavailable" : usdPrecise.format(estimate.equity / unit);
        const eqRow = byId(`${p}-apy-equity-at-row`);
        eqRow.hidden = estimate.equity == null || estimate.equityAt == null;
        if (!eqRow.hidden) {
          const instant = new Date(estimate.equityAt * 1000);
          const timeEl = byId(`${p}-apy-equity-at`);
          timeEl.dateTime = instant.toISOString();
          timeEl.textContent = localCloseTime.format(instant);
          timeEl.title = preciseCloseTime.format(instant);
        }
        byId(`${p}-apy-pnl`).textContent =
          estimate.pnl == null ? "Unavailable" : botCash(estimate.pnl);
        byId(`${p}-apy-funding`).textContent =
          estimate.flowCount == null || estimate.netFlows == null
            ? "Unverified"
            : `${botCash(estimate.netFlows)} · ${estimate.flowCount.toLocaleString()} ${estimate.flowCount === 1 ? "transfer" : "transfers"}`;
        byId(`${p}-apy-return-label`).textContent = funded
          ? "Money-weighted return"
          : "Period return";
        byId(`${p}-apy-period-return-row`).hidden = estimate.periodText == null;
        byId(`${p}-apy-period-return`).textContent = periodDisplay;
        byId(`${p}-apy-period-label`).textContent =
          estimate.equityAt == null ? "Deal dates" : "Observed period";
        byId(`${p}-apy-period`).textContent =
          estimate.start == null || estimate.end == null
            ? "Unavailable"
            : localCloseTime.formatRange(estimate.start * 1000, estimate.end * 1000);
      }
    }

    function drawChart() {
      if (!botData) return;
      const plot = byId(`${p}Plot`);
      byId(`${p}Tip`).hidden = true;
      inspection = null;

      const deals = botData.deals ?? [];
      const end = deals.length
        ? Math.max(botData.checked, ...deals.map((d) => d.closed))
        : botData.checked;
      const windowDeals = dealsInWindow(deals)
        .slice()
        .sort((a, b) => a.closed - b.closed);
      const total = sum(windowDeals);

      renderOutcomes(windowDeals);
      renderApyCardLocal(
        dealApy.calculate(windowDeals, botData.externalFlows ?? []),
        (botData.openPositions ?? []).length,
      );

      const winEl = byId(`${p}WindowResult`);
      winEl.textContent = "Period P&L  " + botCash(total);
      winEl.classList.remove("pos", "neg");
      if (signClass(total)) winEl.classList.add(signClass(total));
      const lineKey = document.querySelector(`.${p}-line-key`);
      if (lineKey) lineKey.style.background = total < 0 ? "#b54534" : "#237356";

      const w = Math.round(plot.getBoundingClientRect().width);
      const h = Math.round(plot.getBoundingClientRect().height);
      if (w < 1 || h < 1) return;
      plot.replaceChildren();
      plot.setAttribute("viewBox", `0 0 ${w} ${h}`);

      if (!windowDeals.length) {
        const openCnt = (botData.openPositions ?? []).length;
        const msg = openCnt
          ? `${openCnt} open ${sym} position${openCnt === 1 ? "" : "s"} · No closes yet`
          : `No closed ${sym} deals yet · Standing by`;
        svg(
          "text",
          { x: w / 2, y: h / 2, "text-anchor": "middle", class: "empty-chart" },
          plot,
          msg,
        );
        return;
      }

      const start = rangeDays
        ? end - rangeDays * 86400
        : Math.min(windowDeals[0].opened ?? windowDeals[0].closed - 60, windowDeals[0].closed - 60);
      const points = [{ t: start, v: 0, label: "Start" }];
      let running = 0;
      for (const d of windowDeals) {
        running += d.pnl;
        points.push({ t: d.closed, v: running, label: d.symbol });
      }

      const unit = unitScale();
      const values = points.map((pt) => pt.v / unit);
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
      const zeroPct =
        (clamp((y(0) - top) / Math.max(1, bottom - top), 0, 1) * 100).toFixed(2) + "%";
      const washId = `${p}Wash`;
      const lineId = `${p}LineGrad`;
      const wash = svg(
        "linearGradient",
        { id: washId, x1: 0, y1: top, x2: 0, y2: bottom, gradientUnits: "userSpaceOnUse" },
        defs,
      );
      svg("stop", { offset: "0%", "stop-color": "#237356", "stop-opacity": 0.25 }, wash);
      svg("stop", { offset: zeroPct, "stop-color": "#237356", "stop-opacity": 0.04 }, wash);
      svg("stop", { offset: zeroPct, "stop-color": "#b54534", "stop-opacity": 0.04 }, wash);
      svg("stop", { offset: "100%", "stop-color": "#b54534", "stop-opacity": 0.24 }, wash);

      const lineGrad = svg(
        "linearGradient",
        { id: lineId, x1: 0, y1: top, x2: 0, y2: bottom, gradientUnits: "userSpaceOnUse" },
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
        intraday
          ? { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }
          : { month: "short", day: "numeric" },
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
          .map((pt, i) => (i === 0 ? `M${x(pt.t)} ${y(pt.v)}` : `H${x(pt.t)}V${y(pt.v)}`))
          .join(" ") +
        "H" +
        right;
      svg("path", { d: path + `V${y(0)}H${left}Z`, fill: `url(#${washId})` }, plot);
      svg(
        "path",
        {
          d: path,
          fill: "none",
          stroke: `url(#${lineId})`,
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
      inspection = { points, x, y, w, top, marker, hair, ball };
      activePoint = points.length - 1;
    }

    function inspect(index) {
      if (!inspection) return;
      const { points, x, y, w, top, marker, hair, ball } = inspection;
      activePoint = clamp(index, 0, points.length - 1);
      const pt = points[activePoint];
      const px = x(pt.t);
      const py = y(pt.v);
      const tip = byId(`${p}Tip`);
      marker.setAttribute("visibility", "visible");
      hair.setAttribute("x1", px);
      hair.setAttribute("x2", px);
      ball.setAttribute("cx", px);
      ball.setAttribute("cy", py);
      const suffix = pt.label ? " · " + pt.label : "";
      tip.textContent = localCloseTime.format(pt.t * 1000) + " · " + botCash(pt.v) + suffix;
      tip.hidden = false;
      tip.style.left =
        Math.max(4, Math.min(w - tip.offsetWidth - 4, px - tip.offsetWidth / 2)) + "px";
      tip.style.top = (py < top + 36 ? py + 12 : py - 36) + "px";
    }

    function renderOpenPositions() {
      const rowsEl = byId(`${p}OpenRows`);
      const emptyEl = byId(`${p}OpenEmpty`);
      const metaEl = byId(`${p}OpenMeta`);
      const open = botData.openPositions ?? [];
      rowsEl.replaceChildren();

      if (!open.length) {
        rowsEl.hidden = true;
        emptyEl.hidden = false;
        const w = walletInfo();
        const bal = nativeBalance(w);
        metaEl.textContent = "0 open positions";
        emptyEl.replaceChildren(
          span(
            "strong",
            "",
            `Wallet funded (${fmtNative(bal)} · ${w.equityUsd != null ? usdPrecise.format(w.equityUsd) : "—"}) & standing by`,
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
          span("span", `${p}-badge-dot`, ""),
          document.createTextNode(dealShortAddr(pos)),
          span("span", "live-tag", "OPEN"),
        );
        const opened = span(
          "span",
          "open-since",
          `Opened ${localCloseTime.format(pos.opened * 1000)} (${fmtHold(botData.checked - pos.opened)})`,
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
          uPnl != null ? botCash(uPnl) : "Cost $" + pos.costUsd.toFixed(2),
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
          span("span", "", `Cost ${fmtNative(dealCostNative(pos))} ($${pos.costUsd.toFixed(2)})`),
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

    function renderDeals() {
      const list = byId(`${p}Rows`);
      list.replaceChildren();
      const start = page * pageSize;
      const items = visible.slice(start, start + pageSize);

      if (!items.length) {
        const msg = (botData.deals ?? []).length
          ? `No ${sym} deals match these filters.`
          : `No closed ${sym} trades yet — completed deals will appear here with full entry, exit, hold time, and P&L details.`;
        const empty = span("li", "empty", msg);
        if ((botData.deals ?? []).length) {
          const reset = document.createElement("button");
          reset.type = "button";
          reset.className = "reset-filters";
          reset.textContent = "Reset filters";
          reset.addEventListener("click", () => {
            byId(`${p}Search`).value = "";
            byId(`${p}Result`).value = "all";
            filterDeals();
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
            span("span", `${p}-badge-dot`, ""),
            document.createTextNode(`${dealShortAddr(deal)} · ${deal.buys}B / ${deal.sells}S`),
          );
          const h4 = span("h4", "market-name sol-market", deal.symbol);
          if (deal.name && deal.name !== deal.symbol) {
            h4.append(span("span", "sol-token-name", " · " + deal.name));
          }
          leftHead.append(source, h4);

          const rightHead = span("div", "sol-deal-pnl-col", "");
          rightHead.append(
            span("strong", "pnl " + signClass(deal.pnl), botCash(deal.pnl)),
            span(
              "span",
              "sol-pnl-sub",
              `${fmtNative(dealPnlNative(deal), { signed: true })} (${fmtPct(deal.returnPct)})`,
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
            ["Invested", `${fmtNative(dealCostNative(deal))} ($${deal.costUsd.toFixed(2)})`],
            ["Proceeds", `${fmtNative(dealProceedsNative(deal))} ($${deal.proceedsUsd.toFixed(2)})`],
            ["Hold time", fmtHold(deal.holdSec)],
            ["Network fees", fmtNative(dealFeesNative(deal))],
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

      byId(`${p}Prev`).disabled = page === 0;
      byId(`${p}Next`).disabled = (page + 1) * pageSize >= visible.length;
      byId(`${p}PageInfo`).textContent = items.length
        ? `${start + 1}–${start + items.length} of ${visible.length} ${sym} deals`
        : "0 deals";
    }

    function filterDeals(preservePage = false) {
      if (!botData) return;
      const deals = botData.deals ?? [];
      const term = byId(`${p}Search`).value.toLocaleLowerCase().trim();
      const filter = byId(`${p}Result`).value;
      visible = deals.filter((d) => {
        const textMatch =
          d.symbol.toLocaleLowerCase().includes(term) ||
          (d.name ?? "").toLocaleLowerCase().includes(term) ||
          dealShortAddr(d).toLocaleLowerCase().includes(term);
        if (!textMatch) return false;
        if (filter === "win") return d.pnl > 0;
        if (filter === "loss") return d.pnl < 0;
        if (filter === "flat") return d.pnl === 0;
        return true;
      });
      const maxPage = Math.max(0, Math.ceil(visible.length / pageSize) - 1);
      page = preservePage === true ? Math.min(page, maxPage) : 0;
      renderDeals();
    }

    byId(`${p}Search`).addEventListener("input", () => filterDeals(false));
    byId(`${p}Result`).addEventListener("change", () => filterDeals(false));
    byId(`${p}Prev`).addEventListener("click", () => {
      page = Math.max(0, page - 1);
      renderDeals();
    });
    byId(`${p}Next`).addEventListener("click", () => {
      page++;
      renderDeals();
    });

    const daysAttr = `data-${p}-days`;
    const dayBtns = document.querySelectorAll(`[${daysAttr}]`);
    for (const btn of dayBtns) {
      btn.addEventListener("click", () => {
        rangeDays = Number(btn.getAttribute(daysAttr));
        for (const other of dayBtns) {
          other.setAttribute("aria-pressed", String(other === btn));
        }
        drawChart();
      });
    }

    const plotEl = byId(`${p}Plot`);
    plotEl.addEventListener("pointermove", (e) => {
      if (!inspection) return;
      const { points, x } = inspection;
      const px = e.clientX - plotEl.getBoundingClientRect().left;
      let i = 0;
      while (i + 1 < points.length && x(points[i + 1].t) <= px) i++;
      inspect(i);
    });
    plotEl.addEventListener("pointerleave", () => {
      if (inspection) inspection.marker.setAttribute("visibility", "hidden");
      byId(`${p}Tip`).hidden = true;
    });
    plotEl.addEventListener("keydown", (e) => {
      if (!inspection) return;
      if (e.key === "Escape") {
        inspection.marker.setAttribute("visibility", "hidden");
        byId(`${p}Tip`).hidden = true;
        return;
      }
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return;
      e.preventDefault();
      if (e.key === "Home") inspect(0);
      else if (e.key === "End") inspect(inspection.points.length - 1);
      else inspect(activePoint + (e.key === "ArrowRight" ? 1 : -1));
    });

    let plotWidth = 0;
    new ResizeObserver(() => {
      if (!botData) return;
      const w = Math.round(plotEl.getBoundingClientRect().width);
      if (w > 0 && w !== plotWidth) {
        plotWidth = w;
        drawChart();
      }
    }).observe(plotEl);

    async function load() {
      try {
        const response = await fetch(cfg.file, { cache: "no-cache" });
        if (!response.ok) throw new Error(String(response.status));
        botData = await response.json();
      } catch {
        byId(`${p}StatusMeta`).textContent = `${cfg.chainLabel} snapshot pending`;
        byId(`${p}EquitySub`).textContent = `Waiting for first ${sym} snapshot publish`;
        byId(`${p}OpenMeta`).textContent = "Standby";
        byId(`${p}PageInfo`).textContent = "Snapshot unavailable";
        return;
      }
      updateSummary();
      drawChart();
      renderOpenPositions();
      filterDeals(false);
    }

    load();
  }

  mountCryptoBot({
    prefix: "sol",
    file: "solana.json",
    nativeSymbol: "SOL",
    chainLabel: "Solana mainnet",
    defaultBot: "Grok Night Desk",
  });

  mountCryptoBot({
    prefix: "bnb",
    file: "bnb.json",
    nativeSymbol: "BNB",
    chainLabel: "BNB Smart Chain",
    defaultBot: "Grok Night Desk · BNB",
  });
})();
