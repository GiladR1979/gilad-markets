"""Read the confirmed purchases of the hourly and temperature bots without a key."""

import collections
import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

if __package__:
    from .worker_records import exported_at
else:
    from worker_records import exported_at


# worker directory: public tag, name on the page, description
BOTS = {
    "heat": ("Temperatures", "Temperatures", "City temperature markets"),
    "far": ("HourlyCrypto", "Hourly crypto", "Hourly BTC and ETH markets"),
    "quick": ("QuickCrypto", "Quick crypto", "Hourly BTC and ETH markets"),
}
DESK_TAGS = tuple(tag for tag, _, _ in BOTS.values())
SHARE_SCALE = 1_000_000


@dataclass(frozen=True)
class DeskEntries:
    tag: str
    label: str
    family: str
    begin: int
    since: int | None
    live: bool
    sizes: collections.Counter


def exported_bots(directory):
    """The bots whose records the server already sends. A new one joins later."""
    return [name for name in BOTS if (Path(directory) / name).is_dir()]


def _live(directory, name, now):
    at = exported_at(directory, now)
    if at is None:
        return False
    try:
        status = json.loads((directory / "state/status.json").read_bytes())
        return (
            status["rule"] == name
            and status["mode"] == "live"
            and status["why"] == ""
            and status["error"] == ""
            and -60 <= at - status["at"] / 1000 <= 15 * 60
            and not any((directory / "state" / flag).exists() for flag in ("STOP", "PAUSE"))
        )
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _bought(directory):
    """Shares per token and the first start. A purchase counts once.

    When the settlement of a trade fails, the worker writes the same trade
    again with a minus sign. That takes the purchase back.
    """
    begin, seen, failed, bought = None, {}, set(), collections.Counter()
    with (directory / "state/entries.jsonl").open(encoding="utf-8") as stream:
        for line in stream:
            entry = json.loads(line)
            at = entry["t"]
            if type(at) is not int or at <= 0:
                raise ValueError("Invalid desk time")
            if entry["e"] == "begin":
                begin = at if begin is None else min(begin, at)
                continue
            if entry["e"] != "fill":
                raise ValueError("Unexpected desk entry")
            key = entry["id"], entry["trade"]
            token = entry["token"]
            try:
                atoms = Decimal(entry["sz"]) * SHARE_SCALE
            except (InvalidOperation, TypeError) as exc:
                raise ValueError("Invalid desk purchase") from exc
            if (
                not all(isinstance(v, str) and v for v in (*key, token))
                or not atoms.is_finite()
                or atoms == 0
                or atoms != int(atoms)
            ):
                raise ValueError("Invalid desk purchase")
            value = token, abs(int(atoms))
            if atoms < 0:
                if seen.get(key) != value:
                    raise ValueError("Failed desk trade without its purchase")
                if key not in failed:
                    failed.add(key)
                    bought[token] += int(atoms)
                continue
            if key in seen:
                if seen[key] != value:
                    raise ValueError("Conflicting desk purchases")
                continue
            seen[key] = value
            bought[token] += int(atoms)
    if begin is None:
        raise ValueError("Desk journal incomplete")
    return begin // 1000, bought


def desk_entries(directory, name, wallet, rows, *, now):
    """Match a bot's purchases to wallet tokens it alone has bought."""
    directory = Path(directory)
    tag, label, family = BOTS[name]
    begin, bought = _bought(directory)
    sizes, since = collections.Counter(), None
    for row in rows:
        atoms = bought.get(str(row["token_id"]))
        # The provider truncates lifetime shares to four decimal places.
        if (
            not atoms
            or row["proxy_wallet"].lower() != wallet.lower()
            or abs(Decimal(str(row["total_size"])) * SHARE_SCALE - atoms) >= 100
            or int(row["first_entry_at"]) < begin
        ):
            continue
        sizes[row["condition_id"], row["token_id"]] = atoms
        first = int(row["first_entry_at"])
        since = first if since is None else min(since, first)
    return DeskEntries(tag, label, family, begin, since, _live(directory, name, now), sizes)
