"""失守区域分析的单元测试（不依赖 awpy，坐标变换已延迟导入）。

覆盖 analyze() 依赖的纯函数：回合归属（assign_rounds）、首杀提取（opening_kills）、
网格离散化（pixel_to_cell）、网格填充（build_grid）。
"""

from __future__ import annotations

import numpy as np
import polars as pl

from src.analysis.lost_zones import (
    assign_rounds,
    build_grid,
    opening_kills,
    pixel_to_cell,
)


# ---------- 网格离散化 ----------

def test_pixel_to_cell_corners():
    assert pixel_to_cell(0.0, 0.0, 12) == (0, 0)
    assert pixel_to_cell(1023.0, 1023.0, 12) == (11, 11)


def test_pixel_to_cell_clamps_out_of_range():
    # 越界坐标要夹到 [0, n-1]，不能越界
    assert pixel_to_cell(-5.0, -5.0, 12) == (0, 0)
    assert pixel_to_cell(9999.0, 9999.0, 12) == (11, 11)


# ---------- 回合归属 ----------

def _rounds() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "round_num": [1, 2],
            "start_tick": [100, 400],
            "end_tick": [300, 600],
            "winner_side": ["counter-terrorist", "terrorist"],
        }
    )


def _kills() -> pl.DataFrame:
    return pl.DataFrame(
        {
            # 150/250 属 R1；350 在 R1 结束之后（应剔除）；450 属 R2；650 在 R2 之后（应剔除）
            "tick": [150, 250, 350, 450, 650],
            "attacker_steamid": [1, 1, 1, 1, 1],
        }
    )


def test_assign_rounds_joins_and_drops_out_of_round():
    out = assign_rounds(_kills(), _rounds())
    assert out["round_num"].to_list() == [1, 1, 2]
    assert out["tick"].to_list() == [150, 250, 450]


def test_assign_rounds_handles_unsorted_kills():
    kills = _kills().reverse()
    out = assign_rounds(kills, _rounds())
    assert out["tick"].to_list() == [150, 250, 450]


# ---------- 首杀提取 ----------

def test_opening_kills_picks_first_per_round():
    k = pl.DataFrame(
        {
            "round_num": [1, 1, 2, 2],
            "tick": [250, 150, 500, 450],
            "victim_steamid": [2, 3, 4, 5],
        }
    )
    out = opening_kills(k)
    assert out["round_num"].to_list() == [1, 2]
    assert out["tick"].to_list() == [150, 450]
    assert out["victim_steamid"].to_list() == [3, 5]


# ---------- 网格填充 ----------

def test_build_grid_fills_values_and_nan_for_missing():
    g = build_grid(4, {(0, 0): 1.0, (3, 3): 2.0})
    assert g.shape == (4, 4)
    assert g[0, 0] == 1.0
    assert g[3, 3] == 2.0
    assert np.isnan(g[1, 1])
