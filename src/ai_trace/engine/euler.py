"""Build constant Euler increment matrices from the supported P2 flux forms."""

import re
from collections import defaultdict
from dataclasses import dataclass
from math import isfinite

from ai_trace.agents.process_identification import scalar_euler_update
from ai_trace.schemas.carbon import CarbonIR, Issue
from ai_trace.schemas.code import CodeEvidence
from ai_trace.schemas.matrix import MatrixBuildResult, MatrixSpec, MatrixTermEvidence, TimeDomain


class EulerInputError(ValueError):
    def __init__(self, code: str, message: str, evidence: tuple[CodeEvidence, ...] = ()) -> None:
        super().__init__(message)
        self.issue = Issue(code=code, message=message, evidence=evidence)


@dataclass(frozen=True)
class Rate:
    source: str | None
    target: str | None
    coefficient: float
    symbol: str
    evidence: tuple[CodeEvidence, ...]


@dataclass(frozen=True)
class EulerNetwork:
    step: float
    time_unit: str
    step_symbol: str
    step_evidence: tuple[CodeEvidence, ...]
    rates: tuple[Rate, ...]


def read_euler_network(carbon: CarbonIR) -> EulerNetwork:
    parameters = {p.symbol.casefold(): p for p in carbon.parameters}
    if len(parameters) != len(carbon.parameters):
        raise EulerInputError("ambiguous_parameter", "Parameter symbols must be unique.")
    step_symbols = set()
    expected = {}
    units = {p.unit for p in carbon.pools}
    if len(units) != 1:
        raise EulerInputError("unit_mismatch", "Stock units must match for the supported Euler network.")
    stock_unit = units.pop()
    for pool in carbon.pools:
        matches = [
            match for site in pool.evidence
            if (match := scalar_euler_update(site)) and match[1] == pool.state_symbol.casefold()
        ]
        if len(matches) != 1:
            raise EulerInputError("unsupported_update", f"Expected one Euler update for {pool.id}.", pool.evidence)
        match = matches[0]
        step_symbols.add(match[2])
        terms = re.findall(r"([-+]?)([a-z][a-z0-9_]*)", match[3])
        expected[pool.id] = sorted(("-" if sign == "-" else "+", symbol) for sign, symbol in terms)
    step = parameters.get(next(iter(step_symbols))) if len(step_symbols) == 1 else None
    if step is None or step.value is None or step.value <= 0:
        raise EulerInputError("invalid_step", "Expected one shared positive time step.")

    stocks = {pool.id: pool.state_symbol.casefold() for pool in carbon.pools}
    actual = defaultdict(list)
    rates = []
    for flux in carbon.fluxes:
        parts = [part.strip().casefold() for part in flux.expression.split("*")]
        coefficient = parameters.get(parts[0])
        donor = flux.source
        expected_parts = 1 if donor is None else 2
        if (
            coefficient is None or coefficient.value is None or coefficient.value < 0
            or len(parts) != expected_parts or (donor is not None and parts[1] != stocks[donor])
        ):
            raise EulerInputError("unsupported_rate", f"Unsupported rate for {flux.id}.", flux.evidence)
        flux_unit = f"{stock_unit} {step.unit}-1"
        coefficient_unit = flux_unit if donor is None else f"{step.unit}-1"
        if flux.unit != flux_unit or coefficient.unit != coefficient_unit:
            raise EulerInputError("unit_mismatch", f"Inconsistent units for {flux.id}.", flux.evidence)
        if donor is not None:
            actual[donor].append(("-", flux.id.casefold()))
        if flux.target is not None:
            actual[flux.target].append(("+", flux.id.casefold()))
        evidence = (*flux.evidence, *coefficient.evidence)
        rates.append(Rate(donor, flux.target, coefficient.value, coefficient.symbol, evidence))
    for pool in carbon.pools:
        if sorted(actual[pool.id]) != expected[pool.id]:
            raise EulerInputError("flux_mapping_mismatch", f"Fluxes differ from the update for {pool.id}.", pool.evidence)
    return EulerNetwork(step.value, step.unit, step.symbol, step.evidence, tuple(rates))


def build_euler_matrix(carbon: CarbonIR) -> MatrixBuildResult:
    if carbon.unresolved:
        return MatrixBuildResult(matrix=None, issues=carbon.unresolved)
    try:
        network = read_euler_network(carbon)
        return MatrixBuildResult(matrix=_assemble(carbon, network))
    except EulerInputError as error:
        return MatrixBuildResult(matrix=None, issues=(error.issue,))


def _assemble(carbon: CarbonIR, network: EulerNetwork) -> MatrixSpec:
    order = tuple(pool.id for pool in carbon.pools)
    contributions = defaultdict(list)
    for rate in network.rates:
        if rate.source is not None:
            contributions[rate.source, rate.source].append((-1, rate))
        if rate.target is not None:
            contributions[rate.target, rate.source].append((1, rate))
    provenance = []

    def entry(row: str, column: str | None, evidence: tuple[CodeEvidence, ...]) -> float:
        terms = contributions[row, column]
        expression = " ".join(
            f"{'+' if sign > 0 else '-'} {rate.symbol}" for sign, rate in terms
        ).removeprefix("+ ")
        sources = (*evidence, *network.step_evidence, *(site for _, rate in terms for site in rate.evidence))
        provenance.append(MatrixTermEvidence(
            term="u" if column is None else "B", row_pool=row, column_pool=column,
            expression=f"{network.step_symbol} * ({expression})" if terms else "0",
            evidence=tuple(dict.fromkeys(sources)),
        ))
        value = network.step * sum(sign * rate.coefficient for sign, rate in terms)
        if not isfinite(value):
            raise EulerInputError("nonfinite_coefficient", f"Non-finite coefficient for {row}.", evidence)
        return value

    matrix = tuple(tuple(entry(pool.id, column, pool.evidence) for column in order) for pool in carbon.pools)
    inputs = tuple(entry(pool.id, None, pool.evidence) for pool in carbon.pools)
    return MatrixSpec(
        pool_order=order, B=matrix, u=inputs, dependence="constant",
        time=TimeDomain(form="discrete_increment", unit=network.time_unit, step=network.step),
        provenance=tuple(provenance),
    )
