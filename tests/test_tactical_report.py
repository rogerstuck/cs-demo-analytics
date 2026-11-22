# 战术画像报告：纯函数与比分计算测试
#
# 覆盖报告里最容易出错的逻辑：百分比/比值格式化、对阵提取、
# 以及按换边拆分上下半场后的阵营比分与队伍比分。

import polars as pl

from src.analysis.tactical_report import _pct, _ratio, _score, _team_name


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


# ---------- 对阵提取 ----------

def _players() -> pl.DataFrame:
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


def test_team_name_ct_then_t():
    assert _team_name(_players()) == "Team A vs Team B"


def test_team_name_fallback_when_no_clan():
    df = _players().with_columns(pl.lit(None, dtype=pl.String).alias("team_clan_name"))
    assert _team_name(df) == "个人 demo（无战队名）"


# ---------- 比分计算（含换边） ----------

def _rounds() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "round_num": [1, 2, 3, 4],
            "start_tick": [100, 200, 300, 400],
            "end_tick": [150, 250, 350, 450],
            # R1 CT 赢（Team A），R2 T 赢（Team B），R3/R4 CT 赢（换边后 Team B 当 CT）
            "winner_side": ["counter-terrorist", "terrorist", "counter-terrorist", "counter-terrorist"],
        }
    )


def _snapshots() -> pl.DataFrame:
    rows = []
    for tick, a_side, b_side in [
        (100, "counter-terrorist", "terrorist"),  # R1 上半场
        (200, "counter-terrorist", "terrorist"),  # R2 上半场
        (300, "terrorist", "counter-terrorist"),  # R3 换边
        (400, "terrorist", "counter-terrorist"),  # R4 换边后
    ]:
        rows += [
            {"tick": tick, "steamid": 1, "side": a_side},
            {"tick": tick, "steamid": 2, "side": a_side},
            {"tick": tick, "steamid": 3, "side": b_side},
            {"tick": tick, "steamid": 4, "side": b_side},
        ]
    return pl.DataFrame(rows)


def test_score_splits_halves_on_side_switch():
    score = _score(_rounds(), _players(), _snapshots())

    assert score["ct_wins"] == 3
    assert score["t_wins"] == 1
    assert score["half2_start"] == 3
    # Team A 初始 CT：上半场 CT 赢 1 + 下半场 T 赢 0 = 1
    # Team B 初始 T：上半场 T 赢 1 + 下半场 CT 赢 2 = 3
    assert score["team_score"] == {"Team A": 1, "Team B": 3}
