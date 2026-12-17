from typing import Annotated, Literal

from pydantic import Field, FiniteFloat, model_validator

from .base import Contract, Text
from .carbon import Issue
from .code import Evidence

Coefficient = FiniteFloat | Text
Matrix = tuple[tuple[Coefficient, ...], ...]
PoolOrder = Annotated[tuple[Text, ...], Field(min_length=1)]


class TimeDomain(Contract):
    form: Literal["continuous", "discrete_increment"]
    unit: Text
    step: Annotated[FiniteFloat, Field(gt=0)] | None = None
    start: FiniteFloat | None = None
    end: FiniteFloat | None = None

    @model_validator(mode="after")
    def check_time_domain(self) -> "TimeDomain":
        if (self.form == "discrete_increment") != (self.step is not None):
            raise ValueError("provide a positive step size for a discrete increment only")
        if self.start is not None and self.end is not None and self.end < self.start:
            raise ValueError("time domain end must be greater than or equal to start")
        return self


class MatrixTermEvidence(Contract):
    term: Literal["B", "u", "A", "K", "xi"]
    row_pool: Text
    column_pool: Text | None = None
    expression: Text
    evidence: Evidence


class MatrixSpec(Contract):
    pool_order: PoolOrder
    B: Matrix
    u: tuple[Coefficient, ...]
    A: Matrix | None = None
    K: Matrix | None = None
    xi: Matrix | None = None
    time: TimeDomain
    dependence: Literal["constant", "time_dependent", "state_dependent"]
    sign_convention: Literal["rows_receivers_columns_donors_signed_diagonal"] = (
        "rows_receivers_columns_donors_signed_diagonal"
    )
    provenance: tuple[MatrixTermEvidence, ...]

    @model_validator(mode="after")
    def check_shapes_and_provenance(self) -> "MatrixSpec":
        pools = self.pool_order
        size = len(pools)
        if len(set(pools)) != size or len(self.u) != size:
            raise ValueError("pool_order must be unique and match the length of u")
        factors = (self.A, self.K, self.xi)
        if any(factor is None for factor in factors) and any(factor is not None for factor in factors):
            raise ValueError("provide A, K and xi together for a supported decomposition")
        expected = {("u", pool, None) for pool in pools}
        for name, matrix in (("B", self.B), ("A", self.A), ("K", self.K), ("xi", self.xi)):
            if matrix is None:
                continue
            if len(matrix) != size or any(len(row) != size for row in matrix):
                raise ValueError(f"{name} must have shape {size} x {size}")
            expected.update((name, row, column) for row in pools for column in pools)
        supplied = {(entry.term, entry.row_pool, entry.column_pool) for entry in self.provenance}
        if len(supplied) != len(self.provenance) or supplied != expected:
            raise ValueError("provide exactly one provenance record per matrix/vector entry")
        return self


class MatrixBuildResult(Contract):
    matrix: MatrixSpec | None
    issues: tuple[Issue, ...] = ()

    @model_validator(mode="after")
    def check_missing_matrix(self) -> "MatrixBuildResult":
        if self.matrix is None and not self.issues:
            raise ValueError("explain why a matrix could not be built")
        return self
