"""页面流程写入训练过程事件的无网络测试（临时 SQLite）。"""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from src.response_models import (
    LogicChainImprovedLink,
    LogicChainRevisionAnalysis,
    QuestionRevisionAnalysis,
    RevisionAnalysis,
)
from tests.test_analysis_persistence import (
    _environment,
    _initial_analysis,
    _logic_initial_analysis,
    _question_initial_analysis,
    _temporary_database,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _revision_analysis() -> RevisionAnalysis:
    return RevisionAnalysis(
        analysis_type="revision",
        is_answer_valid=True,
        newly_added_content=("放置时间",),
        newly_added_perspectives=("时间角度",),
        change_summary="修改后新增了放置时间。",
        remaining_growth_point="以后还可以继续尝试建立更多联系。",
        encouragement="你完成了一次认真修改。",
        training_completed=True,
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


def _question_revision_analysis() -> QuestionRevisionAnalysis:
    return QuestionRevisionAnalysis(
        analysis_type="question_revision",
        is_answer_valid=True,
        detected_changes=(),
        improved_dimensions=("testability",),
        change_summary="修改后的问题加入了一个可比较的条件。",
        remaining_growth_point="还可以继续思考如何让问题更具体。",
        novelty_note="common_but_valid",
        encouragement="你完成了一次认真修改。",
        training_completed=True,
    )


class TrainingEventPageTest(unittest.TestCase):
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

    def test_divergent_stage_records_all_required_events(self) -> None:
        initial_answer = "我想到了空气和颜色变化。"
        revised_answer = (
            "我想到了空气和颜色变化，还想到放置时间可能影响变化。"
        )
        with _temporary_database() as (path, database):
            student_id, session_id = self._create_session(database)
            with (
                patch.dict(os.environ, _environment(path), clear=False),
                patch(
                    "src.divergent_training.analyze_initial_answer",
                    return_value=_initial_analysis(),
                ),
                patch(
                    "src.divergent_training.analyze_revision",
                    return_value=_revision_analysis(),
                ),
            ):
                app = self._create_app().run()
                for key, value in {
                    "student_code": "S001",
                    "student_id": student_id,
                    "session_id": session_id,
                    "consent_given": True,
                    "current_page": "training",
                    "training_step": "observe",
                }.items():
                    app.session_state[key] = value
                app.run()

                app.button(key="begin_initial_answer").click().run()
                app.text_area(key="initial_answer_draft").input(
                    initial_answer
                ).run()
                app.button(
                    key="FormSubmitter:initial_answer_form-提交我的联想"
                ).click().run()
                app.text_area(key="revised_answer_draft").input(
                    revised_answer
                ).run()
                app.button(
                    key="FormSubmitter:revision_answer_form-完成修改"
                ).click().run()

                self.assertFalse(app.exception)
                events = database.export_event_data(
                    session_id=session_id,
                    module="divergent",
                )
                self.assertEqual(
                    [event.event_type for event in events],
                    [
                        "stage_enter",
                        "first_submission",
                        "hint_shown",
                        "revision_submission",
                        "stage_complete",
                    ],
                )
                by_type = {event.event_type: event for event in events}
                self.assertEqual(
                    by_type["hint_shown"].hint_type,
                    "concept_expansion",
                )
                self.assertEqual(
                    by_type["hint_shown"].difficulty_type,
                    "concept_extension",
                )
                self.assertEqual(
                    by_type["first_submission"].attempt_number,
                    1,
                )
                self.assertEqual(
                    by_type["revision_submission"].attempt_number,
                    1,
                )
                self.assertEqual(
                    by_type["stage_complete"].response_version,
                    1,
                )
                self.assertGreaterEqual(
                    by_type["stage_complete"].duration_seconds,
                    0,
                )

                app.run()
                rerun_events = database.export_event_data(
                    session_id=session_id,
                    module="divergent",
                )
                self.assertEqual(len(rerun_events), 5)

    def test_stage_enter_requires_explicit_start(self) -> None:
        with _temporary_database() as (path, database):
            student_id, session_id = self._create_session(database)
            with patch.dict(os.environ, _environment(path), clear=False):
                app = self._create_app().run()
                for key, value in {
                    "student_code": "S001",
                    "student_id": student_id,
                    "session_id": session_id,
                    "consent_given": True,
                    "current_page": "training",
                    "training_step": "observe",
                }.items():
                    app.session_state[key] = value
                app.run()
                app.run()
                self.assertEqual(
                    database.export_event_data(
                        session_id=session_id,
                        module="divergent",
                    ),
                    [],
                )

                app.button(key="begin_initial_answer").click().run()
                first_events = database.export_event_data(
                    session_id=session_id,
                    module="divergent",
                )
                self.assertEqual(len(first_events), 1)
                self.assertEqual(
                    first_events[0].event_type, "stage_enter"
                )
                self.assertEqual(
                    first_events[0].stage_instance_number, 1
                )

                app.run()
                self.assertEqual(
                    len(database.export_event_data(
                        session_id=session_id,
                        module="divergent",
                    )),
                    1,
                )

    def test_resume_uses_existing_stage_instance(self) -> None:
        with _temporary_database() as (path, database):
            student_id, session_id = self._create_session(database)
            instance = database.start_stage_instance(
                session_id, "divergent"
            )
            database.log_event(
                session_id,
                "divergent",
                "initial",
                "stage_enter",
            )

            with patch.dict(os.environ, _environment(path), clear=False):
                app = self._create_app().run()
                for key, value in {
                    "student_code": "S001",
                    "student_id": student_id,
                    "session_id": session_id,
                    "consent_given": True,
                    "current_page": "training",
                    "training_step": "initial_answer",
                }.items():
                    app.session_state[key] = value
                app.run()

                self.assertEqual(
                    app.session_state["training_stage_instance_id"],
                    instance.id,
                )
                self.assertEqual(
                    app.session_state["training_stage_instance_number"],
                    1,
                )
                self.assertEqual(
                    len(database.export_event_data(
                        session_id=session_id,
                        module="divergent",
                    )),
                    1,
                )

    def test_restart_creates_new_instance_without_cumulative_timing(
        self,
    ) -> None:
        with _temporary_database() as (path, database):
            student_id, session_id = self._create_session(database)
            first_instance = database.start_stage_instance(
                session_id, "divergent"
            )
            with patch.dict(os.environ, _environment(path), clear=False):
                app = self._create_app().run()
                for key, value in {
                    "student_code": "S001",
                    "student_id": student_id,
                    "session_id": session_id,
                    "consent_given": True,
                    "current_page": "training",
                    "training_step": "revision_feedback",
                    "initial_answer": "初始回答",
                    "revised_answer": "修改回答",
                    "revision_analysis": _revision_analysis(),
                }.items():
                    app.session_state[key] = value
                app.run()
                app.button(key="restart_scenario").click().run()
                app.button(key="begin_initial_answer").click().run()

                with database._connect() as conn:
                    rows = conn.execute(
                        "SELECT instance_number, status "
                        "FROM stage_instances WHERE session_id = ? "
                        "AND module = 'divergent' "
                        "ORDER BY instance_number",
                        (session_id,),
                    ).fetchall()
                self.assertEqual(
                    [
                        (row["instance_number"], row["status"])
                        for row in rows
                    ],
                    [(1, "abandoned"), (2, "in_progress")],
                )
                self.assertNotEqual(
                    first_instance.id,
                    database.get_latest_stage_instance(
                        session_id, "divergent"
                    ).id,
                )
                events = database.export_event_data(
                    session_id=session_id,
                    module="divergent",
                )
                self.assertEqual(
                    [
                        event.stage_instance_number
                        for event in events
                    ],
                    [2],
                )
                self.assertEqual(
                    events[0].event_type, "stage_enter"
                )

    def test_logic_stage_records_all_required_events(self) -> None:
        initial_chain = "苹果切开 → 里面发生变化 → 颜色变深"
        revised_chain = (
            "苹果切开 → 接触外部环境 → 里面发生变化 → 颜色变深"
        )
        with _temporary_database() as (path, database):
            student_id, session_id = self._create_session(database)
            with (
                patch.dict(os.environ, _environment(path), clear=False),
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
                for key, value in {
                    "student_code": "S001",
                    "student_id": student_id,
                    "session_id": session_id,
                    "consent_given": True,
                    "current_page": "logic_training",
                    "logic_training_step": "intro",
                }.items():
                    app.session_state[key] = value
                app.run()

                app.button(key="begin_logic_chain").click().run()
                app.text_area(key="logic_initial_chain_draft").input(
                    initial_chain
                ).run()
                app.button(
                    key="FormSubmitter:logic_initial_form-提交逻辑链"
                ).click().run()
                app.text_area(key="logic_revised_chain_draft").input(
                    revised_chain
                ).run()
                app.button(
                    key=(
                        "FormSubmitter:logic_revision_form-"
                        "提交修改后的逻辑链"
                    )
                ).click().run()

                self.assertFalse(app.exception)
                events = database.export_event_data(
                    session_id=session_id,
                    module="logic",
                )
                self.assertEqual(
                    [event.event_type for event in events],
                    [
                        "stage_enter",
                        "first_submission",
                        "hint_shown",
                        "revision_submission",
                        "stage_complete",
                    ],
                )
                by_type = {event.event_type: event for event in events}
                self.assertEqual(
                    by_type["hint_shown"].hint_type,
                    "link_check",
                )
                self.assertEqual(
                    by_type["hint_shown"].difficulty_type,
                    "link_unclear",
                )

    def test_question_stage_records_all_required_events(self) -> None:
        initial_question = "苹果切开后为什么会变色？"
        revised_question = "在不同温度下，苹果切面变色速度是否不同？"
        with _temporary_database() as (path, database):
            student_id, session_id = self._create_session(database)
            with (
                patch.dict(os.environ, _environment(path), clear=False),
                patch(
                    "src.question_training.analyze_initial_question",
                    return_value=_question_initial_analysis(),
                ),
                patch(
                    "src.question_training.analyze_revised_question",
                    return_value=_question_revision_analysis(),
                ),
            ):
                app = self._create_app().run()
                for key, value in {
                    "student_code": "S001",
                    "student_id": student_id,
                    "session_id": session_id,
                    "consent_given": True,
                    "current_page": "question_training",
                    "question_training_step": "intro",
                }.items():
                    app.session_state[key] = value
                app.run()

                app.button(key="begin_question").click().run()
                app.text_area(key="question_initial_draft").input(
                    initial_question
                ).run()
                app.button(
                    key="FormSubmitter:question_initial_form-提交我的问题"
                ).click().run()
                app.text_area(key="question_revised_draft").input(
                    revised_question
                ).run()
                app.button(
                    key=(
                        "FormSubmitter:question_revision_form-"
                        "提交修改后的问题"
                    )
                ).click().run()

                self.assertFalse(app.exception)
                events = database.export_event_data(
                    session_id=session_id,
                    module="question",
                )
                self.assertEqual(
                    [event.event_type for event in events],
                    [
                        "stage_enter",
                        "first_submission",
                        "hint_shown",
                        "revision_submission",
                        "stage_complete",
                    ],
                )
                by_type = {event.event_type: event for event in events}
                self.assertEqual(
                    by_type["hint_shown"].hint_type,
                    "question_refinement",
                )
                self.assertEqual(
                    by_type["hint_shown"].difficulty_type,
                    "testability",
                )


if __name__ == "__main__":
    unittest.main()
