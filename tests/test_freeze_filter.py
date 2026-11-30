"""冻结时间剔除逻辑的单元测试。

只依赖 polars，不需要 awpy，因此可在无 Rust 扩展的环境下运行。

    pytest tests/test_freeze_filter.py -v
"""

from __future__ import annotations

import polars as pl

from src.analysis.common import drop_freeze_frames


def _rounds() -> pl.DataFrame:
    # 两个回合：
    #   R1: start 100, freeze_end 500, end 1000
    #   R2: start 1200, freeze_end 1600, end 2000
    return pl.DataFrame(
        {
            "round_num": [1, 2],
            "start_tick": [100, 1200],
            "freeze_end_tick": [500, 1600],
            "end_tick": [1000, 2000],
        }
    )


def _snapshots() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "tick": [50, 300, 500, 999, 1000, 1100, 1500, 1600, 1999, 2100],
            "steamid": [1] * 10,
            "x": list(range(10)),
            "y": list(range(10)),
        }
    )


def test_drops_freeze_time_frames() -> None:
    out = drop_freeze_frames(_snapshots(), _rounds())
    # 300(冻结)、1500(冻结)、50/1100/2100(不属于任何回合) 都应被剔除
    assert out["tick"].to_list() == [500, 999, 1600, 1999]


def test_boundary_is_inclusive_at_freeze_end() -> None:
    out = drop_freeze_frames(_snapshots(), _rounds())
    # freeze_end_tick 本身算作已开局，应保留
    assert 500 in out["tick"].to_list()
    assert 1600 in out["tick"].to_list()


def test_boundary_excludes_round_end() -> None:
    out = drop_freeze_frames(_snapshots(), _rounds())
    # end_tick 及之后不属于该回合
    assert 1000 not in out["tick"].to_list()


def test_keeps_original_columns() -> None:
    snaps = _snapshots()
    out = drop_freeze_frames(snaps, _rounds())
    assert out.columns == snaps.columns


def test_null_freeze_end_falls_back_to_start() -> None:
    rounds = pl.DataFrame(
        {
            "round_num": [1],
            "start_tick": [100],
            "freeze_end_tick": [None],
            "end_tick": [1000],
        }
    ).with_columns(pl.col("freeze_end_tick").cast(pl.Int32))
    snaps = pl.DataFrame({"tick": [99, 100, 999], "x": [0.0] * 3, "y": [0.0] * 3})
    out = drop_freeze_frames(snaps, rounds)
    assert out["tick"].to_list() == [100, 999]


def test_unsorted_input_is_handled() -> None:
    snaps = pl.DataFrame(
        {
            "tick": [1999, 300, 500, 999],
            "x": [0.0] * 4,
            "y": [0.0] * 4,
        }
    )
    out = drop_freeze_frames(snaps, _rounds())
    assert out["tick"].to_list() == [500, 999, 1999]


def test_empty_rounds_drops_everything() -> None:
    rounds = _rounds().head(0)
    out = drop_freeze_frames(_snapshots(), rounds)
    assert out.height == 0
    assert out.columns == _snapshots().columns
