import json
import subprocess
import sys
import unittest
from dataclasses import replace
from itertools import chain
from pathlib import Path

from pydantic import ValidationError

from ai_trace.adapters import three_pool_model
from ai_trace.adapters.three_pool import AGENTS, CARBON, CODE, MATRIX, SERIES, initial_state
from ai_trace.orchestration.workflow import run_workflow
from ai_trace.schemas.carbon import CarbonIR, Issue
from ai_trace.schemas.code import CodeEvidence
from ai_trace.schemas.matrix import MatrixBuildResult, MatrixSpec, TimeDomain
from ai_trace.schemas.run import (
    AnalysisResult,
    Correction,
    SharedState,
    ValidationOutcome,
    ValidationReport,
)

ISSUE = Issue(code="benchmark_failure", message="Synthetic diagnostic for workflow tests.")


def changed(model, **changes):
    return type(model).model_validate({**dict(model), **changes})


def failure(status="failed", mode="fixture", target=None):
    correction = None if target is None else Correction(target=target, issues=(ISSUE,))
    return ValidationOutcome(
        report=ValidationReport(status=status, mode=mode, unit_check="unverified", issues=(ISSUE,)),
        correction=correction,
    )


def unexpected_analysis(*args):
    raise AssertionError("analysis was invoked without passing validation")


class BenchmarkTests(unittest.TestCase):
    def test_independent_source_matrix_and_pool_balance(self):
        self.assertEqual(MATRIX.pool_order, ("veg", "litter", "soil"))
        self.assertEqual(MATRIX.time.form, "discrete_increment")
        self.assertEqual(MATRIX.time.step, 1)
        self.assertEqual(
            [(f.source, f.target) for f in CARBON.fluxes],
            [(None, "veg"), ("veg", "litter"), ("litter", "soil"), ("litter", None), ("soil", None)],
        )
        current, expected = (10, 5, 20), (11, 4.5, 20)
        self.assertEqual(tuple(sample.stocks for sample in SERIES.samples), (current, expected))
        for stock in (current, (0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)):
            increments = [sum(a * x for a, x in zip(row, stock)) + u for row, u in zip(MATRIX.B, MATRIX.u)]
            matrix_next = [x + dx for x, dx in zip(stock, increments)]
            for from_matrix, from_code in zip(matrix_next, three_pool_model.step(*stock)):
                self.assertAlmostEqual(from_matrix, from_code, places=12)

        self.assertEqual(three_pool_model.step(*current), expected)
        net = dict.fromkeys(MATRIX.pool_order, 0.0)
        for flux, amount in zip(CARBON.fluxes, (2, 1, 1, 0.5, 1), strict=True):
            if flux.source is not None:
                net[flux.source] -= amount
            if flux.target is not None:
                net[flux.target] += amount
        self.assertEqual(tuple(net.values()), tuple(y - x for x, y in zip(current, expected)))
        self.assertEqual(sum(net.values()), 2 - 0.5 - 1)

    def test_evidence_locates_the_original_expressions(self):
        lines = Path(three_pool_model.__file__).read_text(encoding="utf-8").splitlines()
        annotated = chain(CARBON.pools, CARBON.fluxes, CARBON.parameters, MATRIX.provenance)
        references = (*CODE.statements, *(site for item in annotated for site in item.evidence))
        for site in references:
            self.assertEqual(site.file, Path(three_pool_model.__file__).name)
            selected = lines[site.line_start - 1:site.line_end]
            self.assertEqual("\n".join(selected).strip(), site.expression)
        self.assertEqual(len(MATRIX.provenance), 12)


class ContractTests(unittest.TestCase):
    def test_invalid_source_locations_and_unknown_pool(self):
        site = CODE.statements[0]
        with self.assertRaises(ValidationError):
            CodeEvidence.model_validate({**dict(site), "line_end": site.line_start - 1})
        for path in ("../other.py", "/tmp/other.py", "C:/model.py"):
            with self.subTest(path=path), self.assertRaises(ValidationError):
                changed(site, file=path)
        with self.assertRaises(ValidationError):
            changed(CARBON, fluxes=(changed(CARBON.fluxes[0], target="unknown"),))
        self.assertEqual(
            CarbonIR(pools=(), fluxes=(), unresolved=(ISSUE,)).unresolved, (ISSUE,)
        )

    def test_invalid_matrix_shape_provenance_and_time_domain(self):
        for edits in (
            {"B": MATRIX.B[:2]},
            {"provenance": MATRIX.provenance[1:]},
            {"provenance": (*MATRIX.provenance, MATRIX.provenance[0])},
            {"A": MATRIX.B},
        ):
            with self.subTest(edits=tuple(edits)), self.assertRaises(ValidationError):
                MatrixSpec.model_validate({**dict(MATRIX), **edits})
        with self.assertRaises(ValidationError):
            TimeDomain(form="discrete_increment", unit="day")
        with self.assertRaises(ValidationError):
            changed(MATRIX.time, start=2, end=1)

    def test_pass_requires_comparison_checks_within_tolerance(self):
        result = AGENTS.validate(CARBON, MatrixBuildResult(matrix=MATRIX), SERIES).report
        for edits in (
            {"mode": "static"},
            {"unit_check": "unverified"},
            {"model_differences": ()},
            {"balance_residuals": (changed(result.balance_residuals[0], residual=1),)},
        ):
            with self.subTest(edits=tuple(edits)), self.assertRaises(ValidationError):
                changed(result, **edits)


