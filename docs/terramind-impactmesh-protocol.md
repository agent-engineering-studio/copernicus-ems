# TerraMind fine-tuned on floods and wildfires: protocol

Written on 26 December 2026, **before** any score was computed. Issue
agent-engineering-studio/limen#1050. Post-event evidence only: nothing here is a forecast.

**Question.** When someone asks for a report on an event, do the published fine-tuned models map the
flood, or the burnt area, better than a simple rule on the same images?

**Models.** `ibm-esa-geospatial/TerraMind-base-Flood` (`1e4b2429`) and
`ibm-esa-geospatial/TerraMind-base-Fire` (`6eb5178a`), Apache-2.0, used as published. Nothing is
trained or tuned. Class by argmax. Inputs are normalised with the statistics of the code released with
the weights (IBM/ImpactMesh `d3855b71`); the later ones belong to a later version of the data.

**Data.** ImpactMesh-Flood (`4432601f`) and ImpactMesh-Fire (`00c67199`), `test` split, CC BY 4.0:
256 × 256 tiles at 10 m, four dates (a month before, before, event, after), Copernicus EMS labels.

## Which events count

The weights are from November 2025. The data were split again in July and August 2026, so today's
`test_holdout` holds events the weights were trained on. An event counts only if none of its tiles is
in the `train` or `val` list published with the weights (`f36ac640` and `517fe776`):

| | Clean events | Tiles | Tiles left to calibrate the rule |
|---|---|---|---|
| Floods | 17 | 838 | 2,121 |
| Wildfires | 21 | 816 | 1,980 |

These lists are what the authors published; that the weights saw nothing else cannot be checked.
Six of the eight Italian activations of the earlier test are in the published lists, old or new, so
Italy gets no separate verdict.

## Pixels

Flood labels tell permanent water from flood; the model has one water class. Permanent water is left
out of the score, for the model and the rule alike. Unlabelled pixels are left out too.

## The rule to beat

Calibrated by CSI on the tiles of the events that do not count, then frozen. The better of the two by
CSI on the clean events is the one to beat, which favours the rule.

| | Rule 1 | Rule 2 |
|---|---|---|
| Floods | VV below a threshold and not dark before | MNDWI above a threshold and lower before |
| Wildfires | NBR drop above a threshold | VH drop above a threshold |

Each has a minimum patch size, calibrated with it. Where an image has no data the rule finds nothing.

## Three situations

1. **Primary:** the image after the event is not there yet, and the event image is repeated in its
   place. This is the usual case when a report is asked for.
2. **Radar only:** as 1, without Sentinel-2, as under full cloud. Against the radar rule alone.
3. All four dates, for reference.

2 and 3 are reported and never change the verdict of 1.

## Smoke test first

16 tiles, at most 15 minutes and 8 GiB of peak memory, or stop.

## Verdict, one for each hazard

GO only if all hold in the primary situation:

1. CSI at least 0.05 higher;
2. FAR not higher;
3. a higher CSI in at least half of the events with a labelled flood or burnt area;
4. points 1 and 2 still hold without the event with the largest labelled area.

Fewer than five such events: INCONCLUSIVE. The margins do not move after the scores.
