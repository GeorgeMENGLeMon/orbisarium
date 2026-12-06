# Trustworthy quantitative figures

This branch concerns figure production, not a replacement for acquisition, cleaning, statistical modeling, or an analysis skill. Let the existing analysis workflow own those tasks and the chosen deliverable; use the target host's native capabilities.

## [Understand the data first](../Visual_Authoring.zh-CN.md#先理解数据)

Verify source, version/time, row grain, population and groups, inclusion/exclusion criteria, units, denominators, and missingness. Distinguish counts, totals, means, medians, proportions, and cumulative values. Weight proportions when appropriate; do not average percentages with different denominators as if their bases were equal. Compute before plotting. Independently spot-check important values, outliers, and baselines; report consequential gaps.

Identify measured experiments, synthetic teaching data, and explicit mathematical functions. Keep reproducible data and transformations with the source. Do not infer performance from schematic strip lengths, alter values for appearance, or fabricate missing observations.

| Question | Prefer | Check |
| --- | --- | --- |
| Exact lookup or a few comparable values | Table, dot plot, or bar | Matched conditions, units, precision; bars normally start at zero |
| Time or continuous trend | Line | Correct interval/grain; disclose gaps instead of drawing an invented continuous trajectory |
| Relationship between quantities | Scatter | State each point's grain; association is not automatically causation |
| Distribution or spread | Histogram, box plot, or appropriate distribution view | Bins and sample size; a mean does not replace the distribution |
| Two-dimensional numeric matrix | Heatmap | Scale, range, order, and missing-value meaning |
| Estimate with uncertainty | Point/interval or line/band | Identify SD, SE, CI, or prediction interval; do not invent intervals |
| Difference from a baseline | Reference line with points/bars, or a diverging scale | A meaningful baseline, center, and signed direction |

## [Encoding and layout](../Visual_Authoring.zh-CN.md#编码与版面)

Categorical colors have no magnitude order. Use a perceptually ordered sequential scale for one-way intensity and a diverging scale only around a real midpoint. Avoid jet/rainbow artifacts that create spurious boundaries. Preserve source scientific figures' original colors by default; label recolored copies.

Place legends, axes, units, colorbars, and necessary provenance nearby; direct labeling may avoid repeated legend lookup. Small multiples of the same quantity share units, ranges, category order, time, and color identity, or explicitly disclose independent scales. Log axes, truncated axes, dual axes, and normalization require a reason and a clear label.

Use line styles or markers alongside color when needed to distinguish series. This does not require data markers on ordinary mechanism arrows. Check differentiation in grayscale, relevant color-vision conditions, and the final background; a palette name alone does not establish accessibility. Do not solve crowding by selectively shrinking labels or reducing numerical precision without justification.

## [Verify](../Visual_Authoring.zh-CN.md#验证)

Independently recompute important points/aggregates. Check units, rounding, total/probability constraints, uncertainty meaning, coordinate mapping, legends, and exported values. Inspect the final size for cut-off ticks, colorbars, and captions. Accept data correctness, display correctness, and the validity of conclusions separately.
