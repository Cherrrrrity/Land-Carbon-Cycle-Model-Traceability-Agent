from pathlib import Path
from typing import Protocol

from ai_trace.schemas.code import CodeEvidence, CodeIR, ModelSource


class SourceParser(Protocol):
    def parse(self, root: Path, source: ModelSource) -> CodeIR: ...


class EvidenceRetriever(Protocol):
    def search(self, code: CodeIR, query: str, *, limit: int) -> tuple[CodeEvidence, ...]: ...
