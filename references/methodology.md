# How the results are calculated

Stable rules of the export and the page. Setup of the hosts: [data path](data-path.md).

## Views and tags

The dashboard opens on the whole account. Its bot filter shows ledger-matched trades across deployments. A reporting tag starts a period when its commit or a descendant reaches a live worker. Numbered tags are tracked from `Successful8` onward. The publisher reads numbered tags from GitHub and checks deployment times against each worker's records. GitHub supplies ancestry when local Git history is unavailable.

The dashboard also tracks `ShimonTennis` (Git ref `shimonTennis`) and its untagged descendants. Both workers use the same wallet. The publisher reads the Challenger worker’s confirmed fill quantities and matches each opening decision to the commit recorded by its launcher. The earliest matching deployment starts the tennis period. An unrelated deployment on the other worker retains its own tag. The tag selector includes periods with only open positions. Their P&L enters the dashboard under the usual close or 99% loss rules.

The dashboard also incorporates `OddsBot` (the live Crypto odds v2 bot). The publisher verifies the masked wallet address from `oddsbot.log`, reads confirmed live fills from `trades.csv`, matches the startup time to the original wallet observation in the launch log and reads flat-position checkpoints from `daily_summary.csv` before BTC90 began, and reconciles them against the public position feed. On the cumulative P&L chart, bot versions from `Successful4` through `OddsBot` appear as interactive era bands and clickable tags, and zoomed timeframes (`1D`–`30D`) can be dragged left and right or scrubbed across account history while preserving active version tags and dynamic APY/outcome stats.

## Standing bids: Temperatures and Hourly crypto

Two workers of one program place standing bids and hold to settlement. Tag
`Temperatures` covers markets on a city's highest temperature of a day, tag
`HourlyCrypto` covers hourly Bitcoin and Ethereum markets. The publisher adds
up each worker's confirmed partial fills per outcome token, counting each fill
once, and matches a market only if they equal the wallet's lifetime shares and
the first entry follows the worker's first start. A market that anyone else
also bought stays outside the tag. A token claimed by two workers stops the
export. A live worker appears in the tag list before its first purchase. The
headline names the newest live worker that has traded.

A trade whose settlement fails is taken back: the worker records it a second
time with a minus sign, and both lines cancel out.

Tag `QuickCrypto` covers a third worker in the hourly Bitcoin and Ethereum
markets. It buys at once, never with a standing bid, and may buy the other side
of a market it holds. The server sends the confirmed shares of each of its
orders, with later corrections included. The matching rules above apply, so a
market that both hourly workers bought into on the same side stays outside
both tags.

Their prices, sizes and limits are private, also in words on the page.

### Five-minute BTC trades

The publisher opens the BTC worker’s SQLite ledger read-only, verifies the dashboard wallet
binding and journal, and matches confirmed purchases by market, outcome token,
entry time and lifetime shares. The provider may truncate position summaries to
four decimal places. The exact fill stays in the private ledger. The public
account P&L remains the source for each result. Reclassifying a trade never
adds a second result.

Use `?tag=BTC90_2of3#performance` for the two-of-three entry filter with a
compounding target based on wallet equity and capped by risk and liquidity
limits. The host matches the strategy recorded on the original
order intent and position. Legacy trades stay in `BTC90` across settlement
and restarts. An unrecognized or conflicting strategy remains outside both
tag totals. A fresh worker heartbeat can add the selector before the first
trade. A worker reporting an error or requiring review has no live badge. The new
strategy's public start date comes from its first matched market.
Only the release name and sizing label are public, with no signal readings.

Use `?tag=BTC90&tag=BTC90_2of3#performance` for the combined BTC view or
add `&tag=OddsBot` before the fragment to include ETH. Toggle tags
on the chart or above it to combine their results. Each deal counts once.
The URL retains the selection across reloads. Entire account clears it and
All bots selects every ledger-matched deal. Each commit reference identifies the last
change within that worker's directory in its checkout on the server. The legacy
BTC filter also shows the most recent reachable `BTC90-vX.Y.Z` release. The BTC
live badge requires a recent active heartbeat without a halt or entry block.

### Live badges

A badge needs a clean status of the worker, no STOP or PAUSE, a running service
and an export not older than 45 minutes. Its status is judged at the time of
the export. The page hides all badges once a snapshot is over eight hours old.
The Solana and BNB badges follow their services on their host.

## Deals and settlement

Each row groups the outcomes held in a single market. A deal qualifies once all remaining balances fall below 0.01 shares, or when the CLOB and Gamma market records agree on final token payouts. The result starts with reported realized P&L. At settlement, each held outcome contributes its payout less its remaining cost. A fee already included in realized P&L is charged only once. When activity reconciles with the position and final payout, the publisher uses the more precise cash flows. Provider-closed legs already include their result. The snapshot is rebuilt per market, so redemption cannot add a second deal. All-time account figures include manual activity. A market receives a release tag when all its lifetime purchases match confirmed bot buys and all originating pairs opened in the same release period. The tag stays with the market through settlement. Mixed-period and unmatched markets remain available in the broader views.

