from pathlib import PurePosixPath, PureWindowsPath
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, PositiveInt, model_validator

from .base import Contract, Text

StatementKind = Literal["assignment", "call", "procedure", "declaration"]


def relative_file(value: str) -> str:
    path = PurePosixPath(value)
    if path.is_absolute() or PureWindowsPath(value).drive or "\\" in value:
        raise ValueError("use a POSIX path relative to the model source root")
    if ".." in path.parts or not path.name or "\x00" in value:
        raise ValueError("file must identify a source file inside the model source root")
    return value


RelativeFile = Annotated[Text, AfterValidator(relative_file)]


class ModelSource(Contract):
    model_id: Text
    revision: Text
    language: Text


class SourceFragment(Contract):
    file: RelativeFile
    line_start: PositiveInt
    line_end: PositiveInt
    expression: Text

    @model_validator(mode="after")
    def check_line_range(self) -> "SourceFragment":
        if self.line_end < self.line_start:
            raise ValueError("line_end must be greater than or equal to line_start")
        return self


class CodeEvidence(SourceFragment):
    symbol: Text
    kind: StatementKind | None = None
    scope: Text | None = None
    statement: Text | None = None
    controls: tuple[SourceFragment, ...] = ()


Evidence = Annotated[tuple[CodeEvidence, ...], Field(min_length=1)]


class CodeDependency(Contract):
    source_symbol: Text
    target_symbol: Text
    kind: Text
    evidence: Evidence


class SourceDigest(Contract):
    file: RelativeFile
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class CodeIR(Contract):
    source: ModelSource
    files: Annotated[tuple[RelativeFile, ...], Field(min_length=1)]
    statements: tuple[CodeEvidence, ...] = ()
    dependencies: tuple[CodeDependency, ...] = ()
    digests: tuple[SourceDigest, ...] = ()

    @model_validator(mode="after")
    def check_manifest(self) -> "CodeIR":
        files = set(self.files)
        if len(files) != len(self.files):
            raise ValueError("source manifest paths must be unique")
        references = (*self.statements, *(site for dep in self.dependencies for site in dep.evidence))
        fragments = (*references, *(control for site in references for control in site.controls))
        if any(site.file not in files for site in fragments):
            raise ValueError("Code IR evidence must refer to files in the source manifest")
        if self.digests and ({digest.file for digest in self.digests} != files or len(self.digests) != len(files)):
            raise ValueError("provide exactly one digest per source file when digests are available")
        return self


class EquationEvidence(Contract):
    equations: Evidence
    context: tuple[CodeEvidence, ...] = ()
    unresolved_symbols: tuple[Text, ...] = ()
