import json

from tools.bnb_snapshot import PNL_SCALE, reconstruct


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
        # External funding +1 BNB @ $400 = $400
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
        # Deposit 1.0 BNB @ $400 = $400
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
    assert op["markValueUsd"] == 50.0  # 100 * $0.50
    assert doc["wallet"]["openValueUsd"] == 50.0
    assert doc["wallet"]["equityUsd"] == round(1.074 * 400.0 + 50.0, 2)

    raw = json.dumps(doc)
    assert WALLET.lower() not in raw.lower()
    assert TOKEN_A.lower() not in raw.lower()
    assert TOKEN_B.lower() not in raw.lower()
    assert "0xsell1" not in raw
