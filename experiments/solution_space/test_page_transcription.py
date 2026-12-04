"""Page transcription runs through the real stage machinery with only the provider replaced."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from contracts import ContractError, GenerationRequest, ProviderResult
from page_transcription import check_transcription, strip_furniture
from pipeline import HarnessPipeline

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


def item(text="$x^2=4$일 때 $x$의 값은?", number="1", choices=("$1$", "$2$"), fig=False, figures=(), figure_facts=()):
    return {"number": number, "text": text, "choices": list(choices), "needs_figure": fig, "figure_note": "", "figures": list(figures), "figure_facts": list(figure_facts), "graph_choice": None}


class ScriptedProvider:
    def __init__(self, *outputs):
        self.outputs = list(outputs)
        self.specs = []

    def invoke(self, spec):
        self.specs.append(spec)
        return ProviderResult(output=self.outputs.pop(0))


def run(provider, data=PNG, mime="image/png", labels=None):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pipeline = HarnessPipeline(root / "inputs", provider, output_dir=root / "out")
        request = GenerationRequest(teacher_id="t1", domain_id="kr-middle-high1-v1", text="-", mode="replay",
                                    teacher_policy={"version": 1, "teacher_id": "t1", "rules": []})
        result = pipeline.transcribe_page(request, data, mime, labels)
        leftovers = list((root / "out" / "transcribe_tmp").glob("*")) if (root / "out" / "transcribe_tmp").exists() else []
        return result, leftovers


class PageTranscriptionTests(unittest.TestCase):
    def test_valid_output_returns_problems_and_sends_image(self):
        # Given
        provider = ScriptedProvider({"problems": [item(), item(number="", choices=(), fig=True)]})
        # When
        result, leftovers = run(provider)
        # Then
        self.assertEqual(result["state"], "draft_ready", result)
        self.assertEqual(len(result["problems"]), 2)
        self.assertEqual(provider.specs[0].stage, "transcribe")
        self.assertTrue(provider.specs[0].payload["image_path"].endswith(".png"))
        self.assertEqual(leftovers, [])

    def test_unbalanced_dollar_retries_once_then_fails(self):
        # Given
        bad = {"problems": [item(text="$x^2=4일 때")]}
        provider = ScriptedProvider(bad, bad)
        # When
        result, leftovers = run(provider)
        # Then
        self.assertEqual(result["state"], "failed")
        self.assertEqual(result["problems"], [])
        self.assertEqual(len(provider.specs), 2)
        self.assertEqual(leftovers, [])

    def test_unbalanced_dollar_then_valid_succeeds(self):
        provider = ScriptedProvider({"problems": [item(text="$x^2=4")]}, {"problems": [item()]})
        result, _ = run(provider)
        self.assertEqual(result["state"], "draft_ready", result)
        self.assertEqual(len(provider.specs), 2)

    def test_more_than_thirty_problems_rejected(self):
        with self.assertRaises(ContractError):
            check_transcription({"problems": [item() for _ in range(31)]})

    def test_empty_page_returns_no_problems(self):
        result, _ = run(ScriptedProvider({"problems": []}))
        self.assertEqual(result["state"], "draft_ready", result)
        self.assertEqual(result["problems"], [])

    def test_field_limits_rejected(self):
        for bad in (item(number="1a"), item(text="  "), item(choices=("a",) * 6),
                    item(choices=("$a",)), item(text="가" * 4001), item(number="123456789")):
            with self.assertRaises(ContractError, msg=bad):
                check_transcription({"problems": [bad]})

    def test_figure_labels_mapped_and_sent_in_context(self):
        provider = ScriptedProvider({"problems": [item(fig=True, figures=("그림1",)), item(number="2", figures=("그림2", "그림3"))]})
        result, _ = run(provider, labels=["그림1", "그림2", "그림3"])
        self.assertEqual(result["state"], "draft_ready", result)
        self.assertEqual([p["figures"] for p in result["problems"]], [["그림1"], ["그림2", "그림3"]])
        self.assertIn("figure_labels", str(provider.specs[0].payload))
        self.assertIn("그림3", str(provider.specs[0].payload))

    def test_unknown_figure_label_retries_once_then_fails(self):
        bad = {"problems": [item(figures=("그림9",))]}
        provider = ScriptedProvider(bad, bad)
        result, _ = run(provider, labels=["그림1"])
        self.assertEqual(result["state"], "failed")
        self.assertEqual(len(provider.specs), 2)

    def test_figure_label_used_twice_rejected(self):
        with self.assertRaises(ContractError):
            check_transcription({"problems": [item(figures=("그림1",)), item(figures=("그림1",))]}, ["그림1"])

    def test_a_data_table_is_read_by_its_label_and_checked(self):
        table = {"label": "표1", "rows": [["$z$", "$\\mathrm{P}(0\\le Z\\le z)$"], ["$1.0$", "$0.3413$"]]}
        clean = check_transcription({"problems": [{**item(), "tables": [table]}]}, ["표1"])
        self.assertEqual(clean[0]["tables"], [table])
        self.assertEqual(check_transcription({"problems": [item()]}, [])[0]["tables"], [])  # older recordings
        for bad in ({**table, "label": "표2"}, {**table, "rows": [["a", "b"], ["c"]]}, {**table, "rows": [["$x"]]}):
            with self.assertRaises(ContractError):
                check_transcription({"problems": [{**item(), "tables": [bad]}]}, ["표1"])
        with self.assertRaises(ContractError):  # one region is a table or a figure, not both
            check_transcription({"problems": [{**item(figures=("표1",)), "tables": [table]}]}, ["표1"])

    def test_a_table_on_the_page_that_the_text_points_to_must_be_read(self):
        pointing = item(text="$P(Z\\ge 1)$의 값을 오른쪽 표준정규분포표를 이용하여 구한 것은?")
        with self.assertRaises(ContractError):  # the layout model saw a table and the reading left it out
            check_transcription({"problems": [pointing]}, ["표1"])
        self.assertEqual(len(check_transcription({"problems": [pointing]}, [])), 1)  # no table was found to give
        self.assertEqual(len(check_transcription({"problems": [item()]}, ["표1"])), 1)  # nothing points to it

    def test_no_labels_says_none_and_requires_empty_figures(self):
        provider = ScriptedProvider({"problems": [item()]})
        result, _ = run(provider)
        self.assertEqual(result["state"], "draft_ready", result)
        self.assertEqual(result["problems"][0]["figures"], [])
        self.assertIn("No labelled regions", str(provider.specs[0].payload))
        with self.assertRaises(ContractError):
            check_transcription({"problems": [item(figures=("그림1",))]})

    def test_bad_mime_or_size_fails_without_provider_call(self):
        for data, mime in ((PNG, "image/gif"), (b"", "image/png"), (b"0" * (12 * 1024 * 1024 + 1), "image/png")):
            provider = ScriptedProvider()
            result, _ = run(provider, data, mime)
            self.assertEqual(result["state"], "failed")
            self.assertEqual(result["failure_code"], "source_invalid")
            self.assertEqual(provider.specs, [])

    def test_transcription_returns_figure_facts(self):
        facts = ["$\\overline{AB}=13$", "$\\angle C=90^\\circ$"]
        provider = ScriptedProvider({"problems": [item(fig=True, figure_facts=facts)]})
        result, _ = run(provider)
        self.assertEqual(result["state"], "draft_ready", result)
        self.assertEqual(result["problems"][0]["figure_facts"], facts)

    def test_graph_choice_shapes_are_read_and_checked(self):
        shape = {"start": "zero", "end_vs_start": "higher", "monotonic": "increasing", "concavity": ["up"]}
        graph = {"var": "x", "from": "0", "to": "1",
                 "choices": [{"label": "①", **shape}, {"label": "②", **shape, "concavity": ["down"]}]}
        problem = {**item(fig=True, choices=("그림1", "그림2"), figures=("그림1", "그림2")), "graph_choice": graph}
        clean = check_transcription({"problems": [problem]}, ["그림1", "그림2"])
        self.assertEqual(clean[0]["graph_choice"]["choices"][1]["concavity"], ["down"])
        # A shape outside the vocabulary, or a label that is not one of the problem's circled marks, is rejected
        for bad in ({**graph, "choices": [{"label": "①", **shape, "monotonic": "rising"}, graph["choices"][1]]},
                    {**graph, "choices": [{"label": "③", **shape}, graph["choices"][1]]}):
            with self.assertRaises(ContractError):
                check_transcription({"problems": [{**problem, "graph_choice": bad}]}, ["그림1", "그림2"])

    def test_facts_on_non_figure_problem_rejected(self):
        with self.assertRaises(ContractError):
            check_transcription({"problems": [item(fig=False, figure_facts=["$\\overline{AB}=13$"])]})

    def test_more_than_twenty_facts_rejected(self):
        with self.assertRaises(ContractError):
            check_transcription({"problems": [item(fig=True, figure_facts=[f"fact {i}" for i in range(21)])]})

    def test_empty_over_300_unbalanced_fact_rejected(self):
        for bad_fact in ("", "   ", "a" * 301, "$x=1"):
            with self.assertRaises(ContractError, msg=bad_fact):
                check_transcription({"problems": [item(fig=True, figure_facts=[bad_fact])]})

    def test_transcription_validator_choice_figure_labels(self):
        # Validator accepts label choices that are in figures
        valid = {"problems": [item(choices=["그림1", "그림2"], figures=["그림1", "그림2"])]}
        checked = check_transcription(valid, ["그림1", "그림2"])
        self.assertEqual(checked[0]["choices"], ["그림1", "그림2"])

        # Validator rejects unknown ones (choice looks like a figure label but not in problem figures)
        bad = {"problems": [item(choices=["그림1", "그림3"], figures=["그림1", "그림2"])]}
        with self.assertRaises(ContractError):
            check_transcription(bad, ["그림1", "그림2", "그림3"])


FIVE = ("$1$", "$2$", "$3$", "$4$", "$5$")


class BoundaryRuleTests(unittest.TestCase):
    """Problem boundaries are checked without a model (QA 2026-11-09: 미적분 24번 read into 23번, 18번 as "1번")."""

    def test_two_points_marks_in_one_problem_are_two_problems_read_as_one(self):
        merged = item(text="$f(x)$의 값은? [2점]\n$g(x)$의 값은? [3점]", number="23", choices=FIVE)
        with self.assertRaisesRegex(ContractError, "invalid") as caught:
            check_transcription({"problems": [merged]})
        self.assertTrue(any("points mark" in d for d in caught.exception.details))

    def test_a_second_choice_run_in_the_text_is_rejected_only_beside_a_choices_list(self):
        leaked = "$f(1)$의 값은? [2점]\n① $1$ ② $2$ ③ $3$ ④ $4$ ⑤ $5$\n$g(2)$의 값은?"
        with self.assertRaises(ContractError):
            check_transcription({"problems": [item(text=leaked, choices=FIVE)]})
        # the same marks with no choices list are the problem's own choices left in its text
        self.assertEqual(len(check_transcription({"problems": [item(text=leaked.split("\n$g")[0], choices=())]})), 1)

    def test_numbers_must_rise_down_the_page(self):
        with self.assertRaises(ContractError):
            check_transcription({"problems": [item(number="17"), item(number="16")]})
        check_transcription({"problems": [item(number="20"), item(number="1")]})  # 서술형 starts over at 1
        with self.assertRaises(ContractError):
            check_transcription({"problems": [item(number="23"), item(number="23")]})

    def test_the_reading_must_have_exactly_the_numbers_the_text_layer_prints(self):
        expected = [{"number": "23", "choices": 5}, {"number": "24", "choices": 5}]
        with self.assertRaises(ContractError) as caught:
            check_transcription({"problems": [item(number="23", choices=FIVE)]}, expected=expected)
        self.assertIn("['23', '24']", " ".join(caught.exception.details))
        with self.assertRaises(ContractError):  # 18번 read as "1번"
            check_transcription({"problems": [item(number="1", choices=())]}, expected=[{"number": "18", "choices": 0}])
        both = {"problems": [item(number="23", choices=FIVE), item(number="24", choices=FIVE)]}
        self.assertEqual([p["number"] for p in check_transcription(both, expected=expected)], ["23", "24"])

    def test_the_choice_count_must_match_the_printed_choices(self):
        expected = [{"number": "5", "choices": 5}]
        with self.assertRaises(ContractError):
            check_transcription({"problems": [item(number="5", choices=FIVE[:4])]}, expected=expected)
        # one circled mark in the text layer may be a reference in the statement, not a choice list
        check_transcription({"problems": [item(number="5", choices=())]}, expected=[{"number": "5", "choices": 1}])

    def test_a_malformed_anchor_is_no_anchor(self):
        check_transcription({"problems": [item(number="2")]}, expected=[{"number": "x"}])

    def test_furniture_the_reader_copied_is_removed_without_a_repair_call(self):
        text = "$x^2=4$일 때 $x$의 값은? [3점]\n이 문제지에 관한 저작권은 한국교육과정평가원에 있습니다.\n- 3 -"
        self.assertEqual(check_transcription({"problems": [item(text=text)]})[0]["text"], "$x^2=4$일 때 $x$의 값은? [3점]")
        notice = "$a$의 값을 구하시오. [4점]\n* 확인 사항\n◦ 답안지의 해당란에 필요한 내용을 정확히 기입(표기)했는지 확인하시오."
        self.assertEqual(strip_furniture(notice), "$a$의 값을 구하시오. [4점]")
        self.assertEqual(strip_furniture("합은?\n12"), "합은?\n12")
        with self.assertRaises(ContractError):  # a footer alone is not a problem
            check_transcription({"problems": [item(text="이 문제지에 관한 저작권은 한국교육과정평가원에 있습니다.")]})

    def test_the_reader_is_told_the_anchors_and_asked_again_when_it_merges(self):
        expected = [{"number": "23", "choices": 5}, {"number": "24", "choices": 5}]
        merged = {"problems": [item(number="23", choices=FIVE)]}
        split = {"problems": [item(number="23", choices=FIVE), item(number="24", choices=FIVE)]}
        provider = ScriptedProvider(merged, split)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pipeline = HarnessPipeline(root / "inputs", provider, output_dir=root / "out")
            request = GenerationRequest(teacher_id="t1", domain_id="kr-middle-high1-v1", text="-", mode="replay",
                                        teacher_policy={"version": 1, "teacher_id": "t1", "rules": []})
            result = pipeline.transcribe_page(request, PNG, "image/png", None, expected=expected)
        self.assertEqual([p["number"] for p in result["problems"]], ["23", "24"], result)
        self.assertEqual(len(provider.specs), 2)
        self.assertIn("expected_problems", str(provider.specs[0].payload))


class ContentHintTests(unittest.TestCase):
    """A hint about one problem's wording asks once more but never loses the page (QA 2026-11-22)."""

    def test_a_hint_alone_is_asked_once_more_and_the_repair_reading_is_kept(self):
        # Given: a long problem whose question sentence the rule cannot see, read the same way twice
        unasked = item(text="다음 그래프는 비어있는 그릇에 시간당 일정한 양의 물을 부을 때 시간에 따른 물의 높이를 "
                            "나타낸 것이다. 그릇의 모양으로 가장 적절한 것을 골라 보자.", number="2")
        provider = ScriptedProvider({"problems": [item(number="1"), unasked]}, {"problems": [item(number="1"), unasked]})
        # When
        result, _ = run(provider)
        # Then: both problems are kept after the one repair call
        self.assertEqual(result["state"], "draft_ready", result)
        self.assertEqual(len(result["problems"]), 2)
        self.assertEqual(len(provider.specs), 2)
        self.assertIn("asks for nothing", str(provider.specs[1].payload))

    def test_a_broken_rule_beside_a_hint_still_fails_the_repair_reading(self):
        bad = {"problems": [item(text="$x^2=4일 때 그릇의 모양으로 알맞은 것을 골라 보자. 그래프는 시간에 따른 높이이다.")]}
        result, _ = run(ScriptedProvider(bad, bad))
        self.assertEqual(result["state"], "failed")

    def test_an_answer_key_the_text_layer_numbered_is_kept_empty(self):
        # Given: "1) ④" lines in the text layer anchor problems 1~3, and the page holds no problem
        expected = [{"number": str(n), "choices": 1} for n in (1, 2, 3)]
        provider = ScriptedProvider({"problems": []})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pipeline = HarnessPipeline(root / "inputs", provider, output_dir=root / "out")
            request = GenerationRequest(teacher_id="t1", domain_id="kr-middle-high1-v1", text="-", mode="replay",
                                        teacher_policy={"version": 1, "teacher_id": "t1", "rules": []})
            result = pipeline.transcribe_page(request, PNG, "image/png", None, expected=expected)
        # Then: an empty reading is the reader saying the page holds no problem, kept without a repair call, and the
        # reader is told the anchors never make a page of answers into problems
        self.assertEqual((result["state"], result["problems"]), ("draft_ready", []), result)
        self.assertEqual(len(provider.specs), 1)
        self.assertIn("a page of answers, solutions or a cover holds none", str(provider.specs[0].payload))

    def test_hints_reject_only_without_accept_hints(self):
        boxless = item(text="<보기>에서 옳은 것만을 있는 대로 고른 것은?", choices=("ㄱ", "ㄴ"))
        with self.assertRaises(ContractError):
            check_transcription({"problems": [boxless]})
        self.assertEqual(len(check_transcription({"problems": [boxless]}, accept_hints=True)), 1)

    def test_school_wording_is_not_a_hint(self):
        # 찾으시오 asks, and a <보기> of (가), (나) steps is a box with its items
        found = item(text="다음 중에서 그래프에 대한 설명으로 옳은 것을 찾으시오. 오븐에서 음식을 $x$분 동안 조리할 때 온도를 "
                          "$y$라 하자.")
        steps = item(text="<보기>의 두 가지 이동에 대하여 직선 $l$을 (가) → (나) 순으로 이동한 도형을 $l_1$이라 하자. "
                          "두 직선 사이의 거리는? <보기> (가) $x$축의 방향으로 $-2$만큼 평행이동한다. (나) 직선 $y=x$에 "
                          "대하여 대칭이동한다.", number="2")
        self.assertEqual(len(check_transcription({"problems": [found, steps]})), 2)


