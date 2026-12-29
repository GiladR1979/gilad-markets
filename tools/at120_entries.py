"""Read the BTC five-minute worker's confirmed entries without loading a broker."""

import collections
import hashlib
import json
import re
import sqlite3
import subprocess
from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal, ROUND_DOWN
from pathlib import Path

if __package__:
    from .worker_records import exported_at, exported_text
else:
    from worker_records import exported_at, exported_text


BTC_TAG = "BTC90"
TWO_TAG = "BTC90_2of3"
STRATEGY = "BTC-90-120-hold"


@dataclass(frozen=True)
class BtcEntries:
    since: int
    live: bool
    sizes: collections.Counter
    equity_points: list
    tag: str
    two_since: int | None
    purchases: dict
    two_detected: bool
    first_two_market: int | None


def release_name(directory):
    """Only export the most recent reachable numbered BTC release label."""
    recorded = exported_text(directory, "RELEASE")
    if recorded is not None:
        return recorded if re.fullmatch(r"BTC90-v\d+\.\d+\.\d+", recorded) else ""
    try:
        proc = subprocess.run(
            ["git", "-C", str(directory), "describe", "--tags", "--abbrev=0",
             "--match", "BTC90-v*", "HEAD"],
            capture_output=True, timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    label = proc.stdout.decode(errors="ignore").strip()
    return label if proc.returncode == 0 and re.fullmatch(r"BTC90-v\d+\.\d+\.\d+", label) else ""


def _tag(record):
    """Export only known configurations, never copy arbitrary worker fields."""
    if (record.get("entry_strategy") == TWO_TAG
            and record.get("sizing_strategy") == "FULL_WALLET_TARGET"):
        return TWO_TAG
    if "entry_strategy" not in record and "sizing_strategy" not in record:
        return BTC_TAG
    return None


def _status(directory, now):
    now = exported_at(directory, now)
    if now is None:
        return None, False, None
    try:
        status = json.loads((directory / "state/live.json").read_bytes())
        if not isinstance(status, dict):
            return None, False, None
        tag = _tag(status)
        identified = (
            status["strategy"] == STRATEGY
            and status["live"] is True
            and tag is not None
            and 0 < status["launched"] <= status["now"] <= (now + 5) * 1000
            and now - status["now"] / 1000 <= 180
            and status["phase"] in {"waiting", "observing", "subscribing", "window_complete"}
            and not any((directory / flag).exists() for flag in ("STOP", "PAUSE"))
        )
        if not identified:
            return None, False, None
        live = (
            status["blocked"] is False
            and status["halted"] is False
            and status.get("review_required", False) is False
            and not status["error"]
        )
        return tag, live, int(status["launched"] // 1000)
    except (OSError, ValueError, KeyError, TypeError):
        return None, False, None


def at120_entries(directory, wallet, rows, *, now):
    """Match one journaled buy to one wallet token within its original five-minute slot."""
    directory = Path(directory)
    state = directory / "state"
    binding = json.loads((state / "account.json").read_bytes())
    if (
        binding["account"] != hashlib.sha256(wallet.lower().encode()).hexdigest()
        or binding["strategy"] != STRATEGY
        or binding["version"] != 1
    ):
        raise ValueError("BTC worker identity mismatch")
    uri = (state / "live.sqlite3").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=3)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        if json.loads(db.execute("SELECT config FROM settings WHERE id=1").fetchone()[0]) != binding:
            raise ValueError("BTC ledger binding mismatch")
        entries = db.execute("SELECT start, cid, body FROM positions ORDER BY start").fetchall()
        latest = dict(db.execute("SELECT start, body FROM changes ORDER BY id"))
        intents = dict(db.execute(
            "SELECT start, body FROM changes WHERE json_extract(body,'$.phase')='sending' ORDER BY id"
        ))
    if not entries or len(entries) != len(latest):
        raise ValueError("BTC journal incomplete")

    public = {(r["condition_id"], str(r["token_id"])): r for r in rows}
    sizes = collections.Counter()
    equity_points = []
    purchases = {BTC_TAG: collections.Counter(), TWO_TAG: collections.Counter()}
    active, live, launched = _status(directory, now)
    two_since = launched if active == TWO_TAG else None
    first_two_market = None
    last_tag = BTC_TAG
    for start, cid, body in entries:
        item = json.loads(body)
        if latest.get(start) != body or item["start"] != start or item["cid"] != cid:
            raise ValueError("BTC journal mismatch")
        # A position belongs to the strategy that sent its buy, including
        # across restarts or a rollback. Never infer historical tags from HEAD.
        intent = json.loads(intents[start]) if start in intents else {}
        same_order = bool(intent) and all(
            intent.get(k) == item.get(k) for k in ("start", "cid", "side", "tokens")
        )
        tag = _tag(item)
        if tag != _tag(intent) or (tag == TWO_TAG and not same_order):
            tag = None
        if tag == TWO_TAG:
            two_since = min(two_since or start, start)
        if same_order and tag:
            last_tag = tag
        phase = item["phase"]
        if phase not in {"holding", "redeeming", "redeemed", "loss"} and not (
            phase == "review" and item.get("reason") == "unverified_redemption"
        ):
            continue
        side = item["side"]
        if (
            type(side) is not int or side not in (0, 1)
            or len(item["tokens"]) != 2 or len(set(item["tokens"])) != 2
            or not item.get("order_id") or not item.get("trade_ids")
            or not all(item["trade_ids"]) or item["gross"] <= 0
        ):
            raise ValueError("BTC fill identity missing")
        quantity = Decimal(str(item["shares"]))
        atoms = quantity * 1_000_000
        if not quantity.is_finite() or quantity <= 0 or atoms != int(atoms):
            raise ValueError("BTC fill size invalid")
        key = (cid, str(item["tokens"][side]))
        leg = public.get(key)
        if (
            leg is not None and leg["proxy_wallet"].lower() == wallet.lower()
            and leg["outcome_index"] == side and leg["outcome"] == ("Up", "Down")[side]
            and start <= int(leg["first_entry_at"]) < start + 300
            and Decimal(str(leg["total_size"])) in (
                quantity, quantity.quantize(Decimal("0.0001"), rounding=ROUND_DOWN)
            )
        ):
            sizes[key] = int(atoms)
            if tag:
                purchases[tag][key] = int(atoms)
            if tag == TWO_TAG and first_two_market is None:
                first_two_market = start
            # The intent captures shared wallet equity before submission.
            # Bind it to the matching entry boundary, never the later payout.
            if same_order:
                equity = intent.get("equity")
                if type(equity) is int and equity > 0 and equity == item.get("equity"):
                    equity_points.append((int(leg["first_entry_at"]), equity))
    return BtcEntries(entries[0][0], live, sizes, equity_points, active or last_tag,
                      two_since, purchases, active == TWO_TAG, first_two_market)
