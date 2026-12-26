"""Frozen TerraMind Tiny on the Italian floods.

The protocol is ``docs/terramind-frozen-protocol.md``, written before any score.

Needs the 40 m Sentinel-1 pairs of notebook 07 and, for the embeddings, an
environment with ``terratorch``: neither is a dependency of the library.

    python -m benchmarks.terramind embed DATA CACHE WEIGHTS --modality S1GRD [--tiles 16]
    python -m benchmarks.terramind score DATA CACHE --modality S1GRD

``embed`` reads and embeds one tile at a time. ``score`` needs only numpy and scipy:
every ridge fit comes from per-activation Gram matrices, so no training set is
ever held in memory.
"""

from __future__ import annotations

import argparse
import json
import resource
import sys
import time
from collections import defaultdict
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import numpy as np
import numpy.typing as npt

from copernicus_ems.ml import FLOODED, IGNORE, Scores

Floats = npt.NDArray[np.float32]
Doubles = npt.NDArray[np.float64]
Mask = npt.NDArray[np.bool_]
Verdict = Literal["go", "no-go", "inconclusive"]

ACTIVATIONS = (
    "EMSR659",
    "EMSR664",
    "EMSR705",
    "EMSR762",
    "EMSR795",
    "EMSR800",
    "EMSR843",
    "EMSR855",
)
DOMINANT = "EMSR664"
KM2 = 0.04**2
TILE, PATCH = 224, 16
RIDGE = 0.01
MIN_SIZES = (1, 2, 4, 8, 16, 32)
N_PIXEL = 14
#: Mean and spread, in dB, of the two inputs the model was trained on (terratorch 1.2.17).
STATS = {
    "S1GRD": ((-12.599, -20.293), (5.195, 5.890)),
    "S1RTC": ((-10.93, -17.329), (4.391, 4.459)),
}


@dataclass(frozen=True, slots=True)
class Unit:
    """One radar image with its pre-event pass and every map drawn for it, merged."""

    name: str
    activation: str
    bands: Floats  # VV, VH, VV before, VH before, in dB
    valid: Mask
    wet: Mask
    observed: Mask
    independent: bool


def decibels(x: npt.ArrayLike) -> Floats:
    return np.asarray(10 * np.log10(np.maximum(np.asarray(x), 1e-6)), dtype=np.float32)


def load_units(data: Path) -> Iterator[Unit]:
    """The units of notebook 07 under the rule "any map of the image"."""
    import rasterio

    from copernicus_ems.dataset import find_pairs

    by_image: dict[Path, list[Any]] = defaultdict(list)
    for p in find_pairs(data, list(ACTIVATIONS)):
        if p.reference is not None:
            by_image[p.image].append(p)
    for image, pairs in sorted(by_image.items()):
        with rasterio.open(image) as src:
            now = src.read()
        with rasterio.open(pairs[0].reference) as src:
            before = src.read()
        valid = (now[-1] > 0) & (before[-1] > 0)
        wet, observed = np.zeros_like(valid), np.zeros_like(valid)
        same = True
        for p in pairs:
            with rasterio.open(p.labels) as src:
                labels = src.read(1)
            wet |= (labels == FLOODED) & valid
            observed |= (labels != IGNORE) & valid
            same &= any(m["sensor"] == "Sentinel-1" for m in p.meta.get("made_from", []))
        bands = np.concatenate([decibels(now[:2]), decibels(before[:2])])
        name = f"{pairs[0].activation}_{image.stem}"
        yield Unit(name, pairs[0].activation, bands, valid, wet, observed, not same)


def tiles(shape: tuple[int, int]) -> list[tuple[int, int]]:
    return [(r, c) for r in range(0, shape[0], TILE) for c in range(0, shape[1], TILE)]


