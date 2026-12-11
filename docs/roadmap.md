# Roadmap & AI

What copernicus-ems could become, and in which order. The library today
does one thing well: it turns Rapid Mapping into **trustworthy labelled
geometry** — observed flooded, observed dry, not observed, with the time
the satellite saw it. That is exactly the input most AI work on floods is
missing, so the AI features below build on it instead of beside it.

!!! info "Two rules for everything on this page"
    1. **The core stays small.** One dependency (`httpx`), typed, offline
       tests. AI and geo features arrive as **optional extras**
       (`copernicus-ems[geo]`, `[ml]`, `[ai]`) or as separate packages,
       never as new hard dependencies.
    2. **Numbers are computed, never generated.** When a language model is
       involved, it orchestrates and explains; areas, counts, dates and
       metrics come from code over the real layers.

## Where the value is

```mermaid
flowchart LR
    RM["Rapid Mapping API"] --> CORE["copernicus-ems core<br/>activations · products · layers · masks"]
    CORE --> GEO["[geo]<br/>masks as GeoJSON · GeoParquet · stats"]
    GEO --> ML["[ml]<br/>tri-state label rasters · chips<br/>Sentinel-1/2 pairing"]
    GEO --> EVAL["[ml]<br/>mask-aware metrics<br/>CSI · POD · FAR · IoU"]
    GEO --> FACTS["facts<br/>typed answers for assistants"]
    FACTS --> REP["Situation reports<br/>(LLM narrative over computed facts)"]
    ML --> FM["Fine-tune notebooks<br/>Prithvi · TerraMind · Clay"]
```

## Priorities at a glance

| # | Feature | Kind | Impact | Effort | Target |
|---|---|---|---|---|---|
| 1 | CLI (`copernicus-ems fetch / list / export`) | core | high | S | 0.3 :white_check_mark: |
| 2 | Observation masks as GeoJSON, filter by date, parallel downloads | core | high | S | 0.3 :white_check_mark: |
| 3 | `[geo]` extra: area stats, GeoParquet export | geo | high | M | 0.3 / 0.4 :white_check_mark: |
| 4 | **Mask-aware evaluation metrics** for flood models | AI | very high | M | 0.4 :white_check_mark: |
| 5 | **Tri-state label rasters** and ML chips | AI | very high | M | 0.4 :white_check_mark: |
| 6 | **Facts for assistants**: one typed call per question | AI | high | S–M | 0.5 :white_check_mark: (a tool server until 0.12) |
| 7 | **Sentinel-1/2 pairing** via Copernicus Data Space STAC | AI | very high | L | 0.3 :white_check_mark: (search; download needs an account) |
| 8 | Fine-tuning notebooks on EO foundation models | AI | medium | M | 0.6 |
| 9 | LLM situation reports from computed facts | AI | medium | M | later |
| 10 | Watch mode: new monitoring products → webhook / event | core | medium | M | later |
| 11 | Legacy activations (before 2023) | core | high | L | later |

S = days, M = one or two weeks, L = more.

---

## Foundations (0.3)

These are not AI, but every AI feature below needs them.

### Done

