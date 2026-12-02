"""Read confirmed Challenger purchases and the commit that owned each decision."""

import bisect
import re
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import datetime


def launches(directory):
    starts = {}
    pending = {}
    for path in sorted((directory / "logs").glob("live-????-??-??.log")):
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                match = re.fullmatch(r"(\S+) starting ([0-9a-f]{40}) (\d+)\s*", line)
                if match:
                    moment = datetime.fromisoformat(match[1])
                    if moment.utcoffset() is None:
                        raise ValueError("Missing time zone on Challenger launch")
                    pending[match[3]] = (moment.timestamp(), match[2])
                    continue
                # A failed or competing launcher never takes ownership of entries.
                owner = re.fullmatch(
                    r"(\d+(?:\.\d+)?) wallet exclusive Challenger worker pid=(\d+)\s*",
                    line,
                )
                if owner:
                    at = float(owner[1])
                    launch = pending.pop(owner[2], None)
                    if (
                        not launch
                        or at < launch[0]
                        or starts.get(at, launch[1]) != launch[1]
                    ):
                        raise ValueError("Unmatched Challenger worker activation")
                    starts[at] = launch[1]
    if not starts:
        raise ValueError("Challenger launch history unavailable")
    return sorted(starts.items())


def tennis_entries(directory, wallet, tags, includes):
    path = directory / "wallet.sqlite3"
    with closing(
        sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    ) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        if db.execute("SELECT lower(wallet) FROM live_owner").fetchall() != [
            (wallet.lower(),)
        ]:
            raise ValueError("Challenger wallet differs from dashboard wallet")
        rows = db.execute("""
            SELECT e.condition, f.token, f.shares_micro, d.decided, b.committed
            FROM shimon_confirmed_fills f
            JOIN dispatch_bids b USING(order_id)
            JOIN decisions d USING(event)
            JOIN live_events e USING(event)
            WHERE d.strategy='challenger_best_bid'
        """).fetchall()
    starts = launches(directory)
    clocks = [at for at, _ in starts]
    labels, periods, purchases = {}, {}, {}
    for at, commit in starts:
        if commit not in labels:
            labels[commit] = next(
                (
                    tag
                    for tag, sha in reversed(tags)
                    if sha == commit or includes(sha, commit)
                ),
                None,
            )
        tag = labels[commit]
        if tag is not None and tag not in periods:
            periods[tag] = (at, "Challenger tennis")
            purchases[tag] = Counter()
    sizes = Counter()
    for condition, token, quantity, decided, committed in rows:
        if type(quantity) is not int or quantity <= 0 or not condition or not token:
            raise ValueError("Invalid Challenger fill")
        if (
            type(decided) not in (int, float)
            or type(committed) not in (int, float)
            or not 0 < decided <= committed
        ):
            raise ValueError("Invalid Challenger decision time")
        key = condition, token
        sizes[key] += quantity
        idx = bisect.bisect_right(clocks, decided) - 1
        if idx >= 0:
            tag = labels[starts[idx][1]]
            if tag is not None:
                purchases[tag][key] += quantity
    return sizes, periods, purchases
