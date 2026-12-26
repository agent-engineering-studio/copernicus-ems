# TerraMind fine-tuned on floods and wildfires: results

26 December 2026, on the [protocol](terramind-impactmesh-protocol.md) committed before any score.
Issue agent-engineering-studio/limen#1050. Post-event evidence only: nothing here is a forecast.

| | Verdict | When Sentinel-2 is missing (cloud) |
|---|---|---|
| Floods | **GO** | works as well |
| Wildfires | **GO**, with a usable Sentinel-2 image | **does not work: report "not observed"** |

## Scores in the primary situation

No image after the event yet. Areas pooled over the clean events, at 10 m.

| | CSI | Found (POD) | False alarms (FAR) | Better in |
|---|---|---|---|---|
| **Floods** (17 events), model | **0.632** | 0.783 | 0.234 | 12 of 17 |
| VV rule | 0.417 | 0.617 | 0.439 | |
| MNDWI rule | 0.105 | 0.317 | 0.865 | |
| **Wildfires** (21 events), model | **0.843** | 0.974 | 0.138 | 17 of 21 |
| NBR drop rule | 0.673 | 0.932 | 0.292 | |
| VH drop rule | 0.190 | 0.816 | 0.801 | |

Without the event with the largest area: floods 0.648 against 0.310, wildfires 0.823 against 0.743,
with fewer false alarms in both. All four conditions hold for each hazard.

## The other two situations

| CSI | Primary | Radar only | All four dates |
|---|---|---|---|
| Floods, model | 0.632 | 0.666 (VV rule 0.417) | 0.632 |
| Wildfires, model | 0.843 | **0.039** (VH rule 0.190) | 0.843 |

- **Floods:** Sentinel-2 adds nothing overall, so cloud is not an obstacle.
- **Wildfires:** without Sentinel-2 the model finds 4% of the burnt area. The radar rule is no way
  out either: 80% of what it marks is not burnt.
- Waiting for the image after the event brings nothing measurable.

## Checks made after the verdict

Not in the protocol, and they do not change it.

- **A rule tuned on the very events it is scored on** reaches 0.474 for floods and 0.724 for
  wildfires: still 0.16 and 0.12 below the model.
- **Same places.** A clean event is a different event, but 38 flood tiles (33 of them in EMSR848) and
  29 wildfire tiles overlap places seen in training. Without the 3 flood and 4 wildfire events
  concerned: 0.590 against 0.419, and 0.858 against 0.676.
- **Few events.** Drawing the events again 4,000 times, the gain lies between −0.03 and +0.49 for
  floods and between +0.05 and +0.24 for wildfires (95%). The flood gain is likely, not certain.

## Where it fails

Floods vary a lot from one event to the next: CSI from 0 to 0.87.

- EMSR799 (1.4 km²): the model finds none of the flood; the optical rule scores 0.57.
- EMSR802, EMSR838, EMSR844 and EMSR861: a rule beats the model.
- Of the 7 flood events under 3 km², only 2 pass a CSI of 0.5.

An empty map is therefore not proof that there was no flood.

## Cost

About 1.2 s a tile for the three situations with both hazards running together on an M-series Mac GPU
(16 minutes each), about 2 GB of memory (2.8 GB on the CPU). On 16 tiles for each hazard, CPU and GPU gave the same
pixels; the CPU took 1.5 to 1.7 times as long.

## Limits

- The events are worldwide. None of this measures Italy on its own.
- The labels are Copernicus EMS maps, not always drawn on the same day as the Sentinel image.
- That the weights saw only the published lists cannot be checked.
- Permanent water is left out of the score: in use, a map of permanent water must be removed first.

## What it allows

A specification, to be approved, for running the models on request when a report is asked for. The
answer has to be one of three: observed (with the date of the image), not observed, not run. "Not
observed" covers wildfires under cloud. No score, class or alert of Limen depends on it.

## Reproduce

```bash
python -m benchmarks.impactmesh predict DATA PUBLISHED CACHE --hazard flood --device mps
python -m benchmarks.impactmesh score DATA PUBLISHED CACHE --hazard flood
```

The checks made after the verdict came from a one-off script that is not in the repository.
