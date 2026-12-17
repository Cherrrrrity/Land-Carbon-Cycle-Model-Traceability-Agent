from ai_trace.agents.contracts import CodeUnderstandingAgent, ProcessIdentificationAgent, WorkflowAgents
from ai_trace.schemas.run import Correction, ModelSeries, SharedState


def _transition(state: SharedState, **changes: object) -> SharedState:
    return SharedState.model_validate({**dict(state), **changes})


def understand_source(initial: SharedState, understand: CodeUnderstandingAgent) -> SharedState:
    """Run the first workflow stage independently of downstream agents."""
    if initial.stage != "ready":
        raise ValueError("the workflow requires a new ready task")
    return _transition(initial, stage="understood", equations=understand(initial.code_ir))


def identify_processes(state: SharedState, identify: ProcessIdentificationAgent) -> SharedState:
    """Run process identification on the evidence from the first stage."""
    if state.stage != "understood" or state.equations is None:
        raise ValueError("process identification requires an understood task")
    return _transition(state, stage="identified", carbon_ir=identify(state.equations, None))


def run_workflow(initial: SharedState, agents: WorkflowAgents) -> SharedState:
    """Run a fresh task with bounded, explicitly targeted scientific corrections."""
    state = identify_processes(understand_source(initial, agents.understand), agents.identify)
    equations, carbon = state.equations, state.carbon_ir
    assert equations is not None and carbon is not None
    matrix_correction: Correction | None = None

    while True:
        build = agents.construct(carbon, matrix_correction)
        state = _transition(state, stage="built", build=build)
        outcome = agents.validate(carbon, build, state.model_series)
        state = _transition(state, stage="validated", validation=outcome)

        if outcome.report.status == "passed":
            matrix, series = build.matrix, state.model_series
            if matrix is None or series is None:
                raise ValueError("a passing report requires both a matrix and a comparison series")
            analysis = agents.analyze(matrix, outcome.report, series)
            stage = "stopped" if analysis.status == "ineligible" else "completed"
            return _transition(state, stage=stage, analysis=analysis)

        correction = outcome.correction
        if correction is None or state.retry_count >= state.max_retries:
            return _transition(state, stage="stopped")

        if correction.target == "process":
            carbon = agents.identify(equations, correction)
            matrix_correction = None
        else:
            matrix_correction = correction

        state = _transition(
            state,
            stage="identified",
            carbon_ir=carbon,
            build=None,
            validation=None,
            validation_history=(*state.validation_history, outcome),
            retry_count=state.retry_count + 1,
        )


def verify_euler_processes(
    state: SharedState, series: ModelSeries | None, tolerance: float,
) -> SharedState:
    """Build and validate P2 results without requiring an analysis agent."""
    from ai_trace.engine.euler import build_euler_matrix
    from ai_trace.engine.validation import validate_euler_matrix

    if state.stage != "identified" or state.carbon_ir is None:
        raise ValueError("matrix verification requires an identified task")
    series = series if series is not None else state.model_series
    if state.mode == "fixture" and series is None:
        raise ValueError("fixture verification requires a fixture stock series")
    build = build_euler_matrix(state.carbon_ir)
    built = _transition(state, stage="built", build=build, model_series=series)
    outcome = validate_euler_matrix(state.carbon_ir, build, series, tolerance)
    return _transition(built, stage="validated", validation=outcome)


def analyze_verified_matrix(state: SharedState) -> SharedState:
    """Run traceability analysis on the matrix and stock series accepted by P3."""
    if state.stage != "validated" or state.validation is None:
        raise ValueError("traceability analysis requires a validated task")
    report = state.validation.report
    if report.status != "passed":
        return _transition(state, stage="stopped")
    if state.build is None or state.build.matrix is None or state.model_series is None:
        raise ValueError("analysis requires a verified matrix and stock series")

    from ai_trace.engine.traceability import analyze_traceability

    result = analyze_traceability(state.build.matrix, report, state.model_series)
    stage = "completed" if result.status == "completed" else "stopped"
    return _transition(state, stage=stage, analysis=result)
