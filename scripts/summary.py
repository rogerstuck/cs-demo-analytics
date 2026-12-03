#!/usr/bin/env python
"""汇总 data/processed 下所有 demo 的数据规模，输出与 README/评估报告一致的数字。

    python scripts/summary.py

用于回答「10.4 万帧 / 549 击杀 / 76 回合」这些数字从哪来——一条命令即可复现。
"""

from __future__ import annotations

import sys
from pathlib import Path

import polars as pl

ROOT = Path(__file__).resolve().parent.parent

TABLES = [
    "snapshots_1s",
    "kills",
    "damages",
    "shots",
    "grenades",
    "rounds",
    "item_events",
    "bomb",
]


def main() -> int:
    processed = ROOT / "data" / "processed"
    demos = sorted(
        p for p in processed.iterdir() if p.is_dir() and (p / "tables").exists()
    )
    if not demos:
        print("data/processed 下没有已解析的 demo")
        return 1

    totals: dict[str, int] = {t: 0 for t in TABLES}
    print(f"{'demo':<52}{'回合':>6}{'快照':>9}{'击杀':>7}")
    for d in demos:
        rounds = pl.read_parquet(d / "tables" / "rounds.parquet").height
        snaps = pl.read_parquet(d / "tables" / "snapshots_1s.parquet").height
        kills = pl.read_parquet(d / "tables" / "kills.parquet").height
        print(f"{d.name:<52}{rounds:>6}{snaps:>9}{kills:>7}")
        for t in TABLES:
            p = d / "tables" / f"{t}.parquet"
            if p.exists():
                totals[t] += pl.read_parquet(p).height

    print("\n== 合计 ==")
    for t in TABLES:
        print(f"  {t:<16} {totals[t]:>8}")
    print(f"\n共 {len(demos)} 场对局。")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    raise SystemExit(main())
