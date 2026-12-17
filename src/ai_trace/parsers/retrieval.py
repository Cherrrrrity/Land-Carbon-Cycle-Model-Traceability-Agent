"""Local retrieval over source keywords, scoped symbols and syntactic edges."""

import re
from collections import defaultdict

from ai_trace.schemas.code import CodeEvidence, CodeIR

_WORD = re.compile(r"[a-z][a-z0-9_]*")


def words(value: str) -> set[str]:
    return set(_WORD.findall(value.casefold()))


def symbol_key(value: str) -> str:
    return re.sub(r"\s*%\s*|\s*::\s*", lambda match: match[0].strip(), value.strip()).casefold()


class KeywordEvidenceRetriever:
    def search(self, code: CodeIR, query: str, *, limit: int) -> tuple[CodeEvidence, ...]:
        if limit < 1:
            raise ValueError("retrieval limit must be positive")
        query_terms = words(query)
        if not query_terms:
            return ()
        key = symbol_key(query)

        edge_terms: dict[CodeEvidence, set[str]] = defaultdict(set)
        for edge in code.dependencies:
            terms = words(edge.source_symbol) | words(edge.target_symbol)
            for site in edge.evidence:
                edge_terms[site].update(terms)

        ranked = []
        for index, site in enumerate(code.statements):
            symbol = symbol_key(site.symbol)
            exact = key == symbol or (site.scope is not None and key == symbol_key(site.scope))
            symbol_matches = len(query_terms & words(site.symbol))
            graph_matches = len(query_terms & edge_terms.get(site, set()))
            keyword_matches = len(query_terms & words(site.expression))
            if exact or symbol_matches or graph_matches or keyword_matches:
                ranked.append(
                    (not exact, exact and site.kind == "call", -symbol_matches, -graph_matches, -keyword_matches, index)
                )
        ranked.sort()
        return tuple(code.statements[index] for *_, index in ranked[:limit])
