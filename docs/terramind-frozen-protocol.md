# TerraMind Tiny, frozen, on the Italian floods: protocol

Written on 26 December 2026, **before** any score was computed. Issue
agent-engineering-studio/limen#1072. Post-event evidence only: nothing here is a forecast.

**Model.** `ibm-esa-geospatial/TerraMind-1.0-tiny`, revision `2b5ac0a3`, file SHA-256
`e56ea9eb…`, Apache-2.0. Weights stay frozen. CPU, one process, one tile at a time.

**Data.** The 40 m Sentinel-1 pairs of notebook 07 (8 activations, event and pre-event pass).
Two maps of one image are merged, "any map of the image". Every method is scored on the same
pixels: observed by a map and valid in both passes.

**Methods**

| | Features | Output |
|---|---|---|
| A | VV below a threshold, not dark before, minimum patch size (notebook 07) | pixel |
| B | VV, VH, both passes, their change, 5×5 mean and spread | pixel, ridge |
| C (**primary**) | B plus the TerraMind embedding of each pass | pixel, ridge |
| D (secondary) | the TerraMind embeddings alone | 16×16 patch, ridge |

Ridge penalty 0.01 on standardised features, not tuned. Threshold and minimum patch size are chosen
by CSI on the training activations only, on out-of-fold scores. The test is leave one activation out.

**Units.** Our images are linear `GAMMA0_ELLIPSOID`, turned to dB. The model was trained on
`S1GRD` and on terrain-corrected `S1RTC`: ours are neither, and 40 m is not its 10 m. C runs with
both inputs. If the two verdicts differ, the result is INCONCLUSIVE.

**Smoke test first.** 16 tiles, at most 15 minutes and 2 GiB of peak memory, or stop.

**Verdict**, on independent labels, C against the better of A and B by CSI. GO only if all hold:

1. CSI at least 0.05 higher;
2. FAR not higher;
3. a higher CSI in at least half of the activations with independent flood;
4. points 1 and 2 still hold without EMSR664.

Fewer than three activations with independent flood: INCONCLUSIVE. D is reported, never promoted.
