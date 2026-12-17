# AI-Trace 架构

各节点使用 Pydantic v2 对象交换数据。CLI 和 Python API 共用同一编排器。Provider、解析器、Agent 和计算引擎由调用方组装，各实现可单独替换。

| 模块 | 职责 |
| --- | --- |
| `schemas/` | 定义源代码证据、Carbon IR、矩阵、验证、分析和 Shared State 的数据契约 |
| `parsers/` | 声明源代码解析和证据检索接口。RAG 由 Agent 作为共享工具调用 |
| `agents/` | 声明五个 Agent 及可替换的 `LLMClient`。上游节点产出仅通过类型化接口传递 |
| `engine/` | 声明确定性的矩阵构建、科学验证和 Traceability 计算接口 |
| `orchestration/` | 保存运行状态，控制顺序、修正范围、重试上限和分析准入 |
| `adapters/` | 封装模型特有数据和转换。P0 提供手工标注的三碳库适配器 |
| `cli.py` | 运行示例并导出 JSON 或 JSON Schema |
| `examples/`、`tests/` | 保存人工基准及接口、科学算例和编排回归测试 |

```mermaid
flowchart TD
    A[模型源码或人工标注] --> B[解析器生成 Code IR]
    B --> C[代码理解 Agent]
    C -->|方程证据| D[过程识别 Agent]
    D -->|Carbon IR| E[矩阵构建 Agent]
    E -->|矩阵或构建诊断| F[验证 Agent]
    S[原模型储量时序] --> F
    F -->|过程修正| D
    F -->|矩阵修正| E
    F -->|验证通过| G[分析 Agent]
    S --> G
    F -->|失败或待验证且无法继续修正| H[停止并保留诊断]
    G -->|满足方法条件| I[分析结果]
    G -->|方法条件不足| H
```

## Agent 接口

| Agent | 输入 | 输出与职责 |
| --- | --- | --- |
| 代码理解 | `CodeIR` | `EquationEvidence`，定位状态更新方程和代码行 |
| 过程识别 | `EquationEvidence`、可选的过程修正 | `CarbonIR`，识别碳库、通量和参数，记录未决过程 |
| 矩阵构建 | `CarbonIR`、可选的矩阵修正 | `MatrixBuildResult`，承载确定性引擎生成的 `MatrixSpec` 或结构化诊断 |
| 验证 | `CarbonIR`、`MatrixBuildResult`、可选的 `ModelSeries` | `ValidationOutcome`，保存引擎验证报告及指向过程或矩阵节点的修正 |
| 分析 | `MatrixSpec`、已通过的 `ValidationReport`、`ModelSeries` | `AnalysisResult`，由确定性引擎检查方法条件并产出指标，条件不足时返回 `ineligible` |

P0 用人工标注的数据实现上述五个端口。P1 的代码理解 Agent 从 Fortran Code IR 中定位调用方指定的状态写入，并通过同一接口产出方程证据。后续 LLM 用于解释源码和诊断歧义，矩阵求值、单位检查、守恒验证及指标计算由科学引擎执行。模型适配器负责提供源版本及可独立核对的原模型数据。真实模型的执行需要用户明确授权。

## 数据契约

- **Code IR** 记录模型修订版本、语言、源文件清单、源码语句和程序依赖。`CodeEvidence` 保存相对源根目录的路径、从 1 开始且含端点的行号范围、符号与表达式。P1 补充源文件 SHA-256、作用域、规范化语句和已识别的控制语句。
- **Carbon IR** 记录生态学意义上的碳库、有向通量、参数和未决项。通量只用一条记录连接供体与受体。`source=null` 表示外部输入，`target=null` 表示外部输出。库存和通量各自带单位及源码证据。条件、状态依赖与时变关系可以保留为表达式，歧义归入 `unresolved`。
- **MatrixSpec** 用 `pool_order` 指定库存向量顺序。`B[i,j]` 的列索引表示供体，行索引表示受体，对角元素包含库总流出的负贡献。`u` 表示外源输入。离散增量方程 `X[t+Δt] = X[t] + B X[t] + u` 的系数和输入已经包含时间步缩放。连续方程采用 `dX/dt = B X + u`。时域记录时间单位、步长和已知有效范围。
- **矩阵证据** 对 `B`、`u` 及存在时的 `A`、`K`、`xi` 逐项保存计算表达式和源码位置，包括结构零。仅在可证明 `B = A K xi` 时由引擎填写三个因子。系数可为有限数值或符号表达式，`dependence` 记录常量、时变或状态依赖。
- **ValidationReport** 同时记录单位检查、逐碳库守恒残差、与原模型的差异、容差、验证模式和诊断。真实模型只有完整的对照数据、已解决的 Carbon IR 和逐库检查通过时才进入分析。`static` 模式用 `unverified` 表示证据不足，或用 `failed` 表示发现错误。三碳库演示用独立的 `fixture` 模式。
- **SharedState** 保存任务与阶段、中间对象、参考时序、当前验证结果、带证据的往次修正、重试次数及人工确认记录。状态以不可变快照更新，可通过 `model_dump_json` 和 `model_validate_json` 往返。P0 运行从 `ready` 状态开始，确认记录供查阅，跨进程恢复和交互确认留给后续实现。

验证节点可将修正定向到过程识别或矩阵构建。过程修正会重建矩阵。矩阵修正会重用当前 Carbon IR。超过重试上限或缺少可执行的修正时保留诊断并停止。默认允许一次修正，可在初始状态中调节 `max_retries`。

## 阶段验收

P0 验收以三碳库案例走完整流程为准。测试独立求取示例 V、L、S 的单步储量增量，并与人工基准及矩阵结果核对。P1 验收对照三碳库 Fortran 样例和 BiomeE `Soil_BGC` 的人工行号标注。后续阶段依次实现 P2 的过程提取、P3 的矩阵与原模型对照，以及 P4 的 Traceability 指标和第二模型接入。[P1 使用方法与验收记录](p1-validation.md)

[Pydantic 模型与 JSON Schema 文档](https://pydantic.dev/docs/validation/2.11/concepts/models/)
