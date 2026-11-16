"""无AI新情境迁移页面流程测试（临时 SQLite）。"""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from tests.test_analysis_persistence import (
    _environment,
    _temporary_database,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class TransferFlowTest(unittest.TestCase):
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

    def _start_transfer_app(
        self,
        database_path: str,
        student_id: int,
        session_id: str,
        *,
        step: str = "intro",
    ) -> AppTest:
        app = self._create_app().run()
        for key, value in {
            "student_code": "S001",
            "student_id": student_id,
            "session_id": session_id,
            "consent_given": True,
            "current_page": "transfer",
            "transfer_step": step,
        }.items():
            app.session_state[key] = value
        app.run()
        return app

    def test_full_transfer_flow_uses_no_ai_and_completes_session(self) -> None:
        with _temporary_database() as (path, database):
            student_id, session_id = self._create_session(database)
            with (
                patch.dict(os.environ, _environment(path), clear=False),
                patch(
                    "src.divergent_training.analyze_initial_answer",
                    side_effect=AssertionError("迁移任务不得调用AI"),
                ) as ai_initial,
                patch(
                    "src.divergent_training.analyze_revision",
                    side_effect=AssertionError("迁移任务不得调用AI"),
                ) as ai_revision,
                patch(
                    "src.convergent_training.analyze_initial_chain",
                    side_effect=AssertionError("迁移任务不得调用AI"),
                ) as logic_initial,
                patch(
                    "src.convergent_training.analyze_revised_chain",
                    side_effect=AssertionError("迁移任务不得调用AI"),
                ) as logic_revision,
                patch(
                    "src.question_training.analyze_initial_question",
                    side_effect=AssertionError("迁移任务不得调用AI"),
                ) as question_initial,
                patch(
                    "src.question_training.analyze_revised_question",
                    side_effect=AssertionError("迁移任务不得调用AI"),
                ) as question_revision,
                patch(
                    "src.deepseek_client.create_client",
                    side_effect=AssertionError("迁移任务不得创建AI客户端"),
                ) as create_client,
            ):
                app = self._start_transfer_app(
                    path, student_id, session_id
                )
                self.assertIn(
                    "本任务不提供AI帮助，请独立完成。",
                    "\n".join(item.value for item in app.warning),
                )
                app.button(key="begin_transfer").click().run()
                app.text_area(key="transfer_concept_draft").input(
                    "铁钉生锈可能与空气和水分有关。"
                ).run()
                app.button(
                    key="FormSubmitter:transfer_concept_form-提交概念联想"
                ).click().run()
                app.button(key="begin_transfer_logic").click().run()
                app.text_area(key="transfer_logic_draft").input(
                    "铁钉接触水分 → 发生反应 → 表面出现红褐色物质"
                ).run()
                app.button(
                    key="FormSubmitter:transfer_logic_form-提交逻辑链"
                ).click().run()
                app.button(key="begin_transfer_question").click().run()
                app.text_area(key="transfer_question_draft").input(
                    "在不同湿度下，铁钉生锈速度是否不同？"
                ).run()
                app.button(
                    key="FormSubmitter:transfer_question_form-提交科学问题"
                ).click().run()

                self.assertFalse(app.exception)
                self.assertEqual(
                    app.session_state["transfer_step"], "complete"
                )
                self.assertEqual(app.title[0].value, "迁移任务完成")

                for mock in (
                    ai_initial,
                    ai_revision,
                    logic_initial,
                    logic_revision,
                    question_initial,
                    question_revision,
                    create_client,
                ):
                    mock.assert_not_called()

                progress = database.load_session_progress(session_id)
                self.assertTrue(progress.transfer_completed)
                self.assertEqual(progress.status, "completed")
                self.assertEqual(progress.transfer_concept,
                                 "铁钉生锈可能与空气和水分有关。")
                self.assertEqual(
                    progress.transfer_logic,
                    "铁钉接触水分 → 发生反应 → 表面出现红褐色物质",
                )
                self.assertEqual(
                    progress.transfer_question,
                    "在不同湿度下，铁钉生锈速度是否不同？",
                )
                self.assertEqual(
                    progress.current_step, "transfer_complete"
                )

                events = database.export_event_data(
                    session_id=session_id,
                    module="transfer",
                )
                self.assertEqual(
                    [event.stage_instance_number for event in events],
                    [1, 1, 1, 2, 2, 2, 3, 3, 3],
                )
                self.assertEqual(
                    [event.stage for event in events],
                    [
                        "concept",
                        "concept",
                        "concept",
                        "logic",
                        "logic",
                        "logic",
                        "question",
                        "question",
                        "question",
                    ],
                )
                rows = database.export_session_data()
                self.assertEqual(len(rows), 1)
                self.assertTrue(rows[0].transfer_completed)
                self.assertEqual(
                    rows[0].transfer_concept_answer,
                    "铁钉生锈可能与空气和水分有关。",
                )

    def test_invalid_transfer_inputs_are_not_saved(self) -> None:
        with _temporary_database() as (path, database):
            student_id, session_id = self._create_session(database)
            with (
                patch.dict(os.environ, _environment(path), clear=False),
            ):
                app = self._start_transfer_app(
                    path, student_id, session_id
                )
                app.button(key="begin_transfer").click().run()
                app.text_area(key="transfer_concept_draft").input("。").run()
                app.button(
                    key="FormSubmitter:transfer_concept_form-提交概念联想"
                ).click().run()
                self.assertEqual(
                    database.load_session_progress(
                        session_id
                    ).transfer_concept,
                    "",
                )

                app.text_area(key="transfer_concept_draft").input(
                    "铁钉生锈可能与空气和水分有关。"
                ).run()
                app.button(
                    key="FormSubmitter:transfer_concept_form-提交概念联想"
                ).click().run()
                app.button(key="begin_transfer_logic").click().run()
                app.text_area(key="transfer_logic_draft").input(
                    "铁钉生锈"
                ).run()
                app.button(
                    key="FormSubmitter:transfer_logic_form-提交逻辑链"
                ).click().run()
                self.assertEqual(
                    database.load_session_progress(
                        session_id
                    ).transfer_logic,
                    "",
                )

                app.text_area(key="transfer_logic_draft").input(
                    "铁钉接触水分 → 发生反应 → 表面出现红褐色物质"
                ).run()
                app.button(
                    key="FormSubmitter:transfer_logic_form-提交逻辑链"
                ).click().run()
                app.button(key="begin_transfer_question").click().run()
                app.text_area(key="transfer_question_draft").input(
                    "生锈"
                ).run()
                app.button(
                    key="FormSubmitter:transfer_question_form-提交科学问题"
                ).click().run()
                self.assertEqual(
                    database.load_session_progress(
                        session_id
                    ).transfer_question,
                    "",
                )

                with database._connect() as conn:
                    counts = {
                        row["stage"]: row["count"]
                        for row in conn.execute(
                            "SELECT stage, COUNT(*) AS count "
                            "FROM training_responses "
                            "WHERE session_id = ? AND module = 'transfer' "
                            "GROUP BY stage",
                            (session_id,),
                        ).fetchall()
                    }
                self.assertEqual(
                    counts,
                    {"concept": 1, "logic": 1},
                )

    def test_transfer_can_resume_after_partial_progress(self) -> None:
        with _temporary_database() as (path, database):
            student_id, session_id = self._create_session(database)
            database.save_response(
                session_id, "transfer", "concept", "空气和水分"
            )
            database.start_stage_instance(session_id, "transfer")
            database.complete_stage_instance(session_id, "transfer")
            progress = database.load_session_progress(session_id)

            with patch.dict(os.environ, _environment(path), clear=False):
                app = self._create_app().run()
                app.session_state["student_code"] = ""
                app.session_state["pending_recovery_session"] = progress
                app.run()
                app.button(key="continue_recovery").click().run()

                self.assertFalse(app.exception)
                self.assertEqual(
                    app.session_state["current_page"], "transfer"
                )
                self.assertEqual(
                    app.session_state["transfer_step"], "logic_intro"
                )
                self.assertEqual(
                    app.session_state["transfer_concept"],
                    "空气和水分",
                )

    def test_transfer_refresh_resumes_existing_instance(self) -> None:
        with _temporary_database() as (path, database):
            student_id, session_id = self._create_session(database)
            with patch.dict(os.environ, _environment(path), clear=False):
                app = self._start_transfer_app(
                    path, student_id, session_id
                )
                app.button(key="begin_transfer").click().run()
                instance = database.get_active_stage_instance(
                    session_id, "transfer"
                )

                refreshed = self._create_app().run()
                for key, value in {
                    "student_code": "S001",
                    "student_id": student_id,
                    "session_id": session_id,
                    "consent_given": True,
                    "current_page": "transfer",
                    "transfer_step": "concept",
                }.items():
                    refreshed.session_state[key] = value
                refreshed.run()

                self.assertFalse(refreshed.exception)
                self.assertEqual(
                    refreshed.session_state[
                        "transfer_stage_instance_id"
                    ],
                    instance.id,
                )
                self.assertEqual(
                    refreshed.session_state[
                        "transfer_stage_instance_number"
                    ],
                    1,
                )

    def test_summary_can_enter_transfer(self) -> None:
        with _temporary_database() as (path, database):
            student_id, session_id = self._create_session(database)
            with patch.dict(os.environ, _environment(path), clear=False):
                app = self._create_app().run()
                for key, value in {
                    "student_code": "S001",
                    "student_id": student_id,
                    "session_id": session_id,
                    "consent_given": True,
                    "current_page": "question_training",
                    "question_training_step": "summary",
                }.items():
                    app.session_state[key] = value
                app.run()
                app.button(key="enter_transfer").click().run()

                self.assertFalse(app.exception)
                self.assertEqual(
                    app.session_state["current_page"], "transfer"
                )
                self.assertEqual(
                    app.session_state["transfer_step"], "intro"
                )


if __name__ == "__main__":
    unittest.main()
