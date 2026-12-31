from collections import Counter
from decimal import Decimal

import pytest

from tools.settlement import Settlement
from tools.snapshot import build, matched, release_tag


def leg(condition, token, pnl, quantity=0, bought=5, entered=120, closed=150):
    return dict(
        condition_id=condition,
        token_id=token,
        outcome_index=0,
        first_entry_at=entered,
        last_event_at=closed,
        total_size=bought,
        current_size=quantity,
        title="A market",
        status="CLOSED",
        realized_pnl=pnl,
    )


def test_all_legs_flat_or_dust_and_only_realized_amounts_count():
    rows = [
        leg("a", "1", "2.5001"),
        leg("a", "2", "-1.5", quantity="0.0099"),
        leg("b", "3", 4),
        leg("b", "4", 7, quantity="0.0100"),
    ]
    sizes = Counter({("a", "1"): 5_000_000, ("a", "2"): 5_000_050})
    data = build(rows, "Ranked buy", 110, sizes, sizes, 200)
    assert data["deals"] == [
        dict(
            market="A market",
            closed=150,
            pnl=10001,
            legs=2,
            method=True,
            verified=True,
            dust=True,
        )
    ]


def test_latest_excludes_carry_in_and_mixed_or_unmatched_purchases():
    rows = [leg("a", "1", -1, entered=90), leg("b", "2", 0), leg("c", "3", 3)]
    sizes = {("a", "1"): 5_000_000, ("b", "2"): 5_000_000}
    latest = {("a", "1"): 5_000_000, ("b", "2"): 2_000_000}
    deals = build(rows, "Ranked buy", 110, sizes, latest, 200)["deals"]
    assert not any(r["method"] for r in deals)
    assert sum(r["verified"] for r in deals) == 2
    assert sum(r["pnl"] for r in deals) == 20_000


def test_share_precision_and_overlapping_views():
    row = leg("a", "1", Decimal("0.0001"), bought="12.7547")
    assert matched(row, {("a", "1"): 12_754_799})
    assert not matched(row, {("a", "1"): 12_754_800})
    assert len(build([row, row], "Ranked buy", 110, {}, {}, 200)["deals"]) == 1
    with pytest.raises(ValueError, match="lifecycle"):
        build([row, {**row, "current_size": 2}], "Ranked buy", 110, {}, {}, 200)


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("active_status", ["OPEN", "REDEEMABLE"])
def test_partially_closed_token_appears_in_both_views(reverse, active_status):
    closed = dict(
        leg("a", "1", "3.4784", quantity="0.4538", bought="25.3"),
        avg_price="0.36",
        total_cost_usdc="0.1633",
        unrealized_pnl="0",
    )
    active = dict(
        closed, status=active_status, current_price="0.0255", unrealized_pnl="-0.1518"
    )
    peer = leg("a", "2", "-2.733")
    independent = dict(leg("b", "3", "0.4236"), title="Independent close")
    rows = [active, closed] if reverse else [closed, active]
    rows += [peer, independent]
    result = build(rows, "Tagged", None, {}, {}, 200)
    assert [(r["market"], r["pnl"]) for r in result["deals"]] == [
        ("Independent close", 4236)
    ]
    assert not result["provisional"]
    settled = build(
        rows,
        "Tagged",
        None,
        {},
        {},
        200,
        settlements={"a": Settlement(180, {"1": Decimal(0), "2": Decimal(1)})},
    )
    assert [(r["market"], r["pnl"], r["legs"]) for r in settled["deals"]] == [
        ("A market", 5821, 2),
        ("Independent close", 4236, 1),
    ]


@pytest.mark.parametrize(
    "changed",
    [
        {"condition_id": "other"},
        {"current_size": 1},
        {"realized_pnl": 3},
        {"last_event_at": 155},
    ],
)
def test_distinct_accounting_in_two_views_still_rejects_inconsistent_snapshot(changed):
    row = leg("a", "1", 2, quantity=2)
    with pytest.raises(ValueError, match="lifecycle"):
        build([row, {**row, "status": "OPEN", **changed}], "Tagged", None, {}, {}, 200)


