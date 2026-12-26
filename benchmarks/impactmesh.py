"""The published fine-tuned TerraMind against a simple rule, on ImpactMesh.

The protocol is ``docs/terramind-impactmesh-protocol.md``, written before any score.

    python -m benchmarks.impactmesh predict DATA PUBLISHED CACHE --hazard flood [--tiles 16]
    python -m benchmarks.impactmesh score DATA PUBLISHED CACHE --hazard flood

``DATA`` holds ``data/<modality>/`` (the untarred ``test`` split), ``split/`` and ``model/``;
``PUBLISHED`` the ``train`` and ``val`` lists published with the weights. ``predict`` needs an
environment with ``terratorch`` and ``zarr``, ``score`` needs ``zarr`` and ``scipy``: none of
them is a dependency of the library.
"""

from __future__ import annotations

import argparse
import json
import re
import time
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any, Literal

import numpy as np
import numpy.typing as npt

from benchmarks.terramind import min_size, peak_mib
from copernicus_ems.ml import Scores

Floats = npt.NDArray[np.float32]
Mask = npt.NDArray[np.bool_]
Hazard = Literal["flood", "fire"]
Verdict = Literal["go", "no-go", "inconclusive"]

KM2 = 0.01**2
NO_DATA = -9999.0
PRE, EVENT = 1, 2
MIN_SIZES = (1, 4, 16, 64, 256)
#: The dates each situation reads, and whether it sees Sentinel-2.
SITUATIONS: dict[str, tuple[tuple[int, ...], bool]] = {
    "primary": ((0, 1, 2, 2), True),
    "radar only": ((0, 1, 2, 2), False),
    "all dates": ((0, 1, 2, 3), True),
}
#: The radar rule of each hazard, the only one that works under cloud.
RADAR_RULE: dict[str, str] = {"flood": "VV", "fire": "VH drop"}
LABEL = {"flood": "_annotation_flood.tif", "fire": "_annotation_wildfire.tif"}
EVENT_CLASS = {"flood": 2, "fire": 1}

#: IBM/ImpactMesh d3855b71, the code released with the weights.
STATS: dict[str, dict[str, tuple[list[float], list[float]]]] = {
    "flood": {
        "S2L2A": (
            [
                1223.128,
                1251.355,
                1423.443,
                1408.984,
                1786.818,
                2448.316,
                2685.642,
                2745.795,
                2817.936,
                3194.081,
                1964.659,
                1399.317,
            ],
            [
                2358.709,
                2227.598,
                2082.363,
                2068.519,
                2086.682,
                2003.085,
                2019.494,
                2060.309,
                2014.732,
                2992.644,
                1414.951,
                1218.357,
            ],
        ),
        "S1RTC": ([-9.98, -15.968], [4.24, 4.105]),
        "DEM": ([141.786], [189.363]),
    },
    "fire": {
        "S2L2A": (
            [
                801.325,
                861.655,
                991.636,
                1019.702,
                1366.43,
                2000.191,
                2255.338,
                2354.884,
                2481.838,
                2747.908,
                2185.777,
                1495.209,
            ],
            [
                1960.514,
                1732.936,
                1494.812,
                1384.473,
                1385.129,
                1309.367,
                1322.601,
                1352.448,
                1336.39,
                2379.374,
                1145.593,
                991.566,
            ],
        ),
        "S1RTC": ([-9.838, -15.465], [3.505, 3.422]),
        "DEM": ([412.745], [354.58]),
    },
}


@dataclass(frozen=True, slots=True)
class Tile:
    name: str
    s2: Floats  # (4 dates, 12 bands, h, w)
    s1: Floats  # (4 dates, VV VH, h, w), dB
    dem: Floats  # (h, w)
    labels: npt.NDArray[np.int64]


@dataclass(frozen=True, slots=True)
class Rule:
    """``now >= t and before < b``, then patches of at least ``size`` pixels."""

    name: str
    t: float
    b: float
    size: int


def event_of(tile: str) -> str:
    found = re.match(r"EMSR\d+", tile)
    if found is None:
        raise ValueError(f"no activation in {tile!r}")
    return found.group()


def read_list(path: Path) -> list[str]:
    return [line.strip() for line in path.read_text().splitlines() if line.strip()]


def split_clean(test: Iterable[str], published: Iterable[str]) -> tuple[list[str], list[str]]:
    """Tiles of events the weights were not trained on, and the others."""
    seen = {event_of(t) for t in published}
    clean: list[str] = []
    other: list[str] = []
    for t in test:
        (other if event_of(t) in seen else clean).append(t)
    return clean, other