The provider can list one holding in two views, still redeemable and already closed. The closed view adds the entry fee to the cost and may book the payout of the shares still held, sometimes late. While shares remain, the publisher uses the redeemable view and adds the confirmed payout itself. Both views must describe the same shares at the same time and lead to the same result. Any other difference stops the export.

The publisher reconciles wallet activity with the provider's final share balances and P&L before assigning an economic close time. A sale or merge that takes every outcome below 0.01 shares closes the market at that event. A later material purchase reopens it. If material shares remain until resolution, the close uses the verified payout time or an earlier completed redemption. Later dust disposal and redemption can update the final cash amount. The deal retains its economic `closed` time and shows the later `bookedAt` time separately. When the history cannot be reconciled, the publisher keeps the provider-based time. The publisher caches confirmed final payouts locally and rechecks unresolved markets.

## Provisional losses and the time of a loss

The dashboard also counts a provisional loss when a held outcome of at least 0.01 shares trades at 1% or less of its average entry price and the combined market P&L is negative. The calculation includes realized P&L on every leg, subtracts the remaining cost including fees, counts the full payout for paired shares, and marks excess shares at their current price. An unfilled order contributes no shares. The snapshot keeps these observations in `provisional` with a mark time. A recovery removes the observation, and a final result takes its place in `deals` on closure. The public totals, outcome counts, chart and ledger include each market once.

The ledger orders negative results by the earliest verified 99% price-loss observation. Historical replay uses the average entry, filled hedge and net market value at the time of each observation. The publisher also saves live observations in its local SQLite file so refreshes and redemption retain the first timestamp. The public `crashAt` field records this time separately from `closed` and `markedAt`. The cumulative chart books the measured crash P&L at that observation, then any difference at the economic close or latest mark. When only the crash time is known, the chart books the amount at its verified endpoint.

## Charts and portraits

Every counted deal gets an inline chart and mood portrait during the scheduled refresh. The exporter reconciles public account activity with the position, then estimates its open P&L from cash flows, holdings and historical market prices. It publishes compact samples and leaves breaks where prices are missing. For a nonnegative close with sufficient history, the largest peak-to-trough drop as a percentage of total dollars invested determines the portrait. The cutoffs are 5% and 15%. A loss always gets the crying portrait, and a nonnegative close with insufficient history gets the neutral portrait.

## APY

The APY portrait follows the matching closed deals across all ledger pages and the selected chart window. The period starts at the latest verified equity observation before the earliest selected entry and ends at the final selected close. The starting bankroll includes cash and marked positions. With no external funding during the period, the observed return divides the selected deals’ net P&L by that bankroll and compounds it over a 365-day year.

For a period with deposits or withdrawals, the portrait uses a money-weighted annual return. It solves for the rate at which the opening equity and each dated transfer would grow to the opening balance plus net transfers plus the selected deals’ P&L. The period return is the equivalent growth factor over the actual elapsed time. Trade purchases, sales and redemptions are internal activity. The publisher verifies the wallet's paginated deposit and withdrawal history and exports relative funding by timestamp within the supported deal periods. The calculation details show the funding total along with P&L. Missing funding evidence or an indeterminate rate is identified on the card.

BTC90 and OddsBot share a single bankroll. Combined views take one opening equity observation before the earliest selected entry and one final close. Concurrent activity does not add extra elapsed days or duplicate transfers. The publisher ignores the mutable OddsBot starting balance because it incorporates later funding. Once BTC90 starts, its matched order intents provide pre-entry wallet equity, including concurrent holdings at the worker’s recorded cost. A flat OddsBot book alone cannot establish wallet equity during that period. Older opening equity comes from complete wallet-matched account snapshots in the read-only bot ledger. For the first historical entry, the publisher can also use its host-local `.local/verified-opening-equity-v1.json` attestation of collateral and outcome balances from the preceding block. The public calculation uses an index of opening equity and the observation time. A selection whose opening equity cannot be verified shows the reason on the card.

## What leaves the host

Before anything is published, the exporter selects safe fields and converts values to rounded percentages of the account’s earliest verified opening equity. One percentage point equals 100,000 ticks. The conversion basis, prices, quantities, monetary market thresholds and account balances stay private. The charts and money-weighted APY use these rounded values. The host-side exporter opens SQLite read-only and reads both public position views. The publisher checks every 15 minutes, updates the snapshot when results or histories change, and refreshes its timestamp at least every six hours while the host and data services are available. GitHub Pages may take a few minutes to serve a new version.

## Solana and BNB

Both are rebuilt from confirmed on-chain history, kept in a local cache. A
trade is valued at the coin's price in its own minute. If that price is not
available, the refresh stops and the published data stays. For BNB, free public
nodes first prove that the cache is complete: the wallet's transaction count
must agree and the cached amounts and fees must add up to the live balance.
Only otherwise is the archive node asked, which has a monthly quota.

## Choice of the newest snapshot

The public dashboard checks both the deployed Pages file and the public
`main` branch for `docs/deals.json`. It uses the newest valid snapshot by
`checked` time, so a queued or failed Pages deployment cannot hide a
successfully published update when GitHub's raw file service is available.
It checks again every five minutes while visible and when the tab returns
to the foreground. Local previews use their own data only.
