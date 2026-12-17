"""Compare Euler matrix increments with flux ledgers and source-model stock series."""

from math import isclose, isfinite

from ai_trace.engine.euler import EulerInputError, read_euler_network
from ai_trace.schemas.carbon import CarbonIR, Issue
from ai_trace.schemas.matrix import MatrixBuildResult
from ai_trace.schemas.run import (
    Correction, ModelSeries, PoolResidual, ValidationOutcome, ValidationReport,
)


def validate_euler_matrix(
    carbon: CarbonIR, build: MatrixBuildResult, series: ModelSeries | None, tolerance: float,
) -> ValidationOutcome:
    if not isfinite(tolerance) or tolerance < 0:
        raise ValueError("absolute tolerance must be finite and nonnegative")
    mode = "static" if series is None else "fixture" if series.origin == "fixture" else "model_comparison"

    def blocked(issues: tuple[Issue, ...], target: str | None = None, unit_check: str = "unverified"):
        return ValidationOutcome(
            report=ValidationReport(
                status="failed" if unit_check == "failed" else "unverified",
                mode=mode, unit_check=unit_check, issues=issues,
            ),
            correction=Correction(target=target, issues=issues) if target else None,
        )

    if carbon.unresolved:
        return blocked(carbon.unresolved, "process")
    try:
        network = read_euler_network(carbon)
    except EulerInputError as error:
        return blocked((error.issue,), "process", "failed" if error.issue.code == "unit_mismatch" else "unverified")
    matrix = build.matrix
    if matrix is None or build.issues:
        return blocked(build.issues, "matrix")
    units = {pool.id: pool.unit for pool in carbon.pools}
    order = matrix.pool_order
    if (
        set(order) != set(units) or matrix.time.form != "discrete_increment"
        or matrix.time.step != network.step or matrix.time.unit != network.time_unit
        or matrix.dependence != "constant"
        or any(not isinstance(value, float) for row in (*matrix.B, matrix.u) for value in row)
    ):
        return blocked((Issue(code="matrix_contract", message="Matrix does not match the Euler network."),), "matrix")

    def predict(stocks):
        return tuple(sum(value * stock for value, stock in zip(row, stocks)) + offset
                     for row, offset in zip(matrix.B, matrix.u))

    def ledger(stocks):
        stock_by_pool = dict(zip(order, stocks))
        result = dict.fromkeys(order, 0.0)
        for rate in network.rates:
            amount = network.step * rate.coefficient
            if rate.source is not None:
                amount *= stock_by_pool[rate.source]
                result[rate.source] -= amount
            if rate.target is not None:
                result[rate.target] += amount
        return tuple(result[pool] for pool in order)

    # Zero and the unit vectors span all inputs of this affine update.
    probes = ((0.0,) * len(order), *(
        tuple(float(i == j) for j in range(len(order))) for i in range(len(order))
    ))
    for stocks in probes:
        for pool, predicted, expected in zip(order, predict(stocks), ledger(stocks)):
            if not isfinite(predicted) or not isfinite(expected) or abs(predicted - expected) > tolerance:
                evidence = tuple(dict.fromkeys(
                    site for term in matrix.provenance if term.row_pool == pool for site in term.evidence
                ))
                issue = Issue(code="balance_mismatch", message=f"Matrix and flux ledger differ for {pool}.",
                              evidence=evidence)
                return ValidationOutcome(
                    report=ValidationReport(status="failed", mode=mode, unit_check="passed", issues=(issue,)),
                    correction=Correction(target="matrix", issues=(issue,)),
                )
    if series is None:
        return blocked((Issue(code="missing_series", message="Stock series required for numerical comparison."),),
                       unit_check="passed")
    if set(series.pool_order) != set(order):
        return blocked((Issue(code="series_pools", message="Stock series must cover all matrix pools."),))
    if dict(zip(series.pool_order, series.stock_units)) != units or series.time_unit != network.time_unit:
        return blocked((Issue(code="series_units", message="Stock series units must match the matrix units."),),
                       unit_check="failed")

    positions = tuple(series.pool_order.index(pool) for pool in order)
    balances = []
    differences = []
    issues = []
    for earlier, later in zip(series.samples, series.samples[1:]):
        if not isclose(later.time - earlier.time, network.step, rel_tol=1e-9):
            return blocked((Issue(code="series_step", message="Sample spacing must match the Euler step."),),
                           unit_check="passed")
        stocks = tuple(earlier.stocks[i] for i in positions)
        changes = tuple(later.stocks[i] - earlier.stocks[i] for i in positions)
        for pool, predicted, expected, observed in zip(order, predict(stocks), ledger(stocks), changes):
            balance, difference = predicted - expected, predicted - observed
            if not isfinite(balance) or not isfinite(difference):
                return blocked((Issue(code="nonfinite_residual", message=f"Non-finite increment for {pool}."),),
                               unit_check="passed")
            fields = dict(pool_id=pool, time=later.time, unit=units[pool], tolerance=tolerance)
            balances.append(PoolResidual(residual=balance, **fields))
            differences.append(PoolResidual(residual=difference, **fields))
            if abs(balance) > tolerance or abs(difference) > tolerance:
                evidence = tuple(dict.fromkeys(
                    site for term in matrix.provenance if term.row_pool == pool for site in term.evidence
                ))
                issues.append(Issue(
                    code="balance_mismatch" if abs(balance) > tolerance else "model_difference",
                    message=f"{pool} at {later.time}: balance residual {balance:g}, model difference {difference:g}.",
                    evidence=evidence,
                ))
    return ValidationOutcome(report=ValidationReport(
        status="failed" if issues else "passed", mode=mode, unit_check="passed",
        balance_residuals=tuple(balances), model_differences=tuple(differences), issues=tuple(issues),
    ))