def load_tile(data: Path, hazard: Hazard, name: str) -> Tile:
    import rasterio
    import zarr

    def bands(modality: str) -> Floats:
        path = data / "data" / modality / f"{name}_{modality}.zarr.zip"
        x = np.asarray(zarr.open_consolidated(str(path), mode="r")["bands"][...], np.float32)
        if x.ndim != 4 or x.shape[0] != 4:
            raise ValueError(f"{path.name}: unexpected shape {x.shape}")
        return x

    with rasterio.open(data / "data" / "DEM" / f"{name}_DEM.tif") as src:
        dem = src.read(1).astype(np.float32)
    with rasterio.open(data / "data" / "MASK" / f"{name}{LABEL[hazard]}") as src:
        labels = src.read(1).astype(np.int64)
    return Tile(name, bands("S2L2A"), bands("S1RTC"), dem, labels)


def scored(hazard: Hazard, labels: npt.NDArray[np.int64]) -> tuple[Mask, Mask]:
    """``(event, observed)``: permanent water and unlabelled pixels are not observed."""
    event = labels == EVENT_CLASS[hazard]
    return event, event | (labels == 0)


def _ratio(a: Floats, b: Floats) -> Floats:
    """``(a - b) / (a + b)``, NaN where either band has no data."""
    ok = (a > 0) & (b > 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(ok, (a - b) / (a + b), np.nan).astype(np.float32)


def _radar(x: Floats) -> Floats:
    return np.where((x == NO_DATA) | (x == 0) | ~np.isfinite(x), np.nan, x).astype(np.float32)


def rule_inputs(hazard: Hazard, tile: Tile) -> dict[str, tuple[Floats, Floats]]:
    """``rule -> (now, before)``; bands B03 = 2, B8A = 8, B11 = 10, B12 = 11."""
    now, pre = tile.s2[EVENT], tile.s2[PRE]
    if hazard == "flood":
        return {
            "VV": (-_radar(tile.s1[EVENT, 0]), -_radar(tile.s1[PRE, 0])),
            "MNDWI": (_ratio(now[2], now[10]), _ratio(pre[2], pre[10])),
        }
    nothing = np.full(tile.dem.shape, -np.inf, np.float32)
    drop = _radar(tile.s1[PRE, 1]) - _radar(tile.s1[EVENT, 1])
    nbr = _ratio(pre[8], pre[11]) - _ratio(now[8], now[11])
    return {"NBR drop": (nbr, nothing), "VH drop": (drop, nothing)}


#: Thresholds tried for ``now`` and ``before``.
GRIDS: dict[str, tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]] = {
    "VV": (np.arange(10.0, 24.5, 0.5), np.arange(8.0, 24.5, 1.0)),
    "MNDWI": (np.arange(-0.6, 0.82, 0.05), np.arange(-0.6, 1.05, 0.1)),
    "NBR drop": (np.arange(-0.1, 0.82, 0.02), np.array([np.inf])),
    "VH drop": (np.arange(-2.0, 8.1, 0.25), np.array([np.inf])),
}


def apply_rule(rule: Rule, now: Floats, before: Floats) -> Mask:
    with np.errstate(invalid="ignore"):
        return min_size(np.asarray((now >= rule.t) & (before < rule.b)), rule.size)


def tally(found: Mask, event: Mask, observed: Mask) -> Scores:
    dry = observed & ~event
    return Scores(
        hits=int((found & event).sum()),
        misses=int((~found & event).sum()),
        false_alarms=int((found & dry).sum()),
        correct_negatives=int((~found & dry).sum()),
        unobserved_predicted=0,
        pixel_area_km2=KM2,
    )


def csi(s: Scores) -> float:
    return s.csi if s.hits else 0.0


def far(s: Scores) -> float:
    return s.false_alarms / (s.hits + s.false_alarms) if s.hits + s.false_alarms else 0.0


Counts = dict[str, npt.NDArray[np.int64]]


def _histograms(data: Path, hazard: Hazard, name: str) -> Counts:
    """For each rule, ``[event?, now bin, before bin]`` over the observed pixels."""
    tile = load_tile(data, hazard, name)
    event, observed = scored(hazard, tile.labels)
    out: Counts = {}
    for rule, (now, before) in rule_inputs(hazard, tile).items():
        ts, bs = GRIDS[rule]
        ok = observed & np.isfinite(now) & ~np.isnan(before)
        i = np.searchsorted(ts, now[ok], side="right")  # ts[k] <= now for k < i
        j = np.searchsorted(bs, before[ok], side="right")  # before < bs[k] for k >= j
        shape = (2, len(ts) + 1, len(bs) + 1)
        flat = np.ravel_multi_index((event[ok].astype(int), i, j), shape)
        table = np.bincount(flat, minlength=int(np.prod(shape))).reshape(shape)
        out[rule] = np.concatenate([table.ravel(), [int(event.sum())]])
    return out


