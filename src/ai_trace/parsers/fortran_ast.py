"""Convert fparser2 nodes to language-neutral evidence and syntactic edges."""

from collections.abc import Iterator

from fparser.two import Fortran2003 as f
from fparser.two.utils import Base, walk

from ai_trace.schemas.code import CodeDependency, CodeEvidence, SourceFragment, StatementKind

from .fortran import FortranParseError

_PROCEDURES = (f.Subroutine_Stmt, f.Function_Stmt, f.Program_Stmt)
_SCOPE_HEADERS = (f.Module_Stmt, *_PROCEDURES)
_BLOCKS = (f.If_Construct, f.Block_Nonlabel_Do_Construct, f.Block_Label_Do_Construct, f.Where_Construct)
_BRANCH_HEADERS = (f.Else_If_Stmt, f.Else_Stmt, f.Masked_Elsewhere_Stmt, f.Elsewhere_Stmt)


def _symbol(node: Base) -> str:
    if isinstance(node, f.Part_Ref):
        return _symbol(node.items[0])
    if isinstance(node, f.Data_Ref):
        return "%".join(_symbol(part) for part in node.items)
    return str(node).casefold().replace(" ", "")


def _reads(node: object) -> Iterator[str]:
    if isinstance(node, f.Data_Ref):
        yield _symbol(node)
        for part in node.items:
            if isinstance(part, f.Part_Ref):
                yield from _reads(part.items[1])
    elif isinstance(node, f.Part_Ref):
        yield _symbol(node)
        yield from _reads(node.items[1])
    elif isinstance(node, f.Name):
        yield _symbol(node)
    elif isinstance(node, Base):
        for child in node.children:
            yield from _reads(child)


def _fragment(file: str, lines: list[str], node: Base) -> SourceFragment:
    site = node
    while site and getattr(site, "item", None) is None:
        site = site.parent
    if site is None:
        raise FortranParseError(f"{file}: fparser did not report a source span for {type(node).__name__}")
    start, end = site.item.span
    return SourceFragment(file=file, line_start=start, line_end=end, expression="\n".join(lines[start - 1:end]))


def _context(node: Base) -> tuple[str | None, tuple[Base, ...]]:
    scopes = []
    controls = []
    child = node
    parent = child.parent
    while parent is not None:
        first = parent.children[0]
        if isinstance(first, _SCOPE_HEADERS):
            scopes.append(_symbol(first.items[1]))
        if isinstance(parent, _BLOCKS):
            headers = [first]
            for member in parent.children[1:]:
                if member is child:
                    break
                if isinstance(member, _BRANCH_HEADERS):
                    headers.append(member)
            controls[:0] = headers
        elif isinstance(parent, (f.If_Stmt, f.Where_Stmt, f.Forall_Stmt)):
            controls.insert(0, parent)
        child, parent = parent, parent.parent
    return "::".join(reversed(scopes)) or None, tuple(controls)


def _entries(node: Base) -> Iterator[tuple[StatementKind, str, str, Base | None]]:
    if isinstance(node, f.Type_Declaration_Stmt):
        for entity in node.items[2].items:
            name, _, _, initializer = entity.items
            if initializer is not None:
                yield "declaration", _symbol(name), str(entity), initializer
    elif isinstance(node, f.Assignment_Stmt):
        yield "assignment", _symbol(node.items[0]), str(node), node.items[2]
    elif isinstance(node, f.Call_Stmt):
        yield "call", _symbol(node.items[0]), str(node), None
    else:
        yield "procedure", _symbol(node.items[1]), str(node), None


def extract_evidence(
    file: str, lines: list[str], tree: Base
) -> tuple[list[CodeEvidence], list[CodeDependency]]:
    statements = []
    dependencies = []
    for node in walk(tree, (f.Assignment_Stmt, f.Call_Stmt, f.Type_Declaration_Stmt, *_PROCEDURES)):
        scope, controls = _context(node)
        for kind, symbol, statement, rhs in _entries(node):
            site = CodeEvidence(
                **dict(_fragment(file, lines, node)),
                kind=kind,
                symbol=symbol,
                scope=scope,
                statement=statement,
                controls=tuple(_fragment(file, lines, control) for control in controls),
            )
            statements.append(site)
            dependencies.extend(
                CodeDependency(source_symbol=name, target_symbol=symbol, kind="reads", evidence=(site,))
                for name in dict.fromkeys(_reads(rhs))
            )
            if kind == "call":
                dependencies.append(CodeDependency(
                    source_symbol=scope or file, target_symbol=symbol, kind="calls", evidence=(site,)
                ))
    return statements, dependencies
