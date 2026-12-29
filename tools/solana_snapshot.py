"""Reconstruct public Solana bot performance, open positions, and closed deals from on-chain history."""

from __future__ import annotations

import argparse
import collections
import json
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_RPC = "https://api.mainnet-beta.solana.com"
PNL_SCALE = 10_000
WSOL_MINT = "So11111111111111111111111111111111111111112"
STABLE_MINTS = {
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",
}
TOKEN_PROGRAMS = (
    "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA",
    "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb",
)


def short_mint(mint: str) -> str:
    if len(mint) <= 10:
        return mint
    return f"{mint[:4]}\u2026{mint[-4:]}"


def _open_cache(cache_path: Path) -> sqlite3.Connection:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(cache_path, timeout=30)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS tx_cache (
            signature TEXT PRIMARY KEY,
            block_time INTEGER,
            slot INTEGER,
            payload TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sol_price_cache (
            minute_ts INTEGER PRIMARY KEY,
            price_usd REAL NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS token_meta_cache (
            mint TEXT PRIMARY KEY,
            symbol TEXT NOT NULL,
            name TEXT NOT NULL,
            updated_at INTEGER NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def _http_json(
    url: str,
    *,
    body: dict[str, Any] | None = None,
    timeout: float = 20.0,
    retries: int = 4,
) -> Any:
    headers = {"User-Agent": "gilad-markets/1.0"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=data, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code not in {429, 500, 502, 503, 504} or attempt + 1 == retries:
                raise
            wait = exc.headers.get("Retry-After", "") if exc.headers else ""
            if wait.isdigit():
                if int(wait) > 10:
                    raise
                time.sleep(int(wait))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_exc = exc
            if attempt + 1 == retries:
                raise
        time.sleep(0.5 * (2**attempt))
    raise RuntimeError(f"Request failed: {last_exc}")


def rpc_call(rpc_url: str, method: str, params: list[Any], timeout: float = 20.0) -> Any:
    payload = _http_json(
        rpc_url,
        body={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
        timeout=timeout,
    )
    if isinstance(payload, dict) and payload.get("error"):
        raise RuntimeError(f"Solana RPC {method} failed: {payload['error']}")
    return payload["result"]


def fetch_sol_spot_usd() -> float:
    try:
        res = _http_json("https://api.binance.com/api/v3/ticker/price?symbol=SOLUSDT", timeout=10.0)
        return float(res["price"])
    except Exception:
        res = _http_json("https://api.coinbase.com/v2/prices/SOL-USD/spot", timeout=10.0)
        return float(res["data"]["amount"])


def fetch_sol_price_at(
    block_time: int,
    *,
    cache_conn: sqlite3.Connection | None = None,
) -> float:
    minute_ts = (int(block_time) // 60) * 60
    if cache_conn is not None:
        row = cache_conn.execute(
            "SELECT price_usd FROM sol_price_cache WHERE minute_ts = ?", (minute_ts,)
        ).fetchone()
        if row is not None:
            return float(row[0])
    url = (
        "https://api.binance.com/api/v3/klines?symbol=SOLUSDT&interval=1m"
        f"&startTime={minute_ts * 1000}&limit=1"
    )
    rows = _http_json(url, timeout=10.0)
    if not rows or len(rows[0]) < 5 or int(rows[0][0]) // 1000 != minute_ts:
        # Today's price would misstate an old trade. Retry at the next refresh.
        raise ValueError("Historical SOL price unavailable")
    price = float(rows[0][4])
    if cache_conn is not None:
        cache_conn.execute(
            "INSERT OR REPLACE INTO sol_price_cache (minute_ts, price_usd) VALUES (?, ?)",
            (minute_ts, price),
        )
        cache_conn.commit()
    return price


def fetch_token_quotes(
    mints: list[str],
    *,
    cache_conn: sqlite3.Connection | None = None,
    active_mints: set[str] | None = None,
) -> dict[str, dict[str, Any]]:
    unique = [m for m in dict.fromkeys(mints) if m and m != WSOL_MINT and m not in STABLE_MINTS]
    out: dict[str, dict[str, Any]] = {}
    if not unique:
        return out
    need_live = set(active_mints or ())
    to_fetch: list[str] = []
    for mint in unique:
        if cache_conn is not None and mint not in need_live:
            row = cache_conn.execute(
                "SELECT symbol, name FROM token_meta_cache WHERE mint = ?", (mint,)
            ).fetchone()
            if row is not None:
                out[mint] = {"symbol": row[0], "name": row[1], "priceUsd": None}
                continue
        to_fetch.append(mint)

    now_ts = int(time.time())
    for i in range(0, len(to_fetch), 30):
        chunk = to_fetch[i : i + 30]
        url = "https://api.dexscreener.com/tokens/v1/solana/" + ",".join(
            urllib.parse.quote(m, safe="") for m in chunk
        )
        try:
            pairs = _http_json(url, timeout=12.0)
        except Exception:
            pairs = []
        best_by_mint: dict[str, tuple[float, dict[str, Any]]] = {}
        if isinstance(pairs, list):
            for pair in pairs:
                if pair.get("chainId") != "solana":
                    continue
                base = pair.get("baseToken") or {}
                mint = base.get("address")
                if mint not in chunk:
                    continue
                liq = float(((pair.get("liquidity") or {}).get("usd")) or 0.0)
                prev = best_by_mint.get(mint)
                if prev is None or liq > prev[0]:
                    best_by_mint[mint] = (liq, pair)
        for mint in chunk:
            best = best_by_mint.get(mint)
            if best:
                pair = best[1]
                base = pair.get("baseToken") or {}
                symbol = str(base.get("symbol") or "").strip() or short_mint(mint)
                name = str(base.get("name") or "").strip() or symbol
                raw_px = pair.get("priceUsd")
                price_usd = float(raw_px) if raw_px not in (None, "") else None
            else:
                symbol = short_mint(mint)
                name = symbol
                price_usd = None
            out[mint] = {"symbol": symbol, "name": name, "priceUsd": price_usd}
            if cache_conn is not None:
                cache_conn.execute(
                    "INSERT OR REPLACE INTO token_meta_cache (mint, symbol, name, updated_at) VALUES (?, ?, ?, ?)",
                    (mint, symbol, name, now_ts),
                )
        if cache_conn is not None:
            cache_conn.commit()
    return out


def fetch_live_balances(wallet: str, rpc_url: str) -> dict[str, Any]:
    sol_res = rpc_call(rpc_url, "getBalance", [wallet])
    sol_bal = float(sol_res["value"]) / 1e9
    tokens: dict[str, float] = {}
    for program in TOKEN_PROGRAMS:
        tok_res = rpc_call(
            rpc_url,
            "getTokenAccountsByOwner",
            [wallet, {"programId": program}, {"encoding": "jsonParsed"}],
        )
        for acct in tok_res.get("value") or []:
            info = (((acct.get("account") or {}).get("data") or {}).get("parsed") or {}).get("info") or {}
            mint = info.get("mint")
            amount = float(((info.get("tokenAmount") or {}).get("uiAmount")) or 0.0)
            if mint and amount > 0:
                tokens[mint] = tokens.get(mint, 0.0) + amount
    return {"sol": sol_bal, "tokens": tokens}


def fetch_wallet_transactions(
    wallet: str,
    rpc_url: str,
    cache_conn: sqlite3.Connection,
) -> list[tuple[int, int, dict[str, Any]]]:
    cached_rows = cache_conn.execute(
        "SELECT signature, block_time, slot, payload FROM tx_cache ORDER BY slot ASC, signature ASC"
    ).fetchall()
    cached_sigs = {row[0] for row in cached_rows}
    newest_row = cache_conn.execute(
        "SELECT signature FROM tx_cache ORDER BY slot DESC, rowid DESC LIMIT 1"
    ).fetchone()
    until_sig = newest_row[0] if newest_row else None

    new_sigs: list[dict[str, Any]] = []
    before: str | None = None
    for _ in range(25):
        opts: dict[str, Any] = {"limit": 1000}
        if before:
            opts["before"] = before
        if until_sig:
            opts["until"] = until_sig
        batch = rpc_call(rpc_url, "getSignaturesForAddress", [wallet, opts])
        if not batch:
            break
        for item in batch:
            if item["signature"] not in cached_sigs:
                new_sigs.append(item)
        if len(batch) < 1000:
            break
        before = batch[-1]["signature"]

    for item in reversed(new_sigs):
        sig = item["signature"]
        tx = rpc_call(
            rpc_url,
            "getTransaction",
            [sig, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 0}],
        )
        if tx is None:
            continue
        bt = tx.get("blockTime") or item.get("blockTime") or 0
        slot = tx.get("slot") or item.get("slot") or 0
        cache_conn.execute(
            "INSERT OR IGNORE INTO tx_cache (signature, block_time, slot, payload) VALUES (?, ?, ?, ?)",
            (sig, int(bt), int(slot), json.dumps(tx, separators=(",", ":"))),
        )
        cache_conn.commit()
        time.sleep(0.18)

    all_rows = cache_conn.execute(
        "SELECT slot, block_time, payload FROM tx_cache ORDER BY slot ASC, block_time ASC, rowid ASC"
    ).fetchall()
    return [(int(slot or 0), int(bt or 0), json.loads(payload)) for slot, bt, payload in all_rows]


def _account_keys(tx: dict[str, Any]) -> list[str]:
    raw_keys = ((tx.get("transaction") or {}).get("message") or {}).get("accountKeys") or []
    return [k["pubkey"] if isinstance(k, dict) else str(k) for k in raw_keys]


def _token_sums(entries: list[dict[str, Any]] | None, wallet: str) -> dict[str, float]:
    totals: dict[str, float] = collections.defaultdict(float)
    for entry in entries or []:
        if entry.get("owner") != wallet:
            continue
        mint = entry.get("mint")
        if not mint:
            continue
        tok = entry.get("uiTokenAmount") or {}
        if tok.get("uiAmountString") not in (None, ""):
            amt = float(tok["uiAmountString"])
        else:
            amt = float(tok.get("uiAmount") or 0.0)
        totals[mint] += amt
    return dict(totals)


def _format_price(price: float | None) -> float | None:
    if price is None:
        return None
    return float(f"{price:.6g}")


def _closed_deal_record(
    lot: dict[str, Any],
    *,
    closed_at: int,
    token_quotes: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    mint = lot["mint"]
    meta = token_quotes.get(mint) or {}
    symbol = meta.get("symbol") or short_mint(mint)
    name = meta.get("name") or symbol
    bought_qty = lot["bought_qty"]
    sold_qty = lot["sold_qty"]
    cost_usd = lot["cost_usd"]
    proceeds_usd = lot["proceeds_usd"]
    cost_sol = lot["cost_sol"]
    proceeds_sol = lot["proceeds_sol"]
    pnl_units = int(round((proceeds_usd - cost_usd) * PNL_SCALE))
    return {
        "symbol": symbol,
        "name": name,
        "mintShort": short_mint(mint),
        "side": "LONG",
        "opened": int(lot["opened"]),
        "closed": int(closed_at),
        "holdSec": max(0, int(closed_at) - int(lot["opened"])),
        "entryPrice": _format_price(cost_usd / bought_qty) if bought_qty > 0 else None,
        "exitPrice": _format_price(proceeds_usd / sold_qty) if sold_qty > 0 else None,
        "qty": round(bought_qty, 4),
        "costSol": round(cost_sol, 6),
        "proceedsSol": round(proceeds_sol, 6),
        "costUsd": round(cost_usd, 2),
        "proceedsUsd": round(proceeds_usd, 2),
        "pnl": pnl_units,
        "pnlSol": round(proceeds_sol - cost_sol, 6),
        "returnPct": round(((proceeds_usd - cost_usd) / cost_usd) * 100.0, 2)
        if cost_usd > 0
        else 0.0,
        "feesSol": round(lot["fees_sol"], 6),
        "buys": int(lot["buys"]),
        "sells": int(lot["sells"]),
        "history": {
            "opened": int(lot["opened"]),
            "openingEquity": lot["opening_equity"],
        },
    }


def reconstruct(
    wallet: str,
    transactions: list[tuple[int, int, dict[str, Any]]],
    live_balances: dict[str, Any],
    sol_spot_usd: float,
    token_quotes: dict[str, dict[str, Any]],
    sol_price_lookup: Any,
    now: int,
    live: bool = False,
) -> dict[str, Any]:
    ordered = sorted(
        ((int(slot), int(bt), tx) for slot, bt, tx in transactions if bt and tx and tx.get("meta")),
        key=lambda item: (item[0], item[1]),
    )
    external_flows: list[dict[str, int]] = []
    open_lots: dict[str, dict[str, Any]] = {}
    deals: list[dict[str, Any]] = []
    funded_sol = 0.0
    funded_usd = 0.0
    first_funded_at: int | None = None
    same_second_equity: dict[int, int] = {}

    for _slot, bt, tx in ordered:
        meta = tx.get("meta") or {}
        if meta.get("err") is not None:
            continue
        keys = _account_keys(tx)
        wallet_idx = keys.index(wallet) if wallet in keys else None
        if wallet_idx is None:
            continue
        pre_bals = meta.get("preBalances") or []
        post_bals = meta.get("postBalances") or []
        if wallet_idx >= len(pre_bals) or wallet_idx >= len(post_bals):
            continue

        pre_native_sol = float(pre_bals[wallet_idx]) / 1e9
        post_native_sol = float(post_bals[wallet_idx]) / 1e9
        native_delta = post_native_sol - pre_native_sol
        fee_sol = (float(meta.get("fee") or 0) / 1e9) if wallet_idx == 0 else 0.0

        pre_toks = _token_sums(meta.get("preTokenBalances"), wallet)
        post_toks = _token_sums(meta.get("postTokenBalances"), wallet)
        all_mints = set(pre_toks) | set(post_toks)

        pre_wsol = pre_toks.get(WSOL_MINT, 0.0)
        wsol_delta = post_toks.get(WSOL_MINT, 0.0) - pre_wsol
        total_sol_delta = native_delta + wsol_delta

        stable_delta = sum(post_toks.get(m, 0.0) - pre_toks.get(m, 0.0) for m in STABLE_MINTS)
        trade_deltas = {
            m: post_toks.get(m, 0.0) - pre_toks.get(m, 0.0)
            for m in all_mints
            if m != WSOL_MINT and m not in STABLE_MINTS and abs(post_toks.get(m, 0.0) - pre_toks.get(m, 0.0)) > 1e-12
        }

        sol_px = float(sol_price_lookup(bt))

        if not trade_deltas:
            if abs(total_sol_delta + fee_sol) >= 0.001 or abs(stable_delta) >= 0.5:
                flow_usd = total_sol_delta * sol_px + stable_delta
                flow_units = int(round(flow_usd * PNL_SCALE))
                if flow_units:
                    external_flows.append({"at": int(bt), "amount": flow_units})
                funded_sol += total_sol_delta
                funded_usd += flow_usd
                if total_sol_delta > 0 or stable_delta > 0:
                    first_funded_at = bt if first_funded_at is None else min(first_funded_at, bt)
            continue

        mint, tok_delta = max(trade_deltas.items(), key=lambda kv: abs(kv[1]))
        if tok_delta > 0:
            spent_sol = max(0.0, -total_sol_delta)
            spent_stable = max(0.0, -stable_delta)
            # Filter out unsolicited zero-cost scam token airdrops.
            if wallet_idx != 0 and spent_sol <= 1e-6 and spent_stable <= 1e-4:
                continue
            if spent_sol <= 1e-6 and spent_stable <= 1e-4:
                continue
            spent_usd = spent_sol * sol_px + spent_stable
            total_sol_equiv = spent_sol + (spent_stable / sol_px if sol_px > 0 else 0.0)
            lot = open_lots.get(mint)
            if lot is None:
                if bt in same_second_equity:
                    eq_units = same_second_equity[bt]
                else:
                    other_open_usd = sum(
                        max(0.0, o["cost_usd"] - o["proceeds_usd"])
                        for m, o in open_lots.items()
                        if m != mint
                    )
                    pre_eq_usd = max(
                        spent_usd,
                        (pre_native_sol + pre_wsol) * sol_px
                        + sum(pre_toks.get(m, 0.0) for m in STABLE_MINTS)
                        + other_open_usd,
                    )
                    eq_units = max(1, int(round(pre_eq_usd * PNL_SCALE)))
                    same_second_equity[bt] = eq_units
                lot = {
                    "mint": mint,
                    "opened": int(bt),
                    "updated": int(bt),
                    "bought_qty": 0.0,
                    "sold_qty": 0.0,
                    "cost_sol": 0.0,
                    "proceeds_sol": 0.0,
                    "cost_usd": 0.0,
                    "proceeds_usd": 0.0,
                    "fees_sol": 0.0,
                    "buys": 0,
                    "sells": 0,
                    "opening_equity": {"at": max(1, int(bt) - 1), "value": eq_units},
                }
                open_lots[mint] = lot
            lot["bought_qty"] += tok_delta
            lot["cost_sol"] += total_sol_equiv
            lot["cost_usd"] += spent_usd
            lot["fees_sol"] += fee_sol
            lot["buys"] += 1
            lot["updated"] = int(bt)
        elif tok_delta < 0:
            lot = open_lots.get(mint)
            if lot is None:
                continue
            sold_amt = -tok_delta
            recv_sol = max(0.0, total_sol_delta)
            recv_stable = max(0.0, stable_delta)
            recv_usd = recv_sol * sol_px + recv_stable
            recv_sol_equiv = recv_sol + (recv_stable / sol_px if sol_px > 0 else 0.0)
            lot["sold_qty"] += sold_amt
            lot["proceeds_sol"] += recv_sol_equiv
            lot["proceeds_usd"] += recv_usd
            lot["fees_sol"] += fee_sol
            lot["sells"] += 1
            lot["updated"] = int(bt)
            remaining = max(0.0, lot["bought_qty"] - lot["sold_qty"])
            if remaining <= lot["bought_qty"] * 1e-3:
                deals.append(_closed_deal_record(lot, closed_at=bt, token_quotes=token_quotes))
                del open_lots[mint]

    live_tokens: dict[str, float] = dict((live_balances or {}).get("tokens") or {})
    open_positions: list[dict[str, Any]] = []
    for mint, lot in list(open_lots.items()):
        live_qty = float(live_tokens.get(mint, 0.0))
        if live_qty <= max(1e-9, lot["bought_qty"] * 1e-3) and lot["sold_qty"] > 0:
            deals.append(
                _closed_deal_record(
                    lot, closed_at=int(lot["updated"]), token_quotes=token_quotes
                )
            )
            continue
        rem_qty = live_qty if live_qty > 0 else max(0.0, lot["bought_qty"] - lot["sold_qty"])
        meta = token_quotes.get(mint) or {}
        symbol = meta.get("symbol") or short_mint(mint)
        name = meta.get("name") or symbol
        mark_px = meta.get("priceUsd")
        entry_px = (lot["cost_usd"] / lot["bought_qty"]) if lot["bought_qty"] > 0 else None
        mark_val = (rem_qty * float(mark_px)) if mark_px is not None else None
        est_total_val = (mark_val + lot["proceeds_usd"]) if mark_val is not None else None
        unrealized_units = (
            int(round((est_total_val - lot["cost_usd"]) * PNL_SCALE))
            if est_total_val is not None
            else None
        )
        ret_pct = (
            round(((est_total_val - lot["cost_usd"]) / lot["cost_usd"]) * 100.0, 2)
            if (est_total_val is not None and lot["cost_usd"] > 0)
            else None
        )
        open_positions.append(
            {
                "symbol": symbol,
                "name": name,
                "mintShort": short_mint(mint),
                "side": "LONG",
                "opened": int(lot["opened"]),
                "updated": int(lot["updated"]),
                "boughtQty": round(lot["bought_qty"], 4),
                "remainingQty": round(rem_qty, 4),
                "soldQty": round(lot["sold_qty"], 4),
                "entryPrice": _format_price(entry_px),
                "markPrice": _format_price(float(mark_px)) if mark_px is not None else None,
                "costSol": round(lot["cost_sol"], 6),
                "costUsd": round(lot["cost_usd"], 2),
                "realizedUsd": round(lot["proceeds_usd"], 2),
                "markValueUsd": round(mark_val, 2) if mark_val is not None else None,
                "unrealizedPnl": unrealized_units,
                "returnPct": ret_pct,
                "buys": int(lot["buys"]),
                "sells": int(lot["sells"]),
            }
        )

    deals.sort(key=lambda d: (-d["closed"], d["symbol"], d["pnl"]))
    open_positions.sort(key=lambda p: (-p["opened"], p["symbol"]))
    external_flows.sort(key=lambda f: (f["at"], f["amount"]))

    sol_balance = float((live_balances or {}).get("sol") or 0.0)
    open_value_usd = sum(
        p["markValueUsd"] if p["markValueUsd"] is not None else p["costUsd"]
        for p in open_positions
    )
    equity_usd = sol_balance * float(sol_spot_usd) + open_value_usd
    equity_sol = sol_balance + (open_value_usd / float(sol_spot_usd) if sol_spot_usd > 0 else 0.0)

    return {
        "version": 1,
        "checked": int(now),
        "bot": "Grok Night Desk",
        "chain": "Solana",
        "live": live,
        "currency": "USD",
        "unit": PNL_SCALE,
        "wallet": {
            "solBalance": round(sol_balance, 6),
            "solPriceUsd": round(float(sol_spot_usd), 4),
            "equityUsd": round(equity_usd, 2),
            "equitySol": round(equity_sol, 6),
            "openValueUsd": round(open_value_usd, 2),
            "fundedSol": round(funded_sol, 6),
            "fundedUsd": round(funded_usd, 2),
            "firstFundedAt": first_funded_at,
        },
        "externalFlows": external_flows,
        "openPositions": open_positions,
        "deals": deals,
    }


def _collect_mints(
    transactions: list[tuple[int, int, dict[str, Any]]],
    live_balances: dict[str, Any],
) -> tuple[list[str], set[str]]:
    mints: list[str] = []
    for _slot, _bt, tx in transactions:
        meta = (tx or {}).get("meta") or {}
        for entry in (meta.get("preTokenBalances") or []) + (meta.get("postTokenBalances") or []):
            m = entry.get("mint")
            if m and m != WSOL_MINT and m not in STABLE_MINTS:
                mints.append(m)
    active = {
        m
        for m in ((live_balances or {}).get("tokens") or {})
        if m != WSOL_MINT and m not in STABLE_MINTS
    }
    mints.extend(active)
    return list(dict.fromkeys(mints)), active


def solana_snapshot(
    wallet: str,
    *,
    rpc_url: str | None = None,
    cache_path: Path | None = None,
    live: bool = False,
) -> dict[str, Any]:
    local_dir = Path(__file__).resolve().parents[1] / ".local"
    if rpc_url is None:
        rpc_file = local_dir / "solana-rpc.txt"
        rpc_url = (
            rpc_file.read_text(encoding="utf-8").strip()
            if rpc_file.is_file() and rpc_file.read_text(encoding="utf-8").strip()
            else DEFAULT_RPC
        )
    cache_file = cache_path or (local_dir / "solana-tx-cache-v1.sqlite3")
    conn = _open_cache(cache_file)
    try:
        sol_spot = fetch_sol_spot_usd()
        live_balances = fetch_live_balances(wallet, rpc_url)
        txs = fetch_wallet_transactions(wallet, rpc_url, conn)
        mints, active_mints = _collect_mints(txs, live_balances)
        quotes = fetch_token_quotes(mints, cache_conn=conn, active_mints=active_mints)
        now = int(time.time())
        max_bt = max((bt for _slot, bt, _tx in txs), default=0)
        if now < max_bt <= now + 60:
            now = max_bt
        return reconstruct(
            wallet,
            txs,
            live_balances,
            sol_spot,
            quotes,
            lambda ts: fetch_sol_price_at(ts, cache_conn=conn),
            now,
            live,
        )
    finally:
        conn.close()


if __name__ == "__main__":
    if __package__:
        from .public_data import public_snapshot
    else:
        from public_data import public_snapshot

    parser = argparse.ArgumentParser()
    parser.add_argument("wallet_file", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--rpc", default=None)
    args = parser.parse_args()
    wallet_addr = args.wallet_file.read_text(encoding="utf-8").strip()
    doc = public_snapshot(solana_snapshot(wallet_addr, rpc_url=args.rpc))
    args.output.write_text(
        json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
