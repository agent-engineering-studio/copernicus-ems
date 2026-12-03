# Facts for assistants

`copernicus_ems.facts` (`[geo]` extra) answers the questions an assistant is
asked, such as *"Which floods were mapped in Italy this year, and how did the
one in Emilia-Romagna evolve?"*, with small typed results computed from the
published layers, not from memory. Each function takes a `RapidMapping` and
returns a plain dict (JSON as it is), so whoever builds an assistant or a tool
server on this library turns each one into a tool with one call. The library
itself serves no tools.

```python
from copernicus_ems import RapidMapping
from copernicus_ems.facts import ANSWER_RULES, activation_summary, compare_products

async with RapidMapping() as ems:
    summary = await activation_summary(ems, "EMSR664")
    timeline = await compare_products(ems, "EMSR664", 1)
```

`ANSWER_RULES` is the text to give the model as its instructions: what the
data means and what it does not.

## The functions

| Function | Returns |
|---|---|
| `list_activations(ems, country, categories, since, until, limit)` | activations newest first: code, name, category, event time, countries |
| `activation_summary(ems, code, hazard)` | per product: type, observed time, event km², observed (AOI) km², bbox; per AOI: largest and latest delineation |
| `water_over_a_place(ems, code, place)` | for one place (a GeoJSON polygon of the caller): km² of water inside it, km² and share of it that were observed, the products used; `covered: false` when no product looked there ([details](places.md)) |
| `compare_products(ems, code, aoi_number, hazard)` | one AOI's products in time order, with the change from the previous product **of the same type** |
| `export_observed_events(ems, code, hazard, with_masks, file_format, directory)` | writes GeoJSON or GeoParquet files (events, observation masks) and returns their **paths** |
| `activation_scenes(ems, code, aoi_number, days, sensors, max_cloud_cover, min_coverage, per_product)` | per product: the images it was made from, and the open Sentinel-1/2 passes over its AOI with time gap, AOI coverage, cloud cover, download URLs ([details](scenes.md)) |

`hazard` is `flood` (default), `landslide`, `fire` or `all`. Every result
carries `coverage_start`, the day the catalogue begins: before it, no
activation means "not in this catalogue". `list_activations` also gives
`skipped`, the rows of the list with no usable event time, with the reason,
and `water_over_a_place` a `status`: `affected`, `observed_not_affected` or
`not_observed`. All functions only read
from Rapid Mapping; only `export_observed_events` writes, in
`<data directory>/exports/` unless `directory` says otherwise.

`situation_report_request(code)` is the request for a factual report built
only from these functions.

Bad arguments (a code, a date, a hazard, an AOI) raise `ValueError` saying
what was expected; `failure_message(exc)` turns those, and the failures of
Rapid Mapping, into one line to show the asker (`None` for a bug).

## Design

- **Facts, not geometry.** EMSR664 is 6,334 polygons; its
  `activation_summary` is about 4 KB of JSON. Geometry goes to files, for
  GIS tools, through `export_observed_events`.
- **Numbers are computed, never generated.** Areas are geodesic, from the
  layers (the [`geo`](ml.md) module); the model only picks the calls and
  writes the prose.
- **The semantics travel with the data.** `ANSWER_RULES` says what the data
  means: outside the AOIs is *unknown*, not dry; `observed_time` is when the
  water was seen; products of one AOI are not summed; a grading map (`GRA`)
  after a delineation (`DEL`) is not the flood receding, so changes are only
  computed within one product type.
- **Cached**: layers are read from the data directory after the first
  call, as everywhere else in the library.

## The agent skill

[`skills/copernicus-ems/SKILL.md`](https://github.com/agent-engineering-studio/copernicus-ems/blob/main/skills/copernicus-ems/SKILL.md)
teaches an agent the library: setup, recipes, the rules that fail quietly
(the AOI is not the event, outside the mask is unknown, `Storm` holds
floods too, monitoring products are not added up) and how to report
numbers. For Claude Code, copy the folder into `~/.claude/skills/`.

## Example

On EMSR664 (Emilia-Romagna, May 2023), `compare_products(ems, "EMSR664", 1)`:

| Product | Type | Observed | Event km² | Change |
|---|---|---|---|---|
| AOI01_DEL_PRODUCT | DEL | 17 May 16:56 | 87.92 | — |
| AOI01_DEL_MONIT01 | DEL | 18 May 16:55 | 112.06 | +24.14 |
| AOI01_DEL_MONIT02 | DEL | 20 May 05:19 | 87.69 | −24.37 |
| AOI01_DEL_MONIT03 | DEL | 21 May 16:50 | 44.74 | −42.95 |
| AOI01_GRA_PRODUCT | GRA | 22 May 10:27 | 7.70 | — |

> Contains modified Copernicus Emergency Management Service information, © European Union.
