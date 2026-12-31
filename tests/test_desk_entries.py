import json

import pytest

from tools.desk_entries import BOTS, DESK_TAGS, desk_entries, exported_bots
from tools.public_data import public_snapshot
from tools.snapshot import build, claim, primary_scope

WALLET = "0x" + "1" * 40


def journal(directory, entries, **status):
    state = directory / "state"
    state.mkdir(parents=True, exist_ok=True)
    (state / "entries.jsonl").write_text(
        "".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8"
    )
    (state / "status.json").write_text(json.dumps(
        {"at": 2_000_000, "mode": "live", "why": "", "rule": "heat", "error": "", **status}
    ))


def fill(number, token, size, at=1_100_000):
    return {"t": at, "e": "fill", "id": f"o{number}", "trade": f"t{number}", "token": token, "sz": size}


BEGIN = {"t": 1_000_000, "e": "begin"}


def row(token="7", size="10", **changes):
    return {
        "proxy_wallet": WALLET, "condition_id": "c" + token, "token_id": token,
        "opposite_token_id": "x", "outcome_index": 0, "outcome": "Yes", "title": "A market?",
        "status": "CLOSED", "total_size": size, "current_size": "0", "realized_pnl": "-0.5",
        "first_entry_at": 1100, "last_event_at": 1500, "avg_price": "0.05", **changes,
    }


def read(directory, rows, now=2000):
    return desk_entries(directory, "heat", WALLET, rows, now=now)


def test_partial_fills_count_once_and_match_the_lifetime_shares(tmp_path):
    first, second = fill(1, "7", "4.97"), fill(2, "7", "5.030001")
    journal(tmp_path, [BEGIN, first, first, second])
    data = read(tmp_path, [row(size="10")])
    assert data.sizes == {("c7", "7"): 10_000_001}
    assert (data.begin, data.since, data.live) == (1000, 1100, True)


@pytest.mark.parametrize("changes", [
    {"size": "10.001"}, {"size": "9.9"}, {"first_entry_at": 999},
    {"proxy_wallet": "0x" + "2" * 40}, {"token": "8"},
])
def test_a_purchase_that_is_not_only_the_bots_own_stays_outside(tmp_path, changes):
    journal(tmp_path, [BEGIN, fill(1, "7", "10")])
    data = read(tmp_path, [row(**changes)])
    assert not data.sizes and data.since is None


@pytest.mark.parametrize("entry", [
    {**fill(1, "7", "0")}, {**fill(1, "7", "NaN")}, {**fill(1, "", "1")},
    {**fill(1, "7", "1"), "e": "other"},
])
def test_damaged_journal_is_refused(tmp_path, entry):
    journal(tmp_path, [BEGIN, entry])
    with pytest.raises(ValueError):
        read(tmp_path, [])
    journal(tmp_path, [BEGIN, fill(1, "7", "1"), fill(1, "7", "2")])
    with pytest.raises(ValueError, match="Conflicting"):
        read(tmp_path, [])


def test_a_failed_trade_takes_its_purchase_back_once(tmp_path):
    kept, lost = fill(1, "7", "10"), fill(2, "7", "4.5")
    undone = {**lost, "sz": "-4.5", "t": 1_200_000}
    journal(tmp_path, [BEGIN, kept, lost, undone, undone])
    assert read(tmp_path, [row(size="10")]).sizes == {("c7", "7"): 10_000_000}
    journal(tmp_path, [BEGIN, lost, undone])
    assert not read(tmp_path, [row(size="4.5")]).sizes


@pytest.mark.parametrize("size", ["-9", "-10.5"])
def test_a_failed_trade_must_match_its_purchase(tmp_path, size):
    journal(tmp_path, [BEGIN, fill(1, "7", "10"), fill(1, "7", size)])
    with pytest.raises(ValueError, match="Failed desk trade"):
        read(tmp_path, [])


def test_a_bot_the_server_does_not_send_yet_is_left_out(tmp_path):
    for name in ("heat", "far"):
        journal(tmp_path / name, [BEGIN])
    assert exported_bots(tmp_path) == ["heat", "far"]
    journal(tmp_path / "quick", [BEGIN])
    assert exported_bots(tmp_path) == ["heat", "far", "quick"]


def test_both_sides_of_one_quick_market_get_its_tag(tmp_path):
    journal(tmp_path, [BEGIN, fill(1, "7", "10"), fill(2, "8", "6.084506")], rule="quick")
    pair = [
        row(condition_id="c", opposite_token_id="8"),
        row("8", "6.0845", condition_id="c", opposite_token_id="7", outcome="No", outcome_index=1),
    ]
    data = desk_entries(tmp_path, "quick", WALLET, pair, now=2000)
    assert data.live and data.tag == "QuickCrypto"
    result = build(pair, data.family, data.begin, data.sizes, data.sizes, 2000, tag=data.tag)
    assert [(d["releaseTag"], d["legs"], d["verified"]) for d in result["deals"]] == [("QuickCrypto", 2, True)]


def test_live_needs_a_fresh_clean_status_and_no_brake(tmp_path):
    journal(tmp_path, [BEGIN])
    assert read(tmp_path, []).live
    assert not read(tmp_path, [], now=2000 + 16 * 60).live
    for status in ({"mode": "dry"}, {"why": "loss stop"}, {"error": "x"}, {"rule": "far"}):
        journal(tmp_path, [BEGIN], **status)
        assert not read(tmp_path, []).live
    journal(tmp_path, [BEGIN])
    (tmp_path / "state/PAUSE").touch()
    assert not read(tmp_path, []).live


def test_a_desk_deal_gets_its_tag_and_exports_no_private_number(tmp_path):
    journal(tmp_path, [BEGIN, fill(1, "7", "10")])
    rows = [row(), row("9", size="3")]
    data = read(tmp_path, rows)
    result = build(rows, data.family, data.begin, data.sizes, data.sizes, 2000, tag=data.tag)
    tags = {deal["verified"]: deal.get("releaseTag") for deal in result["deals"]}
    assert tags == {True: "Temperatures", False: None}
    for deal in result["deals"]:
        deal["history"] = {"openingEquity": {"at": 1000, "value": 1_000_000}}
    public = public_snapshot(result)
    leg_keys = {key for deal in public["deals"] for leg in deal["positions"] for key in leg}
    assert leg_keys <= {"outcome", "won"}
    assert all("$" not in text and "¢" not in text for bot in BOTS.values() for text in bot)
    assert DESK_TAGS == ("Temperatures", "HourlyCrypto", "QuickCrypto")


def test_no_two_workers_can_claim_one_token():
    sizes = {("c", "1"): 5}
    claim(sizes, {("c", "2"): 5})
    with pytest.raises(ValueError, match="another worker"):
        claim(sizes, {("c", "1"): 5})


def test_headline_prefers_a_live_worker_that_has_traded():
    def meta(live, since, order):
        return {"live": live, "since": since, "order": order}

    scopes = {
        "old": meta(False, 300, 0), "a": meta(True, 100, 1),
        "b": meta(True, 200, 2), "waiting": meta(True, None, 3),
    }
    assert primary_scope(scopes, list(scopes)) == "b"
    assert primary_scope(scopes, ["old", "waiting"]) == "old"
    assert primary_scope(scopes, ["waiting"]) == "waiting"
