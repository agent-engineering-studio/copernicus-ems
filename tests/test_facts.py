from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from test_client import handler

from copernicus_ems import EmsError, RapidMapping
from copernicus_ems.facts import (
    ANSWER_RULES,
    ATTRIBUTION,
    activation_code,
    activation_scenes,
    activation_summary,
    aoi_rows,
    compare_products,
    export_observed_events,
    failure_message,
    list_activations,
    parse_day,
    product_row,
    situation_report_request,
    water_over_a_place,
)


def call(
    fn: Callable[..., Awaitable[Any]],
    *args: Any,
    transport: httpx.MockTransport | None = None,
    **kwargs: Any,
) -> Any:
    """``fn(ems, *args, **kwargs)`` against the recorded fixtures."""

    async def main() -> Any:
        http = httpx.AsyncClient(transport=transport or httpx.MockTransport(handler))
        async with http:
            return await fn(RapidMapping(http), *args, **kwargs)

    return asyncio.run(main())


def failure(
    fn: Callable[..., Awaitable[Any]],
    *args: Any,
    transport: httpx.MockTransport | None = None,
    **kwargs: Any,
) -> str:
    """The :func:`failure_message` of a call that must fail."""
    with pytest.raises(Exception) as caught:  # any failure: its message is checked
        call(fn, *args, transport=transport, **kwargs)
    message = failure_message(caught.value)
    assert message is not None, caught.value
    return message


def test_answer_rules_explain_the_three_states_and_name_the_functions() -> None:
    assert "unknown" in ANSWER_RULES and ATTRIBUTION in ANSWER_RULES
    assert "compare_products" in ANSWER_RULES and "water_over_a_place" in ANSWER_RULES
    import copernicus_ems

    assert copernicus_ems.ANSWER_RULES is ANSWER_RULES
    assert copernicus_ems.activation_summary is activation_summary


def test_situation_report_request() -> None:
    text = situation_report_request("EMSR762")
    assert "EMSR762" in text and ATTRIBUTION in text and "activation_summary" in text


def test_list_activations_newest_first() -> None:
    out = call(list_activations, limit=2)
    assert out["total"] == 4 and out["returned"] == 2
    assert [a["code"] for a in out["activations"]] == ["EMSR935", "EMSR934"]

    out = call(list_activations, categories=["flood"], since="2026-10-02")
    assert [a["code"] for a in out["activations"]] == ["EMSR935"]
    assert out["activations"][0]["countries"] == ["Spain"]
    # Where the catalogue begins: the earliest activation of the whole list (EMSR933,
    # activated on 4 October), not of the filtered one (EMSR935, on 19 October).
    assert out["skipped"] == [] and out["coverage_start"] == "2026-10-04"


def test_a_bad_date_is_a_value_error() -> None:
    assert "YYYY-MM-DD" in failure(list_activations, since="last week")
    assert parse_day(" ") is None and parse_day(None) is None
    assert str(parse_day("2026-01-02")) == "2026-01-02"


def test_activation_summary_gives_facts_not_geometry() -> None:
    out = call(activation_summary, "emsr762")
    assert out["code"] == "EMSR762" and out["attribution"] == ATTRIBUTION
    (product,) = out["products"]
    assert product["product"] == "AOI01_DEL_PRODUCT"
    assert product["features"] == 43
    assert product["event_km2"] == pytest.approx(1.19, abs=0.02)
    assert 1700 < product["observed_km2"] < 2000
    assert len(product["bbox_lon_lat"]) == 4
    (aoi,) = out["aois"]
    assert aoi["latest_product"] == "AOI01_DEL_PRODUCT" and aoi["products"] == 1
    assert aoi["product_types"] == ["DEL"] and product["product_type"] == "DEL"
    assert "coordinates" not in json.dumps(out)


def test_other_hazards() -> None:
    out = call(activation_summary, "EMSR762", hazard="landslide")
    assert out["products"] == [] and out["aois"] == []
    out = call(activation_summary, "EMSR762", hazard="all")
    assert out["products"][0]["features"] == 43
    out = call(activation_summary, "EMSR762", hazard="fire")
    assert out["products"] == [] and out["hazard"] == "fire"  # a flood: no burnt area
    assert "hazard" in failure(activation_summary, "EMSR762", hazard="drought")


