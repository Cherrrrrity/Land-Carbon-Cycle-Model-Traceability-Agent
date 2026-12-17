# P2 碳库和碳流提取

在项目目录安装 Fortran 扩展后运行：

```sh
python -m pip install -e '.[fortran]'
ai-trace understand . --file examples/three_pool/three_pool.f90 \
  --model-id three-pool --revision p2-fixture \
  --scope three_pool_model::carbon_step --state veg --state litter --state soil > p1.json
ai-trace identify p1.json --stock-unit 'kg C m-2' --time-unit day > p2.json
python -m unittest discover -s tests -v
```

`identify` 读取 P1 的 `SharedState`，输出 `stage=identified` 和 `carbon_ir`。退出码 0 表示提取完成，1 表示 `carbon_ir.unresolved` 有待确认项，2 表示输入无法读取、JSON 无效或工作流阶段不符。单位由调用者提供。支持的周转系数单位和碳流单位由显式 Euler 更新式推导。

## 适用范围

输入为单个直线执行的 Fortran 过程，调用者指定全部参与该网络更新的标量碳库。每个碳库有一个显式 Euler 更新式，各库使用同一个正数时间步。碳流在首个储量更新前定义，形式为常量外部输入或常量系数乘源库储量。提取器通过更新式中同一变量的正负项确定输入、转移或输出，并保留流量定义、系数声明和相关库更新式的原始位置。

遇到可见的条件控制、调用、多重定义、未选中更新式仍引用该碳流或无法解释的速率表达式时，返回带源码证据的待确认项。分支可达性、别名、跨过程及非局部副作用超出当前证据范围。BiomeE 土壤碳池的数组更新以及更复杂的分配和环境调节表达式需要扩展提取规则。验收使用静态源码证据。

## 三碳库对照

| 源码变量 | 碳流方向 | 速率表达式 | 定义行 |
| --- | --- | --- | --- |
| `incoming` | 外部 → veg | `c_input` | 12 |
| `veg_to_litter` | veg → litter | `k_veg * veg` | 13 |
| `litter_to_soil` | litter → soil | `k_litter_to_soil * litter` | 14 |
| `litter_resp` | litter → 外部 | `k_litter_resp * litter` | 15 |
| `soil_resp` | soil → 外部 | `k_soil_resp * soil` | 16 |

自动提取的 3 个碳库、5 条碳流和 6 个参数与 P0 人工基准一致。Python 3.13 和 fparser 0.2.5 环境下，23 项测试全部通过，覆盖三碳库人工对照、漏选碳库和 BiomeE 待确认返回。
