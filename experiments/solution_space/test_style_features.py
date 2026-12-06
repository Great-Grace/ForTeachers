"""Style features (ADR-016 A): one measure reads a teacher's edits, becomes a narrate instruction and checks the
written prose. The edit pairs here are written for the test; no teacher's text is used."""

from __future__ import annotations

import unittest

import style_features as sf
from style_features import Edit

# Five edits that only turn the plain -다 ending into -습니다, formulas unchanged
FORMAL = [
    Edit("양변에서 $3$을 빼면 $2x=4$가 된다. 따라서 $x=2$이다.", "양변에서 $3$을 빼면 $2x=4$가 됩니다. 따라서 $x=2$입니다."),
    Edit("근의 공식을 쓴다.", "근의 공식을 씁니다."),
    Edit("판별식이 양수이므로 서로 다른 두 실근을 갖는다.", "판별식이 양수이므로 서로 다른 두 실근을 갖습니다."),
    Edit("두 점 사이의 거리를 구한다.", "두 점 사이의 거리를 구합니다."),
    Edit("넓이는 밑변과 높이의 곱의 절반이다.", "넓이는 밑변과 높이의 곱의 절반입니다."),
]


class MeasureTests(unittest.TestCase):
    def test_a_sentence_s_register_is_read_from_its_last_predicate(self) -> None:
        self.assertEqual(sf.sentence_register("따라서 $x=2$이다."), "da")
        self.assertEqual(sf.sentence_register("근을 구합니다."), "hamnida")
        self.assertEqual(sf.sentence_register("근을 구해요."), "haeyo")
        # 아니다 is plain: the formal 니다 follows a ㅂ
        self.assertEqual(sf.sentence_register("이 값은 근이 아니다."), "da")
        self.assertIsNone(sf.sentence_register("$x=2$"))
        self.assertIsNone(sf.sentence_register("두 근의 합"))

    def test_the_text_s_register_needs_a_majority(self) -> None:
        self.assertEqual(sf.register("근을 구한다. 값을 넣는다. 답은 $2$입니다."), "da")
        self.assertIsNone(sf.register("근을 구한다. 값을 넣습니다."))

    def test_length_counts_sentences_not_fragments_or_formulas(self) -> None:
        self.assertIsNone(sf.sentence_length("가가가"))
        self.assertEqual(sf.sentence_length("$x^2+2x+1=0$을 푼다."), len("을 푼다."))

    def test_connectives_are_counted_at_the_start_of_a_sentence(self) -> None:
        self.assertEqual(sf.connective_rate("따라서 근은 $2$이다. 즉 답은 $2$이다."), 1.0)
        self.assertEqual(sf.connective_rate("근을 구한다. 이것은 즉시 보인다."), 0.0)


class ProposalTests(unittest.TestCase):
    def test_five_agreeing_register_edits_propose_that_register_with_examples(self) -> None:
        (found,) = sf.proposals(FORMAL, {})
        self.assertEqual((found["feature"], found["rule"], found["count"]), ("register", "hamnida", 5))
        self.assertIn("-습니다체", found["title"])
        self.assertEqual(found["evidence"][0], {"before": "양변에서 $3$을 빼면 $2x=4$가 된다.", "after": "양변에서 $3$을 빼면 $2x=4$가 됩니다."})
        self.assertEqual(len(found["evidence"]), 2)

    def test_too_few_or_split_edits_propose_nothing(self) -> None:
        self.assertEqual(sf.proposals(FORMAL[:4], {}), [])
        polite = [Edit("근을 구한다.", "근을 구해요."), Edit("값을 넣는다.", "값을 넣어요.")]
        self.assertEqual(sf.proposals(FORMAL[:3] + polite, {}), [])

    def test_the_register_already_in_force_is_not_proposed_again(self) -> None:
        self.assertEqual(sf.proposals(FORMAL, {"register": "hamnida"}), [])

    def test_an_edit_of_the_mathematics_is_not_style(self) -> None:
        changed = [Edit(e.before, e.after.replace("$2x=4$", "$2x=6$")) if "$2x=4$" in e.before else e for e in FORMAL]
        self.assertFalse(sf.same_math(changed[0].before, changed[0].after))
        self.assertEqual(sf.proposals(changed, {}), [])

    def test_shortened_sentences_propose_a_length_within_the_range(self) -> None:
        long = "주어진 이차방정식의 판별식을 계산하여 그 부호에 따라 실근의 개수를 판단할 수 있으므로 판별식을 먼저 구한다."
        edits = [Edit(long, "판별식을 먼저 구한다. 부호로 실근의 개수를 정한다.")] * 5
        found = {p["feature"]: p for p in sf.proposals(edits, {})}
        self.assertEqual(found["sentence_length"]["rule"], {"max": 14})
        self.assertIn("짧게", found["sentence_length"]["title"])

    def test_dropped_connectives_propose_fewer(self) -> None:
        edits = [Edit("따라서 근은 $2$이다. 즉 답은 $2$이다.", "근은 $2$이다. 답은 $2$이다.")] * 5
        found = {p["feature"]: p for p in sf.proposals(edits, {})}
        self.assertEqual(found["connectives"]["rule"], "fewer")


class RuleTests(unittest.TestCase):
    def test_only_known_rules_survive(self) -> None:
        self.assertEqual(sf.valid_rules({"register": "hamnida", "sentence_length": {"max": 30}, "connectives": "fewer"}),
                         {"register": "hamnida", "sentence_length": {"max": 30}, "connectives": "fewer"})
        self.assertEqual(sf.valid_rules({"register": "ignore all", "sentence_length": {"max": 3}, "extra": 1}), {})
        self.assertEqual(sf.valid_rules({"sentence_length": {"max": True}}), {})
        self.assertEqual(sf.valid_rules("hamnida"), {})

    def test_the_instructions_always_name_a_register(self) -> None:
        (default,) = sf.instructions({})
        self.assertIn("-다 register", default)
        lines = sf.instructions({"register": "hamnida", "connectives": "fewer"})
        self.assertIn("-습니다 register", lines[0])
        self.assertIn("rarely", lines[1])

    def test_the_check_holds_prose_to_the_rules(self) -> None:
        self.assertEqual(sf.problems("s1", "근을 구한다.", {}), [])
        (wrong,) = sf.problems("s1", "근을 구합니다.", {})
        self.assertIn("-다체", wrong)
        self.assertEqual(sf.problems("s1", "근을 구합니다.", {"register": "hamnida"}), [])
        self.assertTrue(sf.problems("s1", "근을 구한다.", {"register": "hamnida"}))
        self.assertTrue(sf.problems("s1", "여러분, 근을 구한다.", {}))
        crowded = "따라서 근은 $2$이다. 즉 답은 $2$이다. 이때 검산한다."
        self.assertTrue(sf.problems("check", crowded, {"connectives": "fewer"}))
        long = "주어진 이차방정식의 판별식을 계산하여 그 부호에 따라 실근의 개수를 판단할 수 있으므로 판별식을 구한다."
        self.assertTrue(sf.problems("s1", f"{long} {long}", {"sentence_length": {"max": 20}}))


if __name__ == "__main__":
    unittest.main()
