#!/usr/bin/env python
"""一键跑全流程：把一个已解析的 demo 跑出全部分析产物。

用法::

    python scripts/run_all.py --data data/processed/<demo名>
    python scripts/run_all.py --data data/processed/<demo名> --skip-figures
    python scripts/run_all.py --all-processed

步骤（按依赖顺序）：

    1. economy          经济局分类（awpy-free）
    2. tactics          站位热点聚类 + 开局节奏（awpy-free）
    3. lost_zones       失守区域（需 awpy）
    4. heatmap          走位/交火热力图（需 awpy）
    5. tactical_report  战术画像报告（需 awpy，串联上面几项）

> awpy 的 Rust 扩展 ``_awpy`` 在部分 Windows 机器上会被应用程序控制策略拦截。
> 本脚本对每步做隔离：某步因 ImportError 失败时标记 SKIP 并继续，其余步骤照常产出。
> 这样即使 awpy 环境未修好，economy / tactics 两个 awpy-free 模块也能先跑齐。
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# 每个步骤：名字 → 命令（`{data}` 会被替换为 demo 目录）
STEPS: list[tuple[str, list[str]]] = [
    ("economy", ["-m", "src.analysis.economy", "--data", "{data}"]),
    ("tactics", ["-m", "src.analysis.tactics", "--data", "{data}"]),
    ("lost_zones", ["-m", "src.analysis.lost_zones", "--data", "{data}"]),
    ("heatmap", ["-m", "src.analysis.heatmap", "--data", "{data}"]),
    ("tactical_report", ["-m", "src.analysis.tactical_report", "--data", "{data}"]),
]

# 与图片相关、可被 --skip-figures 跳过的步骤
FIGURE_STEPS = {"heatmap", "lost_zones"}


def _run_step(name: str, cmd: list[str], data_dir: Path, skip_figures: bool) -> str:
    """执行单个步骤，返回状态：OK / SKIP / FAIL。"""
    if skip_figures and name in FIGURE_STEPS:
        return "SKIP"

    full = [sys.executable, *[c.format(data=str(data_dir)) for c in cmd]]
    if skip_figures and name == "tactical_report":
        full.append("--skip-figures")

    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.run(
        full,
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode == 0:
        return "OK"
    # awpy 缺失（ImportError）是环境问题，不算脚本错误；其余算失败
    tail = (proc.stderr or proc.stdout or "").strip().splitlines()
    if any("ImportError" in line for line in tail):
        return "SKIP"
    print(f"    [stderr] {' | '.join(tail[-3:])}")
    return "FAIL"


def run_demo(data_dir: str | Path, *, skip_figures: bool = False) -> int:
    """对一个已解析 demo 目录依次跑全部步骤，返回失败步骤数。"""
    data_dir = Path(data_dir)
    if not (data_dir / "tables" / "snapshots_1s.parquet").exists():
        print(f"❌ {data_dir} 缺少 tables/snapshots_1s.parquet —— 请先用 parse.py 解析")
        return 1

    print(f"\n===== {data_dir.name} =====")
    failed = 0
    for name, cmd in STEPS:
        status = _run_step(name, cmd, data_dir, skip_figures)
        mark = {"OK": "✅", "SKIP": "⏭️", "FAIL": "❌"}[status]
        print(f"  {mark} {name:<16} {status}")
        if status == "FAIL":
            failed += 1
    return failed


def main() -> int:
    parser = argparse.ArgumentParser(description="一键跑全流程")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--data", help="单个已解析 demo 目录")
    group.add_argument("--all-processed", action="store_true", help="跑 data/processed 下所有 demo")
    parser.add_argument("--skip-figures", action="store_true", help="跳过生成图片（热力图/失守区域）")
    args = parser.parse_args()

    if args.all_processed:
        dirs = sorted(p for p in (ROOT / "data" / "processed").iterdir() if p.is_dir())
        if not dirs:
            print("data/processed 下没有已解析的 demo")
            return 1
    else:
        dirs = [Path(args.data)]

    total_failed = 0
    for d in dirs:
        total_failed += run_demo(d, skip_figures=args.skip_figures)
    print(f"\n完成：{len(dirs)} 个 demo，{total_failed} 步失败。")
    return 1 if total_failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
