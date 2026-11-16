"""无AI迁移情境与本地校验测试。"""

import json
import tempfile
import unittest
from pathlib import Path

from src.convergent_training import ConvergentInputError
from src.divergent_training import TrainingInputError
from src.question_training import QuestionInputError
from src.transfer_training import (
    TransferScenarioLoadError,
    load_transfer_scenario,
    validate_transfer_concept,
    validate_transfer_logic,
    validate_transfer_question,
)


class TransferScenarioLoaderTest(unittest.TestCase):
    def test_candidate_scenario_is_loaded_and_marked(self) -> None:
        scenario = load_transfer_scenario()
        self.assertEqual(scenario.status, "pretest_candidate")
        self.assertEqual(
            scenario.expert_review_status, "pending_expert_review"
        )
        self.assertIn("候选", scenario.notes)
        self.assertGreaterEqual(scenario.minimum_steps, 3)
        self.assertLessEqual(scenario.maximum_steps, 10)

    def test_forbidden_answer_fields_are_rejected(self) -> None:
        data = {
            "id": "transfer_test",
            "title": "测试",
            "grade": "初中",
            "status": "pretest_candidate",
            "expert_review_status": "pending_expert_review",
            "phenomenon": "现象",
            "concept_task": "任务",
            "logic_chain_task": "任务",
            "logic_chain_instruction": "说明",
            "logic_chain_example_format": "条件A → 过程B → 变化C → 结果D",
            "minimum_steps": 3,
            "maximum_steps": 10,
            "question_task": "任务",
            "question_instruction": "说明",
            "estimated_minutes": 10,
            "notes": "候选",
            "reference_answer": "不允许",
        }
        with tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".json",
            encoding="utf-8",
            delete=False,
        ) as handle:
            json.dump(data, handle, ensure_ascii=False)
            path = Path(handle.name)
        try:
            with self.assertRaises(TransferScenarioLoadError):
                load_transfer_scenario(path)
        finally:
            path.unlink()

    def test_non_candidate_status_is_rejected(self) -> None:
        data = {
            "id": "transfer_test",
            "title": "测试",
            "grade": "初中",
            "status": "final",
            "expert_review_status": "approved",
            "phenomenon": "现象",
            "concept_task": "任务",
            "logic_chain_task": "任务",
            "logic_chain_instruction": "说明",
            "logic_chain_example_format": "条件A → 过程B → 变化C → 结果D",
            "minimum_steps": 3,
            "maximum_steps": 10,
            "question_task": "任务",
            "question_instruction": "说明",
            "estimated_minutes": 10,
            "notes": "测试",
        }
        with tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".json",
            encoding="utf-8",
            delete=False,
        ) as handle:
            json.dump(data, handle, ensure_ascii=False)
            path = Path(handle.name)
        try:
            with self.assertRaises(TransferScenarioLoadError):
                load_transfer_scenario(path)
        finally:
            path.unlink()


class TransferValidationTest(unittest.TestCase):
    def test_concept_validation(self) -> None:
        self.assertEqual(
            validate_transfer_concept("空气和水分"),
            "空气和水分",
        )
        with self.assertRaises(TrainingInputError):
            validate_transfer_concept("。")

    def test_logic_validation(self) -> None:
        parsed = validate_transfer_logic("铁钉接触水 → 发生反应 → 表面变色")
        self.assertEqual(parsed.step_count, 3)
        with self.assertRaises(ConvergentInputError):
            validate_transfer_logic("铁钉生锈")

    def test_question_validation(self) -> None:
        parsed = validate_transfer_question(
            "在不同湿度下，铁钉生锈速度是否不同？"
        )
        self.assertTrue(parsed.is_valid)
        with self.assertRaises(QuestionInputError):
            validate_transfer_question("生锈")


if __name__ == "__main__":
    unittest.main()
