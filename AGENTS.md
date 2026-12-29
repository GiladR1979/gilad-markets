# Gilad Markets

Public dashboard. This repository and its page are public: no balance, price,
quantity, wallet address, key or limit goes into a file, a commit or a text.

| Task | Start here |
| --- | --- |
| Change the data export, add a bot | [tools/CONTEXT.md](tools/CONTEXT.md) |
| Verify privacy and calculations | [tests/CONTEXT.md](tests/CONTEXT.md) |
| Change the public page | [docs/CONTEXT.md](docs/CONTEXT.md) |
| Look up a rule or the setup of the hosts | [references/](references/) |

Order of the work: [CONTEXT.md](CONTEXT.md).

- Structure: [ICM Architect](https://github.com/RinDig/icm-architect). The folder
  names stay: Pages serves `docs/`, the scheduled task starts `tools/publish.py`.
- The live bots are read only. Never start, stop or change one from here.
- The publisher commits data to `main` every few minutes: `git pull --rebase`
  before a push, never force.
- `.local/` holds private configuration and caches. It stays out of Git.
