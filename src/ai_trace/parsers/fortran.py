"""Static evidence for an explicitly selected set of free-form Fortran files."""

import re
from hashlib import sha256
from pathlib import Path, PurePosixPath
from threading import Lock

from pydantic import TypeAdapter

from ai_trace.schemas.code import (
    CodeDependency,
    CodeEvidence,
    CodeIR,
    ModelSource,
    RelativeFile,
    SourceDigest,
    SourceFragment,
)

_SOURCE_PATH = TypeAdapter(RelativeFile)
_UNEXPANDED = re.compile(r"^[ \t]*(?:#|include[ \t]*['\"])", re.IGNORECASE)
_PARSE_LOCK = Lock()


class FortranParseError(ValueError):
    """The requested source could not produce a line-preserving Code IR."""


class FortranSourceParser:
    def __init__(self, files: tuple[str, ...]) -> None:
        self.files = tuple(PurePosixPath(_SOURCE_PATH.validate_python(file)).as_posix() for file in files)
        if not self.files or len(set(self.files)) != len(self.files):
            raise ValueError("select one or more distinct Fortran source files")
        if any(Path(file).suffix.lower() not in {".f90", ".f95", ".f03", ".f08"} for file in self.files):
            raise ValueError("select a free-form Fortran file (.f90, .f95, .f03, .f08)")

    def parse(self, root: Path, source: ModelSource) -> CodeIR:
        if source.language.casefold() != "fortran":
            raise ValueError("the Fortran source parser requires language=fortran")
        root = root.resolve(strict=True)
        statements = []
        dependencies = []
        digests = []
        seen_paths: set[Path] = set()
        for file in self.files:
            path = (root / file).resolve(strict=True)
            if not path.is_relative_to(root) or not path.is_file():
                raise FortranParseError(f"{file}: source must be a file inside the model root")
            if path in seen_paths:
                raise FortranParseError(f"{file}: source file already selected through another path")
            seen_paths.add(path)
            data = path.read_bytes()
            try:
                text = data.decode("utf-8-sig")
            except UnicodeDecodeError as error:
                raise FortranParseError(f"{file}: expected UTF-8 source") from error
            evidence, edges = _parse_file(file, text)
            statements.extend(evidence)
            dependencies.extend(edges)
            digests.append(SourceDigest(file=file, sha256=sha256(data).hexdigest()))
        return CodeIR(
            source=source,
            files=self.files,
            statements=tuple(statements),
            dependencies=tuple(dependencies),
            digests=tuple(digests),
        )


def _parse_file(file: str, text: str) -> tuple[list[CodeEvidence], list[CodeDependency]]:
    try:
        from fparser.common.readfortran import FortranStringReader
        from fparser.common.sourceinfo import FortranFormat
        from fparser.two.parser import ParserFactory
        from fparser.two.utils import FortranSyntaxError
    except ModuleNotFoundError as error:
        if error.name != "fparser":
            raise
        raise FortranParseError("Fortran support requires python -m pip install '.[fortran]'") from error

    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    for number, line in enumerate(lines, 1):
        if _UNEXPANDED.match(line):
            raise FortranParseError(f"{file}:{number}: preprocess directives and INCLUDE are outside P1 scope")

    reader = FortranStringReader(text, include_dirs=[])
    reader.set_format(FortranFormat(is_free=True, is_strict=False))
    try:
        # fparser2 uses a process-wide symbol table while constructing the AST.
        with _PARSE_LOCK:
            tree = ParserFactory().create(std="f2008")(reader)
    except FortranSyntaxError as error:
        raise FortranParseError(f"{file}: {error}") from error

    from .fortran_ast import extract_evidence

    return extract_evidence(file, lines, tree)
