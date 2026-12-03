"""战术模式挖掘（站位热点聚类 + 开局节奏）的单元测试。

只依赖 polars / numpy / scikit-learn，不依赖 awpy，因此可在无 Rust 扩展的环境下运行：

    pytest tests/test_tactics.py -v
"""

from __future__ import annotations

import numpy as np
import polars as pl

from src.analysis.tactics import (
    characterize_hotspots,
    cluster_hotspots,
    compute_opening_tempo,
)


# ---------- 站位热点聚类 ----------

def _movement() -> pl.DataFrame:
    """三个相距很远、各自聚集的站位簇。

    - 簇 0：(0, 0)，CT
    - 簇 1：(1000, 1000)，T
    - 簇 2：(0, 1000)，CT
    """
    rng = np.random.default_rng(7)
    rows = []
    for cx, cy, side in [
        (0.0, 0.0, "counter-terrorist"),
        (1000.0, 1000.0, "terrorist"),
        (0.0, 1000.0, "counter-terrorist"),
    ]:
        for _ in range(50):
            rows.append(
                {
                    "x": float(cx + rng.normal(0, 5)),
                    "y": float(cy + rng.normal(0, 5)),
                    "z": 0.0,
                    "side": side,
                    "velocity": 0.0,
                    "equipment_value": 3000.0,
                }
            )
    return pl.DataFrame(rows)


def test_cluster_hotspots_finds_three_clusters():
    df = _movement()
    labels = cluster_hotspots(
        list(zip(df["x"].to_list(), df["y"].to_list())), eps=50.0, min_samples=10
    )
    n_clusters = len(set(labels) - {-1})
    assert n_clusters == 3
    assert len(labels) == df.height


def test_cluster_hotspots_rejects_bad_shape():
    try:
        cluster_hotspots([(0, 0, 0)], eps=10, min_samples=1)
        raise AssertionError("应当对非 (n,2) 输入抛 ValueError")
    except ValueError:
        pass


def test_cluster_hotspots_empty_input():
    labels = cluster_hotspots([], eps=10, min_samples=1)
    assert labels.shape == (0,)


def test_characterize_hotspots_stats():
    df = _movement()
    labels = cluster_hotspots(
        list(zip(df["x"].to_list(), df["y"].to_list())), eps=50.0, min_samples=10
    )
    stats = characterize_hotspots(df, labels)

    assert stats.height == 3
    assert set(stats.columns) == {
        "cluster",
        "x_center",
        "y_center",
        "z_center",
        "n",
        "ct_share",
        "mean_velocity",
        "mean_equipment",
        "dominant_side",
    }
    # 每个簇 50 帧
    assert stats["n"].to_list() == [50, 50, 50]

    # 用中心坐标定位簇：x≈0 的两个簇是 CT，x≈1000 的是 T
    for row in stats.iter_rows(named=True):
        if abs(row["x_center"]) < 200:
            assert row["ct_share"] == 1.0
            assert row["dominant_side"] == "CT"
        else:
            assert row["ct_share"] == 0.0
            assert row["dominant_side"] == "T"


def test_characterize_hotspots_length_mismatch():
    df = _movement()
    try:
        characterize_hotspots(df, np.array([0, 1]))
        raise AssertionError("行数与标签长度不一致时应抛 ValueError")
    except ValueError:
        pass


def test_characterize_hotspots_all_noise_is_empty():
    df = _movement()
    stats = characterize_hotspots(df, np.full(df.height, -1, dtype=np.int64))
    assert stats.height == 0
    assert set(stats.columns) == {
        "cluster",
        "x_center",
        "y_center",
        "z_center",
        "n",
        "ct_share",
        "mean_velocity",
        "mean_equipment",
        "dominant_side",
    }


# ---------- 开局节奏 ----------

def _rounds() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "round_num": [1, 2],
            "start_tick": [100, 1000],
            "freeze_end_tick": [500, 1400],
            "end_tick": [900, 1900],
            "winner_side": ["counter-terrorist", "terrorist"],
        }
    )


def _kills() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "tick": [600, 700, 1500],
            "attacker_side": ["terrorist", "counter-terrorist", "terrorist"],
            "victim_side": ["counter-terrorist", "terrorist", "counter-terrorist"],
        }
    )


def test_compute_opening_tempo_picks_first_kill_per_round():
    out = compute_opening_tempo(_kills(), _rounds(), tick_rate=64.0)

    assert out["round_num"].to_list() == [1, 2]
    assert out["first_kill_tick"].to_list() == [600, 1500]
    # R1: (600 - 500) / 64 = 1.5625 → 1.56
    # R2: (1500 - 1400) / 64 = 1.5625 → 1.56
    assert out["sec_to_first_kill"].to_list() == [1.56, 1.56]
    assert out["attacker_side"].to_list() == ["terrorist", "terrorist"]
    assert out["victim_side"].to_list() == ["counter-terrorist", "counter-terrorist"]


def test_compute_opening_tempo_skips_round_without_kill():
    rounds = pl.DataFrame(
        {
            "round_num": [1, 2],
            "start_tick": [100, 1000],
            "freeze_end_tick": [500, 1400],
            "end_tick": [900, 1900],
            "winner_side": ["counter-terrorist", "terrorist"],
        }
    )
    # 只有 R1 有一次击杀，R2 无击杀
    kills = pl.DataFrame(
        {"tick": [600], "attacker_side": ["terrorist"], "victim_side": ["counter-terrorist"]}
    )
    out = compute_opening_tempo(kills, rounds, tick_rate=64.0)
    assert out["round_num"].to_list() == [1]


def test_compute_opening_tempo_ignores_bot_rounds_via_caller():
    # compute_opening_tempo 本身不剔除 bot（由 load_table 在上层负责），
    # 这里只验证它对传入数据不做额外假设，能正确 join winner。
    out = compute_opening_tempo(_kills(), _rounds(), tick_rate=64.0)
    assert out["winner_side"].to_list() == ["counter-terrorist", "terrorist"]
