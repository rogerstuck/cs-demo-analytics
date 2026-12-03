"""阶段 2：战术画像报告生成器。

把已有的分析模块（热力图 / 失守区域 / 经济分类 / 玩家统计）串起来，
输入一个已解析的 demo 目录，自动生成一份 Markdown 战术画像报告。

用法：
    python -m src.analysis.tactical_report --data data/processed/<demo名>
    python -m src.analysis.tactical_report --data data/processed/<demo名> --skip-figures
"""

from __future__ import annotations

import argparse
from pathlib import Path

import polars as pl

from .common import (
    SIDE_SHORT,
    lbl,
    load_map_name,
    load_table,
    pistol_round_numbers,
    safe_stdout,
)
from .economy import build_round_economy
from .heatmap import make_heatmap
from .lost_zones import analyze as lost_zone_analyze
from .lost_zones import draw_overlay


def _pct(v: float | None) -> str:
    """把比例/百分比统一格式化成百分比字符串。"""
    if v is None:
        return "-"
    if -0.0001 <= v <= 1.0001:
        return f"{v * 100:.0f}%"
    return f"{v:.0f}%"


def _ratio(v: float | None) -> str:
    if v is None:
        return "-"
    return f"{v:.2f}"


def _initial_side_map(snapshots: pl.DataFrame, rounds: pl.DataFrame, players: pl.DataFrame) -> dict[str, str]:
    """开局阵营 → 队名。

    awpy 的 ``players.side`` 记录的是**最终阵营**（每场换边一次，与开局相反），
    不能用来判断谁先当 CT/T。这里改用第一回合快照里的实际阵营推断。
    """
    first = rounds.sort("start_tick").row(0, named=True)
    fs = snapshots.filter(
        (pl.col("tick") >= first["start_tick"]) & (pl.col("tick") <= first["end_tick"])
    )
    if fs.height == 0:
        fs = snapshots.filter(pl.col("tick") == snapshots["tick"].min())
    sid2side = dict(zip(fs["steamid"].to_list(), fs["side"].to_list()))

    real = players.filter(pl.col("team_clan_name").is_not_null())
    out: dict[str, str] = {}
    seen: set[str] = set()
    for row in real.select(["steamid", "team_clan_name"]).iter_rows(named=True):
        sid, clan = row["steamid"], row["team_clan_name"]
        if clan in seen:
            continue
        side = sid2side.get(sid)
        if side in ("counter-terrorist", "terrorist"):
            out[side] = clan
            seen.add(clan)
    return out


def _team_name(init_map: dict[str, str]) -> str:
    """对阵双方队名（开局 CT 在前），无战队名时回退。"""
    ct = init_map.get("counter-terrorist")
    t = init_map.get("terrorist")
    if not ct and not t:
        return "个人 demo（无战队名）"
    if ct == t:
        return ct
    return f"{ct} vs {t}"


def _score(rounds: pl.DataFrame, snapshots: pl.DataFrame, init_map: dict[str, str]) -> dict:
    """计算阵营比分与队伍比分（按换边拆分上下半场）。"""
    ct_wins = rounds.filter(pl.col("winner_side") == "counter-terrorist").height
    t_wins = rounds.filter(pl.col("winner_side") == "terrorist").height

    pistols = pistol_round_numbers(snapshots, rounds)
    half2_start = pistols[1] if len(pistols) >= 2 else None

    team_score: dict[str, int] = {}
    ct_team = init_map.get("counter-terrorist")
    t_team = init_map.get("terrorist")
    if half2_start is not None and ct_team and t_team:
        first = rounds.filter(pl.col("round_num") < half2_start)
        second = rounds.filter(pl.col("round_num") >= half2_start)
        team_score[ct_team] = (
            first.filter(pl.col("winner_side") == "counter-terrorist").height
            + second.filter(pl.col("winner_side") == "terrorist").height
        )
        team_score[t_team] = (
            first.filter(pl.col("winner_side") == "terrorist").height
            + second.filter(pl.col("winner_side") == "counter-terrorist").height
        )

    return {
        "ct_wins": ct_wins,
        "t_wins": t_wins,
        "init_map": init_map,
        "half2_start": half2_start,
        "team_score": team_score,
    }


