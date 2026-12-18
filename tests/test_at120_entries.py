import hashlib
import json
import sqlite3
from contextlib import closing

import pytest

from test_snapshot import leg
from tools.at120_entries import BTC_TAG, STRATEGY, at120_entries, release_name
from tools.snapshot import build


WALLET = "0x" + "ab" * 20
NOW = 1600


def fixture(directory, *, phase="redeemed", status=None, damage=False):
    state = directory / "state"
    state.mkdir()
    binding = dict(account=hashlib.sha256(WALLET.encode()).hexdigest(), strategy=STRATEGY, version=1)
    (state / "account.json").write_text(json.dumps(binding))
    report = dict(strategy=STRATEGY, live=True, phase="waiting", now=NOW*1000,
                  launched=900000, blocked=False, halted=False, error=None)
    report.update(status or {})
    (state / "live.json").write_text(json.dumps(report))
    trade = dict(start=1200, cid="m", phase=phase, side=0, tokens=["11", "22"],
                 order_id="private-order", trade_ids=["private-fill"], shares="5.052075",
                 gross=4849992)
    with closing(sqlite3.connect(state / "live.sqlite3")) as db, db:
        db.executescript("""
            CREATE TABLE settings(id INTEGER, config TEXT);
            CREATE TABLE positions(start INTEGER, cid TEXT, body TEXT);
            CREATE TABLE changes(id INTEGER PRIMARY KEY, start INTEGER, body TEXT);
        """)
        db.execute("INSERT INTO settings VALUES(1,?)", (json.dumps(binding),))
        db.execute("INSERT INTO positions VALUES(1200,'m',?)", (json.dumps(trade),))
        db.execute("INSERT INTO changes(start,body) VALUES(1200,?)", (json.dumps(trade),))
        if damage:
            db.execute("INSERT INTO changes(start,body) VALUES(1200,'{}')")
    return dict(leg("m", "11", "0.1923", bought="5.052", entered=1382, closed=1540),
                proxy_wallet=WALLET, outcome="Up")


def test_only_preorder_equity_on_a_wallet_matched_fill_is_eligible(tmp_path):
    row = fixture(tmp_path)
    with closing(sqlite3.connect(tmp_path / "state/live.sqlite3")) as db, db:
        trade = json.loads(db.execute("SELECT body FROM positions").fetchone()[0])
        trade["equity"] = 250000000
        db.execute("UPDATE changes SET body=?", (json.dumps(dict(trade, phase="sending")),))
        db.execute("INSERT INTO changes(start,body) VALUES(1200,?)", (json.dumps(trade),))
        db.execute("UPDATE positions SET body=?", (json.dumps(trade),))
    assert at120_entries(tmp_path, WALLET, [row], now=NOW).equity_points == [(1382, 250000000)]
    assert not at120_entries(tmp_path, WALLET, [], now=NOW).equity_points


def test_truncated_summary_matches_exact_shares_and_never_duplicates_result(tmp_path):
    row = fixture(tmp_path)
    data = at120_entries(tmp_path, WALLET, [row], now=NOW)
    assert data.live and data.sizes == {("m", "11"): 5052075}
    kwargs = dict(method="BTC", start=data.since, now=NOW)
    before = build([row], sizes={}, latest={}, **kwargs)
    after = build([row], sizes=data.sizes, latest=data.sizes, tag=BTC_TAG, **kwargs)
    assert len(after["deals"]) == len(before["deals"]) == 1
    assert after["deals"][0]["pnl"] == before["deals"][0]["pnl"] == 1923
    assert after["deals"][0]["releaseTag"] == BTC_TAG
    assert after["deals"][0]["verified"]
    for secret in [WALLET, "private-order", "private-fill", "token_id", "condition_id"]:
        assert secret not in json.dumps(after)


@pytest.mark.parametrize("phase", ["sending", "submitted", "review", "skipped", "no_fill"])
def test_unconfirmed_order_never_creates_a_bot_deal(tmp_path, phase):
    row = fixture(tmp_path, phase=phase)
    assert not at120_entries(tmp_path, WALLET, [row], now=NOW).sizes


@pytest.mark.parametrize("change", [
    dict(token_id="22"), dict(condition_id="wrong"), dict(outcome="Down"),
    dict(outcome_index=1), dict(total_size="5.0521"), dict(first_entry_at=1199),
    dict(first_entry_at=1500), dict(proxy_wallet="other"),
])
def test_wrong_leg_or_lifetime_quantity_stays_unassigned(tmp_path, change):
    row = fixture(tmp_path)
    assert not at120_entries(tmp_path, WALLET, [dict(row, **change)], now=NOW).sizes


def test_wallet_binding_and_last_journal_record_required(tmp_path):
    row = fixture(tmp_path, damage=True)
    with pytest.raises(ValueError, match="identity"):
        at120_entries(tmp_path, "unrelated", [row], now=NOW)
    with pytest.raises(ValueError, match="journal"):
        at120_entries(tmp_path, WALLET, [row], now=NOW)


@pytest.mark.parametrize("status", [
    dict(blocked=True), dict(halted=True), dict(live=False), dict(phase="paused"),
    dict(now=(NOW-181)*1000), dict(now=(NOW+6)*1000), dict(error="failed"),
])
def test_inactive_worker_retains_history_without_live_badge(tmp_path, status):
    row = fixture(tmp_path, status=status)
    data = at120_entries(tmp_path, WALLET, [row], now=NOW)
    assert not data.live and data.sizes


def test_open_market_is_assigned_but_unsettled_value_is_not_counted(tmp_path):
    row = fixture(tmp_path, phase="holding")
    row.update(status="OPEN", current_size="5.052", realized_pnl="0")
    data = at120_entries(tmp_path, WALLET, [row], now=NOW)
    counts = {BTC_TAG: 0}
    output = build([row], "BTC", data.since, data.sizes, data.sizes, NOW,
                   tag=BTC_TAG, open_by_tag=counts)
    assert counts[BTC_TAG] == 1 and not output["deals"]
    (tmp_path / "STOP").touch()
    assert not at120_entries(tmp_path, WALLET, [row], now=NOW).live


def test_release_name_allows_only_numbered_btc_tags(tmp_path, monkeypatch):
    from types import SimpleNamespace
    reply = SimpleNamespace(returncode=0, stdout=b"BTC90-v1.0.0\n")
    monkeypatch.setattr("tools.at120_entries.subprocess.run", lambda *a, **kw: reply)
    assert release_name(tmp_path) == "BTC90-v1.0.0"
    reply.stdout = b"BTC90-v1.0.0-private"
    assert release_name(tmp_path) == ""
