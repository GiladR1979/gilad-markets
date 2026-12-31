"""Publishable closed-market performance from public positions and read-only entry evidence."""

import argparse
import bisect
import collections
import json
import re
import sqlite3
import subprocess
import time
from contextlib import closing
from decimal import Decimal
from pathlib import Path

if __package__:
    from .at120_entries import BTC_TAG, TWO_TAG, at120_entries, release_name
    from .deal_history import QUANTUM, get_json, remaining_basis
    from .desk_entries import desk_entries, exported_bots
    from .oddsbot_entries import ODDSBOT_TAG, oddsbot_entries, source_commit
    from .settlement import lookup
    from .tennis_entries import tennis_entries
else:
    from at120_entries import BTC_TAG, TWO_TAG, at120_entries, release_name
    from deal_history import QUANTUM, get_json, remaining_basis
    from desk_entries import desk_entries, exported_bots
    from oddsbot_entries import ODDSBOT_TAG, oddsbot_entries, source_commit
    from settlement import lookup
    from tennis_entries import tennis_entries


API = "https://data-api.polymarket.com/v2/positions"
DUST = Decimal("0.01")
SHARE_SCALE = 1_000_000
PNL_SCALE = 10_000


def number(value):
    n = Decimal(str(value))
    if not n.is_finite():
        raise ValueError("Non-finite amount")
    return n


TENNIS_TAG = "ShimonTennis"


