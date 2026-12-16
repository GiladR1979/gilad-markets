# Verify public data

## Inputs

[Privacy cases](test_public_data.py), [browser feed tests](test_deal_snapshot.cjs)
and the [publisher outputs](../tools/CONTEXT.md).

## Process

From the repo root run `python -m pytest -q` and
`node --test tests/test_deal_snapshot.cjs tests/test_deal_apy.cjs tests/test_deal_performance.cjs`.

## Outputs

Pass or failure results in the test runner. Keep synthetic fixtures independent of private data.

## Check

Require both commands to exit successfully before [website verification](../docs/CONTEXT.md).
