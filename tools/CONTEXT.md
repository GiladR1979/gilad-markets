# Prepare public data

## Inputs

[Publisher](publish.py), [account builder](snapshot.py), [Solana](solana_snapshot.py),
[BNB](bnb_snapshot.py) and the host's read-only ledgers and local configuration.

## Process

1. Reconcile each account with its provider.
2. Use [the public projection](public_data.py) before comparison or upload.
3. Skip publication if a required reference or verification is missing.

## Outputs

[Account](../docs/deals.json), [Solana](../docs/solana.json), [BNB](../docs/bnb.json)
and [moderated comments](../docs/comments.json).

## Check

Run the [privacy tests](../tests/test_public_data.py) and verify uploaded bytes.
