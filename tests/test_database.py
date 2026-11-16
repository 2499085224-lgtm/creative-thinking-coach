"""SQLite数据库服务测试。

所有测试使用临时数据库，不修改正式 data/creative_training.db。
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from src.database import (
    ExportRow,
    SessionProgress,
    StudentCodeValidationError,
    TrainingDatabase,
    TrainingSaveError,
)


def _make_test_db() -> tuple[TrainingDatabase, str]:
    """创建使用临时文件的 TrainingDatabase。"""

    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    db = TrainingDatabase(path)
    db.init_database()
    return db, path


class DatabaseInitTest(unittest.TestCase):
    def setUp(self) -> None:
        self._db, self._path = _make_test_db()

    def tearDown(self) -> None:
        os.unlink(self._path)

    def test_init_creates_tables(self) -> None:
        with self._db._connect() as conn:
            tables = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        table_names = {row["name"] for row in tables}
        self.assertIn("students", table_names)
        self.assertIn("training_sessions", table_names)
        self.assertIn("training_responses", table_names)
        self.assertIn("hint_records", table_names)
        self.assertIn("analysis_records", table_names)
        self.assertIn("transfer_records", table_names)

    def test_duplicate_init_does_not_error(self) -> None:
        self._db.init_database()
        self._db.init_database()

    def test_indexes_created(self) -> None:
        with self._db._connect() as conn:
            indexes = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND name LIKE 'idx_%'"
            ).fetchall()
        self.assertGreaterEqual(len(indexes), 5)


class StudentCodeTest(unittest.TestCase):
    def setUp(self) -> None:
        self._db, self._path = _make_test_db()

    def tearDown(self) -> None:
        os.unlink(self._path)

    def test_create_student(self) -> None:
        sid, code = self._db.get_or_create_student("S001")
        self.assertEqual(code, "S001")
        self.assertIsInstance(sid, int)
        self.assertGreater(sid, 0)

    def test_same_code_no_duplicate(self) -> None:
        sid1, code1 = self._db.get_or_create_student("S001")
        sid2, code2 = self._db.get_or_create_student("s001")
        self.assertEqual(sid1, sid2)
        self.assertEqual(code1, code2)
        self.assertEqual(code1, "S001")

    def test_invalid_code_short(self) -> None:
        with self.assertRaises(StudentCodeValidationError):
            self._db.get_or_create_student("AB")

    def test_invalid_code_empty(self) -> None:
        with self.assertRaises(StudentCodeValidationError):
            self._db.get_or_create_student("")

    def test_invalid_code_too_long(self) -> None:
        with self.assertRaises(StudentCodeValidationError):
            self._db.get_or_create_student("A" * 31)

    def test_invalid_code_with_special_chars(self) -> None:
        with self.assertRaises(StudentCodeValidationError):
            self._db.get_or_create_student("S 001!")

    def test_invalid_code_chinese_name(self) -> None:
        with self.assertRaises(StudentCodeValidationError):
            self._db.get_or_create_student("张三")

    def test_code_normalized_to_uppercase(self) -> None:
        sid, code = self._db.get_or_create_student("s001")
        self.assertEqual(code, "S001")

    def test_code_with_dashes_and_underscores(self) -> None:
        sid, code = self._db.get_or_create_student("S-test_001")
        self.assertEqual(code, "S-TEST_001")


class TrainingSessionTest(unittest.TestCase):
    def setUp(self) -> None:
        self._db, self._path = _make_test_db()
        self._sid, _ = self._db.get_or_create_student("S001")

    def tearDown(self) -> None:
        os.unlink(self._path)

    def test_create_session(self) -> None:
        session_id = self._db.create_training_session(
            self._sid, "apple_browning"
        )
        self.assertEqual(len(session_id), 32)

    def test_get_latest_incomplete_session(self) -> None:
        self._db.create_training_session(self._sid, "apple_browning")
        result = self._db.get_latest_incomplete_session(self._sid)
        self.assertIsNotNone(result)
        self.assertIsInstance(result, SessionProgress)
        self.assertEqual(result.student_code, "S001")
        self.assertEqual(result.scenario_id, "apple_browning")
        self.assertEqual(result.status, "in_progress")

    def test_no_incomplete_session_initially(self) -> None:
        result = self._db.get_latest_incomplete_session(self._sid)
        self.assertIsNone(result)

    def test_no_incomplete_for_different_student(self) -> None:
        self._db.create_training_session(self._sid, "apple_browning")
        sid2, _ = self._db.get_or_create_student("S002")
        result = self._db.get_latest_incomplete_session(sid2)
        self.assertIsNone(result)

    def test_update_session_status_completed(self) -> None:
        session_id = self._db.create_training_session(
            self._sid, "apple_browning"
        )
        self._db.update_session_status(session_id, "completed")
        progress = self._db.load_session_progress(session_id)
        self.assertEqual(progress.status, "completed")
        self.assertIsNotNone(progress.completed_at)

    def test_update_session_status_abandoned(self) -> None:
        session_id = self._db.create_training_session(
            self._sid, "apple_browning"
        )
        self._db.update_session_status(session_id, "abandoned")
        progress = self._db.load_session_progress(session_id)
        self.assertEqual(progress.status, "abandoned")

    def test_invalid_status_rejected(self) -> None:
        session_id = self._db.create_training_session(
            self._sid, "apple_browning"
        )
        with self.assertRaises(TrainingSaveError):
            self._db.update_session_status(session_id, "invalid_status")

    def test_load_nonexistent_session(self) -> None:
        from src.database import SessionNotFoundError

        with self.assertRaises(SessionNotFoundError):
            self._db.load_session_progress("nonexistent_id")


class TrainingResponseTest(unittest.TestCase):
    def setUp(self) -> None:
        self._db, self._path = _make_test_db()
        sid, _ = self._db.get_or_create_student("S001")
        self._session_id = self._db.create_training_session(
            sid, "apple_browning"
        )

    def tearDown(self) -> None:
        os.unlink(self._path)

    def test_save_initial_response(self) -> None:
        rid = self._db.save_response(
            self._session_id,
            module="divergent",
            stage="initial",
            answer_text="苹果变色与氧化有关",
        )
        self.assertIsInstance(rid, int)
        self.assertGreater(rid, 0)

    def test_save_revision_response(self) -> None:
        rid = self._db.save_response(
            self._session_id,
            module="divergent",
            stage="revision",
            answer_text="苹果变色与氧化有关，可能涉及酶的作用",
        )
        self.assertGreater(rid, 0)

    def test_save_logic_response(self) -> None:
        rid = self._db.save_response(
            self._session_id,
            module="logic",
            stage="initial",
            answer_text="苹果切开 → 接触氧气 → 变色",
        )
        self.assertGreater(rid, 0)

    def test_save_question_response(self) -> None:
        rid = self._db.save_response(
            self._session_id,
            module="question",
            stage="initial",
            answer_text="苹果切开后为什么会变色？",
        )
        self.assertGreater(rid, 0)

    def test_invalid_module_rejected(self) -> None:
        with self.assertRaises(TrainingSaveError):
            self._db.save_response(
                self._session_id,
                module="invalid_module",
                stage="initial",
                answer_text="test",
            )

    def test_invalid_stage_rejected(self) -> None:
        with self.assertRaises(TrainingSaveError):
            self._db.save_response(
                self._session_id,
                module="divergent",
                stage="invalid_stage",
                answer_text="test",
            )

    def test_save_response_with_special_chars(self) -> None:
        special_text = "苹果变色\n\"引号\" & <html> 苹果"
        rid = self._db.save_response(
            self._session_id,
            module="divergent",
            stage="initial",
            answer_text=special_text,
        )
        self.assertGreater(rid, 0)

        progress = self._db.load_session_progress(self._session_id)
        self.assertEqual(progress.initial_answer, special_text)

    def test_load_progress_restores_answers(self) -> None:
        self._db.save_response(
            self._session_id,
            module="divergent",
            stage="initial",
            answer_text="初始联想",
        )
        self._db.save_response(
            self._session_id,
            module="divergent",
            stage="revision",
            answer_text="修改后联想",
        )
        self._db.save_response(
            self._session_id,
            module="logic",
            stage="initial",
            answer_text="A → B",
        )
        self._db.save_response(
            self._session_id,
            module="question",
            stage="initial",
            answer_text="为什么？",
        )

        progress = self._db.load_session_progress(self._session_id)
        self.assertEqual(progress.initial_answer, "初始联想")
        self.assertEqual(progress.revised_answer, "修改后联想")
        self.assertEqual(progress.logic_initial_chain, "A → B")
        self.assertEqual(progress.question_initial, "为什么？")

    def test_determine_current_step(self) -> None:
        step = TrainingDatabase._determine_current_step(
            initial_answer="",
            revised_answer="",
            logic_initial_chain="",
            logic_revised_chain="",
            question_initial="",
            question_revised="",
        )
        self.assertEqual(step, "intro")

        step = TrainingDatabase._determine_current_step(
            initial_answer="answer",
            revised_answer="",
            logic_initial_chain="",
            logic_revised_chain="",
            question_initial="",
            question_revised="",
        )
        self.assertEqual(step, "initial_feedback")

        step = TrainingDatabase._determine_current_step(
            initial_answer="answer",
            revised_answer="revised",
            logic_initial_chain="",
            logic_revised_chain="",
            question_initial="",
            question_revised="",
        )
        self.assertEqual(step, "revision_feedback")

        step = TrainingDatabase._determine_current_step(
            initial_answer="",
            revised_answer="",
            logic_initial_chain="chain",
            logic_revised_chain="",
            question_initial="",
            question_revised="",
        )
        self.assertEqual(step, "logic_training")

        step = TrainingDatabase._determine_current_step(
            initial_answer="",
            revised_answer="",
            logic_initial_chain="chain",
            logic_revised_chain="revised chain",
            question_initial="",
            question_revised="",
        )
        self.assertEqual(step, "logic_revision")

        step = TrainingDatabase._determine_current_step(
            initial_answer="",
            revised_answer="",
            logic_initial_chain="",
            logic_revised_chain="",
            question_initial="q",
            question_revised="",
        )
        self.assertEqual(step, "question_revision")

        step = TrainingDatabase._determine_current_step(
            initial_answer="",
            revised_answer="",
            logic_initial_chain="",
            logic_revised_chain="",
            question_initial="q",
            question_revised="rq",
        )
        self.assertEqual(step, "summary")


class ResponseAttemptTest(unittest.TestCase):
    def setUp(self) -> None:
        self._db, self._path = _make_test_db()
        sid, _ = self._db.get_or_create_student("S001")
        self._session_id = self._db.create_training_session(
            sid, "apple_browning"
        )

    def tearDown(self) -> None:
        os.unlink(self._path)

    def _rows(self, module: str, stage: str) -> list[dict]:
        with self._db._connect() as conn:
            return [
                dict(row)
                for row in conn.execute(
                    "SELECT attempt_number, answer_text "
                    "FROM training_responses "
                    "WHERE session_id = ? AND module = ? AND stage = ? "
                    "ORDER BY id",
                    (self._session_id, module, stage),
                ).fetchall()
            ]

    def test_attempt_number_increments_within_same_stage(self) -> None:
        first_id = self._db.save_response(
            self._session_id, "divergent", "initial", "第一次回答"
        )
        second_id = self._db.save_response(
            self._session_id, "divergent", "initial", "第二次回答"
        )
        self.assertNotEqual(first_id, second_id)
        rows = self._rows("divergent", "initial")
        self.assertEqual(
            [row["attempt_number"] for row in rows],
            [1, 2],
        )
        self.assertEqual(
            [row["answer_text"] for row in rows],
            ["第一次回答", "第二次回答"],
        )

    def test_different_stage_and_module_start_from_one(self) -> None:
        self._db.save_response(
            self._session_id, "divergent", "initial", "第一阶段初稿"
        )
        self._db.save_response(
            self._session_id, "divergent", "initial", "第一阶段新稿"
        )
        self._db.save_response(
            self._session_id, "divergent", "revision", "修改稿"
        )
        self._db.save_response(
            self._session_id, "logic", "initial", "苹果切开 → 变色"
        )

        self.assertEqual(
            [row["attempt_number"] for row in self._rows(
                "divergent", "revision"
            )],
            [1],
        )
        self.assertEqual(
            [row["attempt_number"] for row in self._rows(
                "logic", "initial"
            )],
            [1],
        )

    def test_identical_latest_answer_is_not_saved_twice(self) -> None:
        first_id = self._db.save_response(
            self._session_id, "divergent", "initial", "相同回答"
        )
        duplicate_id = self._db.save_response(
            self._session_id, "divergent", "initial", "相同回答"
        )
        self.assertEqual(first_id, duplicate_id)
        rows = self._rows("divergent", "initial")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["attempt_number"], 1)

        self._db.save_response(
            self._session_id, "divergent", "initial", "新的回答"
        )
        third_id = self._db.save_response(
            self._session_id, "divergent", "initial", "相同回答"
        )
        self.assertNotEqual(third_id, first_id)
        self.assertEqual(
            [row["attempt_number"] for row in self._rows(
                "divergent", "initial"
            )],
            [1, 2, 3],
        )


class HintRecordTest(unittest.TestCase):
    def setUp(self) -> None:
        self._db, self._path = _make_test_db()
        sid, _ = self._db.get_or_create_student("S001")
        self._session_id = self._db.create_training_session(
            sid, "apple_browning"
        )

    def tearDown(self) -> None:
        os.unlink(self._path)

    def test_save_hint(self) -> None:
        rid = self._db.save_hint(
            self._session_id,
            module="divergent",
            hint_level=1,
            hint_text="试试从不同角度思考这个现象",
            focus="概念扩展",
        )
        self.assertGreater(rid, 0)

    def test_save_hint_updates_highest_level(self) -> None:
        self._db.save_hint(
            self._session_id,
            module="divergent",
            hint_level=1,
            hint_text="level 1",
        )
        self._db.save_hint(
            self._session_id,
            module="divergent",
            hint_level=3,
            hint_text="level 3",
        )
        progress = self._db.load_session_progress(self._session_id)
        self.assertEqual(progress.highest_hint_level, 3)


class AnalysisRecordTest(unittest.TestCase):
    def setUp(self) -> None:
        self._db, self._path = _make_test_db()
        sid, _ = self._db.get_or_create_student("S001")
        self._session_id = self._db.create_training_session(
            sid, "apple_browning"
        )

    def tearDown(self) -> None:
        os.unlink(self._path)

    def test_save_analysis_dict(self) -> None:
        analysis = {
            "analysis_type": "divergent_initial",
            "strength": "多角度联想",
            "hint": "继续扩展",
        }
        rid = self._db.save_analysis(
            self._session_id,
            module="divergent",
            analysis_type="divergent_initial",
            analysis_data=analysis,
        )
        self.assertGreater(rid, 0)

        progress = self._db.load_session_progress(self._session_id)
        self.assertIn("strength", progress.initial_analysis_json)

    def test_save_analysis_json_string(self) -> None:
        analysis_str = json.dumps(
            {"analysis_type": "divergent_initial", "strength": "good"},
            ensure_ascii=False,
        )
        rid = self._db.save_analysis(
            self._session_id,
            module="divergent",
            analysis_type="divergent_initial",
            analysis_data=analysis_str,
        )
        self.assertGreater(rid, 0)

    def test_save_analysis_invalid_json_raises(self) -> None:
        with self.assertRaises(TrainingSaveError):
            self._db.save_analysis(
                self._session_id,
                module="divergent",
                analysis_type="divergent_initial",
                analysis_data="{invalid json}",
            )

    def test_invalid_analysis_type_rejected(self) -> None:
        with self.assertRaises(TrainingSaveError):
            self._db.save_analysis(
                self._session_id,
                module="divergent",
                analysis_type="invalid_type",
                analysis_data={"test": "data"},
            )


class SessionRecoveryTest(unittest.TestCase):
    def setUp(self) -> None:
        self._db, self._path = _make_test_db()
        sid, _ = self._db.get_or_create_student("S001")
        self._session_id = self._db.create_training_session(
            sid, "apple_browning"
        )

    def tearDown(self) -> None:
        os.unlink(self._path)

    def test_restore_incomplete_session(self) -> None:
        self._db.save_response(
            self._session_id,
            module="divergent",
            stage="initial",
            answer_text="学生的初始联想答案",
        )
        self._db.save_hint(
            self._session_id,
            module="divergent",
            hint_level=1,
            hint_text="试试从不同角度思考",
        )
        self._db.update_session_status(self._session_id, "completed")

        progress = self._db.load_session_progress(self._session_id)
        self.assertEqual(progress.initial_answer, "学生的初始联想答案")
        self.assertEqual(progress.status, "completed")
        self.assertEqual(progress.highest_hint_level, 1)

    def test_new_session_preserves_old(self) -> None:
        sid, _ = self._db.get_or_create_student("S001")
        old_session = self._db.create_training_session(
            sid, "apple_browning"
        )
        self._db.save_response(
            old_session,
            module="divergent",
            stage="initial",
            answer_text="旧训练答案",
        )
        self._db.update_session_status(old_session, "completed")

        new_session = self._db.create_training_session(
            sid, "apple_browning"
        )
        self.assertNotEqual(old_session, new_session)

        old_progress = self._db.load_session_progress(old_session)
        new_progress = self._db.load_session_progress(new_session)
        self.assertEqual(old_progress.initial_answer, "旧训练答案")
        self.assertEqual(new_progress.initial_answer, "")

    def test_complete_session_status(self) -> None:
        sid, _ = self._db.get_or_create_student("S001")
        session_id = self._db.create_training_session(
            sid, "apple_browning"
        )
        self._db.save_transfer_result(
            session_id,
            concept_answer="迁移概念",
            logic_answer="迁移逻辑",
            question_answer="迁移问题",
            summary={"completed": True},
        )
        self._db.update_session_status(session_id, "completed")

        progress = self._db.load_session_progress(session_id)
        self.assertEqual(progress.status, "completed")
        self.assertTrue(progress.transfer_completed)


class TransferRecordTest(unittest.TestCase):
    def setUp(self) -> None:
        self._db, self._path = _make_test_db()
        sid, _ = self._db.get_or_create_student("S001")
        self._session_id = self._db.create_training_session(
            sid, "apple_browning"
        )

    def tearDown(self) -> None:
        os.unlink(self._path)

    def test_save_transfer_result(self) -> None:
        rid = self._db.save_transfer_result(
            self._session_id,
            concept_answer="迁移联想",
            logic_answer="迁移逻辑链",
            question_answer="迁移问题",
            summary={"status": "completed"},
        )
        self.assertGreater(rid, 0)

        progress = self._db.load_session_progress(self._session_id)
        self.assertTrue(progress.transfer_completed)


class ExportTest(unittest.TestCase):
    def setUp(self) -> None:
        self._db, self._path = _make_test_db()

    def tearDown(self) -> None:
        os.unlink(self._path)

    def _create_completed_session(
        self, student_code: str = "S001"
    ) -> str:
        sid, _ = self._db.get_or_create_student(student_code)
        session_id = self._db.create_training_session(
            sid, "apple_browning", app_version="0.7.0"
        )
        self._db.save_response(
            session_id,
            module="divergent",
            stage="initial",
            answer_text="初始联想内容",
        )
        self._db.save_response(
            session_id,
            module="divergent",
            stage="revision",
            answer_text="修改后联想",
        )
        self._db.save_response(
            session_id,
            module="logic",
            stage="initial",
            answer_text="苹果切开 → 变色",
        )
        self._db.save_response(
            session_id,
            module="logic",
            stage="revision",
            answer_text="苹果切开 → 接触氧气 → 变色",
        )
        self._db.save_response(
            session_id,
            module="question",
            stage="initial",
            answer_text="苹果切开后为什么会变色？",
        )
        self._db.save_response(
            session_id,
            module="question",
            stage="revision",
            answer_text="在不同温度下，苹果切面的变色速度是否不同？",
        )
        self._db.update_session_status(session_id, "completed")
        return session_id

    def test_export_csv_contains_data(self) -> None:
        self._create_completed_session("S001")
        rows = self._db.export_session_data()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.student_code, "S001")
        self.assertEqual(row.scenario_id, "apple_browning")
        self.assertEqual(row.status, "completed")
        self.assertEqual(row.initial_answer, "初始联想内容")
        self.assertEqual(row.revised_answer, "修改后联想")
        self.assertEqual(row.app_version, "0.7.0")

        csv_content = TrainingDatabase.rows_to_csv(rows)
        self.assertIn("student_code", csv_content)
        self.assertIn("S001", csv_content)
        self.assertIn("初始联想内容", csv_content)

    def test_export_json_contains_data(self) -> None:
        self._create_completed_session("S001")
        rows = self._db.export_session_data()
        json_content = TrainingDatabase.rows_to_json(rows)
        data = json.loads(json_content)
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["student_code"], "S001")
        self.assertIn("初始联想内容", data[0]["initial_answer"])

    def test_export_csv_with_filters(self) -> None:
        self._create_completed_session("S001")
        self._create_completed_session("S002")

        rows = self._db.export_session_data(student_code="S001")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].student_code, "S001")

    def test_export_csv_no_api_key_leak(self) -> None:
        self._create_completed_session("S001")
        rows = self._db.export_session_data()
        csv_content = TrainingDatabase.rows_to_csv(rows)
        self.assertNotIn("api_key", csv_content)
        self.assertNotIn("DEEPSEEK", csv_content)

    def test_export_multiple_sessions(self) -> None:
        self._create_completed_session("S001")
        self._create_completed_session("S002")
        rows = self._db.export_session_data()
        self.assertEqual(len(rows), 2)

    def test_export_in_progress_session(self) -> None:
        sid, _ = self._db.get_or_create_student("S003")
        self._db.create_training_session(sid, "apple_browning")
        rows = self._db.export_session_data(status="in_progress")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].status, "in_progress")

    def test_export_csv_empty(self) -> None:
        rows = self._db.export_session_data()
        csv_content = TrainingDatabase.rows_to_csv(rows)
        self.assertIn("student_code", csv_content)

    def test_rows_to_json_empty(self) -> None:
        rows: list[ExportRow] = []
        json_content = TrainingDatabase.rows_to_json(rows)
        data = json.loads(json_content)
        self.assertEqual(data, [])

    def test_export_does_not_include_system_prompts(self) -> None:
        self._create_completed_session("S001")
        rows = self._db.export_session_data()
        csv_content = TrainingDatabase.rows_to_csv(rows)
        self.assertNotIn("system prompt", csv_content.lower())
        self.assertNotIn("系统提示词", csv_content)


class SecurityTest(unittest.TestCase):
    def setUp(self) -> None:
        self._db, self._path = _make_test_db()
        sid, _ = self._db.get_or_create_student("S001")
        self._session_id = self._db.create_training_session(
            sid, "apple_browning"
        )

    def tearDown(self) -> None:
        os.unlink(self._path)

    def test_sql_injection_in_student_code_prevented(self) -> None:
        with self.assertRaises(StudentCodeValidationError):
            self._db.get_or_create_student("S001; DROP TABLE students;--")

    def test_sql_injection_in_answer_text_prevented(self) -> None:
        malicious_text = "正常回答'; DROP TABLE training_responses;--"
        rid = self._db.save_response(
            self._session_id,
            module="divergent",
            stage="initial",
            answer_text=malicious_text,
        )
        self.assertGreater(rid, 0)

        progress = self._db.load_session_progress(self._session_id)
        self.assertEqual(progress.initial_answer, malicious_text)

        with self._db._connect() as conn:
            tables = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        table_names = {row["name"] for row in tables}
        self.assertIn("training_responses", table_names)


class ExitBehaviorTest(unittest.TestCase):
    def setUp(self) -> None:
        self._db, self._path = _make_test_db()
        sid, _ = self._db.get_or_create_student("S001")
        self._session_id = self._db.create_training_session(
            sid, "apple_browning"
        )

    def tearDown(self) -> None:
        os.unlink(self._path)

    def test_exit_preserves_database_record(self) -> None:
        self._db.save_response(
            self._session_id,
            module="divergent",
            stage="initial",
            answer_text="学生答案",
        )
        self._db.update_session_status(self._session_id, "abandoned")

        progress = self._db.load_session_progress(self._session_id)
        self.assertEqual(progress.status, "abandoned")
        self.assertEqual(progress.initial_answer, "学生答案")

    def test_data_directory_exists(self) -> None:
        db = TrainingDatabase()
        self.assertTrue(Path(db._db_path).parent.exists())


if __name__ == "__main__":
    unittest.main()