def two_views(payout, *, booked=True, **changes):
    """One settled holding as the provider's redeemable and closed views show it."""
    active = dict(
        leg("a", "1", "-0.05", quantity="10", bought="10"),
        status="REDEEMABLE", avg_price="0.4", entry_cost_usdc="4",
        entry_fees_usdc="0.05", total_cost_usdc="4.05", current_price=payout,
    )
    result = Decimal("-0.05") + (10 * Decimal(payout) - 4 if booked else 0)
    closed = dict(
        active, status="CLOSED", avg_price="0.405", entry_cost_usdc="4.05",
        total_cost_usdc="4.1", realized_pnl=str(result),
    )
    return active, {**closed, **changes}


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("booked", [True, False])
@pytest.mark.parametrize("payout,pnl", [("0", -40_500), ("1", 59_500), ("0.5", 9_500)])
def test_redeemable_view_wins_and_the_payout_counts_once(payout, pnl, booked, reverse):
    rows = list(two_views(payout, booked=booked))
    if reverse:
        rows.reverse()
    won = Decimal(payout)
    paid = {"a": Settlement(160, {"1": won, "2": 1 - won})}
    deals = build(rows, "Tagged", None, {}, {}, 200, settlements=paid)["deals"]
    assert [(d["pnl"], d["legs"]) for d in deals] == [(pnl, 1)]


@pytest.mark.parametrize("payout,changes", [
    ("0", {"realized_pnl": "-3"}),
    ("0", {"entry_cost_usdc": "4.2"}),
    ("0", {"current_size": "9"}),
    ("0", {"last_event_at": 151}),
    ("0.3", {}),
])
def test_views_that_lead_to_another_result_still_stop_the_export(payout, changes):
    with pytest.raises(ValueError, match="lifecycle"):
        build(list(two_views(payout, **changes)), "Tagged", None, {}, {}, 200)


def test_an_open_market_cannot_have_booked_its_payout():
    active, closed = two_views("1")
    with pytest.raises(ValueError, match="lifecycle"):
        build([{**active, "status": "OPEN"}, closed], "Tagged", None, {}, {}, 200)


def test_tag_order_uses_release_number_across_pages(monkeypatch):
    import json
    from types import SimpleNamespace

    pages = [
        [{"name": "Successful9", "commit": {"sha": "a" * 40}}],
        [
            {"name": "Successful10", "commit": {"sha": "b" * 40}},
            {"name": "some-other-tag", "commit": {"sha": "c" * 40}},
        ],
    ]
    monkeypatch.setattr(
        "tools.snapshot.subprocess.run",
        lambda *args, **kw: SimpleNamespace(stdout=json.dumps(pages)),
    )
    assert release_tag("owner/repo", "gh") == ("Successful10", "b" * 40)


def test_tag_with_no_rollout_is_pending():
    row = leg("a", "1", 10)
    totals = {("a", "1"): 5_000_000}
    data = build([row], "Tagged release", None, totals, {}, 200)
    assert data["methodSince"] is None
    assert not data["deals"][0]["method"]


def test_publish_skips_unchanged_provisional_marks_within_six_hours(monkeypatch):
    import base64
    import json
    from tools import publish
    from tools.public_data import public_snapshot

    old_doc = {
        "version": 1,
        "checked": 1000,
        "unit": 10000,
        "deals": [{"pnl": 0, "history": {"openingEquity": {"at": 1, "value": 100000}}}],
        "provisional": [
            {
                "market": "Open market",
                "markedAt": 1000,
                "pnl": -5000,
                "priceRule": {"outcome": "yes", "entry": 0.5, "mark": 0.005},
            }
        ],
    }
    encoded = base64.b64encode(json.dumps(public_snapshot(old_doc)).encode()).decode("ascii")
    writes = []

    def fake_github(gh, endpoint, *, body=None, method="PUT"):
        if body is None:
            return {"encoding": "base64", "content": encoded, "sha": "abc"}
        writes.append(body)
        return {"commit": {"sha": "def"}}

    current_new = {
        **old_doc,
        "checked": 1900,
        "provisional": [{**old_doc["provisional"][0], "markedAt": 1900}],
    }
    monkeypatch.setattr(publish, "github", fake_github)
    monkeypatch.setattr(publish, "snapshot", lambda *_: current_new)
    publish.refresh("ledger", "owner/repo", "gh")
    assert writes == []

    # Changing provisional P&L or crossing 6 hours triggers a publish.
    changed_new = {
        **old_doc,
        "checked": 1900,
        "provisional": [{**old_doc["provisional"][0], "markedAt": 1900, "pnl": -5100}],
    }
    monkeypatch.setattr(publish, "snapshot", lambda *_: changed_new)
    monkeypatch.setattr(publish, "publish_json", lambda *a: writes.append(a))
    publish.refresh("ledger", "owner/repo", "gh")
    assert len(writes) == 1

    # Quiet period >= 6 hours also refreshes even with identical provisional mark.
    stale_new = {
        **old_doc,
        "checked": 1000 + 6 * 3600,
        "provisional": [{**old_doc["provisional"][0], "markedAt": 1000 + 6 * 3600}],
    }
    monkeypatch.setattr(publish, "snapshot", lambda *_: stale_new)
    publish.refresh("ledger", "owner/repo", "gh")
    assert len(writes) == 2


