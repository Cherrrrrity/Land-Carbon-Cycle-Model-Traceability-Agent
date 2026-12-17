import argparse
import json
from pathlib import Path

from ai_trace.schemas.run import SharedState


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AI-Trace carbon cycle source evidence and workflow")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="Run the P0 fixture")
    commands.add_parser("schema", help="Emit the SharedState JSON Schema")
    understand = commands.add_parser("understand", help="Locate Fortran state writes without running the model")
    understand.add_argument("root", type=Path, help="Model source root")
    understand.add_argument("--file", action="append", required=True, help="Source path relative to root (repeatable)")
    understand.add_argument("--model-id", required=True, help="Model identifier")
    understand.add_argument("--revision", required=True, help="Source release or revision")
    understand.add_argument("--state", action="append", required=True, help="State base symbol (repeatable)")
    understand.add_argument("--scope", help="Exact module::procedure, case-insensitive")
    understand.add_argument("--query", help="Optional keyword or symbol query to include additional context")
    identify = commands.add_parser("identify", help="Extract a carbon network from P1 Fortran evidence")
    identify.add_argument("input", type=Path, help="SharedState JSON emitted by understand")
    identify.add_argument("--stock-unit", required=True, help="Common unit of the stock variables")
    identify.add_argument("--time-unit", required=True, help="Unit of the Euler time step")
    verify = commands.add_parser("verify", help="Build and verify an Euler matrix from P2 results")
    verify.add_argument("input", type=Path, help="SharedState JSON emitted by identify")
    verify.add_argument("--series", type=Path, help="Optional ModelSeries JSON with reference stock samples")
    verify.add_argument("--tolerance", type=float, default=1e-9, help="Absolute tolerance in stock units")
    analyze = commands.add_parser("analyze", help="Report traceability metrics from a verified Euler matrix")
    analyze.add_argument("input", type=Path, help="SharedState JSON emitted by verify")
    analyze.add_argument("--format", choices=("markdown", "json"), default="markdown", help="Output format")
    args = parser.parse_args(argv)

    if args.command == "schema":
        print(json.dumps(SharedState.model_json_schema(), indent=2))
        return 0
    if args.command == "analyze":
        from ai_trace.orchestration.workflow import analyze_verified_matrix
        from ai_trace.reporting import traceability_markdown

        try:
            state = SharedState.model_validate_json(args.input.read_bytes())
            result = analyze_verified_matrix(state)
        except (OSError, ValueError) as error:
            analyze.error(str(error))
        if args.format == "json":
            print(result.model_dump_json(indent=2))
        else:
            print(traceability_markdown(result))
        return int(result.stage != "completed")
    if args.command == "verify":
        from ai_trace.orchestration.workflow import verify_euler_processes
        from ai_trace.schemas.run import ModelSeries

        try:
            state = SharedState.model_validate_json(args.input.read_bytes())
            series = ModelSeries.model_validate_json(args.series.read_bytes()) if args.series else None
            result = verify_euler_processes(state, series, args.tolerance)
        except (OSError, ValueError) as error:
            verify.error(str(error))
        print(result.model_dump_json(indent=2))
        assert result.validation is not None
        return int(result.validation.report.status != "passed")
    if args.command == "identify":
        from ai_trace.agents.process_identification import FortranProcessIdentificationAgent
        from ai_trace.orchestration.workflow import identify_processes

        try:
            state = SharedState.model_validate_json(args.input.read_bytes())
            result = identify_processes(
                state, FortranProcessIdentificationAgent(state.code_ir, args.stock_unit, args.time_unit)
            )
        except (OSError, ValueError) as error:
            identify.error(str(error))
        print(result.model_dump_json(indent=2))
        assert result.carbon_ir is not None
        return int(bool(result.carbon_ir.unresolved))
    if args.command == "understand":
        try:
            result = _understand(args)
        except (OSError, ValueError) as error:
            understand.error(str(error))
        print(result.model_dump_json(indent=2))
        assert result.equations is not None
        return int(bool(result.equations.unresolved_symbols))

    from ai_trace.adapters.three_pool import AGENTS, initial_state
    from ai_trace.orchestration.workflow import run_workflow

    result = run_workflow(initial_state(), AGENTS)
    print(result.model_dump_json(indent=2))
    return 0 if result.stage == "completed" else 1


def _understand(args: argparse.Namespace) -> SharedState:
    from ai_trace.agents.code_understanding import EvidenceCodeUnderstandingAgent
    from ai_trace.orchestration.workflow import understand_source
    from ai_trace.parsers.fortran import FortranSourceParser
    from ai_trace.schemas.code import ModelSource

    source = ModelSource(model_id=args.model_id, revision=args.revision, language="fortran")
    code = FortranSourceParser(tuple(args.file)).parse(args.root, source)
    initial = SharedState(task_id=f"{source.model_id}:p1", mode="model", code_ir=code)
    agent = EvidenceCodeUnderstandingAgent(tuple(args.state), scope=args.scope, query=args.query)
    return understand_source(initial, agent)
