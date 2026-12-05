"""Refresh the performance snapshot and the separately moderated comment feed."""

import argparse
import base64
import json
import subprocess
import sys
from pathlib import Path

if __package__:
    from .bnb_snapshot import bnb_snapshot
    from .comments import approved_comments
    from .snapshot import snapshot
    from .solana_snapshot import solana_snapshot
else:
    from bnb_snapshot import bnb_snapshot
    from comments import approved_comments
    from snapshot import snapshot
    from solana_snapshot import solana_snapshot


PUBLIC_REPO = "repos/GiladR1979/gilad-markets"


def github(exe, endpoint, *, body=None, method="PUT"):
    command = [exe, "api", endpoint]
    if body is not None:
        command.extend(["--method", method, "--input", "-"])
    result = subprocess.run(
        command,
        capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        timeout=60,
        input=json.dumps(body).encode() if body is not None else None,
    )
    if result.returncode:
        raise RuntimeError("GitHub snapshot operation failed")
    return json.loads(result.stdout)


def snapshot_bytes(gh, metadata):
    # The contents API omits inline data once the history grows beyond 1 MiB.
    if metadata["encoding"] == "none":
        metadata = github(gh, PUBLIC_REPO + "/git/blobs/" + metadata["sha"])
    if metadata["encoding"] != "base64":
        raise ValueError("Unsupported published snapshot encoding")
    return base64.b64decode(metadata["content"])


def _comparable_snapshot(doc):
    out = {k: v for k, v in doc.items() if k != "checked"}
    if "provisional" in out:
        out["provisional"] = [
            {k: v for k, v in row.items() if k != "markedAt"}
            for row in out["provisional"]
        ]
    return out


def refresh(ledger, repository, gh):
    endpoint = PUBLIC_REPO + "/contents/docs/deals.json"
    previous = github(gh, endpoint + "?ref=main")
    old = json.loads(snapshot_bytes(gh, previous))
    new = snapshot(ledger, repository, gh)
    if new["checked"] < old["checked"]:
        raise ValueError("Publisher clock predates the published snapshot")
    changed = _comparable_snapshot(new) != _comparable_snapshot(old)
    if not changed and new["checked"] - old["checked"] < 6 * 3600:
        print("Checked. Published data is current.")
        return
    publish_json(gh, endpoint, previous, new, "Refresh closed-market performance")


def publish_json(gh, endpoint, previous, data, message):
    encoded = (
        json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
    ).encode()
    body = {
        "message": message,
        "branch": "main",
        "content": base64.b64encode(encoded).decode("ascii"),
    }
    if previous is not None:
        body["sha"] = previous["sha"]
    result = github(
        gh,
        endpoint,
        body=body,
    )
    verified = github(gh, endpoint + "?ref=" + result["commit"]["sha"])
    if snapshot_bytes(gh, verified) != encoded:
        raise ValueError("Published snapshot verification failed")
    print("Verified published snapshot " + result["commit"]["sha"][:12])


def _comparable_chain(doc):
    wallet = doc.get("wallet") or {}
    return {
        "balance": wallet.get("nativeBalance", wallet.get("solBalance")),
        "funded": wallet.get("fundedNative", wallet.get("fundedSol")),
        "externalFlows": doc.get("externalFlows"),
        "openPositions": [
            {k: v for k, v in row.items() if k not in {"markPrice", "markValueUsd", "unrealizedPnl", "returnPct"}}
            for row in (doc.get("openPositions") or [])
        ],
        "deals": doc.get("deals"),
    }


def _spot_price(doc):
    wallet = doc.get("wallet") or {}
    return float(wallet.get("nativePriceUsd", wallet.get("solPriceUsd", 0)) or 0)


def _refresh_chain_snapshot(
    gh, *, label, wallet_filename, docs_filename, builder, message, spot_threshold
):
    wallet_file = Path(__file__).resolve().parents[1] / ".local" / wallet_filename
    if not wallet_file.is_file():
        return
    wallet = wallet_file.read_text(encoding="utf-8").strip()
    if not wallet:
        return
    endpoint = PUBLIC_REPO + "/contents/docs/" + docs_filename
    previous = None
    old = None
    try:
        previous = github(gh, endpoint + "?ref=main")
        old = json.loads(snapshot_bytes(gh, previous))
    except RuntimeError:
        previous = None
        old = None
    new = builder(wallet)
    if old is not None:
        if new["checked"] < old["checked"]:
            raise ValueError(f"Publisher clock predates the published {label} snapshot")
        core_changed = _comparable_chain(new) != _comparable_chain(old)
        spot_moved = abs(_spot_price(new) - _spot_price(old)) >= spot_threshold
        if not core_changed and not spot_moved and new["checked"] - old["checked"] < 3600:
            print(f"Checked. Published {label} data is current.")
            return
    publish_json(gh, endpoint, previous, new, message)


def refresh_solana(gh):
    _refresh_chain_snapshot(
        gh,
        label="Solana",
        wallet_filename="solana-wallet.txt",
        docs_filename="solana.json",
        builder=solana_snapshot,
        message="Refresh Solana bot performance",
        spot_threshold=0.5,
    )


def refresh_bnb(gh):
    _refresh_chain_snapshot(
        gh,
        label="BNB",
        wallet_filename="bnb-wallet.txt",
        docs_filename="bnb.json",
        builder=bnb_snapshot,
        message="Refresh BNB bot performance",
        spot_threshold=2.0,
    )


def refresh_comments(gh):
    endpoint = PUBLIC_REPO + "/contents/docs/comments.json"
    previous = github(gh, endpoint + "?ref=main")

    def query(document, variables):
        response = github(
            gh,
            "graphql",
            method="POST",
            body={"query": document, "variables": variables},
        )
        if response.get("errors"):
            raise RuntimeError("GitHub could not verify comment approvals")
        return response["data"]

    comments = approved_comments(query)
    if comments != json.loads(snapshot_bytes(gh, previous)):
        publish_json(
            gh, endpoint, previous, comments, "Update moderated dashboard comments"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ledger", required=True, type=Path)
    parser.add_argument("--gh", default="gh")
    parser.add_argument("--tag-repo", required=True)
    args = parser.parse_args()
    failed = False
    try:
        refresh_comments(args.gh)
    except Exception as exc:
        print("Comment refresh failed (" + type(exc).__name__ + ").", file=sys.stderr)
        failed = True
    try:
        refresh(args.ledger, args.tag_repo, args.gh)
    except Exception as exc:
        # HTTP exceptions may contain the request URL and account identifier.
        print("Snapshot refresh failed (" + type(exc).__name__ + ").", file=sys.stderr)
        failed = True
    for name, fn in [("Solana", refresh_solana), ("BNB", refresh_bnb)]:
        try:
            fn(args.gh)
        except Exception as exc:
            print(f"{name} refresh failed (" + type(exc).__name__ + ").", file=sys.stderr)
            failed = True
    sys.exit(int(failed))
