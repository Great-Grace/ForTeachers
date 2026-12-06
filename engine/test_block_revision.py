"""Block revision runs through the real stage machinery with only the provider replaced."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from block_revision import check_revision
from contracts import ContractError, GenerationRequest, ProviderResult
from pipeline import HarnessPipeline

REVISION = {
    "problem_text": "2x+3=7을 풀어라.", "frame": "standard",
    "block": {"kind": "step", "heading": "상수항 이항", "body": "양변에서 $3$을 빼면 $2*x=4$입니다.", "math": "2*x=4"},
    "steps": [{"heading": "상수항 이항", "math": "2*x=4"}, {"heading": "계수로 나누기", "math": "x=2"}],
    "instruction": "중학생이 이해하기 쉽게 한 문장으로",
}


class ScriptedProvider:
    def __init__(self, *outputs):
        self.outputs = list(outputs)
        self.specs = []

    def invoke(self, spec):
        self.specs.append(spec)
        return ProviderResult(output=self.outputs.pop(0))


def run(provider, revision=REVISION):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pipeline = HarnessPipeline(root / "inputs", provider, output_dir=root / "out")
        request = GenerationRequest(teacher_id="t1", domain_id="kr-middle-high1-v1", text="-", mode="replay",
                                    teacher_policy={"version": 1, "teacher_id": "t1", "rules": []})
        return pipeline.revise_block(request, revision)


class BlockRevisionTests(unittest.TestCase):
    def test_valid_rewrite_is_returned(self):
        # Given
        provider = ScriptedProvider({"heading": "상수항 이항", "body": "양변에서 $3$을 빼서 $2*x=4$를 얻어요."})
        # When
        result = run(provider)
        # Then
        self.assertEqual(result["state"], "draft_ready", result)
        self.assertEqual(result["body"], "양변에서 $3$을 빼서 $2*x=4$를 얻어요.")
        self.assertEqual(provider.specs[0].stage, "revise")
        context = json.loads(provider.specs[0].payload["input"][1]["content"][0]["text"])
        self.assertEqual(context["instruction"], REVISION["instruction"])

    def test_false_formula_is_repaired_once(self):
        # Given: the first rewrite states a false relation
        provider = ScriptedProvider({"heading": "", "body": "양변에서 $3$을 빼면 $2*x=5$예요."},
                                    {"heading": "", "body": "양변에서 $3$을 빼면 $2*x=4$예요."})
        # When
        result = run(provider)
        # Then
        self.assertEqual(result["state"], "draft_ready", result)
        self.assertEqual(len(provider.specs), 2)
        repair = json.loads(provider.specs[1].payload["input"][1]["content"][0]["text"])
        self.assertIn("repair_feedback", repair)

    def test_twice_invalid_rewrite_fails(self):
        # Given
        bad = {"heading": "", "body": "답은 37입니다."}
        # When
        result = run(ScriptedProvider(bad, bad))
        # Then
        self.assertEqual(result["state"], "failed")
        self.assertEqual(result["failure_code"], "narration_invalid")
        self.assertEqual(result["body"], "")

    def test_answer_block_and_empty_instruction_are_refused_without_a_call(self):
        # Given
        provider = ScriptedProvider()
        # When
        answer = run(provider, {**REVISION, "block": {"kind": "answer", "body": "$x=2$"}})
        empty = run(provider, {**REVISION, "instruction": "  "})
        # Then
        self.assertEqual((answer["state"], empty["state"]), ("failed", "failed"))
        self.assertEqual(provider.specs, [])

    def test_check_rejects_symbols_outside_math_and_new_numbers(self):
        # Given / When / Then
        block = REVISION["block"]
        with self.assertRaises(ContractError):
            check_revision({"heading": "", "body": "x=2 이므로 끝"}, block, REVISION["problem_text"], "2*x=4")
        with self.assertRaises(ContractError):
            check_revision({"heading": "", "body": "그래서 답은 42입니다."}, block, REVISION["problem_text"], "2*x=4")

    def test_check_allows_only_known_or_true_closed_formulas(self):
        # Given
        block, known = REVISION["block"], {"2*x=4", "x=2"}
        # When
        kept = check_revision({"heading": "", "body": "그래서 $x = 2$이고 $4/2=2$예요."}, block, "", "2*x=4 x=2", known)
        # Then
        self.assertEqual(kept["body"], "그래서 $x = 2$이고 $4/2=2$예요.")
        with self.assertRaises(ContractError):
            check_revision({"heading": "", "body": "그래서 $x=3$이에요."}, block, "", "2*x=4 x=2", known)

    def test_check_allows_relation_free_pieces_of_known_formulas(self):
        # Given: the live rejection of 2026-10-16 (lin-H), a piece of 4(x+1)-3(x-2)=12
        known = {"4(x+1)-3(x-2)=12"}
        body = "첫 번째 분수는 $4(x+1)$이 되고, 두 번째 분수는 $3 * (x-2)$가 됩니다."
        # When
        kept = check_revision({"heading": "", "body": body}, REVISION["block"], "", "4 3 12", known)
        # Then: pieces pass, but a changed piece or a relation built from a piece does not
        self.assertEqual(kept["body"], body)
        for wrong in ("$4(x+2)$", "$4(x+1)=12$"):
            with self.assertRaises(ContractError):
                check_revision({"heading": "", "body": f"그러면 {wrong}가 됩니다."}, REVISION["block"], "", "4 3 12", known)


if __name__ == "__main__":
    unittest.main()
