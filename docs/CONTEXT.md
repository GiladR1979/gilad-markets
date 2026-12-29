# Serve the percentage performance page

One job: show the newest valid snapshots, in percent only.

## Inputs

Working:
- [Page](index.html), [styles](dashboard.css) and the scripts it loads
- Data files, written only by the [publisher](../tools/CONTEXT.md)

Reference:
- [Methodology](../references/methodology.md); the data notes in the page say the same in short

Do NOT load: the data files as a whole, they are large.

## Process

1. Change the page. Raise the `?v=` word of every changed script or style in `index.html`.
2. Keep P&L relative to the starting equity apart from the APY.
3. Show a bot's label, never its raw tag.

## Outputs

The public [dashboard](https://giladr1979.github.io/gilad-markets/).

## Check

At 390 and 1440 pixels: no script error, no sideways scrolling, every tag selectable.
