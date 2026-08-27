# Agent 生成式 Mesa ABMS 实验原型

本项目把唯一领域输入 `input/scenario.md` 推进为可执行 ABMS：DeepSeek Harness Orchestrator 形成 ODD-E、语义 Agent、Mesa Manifest、模型源代码、测试、实验配置、调度与分析；可信 Python/MCP 底座只负责校验、安全门禁、Mesa 3.5.1 子进程执行、状态和通用统计，不含任何场景行为。

## 当前架构

```text
scenario.md
  -> Harness LLM
  -> ODD-E [人工科学审查 1]
  -> metric formulas [人工科学审查 2]
  -> semantic Agent definitions / key rules [人工科学审查 3]
  -> Mesa Manifest + implementation plan
  -> LLM-generated model project
  -> AST/import/pytest/traceability gates
  -> deterministic reproducibility pilot [人工科学审查 4]
  -> code-hash-bound config and task graph
  -> Mesa subprocess runs + DataCollector artifacts
  -> generic statistics/plot + LLM narrative
```

## 职责边界

- `AGENTS.md`：唯一 Orchestrator、人工确认、代码生成和证据边界。
- `.dsh/skills/experiment-preparation`：想定、ODD-E、语义 Agent、Manifest、pilot 后配置/任务。
- `.dsh/skills/model-development`：LLM 生成 Mesa 源码、测试、追踪映射和 pilot。
- `.dsh/skills/runtime-control`：代码哈希绑定的任务调度、运行验证与分析。
- `.dsh/skills/anomaly-recovery`：真实构建、测试、pilot、Mesa 运行和结果异常的有限修复。
- `mcp_server.py`：向 Harness 暴露细粒度工具；不存在一键生成/运行工具。
- `backend/model_development.py`：Manifest、受限生成目录、AST、pytest、pilot、代码哈希和补丁审计。
- `backend/mesa_worker.py`：加载 LLM 生成的 `mesa.Model`，运行并提取 `DataCollector`。
- `backend/simulator.py`：场景无关的 Mesa 子进程网关，不实现 Agent 行为或固定指标。
- `backend/preparation.py`：ODD-E/语义定义和 Mesa Manifest 参数配置校验、任务展开。
- `backend/runtime_control.py`：统一实例状态、依赖、revision 与控制轨迹。
- `backend/anomaly.py`：从真实错误和文件证据形成异常上下文。
- `backend/analysis.py`：按生成 Manifest/配置声明的指标做通用聚合和绘图。
- `generated_models/<model_id>/`：由 Harness LLM 为当前想定生成的独立模型工程。
- `workspace/`、`runtime/`、`results/`：生成材料、状态/证据和实验输出。

`backend/` 不允许出现 Boids、信息传播等场景实现。正常实验不注入人工故障。

## Mesa 生成模型契约

Manifest 固定：

- `engine.name = mesa`
- `engine.version = 3.5.1`
- 入口是 `src.*` 中的 `mesa.Model` 子类；
- 构造函数接收 `rng` 和 Manifest 声明的全部参数；
- Agent 继承 `mesa.Agent`；
- 模型拥有 `mesa.DataCollector`；
- 所有 required metrics 是真实、有限的模型级数值；
- 至少四个生成 pytest 文件；
- `odde_code_map.json` 将 ODD-E 条目映射到真实源码符号和测试。

代码仅可写入活动生成模型目录。AST 门禁拒绝未允许的导入以及 `eval`、`exec`、`open` 等调用。模型在独立子进程和限定工作目录中执行，并受超时约束；这是一层原型级隔离，不等同于虚拟机或操作系统级安全沙箱。

## 三阶段流程

### 阶段一：生成、构建和 pilot

1. LLM 形成 ODD-E，用户进行第一次科学审查。
2. LLM 明确指标名称/公式以及关键行为/交互规则，用户分别进行第二、第三次科学审查；Agent 生成模式由系统自动选择并纳入规则审查。
3. LLM 创建 Mesa Manifest/计划并逐文件生成源码和测试，执行 AST/语法、导入契约、pytest 和 ODD-E 追踪检查。
4. 使用小参数、固定种子运行两次 pilot；要求 Agent 存在、指标完整/有限且逐步记录完全可复现。用户审查真实 pilot 结果后，系统自动继续配置、调度、运行和分析。

四次审查保存在 `workspace/scientific_reviews.json`，并绑定当前 ODD-E、Agent 定义或模型代码哈希/pilot 报告。相关产物改变后旧审查会显示为 `stale`，不能用于放行后续阶段。普通工程选择不会打断自动闭环；大规模运行、科学语义补丁和删减实验等例外仍需确认。

### 阶段二：配置、调度和结果

1. LLM 生成 schema-version-2 配置，参数必须来自 Manifest。
2. 任务记录精确模型 revision 和 code hash。
3. 每个实例经 `initialize -> start -> run` 启动真实 Mesa 子进程。
4. Worker 写出轨迹 CSV 和汇总 JSON；分析器核对代码哈希、指标与完整性后聚合和画图。

### 阶段三：诊断和有限修复

1. 构建、测试、pilot、运行、超时或结果错误形成结构化上下文。
2. LLM 只能补丁 `generated_models/<id>/`，最多 5 次。
3. 科学语义变化需要真实用户确认；纯实现/API 修复可有限自主执行。
4. 每次补丁保存 diff、理由、revision 和新哈希，并使 build、pilot、config、tasks、results 全部失效。
5. 修复后必须从构建和 pilot 重新通过，禁止混用代码版本。

## 安装与启动

```powershell
Set-Location -LiteralPath 'E:\work\jk项目\课题八\260823\abms-agent-mvp'
py -m pip install -r .\requirements.txt
dsh web --patch .\cordis.patch.yml --no-open
```

打开 `http://127.0.0.1:3080`，选择本目录作为工作区，新建会话，输入：

```text
从 input/scenario.md 开始完成这个 ABMS 实验。自动完成工程开发与真实 Mesa 运行闭环，只在 ODD-E、指标公式、关键行为规则和真实 pilot 结果四处暂停供我科学审查；每次确认后记录对应 scientific review 并自动继续。严格按 Project State 加载对应 Skill，不修改可信后端，不进行跨场景语义映射。
```

## 从旧 Mock 版本迁移

当前目录可能仍保留旧 Mock Engine 的 81 次结果。新后端会返回 `migration_required=true`，不会把旧结果当作 Mesa v2 结果。重启 Harness 后，在新会话中明确要求：

```text
重置演示项目，并确认清除所有旧 Mock 自动生成物。
```

Agent 调用 `reset_demo_project(confirm=true)` 后保留源码、四个 Skill 和 `input/scenario.md`，清除旧 ODD-E、配置、任务、生成模型和结果，然后从 `SCENARIO_READY` 重新开始。

## 本地验证

```powershell
py -B -m pytest -q
```

测试使用 `tests/fixtures/mesa_counter_model` 作为明确标记的基础设施夹具，并在系统临时目录完成完整闭环，不写入正式 Project State，也不构成科学结果。

## 仍然存在的边界

- 当前只启用 Mesa 3.5.1；Repast Adapter 尚未实现。
- 子进程、AST 和路径限制是原型级安全边界，不是强隔离容器。
- 任意复杂模型能否正确生成不能由结构测试保证；必须依赖 ODD-E 追踪、领域不变量、pilot、重复性和用户语义确认。
- 当前模型修复采用整文件补丁和审计 diff，不做跨模型自动知识迁移。
