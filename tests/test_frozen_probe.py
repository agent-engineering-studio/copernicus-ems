"""The frozen-embedding harness of issue #32, on synthetic chips: no model, no network."""

from __future__ import annotations

import math

import numpy as np
import pytest

from benchmarks import frozen_probe as fp
from copernicus_ems.ml import DRY, FLOODED, IGNORE, Scores

SIZE = 32
PATCH = 8


def _chip(
    activation: str, seed: int, *, independent: bool = True, informative: bool = True
) -> fp.ProbeChip:
    """Two bands in dB; flooded patches are dark when ``informative``, random otherwise."""
    rng = np.random.default_rng(seed)
    wet = rng.random((SIZE // PATCH, SIZE // PATCH)) < 0.3
    labels = np.repeat(np.repeat(np.where(wet, FLOODED, DRY), PATCH, 0), PATCH, 1).astype(np.uint8)
    labels[:, :2] = IGNORE
    dark = wet if informative else rng.random(wet.shape) < 0.3
    level = np.repeat(np.repeat(np.where(dark, -22.0, -9.0), PATCH, 0), PATCH, 1)
    image = np.stack([level, level - 6.0]) + rng.normal(0, 0.5, (2, SIZE, SIZE))
    return fp.ProbeChip(activation, image, labels, independent)


def _chips(**kwargs: bool) -> list[fp.ProbeChip]:
    return [
        _chip(code, seed * 10 + k, independent=k % 2 == 0, **kwargs)
        for seed, code in enumerate(("EMSR664", "EMSR795", "EMSR843"))
        for k in range(4)
    ]


def test_stub_embedder_shape_and_values() -> None:
    images = np.arange(2 * 3 * 17 * 16, dtype=np.float64).reshape(2, 3, 17, 16)
    emb = fp.BandStatsEmbedder(patch=8)(images)
    assert emb.shape == (2, 2, 2, 6)
    assert emb[0, 0, 0, 0] == pytest.approx(images[0, 0, :8, :8].mean())
    assert emb[0, 0, 0, 3] == pytest.approx(images[0, 0, :8, :8].std())


def test_patch_targets_leave_out_unobserved() -> None:
    labels = np.full((4, 4), IGNORE, dtype=np.uint8)
    labels[:2, :2] = [[FLOODED, DRY], [DRY, IGNORE]]
    share, observed = fp.patch_targets(labels, 2)
    assert observed.tolist() == [[True, False], [False, False]]
    assert share[0, 0] == pytest.approx(1 / 3)


def test_fit_ridge_recovers_a_line() -> None:
    x = np.linspace(-1, 1, 50)[:, None]
    w = fp.fit_ridge(x, 2 * x[:, 0] + 0.5, ridge=1e-9)
    assert w == pytest.approx([2.0, 0.5], abs=1e-6)


def test_fit_ridge_constant_feature() -> None:
    w = fp.fit_ridge(np.ones((5, 1)), np.full(5, 0.2), ridge=1.0)
    assert w == pytest.approx([0.0, 0.2])


def test_score_matches_the_library_contingency() -> None:
    labels = np.array([[FLOODED, DRY], [IGNORE, FLOODED]], dtype=np.uint8)
    pred = np.array([[True, True], [True, False]])
    s = fp.score(pred, labels, 0.0016)
    assert (s.hits, s.misses, s.false_alarms, s.correct_negatives) == (1, 1, 1, 0)
    assert s.unobserved_predicted == 1


def test_predict_pads_the_edge_dry() -> None:
    out = fp.predict(np.ones((1, 1, 1)), np.array([0.0, 0.7]), 2, (3, 3))
    assert out[:2, :2].tolist() == [[0.7, 0.7], [0.7, 0.7]]
    assert out[2].tolist() == [0.0, 0.0, 0.0]


def test_informative_embeddings_pass_the_gate() -> None:
    result = fp.leave_one_activation_out(_chips(), fp.BandStatsEmbedder(patch=PATCH))
    assert [f.activation for f in result.folds] == ["EMSR664", "EMSR795", "EMSR843"]
    assert all(f.chips == 4 for f in result.folds)
    assert result.independent.csi > 0.9
    assert result.same_image.csi > 0.9
    assert fp.gate(result) == "go"


def test_uninformative_embeddings_fail_the_gate() -> None:
    result = fp.leave_one_activation_out(
        _chips(informative=False), fp.BandStatsEmbedder(patch=PATCH)
    )
    assert fp.gate(result) == "no-go"


def test_one_fold_cannot_carry_the_gate() -> None:
    good = Scores(90, 10, 0, 100, 0, 0.0016)
    bad = Scores(1, 99, 0, 100, 0, 0.0016)
    folds = tuple(
        fp.FoldResult(code, 1, s, Scores.zero())
        for code, s in (("A", good), ("B", bad), ("C", bad))
    )
    result = fp.ProbeResult(folds)
    assert result.independent.csi > fp.BASELINE_CSI + 0.05
    assert fp.gate(result) == "no-go"
    assert fp.gate(result, min_fold_share=0.3) == "go"


def test_no_independent_flood_is_not_measured() -> None:
    chips = [_chip(code, i, independent=False) for i, code in enumerate(("A", "B"))]
    result = fp.leave_one_activation_out(chips, fp.BandStatsEmbedder(patch=PATCH))
    assert math.isnan(result.independent.csi)
    assert fp.gate(result) == "not-measured"


def test_any_callable_with_a_patch_is_an_embedder() -> None:
    class Constant:
        patch = PATCH

        def __call__(self, images: fp.FloatArray) -> fp.FloatArray:
            n, _, h, w = images.shape
            return np.ones((n, h // PATCH, w // PATCH, 4))

    result = fp.leave_one_activation_out(_chips(), Constant())
    assert len(result.folds) == 3


def test_bad_inputs() -> None:
    with pytest.raises(ValueError, match="no chips"):
        fp.leave_one_activation_out([], fp.BandStatsEmbedder())
    with pytest.raises(ValueError, match="two activations"):
        fp.leave_one_activation_out([_chip("A", 0)], fp.BandStatsEmbedder(patch=PATCH))
