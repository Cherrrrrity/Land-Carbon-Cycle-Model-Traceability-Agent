# P1 源码理解

`ai-trace understand` 读取本地自由格式 Fortran，调用 fparser2 构建语法树，并返回处于 `understood` 阶段的 `SharedState` JSON。代码理解 Agent 按调用方给出的状态符号和可选的过程作用域定位所有直接赋值，附带原始行号和证据。 [fparser2 解析器文档](https://fparser.readthedocs.io/en/stable/fparser2.html)

## 运行 BiomeE 验收样例

在 `AI-Trace/` 目录运行以下命令。

```sh
python -m pip install -e '.[fortran]'
ai-trace understand ../11.BiomeESS-2.03-MIP --file src/soil.F90 \
  --model-id BiomeE --revision 2.03-MIP --scope soil_mod::Soil_BGC \
  --state 'vegn%SOC' --query 'newM'
```

`--file` 和 `--state` 可重复。状态使用基础符号，例如 `vegn%SOC` 会匹配对应数组的各个元素赋值，具体索引保留在语句里。Fortran 符号及作用域按不区分大小写匹配。全部目标找到时退出码为 0，部分找到时为 1，JSON 中的 `unresolved_symbols` 列出缺失项。无匹配或输入解析错误时为 2，诊断写入标准错误。

- `code_ir` 包含用户标记的版本、实际解析文件的 SHA-256、分类后的语句，以及右侧读取和显式 `CALL` 的语法关系。
- `equations.equations` 保存直接写入的位置、原始代码行、规范化语句和支持的控制上下文。原始代码片段保留内部换行和缩进，并去掉首尾空白。
- `equations.context` 保存右侧符号在同文件同作用域中较早出现的赋值与声明初始化。若提供 `--query`，会追加按精确符号、语法关系和关键词排序的证据。

## 支持范围

输入限于显式选择的 UTF-8 自由格式源文件。带预处理指令或 `INCLUDE` 的文件需另行准备。保存的上下文覆盖本次样例中的 `DO`、`IF`，以及解析器识别的 `WHERE` 等条目。候选定义和显式调用来自静态语法，跨过程副作用、运行时绑定、分支可达性和数组别名需要后续证据。验收只读取源文件。

## 人工标注对照

| 模型和过程 | 目标符号 | 预期原始行号 | 结果 |
| --- | --- | --- | --- |
| 三碳库 `carbon_step` | `veg`、`litter`、`soil` | 18、19–20、21 | 三处全部命中 |
| BiomeE `Soil_BGC` | `vegn%SOC` | 66、68、94、95、96 | 五处全部命中 |

BiomeE 第 66、68 行均保留第 63 行的循环头。两个样例逐项检查了原始表达式或所在的完整源码片段。 [三碳库源文件](../examples/three_pool/three_pool.f90) [BiomeE 源文件](../../11.BiomeESS-2.03-MIP/src/soil.F90)

## 测试结果

验收日期 2026-11-25。包含 8 项 P1 测试和 12 项 P0 回归测试。

| 环境 | 运行方式 | 结果 |
| --- | --- | --- |
| Python 3.11.14、Pydantic 2.12.5、fparser 0.2.5 | 本地 wheel 安装后运行 | 20 通过，0 失败 |
| Python 3.13.12、Pydantic 2.12.4、fparser 0.2.5 | 从源码运行 | 20 通过，0 失败 |

已安装的 CLI 分别处理三碳库和 BiomeE 样例，输出均可加载为 `SharedState`，状态为 `understood`。P0 存档 JSON 可由 P1 的数据结构读取。在仅安装基础依赖的环境中，12 项 P0 测试仍通过，8 项 Fortran 测试按依赖条件跳过。
