"""本地困难检测器测试：覆盖九类困难的典型作答。"""

from __future__ import annotations

import unittest

from src.scaffold.detectors import analyze_question, detect, extract_concepts, parse_chain


def codes(text: str, module: str) -> list[str]:
    return [finding.code for finding in detect(module, text).findings]


class ConceptDetectorTest(unittest.TestCase):
    def test_everyday_description_triggers_d1_1(self) -> None:
        result = codes("苹果切开后变黄了，看起来很漂亮，味道也怪怪的", "concept")
        self.assertIn("D1-1", result)

    def test_single_idea_triggers_d1_3(self) -> None:
        self.assertIn("D1-3", codes("变黄", "concept"))

    def test_three_diverse_concepts_no_finding(self) -> None:
        result = extract_concepts("氧化反应，酶，颜色变化")
        self.assertEqual(result.concept_count, 3)
        self.assertEqual(codes("氧化反应，酶，颜色变化", "concept"), [])

    def test_single_char_science_term_kept(self) -> None:
        result = extract_concepts("酶，氧气，温度，水分")
        self.assertIn("酶", result.concepts)
        self.assertEqual(result.concept_count, 4)

    def test_same_theme_concepts_trigger_d1_2(self) -> None:
        result = codes("氧气，温度，水分", "concept")
        self.assertIn("D1-2", result)

    def test_extraction_keeps_original_words(self) -> None:
        result = extract_concepts("1. 温度，2. 湿度")
        self.assertEqual(result.concepts, ("温度", "湿度"))

    def test_space_separated_list_is_split(self) -> None:
        result = extract_concepts("氧气 温度 水分 氧化 颜色变化")
        self.assertEqual(result.concept_count, 5)
        self.assertEqual(codes("氧气 温度 水分 氧化 颜色变化", "concept"), [])


class ChainDetectorTest(unittest.TestCase):
    def test_two_nodes_trigger_d2_1(self) -> None:
        self.assertIn("D2-1", codes("苹果切开 → 变黄", "logic"))

    def test_arrow_jump_triggers_d2_2(self) -> None:
        result = parse_chain("苹果切开 → 变黄 → 不好吃")
        self.assertTrue(result.jumps)
        self.assertIn("D2-2", codes("苹果切开 → 变黄 → 不好吃", "logic"))

    def test_natural_prose_not_flagged_as_jump(self) -> None:
        result = parse_chain("刀切开了果肉，空气进去了，颜色就变了")
        self.assertEqual(result.step_count, 3)
        self.assertEqual(result.jumps, ())
        self.assertIn("D2-3", codes("刀切开了果肉，空气进去了，颜色就变了", "logic"))

    def test_mechanism_suppresses_d2_3(self) -> None:
        result = parse_chain("刀切开了果肉 → 空气中的氧气进入 → 氧化反应 → 颜色变深")
        self.assertTrue(result.has_mechanism)
        self.assertNotIn("D2-3", [f.code for f in detect("logic", "刀切开了果肉 → 空气中的氧气进入 → 氧化反应 → 颜色变深").findings])

    def test_cycle_detected(self) -> None:
        result = parse_chain("苹果切开 → 接触空气 → 氧化 → 变黄 → 氧化")
        self.assertEqual(result.cycle, "氧化")
        self.assertIn("D2-2", codes("苹果切开 → 接触空气 → 氧化 → 变黄 → 氧化", "logic"))

    def test_explicit_steps(self) -> None:
        result = parse_chain("", steps=["切开", "氧化", "变色"])
        self.assertEqual(result.step_count, 3)
        self.assertTrue(result.explicit_links)

    def test_multiline_chain_uses_one_node_per_line(self) -> None:
        text = "苹果切开后多酚接触氧气。\n多酚被酶氧化成醌。\n醌聚合后变成褐色。\n低温减慢酶的反应。"
        result = parse_chain(text)
        self.assertEqual(result.step_count, 4)
        self.assertTrue(result.explicit_links)
        self.assertNotIn("D2-1", [f.code for f in detect("logic", text).findings])


class QuestionDetectorTest(unittest.TestCase):
    def test_why_without_variables_triggers_d3_1(self) -> None:
        self.assertIn("D3-1", codes("为什么苹果会变色？", "question"))

    def test_embedded_why_triggers_d3_1(self) -> None:
        result = codes("苹果切开以后，为什么颜色会慢慢变褐色呢？", "question")
        self.assertIn("D3-1", result)

    def test_value_judgment_triggers_d3_2(self) -> None:
        self.assertIn("D3-2", codes("苹果变色好不好吃？", "question"))

    def test_direct_relationship_triggers_d3_3(self) -> None:
        self.assertIn("D3-3", codes("温度越高，苹果变黄越快吗？", "question"))

    def test_not_a_question_has_no_finding(self) -> None:
        self.assertEqual(codes("我想研究苹果变色", "question"), [])

    def test_variable_extraction(self) -> None:
        result = analyze_question("温度越高，苹果变黄越快吗？")
        self.assertIn("温度", result.variables)
        self.assertTrue(result.is_question)


class DetectDispatchTest(unittest.TestCase):
    def test_unknown_module_raises(self) -> None:
        with self.assertRaises(ValueError):
            detect("transfer", "任意内容")

    def test_empty_text_returns_no_finding(self) -> None:
        self.assertEqual(detect("concept", "").findings, ())


if __name__ == "__main__":
    unittest.main()