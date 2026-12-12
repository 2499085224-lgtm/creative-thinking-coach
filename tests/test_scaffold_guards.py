"""反馈守卫测试：防泄露、防编造、格式约束。"""

from __future__ import annotations

import unittest

from src.scaffold.guards import (
    quote_in_text,
    squash,
    validate_feedback_text,
    validate_focus,
    validate_question,
)


class QuoteTest(unittest.TestCase):
    def test_whitespace_insensitive(self) -> None:
        self.assertTrue(quote_in_text("苹果 切开", "苹果切开后变黄"))
        self.assertTrue(quote_in_text("苹果切开", "苹果切开后变黄"))
        self.assertFalse(quote_in_text("苹果腐烂", "苹果切开后变黄"))

    def test_single_character_quote_rejected(self) -> None:
        self.assertFalse(quote_in_text("苹", "苹果切开后变黄"))

    def test_squash(self) -> None:
        self.assertEqual(squash(" 苹 果\n切开 "), "苹果切开")


class FocusTest(unittest.TestCase):
    def test_valid_focus(self) -> None:
        result = validate_focus("你写了两步，但中间的变化还没有说出来")
        self.assertTrue(result.ok)

    def test_focus_with_question_mark_rejected(self) -> None:
        result = validate_focus("这一步为什么没有说出来？")
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "focus_must_not_ask_question")

    def test_focus_with_chain_rejected(self) -> None:
        self.assertFalse(validate_focus("切开→氧化→变黄").ok)

    def test_focus_with_answer_rejected(self) -> None:
        self.assertFalse(validate_focus("正确答案是氧化反应").ok)

    def test_focus_too_long(self) -> None:
        self.assertFalse(validate_focus("很" * 80).ok)


class QuestionTest(unittest.TestCase):
    def test_valid_question(self) -> None:
        self.assertTrue(validate_question("果肉接触空气后，颜色变化和温度有关吗？").ok)

    def test_two_question_marks_rejected(self) -> None:
        self.assertFalse(validate_question("为什么会变黄？和氧气有关吗？").ok)

    def test_missing_mark_rejected(self) -> None:
        self.assertFalse(validate_question("这一步为什么发生了变化").ok)

    def test_too_short_rejected(self) -> None:
        self.assertFalse(validate_question("为什么？").ok)


class FeedbackTextTest(unittest.TestCase):
    def test_valid_text_with_quote(self) -> None:
        text = "你在「变黄」这里停住了。可以先想：这一步之前，果肉里发生了什么？"
        self.assertTrue(validate_feedback_text(text, evidence=("变黄",), require_evidence=True).ok)

    def test_missing_required_quote_rejected(self) -> None:
        text = "你先想一想这一步之前发生了什么变化。"
        result = validate_feedback_text(text, evidence=("变黄",), require_evidence=True)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "missing_student_evidence")

    def test_too_short_rejected(self) -> None:
        self.assertFalse(validate_feedback_text("再想想。").ok)

    def test_banned_answer_rejected(self) -> None:
        text = "你写的「变黄」很好。正确答案是氧化反应，把完整逻辑链补上。"
        self.assertFalse(validate_feedback_text(text, evidence=("变黄",)).ok)

    def test_too_many_arrows_rejected(self) -> None:
        text = "你写的链条是「切开」→「氧化」→「变黄」→「变褐」，可以再检查一下。"
        self.assertFalse(validate_feedback_text(text).ok)

    def test_too_many_questions_rejected(self) -> None:
        text = "你写的「变黄」很好。为什么？怎么办？再想想哪里可以补充？"
        self.assertFalse(validate_feedback_text(text, evidence=("变黄",)).ok)


if __name__ == "__main__":
    unittest.main()