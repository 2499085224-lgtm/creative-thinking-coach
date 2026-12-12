"""研究数据层测试：研究配置、分组、过程记录、评分、审计与导出。"""

from __future__ import annotations

import csv
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from src.database import SCHEMA_VERSION, TrainingDatabase
from src.research.models import PHASES
from src.research.rubrics import PROCESS_RUBRIC_ID, TRANSFER_RUBRIC_ID, TRANSFER_RUBRIC
from src.research.store import (
    DuplicateParticipantError,
    ResearchStore,
    ResearchValidationError,
    ScoreValidationError,
    StudyNotFoundError,
    validate_participant_code,
)
from src.scaffold.service import ScaffoldResult


class MigrationTest(unittest.TestCase):
    def test_new_database_reaches_current_schema(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = TrainingDatabase(Path(tmp) / "test.db")
            db.init_database()
            with db._connect() as conn:
                versions = {
                    row["version"]
                    for row in conn.execute(
                        "SELECT version FROM schema_migrations"
                    ).fetchall()
                }
                tables = {
                    row["name"]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                }
        self.assertEqual(versions, set(range(1, SCHEMA_VERSION + 1)))
        for table in (
            "studies",
            "participants",
            "research_runs",
            "research_responses",
            "research_hints",
            "research_events",
            "rubric_versions",
            "score_items",
            "score_arbitrations",
            "audit_log",
        ):
            self.assertIn(table, tables)

    def test_legacy_v1_database_upgrades_without_losing_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "legacy.db"
            legacy = sqlite3.connect(path)
            legacy.executescript(
                """
                CREATE TABLE students (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    student_code TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    last_active_at TEXT NOT NULL
                );
                CREATE TABLE schema_migrations (
                    version INTEGER PRIMARY KEY,
                    applied_at TEXT NOT NULL
                );
                INSERT INTO schema_migrations VALUES (1, '2026-01-01T00:00:00+00:00');
                INSERT INTO students VALUES (1, 'S001', '2026-01-01', '2026-01-01');
                """
            )
            legacy.commit()
            legacy.close()

            db = TrainingDatabase(path)
            db.init_database()
            with db._connect() as conn:
                student = conn.execute("SELECT * FROM students").fetchone()
                versions = {
                    row["version"]
                    for row in conn.execute(
                        "SELECT version FROM schema_migrations"
                    ).fetchall()
                }
        self.assertEqual(student["student_code"], "S001")
        self.assertEqual(versions, set(range(1, SCHEMA_VERSION + 1)))

    def test_init_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = TrainingDatabase(Path(tmp) / "test.db")
            db.init_database()
            db.init_database()
            with db._connect() as conn:
                count = conn.execute("SELECT COUNT(*) AS c FROM schema_migrations").fetchone()["c"]
        self.assertEqual(count, SCHEMA_VERSION)


class StoreFixture(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "research.db"
        self.store = ResearchStore(db_path=self.db_path)
        self.study = self.store.create_study("测试研究", config={"scaffold_source": "template"})
        self.batch = self.store.create_batch(self.study.id, "第一批")
        self.alpha = self.store.add_participant(
            self.study.id, "p001", batch_id=self.batch.id, group_name="experiment"
        )
        self.beta = self.store.add_participant(
            self.study.id, "P002", group_name="control"
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _run(self, participant_id: int, phase: str = "training", task: str = "apple") -> str:
        run = self.store.start_run(
            self.study.id, participant_id, phase, task, scenario_title="苹果褐变"
        )
        return run.id

    def _hint(self, run_id: str, step: str = "concept", code: str = "D1-1", level: int = 1, message: str = "提示") -> None:
        self.store.save_hint(
            run_id,
            step,
            ScaffoldResult(
                code=code,
                level=level,
                message=message,
                focus="关注苹果变化",
                evidence=("苹果",),
                source="template",
                reason="first_difficulty",
                model_name="mock",
            ),
            answer_text="苹果 果皮 变色",
        )


class StudyAndParticipantTest(StoreFixture):
    def test_create_and_update_study(self) -> None:
        self.assertEqual(self.study.status, "draft")
        updated = self.store.update_study(
            self.study.id, title="新标题", status="active", config={"support_condition": "no_ai"}
        )
        self.assertEqual(updated.title, "新标题")
        self.assertEqual(updated.status, "active")
        self.assertEqual(updated.config["support_condition"], "no_ai")
        self.assertEqual(updated.config["scaffold_source"], "template")
        self.assertEqual(len(self.store.list_studies()), 1)

    def test_invalid_study_inputs(self) -> None:
        with self.assertRaises(ResearchValidationError):
            self.store.create_study("")
        with self.assertRaises(ResearchValidationError):
            self.store.update_study(self.study.id, status="paused")
        with self.assertRaises(StudyNotFoundError):
            self.store.get_study("missing")

    def test_participant_code_validation_and_duplicates(self) -> None:
        self.assertEqual(validate_participant_code(" p001 "), "P001")
        for bad in ("", "含中文编号", "P 001", "P.001"):
            with self.assertRaises(ResearchValidationError):
                validate_participant_code(bad)
        with self.assertRaises(DuplicateParticipantError):
            self.store.add_participant(self.study.id, "P001")
        with self.assertRaises(ResearchValidationError):
            self.store.add_participant(self.study.id, "P003", group_name="other")
        with self.assertRaises(ResearchValidationError):
            self.store.add_participant(self.study.id, "P003", batch_id="missing")

    def test_balanced_group_assignment(self) -> None:
        started = self.store.get_participant(self.alpha.id)
        self.assertEqual(started.group_name, "experiment")
        self.assertEqual(self.store.get_participant(self.beta.id).group_name, "control")
        third = self.store.add_participant(self.study.id, "P003")
        assigned = self.store.assign_group(third.id)
        # 1:1 持平时先进实验组
        self.assertEqual(assigned.group_name, "experiment")
        fourth = self.store.add_participant(self.study.id, "P004")
        assigned = self.store.assign_group(fourth.id)
        self.assertEqual(assigned.group_name, "control")

    def test_set_group_manual_override_is_audited(self) -> None:
        self.store.set_participant_group(self.alpha.id, "control", actor="r1")
        self.assertEqual(self.store.get_participant(self.alpha.id).group_name, "control")
        actions = [entry.action for entry in self.store.audit_entries(limit=20)]
        self.assertIn("participant.set_group", actions)

    def test_list_participants_filters(self) -> None:
        self.assertEqual(len(self.store.list_participants(self.study.id)), 2)
        self.assertEqual(
            len(self.store.list_participants(self.study.id, group_name="experiment")), 1
        )
        self.assertEqual(
            len(self.store.list_participants(self.study.id, batch_id=self.batch.id)), 1
        )

    def test_find_participant_by_code(self) -> None:
        found = self.store.find_participant(self.study.id, " p001 ")
        self.assertIsNotNone(found)
        self.assertEqual(found.id, self.alpha.id)
        self.assertIsNone(self.store.find_participant(self.study.id, "P999"))
        self.assertIsNone(self.store.find_participant(self.study.id, ""))


class RunAndProcessDataTest(StoreFixture):
    def test_run_lifecycle_and_validation(self) -> None:
        run_id = self._run(self.alpha.id)
        run = self.store.get_run(run_id)
        self.assertEqual(run.phase, "training")
        self.assertEqual(run.group_name, "experiment")
        self.assertEqual(run.status, "in_progress")
        completed = self.store.complete_run(run_id)
        self.assertEqual(completed.status, "completed")
        self.assertIsNotNone(completed.completed_at)
        with self.assertRaises(ResearchValidationError):
            self.store.start_run(self.study.id, self.alpha.id, "unknown", "task")
        with self.assertRaises(ResearchValidationError):
            self.store.complete_run(run_id, status="finished")

    def test_response_attempts_and_dedupe(self) -> None:
        run_id = self._run(self.alpha.id)
        first = self.store.save_response(run_id, "concept", "苹果 果皮 变色", duration_seconds=12.5)
        self.assertEqual(first.attempt_number, 1)
        duplicate = self.store.save_response(run_id, "concept", "苹果 果皮 变色")
        self.assertEqual(duplicate.id, first.id)
        second = self.store.save_response(run_id, "concept", "苹果 果皮 变色 酶")
        self.assertEqual(second.attempt_number, 2)
        responses = self.store.responses_for(run_id, "concept")
        self.assertEqual([item.attempt_number for item in responses], [1, 2])
        self.assertEqual(self.store.latest_response(run_id, "concept").answer_text, "苹果 果皮 变色 酶")
        with self.assertRaises(ResearchValidationError):
            self.store.save_response(run_id, "Bad Key", "x")

    def test_hint_history_and_policy_state(self) -> None:
        run_id = self._run(self.alpha.id)
        self._hint(run_id)
        prior = self.store.prior_hints(run_id, "concept")
        self.assertEqual(len(prior), 1)
        self.assertEqual(prior[0].code, "D1-1")
        self.assertTrue(prior[0].answer_fingerprint)
        state = self.store.build_policy_state(run_id, "concept", "concept", "苹果 果皮 变色")
        self.assertEqual(state.current_fingerprint, prior[0].answer_fingerprint)
        self.assertTrue(state.allowed)
        self.assertFalse(
            self.store.build_policy_state(
                run_id, "concept", "concept", "苹果", allowed=False
            ).allowed
        )

    def test_none_hint_not_part_of_history(self) -> None:
        run_id = self._run(self.alpha.id)
        self._hint(run_id, code="NONE", level=0)
        self.assertEqual(self.store.prior_hints(run_id, "concept"), ())

    def test_events_are_idempotent(self) -> None:
        run_id = self._run(self.alpha.id)
        first = self.store.log_event(run_id, "concept:start", "stage_start", step_key="concept")
        second = self.store.log_event(run_id, "concept:start", "stage_start", step_key="concept")
        self.assertEqual(first, second)
        self.assertEqual(len(self.store.events_for(run_id)), 1)

    def test_list_runs_filters_and_counts(self) -> None:
        training = self._run(self.alpha.id)
        posttest = self._run(self.alpha.id, phase="posttest", task="iron")
        self.store.save_response(training, "concept", "苹果")
        self._hint(training)
        summaries = self.store.list_runs(self.study.id)
        self.assertEqual(len(summaries), 2)
        summary = next(item for item in summaries if item.run.id == training)
        self.assertEqual(summary.participant_code, "P001")
        self.assertEqual(summary.response_count, 1)
        self.assertEqual(summary.hint_count, 1)
        self.assertEqual(summary.highest_hint_level, 1)
        self.assertEqual(len(self.store.list_runs(self.study.id, phase="posttest")), 1)
        self.assertEqual(self.store.list_runs(self.study.id, phase="posttest")[0].run.id, posttest)


class ScoringTest(StoreFixture):
    def _scored_run(self) -> str:
        run_id = self._run(self.alpha.id, phase="posttest", task="iron")
        self.store.complete_run(run_id)
        self.store.save_scores(
            run_id,
            TRANSFER_RUBRIC_ID,
            {"concept_fluency": 3, "concept_flexibility": 2, "logic_chain": 2, "question_quality": 2},
            rater_type="human",
            rater_id="r1",
        )
        self.store.save_scores(
            run_id,
            TRANSFER_RUBRIC_ID,
            {"concept_fluency": 2, "concept_flexibility": 2, "logic_chain": 0, "question_quality": 1},
            rater_type="human",
            rater_id="r2",
        )
        self.store.complete_run(run_id)
        return run_id

    def test_default_rubrics_installed(self) -> None:
        rubrics = self.store.list_rubrics()
        ids = {item["id"] for item in rubrics}
        self.assertIn(TRANSFER_RUBRIC_ID, ids)
        self.assertIn(PROCESS_RUBRIC_ID, ids)
        self.assertEqual(len(self.store.get_rubric(TRANSFER_RUBRIC_ID).dimensions), 4)

    def test_save_and_update_scores(self) -> None:
        run_id = self._scored_run()
        self.store.save_scores(
            run_id,
            TRANSFER_RUBRIC_ID,
            {"logic_chain": 2},
            rater_type="human",
            rater_id="r1",
        )
        scores = self.store.scores_for_run(run_id)
        self.assertEqual(len(scores), 8)
        r1_logic = [
            item for item in scores if item.dimension == "logic_chain" and item.rater_id == "r1"
        ][0]
        self.assertEqual(r1_logic.score, 2)
        self.assertEqual(len(self.store.human_scores_for_run(run_id)), 8)
        self.assertEqual(self.store.ai_scores_for_run(run_id), [])

    def test_score_validation(self) -> None:
        run_id = self._run(self.alpha.id, phase="posttest", task="iron")
        with self.assertRaises(ScoreValidationError):
            self.store.save_scores(
                run_id, TRANSFER_RUBRIC_ID, {"logic_chain": 3}, rater_type="human", rater_id="r1"
            )
        with self.assertRaises(ScoreValidationError):
            self.store.save_scores(
                run_id, TRANSFER_RUBRIC_ID, {"logic_chain": 1.5}, rater_type="human", rater_id="r1"
            )
        with self.assertRaises(ScoreValidationError):
            self.store.save_scores(
                run_id, TRANSFER_RUBRIC_ID, {"unknown": 1}, rater_type="human", rater_id="r1"
            )
        with self.assertRaises(ScoreValidationError):
            self.store.save_scores(
                run_id, TRANSFER_RUBRIC_ID, {"logic_chain": 1}, rater_type="teacher", rater_id="r1"
            )
        with self.assertRaises(ScoreValidationError):
            self.store.save_scores(
                run_id, TRANSFER_RUBRIC_ID, {"logic_chain": 1}, rater_type="human", rater_id=""
            )

    def test_ai_scores_are_separate(self) -> None:
        run_id = self._scored_run()
        self.store.save_scores(
            run_id,
            TRANSFER_RUBRIC_ID,
            {"concept_fluency": 3, "concept_flexibility": 2, "logic_chain": 1, "question_quality": 2},
            rater_type="ai",
            rater_id="ai:transfer",
            detail={"model": "mock"},
        )
        self.assertEqual(len(self.store.ai_scores_for_run(run_id)), 4)
        self.assertEqual(len(self.store.human_scores_for_run(run_id)), 8)

    def test_blind_queue_hides_scored_runs_per_rater(self) -> None:
        run_id = self._scored_run()
        queue = self.store.blind_queue(TRANSFER_RUBRIC_ID, "r3")
        self.assertIn(run_id, [item.run.id for item in queue])
        queue_r1 = self.store.blind_queue(TRANSFER_RUBRIC_ID, "r1")
        self.assertNotIn(run_id, [item.run.id for item in queue_r1])

    def test_paired_scores_by_dimension(self) -> None:
        self._scored_run()
        pairs = self.store.paired_scores(TRANSFER_RUBRIC_ID, "concept_fluency")
        self.assertEqual(len(pairs), 1)
        run_id, scores = pairs[0]
        self.assertEqual(scores, {"r1": 3.0, "r2": 2.0})

    def test_arbitration_flow(self) -> None:
        run_id = self._scored_run()
        candidates = self.store.arbitration_candidates(TRANSFER_RUBRIC_ID, min_diff=2.0)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["dimension"], "logic_chain")
        arbitration = self.store.save_arbitration(
            run_id,
            "logic_chain",
            rater_a="r1",
            rater_b="r2",
            final_score=1,
            reason="折中",
            arbiter="PI",
        )
        self.assertEqual(arbitration.final_score, 1)
        self.assertEqual(self.store.arbitration_candidates(TRANSFER_RUBRIC_ID, min_diff=2.0), [])
        self.assertEqual(len(self.store.arbitrations_for(run_id)), 1)
        with self.assertRaises(ScoreValidationError):
            self.store.save_arbitration(
                run_id, "logic_chain", rater_a="r1", rater_b="r2", final_score=9
            )
        with self.assertRaises(ScoreValidationError):
            self.store.save_arbitration(
                run_id, "logic_chain", rater_a="r1", rater_b="r2", final_score=1.5
            )


    def test_score_rejected_before_run_completed(self) -> None:
        run_id = self._run(self.alpha.id, phase="posttest", task="iron")
        with self.assertRaises(ScoreValidationError):
            self.store.save_scores(
                run_id,
                TRANSFER_RUBRIC_ID,
                {"logic_chain": 2},
                rater_type="human",
                rater_id="r1",
            )

    def test_arbitration_needs_both_raters(self) -> None:
        run_id = self._run(self.alpha.id, phase="posttest", task="iron")
        self.store.complete_run(run_id)
        self.store.save_scores(
            run_id,
            TRANSFER_RUBRIC_ID,
            {"logic_chain": 2},
            rater_type="human",
            rater_id="r1",
        )
        with self.assertRaises(ScoreValidationError):
            self.store.save_arbitration(
                run_id, "logic_chain", rater_a="r1", rater_b="r2", final_score=1
            )


class ExportAndAuditTest(StoreFixture):
    def test_stats_and_export(self) -> None:
        run_id = self._run(self.alpha.id)
        self._hint(run_id)
        self.store.save_response(run_id, "concept", "苹果")
        self.store.complete_run(run_id)
        self.store.save_scores(
            run_id,
            PROCESS_RUBRIC_ID,
            {"difficulty_engagement": 2, "revision_quality": 1, "hint_independence": 1},
            rater_type="human",
            rater_id="r1",
        )
        stats = self.store.stats(self.study.id)
        self.assertEqual(stats.participants, 2)
        self.assertEqual(stats.experiment, 1)
        self.assertEqual(stats.control, 1)
        self.assertEqual(stats.total_runs, 1)
        self.assertEqual(stats.completed_runs, 1)
        self.assertEqual(stats.hint_levels, {1: 1})
        self.assertEqual(stats.runs_by_phase, {"training": {"experiment": 1}})

        rows = self.store.export_rows(self.study.id)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["participant_code"], "P001")
        self.assertEqual(row["hint_count"], 1)
        self.assertIn("苹果", row["responses_json"])
        csv_text = self.store.rows_to_csv(rows)
        parsed = list(csv.DictReader(io.StringIO(csv_text)))
        self.assertEqual(parsed[0]["participant_code"], "P001")

    def test_audit_entries(self) -> None:
        entries = self.store.audit_entries(limit=10)
        self.assertTrue(entries)
        actions = {entry.action for entry in entries}
        self.assertIn("study.create", actions)
        self.assertIn("participant.add", actions)

    def test_export_final_scores_prefers_arbitration(self) -> None:
        run_id = self._run(self.alpha.id, phase="posttest", task="iron")
        self.store.complete_run(run_id)
        base = {"concept_fluency": 3, "concept_flexibility": 2, "logic_chain": 2, "question_quality": 2}
        self.store.save_scores(run_id, TRANSFER_RUBRIC_ID, base, rater_type="human", rater_id="r1")
        self.store.save_scores(
            run_id,
            TRANSFER_RUBRIC_ID,
            {**base, "logic_chain": 0},
            rater_type="human",
            rater_id="r2",
        )
        self.store.save_scores(
            run_id,
            TRANSFER_RUBRIC_ID,
            {**base, "logic_chain": 2},
            rater_type="ai",
            rater_id="ai",
        )
        self.store.save_arbitration(
            run_id, "logic_chain", rater_a="r1", rater_b="r2", final_score=1
        )
        rows = self.store.export_rows(self.study.id)
        finals = json.loads(rows[0]["final_scores_json"])
        logic = next(item for item in finals if item["dimension"] == "logic_chain")
        self.assertEqual(logic["score"], 1.0)
        self.assertEqual(logic["source"], "arbitration")
        fluency = next(item for item in finals if item["dimension"] == "concept_fluency")
        self.assertEqual(fluency["source"], "human_mean")
        self.assertEqual(fluency["score"], 3.0)

    def test_study_not_found(self) -> None:
        with self.assertRaises(StudyNotFoundError):
            self.store.stats("missing")


class RunLifecycleTest(StoreFixture):
    def test_resume_returns_same_run(self) -> None:
        first = self.store.start_or_resume_run(self.study.id, self.alpha.id, "posttest", "iron")
        second = self.store.start_or_resume_run(self.study.id, self.alpha.id, "posttest", "iron")
        self.assertEqual(first.id, second.id)
        self.store.complete_run(first.id)
        third = self.store.start_or_resume_run(self.study.id, self.alpha.id, "posttest", "iron")
        self.assertEqual(third.id, first.id)

    def test_abandoned_run_is_not_resumed(self) -> None:
        first = self.store.start_or_resume_run(self.study.id, self.alpha.id, "posttest", "iron")
        self.store.complete_run(first.id, status="abandoned")
        second = self.store.start_or_resume_run(self.study.id, self.alpha.id, "posttest", "iron")
        self.assertNotEqual(second.id, first.id)

    def test_blind_queue_filters_study(self) -> None:
        other = self.store.create_study("另一研究")
        other_participant = self.store.add_participant(other.id, "P100")
        mine = self.store.start_run(self.study.id, self.alpha.id, "posttest", "iron")
        theirs = self.store.start_run(other.id, other_participant.id, "posttest", "iron")
        self.store.complete_run(mine.id)
        self.store.complete_run(theirs.id)
        queue = self.store.blind_queue(TRANSFER_RUBRIC_ID, "r1", study_id=self.study.id)
        self.assertEqual([item.run.id for item in queue], [mine.id])


class CompatibilityTest(unittest.TestCase):
    def test_store_can_share_existing_training_database(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "shared.db"
            training = TrainingDatabase(path)
            training.init_database()
            student_id, _ = training.get_or_create_student("S001")
            store = ResearchStore(db=training)
            study = store.create_study("共享库研究")
            participant = store.add_participant(study.id, "P001", student_id=student_id)
            self.assertEqual(participant.student_id, student_id)
            self.assertEqual(len(store.list_studies()), 1)


if __name__ == "__main__":
    unittest.main()
