"""分析结果写入 analysis_records 的无网络测试（临时 SQLite）。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

import src.database as database_module
from src.database import TrainingDatabase
from src.response_models import (
    InitialAnalysis,
    LogicChainFocusLink,
    LogicChainInitialAnalysis,
    LogicChainLinkReview,
    QuestionInitialAnalysis,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _initial_analysis() -> InitialAnalysis:
    return InitialAnalysis(
        analysis_type="initial",
        is_answer_valid=True,
        mentioned_concepts=("空气", "颜色变化"),
        identified_perspectives=("现象角度",),
        strength="你写出了可以继续建立联系的内容。",
        growth_point="还可以尝试换一个思考角度。",
        hint_level=1,
        hint="试着换一个角度，再联想一个相关的科学知识。",
        encouragement="继续保留自己的想法。",
        needs_revision=True,
    )


def _logic_initial_analysis() -> LogicChainInitialAnalysis:
    return LogicChainInitialAnalysis(
        analysis_type="logic_chain_initial",
        is_answer_valid=True,
        chain_status="partial",
        step_count=3,
        overall_observation="本地解析识别出3个步骤。",
        link_reviews=(
            LogicChainLinkReview(
                from_index=1,
                to_index=2,
                status="unclear",
                comment="这两个相邻步骤的联系还可以说明得更清楚。",
            ),
        ),
        strength="你已经尝试按顺序组织步骤。",
        focus_link=LogicChainFocusLink(1, 2),
        growth_point="本轮先把这一处相邻连接说明得更清楚。",
        hint_level=1,
        hint="请检查这两个相邻步骤之间的联系。",
        needs_revision=True,
    )


def _question_initial_analysis() -> QuestionInitialAnalysis:
    return QuestionInitialAnalysis(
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


def _environment(database_path: str) -> dict[str, str]:
    return {
        "DEEPSEEK_API_KEY": "unit-test-placeholder",
        "DEEPSEEK_BASE_URL": "https://api.deepseek.com",
        "DEEPSEEK_MODEL": "deepseek-v4-flash",
        "PREVIEW_MODE": "false",
        "PERSIST_TRAINING_DATA": "true",
        "RESEARCHER_EXPORT_ENABLED": "false",
        "DATABASE_PATH": database_path,
    }


@contextmanager
def _temporary_database():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    original_path = database_module.DEFAULT_DB_PATH
    database_module.DEFAULT_DB_PATH = Path(path)
    database = TrainingDatabase(path)
    database.init_database()
    try:
        yield path, database
    finally:
        database_module.DEFAULT_DB_PATH = original_path
        for suffix in ("", "-wal", "-shm"):
            try:
                os.remove(path + suffix)
            except FileNotFoundError:
                pass


class AnalysisPersistenceTest(unittest.TestCase):
    """通过页面流程验证三类分析结果真正写入临时数据库。"""

    def setUp(self) -> None:
        from src import config as config_module

        config_module._SECRETS_CACHE = None

    def _create_app(self) -> AppTest:
        return AppTest.from_file(
            str(PROJECT_ROOT / "app.py"),
            default_timeout=15,
        )

    def _create_session(
        self,
        database: TrainingDatabase,
    ) -> tuple[int, str]:
        student_id, _ = database.get_or_create_student("S001")
        session_id = database.create_training_session(
            student_id,
            "apple_browning_001",
        )
        return student_id, session_id

    def _start_app(
        self,
        database_path: str,
        *,
        student_id: int,
        session_id: str,
        page: str,
        step: str,
    ) -> AppTest:
        app = self._create_app().run()
        for key, value in {
            "student_code": "S001",
            "student_id": student_id,
            "session_id": session_id,
            "consent_given": True,
            "current_page": page,
            "training_step": step,
            "logic_training_step": step,
            "question_training_step": step,
        }.items():
            app.session_state[key] = value
        app.run()
        return app

    def _analysis_rows(self, database: TrainingDatabase) -> list:
        with database._connect() as connection:
            return list(
                connection.execute(
                    "SELECT module, analysis_type, analysis_json "
                    "FROM analysis_records ORDER BY id"
                ).fetchall()
            )

    def test_divergent_analysis_is_saved_as_json(self) -> None:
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
                    path,
                    student_id=student_id,
                    session_id=session_id,
                    page="training",
                    step="initial_answer",
                )
                app.text_area(key="initial_answer_draft").input(
                    "我想到了空气和颜色变化。"
                ).run()
                app.button(
                    key="FormSubmitter:initial_answer_form-提交我的联想"
                ).click().run()

                self.assertFalse(app.exception)
                rows = self._analysis_rows(database)
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["module"], "divergent")
                self.assertEqual(
                    rows[0]["analysis_type"],
                    "divergent_initial",
                )
                payload = json.loads(rows[0]["analysis_json"])
                self.assertEqual(payload["analysis_type"], "initial")
                self.assertIn("空气", payload["mentioned_concepts"])

    def test_logic_analysis_is_saved_as_json(self) -> None:
        with _temporary_database() as (path, database):
            student_id, session_id = self._create_session(database)
            with (
                patch.dict(os.environ, _environment(path), clear=False),
                patch(
                    "src.convergent_training.analyze_initial_chain",
                    return_value=_logic_initial_analysis(),
                ),
            ):
                app = self._start_app(
                    path,
                    student_id=student_id,
                    session_id=session_id,
                    page="logic_training",
                    step="initial_answer",
                )
                app.text_area(key="logic_initial_chain_draft").input(
                    "苹果切开 → 里面发生变化 → 颜色变深"
                ).run()
                app.button(
                    key="FormSubmitter:logic_initial_form-提交逻辑链"
                ).click().run()

                self.assertFalse(app.exception)
                rows = self._analysis_rows(database)
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["module"], "logic")
                self.assertEqual(
                    rows[0]["analysis_type"],
                    "logic_chain_initial",
                )
                payload = json.loads(rows[0]["analysis_json"])
                self.assertEqual(
                    payload["analysis_type"],
                    "logic_chain_initial",
                )
                self.assertIn("相邻步骤", payload["hint"])

    def test_question_analysis_is_saved_as_json(self) -> None:
        with _temporary_database() as (path, database):
            student_id, session_id = self._create_session(database)
            with (
                patch.dict(os.environ, _environment(path), clear=False),
                patch(
                    "src.question_training.analyze_initial_question",
                    return_value=_question_initial_analysis(),
                ),
            ):
                app = self._start_app(
                    path,
                    student_id=student_id,
                    session_id=session_id,
                    page="question_training",
                    step="initial_answer",
                )
                app.text_area(key="question_initial_draft").input(
                    "苹果切开后为什么会变色？"
                ).run()
                app.button(
                    key="FormSubmitter:question_initial_form-提交我的问题"
                ).click().run()

                self.assertFalse(app.exception)
                rows = self._analysis_rows(database)
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["module"], "question")
                self.assertEqual(
                    rows[0]["analysis_type"],
                    "question_initial",
                )
                payload = json.loads(rows[0]["analysis_json"])
                self.assertEqual(payload["analysis_type"], "question_initial")
                self.assertIn("问题", payload["question_summary"])

    def test_analysis_save_failure_does_not_crash_or_leak_details(self) -> None:
        sentinel = "内部错误 C:\\secret\\db 学生隐私答案 sk-test-secret"
        with _temporary_database() as (path, database):
            student_id, session_id = self._create_session(database)
            with (
                patch.dict(os.environ, _environment(path), clear=False),
                patch(
                    "src.divergent_training.analyze_initial_answer",
                    return_value=_initial_analysis(),
                ),
                patch(
                    "src.database.TrainingDatabase.save_analysis",
                    side_effect=RuntimeError(sentinel),
                ),
            ):
                app = self._start_app(
                    path,
                    student_id=student_id,
                    session_id=session_id,
                    page="training",
                    step="initial_answer",
                )
                app.text_area(key="initial_answer_draft").input(
                    "我想到了空气和颜色变化。"
                ).run()
                app.button(
                    key="FormSubmitter:initial_answer_form-提交我的联想"
                ).click().run()

                self.assertFalse(app.exception)
                self.assertEqual(
                    app.session_state["training_step"],
                    "initial_feedback",
                )
                self.assertEqual(
                    app.session_state["analysis_save_failure_count"],
                    1,
                )
                self.assertEqual(self._analysis_rows(database), [])

                visible_text = []
                for attribute in (
                    "error",
                    "warning",
                    "text",
                    "caption",
                    "code",
                ):
                    visible_text.extend(
                        item.value for item in getattr(app, attribute)
                    )
                combined = "\n".join(visible_text)
                for forbidden in (
                    "C:\\secret",
                    "学生隐私答案",
                    "sk-test-secret",
                    "Traceback",
                    "RuntimeError",
                ):
                    self.assertNotIn(forbidden, combined)
                self.assertIn("看看已经想到的内容", app.title[0].value)


if __name__ == "__main__":
    unittest.main()
