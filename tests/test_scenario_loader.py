"""科学情境文件加载与字段校验测试。"""

import json
from pathlib import Path
import tempfile
import unittest

from src.scenario_loader import (
    TrainingScenario,
    ScenarioLoadError,
    load_apple_browning_scenario,
    load_scenario,
)


def _valid_scenario_data() -> dict[str, object]:
    return {
        "id": "test_scenario_001",
        "title": "测试科学情境",
        "grade": "初中",
        "phenomenon": "这里是一段用于测试的科学现象。",
        "student_task": "请写出你联想到的科学概念。",
        "logic_chain_task": "请把你想到的内容组织成一条逻辑链。",
        "logic_chain_instruction": "沿箭头方向填写每一步之间的联系。",
        "logic_chain_example_format": "条件A → 过程B → 变化C → 结果D",
        "minimum_steps": 3,
        "maximum_steps": 10,
        "training_dimension": "divergent_thinking",
        "estimated_minutes": 8,
        "status": "prototype",
    }


class ScenarioLoaderTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_directory = tempfile.TemporaryDirectory()
        self.scenario_path = (
            Path(self.temp_directory.name) / "scenario.json"
        )

    def tearDown(self) -> None:
        self.temp_directory.cleanup()

    def _write_json(self, data: object) -> None:
        self.scenario_path.write_text(
            json.dumps(data, ensure_ascii=False),
            encoding="utf-8",
        )

    def test_apple_browning_scenario_loads_successfully(self) -> None:
        scenario = load_apple_browning_scenario()

        self.assertEqual(scenario.id, "apple_browning_001")
        self.assertEqual(scenario.title, "切开的苹果为什么会变色")
        self.assertEqual(scenario.grade, "初中")
        self.assertEqual(
            scenario.training_dimension,
            "divergent_thinking",
        )
        self.assertEqual(scenario.estimated_minutes, 8)
        self.assertEqual(scenario.minimum_steps, 3)
        self.assertEqual(scenario.maximum_steps, 10)
        self.assertEqual(
            scenario.logic_chain_example_format,
            "条件A → 过程B → 变化C → 结果D",
        )
        self.assertTrue(scenario.logic_chain_task)
        self.assertTrue(scenario.logic_chain_instruction)
        self.assertNotIn("answer", scenario.to_prompt_data())

    def test_missing_scenario_file_has_clear_error(self) -> None:
        missing_path = Path(self.temp_directory.name) / "missing.json"

        with self.assertRaisesRegex(ScenarioLoadError, "没有找到科学情境文件"):
            load_scenario(missing_path)

    def test_invalid_json_has_clear_error(self) -> None:
        self.scenario_path.write_text(
            '{"id": "broken"',
            encoding="utf-8",
        )

        with self.assertRaisesRegex(ScenarioLoadError, "格式不正确"):
            load_scenario(self.scenario_path)

    def test_top_level_value_must_be_json_object(self) -> None:
        self._write_json(["不是", "JSON对象"])

        with self.assertRaisesRegex(ScenarioLoadError, "JSON 对象"):
            load_scenario(self.scenario_path)

    def test_required_text_fields_are_validated(self) -> None:
        invalid_values = (
            ("缺少字段", None, True),
            ("空白字段", "   ", False),
            ("非文本字段", 123, False),
        )

        for label, value, should_remove in invalid_values:
            with self.subTest(label=label):
                data = _valid_scenario_data()
                if should_remove:
                    data.pop("title")
                else:
                    data["title"] = value
                self._write_json(data)

                with self.assertRaisesRegex(
                    ScenarioLoadError,
                    "title.*缺失或格式不正确",
                ):
                    load_scenario(self.scenario_path)

    def test_logic_chain_text_fields_are_strictly_validated(self) -> None:
        for field_name in (
            "logic_chain_task",
            "logic_chain_instruction",
            "logic_chain_example_format",
        ):
            for invalid_value in (None, "   ", 123):
                with self.subTest(
                    field_name=field_name,
                    invalid_value=invalid_value,
                ):
                    data = _valid_scenario_data()
                    data[field_name] = invalid_value
                    self._write_json(data)

                    with self.assertRaisesRegex(
                        ScenarioLoadError,
                        f"{field_name}.*缺失或格式不正确",
                    ):
                        load_scenario(self.scenario_path)

    def test_estimated_minutes_must_be_positive_integer(self) -> None:
        for invalid_value in (None, True, 0, -1, "8"):
            with self.subTest(invalid_value=invalid_value):
                data = _valid_scenario_data()
                data["estimated_minutes"] = invalid_value
                self._write_json(data)

                with self.assertRaisesRegex(
                    ScenarioLoadError,
                    "estimated_minutes.*格式不正确",
                ):
                    load_scenario(self.scenario_path)

    def test_training_dimension_must_match_module(self) -> None:
        data = _valid_scenario_data()
        data["training_dimension"] = "other_training"
        self._write_json(data)

        with self.assertRaisesRegex(ScenarioLoadError, "不属于概念联想训练"):
            load_scenario(self.scenario_path)

    def test_logic_chain_step_fields_must_be_positive_integers(self) -> None:
        for field_name in ("minimum_steps", "maximum_steps"):
            for invalid_value in (None, True, 0, -1, "3"):
                with self.subTest(
                    field_name=field_name,
                    invalid_value=invalid_value,
                ):
                    data = _valid_scenario_data()
                    data[field_name] = invalid_value
                    self._write_json(data)

                    with self.assertRaisesRegex(
                        ScenarioLoadError,
                        f"{field_name}.*格式不正确",
                    ):
                        load_scenario(self.scenario_path)

    def test_logic_chain_step_range_is_bounded(self) -> None:
        invalid_ranges = (
            (2, 10, "minimum_steps.*不得小于 3"),
            (3, 11, "maximum_steps.*不得大于 10"),
            (8, 7, "minimum_steps.*不得大于.*maximum_steps"),
        )

        for minimum_steps, maximum_steps, error_pattern in invalid_ranges:
            with self.subTest(
                minimum_steps=minimum_steps,
                maximum_steps=maximum_steps,
            ):
                data = _valid_scenario_data()
                data["minimum_steps"] = minimum_steps
                data["maximum_steps"] = maximum_steps
                self._write_json(data)

                with self.assertRaisesRegex(
                    ScenarioLoadError,
                    error_pattern,
                ):
                    load_scenario(self.scenario_path)

    def test_first_stage_constructor_remains_compatible(self) -> None:
        scenario = TrainingScenario(
            id="legacy_001",
            title="第一关测试情境",
            grade="初中",
            phenomenon="用于兼容性测试的现象。",
            student_task="请写出联想到的科学概念。",
            training_dimension="divergent_thinking",
            estimated_minutes=8,
            status="prototype",
        )

        self.assertEqual(scenario.minimum_steps, 3)
        self.assertEqual(scenario.maximum_steps, 10)
        self.assertEqual(
            scenario.logic_chain_example_format,
            "条件A → 过程B → 变化C → 结果D",
        )

    def test_logic_chain_example_must_remain_format_only(self) -> None:
        data = _valid_scenario_data()
        data["logic_chain_example_format"] = (
            "某个具体条件 → 某个具体过程 → 某个具体结果"
        )
        self._write_json(data)

        with self.assertRaisesRegex(
            ScenarioLoadError,
            "logic_chain_example_format.*纯格式示例",
        ):
            load_scenario(self.scenario_path)

    def test_reference_answer_or_hidden_chain_fields_are_rejected(self) -> None:
        for field_name in ("reference_answer", "teacher_hidden_chain"):
            with self.subTest(field_name=field_name):
                data = _valid_scenario_data()
                data[field_name] = "不应出现在学生训练情境中的内容"
                self._write_json(data)

                with self.assertRaisesRegex(
                    ScenarioLoadError,
                    "不得包含参考答案或教师隐藏逻辑链字段",
                ):
                    load_scenario(self.scenario_path)


if __name__ == "__main__":
    unittest.main()
