"""Render the P4 analysis state as a Markdown report."""

import re
from html import escape

from ai_trace.schemas.run import SharedState

_METHOD_SOURCE = "https://agupubs.onlinelibrary.wiley.com/doi/full/10.1029/2021JG006764"


def _text(value: str) -> str:
    return re.sub(r"([\\`*_{}\[\]|])", r"\\\1", escape(" ".join(value.split())))


def traceability_markdown(state: SharedState) -> str:
    if state.validation is None:
        raise ValueError("the traceability report requires a validation result")
    report = state.validation.report
    source = state.code_ir.source
    lines = [
        "# Traceability 分析报告",
        "",
        f"- 模型和版本 · {_text(source.model_id)} / {_text(source.revision)}",
        f"- 矩阵验证 · {report.status} ({report.mode})",
    ]
    if state.model_series is not None:
        lines.append(f"- 参考储量 · {_text(state.model_series.source)}")
    if report.status != "passed":
        lines.extend(("", "## 验证诊断", ""))
        lines.extend(f"- {_text(issue.message)}" for issue in report.issues)
        return "\n".join(lines)
    if state.analysis is None:
        raise ValueError("the traceability report requires an analysis result")
    if state.analysis.status != "completed":
        lines.extend(("", "## 分析条件", "", _text(state.analysis.summary)))
        return "\n".join(lines)

    assert state.build is not None and state.build.matrix is not None and state.model_series is not None
    matrix, series = state.build.matrix, state.model_series
    labels = tuple((_text(pool), pool) for pool in matrix.pool_order) + (("系统合计", None),)
    metrics = {(m.name, m.pool_id, m.time): m.value for m in state.analysis.metrics}
    time_unit, stock_unit = _text(matrix.time.unit), _text(series.stock_units[0])
    lines.extend((
        f"- 时间步长 · {matrix.time.step:.8g} {time_unit}",
        "",
        "## 平衡容量与停留时间",
        "",
        f"| 碳库 | Residence time ({time_unit}) | Capacity ({stock_unit}) |",
        "| --- | ---: | ---: |",
    ))
    for label, pool in labels:
        residence = metrics["residence_time", pool, None]
        capacity = metrics["capacity", pool, None]
        lines.append(f"| {label} | {residence:.8g} | {capacity:.8g} |")

    lines.extend((
        "",
        f"## 储碳潜力 ({stock_unit})",
        "",
        f"| 时间 ({time_unit}) | " + " | ".join(label for label, _ in labels) + " |",
        "| ---: |" + " ---: |" * len(labels),
    ))
    for sample in series.samples:
        values = " | ".join(f"{metrics['potential', pool, sample.time]:.8g}" for _, pool in labels)
        lines.append(f"| {sample.time:.8g} | {values} |")

    lines.extend((
        "",
        "## 计算口径",
        "",
        "在 ΔC = BC + u 中，通过 −B C* = u 求平衡容量。各库停留时间是其平衡容量除以系统总输入速率",
        "Σu / Δt，表示单位外部输入在各库累计停留的期望时间。储碳潜力为 C* − C(t)，保留正负号。",
        f"[指标定义依据]({_METHOD_SOURCE})",
    ))
    return "\n".join(lines)