class ReadingRouteTests(unittest.TestCase):
    def test_a_page_is_read_by_sonnet_and_asked_again_one_effort_higher_when_the_checks_reject_it(self):
        from routing import ModelRouter
        router = ModelRouter("claude")
        first, repair = router.resolve("transcribe"), router.resolve("transcribe", repair=True)
        self.assertEqual((first.model, first.reasoning_effort), ("claude-sonnet-5-5", "medium"))
        self.assertEqual((repair.model, repair.reasoning_effort), ("claude-sonnet-5-5", "high"))


class MissingConditionTests(unittest.TestCase):
    def test_a_mention_with_nothing_after_it_is_a_skipped_box(self):
        from page_transcription import missing_condition
        self.assertTrue(missing_condition("이차함수 $f(x)$가 다음 조건을 만족시킬 때, $f(2)$의 값은? [4점]"))
        self.assertFalse(missing_condition("함수 $f(x)$가 다음 조건을 만족시킨다.\n(가) $f(0)=1$\n$f(2)$의 값은? [4점]"))
        self.assertFalse(missing_condition("모든 실수 $x$에 대하여 $f(x)>0$이다.\n다음 조건을 만족시킬 때, $f(2)$의 값은?"))
        self.assertFalse(missing_condition("$f(2)$의 값은? [3점]"))


if __name__ == "__main__":
    unittest.main()
