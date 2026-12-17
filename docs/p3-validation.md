# P3 矩阵构建和增量验证

在完成 [P2](p2-validation.md) 并得到 `p2.json` 后运行：

```sh
ai-trace verify p2.json > p3.json
ai-trace verify p2.json --series model-series.json --tolerance 1e-9 > p3-compare.json
python -m unittest discover -s tests -v
```

`verify` 输出 `SharedState`，其中 `build` 包含矩阵或构建诊断，`validation` 包含单位检查、逐库残差和诊断。退出码 0 表示数值对照通过，1 表示失败或尚未验证，2 表示输入无效。仅有 P2 证据时，状态为 `unverified`，单位检查和静态碳流核对可以通过。

模型时序文件采用 [ModelSeries](../src/ai_trace/schemas/run.py) JSON 结构，包含 `origin: "model_output"`、`source`、`time_unit`、`pool_order`、`stock_units` 和至少两个按时间升序的 `samples`。每个样本含 `time` 与按指定池顺序排列的 `stocks`。范围需覆盖同一组碳库，储量单位和时间单位需与矩阵一致，采样间隔需等于 Euler 时间步。容差为每个碳库储量单位下的绝对容差。

## 构建和检查

实现适用于 P2 支持的固定步长线性过程。更新形式为 ΔC = B C + u，其中 B 使用接收库作行、供体库作列，库间转移同时产生供体扣减和接收项，系统外输入进入 u。时间步已乘入 B 和 u。每个系数都带表达式和源码证据，包括由碳库更新式支持的零项。

检查分别比较矩阵增量、逐条碳流汇总的增量和参考储量变化。矩阵与碳流不一致时返回带源码的矩阵修正反馈。时序差异报告具体碳库、比较时刻和有符号残差。

## 验收

三碳库顺序为 veg、litter、soil。B 的三行为 `(-0.10, 0, 0)`、`(0.10, -0.30, 0)`、`(0, 0.20, -0.05)`，u 为 `(2, 0, 0)`。从初始储量 `(10, 5, 20)` 计算出增量 `(1, -0.5, 0)`，逐库碳守恒残差和人工参考增量差异均在 `1e-12` 内。测试还覆盖缺少时序、矩阵系数有误和参考储量有误的情况。

BiomeE 仍需先从数组更新提取 CarbonIR。工作区有年度生态系统及 cohort 输出，逐步比较还需要与对应更新步长和碳库定义匹配的参考时序。本次验收使用三碳库的人工参考时序。

Python 3.13 和 fparser 0.2.5 环境中 26 项测试全部通过。使用 `identify` 的输出执行 `verify`，确认命令行可构建矩阵，并在缺少参考时序时返回 `unverified`。
