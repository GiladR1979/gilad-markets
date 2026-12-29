# Prepare percentages from private records

One job: turn read-only records into the four public data files.

## Inputs

Working:
- `.local/worker-records/`, the older ledger and the public position feed

Reference:
- [Methodology](../references/methodology.md) for the rules of a result
- [Data path](../references/data-path.md) for hosts and private configuration

Do NOT load: `.local/` values into a chat or a file, old previews and caches there.

## Process

1. [`worker_records.py`](worker_records.py) refreshes the mirror.
2. Entry readers prove which bot bought what: [`snapshot.py`](snapshot.py) joins
   [`oddsbot_entries.py`](oddsbot_entries.py), [`at120_entries.py`](at120_entries.py),
   [`desk_entries.py`](desk_entries.py) and [`tennis_entries.py`](tennis_entries.py).
3. [`solana_snapshot.py`](solana_snapshot.py) and [`bnb_snapshot.py`](bnb_snapshot.py) read the chains.
4. [`public_data.py`](public_data.py) is the only way out: ratios, never amounts.
5. [`publish.py`](publish.py) uploads what changed. A feed that fails keeps its old file.

A new bot needs: an entry reader with tests, a tag in `snapshot.py`, a color and
its place in `independentTags` in [`dashboard.js`](../docs/dashboard.js), a sentence
in the data notes of the page, a paragraph in the methodology.

## Outputs

[Account](../docs/deals.json), [Solana](../docs/solana.json), [BNB](../docs/bnb.json)
and [comments](../docs/comments.json).

## Check

A run of `publish.py` with the task's arguments ends with code 0.
