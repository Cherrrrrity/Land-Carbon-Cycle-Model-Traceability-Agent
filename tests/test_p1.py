import json
import subprocess
import sys
import unittest
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

from ai_trace.agents.code_understanding import EvidenceCodeUnderstandingAgent
from ai_trace.orchestration.workflow import understand_source
from ai_trace.parsers.fortran import FortranParseError, FortranSourceParser
from ai_trace.parsers.retrieval import KeywordEvidenceRetriever
from ai_trace.schemas.code import ModelSource
from ai_trace.schemas.run import SharedState

PROJECT = Path(__file__).resolve().parents[1]
THREE_POOL = "examples/three_pool/three_pool.f90"
BIOMEE_ROOT = PROJECT.parent / "11.BiomeESS-2.03-MIP"
BIOMEE_SOIL = "src/soil.F90"
SOURCE = ModelSource(model_id="test", revision="p1-fixture", language="fortran")
STEP_SCOPE = "three_pool_model::carbon_step"


@unittest.skipUnless(find_spec("fparser"), "install the Fortran extra to run P1 tests")
class FortranEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code = FortranSourceParser((THREE_POOL,)).parse(PROJECT, SOURCE)

    def test_three_pool_updates_and_source_span(self):
        state = SharedState(task_id="sample", mode="model", code_ir=self.code)
        agent = EvidenceCodeUnderstandingAgent(("VEG", "Litter", "SOIL"), scope=STEP_SCOPE.upper())
        result = understand_source(state, agent)
        self.assertEqual(result.stage, "understood")
        self.assertEqual(result.equations.unresolved_symbols, ())
        self.assertEqual(
            [(site.symbol, site.line_start, site.line_end) for site in result.equations.equations],
            [("veg", 18, 18), ("litter", 19, 20), ("soil", 21, 21)],
        )
        litter = result.equations.equations[1]
        self.assertEqual(
            litter.expression, "litter = litter + dt * &\n      (veg_to_litter - litter_to_soil - litter_resp)"
        )
        self.assertEqual(litter.statement, "litter = litter + dt * (veg_to_litter - litter_to_soil - litter_resp)")
        self.assertEqual([site.line_start for site in result.equations.context], [7, 12, 13, 14, 15, 16])
        self.assertEqual(result.equations.context[0].symbol, "dt")
        self.assertEqual(result.equations.context[0].kind, "declaration")
        self.assertEqual(self.code.digests[0].sha256, sha256((PROJECT / THREE_POOL).read_bytes()).hexdigest())
        self.assertEqual(SharedState.model_validate_json(result.model_dump_json()), result)

    def test_read_and_call_edges_and_retrieval(self):
        reads = {
            edge.source_symbol for edge in self.code.dependencies
            if edge.kind == "reads" and edge.evidence[0].line_start == 19
        }
        self.assertEqual(reads, {"litter", "dt", "veg_to_litter", "litter_to_soil", "litter_resp"})
        calls = [edge for edge in self.code.dependencies if edge.kind == "calls"]
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].source_symbol, "three_pool_model::advance")
        self.assertEqual(calls[0].target_symbol, "carbon_step")
        self.assertEqual(calls[0].evidence[0].line_start, 26)
        tool = KeywordEvidenceRetriever()
        self.assertEqual([site.line_start for site in tool.search(self.code, "CARBON_STEP", limit=2)], [5, 26])
        self.assertEqual(tool.search(self.code, "litter_to_soil", limit=1)[0].line_start, 14)
        self.assertEqual(tool.search(self.code, "unknown_carbon_leaf", limit=3), ())

        result = EvidenceCodeUnderstandingAgent(("veg",), scope=STEP_SCOPE, query="advance")(self.code)
        self.assertIn(26, [site.line_start for site in result.context])

    def test_unresolved_symbols_and_scope(self):
        agent = EvidenceCodeUnderstandingAgent(("veg", "missing"), scope=STEP_SCOPE)
        self.assertEqual(agent(self.code).unresolved_symbols, ("missing",))
        with self.assertRaisesRegex(ValueError, "no assignments"):
            EvidenceCodeUnderstandingAgent(("veg",), scope="three_pool_model::advance")(self.code)

    def test_control_and_compound_line_evidence(self):
        text = (
            "program sample\n"
            "  real :: carbon, helper\n"
            "  if (carbon > 0) then\n"
            "    carbon = carbon - 1\n"
            "  else if (carbon < 0) then\n"
            "    carbon = 0\n"
            "  else\n"
            "    helper = 1; carbon = helper\n"
            "  end if\n"
            "  if (helper > 0) carbon = carbon + helper\n"
            "end program\n"
        )
        with TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "main.f90").write_text(text, encoding="utf-8")
            code = FortranSourceParser(("main.f90",)).parse(path, SOURCE)
        result = EvidenceCodeUnderstandingAgent(("carbon",), scope="sample")(code)
        self.assertEqual(
            [[guard.line_start for guard in site.controls] for site in result.equations],
            [[3], [3, 5], [3, 5, 7], [10]],
        )
        self.assertEqual(result.equations[2].expression, "helper = 1; carbon = helper")
        self.assertEqual(result.equations[2].statement, "carbon = helper")
        self.assertEqual(result.equations[3].statement, "carbon = carbon + helper")
        self.assertEqual([site.symbol for site in result.context], ["helper"])

    def test_invalid_fortran_preprocessing_and_external_file(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            root = path / "model"
            root.mkdir()
            selected = root / "main.f90"
            parser = FortranSourceParser(("main.f90",))
            for text, diagnostic in (
                ("#include <model.h>\n", r"main\.f90:1"),
                ("include 'outside.f90'\n", r"main\.f90:1"),
                ("program p\n not a statement\nend\n", r"main\.f90"),
            ):
                selected.write_text(text, encoding="utf-8")
                with self.subTest(text=text), self.assertRaisesRegex(FortranParseError, diagnostic):
                    parser.parse(root, SOURCE)
            selected.unlink()
            external = path / "outside.f90"
            external.write_text("program p\nend\n", encoding="utf-8")
            selected.symlink_to(external)
            with self.assertRaisesRegex(FortranParseError, "inside the model root"):
                parser.parse(root, SOURCE)

    def test_physical_lines_and_normalized_paths(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "source.f90"
            path.write_bytes(
                "! comment\u2028still comment\r\nprogram p\r\nreal :: c\r\nc = 1\r\nend\r\n".encode("utf-8-sig")
            )
            code = FortranSourceParser(("./source.f90",)).parse(root, SOURCE)
            self.assertEqual(code.files, ("source.f90",))
            site = EvidenceCodeUnderstandingAgent(("c",))(code).equations[0]
            self.assertEqual((site.line_start, site.expression), (4, "c = 1"))
            with self.assertRaisesRegex(ValueError, "distinct"):
                FortranSourceParser(("source.f90", "./source.f90"))

    def test_cli_reports_partial_results_separately_from_parse_errors(self):
        command = [
            sys.executable, "-m", "ai_trace", "understand", str(PROJECT),
            "--file", THREE_POOL, "--model-id", "three-pool", "--revision", "p1",
            "--scope", STEP_SCOPE, "--state", "veg",
        ]
        for statuses, expected, missing in (([], 0, []), (["--state", "missing"], 1, ["missing"])):
            completed = subprocess.run(command + statuses, capture_output=True, text=True)
            self.assertEqual(completed.returncode, expected, completed.stderr)
            state = json.loads(completed.stdout)
            self.assertEqual(state["equations"]["unresolved_symbols"], missing)
        failed = subprocess.run(command + ["--scope", "unknown"], capture_output=True, text=True)
        self.assertEqual(failed.returncode, 2)
        self.assertIn("no assignments", failed.stderr)


@unittest.skipUnless(
    find_spec("fparser") and (BIOMEE_ROOT / BIOMEE_SOIL).is_file(),
    "requires the Fortran extra and the workspace BiomeE source",
)
class BiomeESourceTests(unittest.TestCase):
    def test_soil_bgc_against_manually_annotated_soc_writes(self):
        source = ModelSource(model_id="biomee", revision="2.03-MIP", language="fortran")
        code = FortranSourceParser((BIOMEE_SOIL,)).parse(BIOMEE_ROOT, source)
        agent = EvidenceCodeUnderstandingAgent(("VEGN % SOC",), scope="soil_mod :: Soil_BGC")
        result = agent(code)
        self.assertEqual(
            [(site.line_start, site.line_end) for site in result.equations],
            [(66, 66), (68, 68), (94, 94), (95, 95), (96, 96)],
        )
        source_lines = (BIOMEE_ROOT / BIOMEE_SOIL).read_text(encoding="utf-8").splitlines()
        for site in result.equations:
            self.assertEqual(site.expression, source_lines[site.line_start - 1].strip())
        self.assertEqual([site.controls[0].line_start for site in result.equations[:2]], [63, 63])
        self.assertEqual([site.line_start for site in result.context], [64, 78, 83, 89, 90, 91])