def release_tags(repository, gh, checkout=None):
    result = subprocess.run(
        [gh, "api", "--paginate", "--slurp", f"repos/{repository}/tags?per_page=100"],
        check=True,
        capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        timeout=45,
    )
    tags = {}
    for page in json.loads(result.stdout):
        for t in page:
            name = t["name"]
            if name.casefold() == TENNIS_TAG.casefold():
                name = TENNIS_TAG
            elif not re.fullmatch(r"Successful[1-9][0-9]*", name):
                continue
            if name in tags and tags[name] != t["commit"]["sha"]:
                raise ValueError("Conflicting reporting tags")
            tags[name] = t["commit"]["sha"]
    if checkout and Path(checkout).is_dir():
        local = subprocess.run(
            [
                "git",
                "-C",
                checkout,
                "rev-parse",
                "--verify",
                "--quiet",
                "refs/tags/shimonTennis^{commit}",
            ],
            check=False,
            capture_output=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if local.returncode == 0:
            commit = local.stdout.decode().strip()
            if TENNIS_TAG in tags and tags[TENNIS_TAG] != commit:
                raise ValueError("Local and remote Challenger tags disagree")
            tags[TENNIS_TAG] = commit
        elif local.returncode != 1:
            local.check_returncode()
    if not tags:
        raise ValueError("No numbered release tag found")
    # The named tennis period was introduced between Successful8 and Successful9.
    ordered = sorted(
        tags.items(),
        key=lambda t: (8, 1) if t[0] == TENNIS_TAG else (int(t[0][10:]), 0),
    )
    if any(not re.fullmatch(r"[0-9a-f]{40}", sha) for _, sha in ordered):
        raise ValueError("Invalid tagged commit")
    return ordered


def release_tag(repository, gh):
    return release_tags(repository, gh)[-1]


def includes_commit(tagged, deployed, repository, gh, checkout):
    if not re.fullmatch(r"[0-9a-f]{7,40}", deployed):
        raise ValueError("Invalid deployment commit")
    if checkout:
        result = subprocess.run(
            ["git", "-C", checkout, "merge-base", "--is-ancestor", tagged, deployed],
            check=False,
            capture_output=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode in (0, 1):
            return result.returncode == 0
    result = subprocess.run(
        [
            gh,
            "api",
            "--cache",
            "24h",
            "--jq",
            ".status",
            f"repos/{repository}/compare/{tagged}...{deployed}?per_page=1",
        ],
        check=False,
        capture_output=True,
        timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode and b"HTTP 404" in result.stderr:
        # A host-only commit may be absent on GitHub. It cannot establish a
        # new boundary without evidence, but an existing period continues.
        return False
    result.check_returncode()
    status = result.stdout.decode().strip()
    if status not in {"identical", "ahead", "behind", "diverged"}:
        raise ValueError("Unknown commit comparison")
    return status in {"identical", "ahead"}


def activation(item):
    return item.get("maintenance", {}).get("created_at", item["manifest"]["created_at"])


def tag_periods(history, tags, includes=None):
    """Open a period at the first deployment of the tag or a following commit."""
    periods = {}
    index = 0
    for tag, sha in tags:  # release order; bundled tags can share a boundary
        for i in range(index, len(history)):
            manifest = history[i]["manifest"]
            deployed = manifest["source_commit"]
            if deployed == sha or (includes and includes(sha, deployed)):
                periods[tag] = (activation(history[i]), manifest["artifact_id"])
                index = i
                break
    return periods


def entry_timeline(history, tags, includes):
    # The numbered series is chronological. Challenger is a parallel lineage:
    # deploying it on this runner cannot relabel a separate numbered branch.
    numbered = [(name, sha) for name, sha in tags if name != TENNIS_TAG]
    periods = tag_periods(history, numbered, includes)
    names = list(periods)
    boundaries = [periods[name][0] for name in names]
    tennis = dict(tags).get(TENNIS_TAG)
    if tennis is None:
        return periods, boundaries, names

    later = tags[[name for name, _ in tags].index(TENNIS_TAG) + 1 :]
    clocks, labels = [], []
    for deployment in history:
        at = activation(deployment)
        manifest = deployment["manifest"]
        head = manifest["source_commit"]
        i = bisect.bisect_right(boundaries, at) - 1
        label = names[i] if i >= 0 else None
        if head == tennis or (includes and includes(tennis, head)):
            periods.setdefault(TENNIS_TAG, (at, manifest["artifact_id"]))
            label = next(
                (
                    name
                    for name, sha in reversed(later)
                    if head == sha or (includes and includes(sha, head))
                ),
                TENNIS_TAG,
            )
            periods.setdefault(label, (at, manifest["artifact_id"]))
        clocks.append(at)
        labels.append(label)
    return periods, clocks, labels


def period_entries(path, tags, includes=None):
    with closing(
        sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=3)
    ) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        release_body = db.execute(
            "SELECT body FROM rn2_meta WHERE key='api_first_rewrite_activation'"
        ).fetchone()[0]
        release = json.loads(release_body)
        if not db.execute(
            "SELECT 1 FROM rn2_release_history WHERE activation_id=? AND body=?",
            (release["activation_id"], release_body),
        ).fetchone():
            raise ValueError("Current release is missing from release history")
        history = [
            json.loads(row[0])
            for row in db.execute("SELECT body FROM rn2_release_history")
        ]

        history.sort(key=activation)
        if history[-1]["activation_id"] != release["activation_id"]:
            raise ValueError("Deployment history and current activation disagree")
        rows = db.execute("""
            SELECT e.body, o.condition, a.action,
                   a.action_id, a.prepared_at, p.body
            FROM rn2_executions e
            JOIN rn2_orders o ON o.order_id=e.order_id
            JOIN rn2_actions a ON a.action_id=o.action_id
            LEFT JOIN rn2_pairs p ON p.pair_id=CASE json_extract(a.action,'$.kind')
                WHEN 'enter_pair' THEN a.action_id ELSE json_extract(a.action,'$.pair_id') END
            WHERE json_extract(e.body,'$.side')='BUY'
        """).fetchall()
    periods, boundaries, labels = entry_timeline(history, tags, includes)
    sizes = collections.Counter()
    purchases = {name: collections.Counter() for name in periods}
    for body, condition, action_body, action_id, prepared, pair_body in rows:
        execution, action = json.loads(body), json.loads(action_body)
        if condition != execution["condition"] or condition != action["condition"]:
            raise ValueError("Execution condition mismatch")
        key = condition, execution["token"]
        qty = execution["quantity"]
        if type(qty) is not int or qty <= 0:
            raise ValueError("Invalid confirmed buy quantity")
        sizes[key] += qty
        if pair_body:
            pair = json.loads(pair_body)
            parent = action_id if action["kind"] == "enter_pair" else action["pair_id"]
            if (
                pair["pair_id"] != parent
                or pair["condition"] != condition
                or execution["token"] not in pair["tokens"]
            ):
                raise ValueError("Pair attribution mismatch")
            index = bisect.bisect_right(boundaries, pair["created_at"]) - 1
            if (
                prepared >= pair["created_at"]
                and index >= 0
                and labels[index] is not None
            ):
                purchases[labels[index]][key] += qty
    return release["wallet"], sizes, periods, purchases


def method_label(artifact):
    label = re.fullmatch(r"rn2-([a-z0-9-]+)-\d{8}-[a-f0-9]+", artifact)
    return label[1].replace("-", " ").capitalize() if label else "Tagged release"


def release_and_entries(path, tagged_commit, *, include_tag_status=False):
    wallet, sizes, periods, purchases = period_entries(path, [("tag", tagged_commit)])
    start, artifact = periods.get("tag", (None, ""))
    entries = wallet, method_label(artifact), start, sizes, purchases.get("tag", {})
    return (*entries, start is not None) if include_tag_status else entries


def fetch_positions(wallet, state):
    params = dict(
        user=wallet,
        status=state,
        limit=1000,
        sort_by="TIMESTAMP",
        filter_type="TOKENS",
        filter_amount="0",
    )
    if state == "OPEN":
        params["include_archived"] = "true"
    seen_cursors, tokens, rows = set(), set(), []
    for _ in range(80):
        page = get_json(API, params, timeout=15)
        batch, pagination = page["data"], page["pagination"]
        if not isinstance(batch, list) or type(pagination["has_more"]) is not bool:
            raise ValueError("Incomplete positions page")
        for row in batch:
            token = row["token_id"]
            if row["proxy_wallet"].lower() != wallet.lower() or token in tokens:
                raise ValueError("Position identity mismatch")
            tokens.add(token)
            rows.append(row)
        cursor = pagination.get("next_cursor")
        if not pagination["has_more"] and cursor is None:
            return rows
        if (
            not pagination["has_more"]
            or not cursor
            or cursor in seen_cursors
            or not batch
        ):
            raise ValueError("Incomplete positions pagination")
        seen_cursors.add(cursor)
        params["cursor"] = cursor
    raise ValueError("Position history exceeds pagination budget")


def matched(row, sizes):
    quantity = sizes.get((row["condition_id"], row["token_id"]), 0)
    # The public API displays lifetime shares to four places. Strictly less than one quantum.
    return (
        quantity > 0 and abs(number(row["total_size"]) * SHARE_SCALE - quantity) < 100
    )


def price_rule_loss(legs):
    """Mark a 99% price decline only when the entire filled market position is losing."""
    held = [
        r for r in legs if r["status"] != "CLOSED" and number(r["current_size"]) > 0
    ]
    triggers = []
    for r in held:
        if (
            number(r["current_size"]) < DUST
            or r.get("avg_price") is None
            or r.get("current_price") is None
        ):
            continue
        entry, mark = number(r["avg_price"]), number(r["current_price"])
        if 0 < entry <= 1 and 0 <= mark <= entry / 100:
            triggers.append((mark / entry, str(r["token_id"]), r))
    if not triggers:
        return None
    paired = Decimal(0)
    if len(held) > 1:
        if len(held) != 2 or any(
            r.get("opposite_token_id") != held[1 - i]["token_id"]
            for i, r in enumerate(held)
        ):
            return None
        paired = min(number(r["current_size"]) for r in held)
    net = sum(number(r["realized_pnl"]) for r in legs) + paired
    for r in held:
        net -= remaining_basis(r)
        excess = number(r["current_size"]) - paired
        if excess:
            if (
                r.get("current_price") is None
                or not 0 <= number(r["current_price"]) <= 1
            ):
                return None
            net += excess * number(r["current_price"])
    units = round(net * PNL_SCALE)
    if units >= 0:
        return None
    _, _, trigger = min(triggers)
    return units, {
        "outcome": trigger["outcome"],
        "entry": float(trigger["avg_price"]),
        "mark": float(trigger["current_price"]),
    }


HOLDING = (
    "proxy_wallet",
    "condition_id",
    "outcome_index",
    "opposite_token_id",
    "first_entry_at",
    "last_event_at",
    "total_size",
    "current_size",
    "entry_fees_usdc",
)
BOOKED = ("avg_price", "entry_cost_usdc", "total_cost_usdc", "realized_pnl")


def same_accounting(active, closed):
    """Do both provider views describe one holding at the same moment?

    The closed view may count the entry fee as cost, and once the market has
    paid it may book the result of the shares still held. Nothing else may
    differ. The average price follows from the cost.
    """
    if any(active.get(k) != closed.get(k) for k in HOLDING):
        return False
    if all(active.get(k) == closed.get(k) for k in BOOKED):
        return True
    if any(
        row.get(k) is None
        for row in (active, closed)
        for k in ("entry_cost_usdc", "entry_fees_usdc", "total_cost_usdc", "realized_pnl")
    ):
        return False
    rounding = 3 * QUANTUM
    fee = number(active["entry_fees_usdc"])
    cost = number(closed["entry_cost_usdc"]) - number(active["entry_cost_usdc"])
    if min(abs(cost), abs(cost - fee)) > rounding:
        return False
    booked = number(closed["realized_pnl"]) - number(active["realized_pnl"])
    if abs(booked) <= rounding:
        return True
    price = active.get("current_price")
    if (
        active["status"] != "REDEEMABLE"
        or price is None
        or number(price) not in (0, Decimal("0.5"), 1)
    ):
        return False
    result = number(active["current_size"]) * number(price) - remaining_basis(active)
    return abs(booked - result) <= rounding


def reconcile_positions(rows):
    """Count one holding when both provider views report the same accounting."""
    tokens = {}
    for row in rows:
        token = row["token_id"]
        previous = tokens.get(token)
        if previous is None or previous == row:
            tokens[token] = row
            continue
        active, closed = (
            (previous, row) if row["status"] == "CLOSED" else (row, previous)
        )
        if (
            closed["status"] != "CLOSED"
            or active["status"] not in {"OPEN", "REDEEMABLE"}
            or not same_accounting(active, closed)
        ):
            raise ValueError(
                "Position moved between lifecycle views; retry next refresh"
            )
        # The closed view reports realized returns even when shares remain, and
        # books their payout late or not at all. The active view carries the
        # mark and remaining basis for those same shares.
        tokens[token] = active if number(active["current_size"]) > 0 else closed
    return tokens.values()


def belongs_to_period(legs, sizes, begin, purchases):
    # Callers have already reconciled lifetime sizes to every provider leg.
    return begin is not None and all(
        number(r["first_entry_at"]) >= int(begin)
        and purchases.get((r["condition_id"], r["token_id"]), 0)
        == sizes[(r["condition_id"], r["token_id"])]
        for r in legs
    )


def is_material_holding(row):
    size = number(row["current_size"])
    if size < DUST:
        return False
    if (
        row["status"] == "CLOSED"
        and row.get("current_value") is not None
        and number(row["current_value"]) < DUST
    ):
        return False
    return True


def _position_summary(
    legs, settlement=None, *, include_mark=False, current_only=False
):
    summary = []
    for row in legs:
        outcome = row.get("outcome")
        if not isinstance(outcome, str) or not outcome.strip():
            continue
        size_field = "current_size" if current_only else "total_size"
        item = {
            "outcome": outcome.strip(),
            "shares": round(float(number(row[size_field])), 2),
        }
        if row.get("avg_price") is not None:
            item["entry"] = round(float(number(row["avg_price"])), 4)
        if not current_only:
            leg_pnl = number(row["realized_pnl"])
            if settlement is not None:
                payout = settlement.payouts.get(row["token_id"])
                if payout is not None:
                    item["payout"] = round(float(payout), 4)
                    if row["status"] != "CLOSED" and number(row["current_size"]) > 0:
                        leg_pnl += number(row["current_size"]) * payout - remaining_basis(row)
            item["pnl"] = int(round(leg_pnl * PNL_SCALE))
        if (
            include_mark
            and number(row["current_size"]) > 0
            and row.get("current_price") is not None
        ):
            item["mark"] = round(float(number(row["current_price"])), 4)
        summary.append(item)
    return summary


def build(
    rows,
    method,
    start,
    sizes,
    latest,
    now,
    *,
    history_jobs=None,
    settlements=None,
    tag=None,
    prior_periods=None,
    open_by_tag=None,
    open_positions=None,
):
    markets = collections.defaultdict(list)
    for row in reconcile_positions(rows):
        if number(row["current_size"]) < 0 or number(row["total_size"]) <= 0:
            raise ValueError("Unexpected position quantity")
        if row["status"] not in {"CLOSED", "OPEN", "REDEEMABLE"}:
            raise ValueError("Unknown position lifecycle")
        markets[row["condition_id"]].append(row)
    deals, provisional = [], []
    for legs in markets.values():
        is_bot = all(matched(r, sizes) for r in legs)
        is_latest = is_bot and belongs_to_period(legs, sizes, start, latest)
        release = tag if is_latest else None
        if is_bot and not is_latest:
            for name, (begin, buys) in (prior_periods or {}).items():
                if belongs_to_period(legs, sizes, begin, buys):
                    release = name
                    break
        settlement = (settlements or {}).get(legs[0]["condition_id"])
        if settlement and (
            settlement.closed > now
            or any(r["token_id"] not in settlement.payouts for r in legs)
        ):
            raise ValueError("Settlement identity or chronology mismatch")
        marked = None
        material = any(is_material_holding(r) for r in legs)
        legs.sort(key=lambda row: (row["outcome_index"], row["token_id"]))
        last = max(int(r["last_event_at"]) for r in legs)
        if any(
            not 0 < int(r["first_entry_at"]) <= int(r["last_event_at"]) <= now + 60
            for r in legs
        ):
            raise ValueError("Position chronology mismatch")
        title = legs[0]["title"]
        if not isinstance(title, str) or not title.strip() or len(title) > 1000:
            raise ValueError("Market title unavailable")
        if not settlement and material:
            marked = price_rule_loss(legs)
            if marked is None:
                if release and open_by_tag is not None:
                    open_by_tag[release] += 1
                if open_positions is not None:
                    held_legs = [r for r in legs if is_material_holding(r)]
                    closed_legs = [r for r in legs if not is_material_holding(r)]
                    realized_pnl = int(
                        round(sum(number(r["realized_pnl"]) for r in legs) * PNL_SCALE)
                    )
                    open_entry = {
                        "market": title,
                        "opened": min(int(r["first_entry_at"]) for r in legs),
                        "updated": last,
                        "verified": is_bot,
                        "method": is_latest,
                        "positions": _position_summary(
                            held_legs, include_mark=True, current_only=True
                        ),
                    }
                    if realized_pnl:
                        open_entry["realizedPnl"] = realized_pnl
                    valued_legs = [
                        r
                        for r in held_legs
                        if r.get("current_price") is not None
                        and r.get("total_cost_usdc") is not None
                    ]
                    if valued_legs:
                        unrealized = sum(
                            number(r["current_size"]) * number(r["current_price"])
                            - remaining_basis(r)
                            for r in valued_legs
                        )
                        open_entry["unrealizedPnl"] = int(round(unrealized * PNL_SCALE))
                    if closed_legs:
                        closed_summary = _position_summary(closed_legs)
                        if closed_summary:
                            open_entry["closedPositions"] = closed_summary
                    if release:
                        open_entry["releaseTag"] = release
                    open_positions.append(open_entry)
                continue
        pnl = sum(number(r["realized_pnl"]) for r in legs) * PNL_SCALE
        if pnl != pnl.to_integral_value():
            raise ValueError("Provider P&L precision changed")
        if settlement:
            # CLOSED legs already include their final result, even if a residual token still exists.
            additional = sum(
                number(r["current_size"]) * settlement.payouts[r["token_id"]]
                - remaining_basis(r)
                for r in legs
                if r["status"] != "CLOSED" and number(r["current_size"]) > 0
            )
            pnl += round(additional * PNL_SCALE)
            if material:
                last = max(last, settlement.closed)
        # Only these public market/result fields cross the publication boundary.
        deal = dict(
            market=title,
            closed=last,
            pnl=int(pnl),
            legs=len(legs),
            method=is_latest,
            verified=is_bot,
            dust=not material and any(number(r["current_size"]) > 0 for r in legs),
        )
        positions = _position_summary(
            legs, settlement=settlement, include_mark=bool(marked)
        )
        if positions:
            deal["positions"] = positions
        if release:
            deal["releaseTag"] = release
        if settlement and material:
            deal["settled"] = True
        if marked:
            if last > now:
                raise ValueError("Price observation predates the position")
            del deal["closed"]
            deal.update(markedAt=int(now), pnl=marked[0], priceRule=marked[1])
            provisional.append(deal)
        else:
            deals.append(deal)
        if history_jobs is not None:
            history_jobs.append((legs, deal, settlement))
    deals.sort(key=lambda r: (-r["closed"], r["market"], r["pnl"]))
    provisional.sort(key=lambda r: (r["market"], r["pnl"]))
    return dict(
        version=1,
        checked=int(now),
        method=method,
        methodSince=int(start) if start is not None else None,
        currency="USD",
        unit=PNL_SCALE,
        dustShares=str(DUST),
        deals=deals,
        provisional=provisional,
    )


def claim(sizes, bought):
    """Add one worker's matched purchases. No two workers can own one token."""
    if sizes.keys() & bought.keys():
        raise ValueError("Purchase claimed by another worker")
    sizes.update(bought)


def primary_scope(version_meta, order):
    """The headline is the newest live worker with a purchase, else the newest."""
    dated = [name for name in order if version_meta[name]["since"] is not None]
    return max(
        dated or order,
        key=lambda name: (
            version_meta[name]["live"],
            version_meta[name]["since"] or 0,
            version_meta[name]["order"],
        ),
    )


def snapshot(ledger, repository, gh, *, price_cache=None):
    if __package__:
        from .bankroll_flows import FundingHistoryUnavailable, funding_for_period
        from .deal_history import activity_by_market, populate
        from .opening_equity import attach_opening_equity
    else:
        from bankroll_flows import FundingHistoryUnavailable, funding_for_period
        from deal_history import activity_by_market, populate
        from opening_equity import attach_opening_equity
    source_path = Path(__file__).resolve().parents[1] / ".local" / "release-source.txt"
    checkout = (
        source_path.read_text(encoding="utf-8").strip()
        if source_path.is_file()
        else None
    )
    tags = release_tags(repository, gh, checkout)
    rolling = list(tags)

    def includes(base, head):
        return includes_commit(base, head, repository, gh, checkout)

    wallet, sizes, periods, purchases = period_entries(ledger, rolling, includes)
    tennis_source = source_path.with_name("tennis-source.txt")
    if tennis_source.is_file():
        if not any(name == TENNIS_TAG for name, _ in rolling):
            raise ValueError("Configured Challenger tag unavailable")
        tennis_dir = Path(tennis_source.read_text(encoding="utf-8").strip())
        tennis_sizes, tennis_periods, tennis_buys = tennis_entries(
            tennis_dir, wallet, rolling, includes
        )
        sizes.update(tennis_sizes)
        for name, boundary in tennis_periods.items():
            if name not in periods or boundary[0] < periods[name][0]:
                periods[name] = boundary
            purchases.setdefault(name, collections.Counter()).update(tennis_buys[name])
    rows = fetch_positions(wallet, "CLOSED") + fetch_positions(wallet, "OPEN")
    if not rows:
        raise ValueError("Trading account history unavailable")
    now = int(time.time())
    max_event = max(int(r["last_event_at"]) for r in rows)
    if now < max_event <= now + 60:
        now = max_event

    oddsbot = None
    oddsbot_source = source_path.with_name("oddsbot-source.txt")
    if oddsbot_source.is_file():
        oddsbot_dir = Path(oddsbot_source.read_text(encoding="utf-8").strip())
        oddsbot = oddsbot_entries(oddsbot_dir, wallet, rows, now=now)
        claim(sizes, oddsbot.sizes)
        periods[ODDSBOT_TAG] = (oddsbot.since, oddsbot.family)
        purchases.setdefault(ODDSBOT_TAG, collections.Counter()).update(
            oddsbot.purchases[ODDSBOT_TAG]
        )

    btc = None
    btc_source = source_path.with_name("at120-source.txt")
    if btc_source.is_file():
        btc_dir = Path(btc_source.read_text(encoding="utf-8").strip())
        btc = at120_entries(btc_dir, wallet, reconcile_positions(rows), now=now)
        claim(sizes, btc.sizes)
        periods[BTC_TAG] = (btc.since, "5-minute markets")
        if btc.two_since is not None:
            periods[TWO_TAG] = (btc.two_since, "5-minute BTC · Compounding")
        purchases.update(btc.purchases)

    desks = []
    desk_source = source_path.with_name("desk-source.txt")
    if desk_source.is_file():
        desk_dir = Path(desk_source.read_text(encoding="utf-8").strip())
        for name in exported_bots(desk_dir):
            desk = desk_entries(
                desk_dir / name, name, wallet, reconcile_positions(rows), now=now
            )
            claim(sizes, desk.sizes)
            periods[desk.tag] = (desk.begin, desk.family)
            purchases[desk.tag] = desk.sizes
            desks.append(desk)

    version_meta = {}
    for order, (name, sha) in enumerate(rolling):
        since = int(periods[name][0]) if name in periods else None
        family = (
            "Challenger tennis"
            if name == TENNIS_TAG
            else method_label(periods[name][1])
            if name in periods
            else "Tagged release"
        )
        version_meta[name] = {
            "since": since,
            "family": family,
            "live": False,
            "commit": sha,
            "order": order,
        }
    if oddsbot is not None:
        version_meta[ODDSBOT_TAG] = {
            "since": int(oddsbot.since),
            "family": oddsbot.family,
            "live": oddsbot.live,
            "commit": oddsbot.commit,
            "order": len(rolling),
        }
    if btc is not None:
        for offset, name in enumerate((BTC_TAG, TWO_TAG), start=1):
            if name not in periods:
                continue
            since, family = periods[name]
            version_meta[name] = {
                "release": release_name(btc_dir) if name == BTC_TAG else "",
                "since": btc.first_two_market if name == TWO_TAG else since,
                "family": family,
                "live": btc.live and name == btc.tag,
                "commit": source_commit(btc_dir) if name == btc.tag else "",
                "order": len(rolling) + offset,
            }

    for offset, desk in enumerate(desks, start=3):
        version_meta[desk.tag] = {
            "label": desk.label,
            "since": desk.since,
            "family": desk.family,
            "live": desk.live,
            "commit": "",
            "order": len(rolling) + offset,
        }

    tag = primary_scope(version_meta, list(version_meta))
    commit, method = version_meta[tag]["commit"], version_meta[tag]["family"]
    start = periods[tag][0] if tag in periods else None

    cache = (
        price_cache or Path(__file__).resolve().parents[1] / ".local" / "price-cache-v1"
    )
    activity = activity_by_market(wallet)
    history_jobs = []
    open_by_tag = collections.Counter()
    open_positions = []
    result = build(
        rows,
        method,
        start,
        sizes,
        purchases.get(tag, {}),
        now,
        history_jobs=history_jobs,
        open_by_tag=open_by_tag,
        open_positions=open_positions,
        tag=tag,
        prior_periods={
            name: (begin, purchases[name])
            for name, (begin, _) in periods.items()
            if name != tag
        },
        settlements=lookup(
            rows,
            DUST,
            activity=activity,
            cache_path=cache.parent / "confirmed-settlement-v1.sqlite3",
        ),
    )
    populate(history_jobs, wallet, cache, activity=activity)
    result["deals"].sort(key=lambda r: (-r["closed"], r["market"], r["pnl"]))
    # Once BTC trading starts, a flat OddsBot book is no longer a flat
    # wallet. Its internal daily summaries exclude the other worker's P&L.
    observations = [
        point for point in (oddsbot.equity_points if oddsbot else ())
        if btc is None or point[0] < btc.since
    ]
    if btc:
        observations.extend(btc.equity_points)
    attach_opening_equity(
        ledger,
        wallet,
        result["deals"],
        cache.parent / "verified-opening-equity-v1.json",
        extra_observations=observations,
    )
    # Only publish transfers that could affect a selectable closed-deal period.
    beginnings = [
        row["history"]["openingEquity"]["at"]
        for row in result["deals"]
        if "openingEquity" in row["history"]
    ]
    if beginnings:
        first = min(beginnings)
        last = max(row["closed"] for row in result["deals"])
        try:
            flows = funding_for_period(
                wallet,
                result["checked"],
                last,
                cache.parent / "verified-funding-v1.sqlite3",
            )
        except FundingHistoryUnavailable:
            # A missing transfer history makes annualization unavailable. Other
            # verified financial results can still be published on schedule.
            result["externalFlows"] = None
        else:
            result["externalFlows"] = [
                flow for flow in flows if first < flow["at"] <= last
            ]
    deal_counts = collections.Counter(
        row["releaseTag"]
        for row in result["deals"] + result["provisional"]
        if row.get("releaseTag")
    )
    ordered_scopes = sorted(
        (
            (name, meta)
            for name, meta in version_meta.items()
            if name == tag
            or meta["live"]
            # The strategy selector can precede the first confirmed purchase.
            # Keep its badge off when the worker reports a problem.
            or (name == TWO_TAG and btc is not None and btc.two_detected)
            or open_by_tag[name] > 0
            or deal_counts[name] > 0
        ),
        key=lambda item: (item[1]["since"] or 0, item[1]["order"]),
        reverse=True,
    )
    open_positions.sort(key=lambda r: (-r["opened"], r["market"]))
    return {
        **result,
        "tag": tag,
        # The public date comes from matched markets, never process startup.
        "methodSince": version_meta[tag]["since"],
        "commit": commit or "",
        "openPositions": open_positions,
        "releaseScopes": [
            {
                "tag": name,
                "label": meta.get("label", name),
                **({"release": meta["release"]} if meta.get("release") else {}),
                "family": meta["family"],
                "since": meta["since"],
                "live": bool(meta["live"]),
                "commit": meta["commit"][:12] if meta["commit"] else "",
                "openMarkets": open_by_tag[name],
            }
            for name, meta in ordered_scopes
        ],
    }


if __name__ == "__main__":
    if __package__:
        from .public_data import public_snapshot
    else:
        from public_data import public_snapshot

    parser = argparse.ArgumentParser()
    parser.add_argument("ledger", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--tag-repo", required=True)
    parser.add_argument("--gh", default="gh")
    args = parser.parse_args()
    result = public_snapshot(snapshot(args.ledger, args.tag_repo, args.gh))
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
