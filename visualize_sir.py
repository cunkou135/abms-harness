# -*- coding: utf-8 -*-
"""SIR 网络传播动态效果图（基于真实生成模型回放 + 存储轨迹校验）。

回放 generated_models/sir_spread 的真实 Mesa 模型（同参数、同种子），逐帧记录每个
agent 的 S/I/R 状态；用 results/runs/<run_id>_trajectory.csv 校验每步计数一致性，
然后渲染动态效果图：
  - 左侧：接触网络，节点按状态着色（S=蓝、I=红、R=绿）
  - 右侧：S/I/R 计数曲线随时间推进（含峰值/累计，来自存储轨迹）

用法:
    py -3.12 visualize_sir.py run_001
    py -3.12 visualize_sir.py run_111 --save visualizations/sir_run_111.gif
    py -3.12 visualize_sir.py run_031 --fps 8 --dpi 110
"""

import argparse
import csv
import json
import sys
from pathlib import Path

import matplotlib

PROJECT_ROOT = Path(__file__).resolve().parent

COLOR_S = "#2F6BFF"   # 易感 S
COLOR_I = "#D94A4A"   # 感染 I
COLOR_R = "#4CAF50"   # 康复 R
COLOR_EDGE = "#C3CCDD"


def load_engine_state(run_id: str) -> dict:
    path = PROJECT_ROOT / "runtime" / "engine_states" / f"{run_id}.json"
    if not path.exists():
        available = sorted(p.stem for p in (PROJECT_ROOT / "runtime" / "engine_states").glob("run_*.json"))
        print(f"未找到 {path}")
        print("可用实例:", ", ".join(available[:12]), "..." if len(available) > 12 else "")
        sys.exit(1)
    return json.loads(path.read_text(encoding="utf-8"))


def load_trajectory(run_id: str) -> list[dict]:
    path = PROJECT_ROOT / "results" / "runs" / f"{run_id}_trajectory.csv"
    if not path.exists():
        print(f"未找到轨迹 {path}")
        sys.exit(1)
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def replay_model(model_dir: Path, engine: dict, n_records: int):
    """用真实生成模型回放，返回每帧 {node_id: state} 列表。"""
    sys.path.insert(0, str(model_dir))
    from src.model import SirModel  # noqa: F401

    parameters = engine["parameters"]
    seed = engine["seed"]
    model = SirModel(rng=seed, **parameters)

    def snapshot():
        return {agent.pos: agent.disease_state for agent in model.agents}

    frames = [snapshot()]
    for _ in range(1, n_records):
        model.step()
        frames.append(snapshot())
    return frames, model


def verify(frames, trajectory) -> int:
    mismatches = 0
    for k, row in enumerate(trajectory):
        counts = {"S": 0, "I": 0, "R": 0}
        for state in frames[k].values():
            counts[state] = counts.get(state, 0) + 1
        expected = {
            "S": int(row["susceptible_count"]),
            "I": int(row["infected_count"]),
            "R": int(row["recovered_count"]),
        }
        if counts != expected:
            mismatches += 1
            if mismatches <= 3:
                print(f"  第 {k} 步不一致: 回放={counts} 轨迹={expected}")
    return mismatches


