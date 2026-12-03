"""分析模块共用的读表与清洗工具。

约定：
- 解析产物位于 ``data/processed/<demo名>/tables/*.parquet``
- **bot 与 GOTV 观战者的 steamid 都是 0**，分析时默认剔除（见 `exclude_bots`）
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import polars as pl

# 常见中文字体：Windows / macOS / Linux 发行版各自的默认字体
CJK_FONT_CANDIDATES: tuple[str, ...] = (
    "Microsoft YaHei",  # Windows（微软雅黑）
    "SimHei",          # Windows（黑体）
    "PingFang SC",     # macOS
    "Hiragino Sans GB",  # macOS
    "Noto Sans CJK SC",  # Linux（fonts-noto-cjk）
    "Noto Sans SC",
    "Source Han Sans SC",  # 思源黑体
    "WenQuanYi Zen Hei",   # Linux（文泉驿）
)

# 找不到字体时尝试手动注册的路径（无需 sudo 也能用）
_FONT_FALLBACK_PATHS: tuple[str, ...] = (
    "~/.fonts/msyh.ttc",
    "~/.fonts/simhei.ttf",
    "~/.local/share/fonts/msyh.ttc",
    "~/.local/share/fonts/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
)

_cjk_available: bool | None = None


def setup_cjk_font() -> bool:
    """配置 matplotlib 的中文字体，返回“图中能否安全显示中文”。

    为什么要做这个兼容：绘图代码原本硬编码 ``Microsoft YaHei / SimHei``，
    在 Linux（如 WSL）里这些字体不存在，matplotlib 会**静默**把中文渲染成
    方框（tofu），既不报错也不警告。本函数按平台顺序探测可用中文字体，
    必要时手动注册字体文件；全都找不到时返回 False，调用方应回退英文标签。

    Returns:
        True = 有中文字体，可显示中文；False = 只能用英文标签。
    """
    global _cjk_available
    if _cjk_available is not None:
        return _cjk_available

    import matplotlib

    from matplotlib import font_manager as fm

    matplotlib.rcParams["axes.unicode_minus"] = False

    installed = {f.name for f in fm.fontManager.ttflist}
    for name in CJK_FONT_CANDIDATES:
        if name in installed:
            matplotlib.rcParams["font.sans-serif"] = [name, "DejaVu Sans"]
            _cjk_available = True
            return True

    # matplotlib 没认到（常见于字体装在 ~/.fonts 但缓存未刷新）→ 手动注册
    for raw in _FONT_FALLBACK_PATHS:
        path = Path(raw).expanduser()
        if not path.exists():
            continue
        try:
            fm.fontManager.addfont(str(path))
            name = fm.FontProperties(fname=str(path)).get_name()
        except Exception:
            continue
        if name:
            matplotlib.rcParams["font.sans-serif"] = [name, "DejaVu Sans"]
            _cjk_available = True
            return True

    matplotlib.rcParams["font.sans-serif"] = ["DejaVu Sans"]
    _cjk_available = False
    return False


def lbl(zh: str, en: str) -> str:
    """按中文字体可用性选择标签：有中文字体用中文，否则用英文。"""
    return zh if setup_cjk_font() else en

# CS2 的"长枪"（步枪 / 狙击 / 机枪）——用于判断这一回合是否买够了
RIFLES: frozenset[str] = frozenset(
    {
        "ak47",
        "m4a1",
        "m4a4",
        "m4a1_silencer",
        "awp",
        "ssg08",
        "aug",
        "sg556",
        "famas",
        "galilar",
        "g3sg1",
        "scar20",
        "m249",
        "negev",
    }
)

SIDE_SHORT = {"counter-terrorist": "CT", "terrorist": "T"}


def safe_stdout() -> None:
    """让 Windows 控制台按 UTF-8 输出，避免中文乱码。"""
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def load_map_name(data_dir: str | Path) -> str:
    """从 header.json 读取地图名。"""
    header = json.loads((Path(data_dir) / "tables" / "header.json").read_text(encoding="utf-8"))
    return header["map_name"]


def load_table(data_dir: str | Path, name: str, *, exclude_bots: bool = True) -> pl.DataFrame:
    """读取一张解析表。

    Args:
        data_dir: ``data/processed/<demo名>``
        name: 表名（不含 ``.parquet``）
        exclude_bots: 是否剔除 steamid == 0 的行（bot 与观战者）
    """
    df = pl.read_parquet(Path(data_dir) / "tables" / f"{name}.parquet")
    return drop_bots(df) if exclude_bots else df


def drop_bots(df: pl.DataFrame) -> pl.DataFrame:
    """剔除 ``steamid == 0`` 的行（bot 与 GOTV 观战者）。

    表没有 ``steamid`` 列时原样返回。
    """
    if "steamid" not in df.columns:
        return df
    return df.filter(pl.col("steamid") != 0)


def freeze_end_snapshot(snapshots: pl.DataFrame, rounds: pl.DataFrame) -> pl.DataFrame:
    """取每个回合 freeze 结束时刻（买入完成、未开局）的最后一份快照。

    快照是抽样数据（默认 1 秒一帧），所以取 ``start_tick <= tick <= freeze_end_tick``
    范围内的最后一行，并附上 ``round_num``。
    """
    picks: list[pl.DataFrame] = []
    for r in rounds.iter_rows(named=True):
        g = snapshots.filter(
            (pl.col("tick") >= r["start_tick"]) & (pl.col("tick") <= r["freeze_end_tick"])
        )
        if g.height == 0:
            continue
        g = g.filter(pl.col("tick") == g["tick"].max())
        picks.append(g.with_columns(pl.lit(r["round_num"]).cast(pl.Int32).alias("round_num")))
    if not picks:
        return snapshots.head(0).with_columns(
            pl.lit(None, dtype=pl.Int32).alias("round_num")
        )
    return pl.concat(picks, how="vertical_relaxed")


def assign_round_numbers(
    df: pl.DataFrame, rounds: pl.DataFrame, *, tick_col: str = "tick"
) -> pl.DataFrame:
    """按 tick 把事件/快照归到所属回合（新增 ``round_num`` 列）。"""
    r = rounds.sort("start_tick").select(["round_num", "start_tick"])
    return (
        df.sort(tick_col)
        .join_asof(r, left_on=tick_col, right_on="start_tick", strategy="backward")
        .filter(pl.col(tick_col) <= rounds["end_tick"].max())
    )


def drop_freeze_frames(
    df: pl.DataFrame, rounds: pl.DataFrame, *, tick_col: str = "tick"
) -> pl.DataFrame:
    """剔除**冻结时间（买入阶段）**内的快照。

    为什么必须剔除：
        快照是按固定间隔采样的，冻结时间内 10 名玩家都站在出生点不动，
        若原样统计走位分布，出生点会形成一个与战术无关的巨大热斑，
        把真正的战术走位稀释掉。

    判据：归到某个回合且 ``freeze_end_tick <= tick < end_tick``。
    不属于任何回合的行（热身、赛后）一并丢弃。

    Args:
        df: 含 ``tick`` 列的快照表
        rounds: 含 ``start_tick`` / ``freeze_end_tick`` / ``end_tick`` 的回合表
    """
    keep = df.columns
    r = rounds.sort("start_tick").select(
        pl.col("round_num"),
        pl.col("start_tick"),
        pl.col("freeze_end_tick").fill_null(pl.col("start_tick")),
        pl.col("end_tick"),
    )
    return (
        df.sort(tick_col)
        .join_asof(r, left_on=tick_col, right_on="start_tick", strategy="backward")
        .filter(
            pl.col("round_num").is_not_null()
            & (pl.col(tick_col) >= pl.col("freeze_end_tick"))
            & (pl.col(tick_col) < pl.col("end_tick"))
        )
        .select(keep)
    )


def pistol_round_numbers(snapshots: pl.DataFrame, rounds: pl.DataFrame) -> list[int]:
    """判定哪些回合是手枪局（= 每个半场的第一回合）。

    判据：demo 第一回合 + **出现大规模换边的回合**。

    Note:
        不能用"全员带入装备值只剩免费手枪（<=200）"来判定：**纯 eco 局**
        （上回合没人带枪回来）同样满足这个条件，会被误判成手枪局。
        而换边（双方阵营互换）是半场开始的唯一可靠信号。
    """
    order = rounds.sort("start_tick")["round_num"].to_list()
    if not order:
        return []

    snap = assign_round_numbers(
        snapshots.select(["tick", "steamid", "side"]), rounds
    ).filter(pl.col("steamid") != 0)
    if snap.height == 0:
        return [int(order[0])]

    sides: dict[int, dict[int, str]] = {}
    for (rn,), g in snap.group_by(["round_num"], maintain_order=True):
        if rn is None:
            continue
        first = g.group_by("steamid").agg(pl.col("side").first())
        sides[int(rn)] = dict(zip(first["steamid"].to_list(), first["side"].to_list()))

    pistols = {int(order[0])}
    prev = sides.get(int(order[0]), {})
    for rn in order[1:]:
        cur = sides.get(int(rn), {})
        common = set(prev) & set(cur)
        if common:
            flipped = sum(1 for sid in common if prev[sid] != cur[sid])
            if flipped > len(common) / 2:
                pistols.add(int(rn))
        if cur:
            prev = cur
    return sorted(pistols)
