"""Reconstruct public BNB Chain bot performance, open positions, and closed deals from on-chain history."""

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

LIVE_RPCS = (
    "https://bsc-dataseed.binance.org",
    "https://bsc-rpc.publicnode.com",
)
PNL_SCALE = 10_000
WBNB = "0xbb4cdb9cbd36b01bd1cbaebf2de08d9173bc095c"
STABLE_TOKENS = frozenset(
    {
        "0x55d398326f99059ff775485246999027b3197955",  # USDT
        "0x8ac76a51cc950d9822d68b83fe1ad97b32cd580d",  # USDC
        "0xe9e7cea3dedca5984780bafc599bd69add087d56",  # BUSD
        "0x8d0d000ee44948fc98c9b98a4fa4921476f08b0d",  # USD1
    }
)


def short_addr(addr: str) -> str:
    if len(addr) <= 12:
        return addr
    return f"{addr[:6]}\u2026{addr[-4:]}"


def _open_cache(cache_path: Path) -> sqlite3.Connection:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(cache_path, timeout=30)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS transfers (
            uid TEXT PRIMARY KEY,
            direction TEXT NOT NULL,
            block_num INTEGER NOT NULL,
            block_ts INTEGER NOT NULL,
            tx_hash TEXT NOT NULL,
            payload TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sync_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS bnb_price_cache (
            minute_ts INTEGER PRIMARY KEY,
            price_usd REAL NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS token_meta_cache (
            token_addr TEXT PRIMARY KEY,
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
        raise RuntimeError(f"BSC RPC {method} failed: {payload['error']}")
    return payload["result"]


def fetch_bnb_spot_usd() -> float:
    try:
        res = _http_json(
            "https://api.binance.com/api/v3/ticker/price?symbol=BNBUSDT",
            timeout=10.0,
        )
        return float(res["price"])
    except Exception:
        res = _http_json("https://api.coinbase.com/v2/prices/BNB-USD/spot", timeout=10.0)
        return float(res["data"]["amount"])


def fetch_bnb_price_at(
    block_ts: int,
    *,
    cache_conn: sqlite3.Connection | None = None,
) -> float:
    minute_ts = (int(block_ts) // 60) * 60
    if cache_conn is not None:
        row = cache_conn.execute(
            "SELECT price_usd FROM bnb_price_cache WHERE minute_ts = ?", (minute_ts,)
        ).fetchone()
        if row is not None:
            return float(row[0])
    url = (
        "https://api.binance.com/api/v3/klines?symbol=BNBUSDT&interval=1m"
        f"&startTime={minute_ts * 1000}&limit=1"
    )
    rows = _http_json(url, timeout=10.0)
    if not rows or len(rows[0]) < 5 or int(rows[0][0]) // 1000 != minute_ts:
        # Today's price would misstate an old trade. Retry at the next refresh.
        raise ValueError("Historical BNB price unavailable")
    price = float(rows[0][4])
    if cache_conn is not None:
        cache_conn.execute(
            "INSERT OR REPLACE INTO bnb_price_cache (minute_ts, price_usd) VALUES (?, ?)",
            (minute_ts, price),
        )
        cache_conn.commit()
    return price


def fetch_token_quotes(
    token_addrs: list[str],
    *,
    cache_conn: sqlite3.Connection | None = None,
    active_addrs: set[str] | None = None,
) -> dict[str, dict[str, Any]]:
    unique = [
        a.lower()
        for a in dict.fromkeys(a.lower() for a in token_addrs)
        if a and a.lower() != WBNB and a.lower() not in STABLE_TOKENS
    ]
    out: dict[str, dict[str, Any]] = {}
    if not unique:
        return out
    need_live = {a.lower() for a in (active_addrs or ())}
    to_fetch: list[str] = []
    for addr in unique:
        if cache_conn is not None and addr not in need_live:
            row = cache_conn.execute(
                "SELECT symbol, name FROM token_meta_cache WHERE token_addr = ?", (addr,)
            ).fetchone()
            if row is not None:
                out[addr] = {"symbol": row[0], "name": row[1], "priceUsd": None}
                continue
        to_fetch.append(addr)

    now_ts = int(time.time())
    for i in range(0, len(to_fetch), 30):
        chunk = to_fetch[i : i + 30]
        url = "https://api.dexscreener.com/tokens/v1/bsc/" + ",".join(
            urllib.parse.quote(a, safe="") for a in chunk
        )
        try:
            pairs = _http_json(url, timeout=12.0)
        except Exception:
            pairs = []
        best_by_addr: dict[str, tuple[float, dict[str, Any]]] = {}
        if isinstance(pairs, list):
            for pair in pairs:
                if pair.get("chainId") != "bsc":
                    continue
                base = pair.get("baseToken") or {}
                addr = str(base.get("address") or "").lower()
                if addr not in chunk:
                    continue
                liq = float(((pair.get("liquidity") or {}).get("usd")) or 0.0)
                prev = best_by_addr.get(addr)
                if prev is None or liq > prev[0]:
                    best_by_addr[addr] = (liq, pair)
        for addr in chunk:
            best = best_by_addr.get(addr)
            if best:
                pair = best[1]
                base = pair.get("baseToken") or {}
                symbol = str(base.get("symbol") or "").strip() or short_addr(addr)
                name = str(base.get("name") or "").strip() or symbol
                raw_px = pair.get("priceUsd")
                price_usd = float(raw_px) if raw_px not in (None, "") else None
            else:
                symbol = short_addr(addr)
                name = symbol
                price_usd = None
            out[addr] = {"symbol": symbol, "name": name, "priceUsd": price_usd}
            if cache_conn is not None and best:
                cache_conn.execute(
                    "INSERT OR REPLACE INTO token_meta_cache (token_addr, symbol, name, updated_at) VALUES (?, ?, ?, ?)",
                    (addr, symbol, name, now_ts),
                )
        if cache_conn is not None:
            cache_conn.commit()
    return out


def _live_rpc(method: str, params: list[Any]) -> Any:
    last_exc: Exception | None = None
    for url in LIVE_RPCS:
        try:
            return rpc_call(url, method, params, timeout=12.0)
        except Exception as exc:
            last_exc = exc
    raise RuntimeError(f"No public BNB node answered {method}") from last_exc


def history_is_complete(
    wallet: str, transfers: list[dict[str, Any]], live_wei: int, nonce: int
) -> bool:
    """Prove from the chain's own counters that no trade or BNB transfer is missing.

    Every trade needs a transaction of this wallet, so its count must agree, and
    the stored amounts and fees must add up to the live balance to the last wei.
    """
    w = wallet.lower()
    balance, sent = 0, set()
    for txh, group in _dedupe_transfers(transfers).items():
        for tr in group:
            if tr.get("category") not in ("external", "internal"):
                continue
            outgoing = str(tr.get("from") or "").lower() == w
            if tr.get("receiptsStatus", 1) != 0:
                value = _parse_int(tr.get("value")) or 0
                if str(tr.get("to") or "").lower() == w:
                    balance += value
                if outgoing:
                    balance -= value
            if outgoing and tr.get("category") == "external":
                sent.add(txh)
                balance -= (_parse_int(tr.get("gasUsed")) or 0) * (
                    _parse_int(tr.get("gasPrice")) or 0
                )
    return bool(sent) and len(sent) == nonce and balance == live_wei


def load_transfers(
    wallet: str, archive_rpc: str | None, conn: sqlite3.Connection
) -> tuple[list[dict[str, Any]], float]:
    """Use the stored history while it is complete, and the archive only to extend it."""
    nonce = int(_live_rpc("eth_getTransactionCount", [wallet, "latest"]), 16)
    live_wei = int(_live_rpc("eth_getBalance", [wallet, "latest"]), 16)
    stored = _stored_transfers(conn)
    if not history_is_complete(wallet, stored, live_wei, nonce):
        if archive_rpc is None:
            raise RuntimeError("BNB history changed and no archive node is configured")
        stored = fetch_wallet_transfers(wallet, archive_rpc, conn)
    return stored, live_wei / 1e18


def fetch_live_token_balances(
    wallet: str,
    candidates: dict[str, int],
) -> dict[str, float]:
    """Query live BEP-20 balanceOf for token contracts that still appear non-zero."""
    if not candidates:
        return {}
    clean_w = wallet.lower().replace("0x", "").rjust(64, "0")
    call_data = "0x70a08231" + clean_w
    balances: dict[str, float] = {}
    for token_addr, decimals in candidates.items():
        res = _live_rpc("eth_call", [{"to": token_addr, "data": call_data}, "latest"])
        raw = int(res, 16) if res and res != "0x" else 0
        balances[token_addr.lower()] = float(raw) / (10**decimals)
    return balances


def fetch_wallet_transfers(
    wallet: str,
    rpc_url: str,
    cache_conn: sqlite3.Connection,
) -> list[dict[str, Any]]:
    sync_row = cache_conn.execute(
        "SELECT value FROM sync_meta WHERE key = 'last_block'"
    ).fetchone()
    last_block = int(sync_row[0]) if sync_row else 0
    block_bounds: dict[str, str] = {}
    if last_block > 0:
        latest_blk = _parse_int(rpc_call(rpc_url, "eth_blockNumber", [])) or last_block
        if latest_blk > max(0, last_block - 20):
            block_bounds = {
                "fromBlock": hex(max(1, min(last_block - 20, latest_blk - 1))),
                "toBlock": hex(latest_blk),
            }

    max_seen_block = last_block
    for direction in ("toAddress", "fromAddress"):
        page_key: str | None = None
        for _ in range(30):
            params: dict[str, Any] = {
                "category": ["external", "internal", "20"],
                direction: wallet,
                "maxCount": "0x64",
                **block_bounds,
            }
            if page_key:
                params["pageKey"] = page_key
            res = rpc_call(rpc_url, "nr_getAssetTransfers", [params], timeout=20.0)
            batch = (res or {}).get("transfers") or []
            for tr in batch:
                bnum = _parse_int(tr.get("blockNum")) or 0
                bts = int(tr.get("blockTimeStamp") or 0)
                txh = str(tr.get("hash") or "").lower()
                uid = f"{direction}:{tr.get('category')}:{tr.get('id')}:{txh}:{tr.get('logIndex')}:{tr.get('traceIndex')}"
                cache_conn.execute(
                    "INSERT OR REPLACE INTO transfers (uid, direction, block_num, block_ts, tx_hash, payload) VALUES (?, ?, ?, ?, ?, ?)",
                    (uid, direction, bnum, bts, txh, json.dumps(tr, separators=(",", ":"))),
                )
                if bnum > max_seen_block:
                    max_seen_block = bnum
            page_key = (res or {}).get("pageKey") or ""
            if not page_key or not batch:
                break
            time.sleep(0.15)
        cache_conn.commit()

    if max_seen_block > last_block:
        cache_conn.execute(
            "INSERT OR REPLACE INTO sync_meta (key, value) VALUES ('last_block', ?)",
            (str(max_seen_block),),
        )
        cache_conn.commit()

    return _stored_transfers(cache_conn)


def _stored_transfers(cache_conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = cache_conn.execute(
        "SELECT payload FROM transfers ORDER BY block_num ASC, block_ts ASC, tx_hash ASC, uid ASC"
    ).fetchall()
    return [json.loads(r[0]) for r in rows]


def _parse_int(val: Any) -> int | None:
    if val is None or val == "":
        return None
    if isinstance(val, int):
        return val
    s = str(val).strip()
    if s.startswith("0x") or s.startswith("0X"):
        return int(s, 16)
    return int(s, 10)


def _format_price(price: float | None) -> float | None:
    if price is None:
        return None
    return float(f"{price:.6g}")


def _token_meta(
    addr: str,
    token_quotes: dict[str, dict[str, Any]],
    fallback_meta: dict[str, dict[str, str]],
) -> tuple[str, str, float | None]:
    q = token_quotes.get(addr) or {}
    fb = fallback_meta.get(addr) or {}
    short = short_addr(addr)
    q_sym = str(q.get("symbol") or "").strip()
    fb_sym = str(fb.get("symbol") or "").strip()
    symbol = q_sym if (q_sym and q_sym != short) else (fb_sym or short)
    q_name = str(q.get("name") or "").strip()
    fb_name = str(fb.get("name") or "").strip()
    name = q_name if (q_name and q_name != short) else (fb_name or symbol)
    return symbol, name, q.get("priceUsd")


def _closed_deal_record(
    lot: dict[str, Any],
    *,
    closed_at: int,
    token_quotes: dict[str, dict[str, Any]],
    fallback_meta: dict[str, dict[str, str]],
) -> dict[str, Any]:
    addr = lot["token_addr"]
    symbol, name, _ = _token_meta(addr, token_quotes, fallback_meta)
    bought_qty = lot["bought_qty"]
    sold_qty = lot["sold_qty"]
    cost_usd = lot["cost_usd"]
    proceeds_usd = lot["proceeds_usd"]
    cost_native = lot["cost_native"]
    proceeds_native = lot["proceeds_native"]
    pnl_units = int(round((proceeds_usd - cost_usd) * PNL_SCALE))
    return {
        "symbol": symbol,
        "name": name,
        "tokenShort": short_addr(addr),
        "side": "LONG",
        "opened": int(lot["opened"]),
        "closed": int(closed_at),
        "holdSec": max(0, int(closed_at) - int(lot["opened"])),
        "entryPrice": _format_price(cost_usd / bought_qty) if bought_qty > 0 else None,
        "exitPrice": _format_price(proceeds_usd / sold_qty) if sold_qty > 0 else None,
        "qty": round(bought_qty, 4),
        "costNative": round(cost_native, 6),
        "proceedsNative": round(proceeds_native, 6),
        "costUsd": round(cost_usd, 2),
        "proceedsUsd": round(proceeds_usd, 2),
        "pnl": pnl_units,
        "pnlNative": round(proceeds_native - cost_native, 6),
        "returnPct": round(((proceeds_usd - cost_usd) / cost_usd) * 100.0, 2)
        if cost_usd > 0
        else 0.0,
        "feesNative": round(lot["fees_native"], 6),
        "buys": int(lot["buys"]),
        "sells": int(lot["sells"]),
        "history": {
            "opened": int(lot["opened"]),
            "openingEquity": lot["opening_equity"],
        },
    }


def _dedupe_transfers(transfers: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    by_hash: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    seen_keys: set[tuple[Any, ...]] = set()
    for tr in transfers:
        txh = str(tr.get("hash") or "").lower()
        if not txh:
            continue
        key = (
            txh,
            tr.get("category"),
            str(tr.get("from") or "").lower(),
            str(tr.get("to") or "").lower(),
            str(tr.get("contractAddress") or "").lower(),
            str(tr.get("value") or "0"),
            tr.get("logIndex"),
            tr.get("traceIndex"),
        )
        if key in seen_keys:
            continue
        seen_keys.add(key)
        by_hash[txh].append(tr)
    return by_hash


def reconstruct(
    wallet: str,
    transfers: list[dict[str, Any]],
    live_bnb: float,
    live_tokens: dict[str, float],
    bnb_spot_usd: float,
    token_quotes: dict[str, dict[str, Any]],
    bnb_price_lookup: Any,
    now: int,
    live: bool = False,
) -> dict[str, Any]:
    w = wallet.lower()
    by_hash = _dedupe_transfers(transfers)
    ordered_txs = sorted(
        by_hash.items(),
        key=lambda kv: (
            min(_parse_int(t.get("blockNum")) or 0 for t in kv[1]),
            min(int(t.get("blockTimeStamp") or 0) for t in kv[1]),
            kv[0],
        ),
    )

    fallback_meta: dict[str, dict[str, str]] = {}
    external_flows: list[dict[str, int]] = []
    open_lots: dict[str, dict[str, Any]] = {}
    deals: list[dict[str, Any]] = []
    running_bnb = 0.0
    funded_native = 0.0
    funded_usd = 0.0
    first_funded_at: int | None = None
    same_second_equity: dict[int, int] = {}

    for _txh, grp in ordered_txs:
        bt = max(int(t.get("blockTimeStamp") or 0) for t in grp)
        if bt <= 0:
            continue

        ext_from_wallet = [
            t
            for t in grp
            if t.get("category") == "external" and str(t.get("from") or "").lower() == w
        ]
        is_wallet_tx = bool(ext_from_wallet)
        gas_bnb = sum(
            (float(_parse_int(t.get("gasUsed")) or 0) * float(_parse_int(t.get("gasPrice")) or 0))
            / 1e18
            for t in ext_from_wallet
        )
        receipts_ok = all(t.get("receiptsStatus", 1) != 0 for t in ext_from_wallet)
        if is_wallet_tx and not receipts_ok:
            running_bnb = max(0.0, running_bnb - gas_bnb)
            continue

        bnb_in = 0.0
        bnb_out = 0.0
        tok_deltas: dict[str, float] = collections.defaultdict(float)
        for tr in grp:
            cat = tr.get("category")
            frm = str(tr.get("from") or "").lower()
            to = str(tr.get("to") or "").lower()
            raw_val = _parse_int(tr.get("value")) or 0
            if cat in ("external", "internal"):
                amt_bnb = float(raw_val) / 1e18
                if to == w:
                    bnb_in += amt_bnb
                if frm == w:
                    bnb_out += amt_bnb
            elif cat == "20":
                caddr = str(tr.get("contractAddress") or "").lower()
                if not caddr:
                    continue
                dec = int(str(tr.get("decimal") or "18"), 10)
                amt_tok = float(raw_val) / (10**dec)
                if to == w:
                    tok_deltas[caddr] += amt_tok
                if frm == w:
                    tok_deltas[caddr] -= amt_tok
                sym = str(tr.get("asset") or "").strip()
                nm = str(tr.get("name") or "").strip()
                if sym and caddr not in fallback_meta:
                    fallback_meta[caddr] = {"symbol": sym, "name": nm or sym}

        net_bnb_delta = bnb_in - bnb_out - gas_bnb
        wbnb_delta = tok_deltas.get(WBNB, 0.0)
        total_bnb_delta = net_bnb_delta + wbnb_delta
        stable_delta = sum(tok_deltas.get(m, 0.0) for m in STABLE_TOKENS)
        trade_deltas = {
            m: d
            for m, d in tok_deltas.items()
            if m != WBNB and m not in STABLE_TOKENS and abs(d) > 1e-12
        }

        bnb_px = float(bnb_price_lookup(bt))

        # Ignore unsolicited incoming BEP-20 spam tokens when wallet didn't send the tx.
        if not is_wallet_tx and trade_deltas and bnb_out == 0 and stable_delta >= 0:
            running_bnb += total_bnb_delta
            continue

        # ERC-20 approve (0 BNB moved, 0 token delta): attribute gas fee to open lot if any.
        if is_wallet_tx and not trade_deltas and bnb_in == 0 and bnb_out == 0 and abs(stable_delta) < 0.01:
            target = str(ext_from_wallet[0].get("to") or "").lower()
            if target in open_lots and gas_bnb > 0:
                lot = open_lots[target]
                lot["fees_native"] += gas_bnb
                lot["cost_native"] += gas_bnb
                lot["cost_usd"] += gas_bnb * bnb_px
            running_bnb = max(0.0, running_bnb - gas_bnb)
            continue

        # External BNB or stablecoin deposit/withdrawal.
        if not trade_deltas:
            if abs(bnb_in - bnb_out) >= 1e-4 or abs(stable_delta) >= 0.5:
                flow_usd = total_bnb_delta * bnb_px + stable_delta
                flow_units = int(round(flow_usd * PNL_SCALE))
                if flow_units:
                    external_flows.append({"at": int(bt), "amount": flow_units})
                funded_native += total_bnb_delta
                funded_usd += flow_usd
                if total_bnb_delta > 0 or stable_delta > 0:
                    first_funded_at = bt if first_funded_at is None else min(first_funded_at, bt)
            running_bnb = max(0.0, running_bnb + total_bnb_delta)
            continue

        if not is_wallet_tx:
            running_bnb = max(0.0, running_bnb + total_bnb_delta)
            continue

        token_addr, tok_delta = max(trade_deltas.items(), key=lambda kv: abs(kv[1]))
        if tok_delta > 0:
            spent_bnb = max(0.0, -total_bnb_delta)
            spent_stable = max(0.0, -stable_delta)
            if spent_bnb <= 1e-8 and spent_stable <= 1e-4:
                running_bnb = max(0.0, running_bnb + total_bnb_delta)
                continue
            spent_usd = spent_bnb * bnb_px + spent_stable
            total_bnb_equiv = spent_bnb + (spent_stable / bnb_px if bnb_px > 0 else 0.0)
            pre_bnb = max(0.0, running_bnb)
            lot = open_lots.get(token_addr)
            if lot is None:
                if bt in same_second_equity:
                    eq_units = same_second_equity[bt]
                else:
                    other_open_usd = sum(
                        max(0.0, o["cost_usd"] - o["proceeds_usd"])
                        for a, o in open_lots.items()
                        if a != token_addr
                    )
                    pre_eq_usd = max(spent_usd, pre_bnb * bnb_px + other_open_usd)
                    eq_units = max(1, int(round(pre_eq_usd * PNL_SCALE)))
                    same_second_equity[bt] = eq_units
                lot = {
                    "token_addr": token_addr,
                    "opened": int(bt),
                    "updated": int(bt),
                    "bought_qty": 0.0,
                    "sold_qty": 0.0,
                    "cost_native": 0.0,
                    "proceeds_native": 0.0,
                    "cost_usd": 0.0,
                    "proceeds_usd": 0.0,
                    "fees_native": 0.0,
                    "buys": 0,
                    "sells": 0,
                    "opening_equity": {"at": max(1, int(bt) - 1), "value": eq_units},
                }
                open_lots[token_addr] = lot
            lot["bought_qty"] += tok_delta
            lot["cost_native"] += total_bnb_equiv
            lot["cost_usd"] += spent_usd
            lot["fees_native"] += gas_bnb
            lot["buys"] += 1
            lot["updated"] = int(bt)
            running_bnb = max(0.0, running_bnb + total_bnb_delta)
        elif tok_delta < 0:
            lot = open_lots.get(token_addr)
            running_bnb = max(0.0, running_bnb + total_bnb_delta)
            if lot is None:
                continue
            sold_amt = -tok_delta
            recv_bnb = max(0.0, total_bnb_delta)
            recv_stable = max(0.0, stable_delta)
            recv_usd = recv_bnb * bnb_px + recv_stable
            recv_bnb_equiv = recv_bnb + (recv_stable / bnb_px if bnb_px > 0 else 0.0)
            lot["sold_qty"] += sold_amt
            lot["proceeds_native"] += recv_bnb_equiv
            lot["proceeds_usd"] += recv_usd
            lot["fees_native"] += gas_bnb
            lot["sells"] += 1
            lot["updated"] = int(bt)
            remaining = max(0.0, lot["bought_qty"] - lot["sold_qty"])
            if remaining <= lot["bought_qty"] * 1e-3:
                deals.append(
                    _closed_deal_record(
                        lot,
                        closed_at=bt,
                        token_quotes=token_quotes,
                        fallback_meta=fallback_meta,
                    )
                )
                del open_lots[token_addr]

    open_positions: list[dict[str, Any]] = []
    for addr, lot in list(open_lots.items()):
        live_qty = float((live_tokens or {}).get(addr, 0.0))
        if live_qty <= max(1e-9, lot["bought_qty"] * 1e-3) and lot["sold_qty"] > 0:
            deals.append(
                _closed_deal_record(
                    lot,
                    closed_at=int(lot["updated"]),
                    token_quotes=token_quotes,
                    fallback_meta=fallback_meta,
                )
            )
            continue
        rem_qty = live_qty if live_qty > 0 else max(0.0, lot["bought_qty"] - lot["sold_qty"])
        symbol, name, mark_px = _token_meta(addr, token_quotes, fallback_meta)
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
                "tokenShort": short_addr(addr),
                "side": "LONG",
                "opened": int(lot["opened"]),
                "updated": int(lot["updated"]),
                "boughtQty": round(lot["bought_qty"], 4),
                "remainingQty": round(rem_qty, 4),
                "soldQty": round(lot["sold_qty"], 4),
                "entryPrice": _format_price(entry_px),
                "markPrice": _format_price(float(mark_px)) if mark_px is not None else None,
                "costNative": round(lot["cost_native"], 6),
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

    open_value_usd = sum(
        p["markValueUsd"] if p["markValueUsd"] is not None else p["costUsd"]
        for p in open_positions
    )
    equity_usd = float(live_bnb) * float(bnb_spot_usd) + open_value_usd
    equity_native = float(live_bnb) + (
        open_value_usd / float(bnb_spot_usd) if bnb_spot_usd > 0 else 0.0
    )

    return {
        "version": 1,
        "checked": int(now),
        "bot": "Grok Night Desk · BNB",
        "chain": "BNB Chain",
        "nativeSymbol": "BNB",
        "live": live,
        "currency": "USD",
        "unit": PNL_SCALE,
        "wallet": {
            "nativeBalance": round(float(live_bnb), 6),
            "nativePriceUsd": round(float(bnb_spot_usd), 4),
            "equityUsd": round(equity_usd, 2),
            "equityNative": round(equity_native, 6),
            "openValueUsd": round(open_value_usd, 2),
            "fundedNative": round(funded_native, 6),
            "fundedUsd": round(funded_usd, 2),
            "firstFundedAt": first_funded_at,
        },
        "externalFlows": external_flows,
        "openPositions": open_positions,
        "deals": deals,
    }


def _open_candidate_decimals(wallet: str, transfers: list[dict[str, Any]]) -> tuple[list[str], dict[str, int]]:
    w = wallet.lower()
    all_addrs: list[str] = []
    net_tokens: dict[str, float] = collections.defaultdict(float)
    decimals: dict[str, int] = {}
    wallet_txs = {
        str(tr.get("hash") or "").lower()
        for tr in transfers
        if tr.get("category") == "external" and str(tr.get("from") or "").lower() == w
    }
    for tr in transfers:
        if tr.get("category") != "20":
            continue
        txh = str(tr.get("hash") or "").lower()
        if txh not in wallet_txs:
            continue
        caddr = str(tr.get("contractAddress") or "").lower()
        if not caddr or caddr == WBNB or caddr in STABLE_TOKENS:
            continue
        all_addrs.append(caddr)
        dec = int(str(tr.get("decimal") or "18"), 10)
        decimals[caddr] = dec
        raw_val = _parse_int(tr.get("value")) or 0
        amt = float(raw_val) / (10**dec)
        if str(tr.get("to") or "").lower() == w:
            net_tokens[caddr] += amt
        if str(tr.get("from") or "").lower() == w:
            net_tokens[caddr] -= amt
    active = {a: decimals[a] for a, qty in net_tokens.items() if qty > 1e-9}
    return list(dict.fromkeys(all_addrs)), active


def bnb_snapshot(
    wallet: str,
    *,
    rpc_url: str | None = None,
    cache_path: Path | None = None,
    live: bool = False,
) -> dict[str, Any]:
    local_dir = Path(__file__).resolve().parents[1] / ".local"
    if rpc_url is None:
        rpc_file = local_dir / "bnb-rpc.txt"
        rpc_url = (
            rpc_file.read_text(encoding="utf-8").strip()
            if rpc_file.is_file() and rpc_file.read_text(encoding="utf-8").strip()
            else None
        )
    cache_file = cache_path or (local_dir / "bnb-tx-cache-v1.sqlite3")
    conn = _open_cache(cache_file)
    try:
        bnb_spot = fetch_bnb_spot_usd()
        transfers, live_bnb = load_transfers(wallet, rpc_url, conn)
        all_addrs, active_decimals = _open_candidate_decimals(wallet, transfers)
        live_tokens = fetch_live_token_balances(wallet, active_decimals)
        active_addrs = {a for a, bal in live_tokens.items() if bal > 0}
        quotes = fetch_token_quotes(all_addrs, cache_conn=conn, active_addrs=active_addrs)
        now = int(time.time())
        max_bt = max((int(tr.get("blockTimeStamp") or 0) for tr in transfers), default=0)
        if now < max_bt <= now + 60:
            now = max_bt
        return reconstruct(
            wallet,
            transfers,
            live_bnb,
            live_tokens,
            bnb_spot,
            quotes,
            lambda ts: fetch_bnb_price_at(ts, cache_conn=conn),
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
    doc = public_snapshot(bnb_snapshot(wallet_addr, rpc_url=args.rpc))
    args.output.write_text(
        json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
