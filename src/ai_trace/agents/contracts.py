from dataclasses import dataclass
from typing import Protocol, TypeVar

from ai_trace.schemas.base import Contract
from ai_trace.schemas.carbon import CarbonIR
from ai_trace.schemas.code import CodeIR, EquationEvidence
from ai_trace.schemas.matrix import MatrixBuildResult, MatrixSpec
from ai_trace.schemas.run import (
    AnalysisResult,
    Correction,
    ModelSeries,
    ValidationOutcome,
    ValidationReport,
)

OutputT = TypeVar("OutputT", bound=Contract)


class LLMClient(Protocol):
    def generate(self, task: str, payload: Contract, output_type: type[OutputT]) -> OutputT: ...


class CodeUnderstandingAgent(Protocol):
    def __call__(self, code: CodeIR) -> EquationEvidence: ...


class ProcessIdentificationAgent(Protocol):
    def __call__(self, equations: EquationEvidence, correction: Correction | None) -> CarbonIR: ...


class MatrixConstructionAgent(Protocol):
    def __call__(self, carbon: CarbonIR, correction: Correction | None) -> MatrixBuildResult: ...


class ValidationAgent(Protocol):
    def __call__(
        self, carbon: CarbonIR, build: MatrixBuildResult, series: ModelSeries | None
    ) -> ValidationOutcome: ...


class AnalysisAgent(Protocol):
    def __call__(
        self, matrix: MatrixSpec, validation: ValidationReport, series: ModelSeries
    ) -> AnalysisResult: ...


@dataclass(frozen=True)
class WorkflowAgents:
    understand: CodeUnderstandingAgent
    identify: ProcessIdentificationAgent
    construct: MatrixConstructionAgent
    validate: ValidationAgent
    analyze: AnalysisAgent
