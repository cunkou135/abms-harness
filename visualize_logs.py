# -*- coding: utf-8 -*-
"""动态回放仿真日志：读取 runtime/logs/run_XXX.log，动画展示覆盖率随仿真步的演化。

用法:
    py visualize_logs.py            # 默认回放 run_001.log
    py visualize_logs.py run_030    # 回放指定实例日志
"""

import re
import sys
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation

LOG_DIR = Path(__file__).resolve().parent / "runtime" / "logs"
LINE_PATTERN = re.compile(
    r"step=(\d+) new=(\d+) total=(\d+) coverage=([0-9.]+)"
)


def parse_log(path: Path):
    """从日志中解析出 (steps, coverage) 两个序列，跳过初始化与停滞行。"""
    steps, coverage = [], []
    for line in path.read_text(encoding="utf-8").splitlines():
        match = LINE_PATTERN.search(line)
        if match:
            steps.append(int(match.group(1)))
            coverage.append(float(match.group(4)))
    return steps, coverage


def main() -> None:
    run_id = sys.argv[1] if len(sys.argv) > 1 else "run_001"
    log_path = LOG_DIR / f"{run_id}.log"
    if not log_path.exists():
        available = sorted(p.stem for p in LOG_DIR.glob("run_*.log"))
        print(f"未找到 {log_path}")
        print("可用实例:", ", ".join(available[:10]), "..." if len(available) > 10 else "")
        sys.exit(1)

    steps, coverage = parse_log(log_path)
    total_steps = steps[-1]

    fig, ax = plt.subplots(figsize=(8, 5))
    ax.set_xlim(0, total_steps)
    ax.set_ylim(0, 1.05)
    ax.set_xlabel("仿真步 step")
    ax.set_ylabel("对齐覆盖率 coverage（序参量）")
    ax.grid(color="#D9D9D9", linewidth=0.7, alpha=0.7)
    ax.spines[["top", "right"]].set_visible(False)
    (line,) = ax.plot([], [], color="#2F6BFF", lw=2)
    title = ax.set_title(run_id)

    def update(i: int):
        line.set_data(steps[: i + 1], coverage[: i + 1])
        title.set_text(
            f"{run_id}  第 {steps[i]} / {total_steps} 步  覆盖率 {coverage[i]:.3f}"
        )
        return line, title

    FuncAnimation(fig, update, frames=len(steps), interval=15, repeat=True, blit=False)
    plt.show()


if __name__ == "__main__":
    main()
