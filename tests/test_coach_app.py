"""学生端 AppTest：欢迎页、演示入口、逻辑链节点编辑器与阶段校验。"""

from __future__ import annotations

import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[1] / "coach_app.py"


def _app() -> AppTest:
    return AppTest.from_file(str(APP), default_timeout=60)


def _demo_at_logic(nodes: list[str] | None = None) -> AppTest:
    at = _app()
    at.session_state["mode"] = "demo"
    at.session_state["stage"] = "training"
    at.session_state["training_run"] = "demo"
    at.session_state["demo_stage"] = 1
    at.session_state["chain_answer_logic_demo"] = {
        "nodes": nodes if nodes is not None else ["第一步", "第二步"], "mode": "nodes", "gen": 0,
    }
    return at


class WelcomePageTest(unittest.TestCase):
    def test_welcome_offers_entry_code_only(self) -> None:
        at = _app().run()
        self.assertFalse(at.exception)
        labels = [button.label for button in at.button]
        self.assertIn("进入实验", labels)
        self.assertNotIn("直接体验（约 8 分钟）", labels)
        self.assertTrue(any("参与者入口" in block.value for block in at.markdown))
        self.assertFalse(any("研究者控制台" in block.value for block in at.markdown))


class DemoFlowTest(unittest.TestCase):
    def test_demo_entry_shows_concept_stage(self) -> None:
        at = _app()
        at.session_state["mode"] = "demo"
        at.session_state["stage"] = "training"
        at.session_state["training_run"] = "demo"
        at.run()
        self.assertFalse(at.exception)
        self.assertTrue(any("概念发散" in block.value for block in at.markdown))
        self.assertTrue(any(area.label == "写下你的想法" for area in at.text_area))


class ChainEditorTest(unittest.TestCase):
    def test_seeded_nodes_render_with_preview(self) -> None:
        at = _demo_at_logic(["苹果切开后多酚接触氧气。", "多酚被酶氧化，果肉变褐。"]).run()
        self.assertFalse(at.exception)
        keys = [area.key for area in at.text_area if area.key.startswith("ln_")]
        self.assertEqual(keys, ["ln_answer_logic_demo_0_0", "ln_answer_logic_demo_0_1"])
        joined = " ".join(block.value for block in at.markdown)
        self.assertIn("规范化预览", joined)
        self.assertIn("↓", joined)

    def test_single_node_submit_is_blocked_with_explanation(self) -> None:
        at = _demo_at_logic(["只有一步，但写得比较长比较长比较长。"]).run()
        at.button(key="done_logic").click().run()
        self.assertFalse(at.exception)
        joined = " ".join(block.value for block in at.markdown)
        self.assertIn("至少", joined)
        self.assertTrue(any("逻辑链" in block.value for block in at.markdown))

    def test_text_mode_round_trip_keeps_order(self) -> None:
        at = _demo_at_logic(["甲步骤。", "乙步骤。"]).run()
        at.button(key="text_answer_logic_demo_0").click().run()
        self.assertFalse(at.exception)
        area = next(area for area in at.text_area if area.key.startswith("lt_"))
        self.assertEqual(area.value, "甲步骤。\n乙步骤。")


class QuestionStageTest(unittest.TestCase):
    def test_question_stage_uses_plain_textarea(self) -> None:
        at = _app()
        at.session_state["mode"] = "demo"
        at.session_state["stage"] = "training"
        at.session_state["training_run"] = "demo"
        at.session_state["demo_stage"] = 2
        at.run()
        self.assertFalse(at.exception)
        self.assertTrue(any(area.label == "写下你的想法" for area in at.text_area))
        self.assertTrue(at.button(key="done_question"))


if __name__ == "__main__":
    unittest.main()