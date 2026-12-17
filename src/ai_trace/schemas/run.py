from itertools import pairwise
from typing import Annotated, Literal

from pydantic import Field, FiniteFloat, NonNegativeInt, model_validator

from .base import Contract, Text
from .carbon import CarbonIR, Issue
from .code import CodeIR, EquationEvidence
from .matrix import MatrixBuildResult, PoolOrder

CheckStatus = Literal["passed", "failed", "unverified"]
RunMode = Literal["fixture", "model"]


class StockSample(Contract):
    time: FiniteFloat
    stocks: tuple[FiniteFloat, ...]


class ModelSeries(Contract):
    origin: Literal["fixture", "model_output"]
    source: Text
    time_unit: Text
    pool_order: PoolOrder
    stock_units: tuple[Text, ...]
    samples: Annotated[tuple[StockSample, ...], Field(min_length=2)]

    @model_validator(mode="after")
    def check_samples(self) -> "ModelSeries":
        size = len(self.pool_order)
        if len(set(self.pool_order)) != size or len(self.stock_units) != size:
            raise ValueError("provide one stock unit per unique pool")
        if any(len(sample.stocks) != size for sample in self.samples):
            raise ValueError("every stock sample must follow pool_order")
        if any(left.time >= right.time for left, right in pairwise(self.samples)):
            raise ValueError("model sample times must be strictly increasing")
        return self


class PoolResidual(Contract):
    pool_id: Text
    time: FiniteFloat
    unit: Text
    residual: FiniteFloat
    tolerance: Annotated[FiniteFloat, Field(ge=0)]


class ValidationReport(Contract):
    status: CheckStatus
    mode: Literal["fixture", "static", "model_comparison"]
    unit_check: CheckStatus
    balance_residuals: tuple[PoolResidual, ...] = ()
    model_differences: tuple[PoolResidual, ...] = ()
    issues: tuple[Issue, ...] = ()

    @model_validator(mode="after")
    def check_pass(self) -> "ValidationReport":
        if self.status != "passed":
            if not self.issues:
                raise ValueError("provide a diagnostic for failed or unverified validation")
            return self
        if self.mode == "static" or self.unit_check != "passed":
            raise ValueError("passing validation requires a unit check and a model comparison")
        for residuals in (self.balance_residuals, self.model_differences):
            if not residuals or any(abs(item.residual) > item.tolerance for item in residuals):
                raise ValueError("passing validation requires residuals within tolerance")
        return self


class Correction(Contract):
    target: Literal["process", "matrix"]
    issues: Annotated[tuple[Issue, ...], Field(min_length=1)]


class ValidationOutcome(Contract):
    report: ValidationReport
    correction: Correction | None = None

    @model_validator(mode="after")
    def check_correction(self) -> "ValidationOutcome":
        if self.report.status == "passed" and self.correction is not None:
            raise ValueError("a passing result cannot request a correction")
        return self


class AnalysisMetric(Contract):
    name: Text
    value: FiniteFloat
    unit: Text
    pool_id: Text | None = None
    time: FiniteFloat | None = None


class AnalysisResult(Contract):
    status: Literal["simulated", "completed", "ineligible"]
    summary: Text
    metrics: tuple[AnalysisMetric, ...] = ()

    @model_validator(mode="after")
    def check_metrics(self) -> "AnalysisResult":
        if self.status != "completed" and self.metrics:
            raise ValueError("only a completed scientific analysis can report metrics")
        return self


class HumanConfirmation(Contract):
    reviewer: Text
    subject: Text
    decision: Literal["approved", "rejected"]
    note: Text


class SharedState(Contract):
    schema_version: Literal["0.1"] = "0.1"
    task_id: Text
    mode: RunMode
    stage: Literal["ready", "understood", "identified", "built", "validated", "completed", "stopped"] = "ready"
    code_ir: CodeIR
    equations: EquationEvidence | None = None
    carbon_ir: CarbonIR | None = None
    build: MatrixBuildResult | None = None
    model_series: ModelSeries | None = None
    validation: ValidationOutcome | None = None
    validation_history: tuple[ValidationOutcome, ...] = ()
    retry_count: NonNegativeInt = 0
    max_retries: NonNegativeInt = 1
    confirmations: tuple[HumanConfirmation, ...] = ()
    analysis: AnalysisResult | None = None

    @model_validator(mode="after")
    def check_state(self) -> "SharedState":
        expected_artifacts = {
            "ready": 0, "understood": 1, "identified": 2, "built": 3,
            "validated": 4, "completed": 5,
            "stopped": 4 if self.analysis is None else 5,
        }
        artifacts = (self.equations, self.carbon_ir, self.build, self.validation, self.analysis)
        count = expected_artifacts[self.stage]
        if any((artifact is not None) != (index < count) for index, artifact in enumerate(artifacts)):
            raise ValueError("available artifacts must match the workflow stage")
        if self.retry_count != len(self.validation_history) or self.retry_count > self.max_retries:
            raise ValueError("retry_count must match the validation history and stay within budget")
        if (self.stage in ("ready", "understood") and self.retry_count) or any(
            entry.correction is None for entry in self.validation_history
        ):
            raise ValueError("retry history must record validation outcomes that requested corrections")
        if self.model_series and (self.mode == "fixture") != (self.model_series.origin == "fixture"):
            raise ValueError("model series origin must match the workflow mode")
        if self.build and self.build.matrix:
            matrix_pools = set(self.build.matrix.pool_order)
            if self.carbon_ir is None or matrix_pools != {pool.id for pool in self.carbon_ir.pools}:
                raise ValueError("matrix pools must match the Carbon IR")
        if self.validation:
            self.check_report(self.validation.report)
        if self.analysis:
            if self.validation is None or self.validation.report.status != "passed":
                raise ValueError("analysis requires a passing validation")
            if self.analysis.status == "simulated" and self.mode != "fixture":
                raise ValueError("simulated analysis requires fixture mode")
            if (self.stage == "stopped") != (self.analysis.status == "ineligible"):
                raise ValueError("analysis eligibility must match the final stage")
        elif self.stage == "stopped" and self.validation and self.validation.report.status == "passed":
            raise ValueError("a passing report requires an analysis result before stopping")
        return self

    def check_report(self, report: ValidationReport) -> None:
        if (self.mode == "fixture") != (report.mode == "fixture"):
            raise ValueError("validation mode must match the workflow mode")
        if report.status != "passed":
            return
        if self.build is None or self.build.matrix is None or self.carbon_ir is None:
            raise ValueError("passing validation requires a matrix and Carbon IR")
        if self.carbon_ir.unresolved or self.build.issues or self.model_series is None:
            raise ValueError("passing validation requires resolved processes and comparison data")
        pool_ids = set(self.build.matrix.pool_order)
        if pool_ids != set(self.model_series.pool_order):
            raise ValueError("comparison data must cover every matrix pool")
        for residuals in (report.balance_residuals, report.model_differences):
            if {item.pool_id for item in residuals} != pool_ids:
                raise ValueError("passing residuals must cover every matrix pool")
