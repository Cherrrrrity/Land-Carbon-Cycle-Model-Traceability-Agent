import json
import subprocess
import sys
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

from ai_trace.adapters.three_pool import SERIES, STOCK_UNIT
from ai_trace.agents.code_understanding import EvidenceCodeUnderstandingAgent
from ai_trace.agents.process_identification import FortranProcessIdentificationAgent
from ai_trace.engine.traceability import analyze_traceability
from ai_trace.orchestration.workflow import (
    analyze_verified_matrix,
    identify_processes,
    understand_source,
    verify_euler_processes,
)
from ai_trace.parsers.fortran import FortranSourceParser
from ai_trace.reporting import traceability_markdown
from ai_trace.schemas.run import SharedState

from test_p1 import PROJECT, SOURCE, STEP_SCOPE, THREE_POOL


@unittest.skipUnless(find_spec("fparser"), "install the Fortran extra to run P4 end-to-end tests")
class TraceabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        code = FortranSourceParser((THREE_POOL,)).parse(PROJECT, SOURCE)
        state = SharedState(task_id="p4-test", mode="fixture", code_ir=code)
        understood = understand_source(
            state, EvidenceCodeUnderstandingAgent(("veg", "litter", "soil"), scope=STEP_SCOPE)
        )
        cls.identified = identify_processes(
            understood, FortranProcessIdentificationAgent(code, STOCK_UNIT, "day")
        )
        cls.verified = verify_euler_processes(cls.identified, SERIES, 1e-12)

    def test_metrics_match_independent_equilibrium(self):
        result = analyze_verified_matrix(self.verified)
        self.assertEqual(result.stage, "completed")
        self.assertEqual(result.analysis.status, "completed")

        # At equilibrium, veg receives 2 and loses 0.1V; litter receives
        # 0.1V and loses 0.3L; soil receives 0.2L and loses 0.05S.
        expected = {
            "residence_time": (10.0, 10 / 3, 40 / 3, 80 / 3),
            "capacity": (20.0, 20 / 3, 80 / 3, 160 / 3),
        }
        expected_potential = {
            0: (10.0, 5 / 3, 20 / 3, 55 / 3),
            1: (9.0, 13 / 6, 20 / 3, 107 / 6),
        }
        metrics = {(m.name, m.pool_id, m.time): m for m in result.analysis.metrics}
        self.assertEqual(len(metrics), 16)
        for index, pool in enumerate(("veg", "litter", "soil", None)):
            for name, values in expected.items():
                metric = metrics[name, pool, None]
                self.assertAlmostEqual(metric.value, values[index])
                self.assertEqual(metric.unit, "day" if name == "residence_time" else STOCK_UNIT)
            for time, values in expected_potential.items():
                metric = metrics["potential", pool, time]
                self.assertAlmostEqual(metric.value, values[index])
                self.assertEqual(metric.unit, STOCK_UNIT)

    def test_potential_is_signed_and_series_can_use_another_pool_order(self):
        # Soil starts above its capacity and changes by 0.2 * 5 - 0.05 * 30.
        series = SERIES.model_copy(update={
            "pool_order": ("soil", "veg", "litter"),
            "samples": (
                SERIES.samples[0].model_copy(update={"stocks": (30, 10, 5)}),
                SERIES.samples[1].model_copy(update={"stocks": (29.5, 11, 4.5)}),
            ),
        })
        result = analyze_verified_matrix(verify_euler_processes(self.identified, series, 1e-12))
        metric = next(
            item for item in result.analysis.metrics
            if (item.name, item.pool_id, item.time) == ("potential", "soil", 0)
        )
        self.assertAlmostEqual(metric.value, -10 / 3)

    def test_residence_time_uses_step_duration(self):
        # Keep the same increment per step and double each step's duration.
        matrix = self.verified.build.matrix
        matrix = matrix.model_copy(update={"time": matrix.time.model_copy(update={"step": 2})})
        series = SERIES.model_copy(update={
            "samples": (SERIES.samples[0], SERIES.samples[1].model_copy(update={"time": 2})),
        })
        outcome = analyze_traceability(matrix, self.verified.validation.report, series)
        system = {(m.name, m.time): m.value for m in outcome.metrics if m.pool_id is None}
        self.assertAlmostEqual(system["residence_time", None], 160 / 3)
        self.assertAlmostEqual(system["capacity", None], 160 / 3)
        self.assertAlmostEqual(system["potential", 2], 107 / 6)

    def test_failed_and_static_validation_do_not_produce_metrics(self):
        wrong_sample = SERIES.samples[1].model_copy(update={"stocks": (99, 99, 99)})
        wrong_series = SERIES.model_copy(update={"samples": (SERIES.samples[0], wrong_sample)})
        model_state = SharedState.model_validate({**dict(self.identified), "mode": "model"})
        for state, series in ((self.identified, wrong_series), (model_state, None)):
            with self.subTest(series=series):
                result = analyze_verified_matrix(verify_euler_processes(state, series, 1e-12))
                self.assertEqual(result.stage, "stopped")
                self.assertIsNone(result.analysis)
                self.assertNotIn("Residence time (", traceability_markdown(result))

    def test_matrix_eligibility_checks(self):
        matrix = self.verified.build.matrix
        for update, diagnostic in (
            ({"B": ((-0.1, 0, 0), (0.1, -0.3, 0), (0, 0.2, 0))}, "stable equilibrium"),
            ({"u": (0, 0, 0)}, "positive total external input"),
            ({"B": ((-1.1, 0, 0), *matrix.B[1:])}, "nonnegative"),
        ):
            with self.subTest(update=update):
                result = analyze_traceability(
                    matrix.model_copy(update=update), self.verified.validation.report, SERIES
                )
                self.assertEqual(result.status, "ineligible")
                self.assertIn(diagnostic, result.summary)
                self.assertFalse(result.metrics)

    def test_cli_renders_markdown_and_json_from_verified_state(self):
        with TemporaryDirectory() as directory:
            input_path = Path(directory) / "verified.json"
            input_path.write_text(self.verified.model_dump_json(), encoding="utf-8")
            command = [sys.executable, "-m", "ai_trace", "analyze", str(input_path)]
            markdown = subprocess.run(command, check=True, capture_output=True, text=True).stdout
            structured = subprocess.run(
                [*command, "--format", "json"], check=True, capture_output=True, text=True,
            ).stdout
        self.assertIn("| 系统合计 | 26.666667 | 53.333333 |", markdown)
        self.assertIn("passed (fixture)", markdown)
        self.assertEqual(json.loads(structured)["analysis"]["status"], "completed")
