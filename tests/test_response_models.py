"""DeepSeek 结构化反馈模型的白名单与边界校验测试。"""

import unittest

from src.response_models import (
    MAX_FEEDBACK_CHARS,
    MAX_HINT_CHARS,
    MAX_LIST_ITEM_CHARS,
    MAX_LIST_ITEMS,
    InitialAnalysis,
    ResponseValidationError,
    RevisionAnalysis,
)


def _valid_initial_data() -> dict[str, object]:
    return {
        "analysis_type": "initial",
        "is_answer_valid": True,
        "mentioned_concepts": ["空气", "颜色变化"],
        "identified_perspectives": ["现象角度"],
        "strength": "你已经写出了与现象有关的联想。",
        "growth_point": "可以尝试换一个角度继续思考。",
        "hint_level": 1,
        "hint": "还能从一个不同的角度继续联想吗？",
        "encouragement": "继续保留自己的观察。",
        "needs_revision": True,
    }


def _valid_revision_data() -> dict[str, object]:
    return {
        "analysis_type": "revision",
        "is_answer_valid": True,
        "newly_added_content": ["放置时间"],
        "newly_added_perspectives": ["时间角度"],
        "change_summary": "修改后增加了对放置时间的思考。",
        "remaining_growth_point": "还可以继续比较不同条件。",
        "encouragement": "这次修改让联想更丰富了。",
        "training_completed": True,
    }


class InitialAnalysisTest(unittest.TestCase):
    def test_normal_initial_response_is_accepted(self) -> None:
        analysis = InitialAnalysis.from_mapping(_valid_initial_data())

        self.assertEqual(analysis.analysis_type, "initial")
        self.assertTrue(analysis.is_answer_valid)
        self.assertEqual(
            analysis.mentioned_concepts,
            ("空气", "颜色变化"),
        )
        self.assertEqual(analysis.hint_level, 1)
        self.assertTrue(analysis.needs_revision)

    def test_extra_initial_fields_are_ignored(self) -> None:
        data = _valid_initial_data()
        data["internal_note"] = "不应进入结果对象"

        analysis = InitialAnalysis.from_mapping(data)

        self.assertFalse(hasattr(analysis, "internal_note"))
        self.assertEqual(
            analysis,
            InitialAnalysis.from_mapping(_valid_initial_data()),
        )

    def test_missing_initial_field_is_rejected(self) -> None:
        data = _valid_initial_data()
        data.pop("strength")

        with self.assertRaisesRegex(ResponseValidationError, "strength"):
            InitialAnalysis.from_mapping(data)

    def test_wrong_initial_field_types_are_rejected(self) -> None:
        cases = (
            ("布尔值不能用数字代替", "is_answer_valid", 1),
            ("hint_level不能是布尔值", "hint_level", True),
            ("列表不能用文本代替", "mentioned_concepts", "空气"),
            ("列表成员必须是文本", "identified_perspectives", [1]),
        )

        for label, field_name, invalid_value in cases:
            with self.subTest(label=label):
                data = _valid_initial_data()
                data[field_name] = invalid_value

                with self.assertRaises(ResponseValidationError):
                    InitialAnalysis.from_mapping(data)

    def test_initial_length_limits_are_enforced(self) -> None:
        cases = (
            (
                "列表项目过多",
                "mentioned_concepts",
                [f"概念{index}" for index in range(MAX_LIST_ITEMS + 1)],
            ),
            (
                "列表文本过长",
                "mentioned_concepts",
                ["概" * (MAX_LIST_ITEM_CHARS + 1)],
            ),
            (
                "反馈文本过长",
                "strength",
                "长" * (MAX_FEEDBACK_CHARS + 1),
            ),
            (
                "提示文本过长",
                "hint",
                "长" * (MAX_HINT_CHARS + 1),
            ),
        )

        for label, field_name, invalid_value in cases:
            with self.subTest(label=label):
                data = _valid_initial_data()
                data[field_name] = invalid_value

                with self.assertRaises(ResponseValidationError):
                    InitialAnalysis.from_mapping(data)


class RevisionAnalysisTest(unittest.TestCase):
    def test_normal_revision_response_is_accepted(self) -> None:
        analysis = RevisionAnalysis.from_mapping(_valid_revision_data())

        self.assertEqual(analysis.analysis_type, "revision")
        self.assertTrue(analysis.is_answer_valid)
        self.assertEqual(
            analysis.newly_added_content,
            ("放置时间",),
        )
        self.assertEqual(
            analysis.newly_added_perspectives,
            ("时间角度",),
        )
        self.assertTrue(analysis.training_completed)

    def test_extra_revision_fields_are_ignored(self) -> None:
        data = _valid_revision_data()
        data["score"] = 100

        analysis = RevisionAnalysis.from_mapping(data)

        self.assertFalse(hasattr(analysis, "score"))
        self.assertEqual(
            analysis,
            RevisionAnalysis.from_mapping(_valid_revision_data()),
        )

    def test_missing_revision_field_is_rejected(self) -> None:
        data = _valid_revision_data()
        data.pop("change_summary")

        with self.assertRaisesRegex(
            ResponseValidationError,
            "change_summary",
        ):
            RevisionAnalysis.from_mapping(data)

    def test_wrong_revision_field_types_are_rejected(self) -> None:
        cases = (
            ("布尔值不能用数字代替", "training_completed", 1),
            ("列表不能用元组代替", "newly_added_content", ("时间",)),
            ("列表成员必须是文本", "newly_added_perspectives", [False]),
            ("文本字段不能用数字代替", "change_summary", 123),
        )

        for label, field_name, invalid_value in cases:
            with self.subTest(label=label):
                data = _valid_revision_data()
                data[field_name] = invalid_value

                with self.assertRaises(ResponseValidationError):
                    RevisionAnalysis.from_mapping(data)

    def test_revision_length_limits_are_enforced(self) -> None:
        cases = (
            (
                "列表项目过多",
                "newly_added_content",
                [f"内容{index}" for index in range(MAX_LIST_ITEMS + 1)],
            ),
            (
                "列表文本过长",
                "newly_added_perspectives",
                ["角" * (MAX_LIST_ITEM_CHARS + 1)],
            ),
            (
                "反馈文本过长",
                "remaining_growth_point",
                "长" * (MAX_FEEDBACK_CHARS + 1),
            ),
        )

        for label, field_name, invalid_value in cases:
            with self.subTest(label=label):
                data = _valid_revision_data()
                data[field_name] = invalid_value

                with self.assertRaises(ResponseValidationError):
                    RevisionAnalysis.from_mapping(data)


if __name__ == "__main__":
    unittest.main()
