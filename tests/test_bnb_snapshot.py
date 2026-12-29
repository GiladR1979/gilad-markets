import json

import pytest

from tools import bnb_snapshot as bnb
from tools import solana_snapshot as solana
from tools.bnb_snapshot import PNL_SCALE, history_is_complete, reconstruct


WALLET = "0x" + "1" * 40
ROUTER = "0x10ed43c718714eb63d5aa57b78b54704e256024e"
TOKEN_A = "0x" + "a" * 40
TOKEN_B = "0x" + "b" * 40
SPAM_TOK = "0x" + "c" * 40


def _ext(block, ts, h, frm, to, val_bnb, *, gas_bnb=0.00001, ok=1):
    gas_price = 100_000_000  # 0.1 gwei
    gas_used = round((gas_bnb * 1e18) / gas_price)
    return {
        "id": block * 10,
        "category": "external",
        "blockNum": hex(block),
        "blockTimeStamp": ts,
        "hash": h,
        "from": frm,
        "to": to,
        "value": hex(round(val_bnb * 1e18)),
        "asset": "BNB",
        "gasUsed": gas_used,
        "gasPrice": gas_price,
        "receiptsStatus": ok,
        "logIndex": 0,
        "traceIndex": 0,
    }


def _intl(block, ts, h, frm, to, val_bnb):
    return {
        "id": block * 10 + 1,
        "category": "internal",
        "blockNum": hex(block),
        "blockTimeStamp": ts,
        "hash": h,
        "from": frm,
        "to": to,
        "value": hex(round(val_bnb * 1e18)),
        "asset": "BNB",
        "logIndex": 0,
        "traceIndex": 1,
    }


def _tok20(block, ts, h, frm, to, addr, sym, amount, dec=18):
    return {
        "id": block * 10 + 2,
        "category": "20",
        "blockNum": hex(block),
        "blockTimeStamp": ts,
        "hash": h,
        "from": frm,
        "to": to,
        "contractAddress": addr,
        "asset": sym,
        "name": sym,
        "value": hex(round(amount * (10**dec))),
        "decimal": str(dec),
        "logIndex": 2,
        "traceIndex": 0,
    }


def test_funding_spam_and_failed_tx():
    txs = [
        # External funding
        _ext(10, 1000, "0xh1", "0x" + "9" * 40, WALLET, 1.0, gas_bnb=0.000002),
        # Failed outgoing swap: only gas is lost
        _ext(11, 1050, "0xh2", WALLET, ROUTER, 0.2, gas_bnb=0.001, ok=0),
        # Unsolicited BEP-20 airdrop sent to WALLET
        _tok20(12, 1100, "0xh3", "0x" + "8" * 40, WALLET, SPAM_TOK, "SCAM", 1000.0),
    ]
    doc = reconstruct(
        WALLET,
        txs,
        live_bnb=0.999,
        live_tokens={},
        bnb_spot_usd=400.0,
        token_quotes={},
        bnb_price_lookup=lambda _ts: 400.0,
        now=1500,
    )
    assert doc["wallet"]["fundedNative"] == 1.0
    assert doc["wallet"]["fundedUsd"] == 400.0
    assert doc["externalFlows"] == [{"at": 1000, "amount": 400 * PNL_SCALE}]
    assert doc["deals"] == []
    assert doc["openPositions"] == []