def _sizes(data: Path, hazard: Hazard, rules: Sequence[Rule], name: str) -> dict[str, list[Scores]]:
    tile = load_tile(data, hazard, name)
    event, observed = scored(hazard, tile.labels)
    inputs = rule_inputs(hazard, tile)
    return {
        r.name: [
            tally(apply_rule(Rule(r.name, r.t, r.b, n), *inputs[r.name]), event, observed)
            for n in MIN_SIZES
        ]
        for r in rules
    }


def best_thresholds(rule: str, counts: npt.NDArray[np.int64]) -> Rule:
    ts, bs = GRIDS[rule]
    events = int(counts[-1])
    table = counts[:-1].reshape(2, len(ts) + 1, len(bs) + 1)
    above = table[:, ::-1].cumsum(axis=1)[:, ::-1][:, 1:]  # now >= ts[k]
    both = above.cumsum(axis=2)[:, :, : len(bs)]  # before < bs[k]
    i, j = np.unravel_index(int(np.argmax(both[1] / (events + both[0]))), both[1].shape)
    return Rule(rule, float(ts[i]), float(bs[j]), 1)


Mapper = Callable[[Callable[[str], Any], Sequence[str]], Iterable[Any]]


def calibrate(data: Path, hazard: Hazard, names: Sequence[str], run: Mapper) -> list[Rule]:
    total: Counts = {}
    for part in run(partial(_histograms, data, hazard), names):
        for k, v in part.items():
            total[k] = total[k] + v if k in total else v
    rules = [best_thresholds(k, v) for k, v in total.items()]
    sums: dict[str, list[Scores]] = {r.name: [Scores.zero(KM2)] * len(MIN_SIZES) for r in rules}
    for part in run(partial(_sizes, data, hazard, rules), names):
        for k, v in part.items():
            sums[k] = [a + b for a, b in zip(sums[k], v, strict=True)]
    out = []
    for r in rules:
        k = max(range(len(MIN_SIZES)), key=lambda i, s=sums[r.name]: csi(s[i]))  # type: ignore[misc]
        out.append(Rule(r.name, r.t, r.b, MIN_SIZES[k]))
    return out


def _test_tile(
    data: Path, hazard: Hazard, cache: Path, rules: Sequence[Rule], name: str
) -> tuple[str, dict[str, Scores]]:
    tile = load_tile(data, hazard, name)
    event, observed = scored(hazard, tile.labels)
    inputs = rule_inputs(hazard, tile)
    out = {r.name: tally(apply_rule(r, *inputs[r.name]), event, observed) for r in rules}
    with np.load(cache / hazard / f"{name}.npz") as saved:
        for situation in SITUATIONS:
            found = np.unpackbits(saved[situation]).reshape(event.shape).astype(bool)
            out[situation] = tally(found, event, observed)
    return event_of(name), out


ByEvent = dict[str, dict[str, Scores]]  # method -> event -> scores


def pooled(by: Mapping[str, Scores], without: str | None = None) -> Scores:
    return sum((s for e, s in by.items() if e != without), Scores.zero(KM2))


def verdict(
    by: ByEvent, candidate: str, rules: Sequence[str], margin: float = 0.05
) -> tuple[Verdict, dict[str, Any]]:
    """The four conditions of the protocol. A higher FAR vetoes a GO, whatever the CSI."""
    size = {e: s.hits + s.misses for e, s in by[candidate].items()}
    labelled = [e for e, n in size.items() if n]
    if len(labelled) < 5:
        return "inconclusive", {"why": "fewer than five events with a labelled area"}
    best = max(rules, key=lambda r: csi(pooled(by[r])))
    largest = max(labelled, key=lambda e: size[e])

    def beats(without: str | None) -> tuple[bool, bool]:
        x, y = pooled(by[candidate], without), pooled(by[best], without)
        return csi(x) >= csi(y) + margin, x.hits > 0 and far(x) <= far(y)

    better = [e for e in labelled if csi(by[candidate][e]) > csi(by[best][e])]
    csi_ok, far_ok = beats(None)
    checks = {
        "csi": csi_ok,
        "far": far_ok,
        "half of the events": 2 * len(better) >= len(labelled),
        "without the largest": all(beats(largest)),
    }
    detail = {
        "rule": best,
        "events": len(labelled),
        "better": len(better),
        "largest": largest,
        "checks": checks,
    }
    return ("go" if all(checks.values()) else "no-go"), detail


