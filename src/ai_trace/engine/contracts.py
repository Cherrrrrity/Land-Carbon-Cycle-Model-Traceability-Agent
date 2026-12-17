from typing import Protocol

from ai_trace.schemas.carbon import CarbonIR
from ai_trace.schemas.matrix import MatrixBuildResult, MatrixSpec
from ai_trace.schemas.run import AnalysisResult, ModelSeries, ValidationReport


class MatrixBuilder(Protocol):
    def build(self, carbon: CarbonIR) -> MatrixBuildResult: ...


class ScientificValidator(Protocol):
    def validate(
        self, carbon: CarbonIR, build: MatrixBuildResult, series: ModelSeries | None
    ) -> ValidationReport: ...


class TraceabilityAnalyzer(Protocol):
    def analyze(
        self, matrix: MatrixSpec, validation: ValidationReport, series: ModelSeries
    ) -> AnalysisResult:
        """Check method eligibility and compute traceability metrics for a verified matrix."""
        ...
