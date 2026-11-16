"""研究日志固定分类的单元测试。"""

import unittest
from types import SimpleNamespace

from src.research_log import (
    DIFFICULTY_TYPES,
    HINT_TYPES,
    difficulty_type_for_analysis,
    hint_type_for_module,
)


class HintTypeTest(unittest.TestCase):
    def test_module_hint_types_are_fixed(self) -> None:
        self.assertEqual(
            hint_type_for_module("divergent"), "concept_expansion"
        )
        self.assertEqual(hint_type_for_module("logic"), "link_check")
        self.assertEqual(
            hint_type_for_module("question"), "question_refinement"
        )
        self.assertEqual(hint_type_for_module("unknown_module"), "unknown")
        self.assertIn(hint_type_for_module("divergent"), HINT_TYPES)


class DifficultyTypeTest(unittest.TestCase):
    def test_divergent_difficulty(self) -> None:
        normal = SimpleNamespace(used_fallback=False)
        fallback = SimpleNamespace(used_fallback=True)
        self.assertEqual(
            difficulty_type_for_analysis("divergent", normal),
            "concept_extension",
        )
        self.assertEqual(
            difficulty_type_for_analysis("divergent", fallback),
            "unknown",
        )

    def test_logic_difficulty_uses_focus_review_status(self) -> None:
        focus = SimpleNamespace(from_index=1, to_index=2)
        analysis = SimpleNamespace(
            focus_link=focus,
            link_reviews=(
                SimpleNamespace(
                    from_index=1,
                    to_index=2,
                    status="reversed",
                ),
            ),
        )
        self.assertEqual(
            difficulty_type_for_analysis("logic", analysis),
            "link_reversed",
        )
        self.assertEqual(
            difficulty_type_for_analysis(
                "logic",
                SimpleNamespace(focus_link=None, link_reviews=()),
            ),
            "unknown",
        )

    def test_question_difficulty_uses_fixed_focus_dimension(self) -> None:
        self.assertEqual(
            difficulty_type_for_analysis(
                "question",
                SimpleNamespace(focus_dimension="testability"),
            ),
            "testability",
        )
        self.assertEqual(
            difficulty_type_for_analysis(
                "question",
                SimpleNamespace(focus_dimension="model_generated_label"),
            ),
            "unknown",
        )

    def test_unknown_module_is_unknown(self) -> None:
        self.assertEqual(
            difficulty_type_for_analysis("unknown", SimpleNamespace()),
            "unknown",
        )
        self.assertIn("unknown", DIFFICULTY_TYPES)


if __name__ == "__main__":
    unittest.main()
