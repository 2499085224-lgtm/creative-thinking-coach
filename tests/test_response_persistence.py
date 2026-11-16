"""训练回答保存时机与尝试次数的无网络测试（临时 SQLite）。"""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from src.convergent_training import validate_logic_chain_input
from src.deepseek_client import DeepSeekConnectionError
from src.question_training import validate_question_input
from tests.test_analysis_persistence import (
    _environment,
    _initial_analysis,
    _logic_initial_analysis,
    _question_initial_analysis,
    _temporary_database,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class ResponsePersistenceTest(unittest.TestCase):
    """验证无效提交不入库、有效提交不丢失且不重复。"""

    def setUp(self) -> None:
        from src import config as config_module

        config_module._SECRETS_CACHE = None

    def _create_app(self) -> AppTest:
        return AppTest.from_file(
            str(PROJECT_ROOT / "app.py"),
            default_timeout=15,
        )

    def _create_session(self, database) -> tuple[int, str]:
        student_id, _ = database.get_or_create_student("S001")
        session_id = database.create_training_session(
            student_id,
            "apple_browning_001",
        )
        return student_id, session_id

    def _start_app(
        self,
        *,
        student_id: int,
        session_id: str,
        page: str,
        step: str,
        extra_state: dict | None = None,
    ) -> AppTest:
        app = self._create_app().run()
        state = {
            "student_code": "S001",
            "student_id": student_id,
            "session_id": session_id,
            "consent_given": True,
            "current_page": page,
            "training_step": step,
            "logic_training_step": step,
            "question_training_step": step,
        }
        state.update(extra_state or {})
        for key, value in state.items():
            app.session_state[key] = value
        app.run()
        return app

    def _rows_for_session(
        self,
        database,
        session_id: str,
        module: str,
        stage: str,
    ) -> list:
        with database._connect() as connection:
            return list(
                connection.execute(
                    "SELECT attempt_number, answer_text "
                    "FROM training_responses "
                    "WHERE session_id = ? AND module = ? AND stage = ? "
                    "ORDER BY id",
                    (session_id, module, stage),
                ).fetchall()
            )

    def test_invalid_initial_submissions_are_not_saved(self) -> None:
        cases = (
            (
                "divergent",
                "training",
                "initial_answer_draft",
                "。",
                "FormSubmitter:initial_answer_form-提交我的联想",
                "src.divergent_training.analyze_initial_answer",
            ),
            (
                "logic",
                "logic_training",
                "logic_initial_chain_draft",
                "苹果切开",
                "FormSubmitter:logic_initial_form-提交逻辑链",
                "src.convergent_training.analyze_initial_chain",
            ),
            (
                "question",
                "question_training",
                "question_initial_draft",
                "变色",
                "FormSubmitter:question_initial_form-提交我的问题",
                "src.question_training.analyze_initial_question",
            ),
        )
        for (
            module,
            page,
            draft_key,
            invalid_text,
            submit_key,
            service_target,
        ) in cases:
            with self.subTest(module=module):
                with _temporary_database() as (path, database):
                    student_id, session_id = self._create_session(database)
                    with (
                        patch.dict(
                            os.environ,
                            _environment(path),
                            clear=False,
                        ),
                        patch(
                            service_target,
                            side_effect=AssertionError("无效输入不应调用服务"),
                        ) as service_mock,
                    ):
                        app = self._start_app(
                            student_id=student_id,
                            session_id=session_id,
                            page=page,
                            step="initial_answer",
                        )
                        app.text_area(key=draft_key).input(invalid_text).run()
                        app.button(key=submit_key).click().run()

                        self.assertFalse(app.exception)
                        service_mock.assert_not_called()
                        self.assertEqual(
                            self._rows_for_session(
                                database,
                                session_id,
                                module,
                                "initial",
                            ),
                            [],
                        )

    def test_identical_divergent_revision_is_not_saved(self) -> None:
        initial_text = "我想到了空气和颜色变化。"
        with _temporary_database() as (path, database):
            student_id, session_id = self._create_session(database)
            with (
                patch.dict(os.environ, _environment(path), clear=False),
                patch(
                    "src.divergent_training.analyze_revision",
                    side_effect=AssertionError("相同修改不应调用服务"),
                ) as service_mock,
            ):
                app = self._start_app(
                    student_id=student_id,
                    session_id=session_id,
                    page="training",
                    step="initial_feedback",
                    extra_state={
                        "initial_answer": initial_text,
                        "initial_analysis": _initial_analysis(),
                        "hint": "试着换一个角度思考。",
                    },
                )
                app.text_area(key="revised_answer_draft").input(
                    initial_text
                ).run()
                app.button(
                    key="FormSubmitter:revision_answer_form-完成修改"
                ).click().run()

                self.assertFalse(app.exception)
                service_mock.assert_not_called()
                self.assertEqual(
                    self._rows_for_session(
                        database,
                        session_id,
                        "divergent",
                        "revision",
                    ),
                    [],
                )

    def test_identical_logic_revision_is_not_saved(self) -> None:
        initial_chain = "苹果切开 → 里面发生变化 → 颜色变深"
        with _temporary_database() as (path, database):
            student_id, session_id = self._create_session(database)
            with (
                patch.dict(os.environ, _environment(path), clear=False),
                patch(
                    "src.convergent_training.analyze_revised_chain",
                    side_effect=AssertionError("相同修改不应调用服务"),
                ) as service_mock,
            ):
                app = self._start_app(
                    student_id=student_id,
                    session_id=session_id,
                    page="logic_training",
                    step="initial_feedback",
                    extra_state={
                        "logic_initial_chain": initial_chain,
                        "logic_initial_parsed": validate_logic_chain_input(
                            initial_chain
                        ),
                        "logic_initial_analysis": (
                            _logic_initial_analysis()
                        ),
                        "logic_hint": "请检查相邻步骤的联系。",
                    },
                )
                app.text_area(key="logic_revised_chain_draft").input(
                    initial_chain
                ).run()
                app.button(
                    key="FormSubmitter:logic_revision_form-提交修改后的逻辑链"
                ).click().run()

                self.assertFalse(app.exception)
                service_mock.assert_not_called()
                self.assertEqual(
                    self._rows_for_session(
                        database,
                        session_id,
                        "logic",
                        "revision",
                    ),
                    [],
                )

    def test_identical_question_revision_is_not_saved(self) -> None:
        initial_question = "苹果切开后为什么会变色？"
        with _temporary_database() as (path, database):
            student_id, session_id = self._create_session(database)
            with (
                patch.dict(os.environ, _environment(path), clear=False),
                patch(
                    "src.question_training.analyze_revised_question",
                    side_effect=AssertionError("相同修改不应调用服务"),
                ) as service_mock,
            ):
                app = self._start_app(
                    student_id=student_id,
                    session_id=session_id,
                    page="question_training",
                    step="initial_feedback",
                    extra_state={
                        "question_initial": initial_question,
                        "question_initial_parsed": validate_question_input(
                            initial_question
                        ),
                        "question_initial_analysis": (
                            _question_initial_analysis()
                        ),
                        "question_hint": "请检查问题是否可验证。",
                    },
                )
                app.text_area(key="question_revised_draft").input(
                    initial_question
                ).run()
                app.button(
                    key="FormSubmitter:question_revision_form-提交修改后的问题"
                ).click().run()

                self.assertFalse(app.exception)
                service_mock.assert_not_called()
                self.assertEqual(
                    self._rows_for_session(
                        database,
                        session_id,
                        "question",
                        "revision",
                    ),
                    [],
                )

    def test_valid_answer_is_saved_when_api_fails(self) -> None:
        answer = "我想到了空气和颜色变化。"
        with _temporary_database() as (path, database):
            student_id, session_id = self._create_session(database)
            with (
                patch.dict(os.environ, _environment(path), clear=False),
                patch(
                    "src.divergent_training.analyze_initial_answer",
                    side_effect=DeepSeekConnectionError("DeepSeek请求超时"),
                ),
            ):
                app = self._start_app(
                    student_id=student_id,
                    session_id=session_id,
                    page="training",
                    step="initial_answer",
                )
                app.text_area(key="initial_answer_draft").input(
                    answer
                ).run()
                app.button(
                    key="FormSubmitter:initial_answer_form-提交我的联想"
                ).click().run()

                self.assertFalse(app.exception)
                rows = self._rows_for_session(
                    database,
                    session_id,
                    "divergent",
                    "initial",
                )
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["attempt_number"], 1)
                self.assertEqual(rows[0]["answer_text"], answer)

    def test_page_rerun_does_not_duplicate_saved_response(self) -> None:
        answer = "我想到了空气和颜色变化。"
        with _temporary_database() as (path, database):
            student_id, session_id = self._create_session(database)
            with (
                patch.dict(os.environ, _environment(path), clear=False),
                patch(
                    "src.divergent_training.analyze_initial_answer",
                    return_value=_initial_analysis(),
                ),
            ):
                app = self._start_app(
                    student_id=student_id,
                    session_id=session_id,
                    page="training",
                    step="initial_answer",
                )
                app.text_area(key="initial_answer_draft").input(
                    answer
                ).run()
                app.button(
                    key="FormSubmitter:initial_answer_form-提交我的联想"
                ).click().run()
                app.run()
                app.run()

                self.assertFalse(app.exception)
                rows = self._rows_for_session(
                    database,
                    session_id,
                    "divergent",
                    "initial",
                )
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["attempt_number"], 1)


if __name__ == "__main__":
    unittest.main()
