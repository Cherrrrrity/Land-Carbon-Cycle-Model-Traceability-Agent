# AI-assisted Traceability Analysis

AI-Trace 提供陆地碳循环模型的结构化接口和五个 Agent 的工作流原型。P1 支持从选定的自由格式 Fortran 源文件提取状态写入证据。P0 的三碳库演示使用人工标注的数据走通完整的模拟工作流。

需要 Python 3.11 或更新版本。请在本项目目录运行以下命令。

```sh
python -m pip install -e .
ai-trace demo
ai-trace schema
python -m unittest discover -s tests -v
```

`demo` 输出完整的 `SharedState` JSON。示例的验证模式为 `fixture`，分析状态为 `simulated`，指标列表为空。`schema` 输出该状态及嵌套数据对象的 JSON Schema。三碳库基准测试独立对照示例源代码、矩阵更新量和碳守恒。

安装 Fortran 扩展后，可以从三碳库源文件定位更新方程。

```sh
python -m pip install -e '.[fortran]'
ai-trace understand . --file examples/three_pool/three_pool.f90 \
  --model-id three-pool --revision p1-fixture \
  --scope three_pool_model::carbon_step --state veg --state litter --state soil
python -m unittest discover -s tests -v
```

P2 的 `ai-trace identify` 读取 `understand` 输出的 JSON，从支持的显式 Euler 更新式提取碳库、带方向的碳流和参数。

P4 从 P3 数值验证通过的 `SharedState` 计算停留时间、平衡储碳容量和各时刻的储碳潜力。支持具有稳定平衡和正外部输入的常系数 Euler 碳循环矩阵。

```sh
ai-trace verify p2.json --series model-series.json > p3.json
ai-trace analyze p3.json > traceability-report.md
ai-trace analyze p3.json --format json > p4.json
```

`analyze` 默认生成 Markdown 报告，JSON 模式保留原验证证据和 `analysis.metrics`。无时刻的指标表示固定的平衡容量和停留时间，`pool_id: null` 表示系统合计。退出码 0 表示分析完成，1 表示验证未通过或矩阵不满足计算条件，2 表示输入无效。

- [P4 三碳库 Traceability 报告](examples/three_pool/traceability-report.md)
- [P3 矩阵构建、验证和验收记录](docs/p3-validation.md)
- [P2 使用方法与验收记录](docs/p2-validation.md)
- [P1 使用方法与验收记录](docs/p1-validation.md)
- [架构与接口](docs/architecture.md)
- [三碳库人工基准](examples/three_pool/README.md)
- [P0 测试记录](docs/p0-validation.md)
