import json
import sqlite3
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

from tools.snapshot import TENNIS_TAG, build, entry_timeline, release_tags
from tools.tennis_entries import tennis_entries


def test_runner_can_switch_between_numbered_and_tennis_branches():
    tags = [("Successful8", "base"), (TENNIS_TAG, "tennis"), ("Successful9", "next")]
    history = [
        {"manifest": {"created_at": at, "source_commit": sha, "artifact_id": "test"}}
        for at, sha in enumerate(
            ["base", "tennis", "child", "main", "next", "child", "nextchild"], 1
        )
    ]
    ancestors = {
        ("base", "main"),
        ("tennis", "child"),
        ("tennis", "next"),
        ("tennis", "nextchild"),
        ("next", "nextchild"),
    }
    _, _, labels = entry_timeline(
        history, tags, lambda sha, head: (sha, head) in ancestors
    )
    assert labels == [
        "Successful8",
        TENNIS_TAG,
        TENNIS_TAG,
        "Successful8",
        "Successful9",
        TENNIS_TAG,
        "Successful9",
    ]


def test_named_tag_from_private_checkout_or_github(monkeypatch, tmp_path):
    base, tennis, nine = "8" * 40, "a" * 40, "9" * 40
    remote = {"Successful8": base, "Successful9": nine, "maintenance": "f" * 40}

    def command(args, **_):
        if args[0] == "gh":
            page = [{"name": k, "commit": {"sha": v}} for k, v in remote.items()]
            return SimpleNamespace(stdout=json.dumps([page]).encode())
        assert args[-1] == "refs/tags/shimonTennis^{commit}"
        return SimpleNamespace(returncode=0, stdout=tennis.encode())

    monkeypatch.setattr("tools.snapshot.subprocess.run", command)
    expected = [("Successful8", base), (TENNIS_TAG, tennis), ("Successful9", nine)]
    assert release_tags("owner/repo", "gh", tmp_path) == expected
    remote["shimonTennis"] = tennis
    assert release_tags("owner/repo", "gh") == expected
    remote["shimonTennis"] = "b" * 40
    with pytest.raises(ValueError, match="disagree"):
        release_tags("owner/repo", "gh", tmp_path)


def test_carry_forward_by_worker_decision_then_public_market_lifecycle(tmp_path):
    base, tennis, child, other, future = (key * 40 for key in "8abcf")
    tags = [("Successful8", base), (TENNIS_TAG, tennis), ("Successful9", future)]
    path = tmp_path / "wallet.sqlite3"
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE live_owner(wallet);
            INSERT INTO live_owner VALUES ('wallet');
            CREATE TABLE live_events(event, condition);
            CREATE TABLE decisions(event, strategy, decided);
            CREATE TABLE dispatch_bids(event, order_id, committed);
            CREATE TABLE shimon_confirmed_fills(order_id, token, shares_micro);
        """)
        for event, at in [
            ("pre", 18),
            ("carry", 23),
            ("tagged", 26),
            ("child", 38),
            ("other", 48),
            ("new", 56),
            ("unfilled", 28),
        ]:
            db.execute("INSERT INTO live_events VALUES (?,?)", (event, event))
            db.execute(
                "INSERT INTO decisions VALUES (?,'challenger_best_bid',?)", (event, at)
            )
            db.execute(
                "INSERT INTO dispatch_bids VALUES (?,?,?)", (event, event, at + 5)
            )
            if event != "unfilled":
                db.execute(
                    "INSERT INTO shimon_confirmed_fills VALUES (?,?,?)",
                    (event, event, 5_000_000),
                )
    lines = []
    for pid, (started, acquired, sha) in enumerate(
        [
            (10, 11, base),
            (19, None, tennis),
            (24, 25, tennis),
            (30, 31, child),
            (40, 41, other),
            (50, 51, future),
        ]
    ):
        stamp = datetime.fromtimestamp(started, UTC).isoformat()
        lines.append(f"{stamp} starting {sha} {pid}")
        if acquired:
            lines.append(f"{acquired:.3f} wallet exclusive Challenger worker pid={pid}")
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs/live-1970-01-01.log").write_text("\n".join(lines))
    ancestry = {(base, child), (tennis, child), (base, other)}
    includes = lambda x, y: (x, y) in ancestry
    sizes, periods, buys = tennis_entries(tmp_path, "WALLET", tags, includes)
    assert [periods[k][0] for k, _ in tags] == [11, 25, 51]
    assert set(buys[TENNIS_TAG]) == {("tagged", "tagged"), ("child", "child")}
    assert set(buys["Successful8"]) == {
        ("pre", "pre"),
        ("carry", "carry"),
        ("other", "other"),
    }
    assert set(buys["Successful9"]) == {("new", "new")}
    assert ("unfilled", "unfilled") not in sizes
    with pytest.raises(ValueError, match="wallet differs"):
        tennis_entries(tmp_path, "other-wallet", tags, includes)

    row = {
        "condition_id": "child",
        "token_id": "child",
        "title": "Tennis market",
        "outcome_index": 0,
        "status": "OPEN",
        "total_size": 5,
        "current_size": Decimal(5),
        "first_entry_at": 38,
        "last_event_at": 41,
        "realized_pnl": 0,
        "avg_price": Decimal(".30"),
        "current_price": Decimal(".31"),
    }
    counts = Counter()
    result = build(
        [row],
        "Tennis",
        25,
        sizes,
        buys[TENNIS_TAG],
        100,
        tag=TENNIS_TAG,
        open_by_tag=counts,
    )
    assert counts == {TENNIS_TAG: 1} and not result["deals"]
    row.update(status="CLOSED", current_size=0, realized_pnl=Decimal("1.25"))
    closed = build([row], "Tennis", 25, sizes, buys[TENNIS_TAG], 100, tag=TENNIS_TAG)[
        "deals"
    ]
    assert [(r["releaseTag"], r["pnl"]) for r in closed] == [(TENNIS_TAG, 12500)]


def test_null_committed_timestamp_raises_value_error(tmp_path):
    path = tmp_path / "wallet.sqlite3"
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE live_owner(wallet);
            INSERT INTO live_owner VALUES ('wallet');
            CREATE TABLE live_events(event, condition);
            CREATE TABLE decisions(event, strategy, decided);
            CREATE TABLE dispatch_bids(event, order_id, committed);
            CREATE TABLE shimon_confirmed_fills(order_id, token, shares_micro);
        """)
        db.execute("INSERT INTO live_events VALUES ('e1', 'c1')")
        db.execute("INSERT INTO decisions VALUES ('e1', 'challenger_best_bid', 10)")
        db.execute("INSERT INTO dispatch_bids VALUES ('e1', 'o1', NULL)")
        db.execute("INSERT INTO shimon_confirmed_fills VALUES ('o1', 't1', 1000000)")
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs/live-1970-01-01.log").write_text(
        "1970-01-01T00:00:05+00:00 starting " + "a" * 40 + " 1\n"
        "6.000 wallet exclusive Challenger worker pid=1\n"
    )
    with pytest.raises(ValueError, match="decision time"):
        tennis_entries(tmp_path, "wallet", [("ShimonTennis", "a" * 40)], lambda *_: False)
