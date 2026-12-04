import json

from tools.solana_snapshot import PNL_SCALE, reconstruct


WALLET = "SolBotTestWallet111111111111111111111111111"
MINT_A = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"
MINT_B = "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN"


def _tx(
    slot,
    bt,
    *,
    keys=None,
    pre_sol=0.0,
    post_sol=0.0,
    fee=5000,
    pre_toks=None,
    post_toks=None,
    err=None,
):
    return (
        slot,
        bt,
        {
            "slot": slot,
            "blockTime": bt,
            "transaction": {"message": {"accountKeys": [{"pubkey": k} for k in (keys or [WALLET])]}},
            "meta": {
                "err": err,
                "fee": fee,
                "preBalances": [round(pre_sol * 1e9)],
                "postBalances": [round(post_sol * 1e9)],
                "preTokenBalances": pre_toks or [],
                "postTokenBalances": post_toks or [],
            },
        },
    )


def _tok(mint, amount, owner=WALLET):
    return {
        "mint": mint,
        "owner": owner,
        "uiTokenAmount": {"uiAmount": amount, "uiAmountString": str(amount)},
    }


def test_funding_flows_and_ignores_failed_or_spam_airdrop():
    txs = [
        _tx(1, 1000, pre_sol=0.0, post_sol=2.0),
        _tx(2, 1100, pre_sol=2.0, post_sol=2.3, err={"InstructionError": [0, "Custom"]}),
        # Unsolicited airdrop sent by someone else (wallet not fee payer, zero spend)
        _tx(
            3,
            1200,
            keys=["OtherSender111111111111111111111111111111111", WALLET],
            pre_sol=0.5,
            post_sol=0.5,
            post_toks=[_tok(MINT_A, 1000.0)],
        ),
    ]
    # Note: for tx 3, meta.preBalances[1] / postBalances[1] are needed for keys[1] == WALLET
    txs[2][2]["meta"]["preBalances"] = [1_000_000_000, 2_000_000_000]
    txs[2][2]["meta"]["postBalances"] = [999_995_000, 2_000_000_000]

    doc = reconstruct(
        WALLET,
        txs,
        {"sol": 2.0, "tokens": {}},
        sol_spot_usd=70.0,
        token_quotes={},
        sol_price_lookup=lambda _ts: 70.0,
        now=1500,
    )
    assert doc["wallet"]["fundedSol"] == 2.0
    assert doc["wallet"]["fundedUsd"] == 140.0
    assert doc["wallet"]["firstFundedAt"] == 1000
    assert doc["externalFlows"] == [{"at": 1000, "amount": 140 * PNL_SCALE}]
    assert doc["deals"] == []
    assert doc["openPositions"] == []


def test_round_trip_partial_open_and_privacy_boundary():
    txs = [
        # External deposit: +3 SOL at $100/SOL = $300
        _tx(10, 1000, pre_sol=0.0, post_sol=3.0),
        # Buy 1000 MINT_A spending 1.0 SOL ($100)
        _tx(
            11,
            2000,
            pre_sol=3.0,
            post_sol=2.0,
            pre_toks=[],
            post_toks=[_tok(MINT_A, 1000.0)],
        ),
        # Sell all 1000 MINT_A receiving 1.4 SOL ($140) -> +$40 profit
        _tx(
            12,
            5600,
            pre_sol=2.0,
            post_sol=3.4,
            pre_toks=[_tok(MINT_A, 1000.0)],
            post_toks=[],
        ),
        # Re-enter MINT_A: buy 500 spending 0.5 SOL ($50) -> still open
        _tx(
            13,
            6000,
            pre_sol=3.4,
            post_sol=2.9,
            pre_toks=[],
            post_toks=[_tok(MINT_A, 500.0)],
        ),
        # Partial sell on MINT_B after buying 200 for 0.8 SOL ($80), selling 100 for 0.5 SOL ($50)
        _tx(
            14,
            6200,
            pre_sol=2.9,
            post_sol=2.1,
            pre_toks=[],
            post_toks=[_tok(MINT_B, 200.0)],
        ),
        _tx(
            15,
            6500,
            pre_sol=2.1,
            post_sol=2.6,
            pre_toks=[_tok(MINT_B, 200.0)],
            post_toks=[_tok(MINT_B, 100.0)],
        ),
    ]
    quotes = {
        MINT_A: {"symbol": "BONK", "name": "Bonk", "priceUsd": 0.12},
        MINT_B: {"symbol": "JUP", "name": "Jupiter", "priceUsd": 0.60},
    }
    doc = reconstruct(
        WALLET,
        txs,
        {"sol": 2.6, "tokens": {MINT_A: 500.0, MINT_B: 100.0}},
        sol_spot_usd=100.0,
        token_quotes=quotes,
        sol_price_lookup=lambda _ts: 100.0,
        now=7000,
    )
    assert len(doc["deals"]) == 1
    deal = doc["deals"][0]
    assert deal["symbol"] == "BONK"
    assert deal["side"] == "LONG"
    assert deal["pnl"] == 40 * PNL_SCALE
    assert deal["pnlSol"] == 0.4
    assert deal["holdSec"] == 3600
    assert deal["history"] == {"opened": 2000, "openingEquity": {"at": 1999, "value": 300 * PNL_SCALE}}

    assert len(doc["openPositions"]) == 2
    by_sym = {p["symbol"]: p for p in doc["openPositions"]}
    # MINT_A open: 500 * $0.12 = $60 mark vs $50 cost -> +$10 unrealized
    assert by_sym["BONK"]["unrealizedPnl"] == 10 * PNL_SCALE
    # MINT_B open: $50 realized + (100 * $0.60 = $60 mark) - $80 cost -> +$30 unrealized
    assert by_sym["JUP"]["unrealizedPnl"] == 30 * PNL_SCALE
    assert by_sym["JUP"]["buys"] == 1 and by_sym["JUP"]["sells"] == 1
    assert doc["wallet"]["openValueUsd"] == 120.0
    assert doc["wallet"]["equityUsd"] == 380.0

    raw = json.dumps(doc)
    assert WALLET not in raw
    assert MINT_A not in raw
    assert MINT_B not in raw
