# -*- coding: utf-8 -*-
"""感知网络传播动画：节点 = agent，边 = 感知连接，颜色 = 是否已对齐。

不修改引擎、不重跑实验；只读取 runtime/engine_states/run_XXX.json，
按引擎的确定性传播规则回放每一步的对齐集合，并用存储的轨迹计数校验回放一致性。

用法:
    py visualize_network.py                    # 交互窗口播放 run_001
    py visualize_network.py run_030            # 播放指定实例
    py visualize_network.py run_001 --save results/network_animation_run_001.gif   # 渲染成 GIF
"""

import argparse
import json
import math
import random
import sys
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.animation import FuncAnimation

STATE_DIR = Path(__file__).resolve().parent / "runtime" / "engine_states"

for _fp in (r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf"):
    try:
        font_manager.fontManager.addfont(_fp)
        plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
        break
    except Exception:
        pass
plt.rcParams["axes.unicode_minus"] = False

INFORMED_COLOR = "#2F6BFF"
UNINFORMED_COLOR = "#D9D9D9"
EDGE_COLOR = "#B8C4DD"


def load_state(run_id: str) -> dict:
    path = STATE_DIR / f"{run_id}.json"
    if not path.exists():
        available = sorted(p.stem for p in STATE_DIR.glob("run_*.json"))
        print(f"未找到 {path}")
        print("可用实例:", ", ".join(available[:10]), "..." if len(available) > 10 else "")
        sys.exit(1)
    return json.loads(path.read_text(encoding="utf-8"))


def replay_informed_sets(state: dict):
    """按引擎规则确定性回放每一步的已对齐集合，并返回 (frames, trajectory, mismatch)。

    frames[k] = 第 k 步的已对齐节点集合。
    校验：每步 new/total 计数与存储轨迹一致；最终集合与存储的 informed 一致。
    """
    nodes = state["nodes"]
    types = state["types_by_node"]
    adjacency = state["adjacency"]
    parameters = state["resolved_agent_parameters"]
    seed = state["seed"]
    trajectory = state["trajectory"]

    boid = parameters["boid"]
    probability = max(0.0, min(1.0, float(boid["propagation_probability"]) * float(boid["influence_multiplier"])))

    initial_count = trajectory[0]["total_informed"]
    ranked = sorted(
        nodes,
        key=lambda n: float(parameters[types[n]]["influence_multiplier"]),
        reverse=True,
    )
    informed = set(ranked[:initial_count])

    # 引擎在每个 chunk（run 调用）内共用一个 rng：rng 种子 = seed*1000003 + chunk 起始步。
    chunk = state["step_chunk"]
    rng = None
    frames = [set(informed)]
    mismatches = 0
    for k in range(1, len(trajectory)):
        base = (k - 1) - ((k - 1) % chunk)
        if rng is None or rng_base != base:
            rng = random.Random(seed * 1_000_003 + base)
            rng_base = base
        new_informed = set()
        for source in sorted(informed):
            for target in adjacency[source]:
                if target not in informed and rng.random() < probability:
                    new_informed.add(target)
        informed.update(new_informed)
        if len(new_informed) != trajectory[k]["new_informed"] or len(informed) != trajectory[k]["total_informed"]:
            mismatches += 1
        frames.append(set(informed))

    if set(state["informed"]) != frames[-1]:
        mismatches += 1
    return frames, trajectory, mismatches


def circle_positions(nodes):
    n = len(nodes)
    return {node: (math.cos(2 * math.pi * i / n), math.sin(2 * math.pi * i / n)) for i, node in enumerate(nodes)}


def main() -> None:
    parser = argparse.ArgumentParser(description="感知网络传播动画")
    parser.add_argument("run_id", nargs="?", default="run_001", help="实例编号，如 run_001")
    parser.add_argument("--save", default=None, help="渲染为 GIF 的保存路径；缺省为交互窗口")
    args = parser.parse_args()

    state = load_state(args.run_id)
    frames, trajectory, mismatches = replay_informed_sets(state)
    print(f"{args.run_id}: 回放 {len(frames)} 帧（0..{len(frames)-1} 步），计数校验不一致 {mismatches} 处")

    nodes = state["nodes"]
    pos = circle_positions(nodes)
    total_steps = len(frames) - 1

    fig, ax = plt.subplots(figsize=(7.2, 7.2))
    ax.set_xlim(-1.25, 1.25)
    ax.set_ylim(-1.25, 1.25)
    ax.set_aspect("equal")
    ax.axis("off")

    for source in nodes:
        for target in state["adjacency"][source]:
            x = [pos[source][0], pos[target][0]]
            y = [pos[source][1], pos[target][1]]
            ax.plot(x, y, color=EDGE_COLOR, lw=0.6, alpha=0.7, zorder=1)

    scatter = ax.scatter([], [], s=80, zorder=2)
    title = ax.set_title(args.run_id)

    def update(i: int):
        current = frames[i]
        x = [pos[n][0] for n in nodes]
        y = [pos[n][1] for n in nodes]
        colors = [INFORMED_COLOR if n in current else UNINFORMED_COLOR for n in nodes]
        scatter.set_offsets([[px, py] for px, py in zip(x, y)])
        scatter.set_color(colors)
        coverage = trajectory[i]["coverage"]
        title.set_text(f"{args.run_id}  第 {i} / {total_steps} 步  已对齐 {len(current)}/{len(nodes)}  覆盖率 {coverage:.3f}")
        return scatter, title

    ani = FuncAnimation(fig, update, frames=len(frames), interval=60, repeat=True, blit=False)
    if args.save:
        ani.save(args.save, writer="pillow", fps=15, dpi=140)
        print("SAVED", args.save)
    else:
        plt.show()


if __name__ == "__main__":
    main()
