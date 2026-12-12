"""智能支架：困难编码与层级文案的单元测试。"""

from __future__ import annotations

import unittest

from src.scaffold.difficulties import (
    DIFFICULTIES,
    MAX_SCAFFOLD_LEVEL,
    difficulties_for,
    difficulty,
    is_valid_code,
    level_label,
)
from src.scaffold.library import FRAMES, frame_for


class DifficultyCatalogueTest(unittest.TestCase):
    def test_exactly_nine_difficulties(self) -> None:
        self.assertEqual(len(DIFFICULTIES), 9)
        self.assertEqual(set(DIFFICULTIES), {
            "D1-1", "D1-2", "D1-3",
            "D2-1", "D2-2", "D2-3",
            "D3-1", "D3-2", "D3-3",
        })

    def test_each_module_has_three(self) -> None:
        for module in ("concept", "logic", "question"):
            self.assertEqual(len(difficulties_for(module)), 3)

    def test_every_difficulty_has_three_level_intents(self) -> None:
        for code, item in DIFFICULTIES.items():
            self.assertEqual(len(item.level_intents), 3, code)
            for index, intent in enumerate(item.level_intents, start=1):
                self.assertTrue(intent.strip(), f"{code} L{index} 文案为空")

    def test_priority_order_within_logic(self) -> None:
        self.assertGreater(difficulty("D2-2").priority, difficulty("D2-1").priority)
        self.assertGreater(difficulty("D2-1").priority, difficulty("D2-3").priority)

    def test_question_specific_beats_generic(self) -> None:
        self.assertGreater(difficulty("D3-1").priority, difficulty("D3-2").priority)

    def test_code_validation(self) -> None:
        self.assertTrue(is_valid_code("D1-1"))
        self.assertTrue(is_valid_code("NONE"))
        self.assertFalse(is_valid_code("D4-1"))
        self.assertFalse(is_valid_code("D1-1", "logic"))
        self.assertTrue(is_valid_code("D2-1", "logic"))

    def test_level_labels(self) -> None:
        self.assertTrue(level_label(1).startswith("Level 1"))
        self.assertTrue(level_label(MAX_SCAFFOLD_LEVEL).startswith("Level 3"))


class FeedbackFrameTest(unittest.TestCase):
    def test_all_codes_have_all_levels(self) -> None:
        for code in DIFFICULTIES:
            for level in (1, 2, 3):
                frame = frame_for(code, level)
                self.assertEqual(frame.code, code)
                self.assertEqual(frame.level, level)
                self.assertTrue(frame.lead.strip())

    def test_unknown_level_rejected(self) -> None:
        with self.assertRaises(ValueError):
            frame_for("D1-1", 0)
        with self.assertRaises(ValueError):
            frame_for("D1-1", 4)

    def test_frames_contain_no_full_answer_wording(self) -> None:
        for (code, level), frame in FRAMES.items():
            text = " ".join([frame.lead, frame.probe, frame.frame, frame.closing])
            self.assertNotIn("正确答案", text, f"{code} L{level}")
            self.assertNotIn("标准答案", text, f"{code} L{level}")


if __name__ == "__main__":
    unittest.main()