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


NEW = "BTC90_2of3"
CONFIG = dict(entry_strategy=NEW, sizing_strategy="FULL_WALLET_TARGET")


def test_new_worker_does_not_relabel_prior_buys(tmp_path):
    row = fixture(tmp_path, status=dict(CONFIG, launched=1550000))
    data = at120_entries(tmp_path, WALLET, [row], now=NOW)
    assert data.live and data.tag == NEW and data.two_since == 1550
    assert data.purchases[BTC_TAG] == data.sizes
    assert not data.purchases[NEW]


def stamped_fill(directory, **edits):
    row = fixture(directory)
    with closing(sqlite3.connect(directory / "state/live.sqlite3")) as db, db:
        trade = json.loads(db.execute("SELECT body FROM positions").fetchone()[0])
        trade.update(CONFIG, equity=250000000)
        intent = dict(trade, phase="sending")
        intent.update(edits)
        db.execute("UPDATE changes SET body=?", (json.dumps(intent),))
        db.execute("INSERT INTO changes(start,body) VALUES(1200,?)", (json.dumps(trade),))
        db.execute("UPDATE positions SET body=?", (json.dumps(trade),))
    return row


def test_two_of_three_fill_stays_distinct_after_worker_rollback(tmp_path):
    row = stamped_fill(tmp_path)
    data = at120_entries(tmp_path, WALLET, [row], now=NOW)
    assert data.live and data.tag == BTC_TAG and data.two_since == 1200
    assert data.equity_points == [(1382, 250000000)]
    assert data.purchases[NEW] == data.sizes
    assert not data.purchases[BTC_TAG]
    output = build([row], "BTC", data.since, data.sizes, data.purchases[BTC_TAG], NOW,
                   tag=BTC_TAG, prior_periods={NEW: (data.two_since, data.purchases[NEW])})
    assert [(d["releaseTag"], d["pnl"]) for d in output["deals"]] == [(NEW, 1923)]


@pytest.mark.parametrize("edits", [dict(sizing_strategy="unknown"), dict(side=1),
                                    dict(entry_strategy="unknown")])
def test_inconsistent_stamps_never_receive_a_strategy_tag(tmp_path, edits):
    row = stamped_fill(tmp_path, **edits)
    data = at120_entries(tmp_path, WALLET, [row], now=NOW)
    assert data.sizes
    assert not data.purchases[NEW] and not data.purchases[BTC_TAG]


def test_unverified_strategy_cannot_claim_a_live_badge(tmp_path):
    row = fixture(tmp_path, status=dict(entry_strategy=NEW))
    assert not at120_entries(tmp_path, WALLET, [row], now=NOW).live


def dashboard_snapshot(tmp_path, monkeypatch, *, empty=False, **worker):
    from collections import Counter
    from types import SimpleNamespace
    from tools import snapshot as snap
    from tools.public_data import public_snapshot

    row = fixture(tmp_path) if empty else stamped_fill(tmp_path)
    state = tmp_path / "state"
    status = json.loads((state / "live.json").read_bytes())
    status.update(CONFIG)
    status.update(worker)
    (state / "live.json").write_text(json.dumps(status))
    with closing(sqlite3.connect(state / "live.sqlite3")) as db, db:
        trade = json.loads(db.execute("SELECT body FROM positions").fetchone()[0])
        for key in CONFIG:
            trade.pop(key, None)
        prior = json.dumps(dict(trade, start=600, cid="prior", tokens=["33", "44"]))
        db.execute("INSERT INTO positions VALUES(600,'prior',?)", (prior,))
        db.execute("INSERT INTO changes(start,body) VALUES(600,?)", (prior,))
    old = dict(row, condition_id="prior", token_id="33", first_entry_at=780,
               last_event_at=890, title="Earlier market")

    (tmp_path / ".local").mkdir()
    (tmp_path / ".local/at120-source.txt").write_text(str(tmp_path))
    if empty:
        (tmp_path / ".local/oddsbot-source.txt").write_text(str(tmp_path))
        eth = SimpleNamespace(live=True, since=550, family="ETH", commit="c" * 40,
                              equity_points=[], sizes=Counter(), purchases={"OddsBot": Counter()})
        monkeypatch.setattr(snap, "oddsbot_entries", lambda *a, **kw: eth)
    monkeypatch.setattr(snap, "__file__", str(tmp_path / "tools/snapshot.py"))
    monkeypatch.setattr(snap.time, "time", lambda: NOW)
    monkeypatch.setattr(snap, "release_tags", lambda *a: [("Successful8", "a" * 40)])
    monkeypatch.setattr(snap, "period_entries", lambda *a: (WALLET, Counter(), {}, {}))
    monkeypatch.setattr(snap, "fetch_positions", lambda w, s: [row, old] if s == "CLOSED" else [])
    monkeypatch.setattr(snap, "source_commit", lambda *a: "b" * 40)
    monkeypatch.setattr(snap, "release_name", lambda *a: "BTC90-v1.0.0")
    monkeypatch.setattr("tools.settlement.lookup", lambda *a, **kw: {})
    monkeypatch.setattr("tools.deal_history.activity_by_market", lambda *a: {})
    monkeypatch.setattr("tools.bankroll_flows.funding_for_period", lambda *a: [])
    monkeypatch.setattr("tools.opening_equity.attach_opening_equity", lambda *a, **kw: None)

    def populate(jobs, *args, **kwargs):
        for _, deal, _ in jobs:
            deal["history"] = {"openingEquity": {"at": 500, "value": 1000000}}

    monkeypatch.setattr("tools.deal_history.populate", populate)
    return public_snapshot(snap.snapshot(None, "fixture", "gh"))


def test_public_snapshot_keeps_btc_periods_disjoint(tmp_path, monkeypatch):
    result = dashboard_snapshot(tmp_path, monkeypatch)
    assert result["tag"] == NEW
    assert [d["releaseTag"] for d in result["deals"]] == [NEW, BTC_TAG]
    current, legacy = result["releaseScopes"]
    assert current["tag"] == NEW and current["since"] == 1200 and current["live"]
    assert result["methodSince"] == 1200
    assert current["family"] == "5-minute BTC · Compounding"
    assert legacy["tag"] == BTC_TAG and not legacy["live"]
    for private in (WALLET, "FULL_WALLET_TARGET", "private-order", "entry_strategy", "shares"):
        assert private not in json.dumps(result)


@pytest.mark.parametrize("error", [None, "private-review"])
def test_new_untraded_worker_under_review_has_scope_without_live_badge(tmp_path, monkeypatch, error):
    doc = dashboard_snapshot(tmp_path, monkeypatch, empty=True, launched=1567000,
                             review_required=True, error=error)
    scopes = {item["tag"]: item for item in doc["releaseScopes"]}
    assert doc["tag"] == "OddsBot" and scopes["OddsBot"]["live"]
    assert not scopes[NEW]["live"] and scopes[NEW]["openMarkets"] == 0
    assert scopes[NEW]["since"] is None
    assert [d["releaseTag"] for d in doc["deals"]] == [BTC_TAG, BTC_TAG]
    assert "private-review" not in json.dumps(doc)


@pytest.mark.parametrize("worker", [dict(now=(NOW - 181) * 1000), dict(live=False),
                                    dict(sizing_strategy="unknown"), dict(phase="stopped")])
def test_inactive_untraded_worker_has_no_new_scope(tmp_path, monkeypatch, worker):
    doc = dashboard_snapshot(tmp_path, monkeypatch, empty=True, **worker)
    assert NEW not in {item["tag"] for item in doc["releaseScopes"]}