def model_inputs(hazard: Hazard, tile: Tile, situation: str) -> dict[str, Floats]:
    """``modality -> (1, bands, 4 dates, h, w)``, no data as raw zero like the training code."""
    dates, optical = SITUATIONS[situation]
    raw = {
        "S2L2A": tile.s2[list(dates)] if optical else np.zeros_like(tile.s2),
        "S1RTC": tile.s1[list(dates)],
        "DEM": np.repeat(tile.dem[None, None], len(dates), axis=0),
    }
    out = {}
    for m, x in raw.items():
        mean, std = (np.array(v, np.float32)[None, :, None, None] for v in STATS[hazard][m])
        clean = np.where((x == NO_DATA) | ~np.isfinite(x), np.float32(0), x)
        out[m] = ((clean - mean) / std).transpose(1, 0, 2, 3)[None].astype(np.float32)
    return out


def _model(folder: Path, hazard: Hazard, device: str) -> Callable[[dict[str, Floats]], Mask]:
    import torch
    import yaml
    from terratorch.tasks import SemanticSegmentationTask

    config = yaml.safe_load((folder / f"terramind_v1_base_impactmesh_{hazard}.yaml").read_text())
    args = config["model"]["init_args"]
    args["model_args"]["backbone_pretrained"] = False
    args.pop("tiled_inference_parameters", None)
    task = SemanticSegmentationTask(**args)
    saved = torch.load(
        folder / f"TerraMind_v1_base_ImpactMesh_{hazard}.pt", map_location="cpu", weights_only=True
    )
    task.load_state_dict(saved.get("state_dict", saved), strict=True)
    model = task.model.eval().to(device)
    torch.set_num_threads(6)

    def run(x: dict[str, Floats]) -> Mask:
        with torch.inference_mode():
            out = model({m: torch.from_numpy(v).to(device) for m, v in x.items()}).output
        return np.asarray(out.argmax(dim=1)[0].cpu().numpy() == 1)

    return run


def predict(data: Path, hazard: Hazard, cache: Path, names: Sequence[str], device: str) -> int:
    model = _model(data / "model", hazard, device)
    folder = cache / hazard
    folder.mkdir(parents=True, exist_ok=True)
    done = 0
    for name in names:
        path = folder / f"{name}.npz"
        if path.exists():
            continue
        tile = load_tile(data, hazard, name)
        found = {s: np.packbits(model(model_inputs(hazard, tile, s))) for s in SITUATIONS}
        part = path.with_suffix(".part")
        with part.open("wb") as f:
            np.savez(f, **found)  # type: ignore[arg-type]
        part.rename(path)
        done += 1
    return done


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("command", choices=("predict", "score"))
    ap.add_argument("data", type=Path)
    ap.add_argument("published", type=Path)
    ap.add_argument("cache", type=Path)
    ap.add_argument("--hazard", choices=("flood", "fire"), required=True)
    ap.add_argument("--tiles", type=int, default=None, help="stop after this many tiles")
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args(argv)
    hazard: Hazard = args.hazard
    start = time.monotonic()
    test = read_list(args.data / "split" / f"impactmesh_{hazard}_test.txt")
    published = [t for p in sorted(args.published.glob("*.txt")) for t in read_list(p)]
    if not published:
        raise SystemExit("no published list: the clean events cannot be told apart")
    clean, other = split_clean(test, published)
    report: dict[str, Any] = {"hazard": hazard, "clean tiles": len(clean), "others": len(other)}
    if args.command == "predict":
        names = clean[: args.tiles]
        report["predicted"] = predict(args.data, hazard, args.cache, names, args.device)
        report["device"] = args.device
    else:
        with ProcessPoolExecutor(args.workers) as pool:
            run: Mapper = partial(pool.map, chunksize=16)
            rules = calibrate(args.data, hazard, other, run)
            by: ByEvent = defaultdict(dict)
            test_tile = partial(_test_tile, args.data, hazard, args.cache, rules)
            for event, scores in run(test_tile, clean):
                for method, s in scores.items():
                    by[method][event] = by[method].get(event, Scores.zero(KM2)) + s
        names_ = [r.name for r in rules]
        decision, detail = verdict(by, "primary", names_)
        report |= {
            "verdict": decision,
            "detail": detail,
            "rules": [{"name": r.name, "t": r.t, "b": r.b, "size": r.size} for r in rules],
            "radar only": verdict(by, "radar only", [RADAR_RULE[hazard]]),
            "all dates": verdict(by, "all dates", names_),
            "pooled": {m: pooled(s).as_dict() for m, s in by.items()},
            "without the largest": {
                m: pooled(s, detail.get("largest")).as_dict() for m, s in by.items()
            },
            "events": {m: {e: x.as_dict() for e, x in s.items()} for m, s in by.items()},
        }
    report |= {"seconds": round(time.monotonic() - start, 1), "peak_mib": peak_mib()}
    print(json.dumps(report, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