def embed_unit(
    unit: Unit, encoder: Callable[[Floats], Floats], modality: str, limit: int | None = None
) -> tuple[Floats, int]:
    """``(patch rows, patch columns, 2 D)``: event and pre-event embedding, one tile per call."""
    mean, std = (np.array(v, dtype=np.float32)[:, None, None] for v in STATS[modality])
    height, width = unit.valid.shape
    grid = (-(-height // PATCH), -(-width // PATCH))
    out: Floats | None = None
    n = 0
    for r, c in tiles((height, width))[:limit]:
        inside = unit.valid[r : r + TILE, c : c + TILE]
        for k in (0, 1):
            block = np.zeros((2, TILE, TILE), dtype=np.float32)
            z = (unit.bands[2 * k : 2 * k + 2, r : r + TILE, c : c + TILE] - mean) / std
            block[:, : inside.shape[0], : inside.shape[1]] = np.where(inside, z, 0)
            e = encoder(block[None])
            if e.shape[:3] != (1, TILE // PATCH, TILE // PATCH):
                raise ValueError(f"unexpected embedding shape {e.shape}")
            if out is None:
                out = np.zeros((*grid, 2 * e.shape[3]), dtype=np.float32)
            pr, pc = r // PATCH, c // PATCH
            target = out[pr : pr + TILE // PATCH, pc : pc + TILE // PATCH]
            d = e.shape[3]
            target[..., k * d : (k + 1) * d] = e[0, : target.shape[0], : target.shape[1]]
        n += 1
    if out is None:
        raise ValueError("no tile")
    return out, n


def pixel_features(unit: Unit) -> Floats:
    """Method B: the four bands, their change, and the 5x5 mean and spread of each band."""
    from scipy.ndimage import uniform_filter

    x = np.where(unit.valid, unit.bands, np.float32(-30.0)).astype(np.float32)
    mean = np.stack([uniform_filter(b, 5) for b in x])
    square = np.stack([uniform_filter(b * b, 5) for b in x])
    spread = np.sqrt(np.maximum(square - mean * mean, 0))
    return np.concatenate([x, x[:2] - x[2:], mean, spread])


@dataclass(slots=True)
class Prepared:
    """What the folds need of a unit: the observed pixels only."""

    unit: Unit
    pixels: Floats  # (n, N_PIXEL)
    patches: Floats  # (patches, D)
    patch_of: npt.NDArray[np.int64]  # (n,)
    wet: Mask  # (n,)


def prepare(unit: Unit, embedding: Floats) -> Prepared:
    rows, cols = np.nonzero(unit.observed)
    index = (rows // PATCH) * embedding.shape[1] + cols // PATCH
    x = pixel_features(unit)[:, rows, cols].T
    flat = embedding.reshape(-1, embedding.shape[2])
    return Prepared(unit, x, flat, index, unit.wet[rows, cols])


def gram(p: Prepared) -> Doubles:
    """``ZᵀZ`` of ``Z = [1, pixel features, patch embedding, wet]`` over the observed pixels."""
    n = len(p.patches)
    count = np.bincount(p.patch_of, minlength=n).astype(np.float64)
    z = np.column_stack([np.ones(len(p.pixels)), p.pixels, p.wet]).astype(np.float64)
    e = p.patches.astype(np.float64)
    per_patch = np.stack([np.bincount(p.patch_of, z[:, j], n) for j in range(z.shape[1])])
    zz, ze, ee = z.T @ z, per_patch @ e, (e * count[:, None]).T @ e
    k, d = z.shape[1], e.shape[1]
    order = np.r_[0 : k - 1, k : k + d, k - 1]
    full = np.block([[zz, ze], [ze.T, ee]])
    return np.asarray(full[np.ix_(order, order)])


def fit(g: Doubles, columns: npt.NDArray[np.int64], ridge: float = RIDGE) -> Doubles:
    """Ridge weights on standardised features, intercept first, from a Gram matrix."""
    n = g[0, 0]
    mean, y = g[0, columns] / n, g[0, -1] / n
    cov = g[np.ix_(columns, columns)] / n - np.outer(mean, mean)
    sd = np.sqrt(np.maximum(np.diag(cov), 1e-12))
    rhs = (g[columns, -1] / n - mean * y) / sd
    w = np.linalg.solve(cov / np.outer(sd, sd) + ridge * np.eye(len(sd)), rhs) / sd
    return np.concatenate([[y - mean @ w], w])


def predict(p: Prepared, w: Doubles, use_pixels: bool, use_patches: bool) -> Floats:
    out = np.full(len(p.pixels), w[0])
    k = 1
    if use_pixels:
        out += p.pixels @ w[k : k + N_PIXEL]
        k += N_PIXEL
    if use_patches:
        out += (p.patches @ w[k:])[p.patch_of]
    return out.astype(np.float32)


def min_size(mask: Mask, n: int) -> Mask:
    from scipy.ndimage import label

    if n <= 1:
        return mask
    labelled, _ = label(mask, structure=np.ones((3, 3), dtype=bool))
    big = np.bincount(labelled.ravel()) >= n
    big[0] = False
    return np.asarray(big[labelled])


def tally(found: Mask, unit: Unit) -> Scores:
    dry = unit.observed & ~unit.wet
    return Scores(
        hits=int((found & unit.wet).sum()),
        misses=int((~found & unit.wet).sum()),
        false_alarms=int((found & dry).sum()),
        correct_negatives=int((~found & dry).sum()),
        unobserved_predicted=0,
        pixel_area_km2=KM2,
    )


def on_image(p: Prepared, values: Floats, threshold: float) -> Mask:
    out = np.zeros(p.unit.observed.shape, dtype=bool)
    out[p.unit.observed] = values >= threshold
    return out


def _csi(scores: Sequence[Scores]) -> float:
    total = sum(scores, Scores.zero(KM2))
    return total.csi if total.hits else 0.0


def tune(train: Sequence[tuple[Prepared, Floats]]) -> tuple[float, int]:
    """Threshold, then minimum patch size, by pooled CSI on out-of-fold scores."""
    values = np.concatenate([v for _, v in train])
    wet = np.concatenate([p.wet for p, _ in train])
    edges = np.linspace(-0.1, 1.1, 1201)
    hits = np.histogram(np.clip(values[wet], -0.1, 1.1), edges)[0][::-1].cumsum()[::-1]
    false = np.histogram(np.clip(values[~wet], -0.1, 1.1), edges)[0][::-1].cumsum()[::-1]
    threshold = float(edges[int(np.argmax(hits / (wet.sum() + false)))])
    masks = [(p.unit, on_image(p, v, threshold)) for p, v in train]
    size = max(MIN_SIZES, key=lambda n: _csi([tally(min_size(m, n), u) for u, m in masks]))
    return threshold, size


def tune_thresholds(train: Sequence[Prepared]) -> tuple[float, float, int]:
    """Method A: notebook 07's grid, counted from one two-dimensional histogram."""
    vt, pt = np.arange(-22, -10, 0.5), np.arange(-22, -8, 1.0)
    table = {}
    for flag in (True, False):
        vv = np.concatenate([p.pixels[p.wet == flag, 0] for p in train])
        pre = np.concatenate([p.pixels[p.wet == flag, 2] for p in train])
        # vv < t is "bin index <= position of t"; pre >= t is the reverse.
        h = np.histogram2d(
            np.searchsorted(vt, vv, side="right"),
            np.searchsorted(pt, pre, side="right"),
            bins=(np.arange(len(vt) + 2), np.arange(len(pt) + 2)),
        )[0]
        below = h.cumsum(axis=0)[: len(vt)]
        table[flag] = below[:, ::-1].cumsum(axis=1)[:, ::-1][:, 1:]
    wet = sum(int(p.wet.sum()) for p in train)
    i, j = np.unravel_index(int(np.argmax(table[True] / (wet + table[False]))), table[True].shape)
    t, tp = float(vt[i]), float(pt[j])
    masks = [(p.unit, dark(p.unit, t, tp)) for p in train]
    size = max(MIN_SIZES, key=lambda n: _csi([tally(min_size(m, n), u) for u, m in masks]))
    return t, tp, size


def dark(unit: Unit, t: float, tp: float) -> Mask:
    return np.asarray((unit.bands[0] < t) & (unit.bands[2] >= tp))


Folds = dict[str, dict[str, dict[bool, Scores]]]


def cross_validate(units: Sequence[Prepared]) -> Folds:
    """``method -> activation -> independent? -> scores``, one activation out at a time."""
    d = units[0].patches.shape[1]
    pixel, patch = np.arange(1, 1 + N_PIXEL), np.arange(1 + N_PIXEL, 1 + N_PIXEL + d)
    learned = {
        "B": (pixel, True, False),
        "C": (np.r_[pixel, patch], True, True),
        "D": (patch, False, True),
    }
    folds = sorted({p.unit.activation for p in units})
    grams = {a: sum(gram(p) for p in units if p.unit.activation == a) for a in folds}
    out: Folds = {m: {a: {} for a in folds} for m in ("A", *learned)}

    def add(method: str, p: Prepared, found: Mask) -> None:
        cell = out[method][p.unit.activation]
        key = p.unit.independent
        cell[key] = cell.get(key, Scores.zero(KM2)) + tally(found, p.unit)

    for a in folds:
        test = [p for p in units if p.unit.activation == a]
        train = [p for p in units if p.unit.activation != a]
        t, tp, size = tune_thresholds(train)
        for p in test:
            add("A", p, min_size(dark(p.unit, t, tp), size))
        for method, (columns, use_pixels, use_patches) in learned.items():

            def weights(*left_out: str, columns: Any = columns) -> Doubles:
                g = sum(grams[b] for b in folds if b not in left_out)
                return fit(np.asarray(g), columns)

            inner = {b: weights(a, b) for b in folds if b != a}
            oof = [
                (p, predict(p, inner[p.unit.activation], use_pixels, use_patches)) for p in train
            ]
            threshold, size = tune(oof)
            w = weights(a)
            for p in test:
                values = predict(p, w, use_pixels, use_patches)
                add(method, p, min_size(on_image(p, values, threshold), size))
    return out


def pooled(folds: Folds, method: str, *, without: str | None = None) -> Scores:
    """The independent labels of every activation, added up."""
    parts = [s[True] for a, s in folds[method].items() if True in s and a != without]
    return sum(parts, Scores.zero(KM2))


def verdict(
    folds: Folds, candidate: str = "C", baselines: Sequence[str] = ("A", "B"), margin: float = 0.05
) -> tuple[Verdict, dict[str, bool | str]]:
    """The four conditions of the protocol. A higher FAR vetoes a GO, whatever the CSI."""
    flooded = [
        a for a, s in folds[candidate].items() if True in s and s[True].hits + s[True].misses > 0
    ]
    if len(flooded) < 3:
        return "inconclusive", {"why": "fewer than three activations with independent flood"}
    best = max(baselines, key=lambda m: _csi([pooled(folds, m)]))
    c, b = pooled(folds, candidate), pooled(folds, best)
    cx = pooled(folds, candidate, without=DOMINANT)
    bx = pooled(folds, best, without=DOMINANT)
    better = [
        a for a in flooded if _csi([folds[candidate][a][True]]) > _csi([folds[best][a][True]])
    ]

    def beats(x: Scores, y: Scores) -> tuple[bool, bool]:
        return _csi([x]) >= _csi([y]) + margin, x.hits > 0 and _far(x) <= _far(y)

    csi_ok, far_ok = beats(c, b)
    checks: dict[str, bool | str] = {
        "baseline": best,
        "csi": csi_ok,
        "far": far_ok,
        "half of the activations": 2 * len(better) >= len(flooded),
        f"without {DOMINANT}": all(beats(cx, bx)),
    }
    return ("go" if all(v for k, v in checks.items() if k != "baseline") else "no-go"), checks


def _far(s: Scores) -> float:
    return s.false_alarms / (s.hits + s.false_alarms) if s.hits + s.false_alarms else 0.0


def _terramind(weights: Path, modality: str) -> Callable[[Floats], Floats]:
    import torch
    from terratorch import BACKBONE_REGISTRY

    torch.set_num_threads(4)
    model = BACKBONE_REGISTRY.build(
        "terramind_v1_tiny", pretrained=True, ckpt_path=str(weights), modalities=[modality]
    ).eval()

    def encode(block: Floats) -> Floats:
        with torch.inference_mode():
            out = model({modality: torch.from_numpy(block)})
        last = out[-1] if isinstance(out, (list, tuple)) else out
        side = TILE // PATCH
        return np.asarray(last.numpy().reshape(1, side, side, -1), dtype=np.float32)

    return encode


def peak_mib() -> float:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(peak / (2**20 if sys.platform == "darwin" else 2**10), 1)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)
    for name in ("embed", "score"):
        p = sub.add_parser(name)
        p.add_argument("data", type=Path)
        p.add_argument("cache", type=Path)
        if name == "embed":
            p.add_argument("weights", type=Path)
            p.add_argument("--tiles", type=int, default=None, help="stop after this many tiles")
        p.add_argument("--modality", choices=sorted(STATS), required=True)
    args = ap.parse_args(argv)
    folder = args.cache / args.modality
    start = time.monotonic()
    if args.command == "embed":
        encoder = _terramind(args.weights, args.modality)
        folder.mkdir(parents=True, exist_ok=True)
        left, done = args.tiles, 0
        for unit in load_units(args.data):
            if left is not None and left <= 0:
                break
            emb, n = embed_unit(unit, encoder, args.modality, left)
            done += n
            if left is None:
                np.save(folder / f"{unit.name}.npy", emb)
            else:
                left -= n
        report: dict[str, Any] = {"tiles": done}
    else:
        units = [prepare(u, np.load(folder / f"{u.name}.npy")) for u in load_units(args.data)]
        folds = cross_validate(units)
        decision, checks = verdict(folds)
        report = {
            "verdict": decision,
            "checks": checks,
            "pooled": {
                m: {
                    "independent": pooled(folds, m).as_dict(),
                    f"without {DOMINANT}": pooled(folds, m, without=DOMINANT).as_dict(),
                }
                for m in folds
            },
            "folds": {
                m: {
                    a: {
                        ("independent" if k else "same image"): s.as_dict() for k, s in cell.items()
                    }
                    for a, cell in by.items()
                }
                for m, by in folds.items()
            },
        }
    report |= {
        "modality": args.modality,
        "seconds": round(time.monotonic() - start, 1),
        "peak_mib": peak_mib(),
    }
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
