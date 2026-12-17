import unittest
from importlib.util import find_spec

from ai_trace.adapters.three_pool import MATRIX, SERIES, STOCK_UNIT
from ai_trace.agents.code_understanding import EvidenceCodeUnderstandingAgent
from ai_trace.agents.process_identification import FortranProcessIdentificationAgent
from ai_trace.engine.validation import validate_euler_matrix
from ai_trace.orchestration.workflow import identify_processes, understand_source, verify_euler_processes
from ai_trace.parsers.fortran import FortranSourceParser
from ai_trace.schemas.run import SharedState

from test_p1 import PROJECT, SOURCE, STEP_SCOPE, THREE_POOL


@unittest.skipUnless(find_spec("fparser"), "install the Fortran extra to run P3 tests")
class MatrixVerificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        code = FortranSourceParser((THREE_POOL,)).parse(PROJECT, SOURCE)
        state = SharedState(task_id="p3-test", mode="model", code_ir=code)
        understood = understand_source(
            state, EvidenceCodeUnderstandingAgent(("veg", "litter", "soil"), scope=STEP_SCOPE)
        )
        cls.identified = identify_processes(
            understood, FortranProcessIdentificationAgent(code, STOCK_UNIT, "day")
        )

    def test_matrix_and_fixture_comparison(self):
        fixture = SharedState.model_validate({**dict(self.identified), "mode": "fixture"})
        verified = verify_euler_processes(fixture, SERIES, 1e-12)
        matrix = verified.build.matrix
        self.assertEqual(matrix.pool_order, MATRIX.pool_order)
        for expected, actual in zip(MATRIX.B, matrix.B):
            for expected_value, actual_value in zip(expected, actual):
                self.assertAlmostEqual(expected_value, actual_value, places=12)
        self.assertEqual(matrix.u, MATRIX.u)
        self.assertEqual(len(matrix.provenance), 12)
        self.assertTrue(all(term.evidence for term in matrix.provenance))
        report = verified.validation.report
        self.assertEqual(report.status, "passed")
        self.assertEqual(len(report.balance_residuals), 3)
        self.assertEqual(len(report.model_differences), 3)
        self.assertTrue(all(abs(item.residual) <= 1e-12
                            for item in (*report.balance_residuals, *report.model_differences)))

    def test_static_and_corrupt_matrix(self):
        verified = verify_euler_processes(self.identified, None, 1e-12)
        self.assertEqual(verified.validation.report.status, "unverified")
        self.assertEqual(verified.validation.report.unit_check, "passed")
        matrix = verified.build.matrix.model_copy(update={"u": (1.0, 0.0, 0.0)})
        build = verified.build.model_copy(update={"matrix": matrix})
        outcome = validate_euler_matrix(self.identified.carbon_ir, build, None, 1e-12)
        self.assertEqual(outcome.report.status, "failed")
        self.assertEqual(outcome.correction.target, "matrix")
        self.assertTrue(outcome.report.issues[0].evidence)

    def test_incorrect_stock_comparison_identifies_pool(self):
        fixture = SharedState.model_validate({**dict(self.identified), "mode": "fixture"})
        changed = SERIES.samples[1].model_copy(update={"stocks": (12.0, 4.5, 20.0)})
        series = SERIES.model_copy(update={"samples": (SERIES.samples[0], changed)})
        report = verify_euler_processes(fixture, series, 1e-12).validation.report
        self.assertEqual(report.status, "failed")
        self.assertEqual(report.issues[0].code, "model_difference")
        self.assertAlmostEqual(report.model_differences[0].residual, -1.0)
