"""阶段 3：战术模式挖掘（站位热点聚类 + 开局节奏）。

把"队伍怎么打"变成可量化指标。**纯 polars + numpy + scikit-learn 实现，
不依赖 awpy**（awpy 的 Rust 扩展 ``_awpy`` 在部分 Windows 机器上会被
应用程序控制策略拦截，见 README「快速开始」）。

两个子能力：

1. **站位热点聚类**：对走位快照做 DBSCAN，找出玩家反复占据的"站位热点"
   （anchor / hotspot），并刻画每个热点的阵营占比、平均速度（静止守点 vs
   移动过路）、人均装备价值。
2. **开局节奏**：每个回合从 freeze 结束到首杀发生的用时
   （time-to-first-kill），用于刻画一支队伍的"快打 / 慢打"风格，以及
   首杀方在该回合的胜负。

用法::

    python -m src.analysis.tactics --data data/processed/<demo名>
    python -m src.analysis.tactics --data data/processed/<demo名> --eps 100 --min-samples 20
    python -m src.analysis.tactics --data data/processed/<demo名> --max-velocity 50  # 放宽"静止"判据

默认只聚类 ``velocity <= 20`` 的**静止守点**帧：走位快照是连续轨迹，
若不剔除移动帧，DBSCAN 会把整张连通地图沿走廊串成一个大簇，失去"站位"意义。
如需包含全部帧（含赶路），用 ``--all-movement``（通常不建议）。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import polars as pl

from .common import (
    assign_round_numbers,
    drop_freeze_frames,
    lbl,
    load_map_name,
    load_table,
    safe_stdout,
    setup_cjk_font,
)

# DBSCAN 默认参数：eps 以 Hammer 单位计（CS2 地图跨度约 ±3000）。
# 一名守点玩家在固定位置的小幅晃动通常 < 150 单位，故用它把"同一站位"聚成一类。
DEFAULT_EPS = 150.0
# 1 秒一帧的快照下，min_samples=30 ≈ 一个热点被占据满 30 秒（跨所有回合累计）。
DEFAULT_MIN_SAMPLES = 30

_HOTSPOT_COLS = [
    "cluster",
    "x_center",
    "y_center",
    "z_center",
    "n",
    "ct_share",
    "mean_velocity",
    "mean_equipment",
    "dominant_side",
]


def _tick_rate(data_dir: Path) -> float:
    """从 header.json 计算 tick rate（tick / 秒），拿不到时回退 64。"""
    header = json.loads((data_dir / "tables" / "header.json").read_text(encoding="utf-8"))
    ticks = float(header.get("playback_ticks") or 0)
    seconds = float(header.get("playback_time") or 0)
    return ticks / seconds if seconds > 0 else 64.0


def load_movement(
    data_dir: str | Path,
    *,
    include_freeze: bool = False,
    max_velocity: float | None = None,
) -> pl.DataFrame:
    """读取走位快照，剔除 bot 与冻结帧，返回聚类所需的列。

    Args:
        data_dir: ``data/processed/<demo名>``
        include_freeze: 是否保留冻结时间（买入阶段）的站位（默认剔除）
        max_velocity: 只保留 ``velocity <= max_velocity`` 的帧（None = 全部）。
            设成 ~20 可把"静止守点"与"移动赶路"分开，聚焦真正的站位。

    Returns:
        含 ``tick / x / y / z / side / velocity / equipment_value`` 的 DataFrame。
    """
    data_dir = Path(data_dir)
    snap = load_table(data_dir, "snapshots_1s")  # 已剔除 bot
    if not include_freeze:
        rounds = load_table(data_dir, "rounds", exclude_bots=False)
        snap = drop_freeze_frames(snap, rounds)
    if max_velocity is not None:
        snap = snap.filter(pl.col("velocity") <= max_velocity)

    keep = ["tick", "x", "y", "z", "side", "velocity", "equipment_value"]
    return snap.select([c for c in keep if c in snap.columns])


def cluster_hotspots(
    points: list[tuple[float, float]] | np.ndarray,
    *,
    eps: float = DEFAULT_EPS,
    min_samples: int = DEFAULT_MIN_SAMPLES,
) -> np.ndarray:
    """对二维坐标做 DBSCAN 聚类，返回每个点的簇标签（-1 = 噪声）。"""
    X = np.asarray(points, dtype=np.float64)
    if X.size == 0:
        return np.empty(0, dtype=np.int64)
    if X.ndim != 2 or X.shape[1] != 2:
        raise ValueError(f"points 必须是 (n, 2) 的二维坐标，收到 shape={X.shape}")

    # 延迟导入：让本模块在未安装 sklearn 时仍可被 import（例如只想用开局节奏）
    from sklearn.cluster import DBSCAN

    model = DBSCAN(eps=eps, min_samples=min_samples)
    return model.fit_predict(X)


def _empty_stats() -> pl.DataFrame:
    """无任何热点时返回的带完整 schema 的空表。"""
    return pl.DataFrame(
        {
            "cluster": pl.Series("cluster", [], dtype=pl.Int64),
            "x_center": pl.Series("x_center", [], dtype=pl.Float64),
            "y_center": pl.Series("y_center", [], dtype=pl.Float64),
            "z_center": pl.Series("z_center", [], dtype=pl.Float64),
            "n": pl.Series("n", [], dtype=pl.UInt32),
            "ct_share": pl.Series("ct_share", [], dtype=pl.Float64),
            "mean_velocity": pl.Series("mean_velocity", [], dtype=pl.Float64),
            "mean_equipment": pl.Series("mean_equipment", [], dtype=pl.Float64),
            "dominant_side": pl.Series("dominant_side", [], dtype=pl.String),
        }
    )


def characterize_hotspots(df: pl.DataFrame, labels: np.ndarray) -> pl.DataFrame:
    """把聚类标签与走位快照对齐，汇总每个热点的统计特征。

    Args:
        df: :func:`load_movement` 返回的走位快照（行序必须与 ``labels`` 一致）
        labels: :func:`cluster_hotspots` 返回的簇标签

    Returns:
        每个热点一行：中心坐标、帧数、CT 占比、平均速度、人均装备、主导阵营。
        噪声点（``labels == -1``）不计入。
    """
    if df.height != len(labels):
        raise ValueError(
            f"df 行数({df.height})与 labels 长度({len(labels)})不一致，无法对齐"
        )

    d = df.with_columns(pl.Series("cluster", labels, dtype=pl.Int64)).filter(
        pl.col("cluster") >= 0
    )
    if d.height == 0:
        return _empty_stats()

    stats = (
        d.group_by("cluster")
        .agg(
            [
                pl.col("x").mean().alias("x_center"),
                pl.col("y").mean().alias("y_center"),
                pl.col("z").mean().alias("z_center"),
                pl.len().alias("n"),
                (pl.col("side") == "counter-terrorist").mean().round(3).alias("ct_share"),
                pl.col("velocity").mean().round(1).alias("mean_velocity"),
                pl.col("equipment_value").mean().round(0).alias("mean_equipment"),
            ]
        )
        .with_columns(
            pl.when(pl.col("ct_share") >= 0.5)
            .then(pl.lit("CT"))
            .otherwise(pl.lit("T"))
            .alias("dominant_side")
        )
        .sort("n", descending=True)
    )
    return stats.select(_HOTSPOT_COLS)


def compute_opening_tempo(
    kills: pl.DataFrame, rounds: pl.DataFrame, tick_rate: float = 64.0
) -> pl.DataFrame:
    """纯函数：计算每个回合从 freeze 结束到首杀的用时。

    首杀 = 该回合内 ``tick`` 最小的击杀；sec_to_first_kill =
    ``(first_kill_tick - freeze_end_tick) / tick_rate``。

    Args:
        kills: 含 ``tick / attacker_side / victim_side`` 的击杀表（bot 已剔除）
        rounds: 含 ``round_num / start_tick / freeze_end_tick / end_tick / winner_side``
        tick_rate: tick / 秒

    Returns:
        每回合一行（无击杀的回合不出现在结果中）。
    """
    k = assign_round_numbers(
        kills.select(["tick", "attacker_side", "victim_side"]), rounds
    )
    first = (
        k.group_by("round_num")
        .agg(pl.all().sort_by("tick").first())
        .rename({"tick": "first_kill_tick"})
    )
    out = first.join(
        rounds.select(["round_num", "freeze_end_tick", "winner_side"]), on="round_num"
    )
    out = out.with_columns(
        ((pl.col("first_kill_tick") - pl.col("freeze_end_tick")) / tick_rate)
        .round(2)
        .alias("sec_to_first_kill")
    )
    return out.select(
        [
            "round_num",
            "freeze_end_tick",
            "first_kill_tick",
            "sec_to_first_kill",
            "attacker_side",
            "victim_side",
            "winner_side",
        ]
    ).sort("round_num")


def opening_tempo(data_dir: str | Path) -> pl.DataFrame:
    """读取磁盘数据，计算开局节奏（见 :func:`compute_opening_tempo`）。"""
    data_dir = Path(data_dir)
    kills = load_table(data_dir, "kills")  # 已剔除 bot
    rounds = load_table(data_dir, "rounds", exclude_bots=False)
    return compute_opening_tempo(kills, rounds, tick_rate=_tick_rate(data_dir))


def plot_hotspots(
    movement: pl.DataFrame,
    stats: pl.DataFrame,
    out: str | Path,
    *,
    title: str | None = None,
) -> Path:
    """把热点画成散点图（hexbin 密度背景 + 簇中心），不依赖 awpy 雷达底图。

    由于 awpy 的 Rust 扩展可能被 Windows 应用控制策略拦截，这里用**世界坐标
    直接绘图**（相对位置正确，但不叠加地图纹理）。蓝色 = CT 主导，橙色 = T 主导。
    """
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    setup_cjk_font()  # 无中文字体时由调用方 lbl() 回退英文标题

    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)

    fig, ax = plt.subplots(figsize=(9, 9))
    ax.hexbin(
        movement["x"].to_list(),
        movement["y"].to_list(),
        gridsize=60,
        cmap="Greys",
        mincnt=1,
        alpha=0.45,
    )

    colors = ["#1f77b4" if s == "CT" else "#ff7f0e" for s in stats["dominant_side"].to_list()]
    n_max = stats["n"].max()
    sizes = (stats["n"].to_numpy() / n_max) * 400 + 40 if n_max else 40
    ax.scatter(
        stats["x_center"].to_list(),
        stats["y_center"].to_list(),
        c=colors,
        s=sizes,
        alpha=0.85,
        edgecolors="white",
        linewidths=0.6,
        zorder=5,
    )
    for row in stats.iter_rows(named=True):
        ax.annotate(
            f"#{row['cluster']}",
            (row["x_center"], row["y_center"]),
            color="white",
            fontsize=7,
            ha="center",
            va="center",
            zorder=6,
        )

    ax.set_aspect("equal", adjustable="datalim")
    ax.set_title(
        title
        or lbl(
            "站位热点聚类（DBSCAN）· 蓝 CT / 橙 T",
            "Positions clusters (DBSCAN) - blue CT / orange T",
        ),
        pad=8,
    )
    ax.set_xlabel("world x")
    ax.set_ylabel("world y")
    ax.grid(False)
    fig.savefig(out, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return out


def main() -> int:
    safe_stdout()
    parser = argparse.ArgumentParser(description="战术模式挖掘（站位热点聚类 + 开局节奏）")
    parser.add_argument("--data", required=True, help="解析后的 demo 目录")
    parser.add_argument("--eps", type=float, default=DEFAULT_EPS, help="DBSCAN 邻域半径（Hammer 单位）")
    parser.add_argument("--min-samples", type=int, default=DEFAULT_MIN_SAMPLES, help="DBSCAN 最小样本数")
    parser.add_argument(
        "--max-velocity",
        type=float,
        default=20.0,
        help="只聚类速度 <= 该值的帧（静止守点，默认 20）",
    )
    parser.add_argument(
        "--all-movement",
        action="store_true",
        help="包含所有帧（含移动赶路；DBSCAN 会把整张连通地图串成一个大簇，慎用）",
    )
    parser.add_argument("--no-plot", action="store_true", help="不生成热点散点图")
    args = parser.parse_args()

    data_dir = Path(args.data)
    if not (data_dir / "tables" / "snapshots_1s.parquet").exists():
        print("❌ 缺少 tables/snapshots_1s.parquet —— 请先用 parse.py 解析该 demo")
        return 1

    map_name = load_map_name(data_dir)
    max_velocity = None if args.all_movement else args.max_velocity
    movement = load_movement(data_dir, max_velocity=max_velocity)
    if movement.height == 0:
        print("❌ 没有可用的走位数据（检查 --max-velocity 过滤后是否为空）")
        return 1

    labels = cluster_hotspots(
        list(zip(movement["x"].to_list(), movement["y"].to_list())),
        eps=args.eps,
        min_samples=args.min_samples,
    )
    stats = characterize_hotspots(movement, labels)

    n_points = int(movement.height)
    n_noise = int((labels == -1).sum())
    scope = "全部帧" if max_velocity is None else f"静止帧（velocity ≤ {max_velocity}）"
    print(f"\n=== 站位热点聚类 · {map_name} ===")
    print(f"聚类帧数（{scope}）：{n_points}，热点数：{stats.height}，噪声帧：{n_noise}"
          f"（{n_noise / n_points:.1%}）")

    reports_dir = data_dir / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    stats.write_csv(reports_dir / "hotspots.csv")
    print(f"[OK] 热点统计已导出：{reports_dir / 'hotspots.csv'}")

    if stats.height:
        pl.Config.set_tbl_rows(30)
        pl.Config.set_tbl_width_chars(140)
        print(stats)

        if not args.no_plot:
            fig = plot_hotspots(
                movement,
                stats,
                data_dir / "figures" / "hotspots.png",
                title=lbl(
                    f"{map_name} 站位热点聚类（DBSCAN）",
                    f"{map_name} position clusters (DBSCAN)",
                ),
            )
            print(f"[OK] 热点散点图已导出：{fig}")

    # ---- 开局节奏 ----
    tempo = opening_tempo(data_dir)
    tempo.write_csv(reports_dir / "opening_tempo.csv")
    print(f"\n=== 开局节奏（time-to-first-kill） ===")
    if tempo.height:
        agg = tempo.group_by("attacker_side").agg(
            [
                pl.len().alias("首杀次数"),
                pl.col("sec_to_first_kill").mean().round(1).alias("平均首杀用时(秒)"),
            ]
        )
        print(agg)
        # 首杀方胜率：拿到首杀的一方最终赢下该回合的比例
        tempo = tempo.with_columns(
            (pl.col("attacker_side") == pl.col("winner_side")).alias("opening_won")
        )
        win_rate = tempo["opening_won"].mean()
        print(f"首杀方最终胜率：{win_rate:.1%}（{tempo['opening_won'].sum()}/{tempo.height}）")
    print(f"[OK] 开局节奏已导出：{reports_dir / 'opening_tempo.csv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
