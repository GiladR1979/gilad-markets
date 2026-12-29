"""Privacy regressions use invented balances, never live account records."""

import json
from pathlib import Path

import pytest

from tools import publish


@pytest.mark.parametrize("pattern", [
    "{symbol}-{amount}", "{amount}{symbol}", "USD +{amount}",
    "{amount}k USDC", "{amount} cents", "US{symbol} {amount}",
])
def test_monetary_text_in_market_titles_and_comments(pattern):
    from tools.public_data import public_text

    text = pattern.format(symbol=chr(36), amount="12,345.67")
    assert public_text(f"Result {text}.") == "Result [target]."
    assert public_text("BTC90 +25%") == "BTC90 +25%"


def example(factor=1):
    return {
        "version": 1, "checked": 1200, "unit": 10000, "currency": "USD",
        "tag": "test", "commit": "abc", "unknown": {"balance": 838827},
        "deals": [{
            "market": "Will BTC exceed " + chr(36) + "12,345.67?", "pnl": -43210 * factor,
            "closed": 1100, "crashAt": 1090, "crashPnl": -42120 * factor,
            "positions": [{"outcome": "Yes", "entry": 0.65, "shares": 9021 * factor,
                           "payout": 0, "pnl": -43210 * factor}],
            "history": {
                "opened": 1000, "stake": 777777 * factor, "mood": "losing",
                "openingEquity": {"at": 990, "value": 2000000 * factor},
                "segments": [[[0, 0], [45, 25654 * factor], [90, -42120 * factor]]],
            },
        }],
        "externalFlows": [{"at": 1030, "amount": 630000 * factor}],
        "openPositions": [{"market": "Event", "opened": 1010, "unrealizedPnl": 5300 * factor,
                           "positions": [{"outcome": "No", "shares": 321 * factor}]}],
        "provisional": [{"market": "Another", "markedAt": 1200, "pnl": -2000 * factor,
                         "priceRule": {"outcome": "Yes", "entry": 0.8, "mark": 0.001}}],
    }


def test_publisher_never_sends_private_financial_fields(monkeypatch):
    monkeypatch.setattr(publish, "github", lambda *args: {})
    monkeypatch.setattr(publish, "snapshot_bytes", lambda *args: b'{"checked":1}')
    monkeypatch.setattr(publish, "snapshot", lambda *args: example())
    sent = []
    monkeypatch.setattr(publish, "publish_json", lambda *args: sent.append(args[3]))
    publish.refresh("ledger", "repo", "gh")
    assert sent[0]["version"] == 2
    assert not {"currency", "unknown", "wallet"} & sent[0].keys()
    assert "$" not in json.dumps(sent[0])


def test_scale_invariance_including_history_crash_flows_and_open_legs():
    from tools.public_data import public_snapshot

    doc = public_snapshot(example())
    assert doc == public_snapshot(example(7))
    row = doc["deals"][0]
    assert row["history"]["openingEquity"] == {"at": 990, "value": 100 * doc["unit"]}
    assert "stake" not in row["history"]
    assert "shares" not in row["positions"][0]
    assert row["history"]["segments"][0][-1][1] == row["crashPnl"]
    assert row["pnl"] < 0 and doc["provisional"][0]["pnl"] < 0
    assert doc["externalFlows"][0]["amount"] == 31.5 * doc["unit"]
    with pytest.raises(ValueError):
        public_snapshot(doc)


@pytest.mark.parametrize("chain", ["Solana", "BNB"])
def test_no_cash_or_token_amounts_in_chain_snapshots(chain):
    from tools.public_data import public_snapshot

    private = example()
    private.update(chain=chain, wallet={"nativeBalance": 127, "equityUsd": 34567})
    private["deals"][0].update(symbol="XYZ", entryPrice=81, costUsd=345, qty=98765,
                               feesNative=125, pnlSol=25, returnPct=-1.5)
    public = public_snapshot(private)
    assert "wallet" not in public
    assert public["deals"][0]["returnPct"] == -1.5
    assert not {"entryPrice", "costUsd", "qty", "feesNative", "pnlSol"} & public["deals"][0].keys()


def test_no_raw_fallback_without_verified_reference():
    from tools.public_data import public_snapshot

    private = example()
    del private["deals"][0]["history"]["openingEquity"]
    with pytest.raises(ValueError):
        public_snapshot(private)


@pytest.mark.parametrize("filename", ["deals.json", "solana.json", "bnb.json"])
def test_checked_in_public_files_are_percentage_only(filename):
    from tools.public_data import METRIC, UNIT, public_text

    path = Path(__file__).resolve().parents[1] / "docs" / filename
    doc = json.loads(path.read_text(encoding="utf-8"))
    assert (doc["version"], doc["metric"], doc["unit"]) == (2, METRIC, UNIT)
    forbidden = {
        "currency", "wallet", "shares", "stake", "qty", "remainingQty", "entry",
        "payout", "mark", "entryPrice", "exitPrice", "markPrice", "solBalance",
        "nativeBalance", "mintShort", "tokenShort", "address", "balance",
    }

    def check(value):
        if isinstance(value, dict):
            assert not forbidden.intersection(value)
            for key, child in value.items():
                assert not key.lower().endswith(("usd", "sol", "native"))
                check(child)
        elif isinstance(value, list):
            for child in value:
                check(child)
        elif isinstance(value, str):
            assert public_text(value) == value

    check(doc)
    observations = [r["history"]["openingEquity"] for r in doc["deals"]
                    if "openingEquity" in r.get("history", {})]
    assert min(observations, key=lambda p: p["at"]) == {
        "at": doc["baselineAt"], "value": 100 * UNIT,
    }


def test_raw_upload_rejected_before_github_access(monkeypatch):
    monkeypatch.setattr(publish, "github", lambda *a, **kw: pytest.fail("network write"))
    with pytest.raises(ValueError, match="Refusing"):
        publish.publish_json("gh", "docs/deals.json", None, example(), "refresh")


def test_only_a_missing_file_may_be_created(tmp_path, monkeypatch):
    (tmp_path / ".local").mkdir()
    (tmp_path / ".local" / "wallet.txt").write_text("w")
    monkeypatch.setattr(publish, "__file__", str(tmp_path / "tools" / "publish.py"))
    written = []
    monkeypatch.setattr(publish, "publish_json", lambda *args: written.append(args[2]))
    monkeypatch.setattr(publish, "public_snapshot", lambda doc: doc)

    def refresh(error):
        def github(*args, **kwargs):
            raise error

        monkeypatch.setattr(publish, "github", github)
        publish._refresh_chain_snapshot(
            "gh", label="x", wallet_filename="wallet.txt", docs_filename="x.json",
            builder=lambda wallet, live: {"live": live}, message="m", live=True,
        )

    with pytest.raises(RuntimeError):
        refresh(RuntimeError("GitHub is down"))
    assert not written
    refresh(publish.NotPublished("new"))
    assert written == [None]
