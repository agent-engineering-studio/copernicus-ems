# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- **TerraMind fine-tuned on floods and wildfires, measured** (limen#1050):
  `benchmarks/impactmesh.py`, with the protocol and the results in `docs/`. GO on events the
  weights never saw: CSI 0.632 against 0.417 for floods, 0.843 against 0.673 for wildfires.
  Without Sentinel-2 the wildfire model does not work. Not part of the installed package.
- **TerraMind Tiny, frozen, measured** (limen#1072): `benchmarks/terramind.py`, with the
  protocol and the results in `docs/`. NO-GO: CSI 0.225 against 0.228 of the simple
  threshold, with more false alarms. Not part of the installed package.
- **Estimate for pretrained EO models** ([#32]): `docs/eo-finetuning-estimate.md`,
  the cost of a frozen TerraMind / Clay encoder on CPU against fine-tuning on a
  free or rented GPU, the licences, the risks and the verdict (frozen probe on
  CPU: GO as a measurement; fine-tuning and finer imagery: NO-GO for now). No
  model was run and nothing was bought.
- `benchmarks/frozen_probe.py`: the protocol of that measurement, fixed before
  any model is downloaded: an `Embedder` protocol, a stub encoder,
  leave-one-activation-out ridge probe scored inside the observation mask with
  independent labels apart, and the `gate` against notebook 07's CSI 0.228.
  Offline tests on synthetic chips; not part of the installed package.

## [0.14.0] - 2026-12-03

The library now stands on [limen-common](https://github.com/agent-engineering-studio/limen-common),
the building blocks every Limen library shares; observed events are read for
every hazard, not only floods; and what the catalogue leaves out is said.

### Added

- **Observed events for every hazard** ([#50]): `hazard_filter` and
  `HAZARD_FILTERS` (`flood`, `landslide`, `fire`, `all`), `WILDFIRE_EVENT_TYPE`
  (`8-Wildfire`, the burnt areas) and the `Hazard` type, in
  `copernicus_ems.events`. `copernicus_ems.truth.observed_events(..., hazard=)`,
  and `hazard=` on `activation_truth` and `fetch_activation_truth`: the
  landslide or burnt-area polygons with **the same observation masks** as
  floods, so a landslide or fire forecast can be scored on observed positives
  and observed negatives. `ObservedEvent` (with `hazard`), and
  `ActivationTruth.hazard` and `.events`. The facts' `hazard` takes `fire`.
- **What was skipped, and where the catalogue begins** ([#51]):
  `SkippedActivation`, the rows of the list with no usable `eventTime` and the
  reason (`ActivationsPage.skipped`); `Catalogue`, `fetch_catalogue`,
  `RapidMapping.catalogue()` and `read_catalogue` (the saved copy);
  `COVERAGE_START` (24 March 2023, the activation of EMSR656, the first the
  public API lists) and `Catalogue.coverage_start`. Events can be older than
  the catalogue: it begins with the activations.
- **Three answers for a place and a time** ([#51]):
  `copernicus_ems.places.place_answer` gives `affected`,
  `observed_not_affected` or `not_observed`, with the reason, the activations
  it rests on, the coverage start and the skipped rows (`PlaceAnswer`,
  `PlaceStatus`, `place_status`); `PlaceWater.status` and `.hazard`;
  `since`, `until` and `hazard` on `water_over_place`, `hazard` on
  `saved_events` and `place_water`.
- Every result of `copernicus_ems.facts` carries `coverage_start`;
  `list_activations` also `skipped`, `water_over_a_place` also `status`.
  `ANSWER_RULES` say what the three statuses, the coverage start and the
  skipped rows mean.
- `retry_policy()` and `RetryTransport(policy=...)`, `RetryTransport.policy`.

### Changed

- The library depends on `limen-common[http]>=0.1.1` ([#52]).
- **A 500 is now retried**, as by every Limen library (it was 429, 502, 503
  and 504): `RetryTransport` and `init` use
  `limen_common.http.RetryPolicy`. A `Retry-After` in seconds is now
  honoured, and no wait is longer than 30 s. The waits still start at 2 s.
- `default_directory()` follows `limen_common.data_dir` for the variables:
  `COPERNICUS_EMS_DATA_DIR` (now the name every Limen library gives its own
  folder), then `DATA_ROOT`. Without either it is still the user cache, not
  `./data/copernicus-ems`, so a folder already filled keeps being read.
- `ProductSummary.bbox` is a `limen_common.BBox` (west, south, east, north):
  still a 4-tuple, so nothing that unpacked or indexed it changes.
- `facts.HAZARDS` is `events.HAZARD_FILTERS`; `facts.Hazard` is
  `events.Hazard`. A hazard that is not known raises `ValueError` naming the
  one given.
- A feature with no area (a point, a line) is no longer a polygon of the
  truth set: it is not an extent. None of the published layers has one.

### Deprecated

- `ObservedFlood` is an alias of `ObservedEvent`, kept for one minor
  release. `ActivationTruth.floods` stays (it holds the polygons of
  `ActivationTruth.hazard`, floods by default); `.events` is the same list
  under a name that fits every hazard.

[#50]: https://github.com/agent-engineering-studio/copernicus-ems/issues/50
[#51]: https://github.com/agent-engineering-studio/copernicus-ems/issues/51
[#52]: https://github.com/agent-engineering-studio/copernicus-ems/issues/52
[#32]: https://github.com/agent-engineering-studio/copernicus-ems/issues/32

## [0.13.0] - 2026-11-29

The library handles data only: a tool server for assistants lives in another
package and calls the functions below, one call per tool.

### Removed

- **The MCP server**: `copernicus_ems.mcp_server`, the `copernicus-ems-mcp`
  console script, the `copernicus-ems mcp` command, the `mcp` extra (and the
  `mcp` dependency), the `mcp` service and profile of `compose.yaml`, the
  `COPERNICUS_EMS_MCP_*` variables, the MCP page of the documentation and the
  «Per gli agenti AI» panel of the demo. `make up` now starts the demo only.

### Added

- `copernicus_ems.facts` (`[geo]` extra): what the server's tools did, as
  typed public functions returning plain dicts: `list_activations`,
  `activation_summary`, `water_over_a_place`, `compare_products`,
  `export_observed_events`, `activation_scenes` (the former `find_scenes`
  tool; the name `find_scenes` stays the one of `copernicus_ems.scenes`),
  `situation_report_request` (the former prompt), and the helpers
  `activation_code`, `parse_day`, `hazard_events`, `failure_message` (the
  error messages the tools gave), `activation_row`, `product_row`,
  `aoi_rows`. Bad arguments raise `ValueError`.
- `ANSWER_RULES`: the server's instructions, the rules for whoever words
  answers from the data, for whoever builds an assistant or a tool server on
  these functions. Also `ATTRIBUTION`, `NOT_COVERED`, `SCENES_NOTE`,
  `HAZARDS`. The main names are importable from `copernicus_ems` too, on
  first use.

## [0.12.0] - 2026-11-28

### Changed

- **One rule for the verdict of a product: the newest pair**
  (`copernicus_ems.reports.newest_pair`, the rule of `collect_reports`).
  `describe` and the demo used another one: the 40 m file first, then the
  newest. What `describe` now answers differently: a product with a 40 m
  report "coherent" and a newer 10 m report "to check" was counted among the
  maps the radar confirms; it is now counted among the maps to check, as the
  newest report says. With one pair per product, or with only 40 m pairs,
  nothing changes. In the demo the verdict, the areas and the polygons of a
  product now come from the same pair: the numbers of an older agreement are
  no longer shown beside a newer verdict.
- **The MCP server listens on port 8769 by default**, no longer 8768, which
  is the port of `egms-client`. It applies to `copernicus-ems-mcp
  --transport streamable-http`, to `copernicus-ems mcp` and to the `mcp`
  service of `compose.yaml` (it was published on 8770). A client configured
  with `http://127.0.0.1:8768/mcp` or `:8770/mcp` must move to
  `http://127.0.0.1:8769/mcp`, or set `COPERNICUS_EMS_MCP_PORT`.
- **The demo is on port 3009 by default**, no longer 3000
  (`COPERNICUS_EMS_PORT`), so that it runs beside the demos of the sister
  libraries.
- `read_quality` and `read_agreement` raise `ValueError` for a file that is
  JSON but not an object; `collect_reports` skips it with a note.

### Added

- `copernicus_ems.places` (`[geo]` extra): the water each activation observed
  over one place, a municipality or any polygon of the caller.
  `water_over_place(place, directory)` reads the saved copy;
  `place_water(place, activation, events)` is the pure function. A
  `PlaceWater` keeps apart the part of the place that was observed
  (`observed_km2`, `observed_share`), the water in it (`water_km2`) and what
  nobody looked at; monitoring products are listed, not added. Over Faenza:
  EMSR664, 12.26 km² of water with the whole territory observed; EMSR659,
  0.40 km² with 7 % observed. See the "Water over a place" page.
- MCP tool `water_over_place(code, place)`.
- The demo's plain page has a panel "the water observed over our territory"
  (`/api/place`), with the boundary on the map. `COPERNICUS_EMS_PLACE_GEOJSON`
  and `COPERNICUS_EMS_PLACE` set the place; the default is Faenza.
- `copernicus_ems.reports.activation_reports(directory, code)` and
  `newest_pair(files)`.
- `benchmarks/`, run in CI and by `make bench`: the 24 Italian maps with the
  verdict each must get (trusting every map is right on 13 of 24), and what
  the checks of `describe` do with 15 hand-written answers (11 of 13 planted
  faults caught; two swapped figures are not, and the set says so).
- `llms.txt`, `llms-full.txt` and the agent skill in the documentation site
  (`tools/build_llms.py`, `make docs`).
- `make help`, `docs`, `notebooks`, `lab` (JupyterLab on port 8887), `bench`.
- Tests of the repository's rules: no module imports Limen or a sister
  library, each module imports only httpx and its own extra, the notebooks
  are numbered and import names that exist.

## [0.11.0] - 2026-11-28

### Added

The Copernicus EMS logic that lived in Limen, moved here so that an
application only wires it. Geometry stays behind the `geo` extra; data goes in
and out as plain types (your geometries, your `httpx.AsyncClient`).

- `copernicus_ems.ids` (core): stable ids as strings. `product_id(product)`
  (`EMSR664-aoi01-DEL0`), `label_product_id(code, label)`, `polygon_id`,
  `polygon_product_id`, `is_monitoring`, `aoi_label`, and
  `delivered_product_ids(detail)`: the products the detail lists with at least
  one layer of any format.
- `copernicus_ems.truth` (`[geo]` extra): `fetch_activation_truth(client,
  activation)` and the pure `activation_truth(...)` give the flood polygons
  (`ObservedFlood`, one per polygon part, with its area) and the observation
  masks (`ObservationMask`) of an activation. A mask is given only where the
  observed layer was read; products never delivered, delivered without an
  observed layer, and unreadable layers are told apart (`absent_masks`,
  `read_products`, `delivered_without_event`, `errors`). Areas are geodesic,
  or planar with `area_crs=3035`.
- `copernicus_ems.reports` (core; `read_classes` needs `[geo]`): the
  `_quality.json` and `_agreement.json` files read back without numpy or
  rasterio. `read_quality`, `read_agreement`, `read_classes`, and
  `collect_reports(directory)`: one `ProductReport` per product, the most
  recent pair, with notes on what was skipped or chosen.
- `copernicus_ems.overlay` (`[geo]` extra): observed water over the caller's
  polygons, in a metric CRS. `places_hit(water, places)`: the places touched
  (municipalities or any others, as `(key, polygon)`), with km² of the union.
  `split_by_zones(water, zones, classes=...)`: the water per class of any zone
  layer, the highest class wins, and the part outside raw and filtered.
- `attribution(year)`, the sentence the CEMS licence asks for, and
  `CATALOGUE_FROM_YEAR`.
- Parity with Limen's implementation on fixed inputs
  (`tests/test_limen_parity.py`, reference written by
  `scripts/limen_parity.py` at Limen `3b0e1ee`).

## [0.10.0] - 2026-11-27

### Added

- `copernicus-ems describe CODE | --all` and `copernicus_ems.describe` (`[ai]`
  extra): a model (Claude, or any OpenAI-compatible server, or the local
  `llm` service of `compose.yaml`, `make llm`) reads the official text of an
  activation and writes `description.json`: a description in Italian and
  English, and places, rivers, events and casualties, each with its quote.
  The code checks quotes, numbers, names and forbidden words; one retry; a
  cached result. The demo shows it (`/api/activation/{code}/description`).
  See the "Descriptions" page.
- The demo in two pages: the plain page (`/`) gains a Radar column in the card
  and the radar layers on the map; `/tecnica` has the numbers, scores, Python,
  commands and MCP tools. The API reads the quality and agreement files from
  disk (`/api/activation/{code}/radar` and `/radar/map`), never fetching.
- `make radar CODE=...`: `quality --fetch` then `radar`, into the demo's data
  directory (needs CDSE credentials and PU).

## [0.9.0] - 2026-11-27

### Added

- `copernicus-ems quality CODE` and `copernicus_ems.quality` (`[ml]` extra): a
  screening of each flood map against Sentinel-1 radar, inside the observation
  mask. Verdict `coherent`, `to check` or `not assessable` (with the reason),
  and flags with their numbers (possibly partial, much unmapped water, little
  confirmed). Writes a `_quality.json` beside each pair; `--fetch` first runs
  `pairs` at 40 m; `--json` prints one object per product. Thresholds
  calibrated on the 24 Italian maps of notebook 08: 13 coherent, 3 to check,
  8 not assessable. See the "Quality check" page.
- `copernicus-ems radar CODE` and `copernicus_ems.agreement` (`[ml]` extra):
  where each flood map and the Sentinel-1 radar agree, as classes
  (`confirmed`, `map_only`, `candidate`, `radar_scattered`) inside the
  observation mask. Writes `_agreement.tif`, `_agreement.geojson` and
  `_agreement.json` beside each pair; `--json` prints one object per
  product. A screening: radar-only candidates are never ground truth. See
  the "Radar agreement" page.
- A demo, as in the other agent-engineering-studio libraries: a map of the
  Copernicus EMS emergencies in Italy that says in three steps what the
  library is for, where the satellites looked and the water they saw, with
  the Python of each number. `demo/api.py` (Starlette, the `demo` dependency
  group) over the library, `demo/web` (Next.js, Leaflet, Bootstrap Italia,
  in Italian and English). `Dockerfile` and `compose.yaml` (`api`, `web`,
  and `init`, `cli`, `python` as tools), `scripts/` and `make init`,
  `make data`, `make demo`, `make docker` (in the background), `make down`. CI builds the images
  and checks that the page answers.
- The MCP server in Docker: the `mcp` service of `compose.yaml` (profile
  `mcp`, http://127.0.0.1:8770/mcp, `COPERNICUS_EMS_MCP_DOCKER_PORT`), with
  the allowed hosts set. `make up` starts it with the demo, `make logs`
  follows them.
- «Per gli agenti AI» on the demo page: the MCP tools, whether the server is
  on, and the command that connects Claude Code to it.
- The agent skill, `skills/copernicus-ems/SKILL.md`: setup, recipes, the
  rules that fail quietly and how to report numbers.
- `publiccode.yml`, the card for the Developers Italia software catalogue,
  checked in CI by its official parser.

## [0.8.0] - 2026-11-26

### Added

- `init(directory=None, *, country="Italy", categories=("Flood", "Storm"),
  since=None, until=None, kinds=("observedEventA",), client=None, retries=3,
  concurrency=4)` -> `InitReport`, and `copernicus-ems init`: downloads once
  what working offline needs into the data directory: the activation list
  (`activations.json`), the detail of each selected activation
  (`EMSR762/detail.json`) and its layers, where `fetch_layer` and
  `RapidMapping.layer` already look. Idempotent: valid layers are skipped,
  the list and details are rewritten only when they change, every file goes
  through `.part`. A failed file is recorded in the report (`downloaded`,
  `skipped`, `failed`, `bytes`) and the rest goes on; a disk that cannot be
  written raises. Takes the caller's `httpx.AsyncClient`, and `retries=0`
  leaves retrying to the caller. `read_activations()` and `read_products()`
  read the saved list and details without the network.
- `.env.example`, with the data directory section.
- `notebooks/03_cross_validation_s1.ipynb`: the four detectors of notebook
  02 scored by leave-one-activation-out cross-validation, at 0 PU. On 130 km²
  of independent labels the VV threshold reaches CSI 0.12; change detection
  does not beat it across activations, and every detector over-predicts.
- `notebooks/04_false_alarms_s1.ipynb`: where those false alarms fall, and
  two fixes scored the same way (0 PU). Dropping pixels already dark in the
  pre-event pass and patches under 4 pixels halves the false area on
  independent labels (221 to 111 km²) and lifts CSI from 0.12 to 0.16.
- `notebooks/05_terrain_s1.ipynb`: slope and height above the local low from
  the Copernicus DEM GLO-30 (0 PU) do not reduce those false alarms further
  (CSI 0.159 to 0.154), since they lie on ground as flat as the mapped flood.
- `notebooks/06_optical_check_s2.ipynb`: those false alarms on EMSR664 against a
  Sentinel-2 pass about 29 h later (~20 PU) and ESA WorldCover. 69 % are open water,
  mostly on cropland, which is not yet proof of flood; two EMS maps of AOI01
  share 0.5 of 52.1 km², and scoring against any map of an image lifts CSI from
  0.16 to 0.23.
- `notebooks/07_conflicting_maps_s1.ipynb`: the cross-validation under three label
  rules (0 PU). Only one radar image has two maps; combining them lifts the
  independent CSI over all floods from 0.17 to 0.23 and halves the false area.

### Changed

- The data directory follows the rule shared with Limen and the other
  agent-engineering-studio libraries: `$DATA_ROOT/copernicus-ems`
  (`ENV_DATA_ROOT`, `DATA_ROOT_FOLDER`), else `~/.cache/copernicus-ems` as
  before. `COPERNICUS_EMS_DATA_DIR` still wins over `DATA_ROOT`, for
  compatibility only: it is no longer documented in `.env.example`, and new
  setups should set `DATA_ROOT`. Compose files mount
  `${DATA_ROOT:-./data}/copernicus-ems`.

## [0.7.1] - 2026-11-04

### Fixed

- `send=` failed with `httpx.DecodingError` against any server that
  compresses its answers (the real Rapid Mapping API does): the caller's
  client had already decoded the body, but its `Content-Encoding` header was
  kept, so httpx decoded it again. The encoding headers are now dropped.
  Reported by Limen; regression test with a gzip server.

## [0.7.0] - 2026-11-04

### Added

- The MCP server over **streamable HTTP**: `copernicus-ems-mcp` (new console
  script) and `copernicus-ems mcp` take `--transport stdio|streamable-http`,
  `--host`, `--port` (default 8768) and `--allowed-host` (the `Host`-header
  allowlist against DNS rebinding), each also from
  `COPERNICUS_EMS_MCP_TRANSPORT` / `_HOST` / `_PORT` / `_ALLOWED_HOSTS`; the
  endpoint is `/mcp`, and `GET /health` answers for container healthchecks.
  stdio stays the default.
- `send=` on `RapidMapping` and `SentinelHub`: an `async (httpx.Request) ->
  httpx.Response` callable that every request goes through (Rapid Mapping,
  layers, STAC, token, Process API), for applications with their own
  client and retry policy; no `RetryTransport` is installed then.
  `SendTransport`, `Send`.
- `pu_to_spend(plans, references)`: the PU `make_pair` would spend, cached
  and shared images counted once, to check a budget before sending.

## [0.6.0] - 2026-11-04

### Added

- Pre-event reference images for change detection: `plan_reference` picks
  the latest Sentinel-1 pass of the event pass's relative orbit before the
  flood began, `make_pair(..., reference=)` fetches it on the same grid and
  records it in the `_pair.json` (`"reference"`, plus `relative_orbit`).
  CLI: `pairs --reference [--reference-days N]`, priced and cached like
  the event image. `RapidMapping.search_scenes` for any time range.
- `build_dataset(..., reference=True)` / `dataset --reference`: chips with
  `VV, VH, VV_pre, VH_pre, dataMask` bands (mask = both passes have data),
  `reference_time` in `index.csv`. `Pair.reference`.
- `notebooks/02_change_detection_s1.ipynb`: the floods of notebook 01 with a
  pre-event reference each; VV threshold, change threshold and two
  classifiers compared on the same chips, independent labels apart. The
  `notebook` workflow takes the notebook to run as an input.

## [0.5.2] - 2026-11-04

### Added

- `notebooks/01_flood_segmentation_s1.ipynb`: Italian EMS floods as labels,
  Sentinel-1 from the Data Space as images, a VV threshold and a per-pixel
  classifier trained on some areas and scored on others with `evaluate`;
  ~94 PU once. The `notebook` workflow runs it on GitHub with the CDSE
  secrets and a cached data directory. Dependency group `notebooks`.

## [0.5.1] - 2026-11-04

### Fixed

- `copernicus-ems pairs` labelled every feature of a product as flooded,
  landslides and other events included (it asked `observed_events` with
  `event_types=None`): the labels now hold floods only, as documented. A
  product with no flood feature is no longer paired. The labels and the
  `_pair.json` are now always rewritten (they are local and free), so
  running `pairs` again over 0.5.0 pairs corrects them, and costs no PU:
  the Sentinel-1 images are read from the cache.

### Added

- `copernicus_ems.dataset` and `copernicus-ems dataset -o DIR`: the pairs
  already fetched become a training dataset, offline: aligned image and
  label chips (GeoTIFF), `index.csv` with the provenance of each chip,
  `dataset.json` with bands, label values, splits, statistics and credits.
  Train / val / test are assigned by area (activation + AOI), never by
  chip; label pixels without image data become `255`.

## [0.5.0] - 2026-11-04

### Added

- `copernicus_ems.sentinelhub` (extra `cdse`) and `copernicus-ems pairs`:
  Sentinel-1 backscatter (VV, VH, dataMask; calibrated, orthorectified)
  from the Sentinel Hub Process API of the Copernicus Data Space, cut to
  exactly the grid of the label raster, with the labels and a
  `_pair.json` manifest, in the data directory (a Docker volume; no
  bucket). Credentials from `CDSE_CLIENT_ID` / `CDSE_CLIENT_SECRET` or
  `CDSE_CREDENTIALS_FILE`; token reused until it expires; `estimate_pu`
  and `budget_pu` before any request; large grids tiled and mosaicked;
  answers off the asked grid refused; one image per pass and grid, shared
  by the products it serves; `--dry-run` without credentials.
- A live test of the Process API (~1 PU) when the repository has the
  `CDSE_CLIENT_ID` / `CDSE_CLIENT_SECRET` secrets.

## [0.4.0] - 2026-11-04

### Added

- GeoParquet 1.1 output (extra `parquet`: pyarrow): `copernicus-ems export
  -o x.parquet` (and `--masks`), `export_observed_events(file_format=
  "geoparquet")` in the MCP server, `export.write_geoparquet`. EMSR664:
  17.5 MB instead of 68 MB of GeoJSON; reads in GeoPandas and DuckDB.
- GeoTIFF labels (the `ml` extra now includes rasterio):
  `LabelRaster.to_geotiff` / `from_geotiff`, `Chip.save(file_format="tif")`;
  `255` is nodata, the provenance is in the tags.
- `Grid.from_transform`, to rasterize labels on a scene's grid.
- `copernicus_ems.export`: `tagged_features`, `mask_features`,
  `write_geojson`, `write_features`, shared by the CLI and the MCP server.
- Weekly contract tests against the live services (`tests/test_live.py`,
  marker `live`, `COPERNICUS_EMS_LIVE=1`); a failure opens an issue.

## [0.3.0] - 2026-11-04

### Added

- Documentation site on GitHub Pages (Zensical, API reference from
  the docstrings) with a roadmap page: improvements and AI features.
- `copernicus-ems` command (`list`, `fetch`, `export`, also
  `python -m copernicus_ems`): export tags each feature with activation,
  product, AOI and observation time, and can write the observation masks.
- `Product.aoi_extent`: the observation mask as a GeoJSON geometry;
  `wkt_to_geojson` for WKT polygons and multipolygons.
- `since=` / `until=` on `select_activations` and
  `RapidMapping.activations`, both ends included.
- `MASS_MOVEMENT_EVENT_TYPE` (`6-Mass Movement`).
- `copernicus_ems.geo` (extra `geo`: shapely, pyproj): `flooded`,
  `observed_dry`, `mask`, geodesic `area_km2`, `summary` per product.
- `copernicus_ems.ml` (extra `ml`: + numpy): tri-state label rasters
  (`rasterize`: 1 flooded, 0 dry, 255 not observed) in the AOI's UTM zone,
  mask-aware scores (`evaluate`, `evaluate_geometry`: CSI, POD, FAR, F1,
  bias; predictions outside the AOI reported, not counted) and training
  `chips`.
- `copernicus-ems mcp` (extra `mcp`): an MCP server for LLM agents, with
  the tools `list_activations`, `activation_summary`, `compare_products`
  and `export_observed_events` and the prompt `situation_report`. Tools
  return computed facts and file paths, never raw geometry; changes over
  time are only computed between products of the same type.
- `Product.images`: the satellite images a product was made from (sensor,
  type, resolution class, time), often commercial (PAZ, COSMO-SkyMed,
  RADARSAT-2, Pléiades).
- `copernicus_ems.scenes`: open Sentinel-1/2 scenes over a product's AOI
  from the Copernicus Data Space STAC catalogue (no account to search):
  `find_scenes` / `RapidMapping.scenes` nearest first with the time `gap`,
  `passes` to group slices and tiles of one pass, pure `scene_search_body`
  and `parse_scenes`.
- `geo.coverage`: the share of an AOI a scene or a pass covers.
- `copernicus-ems scenes CODE` and the MCP tool `find_scenes`.

### Changed

- `fetch_observed_events` downloads the layers of an activation in
  parallel, `concurrency=4` at a time; the order of the products is kept.

## [0.2.0] - 2026-11-03

### Added

- Layers are saved as `.geojson` and read back from disk on the next call
  (`fetch_layer`, `fetch_observed_events`: `directory=`). Files are written
  to `.part` and renamed, so a file in the cache is whole.
- `default_directory()`: `COPERNICUS_EMS_DATA_DIR` (`ENV_DATA_DIR`) if set,
  else `$XDG_CACHE_HOME/copernicus-ems` or `~/.cache/copernicus-ems`. Point
  it at a volume in Docker.
- `RapidMapping`: the same calls with a client of its own (or yours) and a
  directory; its own client retries network errors and 429/502/503/504
  (`RetryTransport`).
- `layer_path`, and `examples/italy_floods.py`.

### Changed

- `fetch_layer` and `fetch_observed_events` now write to the default
  directory when none is given.
- README rewritten, with diagrams, images and a Docker section.

## [0.1.0] - 2026-11-03

### Added

- Activations (`fetch_activations`, `parse_activations`,
  `select_activations`), following the API's pages.
- Products of an activation (`fetch_products`, `parse_detail`) with label,
  observation time, AOI extent (the observation mask) and vector layers.
- Vector layers as GeoJSON (`fetch_layer`, `parse_layer`) and observed
  events (`fetch_observed_events`, `select_features`), floods by default.
- Extracted from Limen (`src/limen/integrations/copernicus_ems/` at
  9b977bb) and relicensed under Apache-2.0 by its sole author. New: the
  layers are read as GeoJSON instead of from the ~100 MB product packages,
  which also reaches activations whose package answers 403.