def test_snapshot_bumps_checked_for_bounded_positive_clock_skew(tmp_path, monkeypatch):
    import json
    import sqlite3
    from types import SimpleNamespace
    from tools import snapshot as snap

    ledger = tmp_path / "ledger.sqlite3"
    with sqlite3.connect(ledger) as db:
        db.executescript("""
            CREATE TABLE rn2_meta(key, body);
            CREATE TABLE rn2_release_history(activation_id, body);
            CREATE TABLE rn2_actions(action_id, prepared_at, action, snapshot);
            CREATE TABLE rn2_orders(order_id, action_id, condition);
            CREATE TABLE rn2_executions(order_id, body);
            CREATE TABLE rn2_pairs(pair_id, body);
        """)
        rel = {
            "activation_id": "1",
            "wallet": "0x" + "a" * 40,
            "manifest": {"source_commit": "a" * 40, "artifact_id": "rn2-x-20261101-deadbeef", "created_at": 100},
        }
        db.execute("INSERT INTO rn2_meta VALUES ('api_first_rewrite_activation', ?)", (json.dumps(rel),))
        db.execute("INSERT INTO rn2_release_history VALUES ('1', ?)", (json.dumps(rel),))

    orig_is_file = snap.Path.is_file
    monkeypatch.setattr(
        snap.Path,
        "is_file",
        lambda self: False if ".local" in self.parts else orig_is_file(self),
    )
    monkeypatch.setattr(snap, "release_tags", lambda *a: [("Successful8", "a" * 40)])
    monkeypatch.setattr(snap.time, "time", lambda: 1000.0)
    row = {
        "proxy_wallet": "0x" + "a" * 40,
        "condition_id": "0x" + "b" * 64,
        "token_id": "tok1",
        "opposite_token_id": "tok2",
        "outcome": "Yes",
        "outcome_index": 0,
        "title": "Skew market",
        "status": "CLOSED",
        "total_size": Decimal("5"),
        "current_size": Decimal("0"),
        "avg_price": Decimal("0.5"),
        "entry_cost_usdc": Decimal("2.5"),
        "entry_fees_usdc": Decimal("0"),
        "total_cost_usdc": Decimal("0"),
        "realized_pnl": Decimal("1"),
        "first_entry_at": 950,
        "last_event_at": 1015,
    }
    monkeypatch.setattr(snap, "fetch_positions", lambda w, state: [row] if state == "CLOSED" else [])
    monkeypatch.setattr("tools.deal_history.activity_by_market", lambda *a: {})

    def fake_populate(jobs, *a, **kw):
        for _, deal, _ in jobs:
            deal["history"] = {"opened": 950, "openingEquity": {"at": 940, "value": 10000}, "segments": [], "coverage": "close", "mood": "smooth"}

    monkeypatch.setattr("tools.deal_history.populate", fake_populate)
    monkeypatch.setattr("tools.settlement.lookup", lambda *a, **kw: {})
    monkeypatch.setattr("tools.opening_equity.attach_opening_equity", lambda *a, **kw: None)
    seen_funding_args = []

    def fake_funding(wallet, checked, last_close, cache_file):
        seen_funding_args.append((checked, last_close))
        assert last_close <= checked
        return []

    monkeypatch.setattr("tools.bankroll_flows.funding_for_period", fake_funding)
    result = snap.snapshot(ledger, "owner/repo", "gh", price_cache=tmp_path / "pc")
    assert result["checked"] == 1015
    assert result["deals"][0]["closed"] == 1015
    assert seen_funding_args == [(1015, 1015)]
    assert result["releaseScopes"] == [
        {
            "tag": "Successful8",
            "label": "Successful8",
            "family": "X",
            "since": 100,
            "live": False,
            "commit": "a" * 12,
            "openMarkets": 0,
        }
    ]


