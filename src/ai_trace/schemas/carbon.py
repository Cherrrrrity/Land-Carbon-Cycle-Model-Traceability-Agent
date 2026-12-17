from typing import Literal

from pydantic import FiniteFloat, model_validator

from .base import Contract, Text
from .code import CodeEvidence, Evidence


class Issue(Contract):
    code: Text
    message: Text
    evidence: tuple[CodeEvidence, ...] = ()


class Pool(Contract):
    id: Text
    name: Text
    unit: Text
    state_symbol: Text
    evidence: Evidence


class Flux(Contract):
    id: Text
    source: Text | None
    target: Text | None
    expression: Text
    unit: Text
    evidence: Evidence

    @model_validator(mode="after")
    def check_endpoints(self) -> "Flux":
        if self.source == self.target:
            raise ValueError("a flux must connect distinct pools or cross the system boundary")
        return self


class Parameter(Contract):
    id: Text
    symbol: Text
    unit: Text
    expression: Text
    value: FiniteFloat | None = None
    evidence: Evidence


class CarbonIR(Contract):
    schema_version: Literal["0.1"] = "0.1"
    pools: tuple[Pool, ...]
    fluxes: tuple[Flux, ...]
    parameters: tuple[Parameter, ...] = ()
    unresolved: tuple[Issue, ...] = ()

    @model_validator(mode="after")
    def check_network(self) -> "CarbonIR":
        if not self.pools and not self.unresolved:
            raise ValueError("provide pools or explain why pool identification is unresolved")
        for entities in (self.pools, self.fluxes, self.parameters):
            if len({entity.id for entity in entities}) != len(entities):
                raise ValueError("pool, flux and parameter IDs must be unique within their type")
        pool_ids = {pool.id for pool in self.pools}
        for flux in self.fluxes:
            for endpoint in (flux.source, flux.target):
                if endpoint is not None and endpoint not in pool_ids:
                    raise ValueError(f"flux {flux.id!r} references unknown pool {endpoint!r}")
        return self