class WorkflowTests(unittest.TestCase):
    def test_end_to_end_and_json_contract(self):
        initial = initial_state()
        state = run_workflow(initial, AGENTS)
        self.assertEqual(initial.stage, "ready")
        self.assertEqual(state.stage, "completed")
        self.assertEqual(state.validation.report.mode, "fixture")
        self.assertEqual(state.validation.report.status, "passed")
        self.assertEqual(state.analysis.status, "simulated")
        self.assertEqual(state.analysis.metrics, ())
        self.assertEqual(state.confirmations, ())
        self.assertEqual(state.retry_count, 0)
        self.assertEqual(SharedState.model_validate_json(state.model_dump_json()), state)
        self.assertIn("CarbonIR", SharedState.model_json_schema()["$defs"])

    def test_analysis_stops_for_missing_series_or_static_only_model(self):
        no_series = changed(initial_state(), model_series=None)
        for initial, validate in (
            (no_series, AGENTS.validate),
            (changed(no_series, mode="model"), lambda *args: failure("unverified", mode="static")),
        ):
            with self.subTest(mode=initial.mode):
                agents = replace(AGENTS, validate=validate, analyze=unexpected_analysis)
                state = run_workflow(initial, agents)
                self.assertEqual(state.stage, "stopped")
                self.assertEqual(state.validation.report.status, "unverified")
                self.assertIsNone(state.analysis)

    def test_gate_rejects_pass_for_unresolved_or_incomplete_data(self):
        valid = AGENTS.validate(CARBON, MatrixBuildResult(matrix=MATRIX), SERIES)
        incomplete = ValidationOutcome(report=changed(
            valid.report, model_differences=valid.report.model_differences[:1]
        ))
        for carbon, outcome, message in (
            (CARBON, incomplete, "cover every matrix pool"),
            (changed(CARBON, unresolved=(ISSUE,)), valid, "requires resolved processes"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValidationError, message):
                agents = replace(
                    AGENTS,
                    identify=lambda *_: carbon,
                    construct=lambda *_: MatrixBuildResult(matrix=MATRIX),
                    validate=lambda *_: outcome,
                    analyze=unexpected_analysis,
                )
                run_workflow(initial_state(), agents)

    def test_retries_only_the_requested_stage_and_its_dependents(self):
        for target in ("process", "matrix"):
            with self.subTest(target=target):
                correction_outcome = failure(target=target)
                identify_corrections, construct_corrections = [], []

                def identify(equations, correction):
                    identify_corrections.append(correction)
                    return AGENTS.identify(equations, correction)

                def construct(carbon, correction):
                    construct_corrections.append(correction)
                    return AGENTS.construct(carbon, correction)

                def validate(*inputs):
                    if len(construct_corrections) == 1:
                        return correction_outcome
                    return AGENTS.validate(*inputs)

                agents = replace(AGENTS, identify=identify, construct=construct, validate=validate)
                state = run_workflow(initial_state(), agents)
                self.assertEqual(state.stage, "completed")
                self.assertEqual(state.retry_count, 1)
                self.assertEqual(state.validation_history, (correction_outcome,))
                correction = correction_outcome.correction
                if target == "process":
                    self.assertEqual(identify_corrections, [None, correction])
                    self.assertEqual(construct_corrections, [None, None])
                else:
                    self.assertEqual(identify_corrections, [None])
                    self.assertEqual(construct_corrections, [None, correction])

    def test_exhausted_retry_budget_stops_analysis(self):
        outcome = failure(target="matrix")
        agents = replace(AGENTS, validate=lambda *_: outcome, analyze=unexpected_analysis)
        state = run_workflow(initial_state(), agents)
        self.assertEqual(state.stage, "stopped")
        self.assertEqual(state.retry_count, 1)
        self.assertEqual(state.validation_history, (outcome,))
        self.assertEqual(state.validation, outcome)
        self.assertIsNone(state.analysis)

    def test_analysis_can_report_mathematical_ineligibility(self):
        analysis = AnalysisResult(status="ineligible", summary="The selected method does not apply.")
        state = run_workflow(initial_state(), replace(AGENTS, analyze=lambda *_: analysis))
        self.assertEqual(state.stage, "stopped")
        self.assertEqual(state.validation.report.status, "passed")
        self.assertEqual(state.analysis, analysis)

    def test_cli_emits_machine_readable_demo_and_schema(self):
        for command, key in (("demo", "stage"), ("schema", "$defs")):
            with self.subTest(command=command):
                result = subprocess.run(
                    [sys.executable, "-m", "ai_trace", command], check=True, capture_output=True, text=True
                )
                self.assertIn(key, json.loads(result.stdout))
