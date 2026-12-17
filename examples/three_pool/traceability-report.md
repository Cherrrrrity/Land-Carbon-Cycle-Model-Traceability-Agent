# Traceability 分析报告

- 模型和版本 · three-pool / p4-fixture
- 矩阵验证 · passed (fixture)
- 参考储量 · hand-calculated three-pool benchmark
- 时间步长 · 1 day

## 平衡容量与停留时间

| 碳库 | Residence time (day) | Capacity (kg C m-2) |
| --- | ---: | ---: |
| veg | 10 | 20 |
| litter | 3.3333333 | 6.6666667 |
| soil | 13.333333 | 26.666667 |
| 系统合计 | 26.666667 | 53.333333 |

## 储碳潜力 (kg C m-2)

| 时间 (day) | veg | litter | soil | 系统合计 |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 10 | 1.6666667 | 6.6666667 | 18.333333 |
| 1 | 9 | 2.1666667 | 6.6666667 | 17.833333 |

## 计算口径

在 ΔC = BC + u 中，通过 −B C* = u 求平衡容量。各库停留时间是其平衡容量除以系统总输入速率
Σu / Δt，表示单位外部输入在各库累计停留的期望时间。储碳潜力为 C* − C(t)，保留正负号。
[指标定义依据](https://agupubs.onlinelibrary.wiley.com/doi/full/10.1029/2021JG006764)
