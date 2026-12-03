"""Facts of the data, shaped for an assistant: small, typed answers, never raw geometry.

Needs the ``geo`` extra (``pip install 'copernicus-ems[geo]'``; GeoParquet
exports need ``parquet`` too). Every function takes a :class:`RapidMapping`
and returns a plain ``TypedDict`` (JSON as it is), so whoever builds an
assistant or a tool server on this library turns each one into a tool with
one call:

    async with RapidMapping() as ems:
        await activation_summary(ems, "EMSR664")

An activation can hold thousands of polygons, which help no model reason:
these functions answer with **facts and file paths**. Every number is
computed here, from the published layers; a model only chooses the calls and
writes the prose, following :data:`ANSWER_RULES`. Layers are cached on disk
as everywhere else in the library, so repeated questions cost nothing.

Bad arguments (a code, a date, a hazard, an AOI) raise :class:`ValueError`
saying what was expected; :func:`failure_message` turns those and the
failures of the service into one line to show the asker.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, TypedDict

import httpx

from copernicus_ems.catalogue import COVERAGE_START, Activation, select_activations
from copernicus_ems.client import ProductEvents, RapidMapping
from copernicus_ems.errors import EmsError
from copernicus_ems.events import HAZARD_FILTERS, hazard_filter
from copernicus_ems.events import Hazard as Hazard  # re-exported: facts.Hazard since 0.13
from copernicus_ems.export import mask_features, tagged_features, write_features
from copernicus_ems.geo import ProductSummary, area_km2, coverage, summarize
from copernicus_ems.places import CAVEAT, PlaceStatus, place_geometry, place_water
from copernicus_ems.scenes import SENTINEL_1_GRD, SENTINEL_2_L2A, passes

#: The open satellites :func:`activation_scenes` searches.
Sensor = Literal["sentinel-1", "sentinel-2"]

#: The sentence every answer built on these facts ends with (the CEMS licence).
ATTRIBUTION = (
    "Contains modified Copernicus Emergency Management Service information, © European Union."
)

ANSWER_RULES = f"""\
Copernicus EMS Rapid Mapping: satellite maps of disasters (floods, fires,
landslides, earthquakes) published within hours. The catalogue begins on
coverage_start ({COVERAGE_START.isoformat()}): before it, no activation means
"not in this catalogue", never "nothing happened".

How to read the data:
- An activation (code EMSR123) has areas of interest (AOI). Each AOI has
  products: a first map (DEL_PRODUCT, GRA_PRODUCT, FEP_PRODUCT), then
  monitoring updates (DEL_MONIT01, 02, ...).
- Inside an AOI, a mapped polygon is observed flooded; the rest of the AOI
  is observed dry. Outside every AOI nothing was observed: say "unknown",
  never "dry".
- observed_time is when the satellite saw the event; event_time is when the
  event started. Use observed_time for "when was the water there".
- Products of the same AOI are successive views of one place: do not add up
  their areas. Different AOIs are different places.
- Product types are not interchangeable. DEL (delineation) maps the event
  extent; its monitoring updates (DEL_MONIT01, 02, ...) show how it
  evolved. GRA (grading) assesses damage and FEP is a first estimate: their
  mapped area is not a later state of the flood. Track evolution within one
  type only (compare_products gives change_km2 against the previous product
  of the same type).
- Satellite mapping is a lower bound: short urban floods and water under
  canopy may be missing.
- For one place (a municipality), water_over_a_place gives the km² of water
  inside it and how much of it was observed. The part not observed is
  unknown; a place no product covers gets no figure at all.
- It is water observed after the event: never an alert, a forecast or a
  hazard level.
- Many floods are filed under category "Storm": filter by country and dates,
  then look at the observed events.
- status is one of three: affected (the event is mapped in the place),
  observed_not_affected (a product looked and mapped nothing there),
  not_observed (nobody looked: unknown). Never turn not_observed into "no".
- hazard is flood, landslide, fire or all: the same masks, other polygons.
- skipped lists activations the list gives without a usable event time:
  they exist but cannot be placed in time; say so if they may matter.

Every figure in an answer must come from the result of one of these
functions. End any report with: {ATTRIBUTION}"""
"""The rules for whoever words answers from these facts.

