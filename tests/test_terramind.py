"""The TerraMind measurement on synthetic scenes: no model, no network."""

from __future__ import annotations

import numpy as np
import pytest

from benchmarks import terramind as tm
from copernicus_ems.ml import Scores


def _unit(activation: str, seed: int, *, independent: bool = True) -> tm.Unit:
    rng = np.random.default_rng(seed)
    wet = np.kron(rng.random((5, 4)) < 0.3, np.ones((16, 16))).astype(bool)[:72, :60]
    before = rng.normal(-9, 1, (2, *wet.shape))
    now = before + np.where(wet, -9, 0) + rng.normal(0, 1, (2, *wet.shape))
    valid = np.ones(wet.shape, dtype=bool)
    valid[:3] = False
    observed = valid.copy()
    observed[:, :5] = False
    bands = np.concatenate([now, before]).astype(np.float32)
    return tm.Unit(
        f"{activation}_{seed}", activation, bands, valid, wet & observed, observed, independent
    )


def _stub(block: tm.Floats) -> tm.Floats:
    b, c, h, w = block.shape
    p = block.reshape(b, c, h // 16, 16, w // 16, 16)
    return np.concatenate([p.mean((3, 5)), p.std((3, 5))], axis=1).transpose(0, 2, 3, 1)


def _prepared(n: int = 4) -> list[tm.Prepared]:
    units = [_unit(a, i) for i, a in enumerate(tm.ACTIVATIONS[:n])]
    return [tm.prepare(u, tm.embed_unit(u, _stub, "S1GRD")[0]) for u in units]


def test_one_tile_per_call_and_both_passes() -> None:
    shapes: list[tuple[int, ...]] = []

    def spy(block: tm.Floats) -> tm.Floats:
        shapes.append(block.shape)
        return _stub(block)

    unit = _unit("EMSR659", 0)
    emb, n = tm.embed_unit(unit, spy, "S1GRD")
    assert n == 1
    assert shapes == [(1, 2, 224, 224)] * 2
    assert emb.shape == (5, 4, 8)


def test_a_wrong_embedding_shape_is_refused() -> None:
    with pytest.raises(ValueError, match="unexpected embedding shape"):
        tm.embed_unit(_unit("EMSR659", 0), lambda b: np.zeros((1, 3, 3, 2), np.float32), "S1GRD")


def test_fit_from_gram_equals_ridge_on_the_full_matrix() -> None:
    p = _prepared(1)[0]
    x = np.column_stack([p.pixels, p.patches[p.patch_of]]).astype(np.float64)
    sd = x.std(axis=0)
    keep = np.flatnonzero(sd > 1e-6)
    z = (x[:, keep] - x[:, keep].mean(0)) / sd[keep]
    y = p.wet - p.wet.mean()
    n = len(y)
    direct = z @ np.linalg.solve(z.T @ z / n + tm.RIDGE * np.eye(len(keep)), z.T @ y / n)
    w = tm.fit(tm.gram(p), 1 + keep)
    assert w[0] + x[:, keep] @ w[1:] == pytest.approx(direct + p.wet.mean(), abs=1e-6)


def test_threshold_grid_equals_the_direct_count() -> None:
    train = _prepared(3)
    t, tp, _ = tm.tune_thresholds(train)

    def csi(a: float, b: float) -> float:
        hits = false = wet = 0
        for p in train:
            found = (p.pixels[:, 0] < a) & (p.pixels[:, 2] >= b)
            hits += int((found & p.wet).sum())
            false += int((found & ~p.wet).sum())
            wet += int(p.wet.sum())
        return hits / (wet + false)

    grid = [(a, b) for a in np.arange(-22, -10, 0.5) for b in np.arange(-22, -8, 1.0)]
    assert csi(t, tp) == max(csi(a, b) for a, b in grid)


def test_unobserved_pixels_never_count() -> None:
    p = _prepared(1)[0]
    scores = tm.tally(np.ones(p.unit.observed.shape, dtype=bool), p.unit)
    assert scores.hits + scores.false_alarms == p.unit.observed.sum()


def test_cross_validation_finds_an_easy_flood() -> None:
    folds = tm.cross_validate(_prepared())
    assert set(folds) == {"A", "B", "C", "D"}
    assert all(tm.pooled(folds, m).csi > 0.5 for m in "ABC")


def _scores(csi: float, far: float) -> Scores:
    """1000 flooded pixels with the wanted CSI and FAR."""
    hits = csi * 1000 / (1 - csi * far / (1 - far))
    return Scores(round(hits), round(1000 - hits), round(hits * far / (1 - far)), 0, 0, tm.KM2)


def _folds(a: list[Scores], c: list[Scores]) -> tm.Folds:
    names = ("EMSR664", "EMSR795", "EMSR843")
    return {
        m: {n: {True: s} for n, s in zip(names, v, strict=True)} for m, v in (("A", a), ("C", c))
    }


def test_a_clear_gain_is_a_go() -> None:
    folds = _folds([_scores(0.3, 0.4)] * 3, [_scores(0.45, 0.3)] * 3)
    assert tm.verdict(folds, baselines=("A",))[0] == "go"


def test_higher_far_vetoes_a_higher_csi() -> None:
    """Three folds of issue limen#1072: 40/60/46 % false alarms against 60/40/80 % recall."""
    base = [Scores(20, 80, 5, 0, 0, tm.KM2)] * 3
    model = [
        Scores(60, 40, 40, 0, 0, tm.KM2),
        Scores(40, 60, 60, 0, 0, tm.KM2),
        Scores(80, 20, 68, 0, 0, tm.KM2),
    ]
    decision, checks = tm.verdict(_folds(base, model), baselines=("A",))
    assert checks["csi"] is True
    assert checks["far"] is False
    assert decision == "no-go"


def test_a_gain_that_lives_only_in_emsr664_is_a_no_go() -> None:
    base = [_scores(0.3, 0.4)] * 3
    model = [Scores(9000, 1000, 100, 0, 0, tm.KM2), _scores(0.31, 0.4), _scores(0.31, 0.4)]
    decision, checks = tm.verdict(_folds(base, model), baselines=("A",))
    assert checks["csi"] is True
    assert checks["without EMSR664"] is False
    assert decision == "no-go"


def test_two_floods_are_inconclusive() -> None:
    dry = Scores(0, 0, 5, 100, 0, tm.KM2)
    folds = _folds([_scores(0.3, 0.4)] * 2 + [dry], [_scores(0.6, 0.1)] * 2 + [dry])
    assert tm.verdict(folds, baselines=("A",))[0] == "inconclusive"
