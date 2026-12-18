import json
import sqlite3
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from tools.oddsbot_entries import ODDSBOT_TAG, oddsbot_entries
from tools.opening_equity import attach_opening_equity
from tools.snapshot import build


WALLET = "0x" + "1234" + "a" * 32 + "abcd"
MASKED = "0x1234...abcd"


def _write_oddsbot_fixture(
    root,
    *,
    masked=MASKED,
    started_at="2026-12-01T09:14:04+02:00",
    start_balance=348.55,
    status=None,
    trades=None,
    summaries=None,
):
    (root / "logs").mkdir(parents=True, exist_ok=True)
    (root / "state").mkdir(parents=True, exist_ok=True)
    (root / "logs" / "oddsbot.log").write_text(
        f"2026-12-01 09:14:04 INFO LIVE auth OK wallet {masked} type=EOA  pUSD balance 348.55  start_balance 348.55\n",
        encoding="utf-8",
    )
    (root / "state" / "live_state.json").write_text(
        json.dumps({"started_at": started_at, "start_balance": start_balance}),
        encoding="utf-8",
    )
    if status is not None:
        (root / "logs" / "status.json").write_text(
            json.dumps(status), encoding="utf-8"
        )
    if summaries is not None:
        lines = [
            "date_il,updated_il,equity,cash,open_positions,day_start_equity,day_realized_pnl,settled_today,wins_today,win_rate_today,halted_today,halt_reason"
        ]
        lines.extend(summaries)
        (root / "logs" / "daily_summary.csv").write_text(
            "\n".join(lines) + "\n", encoding="utf-8"
        )
    if trades is not None:
        lines = [
            "ts_il,kind,side,coin,market_kind,question,cid,event,shares,px,cost,fee,fair,ask,edge,tau_hr,payout,pnl,win,cash_after_note"
        ]
        lines.extend(trades)
        (root / "logs" / "trades.csv").write_text(
            "\n".join(lines) + "\n", encoding="utf-8"
        )


def test_oddsbot_reconciles_fills_equity_and_live_status(tmp_path):
    now_dt = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
    now_ts = now_dt.timestamp()
    _write_oddsbot_fixture(
        tmp_path,
        status={
            "mode": "live",
            "paper_only": False,
            "disarmed": False,
            "fair_model": "seasonal_iv",
            "updated_il": (now_dt - timedelta(minutes=5)).isoformat(),
        },
        summaries=[
            "2026-12-01,2026-12-01T23:59:56+02:00,345.62,345.62,0,348.55,-2.93,6,4,0.667,False,",
            "2026-12-02,2026-12-02T13:55:00+02:00,345.62,342.12,1,345.62,0.00,0,0,,False,",
        ],
        trades=[
            "2026-12-01T13:20:02+02:00,LIVE_BUY,NO,BTC,above,Q1,0x" + "a" * 64 + ",ev1,5.0,0.739,3.695,0.0,0.175,0.739,0.084,5.6,,,,",
            "2026-12-01T18:42:12+02:00,LIVE_RECONCILE,NO,BTC,above,Q1,0x" + "a" * 64 + ",ev1,17.94,0.739,13.2577,0.0,0.175,0.739,0.084,5.6,,,,",
            "2026-12-02T12:50:23+02:00,LIVE_BUY,YES,ETH,above,Q2,0x" + "b" * 64 + ",ev2,28.9167,0.12,3.5,0.03,0.18,0.12,0.06,6.1,,,,",
        ],
    )
    rows = [
        {
            "condition_id": "0x" + "a" * 64,
            "token_id": "tok-a-no",
            "outcome": "No",
            "outcome_index": 1,
            "title": "BTC above",
            "status": "CLOSED",
            "total_size": Decimal("22.94"),
            "current_size": Decimal("0"),
            "realized_pnl": Decimal("5.81"),
            "first_entry_at": 1796124002,
            "last_event_at": 1796143337,
        },
        {
            "condition_id": "0x" + "b" * 64,
            "token_id": "tok-b-yes",
            "outcome": "Yes",
            "outcome_index": 0,
            "title": "ETH above",
            "status": "OPEN",
            "total_size": Decimal("28.9166"),
            "current_size": Decimal("28.9166"),
            "avg_price": Decimal("0.12"),
            "current_price": Decimal("0.12"),
            "total_cost_usdc": Decimal("3.50"),
            "realized_pnl": Decimal("0"),
            "first_entry_at": 1796208622,
            "last_event_at": 1796208622,
        },
    ]
    data = oddsbot_entries(tmp_path, WALLET, rows, now=now_ts)
    assert data.tag == ODDSBOT_TAG
    assert data.family == "Crypto odds v2"
    assert data.live is True
    assert data.sizes == {
        ("0x" + "a" * 64, "tok-a-no"): 22_940_000,
        ("0x" + "b" * 64, "tok-b-yes"): 28_916_600,
    }
    assert data.purchases[ODDSBOT_TAG] == data.sizes
    # Open_positions=1 row must be excluded from flat equity checkpoints
    assert len(data.equity_points) == 2

    built = build(
        rows,
        data.family,
        data.since,
        data.sizes,
        data.purchases[ODDSBOT_TAG],
        int(now_ts),
        tag=ODDSBOT_TAG,
        open_by_tag={ODDSBOT_TAG: 0},
    )
    assert [(d["market"], d["releaseTag"], d["method"]) for d in built["deals"]] == [
        ("BTC above", ODDSBOT_TAG, True)
    ]

    # Extra equity points attach cleanly via attach_opening_equity
    ledger = tmp_path / "ledger.sqlite3"
    with sqlite3.connect(ledger) as db:
        db.execute("CREATE TABLE rn2_actions(prepared_at REAL, snapshot TEXT, action TEXT)")
    deals = [{"history": {"opened": 1796124002}}]
    attach_opening_equity(ledger, WALLET, deals, extra_observations=data.equity_points)
    assert deals[0]["history"]["openingEquity"] == {
        "at": int(datetime.fromisoformat("2026-12-01T09:14:04+02:00").timestamp()),
        "value": 3485500,
    }


def test_later_funding_cannot_change_the_startup_observation(tmp_path):
    _write_oddsbot_fixture(tmp_path, start_balance=900)
    data = oddsbot_entries(tmp_path, WALLET, [])
    # Only the original matched startup log can establish the opening value.
    assert data.equity_points == [(data.since, 348550000)]
    path = tmp_path / "logs" / "oddsbot.log"
    path.write_text(path.read_text().replace("2026-12-01", "2026-12-16"))
    assert not oddsbot_entries(tmp_path, WALLET, []).equity_points


def test_oddsbot_rejects_mismatched_wallet_and_detects_non_live_states(tmp_path):
    _write_oddsbot_fixture(tmp_path, masked="0x9999...9999")
    with pytest.raises(ValueError, match="wallet differs"):
        oddsbot_entries(tmp_path, WALLET, [])

    now_dt = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
    for overrides in [
        {"mode": "paper"},
        {"paper_only": True},
        {"disarmed": True},
        {"updated_il": (now_dt - timedelta(minutes=45)).isoformat()},
    ]:
        _write_oddsbot_fixture(
            tmp_path,
            status={
                "mode": "live",
                "paper_only": False,
                "disarmed": False,
                "fair_model": "dvol",
                "updated_il": now_dt.isoformat(),
                **overrides,
            },
        )
        res = oddsbot_entries(tmp_path, WALLET, [], now=now_dt.timestamp())
        assert res.live is False
        assert res.family == "Crypto odds"
