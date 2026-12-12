"""匿名训练记录的SQLite数据库服务。

所有操作使用参数化查询；数据库异常不会让页面崩溃。
"""

from __future__ import annotations

import csv
import io
import json
import re
import shutil
import sqlite3
import uuid
import os
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

from src.version import APP_VERSION

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# 数据库路径可通过环境变量 DATABASE_PATH 配置，支持相对路径（相对项目根目录）。
_env_db_path = os.getenv("DATABASE_PATH", "").strip()
if _env_db_path:
    _env_path = Path(_env_db_path)
    if not _env_path.is_absolute():
        _env_path = PROJECT_ROOT / _env_path
    DEFAULT_DB_PATH = _env_path
else:
    DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "creative_training.db"
_STUDENT_CODE_RE = re.compile(r"^[A-Z0-9_-]{3,30}$")

_MODULES = frozenset({"divergent", "logic", "question", "transfer"})
_STAGES = frozenset(
    {
        "initial",
        "revision",
        "final",
        "concept",
        "logic",
        "question",
    }
)
_SESSION_STATUSES = frozenset({"in_progress", "completed", "abandoned"})
EVENT_TYPES = frozenset(
    {
        "stage_enter",
        "first_submission",
        "hint_shown",
        "revision_submission",
        "stage_complete",
    }
)
SCHEMA_VERSION = 5
_ANALYSIS_TYPES = frozenset(
    {
        "question_initial",
        "question_revision",
        "logic_chain_initial",
        "logic_chain_revision",
        "divergent_initial",
        "divergent_revision",
        "transfer",
    }
)


class DatabaseError(Exception):
    """数据库操作异常基类。"""


class StudentCodeValidationError(DatabaseError):
    """匿名编号格式不合法。"""


class SessionNotFoundError(DatabaseError):
    """会话不存在。"""


class TrainingSaveError(DatabaseError):
    """训练数据保存失败。"""


@dataclass(frozen=True)
class SessionProgress:
    session_id: str
    student_code: str
    scenario_id: str
    status: str
    current_step: str
    highest_hint_level: int
    initial_answer: str
    revised_answer: str
    initial_analysis_json: str
    revision_analysis_json: str
    logic_initial_chain: str
    logic_revised_chain: str
    logic_initial_analysis_json: str
    logic_revision_analysis_json: str
    question_initial: str
    question_revised: str
    question_initial_analysis_json: str
    question_revision_analysis_json: str
    transfer_completed: bool
    started_at: str
    completed_at: str | None
    transfer_concept: str = ""
    transfer_logic: str = ""
    transfer_question: str = ""
    transfer_stage: str = ""


@dataclass(frozen=True)
class ExportRow:
    student_code: str
    session_id: str
    scenario_id: str
    started_at: str
    completed_at: str | None
    status: str
    initial_answer: str
    revised_answer: str
    highest_hint_level: int
    initial_logic_chain: str
    revised_logic_chain: str
    initial_question: str
    revised_question: str
    transfer_concept_answer: str
    transfer_logic_answer: str
    transfer_question_answer: str
    transfer_completed: bool
    app_version: str


@dataclass(frozen=True)
class EventRow:
    student_code: str
    session_id: str
    module: str
    stage: str
    event_type: str
    stage_instance_id: str | None
    stage_instance_number: int | None
    started_at: str | None
    ended_at: str | None
    duration_seconds: float | None
    attempt_number: int | None
    response_version: int | None
    hint_level: int | None
    hint_type: str | None
    difficulty_type: str | None
    created_at: str