Meant for whoever builds an assistant or a tool server on the functions of
this module: give it to the model as its instructions (a system prompt, the
instructions of a server). It says what the data means and what it does not:
outside the AOIs is unknown, not dry; products of one AOI are not added up; a
grading map after a delineation is not the flood receding. The function names
it cites are those of :mod:`copernicus_ems.facts`.
"""

#: Where the catalogue begins, as every result gives it (``coverage_start``).
COVERAGE = COVERAGE_START.isoformat()

#: What :func:`water_over_a_place` says of a place no product looked at.
NOT_COVERED = (
    "No first-issue product of this activation covers the place: nothing is known of it. "
    "This is not an observation of no water."
)

#: What :func:`activation_scenes` says of the passes it lists.
SCENES_NOTE = (
    "Searching the Copernicus Data Space catalogue is open; downloading a scene needs a "
    "free account on https://dataspace.copernicus.eu. gap_hours is scene time minus the "
    "product's observed_time: the larger it is, the more the water may have moved. "
    "Sentinel-2 cloud_cover is for the whole tile, not the AOI."
)

#: The event types and notations of each :data:`Hazard` (``None``: no filter):
#: :data:`copernicus_ems.events.HAZARD_FILTERS`.
HAZARDS = HAZARD_FILTERS

_SENSORS = {"sentinel-1": SENTINEL_1_GRD, "sentinel-2": SENTINEL_2_L2A}


class ActivationRow(TypedDict):
    code: str
    name: str
    category: str
    event_time: str
    countries: list[str]
    closed: bool


class SkippedRow(TypedDict):
    code: str
    name: str
    reason: str


class ActivationList(TypedDict):
    total: int
    returned: int
    activations: list[ActivationRow]
    #: The rows of the list with no usable event time, with why (not filtered).
    skipped: list[SkippedRow]
    coverage_start: str


class ProductRow(TypedDict):
    product: str
    product_type: str
    aoi_number: int
    aoi_name: str
    observed_time: str | None
    features: int
    event_km2: float
    observed_km2: float
    event_share_of_observed: float
    bbox_lon_lat: list[float] | None


class AoiRow(TypedDict):
    aoi_number: int
    aoi_name: str
    products: int
    product_types: list[str]
    max_event_km2: float
    #: The latest delineation (DEL) if the AOI has one, else the latest product.
    latest_product: str
    latest_event_km2: float


class ActivationSummary(TypedDict):
    code: str
    name: str | None
    category: str | None
    event_time: str | None
    hazard: str
    products: list[ProductRow]
    aois: list[AoiRow]
    attribution: str
    coverage_start: str


class PlaceWaterRow(TypedDict):
    activation_code: str
    name: str | None
    event_time: str | None
    covered: bool
    place_km2: float
    observed_km2: float
    observed_share: float
    water_km2: float
    water_share_of_observed: float | None
    observed_from: str | None
    observed_to: str | None
    products: list[str]
    wet_products: list[str]
    later_products: list[str]
    #: ``affected``, ``observed_not_affected`` or ``not_observed`` (:data:`PlaceStatus`).
    status: PlaceStatus
    note: str
    attribution: str
    coverage_start: str


class ProductChange(TypedDict):
    product: str
    product_type: str
    observed_time: str | None
    event_km2: float
    change_km2: float | None


class AoiTimeline(TypedDict):
    code: str
    aoi_number: int
    aoi_name: str
    hazard: str
    timeline: list[ProductChange]
    attribution: str
    coverage_start: str


class Export(TypedDict):
    code: str
    hazard: str
    features: int
    products: int
    events_path: str
    masks_path: str | None
    attribution: str
    coverage_start: str


class SourceImage(TypedDict):
    sensor: str
    sensor_type: str
    resolution_class: str
    acquisition_time: str


class PassRow(TypedDict):
    collection: str
    platform: str
    time: str
    gap_hours: float
    aoi_coverage: float
    cloud_cover: float | None
    scenes: list[str]
    download_urls: list[str]


class ProductScenes(TypedDict):
    product: str
    product_type: str
    aoi_number: int
    observed_time: str | None
    made_from: list[SourceImage]
    passes: list[PassRow]


class SceneSearch(TypedDict):
    code: str
    window_days: float
    products: list[ProductScenes]
    note: str
    coverage_start: str


def activation_code(code: str) -> str:
    """``code`` as Rapid Mapping writes it (``" emsr762"`` → ``"EMSR762"``).

    Raises :class:`ValueError` for anything that is not ``EMSR`` and digits.
    """
    clean = code.strip().upper()
    if not (clean.startswith("EMSR") and clean[4:].isdigit()):
        raise ValueError(f"not an activation code: {code!r} (expected e.g. EMSR762)")
    return clean


def parse_day(value: str | None, name: str = "date") -> date | None:
    """A ``YYYY-MM-DD`` argument as a date; ``None`` or blank is no date.

    Raises :class:`ValueError` naming the argument ``name`` otherwise.
    """
    if value is None or not value.strip():
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise ValueError(f"{name} must be YYYY-MM-DD, got {value!r}") from exc


async def hazard_events(ems: RapidMapping, code: str, hazard: str) -> list[ProductEvents]:
    """The observed events of activation ``code`` of one :data:`Hazard`, per product.

    Raises :class:`ValueError` for a hazard not in :data:`HAZARDS`.
    """
    types, notations = hazard_filter(hazard)
    return await ems.observed_events(code, event_types=types, notations=notations)


def failure_message(exc: BaseException) -> str | None:
    """One line for the asker when ``exc`` is a failure they can act on, else ``None``.

    Bad arguments (:class:`ValueError`) and answers of the service that are
    not what was asked (:class:`EmsError`) give their own message; HTTP
    errors say what Rapid Mapping answered, or that it cannot be reached. A
    tool server shows the line as the error of the tool, and lets ``None``
    (a bug) through.
    """
    if isinstance(exc, EmsError | ValueError):
        return str(exc)
    if isinstance(exc, httpx.HTTPStatusError):
        return f"Rapid Mapping answered {exc.response.status_code}"
    if isinstance(exc, httpx.HTTPError):
        return f"cannot reach Rapid Mapping: {exc}"
    return None


async def list_activations(
    ems: RapidMapping,
    *,
    country: str | None = None,
    categories: list[str] | None = None,
    since: str | None = None,
    until: str | None = None,
    limit: int = 50,
) -> ActivationList:
    """Public Rapid Mapping activations, newest first, at most ``limit``.

    ``country``: e.g. ``"Italy"``. ``categories``: e.g. ``["Flood", "Storm"]``
    (floods are often filed as Storm). ``since`` / ``until``: ``YYYY-MM-DD`` on
    the event time, both included. ``total`` is always the full count.
    """
    first, last = parse_day(since, "since"), parse_day(until, "until")
    catalogue = await ems.catalogue()
    found = select_activations(
        catalogue.activations, country=country, categories=categories, since=first, until=last
    )
    newest = list(reversed(found))
    rows = [activation_row(a) for a in newest[: max(limit, 0)]]
    return {
        "total": len(found),
        "returned": len(rows),
        "activations": rows,
        "skipped": [
            {"code": s.code, "name": s.name, "reason": s.reason} for s in catalogue.skipped
        ],
        "coverage_start": catalogue.coverage_start.isoformat(),
    }


async def activation_summary(
    ems: RapidMapping, code: str, *, hazard: Hazard = "flood"
) -> ActivationSummary:
    """What one activation observed: per product and per AOI, how large, when.

    Per product: the event area in km², the observed (AOI) area, when the
    satellite saw it and a bounding box; per AOI (:func:`aoi_rows`): the
    largest and the latest delineation. Products of the same AOI are
    successive views of one place: compare them, do not add them up.
    """
    code = activation_code(code)
    events, listed = await asyncio.gather(hazard_events(ems, code, hazard), ems.activations())
    meta = next((a for a in listed if a.code == code), None)
    summaries = await asyncio.to_thread(lambda: [summarize(e) for e in events])
    rows = [product_row(e, s) for e, s in zip(events, summaries, strict=True)]
    return {
        "code": code,
        "name": meta.name if meta else None,
        "category": meta.category if meta else None,
        "event_time": meta.event_time.isoformat() if meta else None,
        "hazard": hazard,
        "products": rows,
        "aois": aoi_rows(rows),
        "attribution": ATTRIBUTION,
        "coverage_start": COVERAGE,
    }


async def water_over_a_place(
    ems: RapidMapping, code: str, place: Mapping[str, Any]
) -> PlaceWaterRow:
    """The water one activation observed over one place: a municipality, any polygon.

    ``place`` is a GeoJSON geometry, Feature or FeatureCollection in lon/lat
    (the caller's boundary: no place is known by name). Gives ``water_km2``
    inside the place, ``observed_km2`` (the part of it inside an observation
    mask) and the products used, as :func:`copernicus_ems.places.place_water`.
    ``covered`` false (``status`` ``not_observed``): no product looked at the
    place, so nothing is known of it; never report that as "no water". Monitoring products
    (``later_products``) are later views and are not added to the water.
    """
    code = activation_code(code)
    geometry = place_geometry(place)  # an EmsError before any request
    events, listed = await asyncio.gather(hazard_events(ems, code, "flood"), ems.activations())
    meta = next((a for a in listed if a.code == code), None)
    # The list can lag behind the detail: the figures do not need it, the name and time do.
    listed_as = meta or Activation(code, "", "", datetime.min.replace(tzinfo=UTC), ())
    found = await asyncio.to_thread(place_water, geometry, listed_as, events)
    if found is None:
        return {
            "activation_code": code,
            "name": meta.name if meta else None,
            "event_time": meta.event_time.isoformat() if meta else None,
            "covered": False,
            "place_km2": round(await asyncio.to_thread(area_km2, geometry), 3),
            "observed_km2": 0.0,
            "observed_share": 0.0,
            "water_km2": 0.0,
            "water_share_of_observed": None,
            "observed_from": None,
            "observed_to": None,
            "products": [],
            "wet_products": [],
            "later_products": [],
            "status": "not_observed",
            "note": NOT_COVERED,
            "attribution": ATTRIBUTION,
            "coverage_start": COVERAGE,
        }
    share = found.water_share
    return {
        "activation_code": code,
        "name": meta.name if meta else None,
        "event_time": meta.event_time.isoformat() if meta else None,
        "covered": True,
        "place_km2": round(found.place_km2, 3),
        "observed_km2": round(found.observed_km2, 3),
        "observed_share": round(found.observed_share, 4),
        "water_km2": round(found.water_km2, 3),
        "water_share_of_observed": None if share is None else round(share, 4),
        "observed_from": found.observed_from.isoformat() if found.observed_from else None,
        "observed_to": found.observed_to.isoformat() if found.observed_to else None,
        "products": list(found.products),
        "wet_products": list(found.wet_products),
        "later_products": list(found.later_products),
        "status": found.status,
        "note": CAVEAT,
        "attribution": ATTRIBUTION,
        "coverage_start": COVERAGE,
    }


async def compare_products(
    ems: RapidMapping, code: str, aoi_number: int, *, hazard: Hazard = "flood"
) -> AoiTimeline:
    """How the observed extent of one AOI changed across its products, in time order.

    ``change_km2`` compares each product with the previous one of the same
    type (a DEL monitoring series); GRA and FEP are not later states of a DEL
    map. Raises :class:`ValueError` when the AOI has no events of ``hazard``.
    """
    code = activation_code(code)
    events = [
        e for e in await hazard_events(ems, code, hazard) if e.product.aoi_number == aoi_number
    ]
    if not events:
        raise ValueError(f"{code} has no {hazard} events in AOI {aoi_number}")
    summaries = await asyncio.to_thread(lambda: [summarize(e) for e in events])
    ordered = sorted(
        zip(events, summaries, strict=True),
        key=lambda pair: (pair[0].product.observed_time is None, pair[0].product.observed_time),
    )
    timeline: list[ProductChange] = []
    previous: dict[str, float] = {}  # by product type: only like is compared with like
    for event, s in ordered:
        km2 = round(s.flooded_km2, 3)
        kind = event.product.product_type
        before = previous.get(kind)
        timeline.append(
            {
                "product": s.product,
                "product_type": kind,
                "observed_time": _iso(event),
                "event_km2": km2,
                "change_km2": None if before is None else round(km2 - before, 3),
            }
        )
        previous[kind] = km2
    return {
        "code": code,
        "aoi_number": aoi_number,
        "aoi_name": events[0].product.aoi_name,
        "hazard": hazard,
        "timeline": timeline,
        "attribution": ATTRIBUTION,
        "coverage_start": COVERAGE,
    }


async def export_observed_events(
    ems: RapidMapping,
    code: str,
    *,
    hazard: Hazard = "flood",
    with_masks: bool = True,
    file_format: Literal["geojson", "geoparquet"] = "geojson",
    directory: Path | None = None,
) -> Export:
    """Write the observed events of an activation (and its observation masks) as files.

    GeoJSON or GeoParquet (the ``parquet`` extra), for GIS tools, in
    ``directory`` (default ``<data directory>/exports``); returns the
    absolute paths, not the geometry. The files are
    ``<code>_<hazard>.geojson`` and ``<code>_<hazard>_masks.geojson``
    (``.parquet`` for GeoParquet).
    """
    code = activation_code(code)
    if file_format == "geoparquet":
        try:
            import pyarrow  # noqa: F401
        except ImportError as exc:  # pragma: no cover - without the parquet extra
            raise ValueError("geoparquet needs: pip install 'copernicus-ems[parquet]'") from exc
    events = await hazard_events(ems, code, hazard)
    out = directory or ems.directory / "exports"
    suffix = ".parquet" if file_format == "geoparquet" else ".geojson"
    features = tagged_features(events)
    events_path = write_features(out / f"{code}_{hazard}{suffix}", features)
    masks_path = None
    if with_masks:
        masks_path = write_features(out / f"{code}_{hazard}_masks{suffix}", mask_features(events))
    return {
        "code": code,
        "hazard": hazard,
        "features": len(features),
        "products": len(events),
        "events_path": str(events_path.resolve()),
        "masks_path": str(masks_path.resolve()) if masks_path else None,
        "attribution": ATTRIBUTION,
        "coverage_start": COVERAGE,
    }


async def activation_scenes(
    ems: RapidMapping,
    code: str,
    *,
    aoi_number: int | None = None,
    days: float = 3.0,
    sensors: Iterable[Sensor] | None = None,
    max_cloud_cover: float | None = None,
    min_coverage: float = 0.5,
    per_product: int = 3,
) -> SceneSearch:
    """Open satellite passes over each product's AOI, nearest in time first.

    Sentinel-1 radar and Sentinel-2 optical (``sensors``, both by default),
    within ± ``days`` of when the product was observed (0 to 30). Also says
    which (often commercial) images each product was made from.
    ``aoi_coverage`` is the share of the AOI a pass covers; passes below
    ``min_coverage`` are left out, and at most ``per_product`` are kept. Use
    it to pair labels with open imagery. Raises :class:`ValueError` for an
    unknown sensor, ``days`` out of range or an AOI with no product.
    """
    code = activation_code(code)
    chosen: list[str] = list(sensors) if sensors is not None else list(_SENSORS)
    unknown = set(chosen) - set(_SENSORS)
    if unknown:
        raise ValueError(f"sensors must be among {', '.join(_SENSORS)}, got {sorted(unknown)}")
    if not 0 < days <= 30:
        raise ValueError("days must be between 0 and 30")
    collections = [_SENSORS[s] for s in chosen]
    events = await hazard_events(ems, code, "all")
    by_product = {e.product.label: e for e in events}
    out: list[ProductScenes] = []
    for product in await ems.products(code):
        if aoi_number is not None and product.aoi_number != aoi_number:
            continue
        if product.observed_time is None or product.aoi_extent is None:
            continue
        found = passes(
            await ems.scenes(
                product,
                collections=collections,
                within=timedelta(days=days),
                max_cloud_cover=max_cloud_cover,
            )
        )
        event = by_product.get(product.label) or ProductEvents(product=product, features=[])
        rows: list[PassRow] = []
        for p in found:
            share = await asyncio.to_thread(coverage, p.geometry, event)
            if share < min_coverage:
                continue
            rows.append(
                {
                    "collection": p.collection,
                    "platform": p.platform,
                    "time": p.time.isoformat(),
                    "gap_hours": round(p.gap_hours, 2),
                    "aoi_coverage": round(share, 3),
                    "cloud_cover": p.cloud_cover,
                    "scenes": [s.id for s in p.scenes],
                    "download_urls": [s.download_url for s in p.scenes if s.download_url],
                }
            )
            if len(rows) >= per_product:
                break
        out.append(
            {
                "product": product.label,
                "product_type": product.product_type,
                "aoi_number": product.aoi_number,
                "observed_time": product.observed_time.isoformat(),
                "made_from": [
                    {
                        "sensor": i.sensor_name,
                        "sensor_type": i.sensor_type,
                        "resolution_class": i.resolution_class,
                        "acquisition_time": i.acquisition_time.isoformat(),
                    }
                    for i in product.images
                ],
                "passes": rows,
            }
        )
    if aoi_number is not None and not out:
        raise ValueError(f"{code} has no product in AOI {aoi_number}")
    return {
        "code": code,
        "window_days": days,
        "products": out,
        "note": SCENES_NOTE,
        "coverage_start": COVERAGE,
    }


def situation_report_request(code: str) -> str:
    """The request for a factual report on activation ``code``, every figure from these facts.

    A prompt for a model that can call :func:`activation_summary` and
    :func:`compare_products`; it ends with :data:`ATTRIBUTION`.
    """
    return (
        f"Write a short situation report on Copernicus EMS activation {code}.\n"
        "1. Call activation_summary to get the products and AOIs.\n"
        "2. For each AOI with more than one product, call compare_products.\n"
        "3. Report: what happened and where, when the satellite saw it "
        "(observed_time), the observed extent per AOI (largest and latest), and "
        "how it evolved. Use a table for the numbers.\n"
        "Every number must come from a function result; do not add areas of products "
        "of the same AOI; outside the AOIs the situation is unknown, not dry. "
        "State that satellite mapping is a lower bound. "
        f"End with: {ATTRIBUTION}"
    )


def activation_row(a: Activation) -> ActivationRow:
    """One activation of :func:`list_activations`, as JSON."""
    return {
        "code": a.code,
        "name": a.name,
        "category": a.category,
        "event_time": a.event_time.isoformat(),
        "countries": list(a.countries),
        "closed": a.closed,
    }


def product_row(event: ProductEvents, summary: ProductSummary) -> ProductRow:
    """One product of :func:`activation_summary`: ``summary`` is ``geo.summarize(event)``."""
    return {
        "product": summary.product,
        "product_type": event.product.product_type,
        "aoi_number": event.product.aoi_number,
        "aoi_name": summary.aoi_name,
        "observed_time": _iso(event),
        "features": summary.features,
        "event_km2": round(summary.flooded_km2, 3),
        "observed_km2": round(summary.observed_km2, 1),
        "event_share_of_observed": round(summary.flooded_share, 4),
        "bbox_lon_lat": [round(v, 5) for v in summary.bbox] if summary.bbox else None,
    }


def aoi_rows(rows: Iterable[ProductRow]) -> list[AoiRow]:
    """The products grouped by AOI: how many, which types, the largest and the latest.

    The latest is the latest delineation (DEL) when the AOI has one: a
    grading map after it is not a later state of the flood.
    """
    by_aoi: dict[int, list[ProductRow]] = {}
    for row in rows:
        by_aoi.setdefault(row["aoi_number"], []).append(row)
    out: list[AoiRow] = []
    for number, group in sorted(by_aoi.items()):
        delineations = [r for r in group if r["product_type"] == "DEL"]
        latest = max(delineations or group, key=lambda r: r["observed_time"] or "")
        out.append(
            {
                "aoi_number": number,
                "aoi_name": group[0]["aoi_name"],
                "products": len(group),
                "product_types": sorted({r["product_type"] for r in group}),
                "max_event_km2": max(r["event_km2"] for r in group),
                "latest_product": latest["product"],
                "latest_event_km2": latest["event_km2"],
            }
        )
    return out


def _iso(event: ProductEvents) -> str | None:
    observed = event.product.observed_time
    return observed.isoformat() if observed else None
