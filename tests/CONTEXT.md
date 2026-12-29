# Verify calculations and public privacy

One job: prove a change before it reaches the page.

## Inputs

Working:
- The changed files of [tools](../tools/CONTEXT.md) or [docs](../docs/CONTEXT.md)

Reference:
- [Methodology](../references/methodology.md)

Do NOT load: real records. Fixtures are synthetic.

## Process

1. `python -m pytest -q` from the repository root.
2. `node --test tests/test_deal_snapshot.cjs tests/test_deal_apy.cjs tests/test_deal_performance.cjs`

## Outputs

Pass or fail in the runner. [`test_public_data.py`](test_public_data.py) also
checks the published files for private fields.

## Check

Both commands exit with code 0.
