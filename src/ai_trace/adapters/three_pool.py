"""Hand-annotated fixtures for the P0 workflow and its independent benchmark."""

from ai_trace.agents.contracts import WorkflowAgents
from ai_trace.schemas.carbon import CarbonIR, Flux, Issue, Parameter, Pool
from ai_trace.schemas.code import CodeEvidence, CodeIR, EquationEvidence, ModelSource
from ai_trace.schemas.matrix import MatrixBuildResult, MatrixSpec, MatrixTermEvidence, TimeDomain
from ai_trace.schemas.run import (
    AnalysisResult,
    Correction,
    ModelSeries,
    PoolResidual,
    SharedState,
    StockSample,
    ValidationOutcome,
    ValidationReport,
)

SOURCE_FILE = "three_pool_model.py"
POOL_ORDER = ("veg", "litter", "soil")
STOCK_UNIT = "kg C m-2"
FLUX_UNIT = "kg C m-2 day-1"


def evidence(line: int, symbol: str, expression: str) -> CodeEvidence:
    return CodeEvidence(
        file=SOURCE_FILE, line_start=line, line_end=line, symbol=symbol, expression=expression
    )


STEP = evidence(3, "DT", "DT = 1.0")
PARAMETERS = (
    evidence(4, "C_INPUT", "C_INPUT = 2.0"),
    evidence(5, "K_VEG", "K_VEG = 0.10"),
    evidence(6, "K_LITTER_TO_SOIL", "K_LITTER_TO_SOIL = 0.20"),
    evidence(7, "K_LITTER_RESP", "K_LITTER_RESP = 0.10"),
    evidence(8, "K_SOIL_RESP", "K_SOIL_RESP = 0.05"),
)
FLOW_EVIDENCE = (
    evidence(12, "incoming", "incoming = C_INPUT"),
    evidence(13, "veg_to_litter", "veg_to_litter = K_VEG * veg"),
    evidence(14, "litter_to_soil", "litter_to_soil = K_LITTER_TO_SOIL * litter"),
    evidence(15, "litter_respiration", "litter_respiration = K_LITTER_RESP * litter"),
    evidence(16, "soil_respiration", "soil_respiration = K_SOIL_RESP * soil"),
)
EQUATIONS = (
    evidence(18, "veg_next", "veg_next = veg + DT * (incoming - veg_to_litter)"),
    evidence(
        19, "litter_next",
        "litter_next = litter + DT * (veg_to_litter - litter_to_soil - litter_respiration)",
    ),
    evidence(20, "soil_next", "soil_next = soil + DT * (litter_to_soil - soil_respiration)"),
)
CODE = CodeIR(
    source=ModelSource(model_id="three_pool", revision="p0-fixture-v1", language="python"),
    files=(SOURCE_FILE,),
    statements=(STEP, *PARAMETERS, *FLOW_EVIDENCE, *EQUATIONS),
)
CARBON = CarbonIR(
    pools=tuple(
        Pool(id=pool_id, name=name, unit=STOCK_UNIT, state_symbol=pool_id, evidence=(update,))
        for pool_id, name, update in zip(POOL_ORDER, ("Vegetation", "Litter", "Soil"), EQUATIONS)
    ),
    fluxes=tuple(
        Flux(
            id=site.symbol, source=donor, target=receiver, expression=site.expression.split(" = ")[1],
            unit=FLUX_UNIT, evidence=(site, parameter),
        )
        for (donor, receiver), site, parameter in zip(
            ((None, "veg"), ("veg", "litter"), ("litter", "soil"), ("litter", None), ("soil", None)),
            FLOW_EVIDENCE,
            PARAMETERS,
        )
    ),
    parameters=tuple(
        Parameter(
            id=site.symbol, symbol=site.symbol, unit=unit, expression=site.expression.split(" = ")[1],
            value=value, evidence=(site,),
        )
        for site, unit, value in zip(
            (STEP, *PARAMETERS), ("day", FLUX_UNIT, *("day-1",) * 4), (1.0, 2.0, 0.1, 0.2, 0.1, 0.05)
        )
    ),
)

