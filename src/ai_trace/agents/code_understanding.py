"""Locate source writes for user-supplied state symbols."""

from ai_trace.parsers.contracts import EvidenceRetriever
from ai_trace.parsers.retrieval import KeywordEvidenceRetriever, symbol_key
from ai_trace.schemas.code import CodeEvidence, CodeIR, EquationEvidence

from .contracts import CodeUnderstandingAgent


class EvidenceCodeUnderstandingAgent(CodeUnderstandingAgent):
    def __init__(
        self,
        state_symbols: tuple[str, ...],
        *,
        scope: str | None = None,
        query: str | None = None,
        retriever: EvidenceRetriever | None = None,
    ) -> None:
        self.state_symbols = tuple(dict.fromkeys(map(symbol_key, state_symbols)))
        if not self.state_symbols or any(not symbol for symbol in self.state_symbols):
            raise ValueError("supply one or more non-empty state symbols")
        self.scope = symbol_key(scope) if scope is not None else None
        self.query = query
        self.retriever = retriever if retriever is not None else KeywordEvidenceRetriever()

    def __call__(self, code: CodeIR) -> EquationEvidence:
        expected = set(self.state_symbols)
        definitions = tuple(
            site for site in code.statements
            if site.kind in ("assignment", "declaration") and (self.scope is None or site.scope == self.scope)
        )
        equations = tuple(site for site in definitions if site.kind == "assignment" and site.symbol in expected)
        if not equations:
            scope = f" in {self.scope}" if self.scope is not None else ""
            raise ValueError(f"no assignments found for {', '.join(self.state_symbols)}{scope}")

        found = {site.symbol for site in equations}
        context = list(_local_dependencies(code, definitions, equations))
        if self.query:
            context.extend(
                site for site in self.retriever.search(code, self.query, limit=10) if site not in equations
            )
        return EquationEvidence(
            equations=equations,
            context=tuple(dict.fromkeys(context)),
            unresolved_symbols=tuple(symbol for symbol in self.state_symbols if symbol not in found),
        )


def _local_dependencies(
    code: CodeIR, definitions: tuple[CodeEvidence, ...], equations: tuple[CodeEvidence, ...]
) -> tuple[CodeEvidence, ...]:
    selected = set(equations)
    positions = {site: index for index, site in enumerate(definitions)}
    needed: dict[tuple[str, str | None, str], int] = {}
    for edge in code.dependencies:
        site = edge.evidence[0]
        if edge.kind == "reads" and site in selected:
            key = (site.file, site.scope, edge.source_symbol)
            needed[key] = max(needed.get(key, -1), positions[site])
    return tuple(
        site for index, site in enumerate(definitions)
        if site not in selected and index < needed.get((site.file, site.scope, site.symbol), -1)
    )
