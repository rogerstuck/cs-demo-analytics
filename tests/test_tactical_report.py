# 战术画像报告：纯函数与比分计算测试
#
# 覆盖报告里最容易出错的逻辑：百分比/比值格式化、对阵提取、
# 以及按换边拆分上下半场后的阵营比分与队伍比分。
#
# 关键回归点：awpy 的 players.side 是「最终阵营」（与开局相反），
# 开局阵营必须从第一回合快照推断，否则比分会被算反。

import polars as pl

from src.analysis.tactical_report import (
    _initial_side_map,
    _pct,
    _ratio,
    _score,
    _team_name,
)


# ---------- 格式化 ----------

def test_pct_formats_fraction_and_percent():
    assert _pct(0.72) == "72%"
    assert _pct(72) == "72%"
    assert _pct(0.0) == "0%"
    assert _pct(None) == "-"


def test_ratio_formats_kd():
    assert _ratio(1.93) == "1.93"
    assert _ratio(0.0) == "0.00"
    assert _ratio(None) == "-"


# ---------- 开局阵营 / 对阵提取 ----------

def _players_final_side() -> pl.DataFrame:
    """players 表里的 side 是「最终阵营」：Team A=CT，Team B=T（与开局相反）。"""
    return pl.DataFrame(
        {
            "steamid": [1, 2, 3, 4, 0],
            "name": ["a1", "a2", "b1", "b2", "GOTV"],
            "side": ["counter-terrorist", "counter-terrorist", "terrorist", "terrorist", None],
            "team_clan_name": ["Team A", "Team A", "Team B", "Team B", None],
            "is_spectator": [False, False, False, False, True],
            "is_bot": [False, False, False, False, False],
        }
    )


def _rounds() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "round_num": [1, 2, 3, 4],
            "start_tick": [100, 200, 300, 400],
            "end_tick": [150, 250, 350, 450],
            # R1 CT 赢（Team B），R2 T 赢（Team A），R3/R4 CT 赢（换边后 Team A 当 CT）
            "winner_side": ["counter-terrorist", "terrorist", "counter-terrorist", "counter-terrorist"],
        }
    )


def _snapshots_initial_side() -> pl.DataFrame:
    """实际开局阵营：Team A=T，Team B=CT，R3 起换边。"""
    rows = []
    for tick, a_side, b_side in [
        (100, "terrorist", "counter-terrorist"),  # R1 上半场
        (200, "terrorist", "counter-terrorist"),  # R2 上半场
        (300, "counter-terrorist", "terrorist"),  # R3 换边
        (400, "counter-terrorist", "terrorist"),  # R4 换边后
    ]:
        rows += [
            {"tick": tick, "steamid": 1, "side": a_side},
            {"tick": tick, "steamid": 2, "side": a_side},
            {"tick": tick, "steamid": 3, "side": b_side},
            {"tick": tick, "steamid": 4, "side": b_side},
        ]
    return pl.DataFrame(rows)


def test_initial_side_map_uses_first_round_not_players_side():
    """开局阵营要从第一回合快照推断，不能用 players.side（那是最终阵营）。"""
    init = _initial_side_map(_snapshots_initial_side(), _rounds(), _players_final_side())
    # Team A 开局是 T，Team B 开局是 CT —— 与 players 表的最终 side 相反
    assert init == {"terrorist": "Team A", "counter-terrorist": "Team B"}


def test_team_name_ct_first():
    assert _team_name({"counter-terrorist": "Team B", "terrorist": "Team A"}) == "Team B vs Team A"


def test_team_name_fallback_when_no_clan():
    assert _team_name({}) == "个人 demo（无战队名）"


# ---------- 比分计算（含换边） ----------

def test_score_splits_halves_on_side_switch():
    init = _initial_side_map(_snapshots_initial_side(), _rounds(), _players_final_side())
    score = _score(_rounds(), _snapshots_initial_side(), init)

    assert score["ct_wins"] == 3
    assert score["t_wins"] == 1
    assert score["half2_start"] == 3
    # Team A 开局 T：上半场 T 赢 1 + 下半场 CT 赢 2 = 3
    # Team B 开局 CT：上半场 CT 赢 1 + 下半场 T 赢 0 = 1
    assert score["team_score"] == {"Team A": 3, "Team B": 1}
