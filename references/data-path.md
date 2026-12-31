# Where the data comes from

Stable setup of the hosts. The rules of the results: [methodology](methodology.md).

| Step | Where | What |
| --- | --- | --- |
| 1 | Trading server, timer `page-copy` every 10 minutes | Reads the live workers' records and sends one small file. Source: `server/page_copy.sh` of the recorder repository. No key, order or limit goes in. |
| 2 | Relay host, folder `live/` | Holds the newest file. |
| 3 | Publisher host, scheduled task every 15 minutes | [`worker_records.py`](../tools/worker_records.py) replaces the mirror `.local/worker-records/`, then [`publish.py`](../tools/publish.py) builds and uploads. |

If step 1 or 2 fails, the older mirror stays: results still publish, live
badges go off, and the task ends with code 1. Nothing here can start, stop or
change a worker.

## Private configuration in `.local/` (never in Git)

| File | Content |
| --- | --- |
| `worker-records.json` | Relay host, file, and service names of the Solana and BNB bots |
| `oddsbot-source.txt`, `at120-source.txt` | Folders of the ETH and BTC workers in the mirror |
| `desk-source.txt` | Folder that holds `heat`, `far` and `quick` in the mirror |
| `oddsbot-launch-history.log` | Launch lines from before the move to the server; they date the first wallet balance |
| `release-source.txt` | Read-only checkout for verifying deployed commits |
| `tennis-source.txt` | Challenger data folder with `wallet.sqlite3` and launch logs |
| `solana-wallet.txt`, `bnb-wallet.txt` | Addresses of the on-chain bots |
| `solana-rpc.txt`, `bnb-rpc.txt` | Optional nodes. The BNB archive node's address contains a key |

The ledger of the older bots is an argument of the scheduled task. It is only read.
