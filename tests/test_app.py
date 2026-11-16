"""Streamlit 首页、API连接与概念联想流程的无网络交互测试。"""

import os
from pathlib import Path
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from src.convergent_training import FALLBACK_HINT
from src.deepseek_client import DeepSeekConnectionError
from src.question_parser import parse_question
from src.response_models import (
    InitialAnalysis,
    LogicChainFocusLink,
    LogicChainImprovedLink,
    LogicChainInitialAnalysis,
    LogicChainLinkReview,
    LogicChainRevisionAnalysis,
    QuestionInitialAnalysis,
    RevisionAnalysis,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _safe_environment(*, configured: bool) -> dict[str, str]:
    return {
        "DEEPSEEK_API_KEY": (
            "unit-test-placeholder"
            if configured
            else "请在这里填写你的API密钥"
        ),
        "DEEPSEEK_BASE_URL": "https://api.deepseek.com",
        "DEEPSEEK_MODEL": "deepseek-v4-flash",
        "PREVIEW_MODE": "false",
        "PERSIST_TRAINING_DATA": "true",
        "RESEARCHER_EXPORT_ENABLED": "false",
    }


def _initial_analysis() -> InitialAnalysis:
    return InitialAnalysis(
        analysis_type="initial",
        is_answer_valid=True,
        mentioned_concepts=("空气", "颜色变化"),
        identified_perspectives=("现象角度",),
        strength="你从现象中写出了不止一个联想。",
        growth_point="还可以尝试换一个思考角度。",
        hint_level=1,
        hint="还能从另一个角度建立联系吗？",
        encouragement="继续保留自己的想法。",
        needs_revision=True,
    )


def _revision_analysis() -> RevisionAnalysis:
    return RevisionAnalysis(
        analysis_type="revision",
        is_answer_valid=True,
        newly_added_content=("放置时间", "保存环境"),
        newly_added_perspectives=("时间角度", "环境角度"),
        change_summary="修改后新增了放置时间和保存环境。",
        remaining_growth_point="以后还可以继续尝试建立更多联系。",
        encouragement="你完成了一次认真修改。",
        training_completed=True,
    )


def _logic_initial_analysis() -> LogicChainInitialAnalysis:
    return LogicChainInitialAnalysis(
        analysis_type="logic_chain_initial",
        is_answer_valid=True,
        chain_status="partial",
        step_count=3,
        overall_observation="本地解析识别出3个步骤和2个相邻连接。",
        link_reviews=(
            LogicChainLinkReview(
                from_index=1,
                to_index=2,
                status="unclear",
                comment="这两个相邻步骤的联系还可以说明得更清楚。",
            ),
        ),
        strength="你已经尝试按顺序组织3个步骤。",
        focus_link=LogicChainFocusLink(1, 2),
        growth_point="本轮先把这一处相邻连接说明得更清楚。",
        hint_level=1,
        hint=FALLBACK_HINT,
        needs_revision=True,
    )


def _logic_revision_analysis() -> LogicChainRevisionAnalysis:
    return LogicChainRevisionAnalysis(
        analysis_type="logic_chain_revision",
        is_answer_valid=True,
        initial_step_count=3,
        revised_step_count=4,
        added_steps=("接触外部环境",),
        removed_or_changed_steps=(),
        improved_links=(
            LogicChainImprovedLink(
                from_index=0,
                to_index=1,
                comment="这两个相邻步骤在修改后形成了新的衔接位置。",
            ),
        ),
        change_summary="步骤数从3个变为4个；新增了1个步骤。",
        remaining_growth_point="还可以选一个箭头说明前后联系。",
        encouragement="你完成了一次认真调整。",
        training_completed=True,
    )


class HomePageTest(unittest.TestCase):
    def setUp(self) -> None:
        from src import config as config_module
        config_module._SECRETS_CACHE = None

    def _create_app(self) -> AppTest:
        return AppTest.from_file(
            str(PROJECT_ROOT / "app.py"),
            default_timeout=15,
        )

    def _enter_student(
        self,
        app: AppTest,
        student_code: str = "S001",
    ) -> AppTest:
        """填写匿名编号并提交。"""

        app.text_input(key="student_code_input").input(student_code).run()
        app.checkbox(key="consent_checkbox").check().run()
        app.button(
            key="FormSubmitter:student_entry_form-进入训练"
        ).click().run()
        return app

    def _enter_student_and_start(
        self,
        app: AppTest,
        student_code: str = "S001",
    ) -> AppTest:
        """填写匿名编号并开始第一关训练。"""

        app = self._enter_student(app, student_code)
        app.button(key="start_training").click().run()
        return app

    def test_home_page_kept_and_training_scenario_can_open_without_key(
        self,
    ) -> None:
        with patch.dict(
            os.environ,
            _safe_environment(configured=False),
            clear=False,
        ):
            app = self._create_app().run()

            self.assertFalse(app.exception)
            self.assertEqual(
                app.title[0].value,
                "科学问题创造性思维训练智能体",
            )
            markdown_text = "\n".join(item.value for item in app.markdown)
            for expected_text in ("概念联想", "逻辑链推演", "科学问题提出"):
                self.assertIn(expected_text, markdown_text)

            buttons = {button.label: button for button in app.button}
            self.assertTrue(buttons["测试DeepSeek连接"].disabled)

            app = self._enter_student_and_start(app)

            self.assertFalse(app.exception)
            self.assertEqual(app.title[0].value, "切开的苹果为什么会变色")
            self.assertIn(
                "请先独立思考",
                "\n".join(item.value for item in app.info),
            )

    def test_unconfigured_submission_keeps_student_answer(self) -> None:
        answer = "我想到了空气和颜色变化。"
        with patch.dict(
            os.environ,
            _safe_environment(configured=False),
            clear=False,
        ):
            app = self._create_app().run()
            app = self._enter_student_and_start(app)
            app.button(key="begin_initial_answer").click().run()
            app.text_area(key="initial_answer_draft").input(answer).run()
            app.button(
                key="FormSubmitter:initial_answer_form-提交我的联想"
            ).click().run()

            self.assertFalse(app.exception)
            self.assertEqual(app.session_state["initial_answer"], answer)
            self.assertEqual(
                app.text_area(key="initial_answer_draft").value,
                answer,
            )
            self.assertIn(
                "尚未配置DeepSeek API",
                "\n".join(item.value for item in app.error),
            )

    def test_configured_connection_uses_mock_response(self) -> None:
        with (
            patch.dict(
                os.environ,
                _safe_environment(configured=True),
                clear=False,
            ),
            patch(
                "src.deepseek_client.test_connection",
                return_value="连接成功",
            ) as mocked_connection_test,
        ):
            app = self._create_app().run()

            success_text = "\n".join(item.value for item in app.success)
            self.assertIn("DeepSeek API：已配置", success_text)
            app.button(key="test_deepseek_connection").click().run()

            self.assertFalse(app.exception)
            self.assertIn(
                "DeepSeek API连接成功。",
                "\n".join(item.value for item in app.success),
            )
            self.assertEqual(app.code[0].value, "连接成功")
            mocked_connection_test.assert_called_once()
            app.run()
            mocked_connection_test.assert_called_once()

    def test_complete_training_flow_uses_each_analysis_once(self) -> None:
        initial_answer = "我想到了空气、颜色变化和苹果里面的物质。"
        revised_answer = (
            "我想到了空气、颜色变化、苹果里面的物质，"
            "还想到放置时间和保存环境可能会影响变化。"
        )
        with (
            patch.dict(
                os.environ,
                _safe_environment(configured=True),
                clear=False,
            ),
            patch(
                "src.divergent_training.analyze_initial_answer",
                return_value=_initial_analysis(),
            ) as initial_mock,
            patch(
                "src.divergent_training.analyze_revision",
                return_value=_revision_analysis(),
            ) as revision_mock,
        ):
            app = self._create_app().run()
            app = self._enter_student_and_start(app)
            app.button(key="begin_initial_answer").click().run()
            app.text_area(key="initial_answer_draft").input(
                initial_answer
            ).run()
            app.button(
                key="FormSubmitter:initial_answer_form-提交我的联想"
            ).click().run()

            self.assertEqual(
                app.session_state["training_step"],
                "initial_feedback",
            )
            self.assertEqual(initial_mock.call_count, 1)
            app.run()
            self.assertEqual(initial_mock.call_count, 1)

            app.text_area(key="revised_answer_draft").input(
                revised_answer
            ).run()
            app.button(
                key="FormSubmitter:revision_answer_form-完成修改"
            ).click().run()

            self.assertFalse(app.exception)
            self.assertEqual(
                app.session_state["training_step"],
                "revision_feedback",
            )
            self.assertEqual(revision_mock.call_count, 1)
            self.assertIn(
                "这是一份学习过程反馈，不是正式的心理测量或创造力鉴定结果。",
                "\n".join(item.value for item in app.info),
            )
            self.assertEqual(
                app.session_state["initial_answer"],
                initial_answer,
            )
            self.assertEqual(
                app.session_state["revised_answer"],
                revised_answer,
            )
            app.button(key="restart_scenario").click().run()
            self.assertEqual(app.session_state["training_step"], "observe")
            self.assertEqual(app.session_state["initial_answer"], "")
            self.assertEqual(app.session_state["revised_answer"], "")
            self.assertEqual(app.title[0].value, "切开的苹果为什么会变色")

    def test_api_failure_keeps_answer_and_requires_explicit_retry(self) -> None:
        answer = "我想到了空气和颜色变化。"
        with (
            patch.dict(
                os.environ,
                _safe_environment(configured=True),
                clear=False,
            ),
            patch(
                "src.divergent_training.analyze_initial_answer",
                side_effect=DeepSeekConnectionError(
                    "DeepSeek请求超时，请检查网络后重试。"
                ),
            ) as initial_mock,
        ):
            app = self._create_app().run()
            app = self._enter_student_and_start(app)
            app.button(key="begin_initial_answer").click().run()
            app.text_area(key="initial_answer_draft").input(answer).run()
            submit = app.button(
                key="FormSubmitter:initial_answer_form-提交我的联想"
            )
            submit.click().run()

            self.assertFalse(app.exception)
            self.assertEqual(app.session_state["initial_answer"], answer)
            self.assertEqual(initial_mock.call_count, 1)
            self.assertIn(
                "请求超时",
                "\n".join(item.value for item in app.error),
            )

            app.button(
                key="FormSubmitter:initial_answer_form-提交我的联想"
            ).click().run()
            self.assertEqual(initial_mock.call_count, 1)
            self.assertIn(
                "允许重新提交",
                [button.label for button in app.button],
            )
            app.button(key="retry_initial_analysis").click().run()
            self.assertEqual(initial_mock.call_count, 1)
            self.assertEqual(
                app.session_state["initial_request_status"],
                "idle",
            )

    def test_logic_training_can_open_directly_without_first_stage(
        self,
    ) -> None:
        with patch.dict(
            os.environ,
            _safe_environment(configured=False),
            clear=False,
        ):
            app = self._create_app().run()
            app = self._enter_student(app)
            app.button(key="start_logic_training").click().run()

            self.assertFalse(app.exception)
            self.assertIn(
                "你还没有完成概念联想训练，也可以直接尝试构建逻辑链。",
                "\n".join(item.value for item in app.info),
            )
            self.assertIn(
                "条件A → 过程B → 变化C → 结果D",
                "\n".join(item.value for item in app.code),
            )
            self.assertIn(
                "示例只表示书写格式，不是本题答案。",
                "\n".join(item.value for item in app.warning),
            )

    def test_complete_logic_training_flow_calls_each_service_once(
        self,
    ) -> None:
        initial_chain = "苹果切开 → 里面的物质发生变化 → 颜色变深"
        revised_chain = (
            "苹果切开 → 接触外部环境 → 里面的物质发生变化 → 颜色变深"
        )
        with (
            patch.dict(
                os.environ,
                _safe_environment(configured=True),
                clear=False,
            ),
            patch(
                "src.convergent_training.analyze_initial_chain",
                return_value=_logic_initial_analysis(),
            ) as initial_mock,
            patch(
                "src.convergent_training.analyze_revised_chain",
                return_value=_logic_revision_analysis(),
            ) as revision_mock,
        ):
            app = self._create_app().run()
            app = self._enter_student(app)
            app.button(key="start_logic_training").click().run()
            app.button(key="begin_logic_chain").click().run()
            app.text_area(key="logic_initial_chain_draft").input(
                initial_chain
            ).run()
            app.button(
                key="FormSubmitter:logic_initial_form-提交逻辑链"
            ).click().run()

            self.assertFalse(app.exception)
            self.assertEqual(
                app.session_state["logic_training_step"],
                "initial_feedback",
            )
            self.assertEqual(initial_mock.call_count, 1)
            app.run()
            self.assertEqual(initial_mock.call_count, 1)

            app.text_area(key="logic_revised_chain_draft").input(
                revised_chain
            ).run()
            app.button(
                key="FormSubmitter:logic_revision_form-提交修改后的逻辑链"
            ).click().run()

            self.assertFalse(app.exception)
            self.assertEqual(
                app.session_state["logic_training_step"],
                "revision_feedback",
            )
            self.assertEqual(revision_mock.call_count, 1)
            self.assertIn(
                "这是一份学习过程反馈，不是正式的心理测量或聚合思维能力鉴定。",
                "\n".join(item.value for item in app.info),
            )
            final_buttons = {button.label for button in app.button}
            self.assertTrue(
                {
                    "重新练习本关",
                    "返回第一关",
                    "返回首页",
                    "进入第三关：科学问题提出",
                }.issubset(final_buttons)
            )
            app.run()
            self.assertEqual(revision_mock.call_count, 1)

    def test_first_stage_result_is_shown_and_logic_restart_preserves_it(
        self,
    ) -> None:
        previous_answer = (
            "我想到了空气、颜色变化，还想到放置时间和保存环境。"
        )
        with (
            patch.dict(
                os.environ,
                _safe_environment(configured=True),
                clear=False,
            ),
            patch(
                "src.convergent_training.analyze_initial_chain",
                return_value=_logic_initial_analysis(),
            ),
            patch(
                "src.convergent_training.analyze_revised_chain",
                return_value=_logic_revision_analysis(),
            ),
        ):
            app = self._create_app().run()
            app.session_state["student_code"] = "S001"
            app.session_state["student_id"] = 1
            app.session_state["session_id"] = "abc123session456def"
            app.session_state["consent_given"] = True
            app.session_state["revision_analysis"] = _revision_analysis()
            app.session_state["revised_answer"] = previous_answer
            app.run()
            app.button(key="start_logic_training").click().run()

            self.assertIn(
                previous_answer,
                "\n".join(item.value for item in app.text),
            )
            app.button(key="begin_logic_chain").click().run()
            app.text_area(key="logic_initial_chain_draft").input(
                "苹果切开 → 里面发生变化 → 颜色变深"
            ).run()
            app.button(
                key="FormSubmitter:logic_initial_form-提交逻辑链"
            ).click().run()
            app.text_area(key="logic_revised_chain_draft").input(
                "苹果切开 → 接触外部环境 → 里面发生变化 → 颜色变深"
            ).run()
            app.button(
                key="FormSubmitter:logic_revision_form-提交修改后的逻辑链"
            ).click().run()
            app.button(key="restart_logic_training").click().run()

            self.assertFalse(app.exception)
            self.assertEqual(
                app.session_state["logic_training_step"],
                "intro",
            )
            self.assertEqual(
                app.session_state["revised_answer"],
                previous_answer,
            )
            self.assertIsInstance(
                app.session_state["revision_analysis"],
                RevisionAnalysis,
            )
            for key in (
                "logic_initial_chain",
                "logic_revised_chain",
                "logic_initial_request_fingerprint",
                "logic_revision_request_fingerprint",
            ):
                self.assertEqual(app.session_state[key], "")
            for key in (
                "logic_initial_analysis",
                "logic_revision_analysis",
                "logic_initial_parsed",
                "logic_revised_parsed",
                "logic_comparison",
            ):
                self.assertIsNone(app.session_state[key])

    def test_first_stage_final_page_has_second_stage_entry(self) -> None:
        with patch.dict(
            os.environ,
            _safe_environment(configured=False),
            clear=False,
        ):
            app = self._create_app().run()
            app.session_state["current_page"] = "training"
            app.session_state["training_step"] = "revision_feedback"
            app.session_state["revision_analysis"] = _revision_analysis()
            app.session_state["revised_answer"] = "学生自己的修改后回答"
            app.run()

            app.button(key="enter_logic_training").click().run()

            self.assertFalse(app.exception)
            self.assertEqual(
                app.session_state["current_page"],
                "logic_training",
            )
            self.assertIn(
                "学生自己的修改后回答",
                "\n".join(item.value for item in app.text),
            )

    def test_unconfigured_logic_submission_uses_local_fallback_and_keeps_draft(
        self,
    ) -> None:
        chain = "苹果切开 → 里面发生变化 → 颜色变深"
        with patch.dict(
            os.environ,
            _safe_environment(configured=False),
            clear=False,
        ):
            app = self._create_app().run()
            app = self._enter_student(app)
            app.button(key="start_logic_training").click().run()
            app.button(key="begin_logic_chain").click().run()
            app.text_area(key="logic_initial_chain_draft").input(chain).run()
            app.button(
                key="FormSubmitter:logic_initial_form-提交逻辑链"
            ).click().run()

            self.assertFalse(app.exception)
            self.assertEqual(
                app.session_state["logic_training_step"],
                "initial_feedback",
            )
            self.assertEqual(
                app.session_state["logic_initial_chain"],
                chain,
            )
            self.assertIsNotNone(
                app.session_state["logic_initial_parsed"],
            )
            analysis = app.session_state["logic_initial_analysis"]
            self.assertIsInstance(analysis, LogicChainInitialAnalysis)
            self.assertTrue(analysis.used_fallback)
            self.assertIn("尚未配置", analysis.fallback_reason)

    def test_logic_service_failure_keeps_parse_and_requires_unlock(
        self,
    ) -> None:
        chain = "苹果切开 → 里面发生变化 → 颜色变深"
        with (
            patch.dict(
                os.environ,
                _safe_environment(configured=True),
                clear=False,
            ),
            patch(
                "src.convergent_training.analyze_initial_chain",
                side_effect=RuntimeError("模拟内部异常"),
            ) as initial_mock,
        ):
            app = self._create_app().run()
            app = self._enter_student(app)
            app.button(key="start_logic_training").click().run()
            app.button(key="begin_logic_chain").click().run()
            app.text_area(key="logic_initial_chain_draft").input(chain).run()
            submit_key = "FormSubmitter:logic_initial_form-提交逻辑链"
            app.button(key=submit_key).click().run()

            self.assertFalse(app.exception)
            self.assertEqual(initial_mock.call_count, 1)
            self.assertEqual(
                app.session_state["logic_initial_chain_draft"],
                chain,
            )
            self.assertIsNotNone(
                app.session_state["logic_initial_parsed"],
            )
            app.button(key=submit_key).click().run()
            self.assertEqual(initial_mock.call_count, 1)
            app.button(key="retry_logic_initial_failure").click().run()
            self.assertEqual(initial_mock.call_count, 1)
            self.assertEqual(
                app.session_state["logic_initial_request_status"],
                "idle",
            )


class QuestionTrainingPageTest(unittest.TestCase):
    """第三关页面交互的无网络测试。"""

    def setUp(self) -> None:
        from src import config as config_module
        config_module._SECRETS_CACHE = None

    def _create_app(self) -> AppTest:
        return AppTest.from_file(
            str(PROJECT_ROOT / "app.py"),
            default_timeout=15,
        )

    def test_revision_feedback_uses_local_fallback_without_crashing(
        self,
    ) -> None:
        """修改分析进入本地回退且没有可核实变化时，页面不能崩溃。"""

        initial_question = "苹果切开后为什么会变色？"
        revised_question = "在不同温度下，苹果切面变色速度是否不同？"
        environment = {
            **_safe_environment(configured=False),
            "PERSIST_TRAINING_DATA": "false",
        }

        with patch.dict(os.environ, environment, clear=False):
            app = self._create_app().run()
            app.session_state["student_code"] = "S001"
            app.session_state["student_id"] = 1
            app.session_state["session_id"] = "question-test-session"
            app.session_state["consent_given"] = True
            app.session_state["current_page"] = "question_training"
            app.session_state["question_training_step"] = "initial_feedback"
            app.session_state["question_initial"] = initial_question
            app.session_state["question_initial_parsed"] = parse_question(
                initial_question
            )
            app.session_state["question_initial_analysis"] = (
                QuestionInitialAnalysis(
                    analysis_type="question_initial",
                    is_answer_valid=True,
                    question_summary="学生提出了一个关于苹果变色的问题。",
                    relevance="clear",
                    specificity="somewhat_broad",
                    testability="partly_testable",
                    variable_clarity="partial",
                    exploration="exploratory",
                    novelty_note="insufficient_evidence",
                    strength="你已经用问句形式表达了问题。",
                    growth_point="可以尝试加入一个能够改变或比较的条件。",
                    focus_dimension="testability",
                    hint_level=1,
                    hint="请检查你的问题能否通过实验或观察获得答案。",
                    needs_revision=True,
                )
            )
            app.session_state["question_hint"] = (
                "请检查你的问题能否通过实验或观察获得答案。"
            )
            app.run()

            app.text_area(key="question_revised_draft").input(
                revised_question
            ).run()
            app.button(
                key="FormSubmitter:question_revision_form-提交修改后的问题"
            ).click().run()

            self.assertFalse(app.exception)
            self.assertEqual(
                app.session_state["question_training_step"],
                "revision_feedback",
            )
            analysis = app.session_state["question_revision_analysis"]
            self.assertTrue(analysis.used_fallback)
            self.assertEqual(analysis.detected_changes, ())
            self.assertIn(
                analysis.change_summary,
                "\n".join(item.value for item in app.text),
            )
            self.assertIn(
                analysis.fallback_reason,
                "\n".join(item.value for item in app.warning),
            )


class PreviewModeTest(unittest.TestCase):
    """预览模式测试：无需匿名编号即可开始体验。"""

    def _create_app(self) -> AppTest:
        return AppTest.from_file(
            str(PROJECT_ROOT / "app.py"),
            default_timeout=15,
        )

    def _preview_env(self) -> dict[str, str]:
        return {
            "DEEPSEEK_API_KEY": "请在这里填写你的API密钥",
            "DEEPSEEK_BASE_URL": "https://api.deepseek.com",
            "DEEPSEEK_MODEL": "deepseek-v4-flash",
            "PREVIEW_MODE": "true",
            "PERSIST_TRAINING_DATA": "false",
            "RESEARCHER_EXPORT_ENABLED": "false",
        }

    def setUp(self) -> None:
        from src import config as config_module
        config_module._SECRETS_CACHE = None

    def test_preview_home_shows_start_button_without_code(self) -> None:
        """预览模式首页直接显示"开始完整体验"按钮，无需输入编号。"""

        with patch.dict(
            os.environ,
            self._preview_env(),
            clear=True,
        ):
            app = self._create_app().run()

            self.assertFalse(app.exception)
            buttons = {b.key: b for b in app.button}
            self.assertIn("start_preview_experience", buttons)
            # 不应有学生编号输入框
            text_inputs = [t.key for t in app.text_input]
            self.assertNotIn("student_code_input", text_inputs)

    def test_preview_hides_researcher_export(self) -> None:
        """预览模式下侧边栏不显示研究数据导出。"""

        with patch.dict(
            os.environ,
            self._preview_env(),
            clear=True,
        ):
            app = self._create_app().run()

            self.assertFalse(app.exception)
            # 不应有导出相关的按钮或标题
            markdown_text = "\n".join(item.value for item in app.markdown)
            self.assertNotIn("研究数据", markdown_text)

    def test_preview_shows_disclaimer(self) -> None:
        """预览模式底部显示免责声明。"""

        with patch.dict(
            os.environ,
            self._preview_env(),
            clear=True,
        ):
            app = self._create_app().run()

            self.assertFalse(app.exception)
            caption_text = "\n".join(item.value for item in app.caption)
            self.assertIn("教学研究原型", caption_text)

    def test_preview_can_start_experience_without_db(self) -> None:
        """预览模式点击开始后能进入第一关，不依赖数据库。"""

        with patch.dict(
            os.environ,
            self._preview_env(),
            clear=True,
        ):
            app = self._create_app().run()
            app.button(key="start_preview_experience").click().run()

            self.assertFalse(app.exception)
            self.assertEqual(
                app.session_state["current_page"], "training"
            )
            self.assertTrue(app.session_state["student_code"])
            self.assertTrue(app.session_state["session_id"])

    def test_preview_shows_four_stages(self) -> None:
        """预览模式首页展示四个阶段。"""

        with patch.dict(
            os.environ,
            self._preview_env(),
            clear=True,
        ):
            app = self._create_app().run()

            self.assertFalse(app.exception)
            markdown_text = "\n".join(item.value for item in app.markdown)
            for stage in ("概念联想", "逻辑链推演", "科学问题提出", "新情境挑战"):
                self.assertIn(stage, markdown_text)

    def test_standard_mode_still_requires_student_code(self) -> None:
        """标准模式仍要求输入匿名编号。"""

        with patch.dict(
            os.environ,
            _safe_environment(configured=False),
            clear=True,
        ):
            app = self._create_app().run()

            self.assertFalse(app.exception)
            text_inputs = [t.key for t in app.text_input]
            self.assertIn("student_code_input", text_inputs)
            # 不应有预览模式的开始按钮
            buttons = {b.key: b for b in app.button}
            self.assertNotIn("start_preview_experience", buttons)


if __name__ == "__main__":
    unittest.main()
