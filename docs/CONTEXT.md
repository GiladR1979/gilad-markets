# Serve percentage performance

## Inputs

[Page](index.html), [snapshot selector](deal-snapshot.js), [account](deals.json),
[Solana](solana.json), [BNB](bnb.json) and [comments](comments.json).

## Process

1. Accept only the public percentage format for financial data.
2. Render the newest valid results, keeping relative performance and APY distinct.

## Outputs

The public [dashboard](index.html), including charts, filters and deal history.

## Check

On phone and desktop widths check the ledger, chart tooltips, APY details
and feed responses for private monetary values and horizontal overflow.