def _players_table(stats: pl.DataFrame, players: pl.DataFrame) -> str:
    """生成玩家表现 Markdown 表格。"""
    cols = [
        "name", "team", "rounds_played", "kills", "deaths", "assists",
        "adr", "kast", "opening_kills", "opening_deaths", "headshot_pct",
    ]
    p = players.filter(pl.col("team_clan_name").is_not_null()).select(["steamid", "team_clan_name", "side"])
    df = stats.join(p, on="steamid", how="inner")
    # 按队名与击杀排序
    df = df.sort(["team_clan_name", "kills"], descending=[False, True])

    lines = ["| 选手 | 队伍 | R | K | D | A | K/D | ADR | KAST | 首杀 | 首死 | 首杀率 | HS% |",
             "|------|------|---|---|---|---|-----|-----|------|------|------|--------|-----|"]
    for row in df.iter_rows(named=True):
        r = row["rounds_played"] or 0
        kd = row["kills"] / row["deaths"] if row["deaths"] else float(row["kills"])
        okr = row["opening_kills"] / r if r else 0.0
        lines.append(
            f"| {row['name']} | {row['team_clan_name']} | {row['rounds_played']} "
            f"| {row['kills']} | {row['deaths']} | {row['assists']} "
            f"| {_ratio(kd)} | {row['adr']:.1f} | {_pct(row['kast'])} "
            f"| {row['opening_kills']} | {row['opening_deaths']} "
            f"| {_pct(okr)} | {_pct(row['headshot_pct'])} |"
        )
    return "\n".join(lines)


def _economy_section(df: pl.DataFrame) -> str:
    """生成经济分类 Markdown 段落。"""
    lines = ["### 经济节奏（eco / force / full）", ""]
    # 总体分布
    dist = (
        df.group_by("buy_type_v2")
        .agg(pl.len().alias("count"), pl.col("eq_p").mean().round(0).alias("eq_p"))
        .sort("buy_type_v2")
    )
    lines.append("| 分类 | 回合方数 | 人均装备均值 |")
    lines.append("|------|---------|-------------|")
    total = df.height
    for row in dist.iter_rows(named=True):
        pct = row["count"] / total * 100 if total else 0
        lines.append(f"| {row['buy_type_v2']} | {row['count']}（{pct:.0f}%） | {row['eq_p']:.0f} |")
    lines.append("")
    # 按阵营拆分 eco 频率（谁更常没钱/省钱）
    by_side = (
        df.group_by("side")
        .agg(
            (pl.col("buy_type_v2") == "eco").mean().round(3).alias("eco_rate"),
            (pl.col("buy_type_v2") == "full").mean().round(3).alias("full_rate"),
        )
        .sort("side")
    )
    lines.append("| 阵营 | eco 占比 | full 占比 |")
    lines.append("|------|---------|----------|")
    for row in by_side.iter_rows(named=True):
        side = SIDE_SHORT.get(row["side"], row["side"])
        lines.append(f"| {side} | {_pct(row['eco_rate'])} | {_pct(row['full_rate'])} |")
    lines.append("")
    lines.append("> eco = 攒钱/保枪（人均花费 < 500）；full = 长枪买满；force = 投入但明显劣势强起。")
    return "\n".join(lines)


def _lost_zones_section(res: dict, data_dir: Path, grid: int, min_samples: int) -> str:
    """生成失守区域 Markdown 段落，并导出两张图。"""
    lines = ["### 失守区域（首死 + 丢分率）", ""]
    records = res["records"]
    top = sorted(records, key=lambda x: (-x["opening_deaths"], -x["total_deaths"]))
    top = [r for r in top if r["opening_deaths"] > 0][:8]

    lines.append("| 区域 | 首死数 | 丢分/首死 | 丢分率 | 总死亡 | CT首死 | T首死 |")
    lines.append("|------|--------|-----------|--------|--------|--------|-------|")
    for r in top:
        lines.append(
            f"| ({r['row']},{r['col']}) | {r['opening_deaths']} | {r['losses']}/{r['opening_deaths']} "
            f"| {r['loss_rate']:.0%} | {r['total_deaths']} | {r['ct_first_deaths']} | {r['t_first_deaths']} |"
        )
    lines.append("")
    lines.append("> 首死数 = 回合第一个阵亡发生在该区域的次数；丢分率 = 先掉首死后先掉一方输掉回合的比例。")

    # 图
    figures_dir = data_dir / "figures"
    figures_dir.mkdir(parents=True, exist_ok=True)
    f1 = figures_dir / "lost_zones_opening.png"
    f2 = figures_dir / "lost_zones_lossrate.png"
    draw_overlay(res["map_name"], grid, res["opening_deaths"], cmap="YlOrRd",
                 label=lbl("首死次数", "opening deaths"),
                 title=lbl(f"{res['map_name']} 首死区域（danger zones）",
                           f"{res['map_name']} opening deaths (danger zones)"), out=f1)
    loss_rate = {
        (r, c): (res["opening_loss"][(r, c)] / res["opening_deaths"][(r, c)])
        for (r, c), od in res["opening_deaths"].items()
        if od >= min_samples
    }
    draw_overlay(res["map_name"], grid, loss_rate, cmap="Reds",
                 label=lbl("丢分率", "round loss rate"),
                 title=lbl(f"{res['map_name']} 先掉首死后丢分率（≥{min_samples}样本）",
                           f"{res['map_name']} loss rate after opening death (n>={min_samples})"), out=f2)
    lines.append("")
    lines.append(f"![首死区域](../figures/{f1.name})")
    lines.append("")
    lines.append(f"![丢分率](../figures/{f2.name})")
    return "\n".join(lines)


