import unittest
from importlib.util import find_spec

from ai_trace.adapters.three_pool import CARBON, STOCK_UNIT
from ai_trace.agents.code_understanding import EvidenceCodeUnderstandingAgent
from ai_trace.agents.process_identification import FortranProcessIdentificationAgent
from ai_trace.orchestration.workflow import identify_processes, understand_source
from ai_trace.parsers.fortran import FortranSourceParser
from ai_trace.schemas.run import SharedState

from test_p1 import BIOMEE_ROOT, BIOMEE_SOIL, PROJECT, SOURCE, STEP_SCOPE, THREE_POOL


@unittest.skipUnless(find_spec("fparser"), "install the Fortran extra to run P2 tests")
class ProcessIdentificationTests(unittest.TestCase):
    def extract(self, root, file, scope, stocks):
        code = FortranSourceParser((file,)).parse(root, SOURCE)
        initial = SharedState(task_id="p2-test", mode="model", code_ir=code)
        understood = understand_source(initial, EvidenceCodeUnderstandingAgent(stocks, scope=scope))
        restored = SharedState.model_validate_json(understood.model_dump_json())
        result = identify_processes(restored, FortranProcessIdentificationAgent(code, STOCK_UNIT, "day"))
        self.assertEqual(result.stage, "identified")
        return result.carbon_ir

    def test_matches_hand_annotated_three_pool_network(self):
        actual = self.extract(PROJECT, THREE_POOL, STEP_SCOPE, ("veg", "litter", "soil"))
        self.assertEqual(actual.unresolved, ())
        self.assertEqual(
            [(p.id, p.unit) for p in actual.pools], [(p.id, p.unit) for p in CARBON.pools]
        )
        self.assertEqual(
            [(f.source, f.target, f.expression.casefold(), f.unit) for f in actual.fluxes],
            [(f.source, f.target, f.expression.casefold(), f.unit) for f in CARBON.fluxes],
        )
        self.assertEqual(
            {p.symbol: (p.value, p.unit) for p in actual.parameters},
            {p.symbol.casefold(): (p.value, p.unit) for p in CARBON.parameters},
        )
        self.assertEqual(
            [[site.line_start for site in flux.evidence] for flux in actual.fluxes],
            [[12, 7, 18], [13, 8, 18, 19], [14, 8, 19, 21], [15, 9, 19], [16, 9, 21]],
        )

    def test_omitted_stock_does_not_turn_transfer_into_boundary_loss(self):
        carbon = self.extract(PROJECT, THREE_POOL, STEP_SCOPE, ("veg",))
        self.assertFalse(carbon.fluxes)
        self.assertIn("outside the selected stock updates", carbon.unresolved[0].message)

    @unittest.skipUnless((BIOMEE_ROOT / BIOMEE_SOIL).is_file(), "requires the local BiomeE source tree")
    def test_biomee_reports_unresolved_instead_of_inventing_flows(self):
        carbon = self.extract(BIOMEE_ROOT, BIOMEE_SOIL, "soil_mod::soil_bgc", ("vegn%SOC",))
        self.assertFalse(carbon.fluxes)
        self.assertEqual(carbon.unresolved[0].code, "unsupported_process")
        self.assertEqual(carbon.unresolved[0].evidence[0].file, BIOMEE_SOIL)
