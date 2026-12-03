#!/usr/bin/env python
"""核对 demo 解析出的比分，作为与 HLTV 官方记录比对的留痕。

从每个已解析 demo 的 rounds/snapshots/players 表**重算**比分
（复用 tactical_report 里已被单测覆盖的 _score/_initial_side_map），
输出一张表，供与 HLTV 官方比分人工比对。

用法::

    python scripts/verify_score.py                 # data/processed 下全部
    python scripts/verify_score.py --data <demo目录>   # 单个
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # 让 `python scripts/verify_score.py` 也能 import src

from src.analysis.common import load_map_name, load_table
from src.analysis.tactical_report import _initial_side_map, _score, _team_name


def compute_score(demo_dir: str | Path) -> dict:
    """重算单个 demo 的比分，返回可打印的结构。"""
    demo_dir = Path(demo_dir)
    players = load_table(demo_dir, "players", exclude_bots=False)
    rounds = load_table(demo_dir, "rounds", exclude_bots=False)
    snapshots = load_table(demo_dir, "snapshots_1s")

    init = _initial_side_map(snapshots, rounds, players)
    score = _score(rounds, snapshots, init)

    team_score = (
        "  |  ".join(f"{k} {v}" for k, v in score["team_score"].items())
        if score["team_score"]
        else "—"
    )
    return {
        "demo": demo_dir.name,
        "map": load_map_name(demo_dir),
        "matchup": _team_name(init),
        "rounds": rounds.height,
        "ct_t": f"{score['ct_wins']} : {score['t_wins']}",
        "team_score": team_score,
        "half2_start": score["half2_start"],
    }


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    parser = argparse.ArgumentParser(description="核对 demo 比分（与 HLTV 留痕比对）")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--data", help="单个 demo 目录")
    group.add_argument("--all", action="store_true", help="data/processed 下全部")
    args = parser.parse_args()

    if args.all:
        demos = sorted(p for p in (ROOT / "data" / "processed").iterdir()
                       if p.is_dir() and (p / "tables").exists())
    elif args.data:
        demos = [Path(args.data)]
    else:
        demos = sorted(p for p in (ROOT / "data" / "processed").iterdir()
                       if p.is_dir() and (p / "tables").exists())

    if not demos:
        print("没有可核对的 demo")
        return 1

    print(f"{'demo':<50}{'地图':<12}{'回合':>4}   {'CT:T':>7}   {'队伍比分'}")
    print("-" * 100)
    for d in demos:
        r = compute_score(d)
        print(f"{r['demo']:<50}{r['map']:<12}{r['rounds']:>4}   {r['ct_t']:>7}   {r['team_score']}")
        print(f"    对阵: {r['matchup']}  （换边起于第 {r['half2_start']} 回合）")

    print("\n> 以上为「从 demo 重算」的比分，请与 HLTV 官方记录逐场核对。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
