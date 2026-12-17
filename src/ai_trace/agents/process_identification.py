"""Extract a carbon network from simple explicit Fortran stock updates."""

import re
from collections import defaultdict
from dataclasses import dataclass
from math import isfinite

from ai_trace.schemas.carbon import CarbonIR, Flux, Issue, Parameter, Pool
from ai_trace.schemas.code import CodeEvidence, CodeIR, EquationEvidence
from ai_trace.schemas.run import Correction

_NAME = r"[a-z][a-z0-9_]*"
_NUMBER = r"[+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[ed][+-]?[0-9]+)?"


class UnsupportedProcess(ValueError):
    def __init__(self, message: str, *evidence: CodeEvidence) -> None:
        super().__init__(message)
        self.evidence = evidence


def _statement(site: CodeEvidence) -> str:
    return "".join((site.statement or "").casefold().split())


def scalar_euler_update(site: CodeEvidence) -> re.Match[str] | None:
    pattern = rf"({_NAME})=\1\+({_NAME})\*\(([-+]?{_NAME}(?:[-+]{_NAME})*)\)"
    return re.fullmatch(pattern, _statement(site))


@dataclass(frozen=True)
class FortranProcessIdentificationAgent:
    code: CodeIR
    stock_unit: str
    time_unit: str

    def __call__(self, equations: EquationEvidence, correction: Correction | None = None) -> CarbonIR:
        try:
            return self._extract(equations)
        except UnsupportedProcess as error:
            return CarbonIR(pools=(), fluxes=(), unresolved=(Issue(
                code="unsupported_process", message=str(error), evidence=error.evidence,
            ),))

    def _extract(self, equations: EquationEvidence) -> CarbonIR:
        updates = equations.equations
        first = min(updates, key=lambda site: site.line_start)
        if equations.unresolved_symbols:
            raise UnsupportedProcess(
                f"Missing stock writes for {', '.join(equations.unresolved_symbols)}.", *updates
            )
        if self.code.source.language.casefold() != "fortran" or first.scope is None:
            raise UnsupportedProcess("Expected a scoped Fortran procedure.", first)
        local = tuple(
            site for site in self.code.statements
            if (site.file, site.scope) == (first.file, first.scope)
        )
        definitions: dict[str, list[CodeEvidence]] = defaultdict(list)
        for site in local:
            if site.kind == "call" or site.controls:
                raise UnsupportedProcess("Calls and controlled statements require further evidence.", site)
            if site.kind in ("assignment", "declaration"):
                definitions[site.symbol].append(site)

        uses: dict[str, list[tuple[str, CodeEvidence]]] = defaultdict(list)
        steps = set()
        pools = []
        for site in updates:
            stock = site.symbol
            match = scalar_euler_update(site)
            if (
                site.kind != "assignment" or definitions.get(stock) != [site]
                or match is None or match[1] != stock or site.controls
            ):
                raise UnsupportedProcess("Expected one unconditional Euler update per scalar stock.", site)
            steps.add(match[2])
            for sign, flux in re.findall(rf"([-+]?)({_NAME})", match[3]):
                uses[flux].append((sign, site))
            pools.append(Pool(
                id=stock, name=stock, unit=self.stock_unit, state_symbol=stock, evidence=(site,),
            ))

        if len(steps) != 1:
            raise UnsupportedProcess("Stock updates must share the same time step.", *updates)
        time_step = steps.pop()
        parameters: dict[str, Parameter] = {}

        def parameter(symbol: str, unit: str, reference: CodeEvidence) -> Parameter:
            candidates = definitions.get(symbol, [])
            if len(candidates) == 1:
                site = candidates[0]
                literal = re.fullmatch(rf"{symbol}=({_NUMBER})", _statement(site))
                if (
                    site.kind == "declaration" and re.search(r"\bparameter\b", site.expression, re.I)
                    and literal and site.line_end < first.line_start
                ):
                    value = float(literal[1].replace("d", "e"))
                    existing = parameters.get(symbol)
                    if isfinite(value) and (existing is None or existing.unit == unit):
                        result = Parameter(
                            id=symbol, symbol=symbol, unit=unit, expression=literal[1],
                            value=value, evidence=(site,),
                        )
                        parameters[symbol] = result
                        return result
            raise UnsupportedProcess(f"Expected an unambiguous numeric PARAMETER for {symbol}.", reference, *candidates)

        if parameter(time_step, self.time_unit, first).value == 0:
            raise UnsupportedProcess("The time step must be positive.", first)

        flux_unit = f"{self.stock_unit} {self.time_unit}-1"
        update_sites = set(updates)
        local_sites = set(local)
        for edge in self.code.dependencies:
            if edge.kind == "reads" and edge.source_symbol in uses:
                for site in edge.evidence:
                    if site in local_sites and site not in update_sites:
                        raise UnsupportedProcess(
                            f"{edge.source_symbol} is also read outside the selected stock updates.", site
                        )
        fluxes = []
        for symbol, terms in uses.items():
            donors = [site.symbol for sign, site in terms if sign == "-"]
            receivers = [site.symbol for sign, site in terms if sign != "-"]
            candidates = definitions.get(symbol, [])
            if len(donors) > 1 or len(receivers) > 1 or (donors and donors == receivers):
                raise UnsupportedProcess(f"Ambiguous endpoints for {symbol}.", *(site for _, site in terms))
            if len(candidates) != 1:
                raise UnsupportedProcess(f"Expected one definition of {symbol}.", *(site for _, site in terms))
            site = candidates[0]
            match = re.fullmatch(rf"{symbol}=({_NAME})(?:\*({_NAME}))?", _statement(site))
            if site.kind != "assignment" or site.line_end >= first.line_start or match is None or not site.statement:
                raise UnsupportedProcess(f"Unsupported rate expression for {symbol}.", site)
            if donors:
                if match[2] != donors[0]:
                    raise UnsupportedProcess(f"Expected {symbol} to be proportional to its donor stock.", site)
                coefficient_unit = f"{self.time_unit}-1"
            else:
                if match[2] is not None:
                    raise UnsupportedProcess(f"Expected {symbol} to be a constant external input.", site)
                coefficient_unit = flux_unit
            coefficient = parameter(match[1], coefficient_unit, site)
            fluxes.append(Flux(
                id=symbol, source=next(iter(donors), None), target=next(iter(receivers), None),
                expression=site.statement.split("=", 1)[1].strip(),
                unit=flux_unit, evidence=(site, *coefficient.evidence, *(update for _, update in terms)),
            ))

        return CarbonIR(pools=tuple(pools), fluxes=tuple(fluxes), parameters=tuple(parameters.values()))