def test_buy_approve_sell_and_open_position_with_privacy():
    txs = [
        # Initial deposit
        _ext(100, 1000, "0xfund", "0x" + "9" * 40, WALLET, 1.0),
        # Buy 500 TOKEN_A for 0.2 BNB + 0.001 gas
        _ext(101, 2000, "0xbuy1", WALLET, ROUTER, 0.2, gas_bnb=0.001),
        _tok20(101, 2000, "0xbuy1", ROUTER, WALLET, TOKEN_A, "ALPHA", 500.0),
        # Approve TOKEN_A: 0 BNB transfer + 0.0005 gas (attributed to ALPHA cost/fees)
        _ext(102, 2005, "0xapp1", WALLET, TOKEN_A, 0.0, gas_bnb=0.0005),
        # Sell all 500 TOKEN_A receiving 0.3 BNB internal - 0.0015 gas
        _ext(103, 5600, "0xsell1", WALLET, ROUTER, 0.0, gas_bnb=0.0015),
        _intl(103, 5600, "0xsell1", ROUTER, WALLET, 0.3),
        _tok20(103, 5600, "0xsell1", WALLET, ROUTER, TOKEN_A, "ALPHA", 500.0),
        # Open position on TOKEN_B: buy 200 for 0.1 BNB + 0.001 gas -> partial sell 100 for 0.08 BNB - 0.001 gas
        _ext(104, 6000, "0xbuy2", WALLET, ROUTER, 0.1, gas_bnb=0.001),
        _tok20(104, 6000, "0xbuy2", ROUTER, WALLET, TOKEN_B, "BETA", 200.0),
        _ext(105, 6200, "0xsell2", WALLET, ROUTER, 0.0, gas_bnb=0.001),
        _intl(105, 6200, "0xsell2", ROUTER, WALLET, 0.08),
        _tok20(105, 6200, "0xsell2", WALLET, ROUTER, TOKEN_B, "BETA", 100.0),
    ]
    quotes = {
        TOKEN_B: {"symbol": "BETA", "name": "Beta Token", "priceUsd": 0.5},
    }
    doc = reconstruct(
        WALLET,
        txs,
        live_bnb=1.074,
        live_tokens={TOKEN_B: 100.0},
        bnb_spot_usd=400.0,
        token_quotes=quotes,
        bnb_price_lookup=lambda _ts: 400.0,
        now=7000,
    )
    assert len(doc["deals"]) == 1
    d = doc["deals"][0]
    assert d["symbol"] == "ALPHA"
    assert d["side"] == "LONG"
    assert d["feesNative"] == 0.003  # 0.001 buy + 0.0005 approve + 0.0015 sell
    assert d["costNative"] == 0.2015  # 0.2 + 0.001 + 0.0005
    assert d["proceedsNative"] == 0.2985  # 0.3 - 0.0015
    assert d["pnlNative"] == 0.097
    assert d["pnl"] == round(0.097 * 400.0 * PNL_SCALE)
    assert d["holdSec"] == 3600
    assert d["history"] == {"opened": 2000, "openingEquity": {"at": 1999, "value": 400 * PNL_SCALE}}

    assert len(doc["openPositions"]) == 1
    op = doc["openPositions"][0]
    assert op["symbol"] == "BETA"
    assert op["markValueUsd"] == 50.0
    assert doc["wallet"]["openValueUsd"] == 50.0
    assert doc["wallet"]["equityUsd"] == round(1.074 * 400.0 + 50.0, 2)

    raw = json.dumps(doc)
    assert WALLET.lower() not in raw.lower()
    assert TOKEN_A.lower() not in raw.lower()
    assert TOKEN_B.lower() not in raw.lower()
    assert "0xsell1" not in raw


def _history():
    return [
        {**_ext(1, 100, "0xa", ROUTER, WALLET, 1.0)},
        {**_ext(2, 200, "0xb", WALLET, ROUTER, 0.25)},
        {**_ext(3, 300, "0xc", WALLET, ROUTER, 0.5, ok=0)},
        _intl(4, 400, "0xd", ROUTER, WALLET, 0.1),
    ]


def test_stored_history_is_complete_only_when_count_and_balance_agree():
    fee = round(0.00001 * 1e18)
    balance = round(0.85 * 1e18) - 2 * fee
    assert history_is_complete(WALLET, _history(), balance, 2)
    assert not history_is_complete(WALLET, _history(), balance, 3)
    assert not history_is_complete(WALLET, _history(), balance + 1, 2)
    assert not history_is_complete(WALLET, [], 0, 0)


def test_archive_is_asked_only_when_the_wallet_changed(tmp_path, monkeypatch):
    conn = bnb._open_cache(tmp_path / "cache.sqlite3")
    for i, tr in enumerate(_history()):
        conn.execute(
            "INSERT INTO transfers VALUES (?, 'x', ?, ?, ?, ?)",
            (str(i), i, i, tr["hash"], json.dumps(tr)),
        )
    chain = {
        "eth_getTransactionCount": hex(2),
        "eth_getBalance": hex(round(0.85 * 1e18) - 2 * round(0.00001 * 1e18)),
    }
    monkeypatch.setattr(bnb, "_live_rpc", lambda method, params: chain[method])
    asked = []
    monkeypatch.setattr(
        bnb, "fetch_wallet_transfers", lambda *args: asked.append(args) or _history()
    )
    transfers, balance = bnb.load_transfers(WALLET, None, conn)
    assert len(transfers) == 4 and round(balance, 4) == 0.85 and not asked
    chain["eth_getTransactionCount"] = hex(3)
    with pytest.raises(RuntimeError, match="no archive"):
        bnb.load_transfers(WALLET, None, conn)
    bnb.load_transfers(WALLET, "https://archive.invalid", conn)
    assert len(asked) == 1
    conn.close()


@pytest.mark.parametrize("fetch, module", [
    (bnb.fetch_bnb_price_at, bnb), (solana.fetch_sol_price_at, solana),
])
def test_an_old_trade_is_never_priced_at_another_time(monkeypatch, fetch, module):
    monkeypatch.setattr(module, "_http_json", lambda url, **kw: [[120_000, 1, 1, 1, "5"]])
    assert fetch(150) == 5
    for rows in ([], [[180_000, 1, 1, 1, "5"]]):
        monkeypatch.setattr(module, "_http_json", lambda url, rows=rows, **kw: rows)
        with pytest.raises(ValueError, match="unavailable"):
            fetch(150)