def test_compare_products_of_an_aoi() -> None:
    out = call(compare_products, "EMSR762", 1)
    (only,) = out["timeline"]
    assert only["change_km2"] is None and only["observed_time"].startswith("20")
    assert out["aoi_name"] == "Brisighella"
    assert "AOI 99" in failure(compare_products, "EMSR762", 99)


def test_export_writes_files_and_returns_paths(data_dir: Path) -> None:
    out = call(export_observed_events, "EMSR762")
    events = Path(out["events_path"])
    assert events.parent == (data_dir / "exports").resolve()
    collection = json.loads(events.read_text())
    assert len(collection["features"]) == out["features"] == 43
    assert collection["features"][0]["properties"]["activation"] == "EMSR762"
    masks = json.loads(Path(out["masks_path"]).read_text())
    assert masks["features"][0]["geometry"]["type"] == "Polygon"

    out = call(export_observed_events, "EMSR762", with_masks=False)
    assert out["masks_path"] is None


def test_export_into_a_given_directory(tmp_path: Path) -> None:
    out = call(export_observed_events, "EMSR762", directory=tmp_path / "out")
    assert Path(out["events_path"]).parent == (tmp_path / "out").resolve()


def test_export_as_geoparquet(data_dir: Path) -> None:
    import pyarrow.parquet as pq

    out = call(export_observed_events, "EMSR762", file_format="geoparquet")
    assert out["events_path"].endswith("EMSR762_flood.parquet")
    assert pq.read_table(out["events_path"]).num_rows == 43
    assert out["masks_path"].endswith("_masks.parquet")


@pytest.mark.parametrize("code", ["762", "EMSRxyz", ""])
def test_bad_codes(code: str) -> None:
    assert "activation code" in failure(activation_summary, code)
    with pytest.raises(ValueError, match="activation code"):
        activation_code(code)


def test_activation_code_is_normalised() -> None:
    assert activation_code(" emsr762 ") == "EMSR762"


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (lambda r: httpx.Response(500), "answered 500"),
        (lambda r: httpx.Response(200, text="<html>"), "did not return JSON"),
    ],
)
def test_service_failures_have_a_message(answer: Any, message: str) -> None:
    assert message in failure(activation_summary, "EMSR762", transport=httpx.MockTransport(answer))


def test_network_failures_have_a_message() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    assert "cannot reach" in failure(list_activations, transport=httpx.MockTransport(down))


def test_a_bug_has_no_message() -> None:
    assert failure_message(KeyError("x")) is None
    assert failure_message(EmsError("odd")) == "odd"


def test_changes_compare_like_with_like() -> None:
    """A grading map after a delineation is not the flood receding."""
    from dataclasses import replace
    from datetime import UTC, datetime, timedelta

    from copernicus_ems import ProductEvents, parse_detail, parse_layer, select_features
    from copernicus_ems.geo import summarize

    fixtures = Path(__file__).parent / "fixtures"
    (base,) = [
        p
        for p in parse_detail((fixtures / "detail_EMSR762.json").read_bytes())
        if p.label == "AOI01_DEL_PRODUCT"
    ]
    features = select_features(
        parse_layer((fixtures / "EMSR762_AOI01_DEL_PRODUCT_observedEventA_v1.json").read_bytes())
    )
    t0 = datetime(2024, 5, 1, tzinfo=UTC)

    def product(kind: str, monitoring: int, day: int, n: int) -> ProductEvents:
        p = replace(
            base,
            product_type=kind,
            monitoring_number=monitoring,
            acquisitions=(t0 + timedelta(days=day),),
        )
        return ProductEvents(product=p, features=features[:n])

    events = [product("DEL", 0, 0, 43), product("DEL", 1, 1, 20), product("GRA", 0, 2, 5)]

    class Fake(RapidMapping):
        async def observed_events(self, code: str, **_: Any) -> list[ProductEvents]:
            return events

    out = asyncio.run(compare_products(Fake(httpx.AsyncClient()), "EMSR762", 1))
    changes = [(t["product"], t["change_km2"]) for t in out["timeline"]]
    assert changes[0] == ("AOI01_DEL_PRODUCT", None)
    assert changes[1][0] == "AOI01_DEL_MONIT01" and changes[1][1] is not None and changes[1][1] < 0
    assert changes[2] == ("AOI01_GRA_PRODUCT", None)  # first of its type: no change

    rows = [product_row(e, summarize(e)) for e in events]
    (aoi,) = aoi_rows(rows)
    assert aoi["latest_product"] == "AOI01_DEL_MONIT01"  # not the later GRA map
    assert aoi["product_types"] == ["DEL", "GRA"]