@dataclass(frozen=True)
class StageInstance:
    id: str
    session_id: str
    module: str
    instance_number: int
    status: str
    started_at: str
    ended_at: str | None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parse_utc(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _coerce_utc(value: datetime | str | None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    parsed = _parse_utc(value) if isinstance(value, str) else value
    if parsed is None:
        raise ValueError("时间格式不正确。")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _format_utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def _validate_student_code(code: str) -> str:
    code = code.strip().upper()
    if not code:
        raise StudentCodeValidationError("匿名编号不能为空。")
    if len(code) < 3 or len(code) > 30:
        raise StudentCodeValidationError("匿名编号长度应在3至30个字符之间。")
    if not _STUDENT_CODE_RE.match(code):
        raise StudentCodeValidationError(
            "匿名编号只允许字母、数字、短横线和下划线，例如 S001。"
        )
    if _looks_like_real_name(code):
        raise StudentCodeValidationError(
            "请使用老师提供的匿名编号，不要填写姓名或个人信息。"
        )
    return code


def _looks_like_real_name(code: str) -> bool:
    """简单判断：如果包含中文字符就提示不要填写姓名。"""
    return bool(re.search(r"[\u4e00-\u9fff]", code))


def _add_missing_columns(
    conn: sqlite3.Connection, table: str, columns: dict[str, str]
) -> None:
    """给旧库补列；已存在则跳过，保证迁移可重复执行。"""

    existing = {
        row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
    }
    for name, definition in columns.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


class TrainingDatabase:
    """SQLite数据库服务。

    使用上下文管理器获取连接，所有写入操作通过参数化查询完成。
    """

    def __init__(self, db_path: str | Path | None = None) -> None:
        if db_path is None:
            db_path = DEFAULT_DB_PATH
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(
            str(self._db_path),
            detect_types=sqlite3.PARSE_DECLTYPES,
            timeout=30,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # ------------------------------------------------------------------ #
    # 初始化
    # ------------------------------------------------------------------ #

    def _backup_if_upgrade_needed(self) -> None:
        """迁移前备份旧数据库；只读探测，失败不阻塞启动。"""

        path = self._db_path
        if not path.exists() or path.stat().st_size == 0:
            return
        try:
            probe = sqlite3.connect(str(path))
            try:
                has_table = probe.execute(
                    "SELECT name FROM sqlite_master "
                    "WHERE type = 'table' AND name = 'schema_migrations'"
                ).fetchone()
                if has_table is None:
                    return
                current = int(
                    probe.execute(
                        "SELECT COALESCE(MAX(version), 0) FROM schema_migrations"
                    ).fetchone()[0]
                )
            finally:
                probe.close()
        except sqlite3.DatabaseError:
            return
        if current >= SCHEMA_VERSION:
            return
        backup = path.with_name(f"{path.stem}.backup-v{current}.db")
        if backup.exists():
            return
        try:
            shutil.copy2(path, backup)
        except OSError:
            pass

    def init_database(self) -> None:
        """按版本迁移初始化数据库；多次运行不会破坏已有数据。

        升级已有数据库前会在同目录留下 ``*.backup-v{旧版本}.db``，
        迁移失败时可据此人工恢复。
        """

        self._backup_if_upgrade_needed()
        base_ddl = """
        CREATE TABLE IF NOT EXISTS students (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_code TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL,
            last_active_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS training_sessions (
            id TEXT PRIMARY KEY,
            student_id INTEGER NOT NULL,
            scenario_id TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'in_progress',
            started_at TEXT NOT NULL,
            completed_at TEXT,
            highest_hint_level INTEGER NOT NULL DEFAULT 0,
            transfer_completed INTEGER NOT NULL DEFAULT 0,
            app_version TEXT NOT NULL DEFAULT '',
            FOREIGN KEY (student_id) REFERENCES students(id)
        );

        CREATE TABLE IF NOT EXISTS training_responses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            module TEXT NOT NULL,
            stage TEXT NOT NULL,
            attempt_number INTEGER NOT NULL DEFAULT 1,
            answer_text TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY (session_id) REFERENCES training_sessions(id)
        );

        CREATE TABLE IF NOT EXISTS hint_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            module TEXT NOT NULL,
            hint_level INTEGER NOT NULL DEFAULT 1,
            hint_text TEXT NOT NULL,
            focus TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY (session_id) REFERENCES training_sessions(id)
        );

        CREATE TABLE IF NOT EXISTS analysis_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            module TEXT NOT NULL,
            analysis_type TEXT NOT NULL,
            analysis_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (session_id) REFERENCES training_sessions(id)
        );

        CREATE TABLE IF NOT EXISTS transfer_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            concept_answer TEXT NOT NULL DEFAULT '',
            logic_answer TEXT NOT NULL DEFAULT '',
            question_answer TEXT NOT NULL DEFAULT '',
            summary_json TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY (session_id) REFERENCES training_sessions(id)
        );

        CREATE INDEX IF NOT EXISTS idx_sessions_student_id
            ON training_sessions(student_id);
        CREATE INDEX IF NOT EXISTS idx_sessions_status
            ON training_sessions(status);
        CREATE INDEX IF NOT EXISTS idx_responses_session_module
            ON training_responses(session_id, module);
        CREATE INDEX IF NOT EXISTS idx_hints_session_module
            ON hint_records(session_id, module);
        CREATE INDEX IF NOT EXISTS idx_analysis_session_module
            ON analysis_records(session_id, module);
        """

        events_ddl = """
        CREATE TABLE IF NOT EXISTS training_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            event_key TEXT NOT NULL,
            module TEXT NOT NULL,
            stage TEXT NOT NULL,
            event_type TEXT NOT NULL,
            started_at TEXT,
            ended_at TEXT,
            duration_seconds REAL,
            attempt_number INTEGER,
            response_version INTEGER,
            hint_level INTEGER,
            hint_type TEXT,
            difficulty_type TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (session_id) REFERENCES training_sessions(id)
        );

        CREATE UNIQUE INDEX IF NOT EXISTS idx_training_events_session_key
            ON training_events(session_id, event_key);
        CREATE INDEX IF NOT EXISTS idx_training_events_session_module
            ON training_events(session_id, module, created_at);
        CREATE INDEX IF NOT EXISTS idx_training_events_started_at
            ON training_events(started_at);
        """

        stage_instances_ddl = """
        CREATE TABLE IF NOT EXISTS stage_instances (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            module TEXT NOT NULL,
            instance_number INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'in_progress',
            started_at TEXT NOT NULL,
            ended_at TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (session_id) REFERENCES training_sessions(id)
        );

        CREATE UNIQUE INDEX IF NOT EXISTS idx_stage_instances_session_module_number
            ON stage_instances(session_id, module, instance_number);
        CREATE INDEX IF NOT EXISTS idx_stage_instances_status
            ON stage_instances(session_id, module, status);
        """

        research_ddl = """
        CREATE TABLE IF NOT EXISTS studies (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'draft',
            config_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS batches (
            id TEXT PRIMARY KEY,
            study_id TEXT NOT NULL,
            label TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY (study_id) REFERENCES studies(id)
        );
        CREATE INDEX IF NOT EXISTS idx_batches_study
            ON batches(study_id);

        CREATE TABLE IF NOT EXISTS participants (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            study_id TEXT NOT NULL,
            participant_code TEXT NOT NULL,
            batch_id TEXT,
            group_name TEXT NOT NULL DEFAULT 'unassigned',
            student_id INTEGER,
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            UNIQUE (study_id, participant_code),
            FOREIGN KEY (study_id) REFERENCES studies(id),
            FOREIGN KEY (batch_id) REFERENCES batches(id)
        );
        CREATE INDEX IF NOT EXISTS idx_participants_study_group
            ON participants(study_id, group_name);

        CREATE TABLE IF NOT EXISTS research_runs (
            id TEXT PRIMARY KEY,
            study_id TEXT NOT NULL,
            participant_id INTEGER NOT NULL,
            phase TEXT NOT NULL,
            task_id TEXT NOT NULL,
            group_name TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'in_progress',
            scenario_title TEXT NOT NULL DEFAULT '',
            started_at TEXT NOT NULL,
            completed_at TEXT,
            config_json TEXT NOT NULL DEFAULT '{}',
            FOREIGN KEY (study_id) REFERENCES studies(id),
            FOREIGN KEY (participant_id) REFERENCES participants(id)
        );
        CREATE INDEX IF NOT EXISTS idx_runs_study_phase
            ON research_runs(study_id, phase);
        CREATE INDEX IF NOT EXISTS idx_runs_participant
            ON research_runs(participant_id);

        CREATE TABLE IF NOT EXISTS research_responses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT NOT NULL,
            step_key TEXT NOT NULL,
            attempt_number INTEGER NOT NULL DEFAULT 1,
            answer_text TEXT NOT NULL DEFAULT '',
            duration_seconds REAL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (run_id) REFERENCES research_runs(id)
        );
        CREATE INDEX IF NOT EXISTS idx_responses_run_step
            ON research_responses(run_id, step_key);

        CREATE TABLE IF NOT EXISTS research_hints (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT NOT NULL,
            step_key TEXT NOT NULL,
            difficulty_code TEXT NOT NULL DEFAULT '',
            level INTEGER NOT NULL DEFAULT 0,
            message TEXT NOT NULL DEFAULT '',
            focus TEXT NOT NULL DEFAULT '',
            answer_fingerprint TEXT NOT NULL DEFAULT '',
            evidence_json TEXT NOT NULL DEFAULT '[]',
            source TEXT NOT NULL DEFAULT '',
            reason TEXT NOT NULL DEFAULT '',
            fallback_reason TEXT NOT NULL DEFAULT '',
            model_name TEXT NOT NULL DEFAULT '',
            prompt_version TEXT NOT NULL DEFAULT '',
            policy_version TEXT NOT NULL DEFAULT '',
            latency_ms REAL,
            detector_json TEXT NOT NULL DEFAULT '{}',
            requested_more INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            FOREIGN KEY (run_id) REFERENCES research_runs(id)
        );
        CREATE INDEX IF NOT EXISTS idx_hints_run_step
            ON research_hints(run_id, step_key);

        CREATE TABLE IF NOT EXISTS research_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT NOT NULL,
            event_key TEXT NOT NULL,
            event_type TEXT NOT NULL,
            step_key TEXT NOT NULL DEFAULT '',
            metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            UNIQUE (run_id, event_key),
            FOREIGN KEY (run_id) REFERENCES research_runs(id)
        );
        CREATE INDEX IF NOT EXISTS idx_research_events_run
            ON research_events(run_id, created_at);

        CREATE TABLE IF NOT EXISTS rubric_versions (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            version TEXT NOT NULL,
            dimensions_json TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            UNIQUE (name, version)
        );

        CREATE TABLE IF NOT EXISTS score_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT NOT NULL,
            participant_id INTEGER NOT NULL,
            rubric_id TEXT NOT NULL,
            phase TEXT NOT NULL,
            dimension TEXT NOT NULL,
            score REAL NOT NULL,
            rater_type TEXT NOT NULL,
            rater_id TEXT NOT NULL,
            blind_group TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            detail_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            UNIQUE (run_id, rubric_id, dimension, rater_type, rater_id),
            FOREIGN KEY (run_id) REFERENCES research_runs(id),
            FOREIGN KEY (participant_id) REFERENCES participants(id),
            FOREIGN KEY (rubric_id) REFERENCES rubric_versions(id)
        );
        CREATE INDEX IF NOT EXISTS idx_scores_run
            ON score_items(run_id);

        CREATE TABLE IF NOT EXISTS score_arbitrations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT NOT NULL,
            dimension TEXT NOT NULL,
            rater_a TEXT NOT NULL,
            score_a REAL,
            rater_b TEXT NOT NULL,
            score_b REAL,
            final_score REAL NOT NULL,
            reason TEXT NOT NULL DEFAULT '',
            arbiter TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            UNIQUE (run_id, dimension),
            FOREIGN KEY (run_id) REFERENCES research_runs(id)
        );

        CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            actor TEXT NOT NULL,
            action TEXT NOT NULL,
            target_type TEXT NOT NULL DEFAULT '',
            target_id TEXT NOT NULL DEFAULT '',
            detail_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        );
        """

        entry_ddl = """
        CREATE TABLE IF NOT EXISTS participant_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            participant_id INTEGER NOT NULL,
            token_hash TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            revoked_at TEXT,
            FOREIGN KEY (participant_id) REFERENCES participants(id)
        );
        CREATE INDEX IF NOT EXISTS idx_participant_sessions_participant
            ON participant_sessions(participant_id, revoked_at);

        CREATE TABLE IF NOT EXISTS entry_attempts (
            code_hash TEXT PRIMARY KEY,
            failures INTEGER NOT NULL DEFAULT 0,
            locked_until TEXT,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS submissions (
            id TEXT PRIMARY KEY,
            study_id TEXT NOT NULL,
            participant_id INTEGER NOT NULL,
            batch_id TEXT,
            group_name TEXT NOT NULL,
            mode TEXT NOT NULL,
            schema_version TEXT NOT NULL,
            app_version TEXT NOT NULL,
            created_at TEXT NOT NULL,
            completed_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'completed',
            payload_sha256 TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            download_count INTEGER NOT NULL DEFAULT 0,
            last_downloaded_at TEXT,
            UNIQUE (participant_id),
            FOREIGN KEY (study_id) REFERENCES studies(id),
            FOREIGN KEY (participant_id) REFERENCES participants(id)
        );
        CREATE INDEX IF NOT EXISTS idx_submissions_study
            ON submissions(study_id, created_at);

        CREATE TABLE IF NOT EXISTS submission_uploads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            submission_id TEXT NOT NULL,
            attempted_at TEXT NOT NULL,
            ok INTEGER NOT NULL,
            http_status INTEGER,
            receipt_json TEXT NOT NULL DEFAULT '{}',
            error TEXT NOT NULL DEFAULT '',
            FOREIGN KEY (submission_id) REFERENCES submissions(id)
        );
        CREATE INDEX IF NOT EXISTS idx_submission_uploads_submission
            ON submission_uploads(submission_id, id);
        """

        with self._connect() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "version INTEGER PRIMARY KEY, "
                "applied_at TEXT NOT NULL)"
            )
            applied_versions = {
                int(row["version"])
                for row in conn.execute(
                    "SELECT version FROM schema_migrations"
                ).fetchall()
            }
            if 1 not in applied_versions:
                conn.executescript(base_ddl)
                conn.execute(
                    "INSERT OR IGNORE INTO schema_migrations "
                    "(version, applied_at) VALUES (1, ?)",
                    (_utc_now(),),
                )
            if 2 not in applied_versions:
                conn.executescript(events_ddl)
                conn.execute(
                    "INSERT OR IGNORE INTO schema_migrations "
                    "(version, applied_at) VALUES (2, ?)",
                    (_utc_now(),),
                )
            if 3 not in applied_versions:
                conn.executescript(stage_instances_ddl)
                event_columns = {
                    row["name"]
                    for row in conn.execute(
                        "PRAGMA table_info(training_events)"
                    ).fetchall()
                }
                if "stage_instance_id" not in event_columns:
                    conn.execute(
                        "ALTER TABLE training_events "
                        "ADD COLUMN stage_instance_id TEXT"
                    )
                if "stage_instance_number" not in event_columns:
                    conn.execute(
                        "ALTER TABLE training_events "
                        "ADD COLUMN stage_instance_number INTEGER"
                    )
                conn.executescript(
                    "CREATE INDEX IF NOT EXISTS idx_training_events_instance "
                    "ON training_events(session_id, module, stage_instance_number);"
                )
                conn.execute(
                    "INSERT OR IGNORE INTO schema_migrations "
                    "(version, applied_at) VALUES (3, ?)",
                    (_utc_now(),),
                )
            if 4 not in applied_versions:
                # v4 只新增研究表格，不改动 v1-v3 的训练数据表，旧库可原地升级。
                conn.executescript(research_ddl)
                conn.execute(
                    "INSERT OR IGNORE INTO schema_migrations "
                    "(version, applied_at) VALUES (4, ?)",
                    (_utc_now(),),
                )
            if 5 not in applied_versions:
                # v5：学生单入口所需的参与码、会话锁、交卷快照与上传记录。
                # 只加列/建表，不删除任何已有字段或数据。
                conn.executescript(entry_ddl)
                _add_missing_columns(
                    conn,
                    "studies",
                    {"external_id": "TEXT"},
                )
                _add_missing_columns(
                    conn,
                    "participants",
                    {
                        "mode": "TEXT NOT NULL DEFAULT 'demo'",
                        "task_version": "TEXT NOT NULL DEFAULT 'v1'",
                        "entry_hash": "TEXT",
                    },
                )
                conn.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS idx_studies_external_id "
                    "ON studies(external_id) WHERE external_id IS NOT NULL "
                    "AND external_id != ''"
                )
                conn.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS idx_participants_entry_hash "
                    "ON participants(entry_hash) WHERE entry_hash IS NOT NULL "
                    "AND entry_hash != ''"
                )
                conn.execute(
                    "INSERT OR IGNORE INTO schema_migrations "
                    "(version, applied_at) VALUES (5, ?)",
                    (_utc_now(),),
                )

    # ------------------------------------------------------------------ #
    # 学生与会话
    # ------------------------------------------------------------------ #

    def get_or_create_student(self, raw_code: str) -> tuple[int, str]:
        """返回 (student_id, normalized_code)。

        相同编号不会重复创建。
        """

        code = _validate_student_code(raw_code)
        now = _utc_now()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id FROM students WHERE student_code = ?",
                (code,),
            ).fetchone()
            if row is not None:
                conn.execute(
                    "UPDATE students SET last_active_at = ? WHERE id = ?",
                    (now, row["id"]),
                )
                return int(row["id"]), code
            cursor = conn.execute(
                "INSERT INTO students (student_code, created_at, last_active_at) "
                "VALUES (?, ?, ?)",
                (code, now, now),
            )
            return int(cursor.lastrowid), code

    def create_training_session(
        self,
        student_id: int,
        scenario_id: str,
        *,
        app_version: str | None = None,
    ) -> str:
        """创建新的训练会话并返回 session_id。"""

        session_id = uuid.uuid4().hex
        now = _utc_now()
        version = app_version or APP_VERSION
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO training_sessions "
                "(id, student_id, scenario_id, status, started_at, app_version) "
                "VALUES (?, ?, ?, 'in_progress', ?, ?)",
                (session_id, student_id, scenario_id, now, version),
            )
        return session_id

    def get_latest_incomplete_session(
        self, student_id: int
    ) -> SessionProgress | None:
        """返回该学生最近的未完成会话；如果没有则返回 None。"""

        with self._connect() as conn:
            row = conn.execute(
                "SELECT id FROM training_sessions "
                "WHERE student_id = ? AND status = 'in_progress' "
                "ORDER BY started_at DESC LIMIT 1",
                (student_id,),
            ).fetchone()
            if row is None:
                return None
            return self._load_session_progress(conn, row["id"])

    def load_session_progress(
        self, session_id: str
    ) -> SessionProgress:
        """加载指定会话的完整进度。"""

        with self._connect() as conn:
            progress = self._load_session_progress(conn, session_id)
            if progress is None:
                raise SessionNotFoundError(f"会话 {session_id} 不存在。")
            return progress

    def _load_session_progress(
        self, conn: sqlite3.Connection, session_id: str
    ) -> SessionProgress | None:
        session_row = conn.execute(
            "SELECT * FROM training_sessions WHERE id = ?",
            (session_id,),
        ).fetchone()
        if session_row is None:
            return None

        student_row = conn.execute(
            "SELECT student_code FROM students WHERE id = ?",
            (session_row["student_id"],),
        ).fetchone()
        if student_row is None:
            return None

        responses = conn.execute(
            "SELECT module, stage, answer_text FROM training_responses "
            "WHERE session_id = ? ORDER BY id",
            (session_id,),
        ).fetchall()

        analyses = conn.execute(
            "SELECT module, analysis_type, analysis_json FROM analysis_records "
            "WHERE session_id = ? ORDER BY id",
            (session_id,),
        ).fetchall()

        transfer_row = conn.execute(
            "SELECT * FROM transfer_records WHERE session_id = ?",
            (session_id,),
        ).fetchone()

        initial_answer = ""
        revised_answer = ""
        logic_initial_chain = ""
        logic_revised_chain = ""
        question_initial = ""
        question_revised = ""
        transfer_concept = ""
        transfer_logic = ""
        transfer_question = ""

        for r in responses:
            mod = r["module"]
            stage = r["stage"]
            text = r["answer_text"]
            if mod == "divergent" and stage == "initial":
                initial_answer = text
            elif mod == "divergent" and stage == "revision":
                revised_answer = text
            elif mod == "logic" and stage == "initial":
                logic_initial_chain = text
            elif mod == "logic" and stage == "revision":
                logic_revised_chain = text
            elif mod == "question" and stage == "initial":
                question_initial = text
            elif mod == "question" and stage == "revision":
                question_revised = text
            elif mod == "transfer" and stage == "concept":
                transfer_concept = text
            elif mod == "transfer" and stage == "logic":
                transfer_logic = text
            elif mod == "transfer" and stage == "question":
                transfer_question = text

        if transfer_row is not None:
            transfer_concept = (
                transfer_concept or transfer_row["concept_answer"]
            )
            transfer_logic = transfer_logic or transfer_row["logic_answer"]
            transfer_question = (
                transfer_question or transfer_row["question_answer"]
            )

        transfer_stage_row = conn.execute(
            "SELECT stage FROM training_events "
            "WHERE session_id = ? AND module = 'transfer' "
            "AND event_type = 'stage_enter' "
            "ORDER BY id DESC LIMIT 1",
            (session_id,),
        ).fetchone()
        transfer_stage = (
            transfer_stage_row["stage"]
            if transfer_stage_row is not None
            else ""
        )

        initial_analysis_json = ""
        revision_analysis_json = ""
        logic_initial_analysis_json = ""
        logic_revision_analysis_json = ""
        question_initial_analysis_json = ""
        question_revision_analysis_json = ""

        for a in analyses:
            mod = a["module"]
            atype = a["analysis_type"]
            aj = a["analysis_json"]
            if mod == "divergent":
                if atype == "divergent_initial":
                    initial_analysis_json = aj
                elif atype == "divergent_revision":
                    revision_analysis_json = aj
            elif mod == "logic":
                if atype == "logic_chain_initial":
                    logic_initial_analysis_json = aj
                elif atype == "logic_chain_revision":
                    logic_revision_analysis_json = aj
            elif mod == "question":
                if atype == "question_initial":
                    question_initial_analysis_json = aj
                elif atype == "question_revision":
                    question_revision_analysis_json = aj

        current_step = self._determine_current_step(
            initial_answer=initial_answer,
            revised_answer=revised_answer,
            logic_initial_chain=logic_initial_chain,
            logic_revised_chain=logic_revised_chain,
            question_initial=question_initial,
            question_revised=question_revised,
            transfer_concept=transfer_concept,
            transfer_logic=transfer_logic,
            transfer_question=transfer_question,
            transfer_stage=transfer_stage,
            transfer_completed=bool(session_row["transfer_completed"]),
        )

        return SessionProgress(
            session_id=session_row["id"],
            student_code=student_row["student_code"],
            scenario_id=session_row["scenario_id"],
            status=session_row["status"],
            current_step=current_step,
            highest_hint_level=session_row["highest_hint_level"],
            initial_answer=initial_answer,
            revised_answer=revised_answer,
            initial_analysis_json=initial_analysis_json,
            revision_analysis_json=revision_analysis_json,
            logic_initial_chain=logic_initial_chain,
            logic_revised_chain=logic_revised_chain,
            logic_initial_analysis_json=logic_initial_analysis_json,
            logic_revision_analysis_json=logic_revision_analysis_json,
            question_initial=question_initial,
            question_revised=question_revised,
            question_initial_analysis_json=question_initial_analysis_json,
            question_revision_analysis_json=question_revision_analysis_json,
            transfer_completed=bool(session_row["transfer_completed"]),
            started_at=session_row["started_at"],
            completed_at=session_row["completed_at"],
            transfer_concept=transfer_concept,
            transfer_logic=transfer_logic,
            transfer_question=transfer_question,
            transfer_stage=transfer_stage,
        )

    @staticmethod
    def _determine_current_step(
        *,
        initial_answer: str,
        revised_answer: str,
        logic_initial_chain: str,
        logic_revised_chain: str,
        question_initial: str,
        question_revised: str,
        transfer_concept: str = "",
        transfer_logic: str = "",
        transfer_question: str = "",
        transfer_stage: str = "",
        transfer_completed: bool = False,
    ) -> str:
        if transfer_completed:
            return "transfer_complete"
        if transfer_question:
            return "transfer_question"
        if transfer_logic:
            return "transfer_question"
        if transfer_concept:
            return "transfer_logic"
        if transfer_stage == "question":
            return "transfer_question"
        if transfer_stage == "logic":
            return "transfer_logic"
        if transfer_stage == "concept":
            return "transfer_concept"
        if question_revised:
            return "summary"
        if question_initial:
            return "question_revision"
        if logic_revised_chain:
            return "logic_revision"
        if logic_initial_chain:
            return "logic_training"
        if revised_answer:
            return "revision_feedback"
        if initial_answer:
            return "initial_feedback"
        return "intro"

    # ------------------------------------------------------------------ #
    # 阶段实例
    # ------------------------------------------------------------------ #

    @staticmethod
    def _stage_instance_from_row(row: sqlite3.Row) -> StageInstance:
        return StageInstance(
            id=row["id"],
            session_id=row["session_id"],
            module=row["module"],
            instance_number=int(row["instance_number"]),
            status=row["status"],
            started_at=row["started_at"],
            ended_at=row["ended_at"],
        )

    def get_latest_stage_instance(
        self,
        session_id: str,
        module: str,
    ) -> StageInstance | None:
        """返回该会话/模块最近一次阶段实例。"""

        if module not in _MODULES:
            raise TrainingSaveError(f"未知模块: {module}")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM stage_instances "
                "WHERE session_id = ? AND module = ? "
                "ORDER BY instance_number DESC LIMIT 1",
                (session_id, module),
            ).fetchone()
        return self._stage_instance_from_row(row) if row else None

    def get_active_stage_instance(
        self,
        session_id: str,
        module: str,
    ) -> StageInstance | None:
        """返回该会话/模块当前进行中的阶段实例。"""

        if module not in _MODULES:
            raise TrainingSaveError(f"未知模块: {module}")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM stage_instances "
                "WHERE session_id = ? AND module = ? "
                "AND status = 'in_progress' "
                "ORDER BY instance_number DESC LIMIT 1",
                (session_id, module),
            ).fetchone()
        return self._stage_instance_from_row(row) if row else None

    def start_stage_instance(
        self,
        session_id: str,
        module: str,
        *,
        restart: bool = False,
        occurred_at: datetime | str | None = None,
    ) -> StageInstance:
        """开始或重启阶段实例。

        - 非重启：复用该模块当前 in_progress 实例；
        - 重启：将旧 in_progress 实例标记为 abandoned，创建新实例。
        阶段开始时间由本次调用时间决定，与页面渲染无关。
        """

        if module not in _MODULES:
            raise TrainingSaveError(f"未知模块: {module}")
        occurred = _coerce_utc(occurred_at)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not restart:
                row = conn.execute(
                    "SELECT * FROM stage_instances "
                    "WHERE session_id = ? AND module = ? "
                    "AND status = 'in_progress' "
                    "ORDER BY instance_number DESC LIMIT 1",
                    (session_id, module),
                ).fetchone()
                if row is not None:
                    return self._stage_instance_from_row(row)
            else:
                conn.execute(
                    "UPDATE stage_instances "
                    "SET status = 'abandoned', ended_at = ? "
                    "WHERE session_id = ? AND module = ? "
                    "AND status = 'in_progress'",
                    (_format_utc(occurred), session_id, module),
                )

            row = conn.execute(
                "SELECT COALESCE(MAX(instance_number), 0) AS max_number "
                "FROM stage_instances "
                "WHERE session_id = ? AND module = ?",
                (session_id, module),
            ).fetchone()
            instance_number = int(row["max_number"]) + 1
            instance_id = uuid.uuid4().hex
            conn.execute(
                "INSERT INTO stage_instances "
                "(id, session_id, module, instance_number, status, "
                "started_at, created_at) "
                "VALUES (?, ?, ?, ?, 'in_progress', ?, ?)",
                (
                    instance_id,
                    session_id,
                    module,
                    instance_number,
                    _format_utc(occurred),
                    _utc_now(),
                ),
            )
            return StageInstance(
                id=instance_id,
                session_id=session_id,
                module=module,
                instance_number=instance_number,
                status="in_progress",
                started_at=_format_utc(occurred),
                ended_at=None,
            )

    def complete_stage_instance(
        self,
        session_id: str,
        module: str,
        *,
        occurred_at: datetime | str | None = None,
    ) -> StageInstance | None:
        """完成该模块当前进行中的阶段实例。"""

        if module not in _MODULES:
            raise TrainingSaveError(f"未知模块: {module}")
        occurred = _coerce_utc(occurred_at)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM stage_instances "
                "WHERE session_id = ? AND module = ? "
                "AND status = 'in_progress' "
                "ORDER BY instance_number DESC LIMIT 1",
                (session_id, module),
            ).fetchone()
            if row is None:
                return None
            conn.execute(
                "UPDATE stage_instances SET status = 'completed', ended_at = ? "
                "WHERE id = ?",
                (_format_utc(occurred), row["id"]),
            )
            return StageInstance(
                id=row["id"],
                session_id=row["session_id"],
                module=row["module"],
                instance_number=int(row["instance_number"]),
                status="completed",
                started_at=row["started_at"],
                ended_at=_format_utc(occurred),
            )

    def abandon_stage_instance(
        self,
        session_id: str,
        module: str,
        *,
        occurred_at: datetime | str | None = None,
    ) -> None:
        """放弃当前进行中的阶段实例；新实例在下次明确开始时创建。"""

        if module not in _MODULES:
            raise TrainingSaveError(f"未知模块: {module}")
        occurred = _coerce_utc(occurred_at)
        with self._connect() as conn:
            conn.execute(
                "UPDATE stage_instances "
                "SET status = 'abandoned', ended_at = ? "
                "WHERE session_id = ? AND module = ? "
                "AND status = 'in_progress'",
                (_format_utc(occurred), session_id, module),
            )

    # ------------------------------------------------------------------ #
    # 保存记录
    # ------------------------------------------------------------------ #

    def save_response(
        self,
        session_id: str,
        module: str,
        stage: str,
        answer_text: str,
    ) -> int:
        """保存一条训练回答记录，返回记录ID。

        同一会话、模块和阶段内：
        - 与最后一条回答完全相同时不重复写入，直接返回已有记录ID；
        - 否则在事务内计算下一 attempt_number（从1开始递增）。
        """

        if module not in _MODULES:
            raise TrainingSaveError(f"未知模块: {module}")
        if stage not in _STAGES:
            raise TrainingSaveError(f"未知阶段: {stage}")
        stored_text = answer_text[:50000]
        now = _utc_now()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            latest = conn.execute(
                "SELECT id, answer_text FROM training_responses "
                "WHERE session_id = ? AND module = ? AND stage = ? "
                "ORDER BY id DESC LIMIT 1",
                (session_id, module, stage),
            ).fetchone()
            if latest is not None and latest["answer_text"] == stored_text:
                return int(latest["id"])

            row = conn.execute(
                "SELECT COALESCE(MAX(attempt_number), 0) AS max_attempt "
                "FROM training_responses "
                "WHERE session_id = ? AND module = ? AND stage = ?",
                (session_id, module, stage),
            ).fetchone()
            next_attempt = int(row["max_attempt"]) + 1
            cursor = conn.execute(
                "INSERT INTO training_responses "
                "(session_id, module, stage, attempt_number, answer_text, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    session_id,
                    module,
                    stage,
                    next_attempt,
                    stored_text,
                    now,
                ),
            )
            return int(cursor.lastrowid)

    def log_event(
        self,
        session_id: str,
        module: str,
        stage: str,
        event_type: str,
        *,
        stage_instance_id: str | None = None,
        attempt_number: int | None = None,
        response_version: int | None = None,
        hint_level: int | None = None,
        hint_type: str | None = None,
        difficulty_type: str | None = None,
        occurred_at: datetime | str | None = None,
    ) -> int:
        """写入一条去重的训练过程事件，返回事件ID。

        时长由后端根据当前阶段实例的 started_at 和 occurred_at 计算。
        response_version 与尝试次数一致，表示该阶段回答版本。
        """

        if module not in _MODULES:
            raise TrainingSaveError(f"未知模块: {module}")
        if stage not in _STAGES:
            raise TrainingSaveError(f"未知阶段: {stage}")
        if event_type not in EVENT_TYPES:
            raise TrainingSaveError(f"未知事件类型: {event_type}")

        occurred = _coerce_utc(occurred_at)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if stage_instance_id:
                instance_row = conn.execute(
                    "SELECT * FROM stage_instances "
                    "WHERE id = ? AND session_id = ?",
                    (stage_instance_id, session_id),
                ).fetchone()
            else:
                instance_row = conn.execute(
                    "SELECT * FROM stage_instances "
                    "WHERE session_id = ? AND module = ? "
                    "ORDER BY instance_number DESC LIMIT 1",
                    (session_id, module),
                ).fetchone()
            instance_number = (
                int(instance_row["instance_number"])
                if instance_row is not None
                else None
            )

            if attempt_number is None and event_type in {
                "first_submission",
                "hint_shown",
                "revision_submission",
                "stage_complete",
            }:
                row = conn.execute(
                    "SELECT MAX(attempt_number) AS max_attempt "
                    "FROM training_responses "
                    "WHERE session_id = ? AND module = ? AND stage = ?",
                    (session_id, module, stage),
                ).fetchone()
                if row is not None and row["max_attempt"] is not None:
                    attempt_number = int(row["max_attempt"])
            if response_version is None and attempt_number is not None:
                response_version = attempt_number

            instance_start = (
                _parse_utc(instance_row["started_at"])
                if instance_row is not None
                else None
            )
            if instance_start is not None:
                started = min(instance_start, occurred)
                duration = max(
                    0.0,
                    (occurred - started).total_seconds(),
                )
            else:
                start_row = conn.execute(
                    "SELECT started_at FROM training_events "
                    "WHERE session_id = ? AND module = ? "
                    "AND event_type = 'stage_enter' "
                    "ORDER BY id LIMIT 1",
                    (session_id, module),
                ).fetchone()
                legacy_start = (
                    _parse_utc(start_row["started_at"])
                    if start_row is not None
                    else None
                )
                if event_type == "stage_enter" or legacy_start is None:
                    started = occurred
                    duration = 0.0
                else:
                    started = min(legacy_start, occurred)
                    duration = max(
                        0.0,
                        (occurred - started).total_seconds(),
                    )
            ended = occurred

            event_key = f"{module}:{stage}:{event_type}"
            if instance_number is not None:
                event_key = (
                    f"{module}:{instance_number}:{stage}:{event_type}"
                )
            if attempt_number is not None:
                event_key += f":{attempt_number}"
            cursor = conn.execute(
                "INSERT OR IGNORE INTO training_events "
                "(session_id, event_key, module, stage, event_type, "
                "stage_instance_id, stage_instance_number, "
                "started_at, ended_at, duration_seconds, attempt_number, "
                "response_version, hint_level, hint_type, difficulty_type, "
                "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    session_id,
                    event_key,
                    module,
                    stage,
                    event_type,
                    (
                        instance_row["id"]
                        if instance_row is not None
                        else None
                    ),
                    instance_number,
                    _format_utc(started),
                    _format_utc(ended),
                    round(duration, 3),
                    attempt_number,
                    response_version,
                    hint_level,
                    hint_type,
                    difficulty_type,
                    _utc_now(),
                ),
            )
            if cursor.rowcount == 0:
                existing = conn.execute(
                    "SELECT id FROM training_events "
                    "WHERE session_id = ? AND event_key = ?",
                    (session_id, event_key),
                ).fetchone()
                if existing is not None:
                    return int(existing["id"])
                raise TrainingSaveError("事件写入失败。")
            return int(cursor.lastrowid)

    def save_hint(
        self,
        session_id: str,
        module: str,
        hint_level: int,
        hint_text: str,
        focus: str = "",
    ) -> int:
        """保存一条提示记录。"""

        if module not in _MODULES:
            raise TrainingSaveError(f"未知模块: {module}")
        now = _utc_now()
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO hint_records "
                "(session_id, module, hint_level, hint_text, focus, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    session_id,
                    module,
                    hint_level,
                    hint_text[:500],
                    focus[:200],
                    now,
                ),
            )
            self._update_highest_hint_level(conn, session_id, hint_level)
            return int(cursor.lastrowid)

    def save_analysis(
        self,
        session_id: str,
        module: str,
        analysis_type: str,
        analysis_data: Mapping[str, Any] | str,
    ) -> int:
        """保存结构化分析JSON。"""

        if module not in _MODULES:
            raise TrainingSaveError(f"未知模块: {module}")
        if analysis_type not in _ANALYSIS_TYPES:
            raise TrainingSaveError(f"未知分析类型: {analysis_type}")
        if isinstance(analysis_data, str):
            json_str = analysis_data
            try:
                json.loads(json_str)
            except json.JSONDecodeError as exc:
                raise TrainingSaveError(
                    f"analysis_json 非法: {exc}"
                ) from exc
        else:
            json_str = json.dumps(
                dict(analysis_data),
                ensure_ascii=False,
                separators=(",", ":"),
            )
        now = _utc_now()
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO analysis_records "
                "(session_id, module, analysis_type, analysis_json, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (session_id, module, analysis_type, json_str, now),
            )
            return int(cursor.lastrowid)

    def save_transfer_result(
        self,
        session_id: str,
        concept_answer: str,
        logic_answer: str,
        question_answer: str,
        summary: Mapping[str, Any] | str,
    ) -> int:
        """保存迁移练习结果。"""

        if isinstance(summary, str):
            json_str = summary
        else:
            json_str = json.dumps(
                dict(summary),
                ensure_ascii=False,
                separators=(",", ":"),
            )
        now = _utc_now()
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO transfer_records "
                "(session_id, concept_answer, logic_answer, question_answer, "
                "summary_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    session_id,
                    concept_answer[:50000],
                    logic_answer[:50000],
                    question_answer[:50000],
                    json_str,
                    now,
                ),
            )
            conn.execute(
                "UPDATE training_sessions SET transfer_completed = 1 "
                "WHERE id = ?",
                (session_id,),
            )
            return int(cursor.lastrowid)

    def update_session_status(
        self,
        session_id: str,
        status: str,
        *,
        completed_at: str | None = None,
    ) -> None:
        """更新会话状态。"""

        if status not in _SESSION_STATUSES:
            raise TrainingSaveError(f"未知状态: {status}")
        now = completed_at or _utc_now()
        with self._connect() as conn:
            conn.execute(
                "UPDATE training_sessions SET status = ?, completed_at = ? "
                "WHERE id = ?",
                (status, now, session_id),
            )

    def _update_highest_hint_level(
        self,
        conn: sqlite3.Connection,
        session_id: str,
        hint_level: int,
    ) -> None:
        conn.execute(
            "UPDATE training_sessions SET highest_hint_level = MAX(highest_hint_level, ?) "
            "WHERE id = ?",
            (hint_level, session_id),
        )

    # ------------------------------------------------------------------ #
    # 导出
    # ------------------------------------------------------------------ #

    def list_export_sessions(
        self,
        *,
        student_code: str | None = None,
        status: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> list[sqlite3.Row]:
        """列出符合筛选条件的训练会话。"""

        query = (
            "SELECT ts.*, s.student_code FROM training_sessions ts "
            "JOIN students s ON ts.student_id = s.id WHERE 1=1"
        )
        params: list[Any] = []
        if student_code:
            query += " AND s.student_code = ?"
            params.append(student_code.strip().upper())
        if status:
            query += " AND ts.status = ?"
            params.append(status)
        if date_from:
            query += " AND ts.started_at >= ?"
            params.append(date_from)
        if date_to:
            query += " AND ts.started_at <= ?"
            params.append(date_to)
        query += " ORDER BY ts.started_at DESC"

        with self._connect() as conn:
            return list(conn.execute(query, params).fetchall())

    def export_session_data(
        self,
        *,
        student_code: str | None = None,
        status: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> list[ExportRow]:
        """导出会话数据为 ExportRow 列表。"""

        sessions = self.list_export_sessions(
            student_code=student_code,
            status=status,
            date_from=date_from,
            date_to=date_to,
        )
        rows: list[ExportRow] = []
        with self._connect() as conn:
            for s in sessions:
                responses = conn.execute(
                    "SELECT module, stage, answer_text FROM training_responses "
                    "WHERE session_id = ? ORDER BY id",
                    (s["id"],),
                ).fetchall()
                initial_answer = ""
                revised_answer = ""
                initial_logic = ""
                revised_logic = ""
                initial_question = ""
                revised_question = ""
                transfer_concept = ""
                transfer_logic = ""
                transfer_question = ""
                for r in responses:
                    mod = r["module"]
                    stage = r["stage"]
                    text = r["answer_text"]
                    if mod == "divergent" and stage == "initial":
                        initial_answer = text
                    elif mod == "divergent" and stage == "revision":
                        revised_answer = text
                    elif mod == "logic" and stage == "initial":
                        initial_logic = text
                    elif mod == "logic" and stage == "revision":
                        revised_logic = text
                    elif mod == "question" and stage == "initial":
                        initial_question = text
                    elif mod == "question" and stage == "revision":
                        revised_question = text
                    elif mod == "transfer" and stage == "concept":
                        transfer_concept = text
                    elif mod == "transfer" and stage == "logic":
                        transfer_logic = text
                    elif mod == "transfer" and stage == "question":
                        transfer_question = text

                if not (transfer_concept and transfer_logic and transfer_question):
                    transfer_row = conn.execute(
                        "SELECT * FROM transfer_records "
                        "WHERE session_id = ? ORDER BY id DESC LIMIT 1",
                        (s["id"],),
                    ).fetchone()
                    if transfer_row is not None:
                        transfer_concept = (
                            transfer_concept
                            or transfer_row["concept_answer"]
                        )
                        transfer_logic = (
                            transfer_logic or transfer_row["logic_answer"]
                        )
                        transfer_question = (
                            transfer_question
                            or transfer_row["question_answer"]
                        )

                rows.append(
                    ExportRow(
                        student_code=s["student_code"],
                        session_id=s["id"],
                        scenario_id=s["scenario_id"],
                        started_at=s["started_at"],
                        completed_at=s["completed_at"],
                        status=s["status"],
                        initial_answer=initial_answer,
                        revised_answer=revised_answer,
                        highest_hint_level=s["highest_hint_level"],
                        initial_logic_chain=initial_logic,
                        revised_logic_chain=revised_logic,
                        initial_question=initial_question,
                        revised_question=revised_question,
                        transfer_concept_answer=transfer_concept,
                        transfer_logic_answer=transfer_logic,
                        transfer_question_answer=transfer_question,
                        transfer_completed=bool(s["transfer_completed"]),
                        app_version=s["app_version"],
                    )
                )
        return rows

    @staticmethod
    def rows_to_csv(rows: Sequence[ExportRow]) -> str:
        """将 ExportRow 列表转换为 CSV 字符串。"""

        output = io.StringIO()
        fieldnames = [
            "student_code",
            "session_id",
            "scenario_id",
            "started_at",
            "completed_at",
            "status",
            "initial_answer",
            "revised_answer",
            "highest_hint_level",
            "initial_logic_chain",
            "revised_logic_chain",
            "initial_question",
            "revised_question",
            "transfer_concept_answer",
            "transfer_logic_answer",
            "transfer_question_answer",
            "transfer_completed",
            "app_version",
        ]
        writer = csv.DictWriter(output, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    "student_code": row.student_code,
                    "session_id": row.session_id,
                    "scenario_id": row.scenario_id,
                    "started_at": row.started_at,
                    "completed_at": row.completed_at or "",
                    "status": row.status,
                    "initial_answer": row.initial_answer,
                    "revised_answer": row.revised_answer,
                    "highest_hint_level": row.highest_hint_level,
                    "initial_logic_chain": row.initial_logic_chain,
                    "revised_logic_chain": row.revised_logic_chain,
                    "initial_question": row.initial_question,
                    "revised_question": row.revised_question,
                    "transfer_concept_answer": row.transfer_concept_answer,
                    "transfer_logic_answer": row.transfer_logic_answer,
                    "transfer_question_answer": row.transfer_question_answer,
                    "transfer_completed": row.transfer_completed,
                    "app_version": row.app_version,
                }
            )
        return output.getvalue()

    @staticmethod
    def rows_to_json(rows: Sequence[ExportRow]) -> str:
        """将 ExportRow 列表转换为 JSON 字符串。"""

        data = [
            {
                "student_code": row.student_code,
                "session_id": row.session_id,
                "scenario_id": row.scenario_id,
                "started_at": row.started_at,
                "completed_at": row.completed_at,
                "status": row.status,
                "initial_answer": row.initial_answer,
                "revised_answer": row.revised_answer,
                "highest_hint_level": row.highest_hint_level,
                "initial_logic_chain": row.initial_logic_chain,
                "revised_logic_chain": row.revised_logic_chain,
                "initial_question": row.initial_question,
                "revised_question": row.revised_question,
                "transfer_concept_answer": row.transfer_concept_answer,
                "transfer_logic_answer": row.transfer_logic_answer,
                "transfer_question_answer": row.transfer_question_answer,
                "transfer_completed": row.transfer_completed,
                "app_version": row.app_version,
            }
            for row in rows
        ]
        return json.dumps(data, ensure_ascii=False, indent=2)

    def export_event_data(
        self,
        *,
        student_code: str | None = None,
        session_id: str | None = None,
        module: str | None = None,
        event_type: str | None = None,
        status: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> list[EventRow]:
        """按匿名编号、会话、模块、事件类型和时间导出过程日志。"""

        query = (
            "SELECT te.*, s.student_code "
            "FROM training_events te "
            "JOIN training_sessions ts ON te.session_id = ts.id "
            "JOIN students s ON ts.student_id = s.id "
            "WHERE 1=1"
        )
        params: list[Any] = []
        if student_code:
            query += " AND s.student_code = ?"
            params.append(student_code.strip().upper())
        if session_id:
            query += " AND te.session_id = ?"
            params.append(session_id)
        if module:
            query += " AND te.module = ?"
            params.append(module)
        if event_type:
            query += " AND te.event_type = ?"
            params.append(event_type)
        if status:
            query += " AND ts.status = ?"
            params.append(status)
        if date_from:
            query += " AND COALESCE(te.ended_at, te.created_at) >= ?"
            params.append(date_from)
        if date_to:
            query += " AND COALESCE(te.ended_at, te.created_at) <= ?"
            params.append(date_to)
        query += " ORDER BY COALESCE(te.ended_at, te.created_at), te.id"

        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [
            EventRow(
                student_code=row["student_code"],
                session_id=row["session_id"],
                module=row["module"],
                stage=row["stage"],
                event_type=row["event_type"],
                stage_instance_id=row["stage_instance_id"],
                stage_instance_number=row["stage_instance_number"],
                started_at=row["started_at"],
                ended_at=row["ended_at"],
                duration_seconds=row["duration_seconds"],
                attempt_number=row["attempt_number"],
                response_version=row["response_version"],
                hint_level=row["hint_level"],
                hint_type=row["hint_type"],
                difficulty_type=row["difficulty_type"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    @staticmethod
    def rows_to_events_csv(rows: Sequence[EventRow]) -> str:
        """将过程日志转换为 CSV 字符串。"""

        output = io.StringIO()
        fieldnames = [
            "student_code",
            "session_id",
            "module",
            "stage",
            "event_type",
            "stage_instance_id",
            "stage_instance_number",
            "started_at",
            "ended_at",
            "duration_seconds",
            "attempt_number",
            "response_version",
            "hint_level",
            "hint_type",
            "difficulty_type",
            "created_at",
        ]
        writer = csv.DictWriter(output, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    "student_code": row.student_code,
                    "session_id": row.session_id,
                    "module": row.module,
                    "stage": row.stage,
                    "event_type": row.event_type,
                    "stage_instance_id": row.stage_instance_id or "",
                    "stage_instance_number": (
                        row.stage_instance_number
                        if row.stage_instance_number is not None
                        else ""
                    ),
                    "started_at": row.started_at or "",
                    "ended_at": row.ended_at or "",
                    "duration_seconds": (
                        row.duration_seconds
                        if row.duration_seconds is not None
                        else ""
                    ),
                    "attempt_number": (
                        row.attempt_number
                        if row.attempt_number is not None
                        else ""
                    ),
                    "response_version": (
                        row.response_version
                        if row.response_version is not None
                        else ""
                    ),
                    "hint_level": (
                        row.hint_level
                        if row.hint_level is not None
                        else ""
                    ),
                    "hint_type": row.hint_type or "",
                    "difficulty_type": row.difficulty_type or "",
                    "created_at": row.created_at,
                }
            )
        return output.getvalue()

    @staticmethod
    def rows_to_events_json(rows: Sequence[EventRow]) -> str:
        """将过程日志转换为 JSON 字符串。"""

        data = [
            {
                "student_code": row.student_code,
                "session_id": row.session_id,
                "module": row.module,
                "stage": row.stage,
                "event_type": row.event_type,
                "stage_instance_id": row.stage_instance_id,
                "stage_instance_number": row.stage_instance_number,
                "started_at": row.started_at,
                "ended_at": row.ended_at,
                "duration_seconds": row.duration_seconds,
                "attempt_number": row.attempt_number,
                "response_version": row.response_version,
                "hint_level": row.hint_level,
                "hint_type": row.hint_type,
                "difficulty_type": row.difficulty_type,
                "created_at": row.created_at,
            }
            for row in rows
        ]
        return json.dumps(data, ensure_ascii=False, indent=2)