def build_animation(model, frames, trajectory, run_id, fps, dpi, show_curves):
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    from matplotlib.animation import FuncAnimation
    from matplotlib.collections import LineCollection

    for _fp in (r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf"):
        try:
            font_manager.fontManager.addfont(_fp)
            plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
            break
        except Exception:
            pass
    plt.rcParams["axes.unicode_minus"] = False

    graph = model.grid.G
    nodes = list(graph.nodes())
    n = len(nodes)
    try:
        import networkx as nx

        pos = nx.spring_layout(graph, seed=42, k=0.72, iterations=60)
    except Exception:
        import math

        pos = {
            node: (math.cos(2 * math.pi * i / n), math.sin(2 * math.pi * i / n))
            for i, node in enumerate(nodes)
        }

    state_of = {node: "S" for node in nodes}
    steps = [int(row["index"]) for row in trajectory]
    s_series = [int(row["susceptible_count"]) for row in trajectory]
    i_series = [int(row["infected_count"]) for row in trajectory]
    r_series = [int(row["recovered_count"]) for row in trajectory]
    peak_series = [int(row["peak_infected"]) for row in trajectory]
    cum_series = [int(row["cumulative_infected"]) for row in trajectory]
    total_steps = steps[-1]

    if show_curves:
        fig = plt.figure(figsize=(13.5, 6.6))
        ax_net = fig.add_subplot(121)
        ax_cur = fig.add_subplot(122)
    else:
        fig = plt.figure(figsize=(8.0, 7.4))
        ax_net = fig.add_subplot(111)
        ax_cur = None

    ax_net.set_xlim(pos[0][0] - 0.12, pos[0][0] + 0.12)
    for node in nodes:
        ax_net.set_xlim(min(ax_net.get_xlim()[0], pos[node][0] - 0.12),
                        max(ax_net.get_xlim()[1], pos[node][0] + 0.12))
        ax_net.set_ylim(min(ax_net.get_ylim()[0], pos[node][1] - 0.12),
                        max(ax_net.get_ylim()[1], pos[node][1] + 0.12))
    ax_net.set_aspect("equal")
    ax_net.axis("off")

    segments = []
    for source in nodes:
        for target in graph.neighbors(source):
            if source < target:
                segments.append([pos[source], pos[target]])
    ax_net.add_collection(
        LineCollection(segments, colors=COLOR_EDGE, linewidths=0.5, alpha=0.65, zorder=1)
    )
    scatter = ax_net.scatter([], [], s=16, zorder=2)
    ax_net.scatter([], [], s=0, label="易感 S")
    ax_net.scatter([], [], s=0, label="感染 I")
    ax_net.scatter([], [], s=0, label="康复 R")
    ax_net.legend(loc="lower left", fontsize=9, frameon=False, scatterpoints=1)
    title = ax_net.set_title("")

    (line_s,) = ax_cur.plot(steps, s_series, color=COLOR_S, lw=2, label="易感 S")
    (line_i,) = ax_cur.plot(steps, i_series, color=COLOR_I, lw=2.5, label="感染 I")
    (line_r,) = ax_cur.plot(steps, r_series, color=COLOR_R, lw=2, label="康复 R")
    dot_s = ax_cur.scatter([], [], color=COLOR_S, s=42, zorder=3)
    dot_i = ax_cur.scatter([], [], color=COLOR_I, s=42, zorder=3)
    dot_r = ax_cur.scatter([], [], color=COLOR_R, s=42, zorder=3)
    cursor = ax_cur.axvline(0, color="#666666", lw=1.2, ls="--", alpha=0.8)
    ax_cur.set_xlim(0, total_steps)
    ax_cur.set_ylim(0, 400)
    ax_cur.set_xlabel("仿真步 step")
    ax_cur.set_ylabel("人数")
    ax_cur.grid(color="#E4E4E4", linewidth=0.7, alpha=0.7)
    ax_cur.spines[["top", "right"]].set_visible(False)
    ax_cur.legend(loc="center right", fontsize=9, frameon=False)

    def update(i: int):
        for node in nodes:
            state_of[node] = frames[i].get(node, "S")
        x = [pos[node][0] for node in nodes]
        y = [pos[node][1] for node in nodes]
        colors = [COLOR_S if state_of[node] == "S"
                  else COLOR_I if state_of[node] == "I"
                  else COLOR_R for node in nodes]
        scatter.set_offsets([[px, py] for px, py in zip(x, y)])
        scatter.set_color(colors)
        inf = i_series[i]
        title.set_text(
            f"{run_id}  第 {steps[i]} / {total_steps} 步\n"
            f"易感 {s_series[i]}   感染 {inf}   康复 {r_series[i]}\n"
            f"峰值 {peak_series[i]}   累计感染 {cum_series[i]}"
        )
        artists = [scatter, title]
        if ax_cur is not None:
            dot_s.set_offsets([[steps[i], s_series[i]]])
            dot_i.set_offsets([[steps[i], i_series[i]]])
            dot_r.set_offsets([[steps[i], r_series[i]]])
            cursor.set_xdata([steps[i]])
            artists += [dot_s, dot_i, dot_r, cursor]
        return artists

    ani = FuncAnimation(fig, update, frames=len(frames), interval=max(30, int(1000 / fps)),
                        repeat=True, blit=False)
    return fig, ani


def main() -> None:
    parser = argparse.ArgumentParser(description="SIR 网络传播动态效果图")
    parser.add_argument("run_id", nargs="?", default="run_001", help="实例编号，如 run_111")
    parser.add_argument("--save", default=None, help="GIF 保存路径；缺省保存到 visualizations/")
    parser.add_argument("--fps", type=int, default=10, help="帧率（默认 10）")
    parser.add_argument("--dpi", type=int, default=110, help="渲染分辨率（默认 110）")
    parser.add_argument("--no-curves", action="store_true", help="只显示网络面板，不显示 S/I/R 曲线")
    parser.add_argument("--model-dir", default=str(PROJECT_ROOT / "generated_models" / "sir_spread"))
    args = parser.parse_args()

    run_id = args.run_id
    engine = load_engine_state(run_id)
    trajectory = load_trajectory(run_id)

    print(f"{run_id}: 参数 {engine['parameters']}  种子 {engine['seed']}  轨迹 {len(trajectory)} 条记录")
    frames, model = replay_model(Path(args.model_dir), engine, len(trajectory))
    mismatches = verify(frames, trajectory)
    print(f"回放 {len(frames)} 帧（0..{len(frames) - 1} 步），计数校验不一致 {mismatches} 处")

    fig, ani = build_animation(model, frames, trajectory, run_id, args.fps, args.dpi,
                               show_curves=not args.no_curves)
    save_path = args.save or str(PROJECT_ROOT / "visualizations" / f"sir_{run_id}.gif")
    Path(save_path).parent.mkdir(parents=True, exist_ok=True)
    ani.save(save_path, writer="pillow", fps=args.fps, dpi=args.dpi)
    print("SAVED", save_path)
    print("提示: 在浏览器或图片查看器中打开 GIF 即可观看动态效果。")


if __name__ == "__main__":
    main()
