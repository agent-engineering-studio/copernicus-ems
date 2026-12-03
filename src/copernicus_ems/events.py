"""Observed event layers: what the satellite actually saw under water.

The flooded extent is the ``observedEventA`` layer, not the AOI. On EMSR762
AOI01 the AOI covers ~1,850 km² and the observed flood 1.19 km²: taking the
AOI as the event would call hundreds of dry square kilometres flooded. The
AOI is the **observation mask** instead: inside it, the absence of a flood
polygon is an observed "not flooded"; outside it, nothing was observed.

A flood activation also maps the landslides the same rain triggered
(``event_type`` ``6-Mass Movement``). Keep ``5-Flood``, with the notations
"Flooded area" and "Flood trace" (ground the water left marks on).

The same layer holds every hazard: :data:`HAZARD_FILTERS` names the event
types and notations of each (``flood``, ``landslide``, ``fire``, ``all``),
and :func:`hazard_filter` gives them for one, so a caller never spells
``5-Flood`` or ``8-Wildfire`` by hand. The mask is the same for all: inside
the AOI, no polygon is an observed "not affected".
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any, Literal

from copernicus_ems.errors import EmsError

OBSERVED_EVENT = "observedEventA"
FLOOD_EVENT_TYPE = "5-Flood"
FLOOD_NOTATIONS = ("Flooded area", "Flood trace")
#: The landslides a flood activation also maps: ``event_types=[MASS_MOVEMENT_EVENT_TYPE],
#: notations=None``.
MASS_MOVEMENT_EVENT_TYPE = "6-Mass Movement"
#: The burnt areas of a wildfire activation (notation ``Burnt area``).
WILDFIRE_EVENT_TYPE = "8-Wildfire"

#: Which observed events: ``flood`` (the default), ``landslide``, ``fire`` or ``all``.
Hazard = Literal["flood", "landslide", "fire", "all"]

#: The event types and notations of each :data:`Hazard` (``None``: no filter).
HAZARD_FILTERS: dict[str, tuple[tuple[str, ...] | None, tuple[str, ...] | None]] = {
    "flood": ((FLOOD_EVENT_TYPE,), FLOOD_NOTATIONS),
    "landslide": ((MASS_MOVEMENT_EVENT_TYPE,), None),
    "fire": ((WILDFIRE_EVENT_TYPE,), None),
    "all": (None, None),
}


def hazard_filter(hazard: str) -> tuple[tuple[str, ...] | None, tuple[str, ...] | None]:
    """``(event_types, notations)`` of one :data:`Hazard`, for :func:`select_features`.

    Raises :class:`ValueError` for a hazard not in :data:`HAZARD_FILTERS`.
    """
    try:
        return HAZARD_FILTERS[hazard]
    except KeyError:
        raise ValueError(
            f"hazard must be one of {', '.join(HAZARD_FILTERS)}, got {hazard!r}"
        ) from None


def parse_layer(body: bytes | str) -> dict[str, Any]:
    """A GeoJSON FeatureCollection (CRS84, i.e. lon/lat WGS84)."""
    try:
        data = json.loads(body)
    except ValueError as exc:
        raise EmsError(f"layer is not GeoJSON: {str(body)[:200]!r}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("features"), list):
        raise EmsError(f"layer is not a FeatureCollection: {str(body)[:200]!r}")
    return data


def select_features(
    collection: dict[str, Any],
    *,
    event_types: Iterable[str] | None = (FLOOD_EVENT_TYPE,),
    notations: Iterable[str] | None = FLOOD_NOTATIONS,
) -> list[dict[str, Any]]:
    """The features of the given event types and notations (``None`` keeps all)."""
    types = set(event_types) if event_types is not None else None
    marks = set(notations) if notations is not None else None
    out = []
    for feature in collection["features"]:
        props = feature.get("properties") or {}
        if feature.get("geometry") is None:
            continue
        if types is not None and props.get("event_type") not in types:
            continue
        if marks is not None and props.get("notation") not in marks:
            continue
        out.append(feature)
    return out
