"""Frozen-embedding baseline for Sentinel-1 flood chips: the harness of issue #32.

A pretrained Earth-observation encoder (TerraMind, Clay, ...) is used **frozen**:
it turns each chip into one embedding per patch, a ridge regression on those
embeddings predicts the flooded share of each patch, and the prediction is
scored like notebook 07: leave one activation out, inside the observation
mask, independent labels apart from labels drawn on the same radar image.

No model is downloaded here. :class:`BandStatsEmbedder` is a stub (the mean and
the spread of each band per patch) that stands in for an encoder in the tests
and is the floor a real encoder has to clear. A real encoder is any callable
that satisfies :class:`Embedder`; wrapping one (TerraTorch, a GPU) is the
notebook's job, not the library's. See ``docs/eo-finetuning-estimate.md``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

import numpy as np
import numpy.typing as npt

from copernicus_ems.ml import DRY, FLOODED, IGNORE, Scores

FloatArray = npt.NDArray[np.float64]

BASELINE_CSI = 0.228
"""Notebook 07: independent labels, any map of the radar image, leave one activation out."""

PIXEL_AREA_40M_KM2 = 0.04**2

Verdict = Literal["go", "no-go", "not-measured"]


class Embedder(Protocol):
    """A frozen encoder: ``(N, C, H, W)`` images to ``(N, H // patch, W // patch, D)``."""

    @property
    def patch(self) -> int: ...

    def __call__(self, images: FloatArray) -> FloatArray: ...


@dataclass(frozen=True, slots=True)
class ProbeChip:
    """One chip: the bands (``C, H, W``), the tri-state labels (``H, W``) and their origin.

    ``independent`` is false when the EMS map was drawn on the same Sentinel-1
    image the encoder sees (``made_from`` lists Sentinel-1): those labels share
    pixels with the input and are scored apart.
    """

    activation: str
    image: FloatArray
    labels: npt.NDArray[np.uint8]
    independent: bool


@dataclass(frozen=True, slots=True)
class BandStatsEmbedder:
    """The stub encoder: per patch, the mean and the standard deviation of every band."""

    patch: int = 16

    def __call__(self, images: FloatArray) -> FloatArray:
        n, c, h, w = images.shape
        rows, cols = h // self.patch, w // self.patch
        tiles = images[:, :, : rows * self.patch, : cols * self.patch].reshape(
            n, c, rows, self.patch, cols, self.patch
        )
        mean = tiles.mean(axis=(3, 5))
        std = tiles.std(axis=(3, 5))
        return np.concatenate([mean, std], axis=1).transpose(0, 2, 3, 1)


@dataclass(frozen=True, slots=True)
class FoldResult:
    """The chips of one activation, scored by a probe trained on all the others."""

    activation: str
    chips: int
    independent: Scores
    same_image: Scores


@dataclass(frozen=True, slots=True)
class ProbeResult:
    folds: tuple[FoldResult, ...]

    @property
    def independent(self) -> Scores:
        return sum((f.independent for f in self.folds), Scores.zero())

    @property
    def same_image(self) -> Scores:
        return sum((f.same_image for f in self.folds), Scores.zero())


def patch_targets(
    labels: npt.NDArray[np.uint8], patch: int
) -> tuple[FloatArray, npt.NDArray[np.bool_]]:
    """Flooded share of the observed pixels of each patch, and which patches have any."""
    rows, cols = labels.shape[0] // patch, labels.shape[1] // patch
    tiles = labels[: rows * patch, : cols * patch].reshape(rows, patch, cols, patch)
    wet = (tiles == FLOODED).sum(axis=(1, 3))
    observed = (tiles != IGNORE).sum(axis=(1, 3))
    share = np.divide(wet, observed, out=np.zeros(wet.shape), where=observed > 0)
    return share, observed > 0


def fit_ridge(features: FloatArray, target: FloatArray, ridge: float) -> FloatArray:
    """Closed-form ridge regression with an unpenalised intercept: the weights, intercept last."""
    mean = features.mean(axis=0)
    std = features.std(axis=0)
    std[std == 0] = 1.0
    x = (features - mean) / std
    gram = x.T @ x + ridge * np.eye(x.shape[1])
    w = np.linalg.solve(gram, x.T @ (target - target.mean()))
    return np.concatenate([w / std, [target.mean() - float(mean / std @ w)]])


def predict(
    embedding: FloatArray, weights: FloatArray, patch: int, shape: tuple[int, int]
) -> npt.NDArray[np.float64]:
    """The patch scores of one chip, repeated over its pixels (``shape``); the edge is 0."""
    share = embedding @ weights[:-1] + weights[-1]
    pixels = np.repeat(np.repeat(share, patch, axis=0), patch, axis=1)
    out = np.zeros(shape)
    out[: pixels.shape[0], : pixels.shape[1]] = pixels
    return out


def score(
    flooded: npt.NDArray[np.bool_], labels: npt.NDArray[np.uint8], pixel_area_km2: float
) -> Scores:
    """The contingency table of :func:`copernicus_ems.ml.evaluate`, on bare arrays."""
    wet = labels == FLOODED
    dry = labels == DRY
    return Scores(
        hits=int(np.count_nonzero(flooded & wet)),
        misses=int(np.count_nonzero(~flooded & wet)),
        false_alarms=int(np.count_nonzero(flooded & dry)),
        correct_negatives=int(np.count_nonzero(~flooded & dry)),
        unobserved_predicted=int(np.count_nonzero(flooded & (labels == IGNORE))),
        pixel_area_km2=pixel_area_km2,
    )


def leave_one_activation_out(
    chips: Sequence[ProbeChip],
    embedder: Embedder,
    *,
    ridge: float = 1.0,
    threshold: float = 0.5,
    pixel_area_km2: float = PIXEL_AREA_40M_KM2,
) -> ProbeResult:
    """Each activation is the test once; the probe is trained on every chip of the others."""
    if not chips:
        raise ValueError("no chips")
    embeddings = embedder(np.stack([c.image for c in chips]).astype(np.float64))
    targets = [patch_targets(c.labels, embedder.patch) for c in chips]
    folds = []
    for activation in sorted({c.activation for c in chips}):
        train = [i for i, c in enumerate(chips) if c.activation != activation]
        test = [i for i, c in enumerate(chips) if c.activation == activation]
        if not train:
            raise ValueError("leave-one-activation-out needs at least two activations")
        x = np.concatenate([embeddings[i][targets[i][1]] for i in train])
        y = np.concatenate([targets[i][0][targets[i][1]] for i in train])
        weights = fit_ridge(x, y, ridge)
        independent = same_image = Scores.zero(pixel_area_km2)
        for i in test:
            chip = chips[i]
            flooded = predict(embeddings[i], weights, embedder.patch, chip.labels.shape) >= (
                threshold
            )
            scores = score(flooded, chip.labels, pixel_area_km2)
            if chip.independent:
                independent += scores
            else:
                same_image += scores
        folds.append(FoldResult(activation, len(test), independent, same_image))
    return ProbeResult(tuple(folds))


def gate(
    result: ProbeResult,
    *,
    baseline: float = BASELINE_CSI,
    margin: float = 0.05,
    min_fold_share: float = 0.5,
) -> Verdict:
    """GO only if the pooled independent CSI beats ``baseline`` by ``margin`` **and** at
    least ``min_fold_share`` of the folds with independent flood beat ``baseline``: one
    activation (EMSR664 holds most of the independent flood) must not carry it alone.

    ``not-measured`` when no fold has independent flood: never a zero, never a NO-GO.
    """
    scored = [f for f in result.folds if f.independent.hits + f.independent.misses > 0]
    if not scored:
        return "not-measured"
    pooled = result.independent.csi
    beaten = sum(1 for f in scored if f.independent.csi > baseline)
    if pooled >= baseline + margin and beaten / len(scored) >= min_fold_share:
        return "go"
    return "no-go"