def _heatmap_section(data_dir: Path, map_name: str) -> str:
    """生成站位/交火热力图，返回 Markdown 引用。"""
    figures: list[Path] = []
    figures.append(make_heatmap(data_dir, table="snapshots_1s", side="CT"))
    figures.append(make_heatmap(data_dir, table="snapshots_1s", side="T"))
    figures.append(make_heatmap(data_dir, table="kills", role="attacker"))
    figures.append(make_heatmap(data_dir, table="kills", role="victim"))

    lines = ["### 站位与交火热力图", ""]
    labels = ["CT 走位", "T 走位", "击杀位置", "死亡位置"]
    for p, label in zip(figures, labels):
        lines.append(f"**{label}**")
        lines.append("")
        lines.append(f"![{label}](../figures/{p.name})")
        lines.append("")
    return "\n".join(lines)


def build_report(data_dir: str | Path, *, grid: int = 12, min_samples: int = 2,
                 skip_figures: bool = False) -> str:
    """生成完整 Markdown 报告文本。"""
    data_dir = Path(data_dir)
    map_name = load_map_name(data_dir)

    players = load_table(data_dir, "players", exclude_bots=False)
    rounds = load_table(data_dir, "rounds", exclude_bots=False)
    snapshots = load_table(data_dir, "snapshots_1s")
    stats = load_table(data_dir, "stats", exclude_bots=False)
    econ = build_round_economy(data_dir)

    init_map = _initial_side_map(snapshots, rounds, players)
    score = _score(rounds, snapshots, init_map)
    matchup = _team_name(init_map)

    lines: list[str] = []
    lines.append(f"# 战术画像报告 · {data_dir.name}")
    lines.append("")
    lines.append("## 基本信息")
    lines.append("")
    lines.append(f"- **地图**：{map_name}")
    lines.append(f"- **对阵**：{matchup}")
    lines.append(f"- **回合数**：{rounds.height}")
    lines.append(f"- **阵营比分**：CT {score['ct_wins']} : T {score['t_wins']}")
    if score["team_score"]:
        parts = "  |  ".join(f"{k} {v}" for k, v in score["team_score"].items())
        lines.append(f"- **队伍比分**：{parts}")
    if score["half2_start"] is not None:
        lines.append(f"- **换边**：第 {score['half2_start']} 回合起下半场（双方交换阵营）")
    lines.append("")

    lines.append("## 玩家表现")
    lines.append("")
    lines.append(_players_table(stats, players))
    lines.append("")

    lines.append("## 经济画像")
    lines.append("")
    lines.append(_economy_section(econ))
    lines.append("")

    lost_res = lost_zone_analyze(data_dir, grid=grid, min_samples=min_samples)
    lines.append("## 失守区域")
    lines.append("")
    if not skip_figures:
        lines.append(_lost_zones_section(lost_res, data_dir, grid, min_samples))
    else:
        # 无图模式：只输出表格
        records = lost_res["records"]
        top = sorted(records, key=lambda x: (-x["opening_deaths"], -x["total_deaths"]))
        top = [r for r in top if r["opening_deaths"] > 0][:8]
        lines.append("| 区域 | 首死数 | 丢分/首死 | 丢分率 | 总死亡 |")
        lines.append("|------|--------|-----------|--------|--------|")
        for r in top:
            lines.append(
                f"| ({r['row']},{r['col']}) | {r['opening_deaths']} | {r['losses']}/{r['opening_deaths']} "
                f"| {r['loss_rate']:.0%} | {r['total_deaths']} |"
            )
    lines.append("")

    if not skip_figures:
        lines.append("## 热力图")
        lines.append("")
        lines.append(_heatmap_section(data_dir, map_name))
        lines.append("")

    return "\n".join(lines)


def main() -> int:
    safe_stdout()
    parser = argparse.ArgumentParser(description="生成战术画像报告（Markdown）")
    parser.add_argument("--data", required=True, help="解析后的 demo 目录")
    parser.add_argument("--grid", type=int, default=12, help="失守区域网格分辨率")
    parser.add_argument("--min-samples", type=int, default=2, help="丢分率最少样本数")
    parser.add_argument("--skip-figures", action="store_true", help="跳过生成图片（只出文本）")
    args = parser.parse_args()

    data_dir = Path(args.data)
    if not (data_dir / "tables" / "snapshots_1s.parquet").exists():
        print("❌ 缺少 tables/snapshots_1s.parquet —— 请先用 parse.py 解析该 demo")
        return 1

    report = build_report(
        data_dir, grid=args.grid, min_samples=args.min_samples, skip_figures=args.skip_figures
    )

    out = data_dir / "reports" / "tactical_profile.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report, encoding="utf-8")
    print(f"[OK] 战术画像报告已生成：{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
