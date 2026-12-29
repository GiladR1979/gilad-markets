"""Read verified live Crypto Odds Bot trades and equity checkpoints without touching secrets."""

import collections
import csv
import json
import re
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

if __package__:
    from .worker_records import exported_at, exported_text
else:
    from worker_records import exported_at, exported_text


ODDSBOT_TAG = "OddsBot"
SHARE_SCALE = 1_000_000
ATOMS_SCALE = 1_000_000
BUY_KINDS = frozenset({"LIVE_BUY", "LIVE_FILL", "LIVE_RECONCILE"})
AUTH_RE = re.compile(r"LIVE auth OK wallet (0x[0-9a-f]{4}\.\.\.[0-9a-f]{4})", re.IGNORECASE)


@dataclass(frozen=True)
class OddsBotData:
    tag: str
    label: str
    family: str
    since: float
    live: bool
    commit: str
    sizes: collections.Counter
    purchases: dict
    equity_points: list


def _parse_iso(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Missing timestamp")
    moment = datetime.fromisoformat(value)
    if moment.utcoffset() is None:
        raise ValueError("Missing time zone on OddsBot timestamp")
    return moment.timestamp()


def _positive_decimal(value):
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("Invalid decimal value") from exc
    if not dec.is_finite() or dec <= 0:
        raise ValueError("Non-positive decimal value")
    return dec


def _verify_wallet(directory, wallet, started):
    log_path = directory / "logs" / "oddsbot.log"
    if not log_path.is_file():
        raise ValueError("OddsBot wallet differs from dashboard wallet")
    expected = f"{wallet[:6].lower()}...{wallet[-4:].lower()}"
    matched = False
    opening = None
    with log_path.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            found = AUTH_RE.search(line)
            if not found:
                continue
            if found.group(1).lower() != expected:
                raise ValueError("OddsBot wallet differs from dashboard wallet")
            if matched:
                continue
            matched = True
            # The live state adjusts start_balance on every transfer. Only a
            # contemporaneous, wallet-matched startup record is historical.
            balances = re.search(r"pUSD balance ([\d.]+)\s+start_balance ([\d.]+)", line)
            if not balances:
                continue
            try:
                at = datetime.fromisoformat(line[:19]).replace(tzinfo=started.tzinfo)
                cash, initial = map(_positive_decimal, balances.groups())
            except ValueError:
                continue
            if 0 <= (at - started).total_seconds() <= 60 and cash == initial:
                opening = (at.timestamp(), round(cash * ATOMS_SCALE))
    if not matched:
        raise ValueError("OddsBot wallet differs from dashboard wallet")
    return opening


def source_commit(directory):
    """Use the worker's own last source change in the shared checkout."""
    recorded = exported_text(directory, "COMMIT")
    if recorded is not None:
        return recorded if re.fullmatch(r"[0-9a-f]{40}", recorded) else ""
    try:
        proc = subprocess.run(
            ["git", "-C", str(directory), "log", "-1", "--format=%H", "--", "."],
            check=False,
            capture_output=True,
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError:
        return ""
    if proc.returncode != 0:
        return ""
    sha = proc.stdout.decode(errors="ignore").strip()
    return sha if re.fullmatch(r"[0-9a-f]{40}", sha) else ""


def oddsbot_entries(directory, wallet, rows, *, now=None):
    """Read confirmed OddsBot fills and flat equity checkpoints for the matched wallet."""
    directory = Path(directory)
    clock = time.time() if now is None else now
    state_path = directory / "state" / "live_state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    since = _parse_iso(state.get("started_at"))
    opening = _verify_wallet(directory, wallet, datetime.fromisoformat(state["started_at"]))
    equity_points = [opening] if opening else []

    family = "Crypto odds"
    live = False
    status_path = directory / "logs" / "status.json"
    seen = exported_at(directory, clock)
    if status_path.is_file():
        status = json.loads(status_path.read_text(encoding="utf-8"))
        if status.get("fair_model") == "seasonal_iv":
            family = "Crypto odds v2"
        updated_at = status.get("updated_il")
        if updated_at and seen is not None:
            updated_ts = _parse_iso(updated_at)
            live = (
                status.get("mode") == "live"
                and status.get("paper_only") is False
                and status.get("disarmed") is False
                and (seen - updated_ts) <= 30 * 60
            )

    summary_path = directory / "logs" / "daily_summary.csv"
    if summary_path.is_file():
        with summary_path.open(encoding="utf-8", newline="") as stream:
            for row in csv.DictReader(stream):
                if (row.get("open_positions") or "").strip() != "0":
                    continue
                raw_eq = (row.get("equity") or "").strip()
                raw_ts = (row.get("updated_il") or "").strip()
                if not raw_eq or not raw_ts:
                    continue
                try:
                    eq = _positive_decimal(raw_eq)
                    eq_ts = _parse_iso(raw_ts)
                except ValueError:
                    continue
                equity_points.append((eq_ts, round(eq * ATOMS_SCALE)))

    csv_buys = collections.defaultdict(Decimal)
    trades_path = directory / "logs" / "trades.csv"
    if trades_path.is_file():
        with trades_path.open(encoding="utf-8", newline="") as stream:
            for row in csv.DictReader(stream):
                if (row.get("kind") or "").strip() not in BUY_KINDS:
                    continue
                cid = (row.get("cid") or "").strip()
                side = (row.get("side") or "").strip().upper()
                if not cid.startswith("0x") or side not in {"YES", "NO"}:
                    raise ValueError("Invalid OddsBot trade identity")
                buy_ts = _parse_iso(row.get("ts_il"))
                shares = _positive_decimal(row.get("shares"))
                csv_buys[(cid, side)] += shares
                since = min(since, buy_ts)

    dedup = {}
    for row in rows:
        dedup[(row["condition_id"], row["token_id"])] = row
    by_cid = collections.defaultdict(list)
    for row in dedup.values():
        by_cid[row["condition_id"]].append(row)

    sizes = collections.Counter()
    purchases = {ODDSBOT_TAG: collections.Counter()}
    for (cid, side), csv_shares in csv_buys.items():
        matches = [
            row
            for row in by_cid.get(cid, [])
            if str(row.get("outcome", "")).upper() == side
        ]
        if len(matches) != 1:
            continue
        match = matches[0]
        total_size = _positive_decimal(match["total_size"])
        if (
            abs(total_size - csv_shares) <= Decimal("0.0002")
            and int(match["first_entry_at"]) >= int(since) - 60
        ):
            since = min(since, float(int(match["first_entry_at"])))
            key = (cid, match["token_id"])
            qty = round(total_size * SHARE_SCALE)
            sizes[key] += qty
            purchases[ODDSBOT_TAG][key] += qty

    return OddsBotData(
        tag=ODDSBOT_TAG,
        label=ODDSBOT_TAG,
        family=family,
        since=since,
        live=live,
        commit=source_commit(directory),
        sizes=sizes,
        purchases=purchases,
        equity_points=equity_points,
    )