- **Command-line tool**: `copernicus-ems list / fetch / export`, `argparse`
  only, no new dependency; `export --masks` writes the observation masks
  too. See [Getting started](getting-started.md#from-the-command-line).
- **`Product.aoi_extent`**: the mask as a GeoJSON geometry, no shapely
  needed (`wkt_to_geojson`).
- **`activations(since=, until=)`**: a season, not the whole archive.
- **Parallel layer downloads**: `concurrency=4` by default, gentle on an
  API that already answers 502.
- **`MASS_MOVEMENT_EVENT_TYPE`** next to `FLOOD_EVENT_TYPE`.

### Still open

- **Typed features**: a `TypedDict` for the Rapid Mapping attributes
  (`event_type`, `notation`, `obj_desc`, `det_method`, `area`).
- **Burnt-area preset**: the wildfire `event_type` and notations, once
  checked on real wildfire activations (EMSR830, EMSR873).
- ~~GeoParquet output~~ for `export`: done in 0.4 (`parquet` extra).

### `[geo]` extra

With `shapely` and `pyarrow` installed:

- `observed_dry(event)` — the mask minus the flooded polygons;
- `summary(events)` — flooded km² per product, bbox, observation time;
- `to_geoparquet(...)` / `to_geopackage(...)` — one file per country,
  tagged with activation, product and `observed_time`, readable by
  GeoPandas, DuckDB and QGIS.

---

## AI features

### 1. Mask-aware evaluation metrics (0.4) — *the differentiator*

!!! success "Done"
    `copernicus_ems.ml.evaluate` / `evaluate_geometry`: see
    [Geometry & ML](ml.md#scoring-a-flood-model-only-where-someone-looked).

Every flood model (a forecast, a hazard map, a segmentation network) ends
up compared with observed extents. The common mistake is to score it on
the whole map, counting as false alarms the areas nobody observed. The
library already knows the three states; it should score with them.

```python
from copernicus_ems.ml import evaluate

scores = evaluate(prediction, events, resolution_m=20)
# scores.csi, scores.pod, scores.far, scores.iou — only inside the AOI
# scores.unobserved_predicted_km2 — reported, never counted as false alarm
```

- Input: a raster (`numpy` + transform) or polygons.
- Output: the contingency table **restricted to the observation mask**,
  per product and aggregated, with the `observed_time` each score refers
  to — so lead time is measured from when the water was seen.
- Why first: it is where [Limen](https://github.com/agent-engineering-studio/limen)
  already uses this data, the logic is small and testable offline, and no
  other open library does it.

### 2. Tri-state label rasters and ML chips (0.4)

!!! success "Done"
    `rasterize` and `chips`, saved as `.npy` with a JSON sidecar or as
    GeoTIFF (`to_geotiff`, `Chip.save(file_format="tif")`). See
    [Geometry & ML](ml.md).

Turn products into training data for segmentation models:

| Pixel value | Meaning | Source |
|---|---|---|
| `1` | flooded | inside an `observedEventA` polygon |
| `0` | dry | inside the AOI, no polygon |
| `255` | ignore | outside the AOI |

```python
from copernicus_ems.ml import rasterize, chips

label = rasterize(event, resolution_m=10, crs="EPSG:32633")
for chip in chips(label, size=512, min_flooded=0.01):
    chip.save("dataset/")  # GeoTIFF + JSON sidecar with provenance
```

The `255 = ignore` value maps directly to `ignore_index` in PyTorch losses,
so a model is never punished for "predicting water where nobody looked".
This is what makes Rapid Mapping a better label source than an AOI-only
dataset.

### 3. Facts for assistants (0.5, a library module since 0.13)

!!! success "Done"
    `copernicus_ems.facts`, with the functions below (and
    `activation_scenes`), `ANSWER_RULES` and `situation_report_request`.
    See [Facts for assistants](facts.md). The library serves no tools: a
    tool server elsewhere calls these functions, one call per tool.

Give an assistant the answers to questions such as *"Which floods were
mapped in Tuscany in 2024, and how large were they?"* from the real data.

| Function | Returns |
|---|---|
| `list_activations(country, since, until, categories)` | code, name, dates, category |
| `activation_summary(code)` | per product: label, `observed_time`, flooded km², polygon count, bbox |
| `compare_products(code, aoi)` | how the extent changed across monitoring updates |
| `export_observed_events(code, format)` | a path to a GeoJSON / GeoParquet file — **not** the polygons |

Design notes:

- The functions return **summaries and file paths**, never 6,000 raw
  polygons: an agent needs facts, not geometry dumps in its context.
- It reuses the disk cache, so repeated questions cost nothing.
- Plain typed Python (`[geo]` extra): whoever builds the tool server wraps
  each function in one line.

### 4. Sentinel-1/2 pairing

!!! success "Done: finding the scenes"
    `find_scenes`, `passes`, `geo.coverage`, `copernicus-ems scenes` and
    `facts.activation_scenes`. See [Open imagery](scenes.md). Downloading
    and reading the rasters stay with the user (Data Space account,
    rasterio).

    Found on the way: products are mostly made from commercial images
    (`Product.images`), so the open scene is a *neighbour* in time, and the
    nearest one may cover a sliver of the AOI.

Labels are only half of a dataset. For each product, find the satellite
scene it was made from (or the nearest Sentinel-1 SAR / Sentinel-2
acquisition to `observed_time` over the AOI) through the
[Copernicus Data Space](https://dataspace.copernicus.eu/) STAC API, and
emit image + label pairs.

- SAR (Sentinel-1) first: it sees through clouds, which is why most flood
  maps are made from it.
- Output as a **STAC catalogue** so the dataset is reusable by any EO
  tooling.
- Large effort and new credentials (Data Space needs an account), so it
  belongs in a separate package or the `[ml]` extra, not in the core.

### 4b. Sentinel-1 backscatter on the labels' grid

!!! success "Done"
    `copernicus-ems pairs` and `copernicus_ems.sentinelhub` (`[cdse]`
    extra): analysis-ready Sentinel-1 from the Sentinel Hub Process API of
    the Copernicus Data Space, cut to the label grid, written to the data
    directory with the labels and a manifest; PU estimated and budgeted
    before any request. See [Sentinel-1 backscatter](backscatter.md).

    Then `copernicus-ems dataset`: aligned chips, `index.csv` and
    train / val / test **by area** (no AOI in two splits), offline.

    Next with the same account: the Statistical API (water time series
    over an AOI between EMS maps, kept apart from the analysts' ground
    truth), the Copernicus DEM and a pre-event reference scene as model
    features. BYOC only for serving rasters of our own (e.g. Limen's
    forecasts) next to Sentinel-1.

### 4c. Quality check of the maps

!!! success "Done"
    `copernicus-ems quality` and `copernicus_ems.quality` (`[ml]` extra):
    each map screened against Sentinel-1 radar, with a verdict (coherent,
    to check, not assessable) and the numbers behind it, thresholds
    calibrated on the 24 Italian maps (notebook 08). See
    [Quality check](quality.md). Next, in Limen: the verdict stored with
    each product, and backtest scores reported with and without the maps
    "to check".

### 4d. Radar agreement of the maps

!!! success "Done"
    `copernicus-ems radar` and `copernicus_ems.agreement` (`[ml]` extra):
    where each map and the radar agree (confirmed, map only, candidate,
    scattered), as a raster, polygons and a report next to each pair.
    See [Radar agreement](radar.md).

### 4e. The demo in two pages

!!! success "Done"
    The plain page shows, per product, whether the radar backs the map, and
    the agreement on the map; `/tecnica` has the numbers, the Python and the
    commands. Results are read from disk, made with `make radar CODE=...`.
    See [The demo](demo.md).

### 4f. Descriptions of each activation

!!! success "Done"
    `copernicus-ems describe` and `copernicus_ems.describe` (`[ai]` extra): a
    model reads the official text and writes a checked description in Italian
    and English, and the places, rivers, events and casualties it names, each
    with its quote, as `description.json`. The demo shows it, with a line that
    says a model wrote it. See [Descriptions](describe.md).

### 5. Fine-tuning notebooks on EO foundation models (0.6)

!!! success "First notebook done"
    [`01_flood_segmentation_s1`](notebooks.md): pairs → dataset split by
    area → a VV threshold and a per-pixel classifier on CPU, scored with
    `evaluate`. The foundation-model fine-tuning (Prithvi-EO-2.0 /
    TerraMind via TerraTorch, GPU) uses the same dataset and the same
    scores: that is the next notebook.

With pairs from (4) and labels from (2), show how to fine-tune an open
Earth-observation foundation model for flood segmentation — for example
[Prithvi](https://huggingface.co/ibm-nasa-geospatial),
TerraMind or Clay — and score it with the metrics of (1). This is
documentation, not library code: a notebook in `examples/`, compared with
the Sen1Floods11 baseline. Cost, licences, risks and the gates before any
spend: [Estimate: pretrained EO models](eo-finetuning-estimate.md).

### 6. Situation reports from computed facts (later)

An LLM writes the narrative; the library supplies every number.

```mermaid
sequenceDiagram
    participant U as User
    participant A as LLM agent
    participant T as copernicus-ems tools
    U->>A: "Report on EMSR664"
    A->>T: activation_summary("EMSR664")
    T-->>A: products, km², observed_time, bbox
    A->>T: compare_products("EMSR664", "AOI01")
    T-->>A: extent per monitoring update
    A-->>U: Narrative + table, every figure from T, source credited
```

Guardrails: the report template cites each figure's tool call, always
includes the Copernicus attribution, and states the limits (delineation is
a lower bound; outside the AOI is unknown, not dry).

### The rule, and how each AI piece fits it

**The numbers come from the data. A model may explain them, never invent
them.** Each piece, and how far to trust it:

- **Facts** (`geo.summarize`, `places.water_over_place`, `describe_input.facts`):
  computed by tested code from the layers. Trust them as far as the maps: a
  lower bound, and only inside the observation mask.
- **The Sentinel-1 flood detection** (`quality.detect`, notebooks 01 to 08).
  It is a detector of darkened water, not a mapper. Against labels drawn on
  the same radar image a threshold reaches CSI 0.39; against independent
  labels every detector stays between 0.04 and 0.16, and the one used in the
  check has POD 0.31 and CSI 0.23. So it is never returned as a flood map. It
  is used for one thing: to say whether a published map and the radar tell
  the same story ("coherent", "to check", "not assessable"). Its
  `candidate` class is possible water: never truth, never a miss.
- **The quality verdict**: a screening calibrated on 24 Italian maps, with
  one known suspect. [The benchmark](benchmark.md) keeps the 24 verdicts
  fixed in CI.
- **Descriptions** (`describe`): the only place where a model writes. Every
  number, date and name must be in the facts or in the official text, checked
  in code. Measured on 15 hand-written answers: 11 of 13 planted faults
  caught, 2 of 2 faithful answers kept. Not caught: two real figures swapped
  between places.
- **Facts for assistants**: functions that return facts; `ANSWER_RULES` tells
  the model that every figure must come from one of their results.

### Proposed next, not built: a claim check

The one AI feature that would help Limen most is small. Today the check of a
description knows *which numbers exist*; it does not know *which place a
number is said of* (the two swaps above). A claim check would tie each number
of a sentence to the area named in it, and refuse "135.3 km² of water in
Faenza" when 135.3 is the figure of Lugo. Limen's reviewer has the same need
for every text it writes about a flood. It is arithmetic over the facts, with
no second model, and the two failing cases of the benchmark are already its
test. Planned for a later minor release, with plain inputs (the sentence, the
facts keyed by area) so that the sister libraries can copy it.

Sentences that name two areas take the conservative side: a number that
cannot be tied to exactly one of the areas named is answered "not checkable",
and never passes. The caller can refuse the sentence or ask for one area per
sentence. How often that happens on the faithfulness set will be recorded, so
that the cost of the rule is a number.

### Burnt areas: not now

A burnt-area preset was on this roadmap. It does not belong now: the sister
library `effis-client` already gives the perimeter of every fire EFFIS maps.
Rapid Mapping maps a fire only when someone activates it: a few per season.
A preset here would return fewer fires than EFFIS, with another method, and
invite a sum of the two. It would belong if a caller needed the *grading* of
damage that only an activation has; nobody has asked.

### What we would *not* do

| Idea | Why not |
|---|---|
| Embedding search over activations | A few hundred activations with structured fields: a filter is exact, an embedding is not. |
| An LLM to classify `Storm` vs `Flood` | `event_type` on the features already answers it, deterministically. |
| "Filling in" floods outside the AOI with a model | It would turn *unknown* into *invented* — the opposite of what the observation mask is for. Fine as research, never as data the library returns. |
| Generating geometry with an LLM | Geometry comes from analysts and satellites; models only consume it. |

---

## Operations and quality

- :white_check_mark: **Contract tests against the live API**, weekly in CI
  (`.github/workflows/live.yml`, `tests/test_live.py`): the fields the
  parser reads, the activation list, the EMSR762 layer against its
  fixture, the Sentinel catalogue. A failure opens an issue labelled
  `live-api`.
- **Watch mode**: poll active activations, emit an event (webhook, file,
  notification) when a new monitoring product appears.
- **Property-based tests** (Hypothesis) for the parsers.
- **Documentation**: this site, built from `docs/` and the docstrings on
  every push to `main`.

## Contributing

Each row of the priority table can become an issue. Items 1–2 are good
first contributions; 4 and 5 are the most valuable for the ML community.
See [CONTRIBUTING.md](https://github.com/agent-engineering-studio/copernicus-ems/blob/main/CONTRIBUTING.md).
