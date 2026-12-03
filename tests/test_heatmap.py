"""热力图模块的单元测试（不依赖 awpy，awpy 绘图已延迟导入）。

覆盖 load_points 的过滤逻辑：bot 剔除、冻结帧剔除、阵营/玩家过滤、
kills 表的 role 选择。这些都是"画图前会不会静默取错数据"的关键点。
"""

from __future__ import annotations

import polars as pl
import pytest

from src.analysis.heatmap import _SIDE_MAP, load_points


def _snapshots() -> pl.DataFrame:
    # tick 100 是冻结帧；tick 200 里有一个 bot（steamid=0）
    return pl.DataFrame(
        {
            "tick": [100, 200, 200, 300],
            "steamid": [1, 1, 0, 2],
            "name": ["NiKo", "NiKo", "GOTV", "hunter"],
            "side": ["terrorist", "terrorist", "terrorist", "counter-terrorist"],
            "x": [10.0, 20.0, 99.0, 30.0],
            "y": [1.0, 2.0, 9.0, 3.0],
        }
    )


def _rounds() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "round_num": [1],
            "start_tick": [100],
            "freeze_end_tick": [150],
            "end_tick": [500],
        }
    )


def _write_snapshots(tmp_path) -> "object":
    tables = tmp_path / "tables"
    tables.mkdir()
    _snapshots().write_parquet(tables / "snapshots_1s.parquet")
    _rounds().write_parquet(tables / "rounds.parquet")
    return tmp_path


def _kills() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "tick": [1, 2],
            "attacker_steamid": [1, 0],
            "attacker_name": ["a", "b"],
            "attacker_side": ["terrorist", "terrorist"],
            "attacker_x": [10.0, 99.0],
            "attacker_y": [1.0, 9.0],
            "victim_steamid": [2, 3],
            "victim_name": ["v", "w"],
            "victim_side": ["counter-terrorist", "counter-terrorist"],
            "victim_x": [20.0, 30.0],
            "victim_y": [2.0, 3.0],
        }
    )


def test_load_points_excludes_bots_and_freeze_frames(tmp_path):
    d = _write_snapshots(tmp_path)
    pts = load_points(d, table="snapshots_1s")
    # 冻结帧 (10,1) 与 bot (99,9) 都应被剔除
    assert pts == [(20.0, 2.0), (30.0, 3.0)]


def test_load_points_include_freeze_keeps_freeze_but_drops_bots(tmp_path):
    d = _write_snapshots(tmp_path)
    pts = load_points(d, table="snapshots_1s", include_freeze=True)
    assert pts == [(10.0, 1.0), (20.0, 2.0), (30.0, 3.0)]


def test_load_points_side_filter(tmp_path):
    d = _write_snapshots(tmp_path)
    assert load_points(d, table="snapshots_1s", side="T") == [(20.0, 2.0)]
    assert load_points(d, table="snapshots_1s", side="CT") == [(30.0, 3.0)]
    # 小写别名也能正确映射
    assert load_points(d, table="snapshots_1s", side="ct") == [(30.0, 3.0)]


def test_load_points_player_filter(tmp_path):
    d = _write_snapshots(tmp_path)
    assert load_points(d, table="snapshots_1s", player="NiKo") == [(20.0, 2.0)]
    assert load_points(d, table="snapshots_1s", player="hunter") == [(30.0, 3.0)]


def test_load_points_kills_role_selection(tmp_path):
    tables = tmp_path / "tables"
    tables.mkdir()
    _kills().write_parquet(tables / "kills.parquet")

    # attacker：排除 bot（steamid=0），只剩第一行
    assert load_points(tmp_path, table="kills", role="attacker") == [(10.0, 1.0)]
    # victim：两行都是真人
    assert load_points(tmp_path, table="kills", role="victim") == [(20.0, 2.0), (30.0, 3.0)]


def test_load_points_kills_requires_role(tmp_path):
    tables = tmp_path / "tables"
    tables.mkdir()
    _kills().write_parquet(tables / "kills.parquet")
    with pytest.raises(ValueError):
        load_points(tmp_path, table="kills")


def test_load_points_unsupported_table(tmp_path):
    tables = tmp_path / "tables"
    tables.mkdir()
    # 造一张真实存在的表，让 load_points 读表后进入"暂不支持"分支
    pl.DataFrame({"tick": [1], "x": [0.0], "y": [0.0]}).write_parquet(tables / "damages.parquet")
    with pytest.raises(ValueError):
        load_points(tmp_path, table="damages")


def test_side_map_aliases():
    assert _SIDE_MAP["t"] == "terrorist"
    assert _SIDE_MAP["ct"] == "counter-terrorist"
    assert _SIDE_MAP["counter_terrorist"] == "counter-terrorist"