# Coefficients and their flux dependencies in row-major order. A zero is supported
# by the complete row update equation, in which the donor contributes no term.
B_TERMS = (
    ("-DT * K_VEG", (1,)),
    ("0", ()),
    ("0", ()),
    ("DT * K_VEG", (1,)),
    ("-DT * (K_LITTER_TO_SOIL + K_LITTER_RESP)", (2, 3)),
    ("0", ()),
    ("0", ()),
    ("DT * K_LITTER_TO_SOIL", (2,)),
    ("-DT * K_SOIL_RESP", (4,)),
)


def matrix_provenance() -> tuple[MatrixTermEvidence, ...]:
    entries = []
    for index, (expression, flows) in enumerate(B_TERMS):
        row, column = divmod(index, len(POOL_ORDER))
        entries.append(
            MatrixTermEvidence(
                term="B", row_pool=POOL_ORDER[row], column_pool=POOL_ORDER[column],
                expression=expression,
                evidence=(EQUATIONS[row], STEP, *(item for flow in flows for item in CARBON.fluxes[flow].evidence)),
            )
        )
    for row, pool in enumerate(POOL_ORDER):
        incoming = row == 0
        sources = (STEP, *CARBON.fluxes[0].evidence) if incoming else ()
        entries.append(
            MatrixTermEvidence(
                term="u", row_pool=pool, expression="DT * C_INPUT" if incoming else "0",
                evidence=(EQUATIONS[row], *sources),
            )
        )
    return tuple(entries)


MATRIX = MatrixSpec(
    pool_order=POOL_ORDER,
    B=((-0.10, 0.0, 0.0), (0.10, -0.30, 0.0), (0.0, 0.20, -0.05)),
    u=(2.0, 0.0, 0.0),
    time=TimeDomain(form="discrete_increment", unit="day", step=1, start=0, end=1),
    dependence="constant",
    provenance=matrix_provenance(),
)
SERIES = ModelSeries(
    origin="fixture",
    source="hand-calculated three-pool benchmark",
    time_unit="day",
    pool_order=POOL_ORDER,
    stock_units=(STOCK_UNIT,) * 3,
    samples=(StockSample(time=0, stocks=(10, 5, 20)), StockSample(time=1, stocks=(11, 4.5, 20))),
)


def understand(code: CodeIR) -> EquationEvidence:
    if code != CODE:
        raise ValueError("the fixture adapter accepts only the annotated synthetic model")
    return EquationEvidence(equations=EQUATIONS)


def identify(equations: EquationEvidence, correction: Correction | None) -> CarbonIR:
    if equations.equations != EQUATIONS:
        return CarbonIR(pools=(), fluxes=(), unresolved=(Issue(
            code="unknown_equations", message="Equations differ from the annotated fixture."
        ),))
    return CARBON


def construct(carbon: CarbonIR, correction: Correction | None) -> MatrixBuildResult:
    if carbon != CARBON:
        return MatrixBuildResult(matrix=None, issues=(Issue(
            code="unknown_carbon_ir", message="The fixture matrix applies only to the annotated Carbon IR."
        ),))
    return MatrixBuildResult(matrix=MATRIX)


def validate(
    carbon: CarbonIR, build: MatrixBuildResult, series: ModelSeries | None
) -> ValidationOutcome:
    if carbon != CARBON or build.matrix != MATRIX or build.issues or series != SERIES:
        return ValidationOutcome(report=ValidationReport(
            status="unverified", mode="fixture", unit_check="unverified",
            issues=(Issue(code="fixture_mismatch", message="Inputs differ from the annotated fixture."),),
        ))
    expected_residuals = tuple(
        PoolResidual(pool_id=pool, time=1, unit=STOCK_UNIT, residual=0, tolerance=1e-12)
        for pool in POOL_ORDER
    )
    return ValidationOutcome(report=ValidationReport(
        status="passed", mode="fixture", unit_check="passed",
        balance_residuals=expected_residuals, model_differences=expected_residuals,
    ))


def analyze(matrix: MatrixSpec, report: ValidationReport, series: ModelSeries) -> AnalysisResult:
    return AnalysisResult(status="simulated", summary="Synthetic fixture reached the analysis stage.")


AGENTS = WorkflowAgents(
    understand=understand, identify=identify, construct=construct, validate=validate, analyze=analyze
)


def initial_state() -> SharedState:
    return SharedState(task_id="three-pool-p0", mode="fixture", code_ir=CODE, model_series=SERIES)
