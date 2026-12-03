"""Every hazard through the same masks: floods, landslides, burnt areas (#50)."""

from __future__ import annotations

import copy
import json
from typing import Any

import parity_inputs as inputs
import pytest

from copernicus_ems import (
    HAZARD_FILTERS,
    MASS_MOVEMENT_EVENT_TYPE,
    WILDFIRE_EVENT_TYPE,
    hazard_filter,
    parse_detail,
    select_features,
)
from copernicus_ems.ids import product_id
from copernicus_ems.truth import (
    ObservedEvent,
    ObservedFlood,
    activation_truth,
    observed_events,
    observed_floods,
)

PRODUCTS = parse_detail(inputs.DETAIL.read_bytes())
FIRST = PRODUCTS[0]
LAYER: dict[str, Any] = json.loads(inputs.LAYER.read_bytes())


def mixed_layer() -> dict[str, Any]:
    """The flood layer with feature 0 a landslide, 1 a burnt area and 2 a point of fire."""
    layer = copy.deepcopy(LAYER)
    features = layer["features"]
    features[0]["properties"].update(event_type=MASS_MOVEMENT_EVENT_TYPE, notation="Not Applicable")
    features[1]["properties"].update(event_type=WILDFIRE_EVENT_TYPE, notation="Burnt area")
    features[2]["properties"].update(event_type=WILDFIRE_EVENT_TYPE, notation="Burnt area")
    features[2]["geometry"] = {"type": "Point", "coordinates": [11.0, 44.0]}
    return layer


def test_each_hazard_names_its_event_types() -> None:
    assert hazard_filter("flood") == (("5-Flood",), ("Flooded area", "Flood trace"))
    assert hazard_filter("landslide") == (("6-Mass Movement",), None)
    assert hazard_filter("fire") == (("8-Wildfire",), None)
    assert hazard_filter("all") == (None, None)
    assert set(HAZARD_FILTERS) == {"flood", "landslide", "fire", "all"}
    with pytest.raises(ValueError, match="hazard must be one of"):
        hazard_filter("drought")


def test_select_features_of_one_hazard() -> None:
    layer = mixed_layer()
    types, notations = hazard_filter("fire")
    fires = select_features(layer, event_types=types, notations=notations)
    assert len(fires) == 2  # the point too: selecting is not measuring


def test_observed_events_of_each_hazard_share_the_layer() -> None:
    layer = mixed_layer()
    activation = inputs.activation()
    floods = observed_events(activation, FIRST, layer)
    landslides = observed_events(activation, FIRST, layer, hazard="landslide")
    fires = observed_events(activation, FIRST, layer, hazard="fire")
    everything = observed_events(activation, FIRST, layer, hazard="all")
    assert {e.hazard for e in landslides} == {"landslide"}
    assert [e.id.rsplit("-", 2)[-2] for e in landslides] == ["0"]
    # The point is not an extent: one burnt area, from feature 1.
    assert [e.id.rsplit("-", 2)[-2] for e in fires] == ["1"]
    assert all(e.area_km2 > 0 for e in fires)
    assert len(everything) == len(floods) + len(landslides) + len(fires)
    assert observed_floods(activation, FIRST, layer) == floods
    assert ObservedFlood is ObservedEvent


def test_the_truth_of_another_hazard_keeps_the_same_masks() -> None:
    layers = {product_id(FIRST): mixed_layer()}
    floods = activation_truth(inputs.activation(), PRODUCTS, layers)
    fires = activation_truth(inputs.activation(), PRODUCTS, layers, hazard="fire")
    assert floods.hazard == "flood" and fires.hazard == "fire"
    assert [m.id for m in fires.masks] == [m.id for m in floods.masks] == ["EMSR762-aoi01-DEL0"]
    assert fires.read_products == floods.read_products
    assert fires.events == fires.floods and len(fires.events) == 1
    with pytest.raises(ValueError, match="hazard"):
        activation_truth(inputs.activation(), PRODUCTS, layers, hazard="drought")  # type: ignore[arg-type]