def test_positions_and_open_positions_summary():
    paired_yes = dict(
        leg("p1", "py", "1.2", bought="10", entered=100, closed=140),
        title="Paired binary market",
        outcome="Yes",
        avg_price="0.45",
    )
    paired_no = dict(
        leg("p1", "pn", "-0.4", bought="4", entered=105, closed=140),
        outcome_index=1,
        title="Paired binary market",
        outcome="No",
        avg_price="0.55",
    )
    open_no = dict(
        leg("op1", "on", "0", quantity="12.5", bought="12.5", entered=180, closed=190),
        title="Active open market",
        status="OPEN",
        outcome="No",
        outcome_index=1,
        avg_price="0.42",
        current_price="0.58",
    )
    prov_down = dict(
        leg("pr1", "pd", "0", quantity="8", bought="8", entered=150, closed=160),
        title="Crashed position",
        status="OPEN",
        outcome="Down",
        outcome_index=1,
        avg_price="0.5",
        current_price="0.004",
        total_cost_usdc="4",
    )
    open_positions = []
    open_by_tag = Counter()
    sizes = {("op1", "on"): 12_500_000}
    latest = {("op1", "on"): 12_500_000}
    result = build(
        [paired_yes, paired_no, open_no, prov_down],
        "OddsBot",
        170,
        sizes,
        latest,
        200,
        tag="OddsBot",
        open_by_tag=open_by_tag,
        open_positions=open_positions,
        settlements={"p1": Settlement(140, {"py": Decimal(1), "pn": Decimal(0)})},
    )
    assert result["deals"][0]["positions"] == [
        {"outcome": "Yes", "shares": 10.0, "entry": 0.45, "payout": 1.0, "pnl": 12000},
        {"outcome": "No", "shares": 4.0, "entry": 0.55, "payout": 0.0, "pnl": -4000},
    ]
    assert result["provisional"][0]["positions"] == [
        {"outcome": "Down", "shares": 8.0, "entry": 0.5, "pnl": 0, "mark": 0.004}
    ]
    assert open_by_tag["OddsBot"] == 1
    assert open_positions == [
        {
            "market": "Active open market",
            "opened": 180,
            "updated": 190,
            "verified": True,
            "method": True,
            "releaseTag": "OddsBot",
            "positions": [
                {"outcome": "No", "shares": 12.5, "entry": 0.42, "mark": 0.58}
            ],
        }
    ]


def test_provider_closed_sub_cent_dust_counts_as_closed_deal():
    closed_dust = dict(
        leg("d1", "td1", "7.7908", quantity="0.0123", bought="34.3223", entered=100, closed=150),
        title="Ethereum above 1400",
        status="CLOSED",
        outcome="No",
        outcome_index=1,
        avg_price="0.4724",
        current_price="0.763",
        current_value="0.0094",
    )
    open_positions = []
    open_by_tag = Counter()
    sizes = {("d1", "td1"): 34_322_300}
    result = build(
        [closed_dust],
        "OddsBot",
        90,
        sizes,
        sizes,
        200,
        tag="OddsBot",
        open_by_tag=open_by_tag,
        open_positions=open_positions,
    )
    assert len(result["deals"]) == 1
    assert result["deals"][0]["market"] == "Ethereum above 1400"
    assert result["deals"][0]["pnl"] == 77908
    assert result["deals"][0]["dust"] is True
    assert open_positions == []
    assert open_by_tag["OddsBot"] == 0


def test_open_market_surfaces_realized_unrealized_and_closed_legs():
    closed_no = dict(
        leg("m1", "mn", "3.2486", quantity="0", bought="24.05", entered=100, closed=130),
        title="Bitcoin above 50k",
        status="CLOSED",
        outcome="No",
        outcome_index=1,
        avg_price="0.4024",
    )
    open_yes = dict(
        leg("m1", "my", "0", quantity="51.68", bought="51.68", entered=120, closed=140),
        title="Bitcoin above 50k",
        status="OPEN",
        outcome="Yes",
        outcome_index=0,
        avg_price="0.1249",
        current_price="0.2",
        total_cost_usdc="6.51642",
    )
    open_positions = []
    sizes = {("m1", "mn"): 24_050_000, ("m1", "my"): 51_680_000}
    result = build(
        [closed_no, open_yes],
        "OddsBot",
        90,
        sizes,
        sizes,
        200,
        tag="OddsBot",
        open_positions=open_positions,
    )
    assert result["deals"] == []
    assert len(open_positions) == 1
    item = open_positions[0]
    assert item["realizedPnl"] == 32486
    assert item["unrealizedPnl"] == int(round((51.68 * 0.2 - 6.51642) * 10_000))
    assert item["closedPositions"] == [
        {"outcome": "No", "shares": 24.05, "entry": 0.4024, "pnl": 32486}
    ]
