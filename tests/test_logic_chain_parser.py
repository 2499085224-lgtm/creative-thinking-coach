"""本地逻辑链解析器的格式、边界与安全测试。"""

from unittest.mock import patch
import unittest

from src.logic_chain_parser import (
    MAX_LOGIC_CHAIN_CHARS,
    MAX_LOGIC_CHAIN_STEPS,
    SUPPORTED_ARROWS,
    LogicChainLink,
    LogicChainParseError,
    LogicChainStep,
    parse_logic_chain,
)


class LogicChainParserTest(unittest.TestCase):
    def test_all_supported_arrows_are_recognized(self) -> None:
        for arrow in SUPPORTED_ARROWS:
            with self.subTest(arrow=arrow):
                result = parse_logic_chain(f"原因{arrow}结果")

                self.assertEqual(result.step_texts, ("原因", "结果"))
                self.assertTrue(result.uses_explicit_arrows)
                self.assertTrue(result.has_explicit_arrow)
                self.assertEqual(result.explicit_arrow_count, 1)
                self.assertTrue(result.is_valid)
                self.assertEqual(result.status, "valid")

    def test_newlines_are_treated_as_steps(self) -> None:
        raw = "观察现象\n提出解释\r\n设计验证"
        result = parse_logic_chain(raw)

        self.assertEqual(
            result.step_texts,
            ("观察现象", "提出解释", "设计验证"),
        )
        self.assertEqual(result.raw, raw)
        self.assertEqual(result.raw_text, raw)
        self.assertEqual(
            result.steps,
            (
                LogicChainStep(index=0, text="观察现象"),
                LogicChainStep(index=1, text="提出解释"),
                LogicChainStep(index=2, text="设计验证"),
            ),
        )
        self.assertEqual(
            result.links,
            (
                LogicChainLink(from_index=0, to_index=1),
                LogicChainLink(from_index=1, to_index=2),
            ),
        )
        self.assertEqual(
            result.normalized_chain,
            "观察现象 → 提出解释 → 设计验证",
        )
        self.assertEqual(result.step_count, 3)
        self.assertEqual(result.link_count, 2)
        self.assertFalse(result.uses_explicit_arrows)
        self.assertFalse(result.has_explicit_arrows)
        self.assertFalse(result.has_explicit_arrow)
        self.assertEqual(result.explicit_arrow_count, 0)
        self.assertTrue(result.is_valid)

    def test_arrows_and_newlines_can_be_mixed(self) -> None:
        result = parse_logic_chain("条件改变 -> 现象变化\n继续观察⟶形成解释")

        self.assertEqual(
            result.step_texts,
            ("条件改变", "现象变化", "继续观察", "形成解释"),
        )
        self.assertTrue(result.uses_explicit_arrows)
        self.assertEqual(result.link_count, 3)
        self.assertEqual(result.explicit_arrow_count, 2)
        self.assertTrue(result.is_valid)

    def test_explicit_arrow_count_excludes_newlines(self) -> None:
        result = parse_logic_chain("A->B\nC=>D→E")

        self.assertEqual(result.explicit_arrow_count, 3)
        self.assertEqual(result.step_count, 5)

    def test_step_whitespace_is_cleaned_without_changing_content(self) -> None:
        result = parse_logic_chain("  条件   改变  →  结果\t出现  ")

        self.assertEqual(result.step_texts, ("条件 改变", "结果 出现"))
        self.assertTrue(result.is_valid)

    def test_sequential_numbered_lines_remove_structural_numbers(self) -> None:
        numbered_variants = (
            "1. 观察现象\n2. 提出解释\n3. 设计验证",
            "1、观察现象\n2、提出解释\n3、设计验证",
            "（1）观察现象\n（2）提出解释\n（3）设计验证",
            "0) 观察现象\n1) 提出解释\n2) 设计验证",
        )

        for raw in numbered_variants:
            with self.subTest(raw=raw):
                result = parse_logic_chain(raw)

                self.assertEqual(
                    result.step_texts,
                    ("观察现象", "提出解释", "设计验证"),
                )
                self.assertEqual(
                    tuple(step.index for step in result.steps),
                    (0, 1, 2),
                )
                self.assertFalse(result.uses_explicit_arrows)
                self.assertTrue(result.is_valid)

    def test_decimal_values_are_not_removed_as_line_numbers(self) -> None:
        result = parse_logic_chain("1.5倍浓度\n2.0倍浓度")

        self.assertEqual(
            result.step_texts,
            ("1.5倍浓度", "2.0倍浓度"),
        )

    def test_nonsequential_numbers_are_preserved_as_content(self) -> None:
        result = parse_logic_chain("1. 第一步\n3. 第三步")

        self.assertEqual(result.step_texts, ("1. 第一步", "3. 第三步"))

    def test_empty_and_non_text_input_have_clear_errors(self) -> None:
        for value in ("", "   \n\t", None, 123):
            with self.subTest(value=repr(value)):
                with self.assertRaises(LogicChainParseError):
                    parse_logic_chain(value)  # type: ignore[arg-type]

    def test_input_length_limit_is_enforced(self) -> None:
        accepted = parse_logic_chain("甲" * MAX_LOGIC_CHAIN_CHARS)

        self.assertEqual(accepted.step_count, 1)
        self.assertEqual(accepted.status, "warning")

        with self.assertRaisesRegex(
            LogicChainParseError,
            str(MAX_LOGIC_CHAIN_CHARS),
        ):
            parse_logic_chain("甲" * (MAX_LOGIC_CHAIN_CHARS + 1))

    def test_step_count_limit_is_enforced(self) -> None:
        maximum_chain = "→".join(
            f"步骤{index}" for index in range(MAX_LOGIC_CHAIN_STEPS)
        )
        result = parse_logic_chain(maximum_chain)

        self.assertEqual(result.step_count, MAX_LOGIC_CHAIN_STEPS)
        self.assertTrue(result.is_valid)

        over_limit_chain = "→".join(
            f"步骤{index}" for index in range(MAX_LOGIC_CHAIN_STEPS + 1)
        )
        with self.assertRaisesRegex(
            LogicChainParseError,
            str(MAX_LOGIC_CHAIN_STEPS),
        ):
            parse_logic_chain(over_limit_chain)

    def test_empty_steps_and_consecutive_arrows_return_warnings(self) -> None:
        result = parse_logic_chain("原因→→结果")

        self.assertEqual(result.step_texts, ("原因", "结果"))
        self.assertTrue(result.has_empty_steps)
        self.assertTrue(result.has_consecutive_arrows)
        self.assertFalse(result.is_valid)
        self.assertEqual(result.status, "warning")
        warning_text = "\n".join(result.warnings)
        self.assertIn("空步骤", warning_text)
        self.assertIn("连续箭头", warning_text)

    def test_blank_line_is_empty_step_but_not_consecutive_arrow(self) -> None:
        result = parse_logic_chain("原因\n\n结果")

        self.assertEqual(result.step_texts, ("原因", "结果"))
        self.assertTrue(result.has_empty_steps)
        self.assertFalse(result.has_consecutive_arrows)
        self.assertIn("空步骤", "\n".join(result.warnings))

    def test_leading_and_trailing_arrows_are_reported_as_empty_steps(
        self,
    ) -> None:
        result = parse_logic_chain("→原因→结果→")

        self.assertEqual(result.step_texts, ("原因", "结果"))
        self.assertTrue(result.has_empty_steps)
        self.assertFalse(result.is_valid)

    def test_arrow_only_input_returns_clear_empty_status(self) -> None:
        result = parse_logic_chain("→→")

        self.assertEqual(result.steps, ())
        self.assertEqual(result.links, ())
        self.assertEqual(result.status, "empty")
        self.assertTrue(result.has_consecutive_arrows)
        warning_text = "\n".join(result.warnings)
        self.assertIn("空步骤", warning_text)
        self.assertIn("至少需要两个", warning_text)

    def test_adjacent_duplicate_step_is_detected_without_false_cycle(
        self,
    ) -> None:
        result = parse_logic_chain("观察→解释→解释→验证")

        self.assertEqual(result.duplicate_steps, ("解释",))
        self.assertTrue(result.has_duplicate_steps)
        self.assertFalse(result.has_cycle)
        self.assertFalse(result.possible_cycle)
        self.assertFalse(result.is_valid)
        self.assertIn("重复步骤", "\n".join(result.warnings))
        self.assertEqual(result.parse_warnings, result.warnings)

    def test_a_to_b_to_a_cycle_is_detected(self) -> None:
        result = parse_logic_chain("A→B→A")

        self.assertEqual(result.duplicate_steps, ("A",))
        self.assertTrue(result.has_duplicate_steps)
        self.assertTrue(result.has_cycle)
        self.assertTrue(result.possible_cycle)
        self.assertFalse(result.is_valid)
        self.assertIn("循环", "\n".join(result.warnings))

    def test_return_to_any_earlier_step_is_detected_as_cycle(self) -> None:
        result = parse_logic_chain("A→B→C→B→D")

        self.assertEqual(result.duplicate_steps, ("B",))
        self.assertTrue(result.has_cycle)

    def test_duplicate_comparison_uses_unicode_and_whitespace_normalization(
        self,
    ) -> None:
        result = parse_logic_chain("步骤 A→步骤Ａ→结束")

        self.assertEqual(result.duplicate_steps, ("步骤 A",))
        self.assertFalse(result.has_cycle)

    def test_html_or_script_tags_are_rejected_without_execution(self) -> None:
        with patch("builtins.eval") as mocked_eval:
            with self.assertRaisesRegex(
                LogicChainParseError,
                "HTML或脚本",
            ):
                parse_logic_chain("<script>alert('test')</script>→结果")

        mocked_eval.assert_not_called()

    def test_code_like_text_is_never_evaluated(self) -> None:
        code_like_step = "__import__('os').system('dangerous-command')"

        with patch("builtins.eval") as mocked_eval:
            result = parse_logic_chain(f"{code_like_step}→普通结果")

        mocked_eval.assert_not_called()
        self.assertEqual(result.steps[0].index, 0)
        self.assertEqual(result.steps[0].text, code_like_step)
        self.assertTrue(result.is_valid)


if __name__ == "__main__":
    unittest.main()