def test_activation_scenes_pairs_products_with_open_passes() -> None:
    from test_scenes import stac_handler

    transport = httpx.MockTransport(stac_handler)
    out = call(activation_scenes, "EMSR762", aoi_number=1, min_coverage=0, transport=transport)
    assert "account" in out["note"]
    first = next(p for p in out["products"] if p["product"] == "AOI01_DEL_PRODUCT")
    assert first["made_from"][0]["sensor"] == "PAZ"
    assert 0 < len(first["passes"]) <= 3
    gaps = [abs(p["gap_hours"]) for p in first["passes"]]
    assert gaps == sorted(gaps)
    assert all(p["download_urls"] for p in first["passes"])

    radar = call(
        activation_scenes,
        "EMSR762",
        aoi_number=1,
        sensors=["sentinel-1"],
        min_coverage=0,
        transport=transport,
    )
    first = next(p for p in radar["products"] if p["product"] == "AOI01_DEL_PRODUCT")
    assert {p["collection"] for p in first["passes"]} == {"sentinel-1-grd"}

    strict = call(
        activation_scenes, "EMSR762", aoi_number=1, min_coverage=1.01, transport=transport
    )
    assert all(p["passes"] == [] for p in strict["products"])


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"days": 0}, "days"),
        ({"aoi_number": 99}, "AOI 99"),
        ({"sensors": ["landsat"]}, "sensors"),
    ],
)
def test_activation_scenes_rejects_bad_arguments(arguments: dict[str, Any], message: str) -> None:
    from test_scenes import stac_handler

    transport = httpx.MockTransport(stac_handler)
    assert message in failure(activation_scenes, "EMSR762", transport=transport, **arguments)


def test_water_over_a_place() -> None:
    from shapely.geometry import box, mapping, shape

    fixtures = Path(__file__).parent / "fixtures"
    layer = json.loads((fixtures / "EMSR762_AOI01_DEL_PRODUCT_observedEventA_v1.json").read_bytes())
    largest = max((shape(f["geometry"]) for f in layer["features"]), key=lambda g: g.area)
    x, y = largest.representative_point().coords[0]
    place = dict(mapping(box(x - 0.02, y - 0.015, x + 0.02, y + 0.015)))

    row = call(water_over_a_place, "emsr762", place)
    assert row["covered"] is True and row["activation_code"] == "EMSR762"
    assert row["status"] in {"affected", "observed_not_affected"}
    assert row["coverage_start"] == "2023-03-24"
    assert 0 < row["water_km2"] < row["observed_km2"] <= row["place_km2"] + 1e-3
    assert row["wet_products"] == ["EMSR762-aoi01-DEL0"]
    assert row["water_share_of_observed"] == pytest.approx(
        row["water_km2"] / row["observed_km2"], abs=1e-3
    )
    assert "lower bound" in row["note"] and row["attribution"] == ATTRIBUTION

    # A place no product looked at: no figure of water, and it says why.
    far = dict(mapping(box(0.0, 0.0, 0.1, 0.1)))
    row = call(water_over_a_place, "EMSR762", far)
    assert row["covered"] is False and row["products"] == []
    assert row["status"] == "not_observed"
    assert row["water_share_of_observed"] is None and "not an observation" in row["note"]

    point = {"type": "Point", "coordinates": [11.9, 44.3]}
    assert "no area" in failure(water_over_a_place, "EMSR762", point)
    assert failure(water_over_a_place, "nonsense", place)


def test_the_names_of_013_are_still_exported() -> None:
    import copernicus_ems.events as events
    import copernicus_ems.facts as facts

    assert facts.Hazard is events.Hazard and facts.HAZARDS is events.HAZARD_FILTERS
