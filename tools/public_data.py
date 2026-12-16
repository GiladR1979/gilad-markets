"""The only financial representation allowed on the public dashboard."""

import re
from fractions import Fraction


UNIT = 1000  # integer ticks per percentage point, rounded before publication
METRIC = "percentOfStartingEquity"
_NUMBER = r"(?:\d+(?:[.,]\d+)*|[.,]\d+)(?:[kmbt]\b)?"
_CURRENCY = r"(?:(?:US\s*)?\$|\bUSD[CT]?|¢)"
MONEY = re.compile(
    rf"{_CURRENCY}\s*[+−-]?\s*{_NUMBER}|"
    rf"(?<![\d.,]){_NUMBER}\s*(?:{_CURRENCY}|USD[CT]?\b|dollars?\b|cents?\b)",
    re.IGNORECASE,
)


def public_text(value):
    return MONEY.sub("[target]", value).replace("$", "").replace("¢", "")


def _fields(source, keys):
    # Only explicitly selected scalar metadata can cross this boundary.
    result = {}
    for key in keys.split():
        if key not in source:
            continue
        value = source[key]
        if isinstance(value, (dict, list)):
            raise ValueError("Unexpected nested public metadata")
        result[key] = public_text(value) if isinstance(value, str) else value
    return result


def public_snapshot(private):
    """Keep ratios for the APY solver, with no published cash conversion factor."""
    if private.get("version") != 1 or private.get("unit") != 10_000:
        raise ValueError("Unexpected private snapshot format")
    observations = [
        point
        for row in private["deals"]
        if (point := row.get("history", {}).get("openingEquity"))
        and point["value"] > 0
    ]
    if not observations:
        raise ValueError("Missing verified reference equity")
    first = min(observations, key=lambda point: point["at"])
    base = first["value"]

    def relative(value):
        if type(value) is not int:
            raise ValueError("Invalid private accounting units")
        rounded = round(Fraction(value * 100 * UNIT, base))
        # Retain the outcome of tiny non-zero results in win/loss counts.
        return rounded or (1 if value > 0 else -1 if value < 0 else 0)

    def deal(row):
        result = _fields(
            row, "market opened updated closed markedAt bookedAt crashAt closeReason "
            "settled dust legs method verified releaseTag symbol name side holdSec "
            "buys sells returnPct",
        )
        for key in ("pnl", "crashPnl", "unrealizedPnl", "realizedPnl"):
            if row.get(key) is not None:
                result[key] = relative(row[key])
        for key in ("positions", "closedPositions"):
            if key in row:
                result[key] = []
                for leg in row[key]:
                    position = _fields(leg, "outcome")
                    if leg.get("payout") in (0, 1):
                        position["won"] = bool(leg["payout"])
                    result[key].append(position)
        if rule := row.get("priceRule"):
            result["priceRule"] = {
                **_fields(rule, "outcome"),
                "dropPct": round((1 - rule["mark"] / rule["entry"]) * 100, 2),
            }
        if history := row.get("history"):
            h = _fields(history, "opened mood coverage pullback")
            h["segments"] = [
                [[t, relative(value)] for t, value in segment]
                for segment in history.get("segments", [])
            ]
            if equity := history.get("openingEquity"):
                h["openingEquity"] = {"at": equity["at"], "value": relative(equity["value"])}
            result["history"] = h
        return result

    public = _fields(
        private, "checked method methodSince tag commit tagActive bot chain nativeSymbol live"
    )
    public.update(version=2, metric=METRIC, unit=UNIT, baselineAt=first["at"])
    for key in ("deals", "provisional", "openPositions"):
        if key in private:
            public[key] = [deal(row) for row in private[key]]
    flows = private.get("externalFlows")
    public["externalFlows"] = None if flows is None else [
        {"at": flow["at"], "amount": relative(flow["amount"])} for flow in flows
    ]
    if "releaseScopes" in private:
        public["releaseScopes"] = [
            _fields(scope, "tag label release family since live commit openMarkets")
            for scope in private["releaseScopes"]
        ]
    return public
