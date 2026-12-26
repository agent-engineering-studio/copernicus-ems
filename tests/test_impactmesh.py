"""The ImpactMesh measurement on synthetic tiles: no model, no network."""

from __future__ import annotations

import numpy as np
import pytest

from benchmarks import impactmesh as im
from copernicus_ems.ml import Scores


def _tile(labels: np.ndarray, *, wet: float = -20.0) -> im.Tile:
    h, w = labels.shape
    s1 = np.full((4, 2, h, w), -9.0, np.float32)
    s1[im.EVENT, 0][labels > 0] = wet
    s1[im.PRE, 0][labels == 1] = wet  # permanent water is dark before too
    s2 = np.full((4, 12, h, w), 1000.0, np.float32)
    s2[im.EVENT, 11][labels > 0] = 3000.0
    return im.Tile("EMSR1_0", s2, s1, np.zeros((h, w), np.float32), labels)


def _scores(hits: int, misses: int, false: int) -> Scores:
    return Scores(hits, misses, false, 100, 0, im.KM2)


def test_an_event_in_any_published_list_is_not_clean() -> None:
    clean, other = im.split_clean(["EMSR10_a", "EMSR1_b", "EMSR2_c"], ["EMSR1_z", "EMSR2_c"])
    assert clean == ["EMSR10_a"]
    assert other == ["EMSR1_b", "EMSR2_c"]


def test_permanent_water_and_unlabelled_pixels_are_not_scored() -> None:
    event, observed = im.scored("flood", np.array([[-1, 0, 1, 2]]))
    assert event.tolist() == [[False, False, False, True]]
    assert observed.tolist() == [[False, True, False, True]]
    event, observed = im.scored("fire", np.array([[-1, 0, 1]]))
    assert event.tolist() == [[False, False, True]]
    assert observed.tolist() == [[False, True, True]]


def test_the_radar_rule_ignores_water_that_was_there_before() -> None:
    labels = np.zeros((8, 8), np.int64)
    labels[:2], labels[4:] = 1, 2
    now, before = im.rule_inputs("flood", _tile(labels))["VV"]
    found = im.apply_rule(im.Rule("VV", 15.0, 15.0, 1), now, before)
    assert (found == (labels == 2)).all()


def test_no_data_finds_nothing() -> None:
    labels = np.full((4, 4), 2, np.int64)
    tile = _tile(labels, wet=im.NO_DATA)
    tile.s2[im.EVENT] = 0
    for name, (now, before) in im.rule_inputs("flood", tile).items():
        assert not im.apply_rule(im.Rule(name, -99.0, 99.0, 1), now, before).any()


def test_nbr_drop_is_positive_where_it_burnt() -> None:
    labels = np.zeros((4, 4), np.int64)
    labels[:2] = 1
    drop, _ = im.rule_inputs("fire", _tile(labels))["NBR drop"]
    assert drop[:2] == pytest.approx(0.5)
    assert drop[2:] == pytest.approx(0.0)


def test_the_histogram_search_equals_trying_every_pair(monkeypatch: pytest.MonkeyPatch) -> None:
    rng = np.random.default_rng(3)
    labels = rng.choice([-1, 0, 1, 2], (40, 40))
    tile = _tile(labels)
    tile.s1[:, 0] += rng.normal(0, 4, tile.s1[:, 0].shape).astype(np.float32)
    monkeypatch.setattr(im, "load_tile", lambda *_: tile)
    best = im.best_thresholds("VV", im._histograms(None, "flood", "x")["VV"])  # type: ignore[arg-type]
    event, observed = im.scored("flood", labels)
    now, before = im.rule_inputs("flood", tile)["VV"]

    def score(t: float, b: float) -> float:
        return im.csi(im.tally(im.apply_rule(im.Rule("VV", t, b, 1), now, before), event, observed))

    ts, bs = im.GRIDS["VV"]
    assert score(best.t, best.b) == pytest.approx(max(score(t, b) for t in ts for b in bs))


def test_the_primary_situation_never_reads_the_image_after_the_event() -> None:
    tile = _tile(np.zeros((4, 4), np.int64))
    tile.s1[3], tile.s2[3] = 777, 777
    late = im.model_inputs("flood", tile, "all dates")
    now = im.model_inputs("flood", tile, "primary")
    for m in ("S1RTC", "S2L2A"):
        assert now[m].shape[:3] == (1, tile.s1.shape[1] if m == "S1RTC" else 12, 4)
        assert (now[m][:, :, 3] == now[m][:, :, 2]).all()
        assert not (late[m][:, :, 3] == late[m][:, :, 2]).all()


def test_radar_only_sees_no_optical_image() -> None:
    a, b = _tile(np.zeros((4, 4), np.int64)), _tile(np.zeros((4, 4), np.int64))
    b.s2[:] = 5000
    x, y = (im.model_inputs("fire", t, "radar only") for t in (a, b))
    assert (x["S2L2A"] == y["S2L2A"]).all()


def _by(candidate: Scores, rule: Scores, n: int = 6) -> im.ByEvent:
    return {
        "primary": {f"EMSR{i}": candidate for i in range(n)},
        "rule": {f"EMSR{i}": rule for i in range(n)},
    }


def test_go_needs_every_condition() -> None:
    assert im.verdict(_by(_scores(60, 40, 20), _scores(40, 60, 40)), "primary", ["rule"])[0] == "go"


def test_a_higher_far_vetoes_whatever_the_csi() -> None:
    decision, detail = im.verdict(
        _by(_scores(60, 40, 80), _scores(40, 60, 46)), "primary", ["rule"]
    )
    assert decision == "no-go"
    assert detail["checks"]["csi"]
    assert not detail["checks"]["far"]


def test_one_large_event_cannot_carry_a_go() -> None:
    by = _by(_scores(40, 60, 40), _scores(40, 60, 40))
    by["primary"]["EMSR0"], by["rule"]["EMSR0"] = _scores(900, 100, 10), _scores(100, 900, 100)
    decision, detail = im.verdict(by, "primary", ["rule"])
    assert decision == "no-go"
    assert not detail["checks"]["without the largest"]


def test_too_few_events_is_inconclusive() -> None:
    by = _by(_scores(90, 10, 0), _scores(10, 90, 0), n=4)
    assert im.verdict(by, "primary", ["rule"])[0] == "inconclusive"
