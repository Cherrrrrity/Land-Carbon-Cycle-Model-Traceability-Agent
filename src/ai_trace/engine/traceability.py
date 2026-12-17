"""Traceability metrics for a stationary, verified Euler carbon network."""

import numpy as np

from ai_trace.schemas.matrix import MatrixSpec
from ai_trace.schemas.run import AnalysisMetric, AnalysisResult, ModelSeries, ValidationReport


def _ineligible(reason: str) -> AnalysisResult:
    return AnalysisResult(status="ineligible", summary=reason)


def analyze_traceability(
    matrix: MatrixSpec, validation: ValidationReport, series: ModelSeries,
) -> AnalysisResult:
    if validation.status != "passed":
        return _ineligible("Traceability analysis requires passed matrix validation.")
    step = matrix.time.step
    if matrix.dependence != "constant" or matrix.time.form != "discrete_increment" or step is None:
        return _ineligible("This method requires a constant discrete Euler increment matrix.")

    pools = matrix.pool_order
    if set(series.pool_order) != set(pools) or series.time_unit != matrix.time.unit:
        return _ineligible("Stock series pools and time unit must match the matrix.")
    if len(set(series.stock_units)) != 1:
        return _ineligible("System metrics require a common stock unit.")
    start, end = matrix.time.start, matrix.time.end
    if (start is not None and series.samples[0].time < start) or (
        end is not None and series.samples[-1].time > end
    ):
        return _ineligible("Stock samples fall outside the matrix time domain.")

    if any(isinstance(value, str) for row in (*matrix.B, matrix.u) for value in row):
        return _ineligible("Traceability analysis requires numeric matrix coefficients.")
    size = len(pools)
    B = np.asarray(matrix.B, dtype=float)
    u = np.asarray(matrix.u, dtype=float)
    transition = np.eye(size) + B
    if (u < 0).any() or (transition < 0).any() or (transition > 1).any():
        return _ineligible("Euler stock retention and transfer must form a nonnegative mass-conserving update.")

    # Sum increments to check each donor's net loss without rounding a column
    # of the transition matrix to one when its external loss is small.
    roundoff = 8 * np.finfo(float).eps * size
    if (B.sum(axis=0) > roundoff * np.abs(B).sum(axis=0)).any():
        return _ineligible("A donor column gains mass without external input.")

    positions = [series.pool_order.index(pool) for pool in pools]
    stocks = np.asarray([sample.stocks for sample in series.samples])[:, positions]
    if (stocks < 0).any():
        return _ineligible("Stock samples must be nonnegative.")

    try:
        radius = np.max(np.abs(np.linalg.eigvals(transition)))
        if not np.isfinite(radius) or radius >= 1 - roundoff:
            return _ineligible("The Euler update lacks a numerically resolvable stable equilibrium.")
        with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
            input_rate = u.sum() / step
            if not np.isfinite(input_rate) or input_rate <= 0:
                return _ineligible("Residence time requires a finite positive total external input rate.")
            capacity = np.linalg.solve(-B, u)
            residence = capacity / input_rate
            potential = capacity - stocks
            # The final column is the system total in the corresponding units.
            capacity = np.append(capacity, capacity.sum())
            residence = np.append(residence, residence.sum())
            potential = np.column_stack((potential, potential.sum(axis=1)))
    except np.linalg.LinAlgError:
        return _ineligible("The Euler equilibrium could not be solved numerically.")

    if (capacity < 0).any() or not all(
        np.isfinite(values).all() for values in (capacity, residence, potential)
    ):
        return _ineligible("The equilibrium or its derived metrics are outside the finite physical range.")

    stock_unit = series.stock_units[0]
    labels = (*pools, None)
    metrics = [
        AnalysisMetric(name=name, value=float(value), unit=unit, pool_id=pool)
        for name, values, unit in (
            ("residence_time", residence, matrix.time.unit),
            ("capacity", capacity, stock_unit),
        )
        for pool, value in zip(labels, values)
    ]
    metrics.extend(
        AnalysisMetric(name="potential", value=float(value), unit=stock_unit, pool_id=pool, time=sample.time)
        for sample, values in zip(series.samples, potential)
        for pool, value in zip(labels, values)
    )
    return AnalysisResult(
        status="completed",
        summary="Computed equilibrium capacity, input-weighted residence time, and potential at each stock sample.",
        metrics=tuple(metrics),
    )
