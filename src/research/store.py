"""研究数据存储：研究配置、分组、运行、过程记录、盲评与审计。

设计原则：
- 只存匿名编号，不存姓名、学校等身份信息；
- 所有写入使用参数化 SQL，关键操作写审计日志；
- 评分按量规版本冻结，历史评分不随量规更新而漂移；
- 盲评查询不返回与评分无关的身份信息（本来也不存在）。
"""

from __future__ import annotations

import csv
import io
import json
import re
import secrets
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from src.database import DatabaseError, TrainingDatabase
from src.research.models import (
    Arbitration,
    AuditEntry,
    Batch,
    GROUPS,
    GROUPS as _GROUPS,
    HintRecord,
    Participant,
    PHASES,
    PHASE_LABELS,
    RATER_TYPES,
    ResearchRun,
    ResponseRecord,
    RunSummary,
    ScoreItem,
    Study,
    StudyStats,
    Submission,
)
from src.research.rubrics import DEFAULT_RUBRICS, Rubric, rubric_from_row
from src.scaffold.policy import PolicyState, PriorHint, answer_fingerprint
from src.scaffold.service import ScaffoldResult

_PARTICIPANT_CODE_RE = re.compile(r"^[A-Z0-9_-]{1,30}$")
_STEP_KEY_RE = re.compile(r"^[a-z0-9_]{1,60}$")
_HUMAN_RATER_RE = re.compile(r"^[A-Za-z0-9_-]{1,30}$")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)


def _loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


class ResearchError(DatabaseError):
    """研究数据操作异常基类。"""


class StudyNotFoundError(ResearchError):
    """研究不存在。"""


class ParticipantNotFoundError(ResearchError):
    """参与者不存在。"""


class RunNotFoundError(ResearchError):
    """研究运行不存在。"""


class DuplicateParticipantError(ResearchError):
    """同一研究内参与者编号重复。"""


class ResearchValidationError(ResearchError):
    """输入不合法。"""


class ScoreValidationError(ResearchError):
    """评分不合法。"""


class SubmissionConflictError(ResearchError):
    """同一参与者已有不同内容的交卷快照。"""


class EntryCodeLockedError(ResearchError):
    """参与码连续输错，已临时锁定。"""


def validate_participant_code(raw: str) -> str:
    code = (raw or "").strip().upper()
    if not code:
        raise ResearchValidationError("匿名编号不能为空。")
    if len(code) < 1 or len(code) > 30 or not _PARTICIPANT_CODE_RE.match(code):
        raise ResearchValidationError(
            "匿名编号需为 1-30 位字母、数字、下划线或短横线，例如 P001。"
        )
    return code


def _validate_step_key(step_key: str) -> str:
    key = (step_key or "").strip()
    if not _STEP_KEY_RE.match(key):
        raise ResearchValidationError("步骤标识不合法（只允许小写字母、数字和下划线）。")
    return key


def _row_to_study(row: sqlite3.Row) -> Study:
    return Study(
        id=row["id"],
        title=row["title"],
        description=row["description"],
        status=row["status"],
        config=_loads(row["config_json"], {}),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        external_id=(row["external_id"] or "") if "external_id" in row.keys() else "",
    )


def _row_to_batch(row: sqlite3.Row) -> Batch:
    return Batch(
        id=row["id"],
        study_id=row["study_id"],
        label=row["label"],
        note=row["note"],
        created_at=row["created_at"],
    )


def _row_to_participant(row: sqlite3.Row) -> Participant:
    keys = row.keys()
    return Participant(
        id=int(row["id"]),
        study_id=row["study_id"],
        participant_code=row["participant_code"],
        batch_id=row["batch_id"],
        group_name=row["group_name"],
        student_id=row["student_id"],
        note=row["note"],
        created_at=row["created_at"],
        mode=(row["mode"] or "demo") if "mode" in keys else "demo",
        task_version=(row["task_version"] or "") if "task_version" in keys else "",
        has_entry_code=bool(row["entry_hash"]) if "entry_hash" in keys else False,
    )


def _row_to_run(row: sqlite3.Row) -> ResearchRun:
    return ResearchRun(
        id=row["id"],
        study_id=row["study_id"],
        participant_id=int(row["participant_id"]),
        phase=row["phase"],
        task_id=row["task_id"],
        group_name=row["group_name"],
        status=row["status"],
        scenario_title=row["scenario_title"],
        started_at=row["started_at"],
        completed_at=row["completed_at"],
        config=_loads(row["config_json"], {}),
    )


def _row_to_response(row: sqlite3.Row) -> ResponseRecord:
    return ResponseRecord(
        id=int(row["id"]),
        run_id=row["run_id"],
        step_key=row["step_key"],
        attempt_number=int(row["attempt_number"]),
        answer_text=row["answer_text"],
        duration_seconds=row["duration_seconds"],
        created_at=row["created_at"],
    )


def _row_to_hint(row: sqlite3.Row) -> HintRecord:
    return HintRecord(
        id=int(row["id"]),
        run_id=row["run_id"],
        step_key=row["step_key"],
        difficulty_code=row["difficulty_code"],
        level=int(row["level"]),
        message=row["message"],
        focus=row["focus"],
        answer_fingerprint=row["answer_fingerprint"],
        evidence=tuple(str(item) for item in _loads(row["evidence_json"], [])),
        source=row["source"],
        reason=row["reason"],
        fallback_reason=row["fallback_reason"],
        model_name=row["model_name"],
        prompt_version=row["prompt_version"],
        policy_version=row["policy_version"],
        latency_ms=row["latency_ms"],
        detector=_loads(row["detector_json"], {}),
        requested_more=bool(row["requested_more"]),
        created_at=row["created_at"],
    )


def _row_to_submission(row: sqlite3.Row) -> Submission:
    return Submission(
        id=row["id"],
        study_id=row["study_id"],
        participant_id=int(row["participant_id"]),
        batch_id=row["batch_id"],
        group_name=row["group_name"],
        mode=row["mode"],
        schema_version=row["schema_version"],
        app_version=row["app_version"],
        created_at=row["created_at"],
        completed_at=row["completed_at"],
        status=row["status"],
        payload_sha256=row["payload_sha256"],
        payload_json=row["payload_json"],
        download_count=int(row["download_count"]),
        last_downloaded_at=row["last_downloaded_at"],
    )


def _row_to_score(row: sqlite3.Row) -> ScoreItem:
    return ScoreItem(
        id=int(row["id"]),
        run_id=row["run_id"],
        participant_id=int(row["participant_id"]),
        rubric_id=row["rubric_id"],
        phase=row["phase"],
        dimension=row["dimension"],
        score=float(row["score"]),
        rater_type=row["rater_type"],
        rater_id=row["rater_id"],
        blind_group=row["blind_group"],
        notes=row["notes"],
        detail=_loads(row["detail_json"], {}),
        created_at=row["created_at"],
    )


class ResearchStore:
    """共享同一 SQLite 文件的研究数据服务。"""

    def __init__(
        self,
        db: TrainingDatabase | None = None,
        *,
        db_path: str | Path | None = None,
        install_default_rubrics: bool = True,
    ) -> None:
        self.db = db or TrainingDatabase(db_path)
        self.db.init_database()
        if install_default_rubrics:
            self.ensure_default_rubrics()

    # ------------------------------------------------------------------ #
    # 内部
    # ------------------------------------------------------------------ #
    def _connect(self):
        return self.db._connect()

    def _study_or_raise(self, conn: sqlite3.Connection, study_id: str) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM studies WHERE id = ?", (study_id,)).fetchone()
        if row is None:
            raise StudyNotFoundError(f"研究 {study_id} 不存在。")
        return row

    def _participant_or_raise(
        self, conn: sqlite3.Connection, participant_id: int
    ) -> sqlite3.Row:
        row = conn.execute(
            "SELECT * FROM participants WHERE id = ?", (participant_id,)
        ).fetchone()
        if row is None:
            raise ParticipantNotFoundError(f"参与者 {participant_id} 不存在。")
        return row

    def _run_or_raise(self, conn: sqlite3.Connection, run_id: str) -> sqlite3.Row:
        row = conn.execute(
            "SELECT * FROM research_runs WHERE id = ?", (run_id,)
        ).fetchone()
        if row is None:
            raise RunNotFoundError(f"研究运行 {run_id} 不存在。")
        return row

    def _audit(
        self,
        conn: sqlite3.Connection,
        actor: str,
        action: str,
        *,
        target_type: str = "",
        target_id: str = "",
        detail: Mapping[str, Any] | None = None,
    ) -> None:
        conn.execute(
            "INSERT INTO audit_log (actor, action, target_type, target_id, "
            "detail_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                (actor or "system")[:60],
                action[:80],
                target_type[:40],
                target_id[:80],
                _json(_clean_detail(detail or {})),
                _utc_now(),
            ),
        )

    # ------------------------------------------------------------------ #
    # 研究配置
    # ------------------------------------------------------------------ #
    def create_study(
        self,
        title: str,
        *,
        description: str = "",
        config: Mapping[str, Any] | None = None,
        external_id: str = "",
        actor: str = "researcher",
    ) -> Study:
        title = (title or "").strip()
        if not title:
            raise ResearchValidationError("研究名称不能为空。")
        if len(title) > 120:
            raise ResearchValidationError("研究名称不应超过 120 个字符。")
        external = (external_id or "").strip()[:80]
        study_id = uuid.uuid4().hex
        now = _utc_now()
        default_config = {
            "support_condition": "by_group",  # by_group | ai | no_ai
            "scaffold_source": "mock",  # mock | real | template | off
            "phases": ["pretest", "training", "posttest"],
            "pretest_task": "apple_browning",
            "training_task": "apple_browning",
            "posttest_task": "iron_rusting",
        }
        if config:
            default_config.update(dict(config))
        with self._connect() as conn:
            if external:
                clash = conn.execute(
                    "SELECT id FROM studies WHERE external_id = ?", (external,)
                ).fetchone()
                if clash is not None:
                    raise ResearchValidationError(f"研究编号 {external} 已存在。")
            conn.execute(
                "INSERT INTO studies (id, title, description, status, config_json, "
                "created_at, updated_at, external_id) VALUES (?, ?, ?, 'draft', ?, ?, ?, ?)",
                (
                    study_id,
                    title,
                    description[:2000],
                    _json(default_config),
                    now,
                    now,
                    external,
                ),
            )
            self._audit(
                conn,
                actor,
                "study.create",
                target_type="study",
                target_id=study_id,
                detail={"title": title, "external_id": external},
            )
            row = self._study_or_raise(conn, study_id)
        return _row_to_study(row)

    def find_study_by_external_id(self, external_id: str) -> Study | None:
        value = (external_id or "").strip()[:80]
        if not value:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM studies WHERE external_id = ?", (value,)
            ).fetchone()
        return _row_to_study(row) if row else None

    def ensure_batch(self, study_id: str, label: str, *, note: str = "") -> Batch:
        """按批次名称查找，不存在才创建（导入编号表可重复执行）。"""

        existing = self.find_batch(study_id, label)
        if existing is not None:
            return existing
        return self.create_batch(study_id, label, note=note)

    def find_batch(self, study_id: str, label: str) -> Batch | None:
        value = (label or "").strip()
        if not value:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM batches WHERE study_id = ? AND label = ? "
                "ORDER BY created_at LIMIT 1",
                (study_id, value[:80]),
            ).fetchone()
        return _row_to_batch(row) if row else None

    def get_batch(self, batch_id: str) -> Batch | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM batches WHERE id = ?", (batch_id,)
            ).fetchone()
        return _row_to_batch(row) if row else None

    def update_study(
        self,
        study_id: str,
        *,
        title: str | None = None,
        description: str | None = None,
        status: str | None = None,
        config: Mapping[str, Any] | None = None,
        actor: str = "researcher",
    ) -> Study:
        with self._connect() as conn:
            current = self._study_or_raise(conn, study_id)
            new_config = _loads(current["config_json"], {})
            if config is not None:
                new_config.update(dict(config))
            if status is not None and status not in {"draft", "active", "closed"}:
                raise ResearchValidationError("研究状态只能是 draft/active/closed。")
            conn.execute(
                "UPDATE studies SET title = ?, description = ?, status = ?, "
                "config_json = ?, updated_at = ? WHERE id = ?",
                (
                    (title.strip() if title is not None else current["title"]),
                    (
                        description.strip()[:2000]
                        if description is not None
                        else current["description"]
                    ),
                    status or current["status"],
                    _json(new_config),
                    _utc_now(),
                    study_id,
                ),
            )
            self._audit(
                conn, actor, "study.update", target_type="study", target_id=study_id
            )
            row = self._study_or_raise(conn, study_id)
        return _row_to_study(row)

    def get_study(self, study_id: str) -> Study:
        with self._connect() as conn:
            return _row_to_study(self._study_or_raise(conn, study_id))

    def list_studies(self) -> list[Study]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM studies ORDER BY created_at DESC"
            ).fetchall()
        return [_row_to_study(row) for row in rows]

    # ------------------------------------------------------------------ #
    # 批次与参与者
    # ------------------------------------------------------------------ #
    def create_batch(
        self,
        study_id: str,
        label: str,
        *,
        note: str = "",
        actor: str = "researcher",
    ) -> Batch:
        label = (label or "").strip()
        if not label:
            raise ResearchValidationError("批次名称不能为空。")
        batch_id = uuid.uuid4().hex
        now = _utc_now()
        with self._connect() as conn:
            self._study_or_raise(conn, study_id)
            conn.execute(
                "INSERT INTO batches (id, study_id, label, note, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (batch_id, study_id, label[:80], note[:300], now),
            )
            self._audit(
                conn, actor, "batch.create", target_type="batch", target_id=batch_id
            )
            row = conn.execute(
                "SELECT * FROM batches WHERE id = ?", (batch_id,)
            ).fetchone()
        return _row_to_batch(row)

    def list_batches(self, study_id: str) -> list[Batch]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM batches WHERE study_id = ? ORDER BY created_at",
                (study_id,),
            ).fetchall()
        return [_row_to_batch(row) for row in rows]

    def add_participant(
        self,
        study_id: str,
        participant_code: str,
        *,
        batch_id: str | None = None,
        group_name: str = "unassigned",
        student_id: int | None = None,
        note: str = "",
        mode: str = "demo",
        task_version: str = "v1",
        entry_hash: str = "",
        actor: str = "researcher",
    ) -> Participant:
        code = validate_participant_code(participant_code)
        if group_name not in GROUPS:
            raise ResearchValidationError("分组只能是 experiment/control/unassigned。")
        if mode not in {"formal", "rehearsal", "demo"}:
            raise ResearchValidationError("模式只能是 formal/rehearsal/demo。")
        now = _utc_now()
        with self._connect() as conn:
            self._study_or_raise(conn, study_id)
            if batch_id:
                batch = conn.execute(
                    "SELECT * FROM batches WHERE id = ? AND study_id = ?",
                    (batch_id, study_id),
                ).fetchone()
                if batch is None:
                    raise ResearchValidationError("批次不存在或不属于该研究。")
            existing = conn.execute(
                "SELECT id FROM participants WHERE study_id = ? AND participant_code = ?",
                (study_id, code),
            ).fetchone()
            if existing is not None:
                raise DuplicateParticipantError(f"参与者编号 {code} 已存在。")
            if entry_hash:
                clash = conn.execute(
                    "SELECT id FROM participants WHERE entry_hash = ?", (entry_hash,)
                ).fetchone()
                if clash is not None:
                    raise ResearchValidationError("该参与码已被其他参与者使用。")
            try:
                cursor = conn.execute(
                    "INSERT INTO participants (study_id, participant_code, batch_id, "
                    "group_name, student_id, note, created_at, mode, task_version, "
                    "entry_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        study_id,
                        code,
                        batch_id,
                        group_name,
                        student_id,
                        note[:300],
                        now,
                        mode,
                        (task_version or "v1")[:20],
                        entry_hash or None,
                    ),
                )
            except sqlite3.IntegrityError as error:
                raise DuplicateParticipantError(f"参与者编号 {code} 已存在。") from error
            participant_id = int(cursor.lastrowid)
            self._audit(
                conn,
                actor,
                "participant.add",
                target_type="participant",
                target_id=str(participant_id),
                detail={"code": code, "mode": mode, "has_entry_code": bool(entry_hash)},
            )
            row = self._participant_or_raise(conn, participant_id)
        return _row_to_participant(row)

    def find_participant_by_entry_hash(self, entry_hash: str) -> Participant | None:
        value = (entry_hash or "").strip()
        if not value:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM participants WHERE entry_hash = ?", (value,)
            ).fetchone()
        return _row_to_participant(row) if row else None

    def set_entry_code(
        self, participant_id: int, entry_hash: str, *, actor: str = "researcher"
    ) -> Participant:
        """给已存在的参与者补发参与码；不会重置任何作答进度。"""

        value = (entry_hash or "").strip()
        if not value:
            raise ResearchValidationError("参与码摘要不能为空。")
        with self._connect() as conn:
            participant = self._participant_or_raise(conn, participant_id)
            clash = conn.execute(
                "SELECT id FROM participants WHERE entry_hash = ? AND id != ?",
                (value, participant_id),
            ).fetchone()
            if clash is not None:
                raise ResearchValidationError("该参与码已被其他参与者使用。")
            conn.execute(
                "UPDATE participants SET entry_hash = ? WHERE id = ?",
                (value, participant_id),
            )
            self._audit(
                conn,
                actor,
                "participant.entry_code",
                target_type="participant",
                target_id=str(participant_id),
                detail={"code": participant["participant_code"]},
            )
            row = self._participant_or_raise(conn, participant_id)
        return _row_to_participant(row)

    def list_participants(
        self,
        study_id: str,
        *,
        group_name: str | None = None,
        batch_id: str | None = None,
    ) -> list[Participant]:
        query = "SELECT * FROM participants WHERE study_id = ?"
        params: list[Any] = [study_id]
        if group_name:
            query += " AND group_name = ?"
            params.append(group_name)
        if batch_id:
            query += " AND batch_id = ?"
            params.append(batch_id)
        query += " ORDER BY participant_code"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [_row_to_participant(row) for row in rows]

    def get_participant(self, participant_id: int) -> Participant:
        with self._connect() as conn:
            return _row_to_participant(self._participant_or_raise(conn, participant_id))

    def find_participant(self, study_id: str, participant_code: str) -> Participant | None:
        """按编号查参与者（学生端登录用），不暴露内部主键。"""

        code = (participant_code or "").strip().upper()
        if not code:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM participants WHERE study_id = ? AND participant_code = ?",
                (study_id, code),
            ).fetchone()
        return _row_to_participant(row) if row else None

    def assign_group(
        self,
        participant_id: int,
        *,
        actor: str = "researcher",
    ) -> Participant:
        """平衡随机分组：哪组少就进哪组；持平时先进实验组。

        研究者可随后手工调整（update_participant_group），审计日志会记录。
        """

        with self._connect() as conn:
            participant = self._participant_or_raise(conn, participant_id)
            counts = {
                row["group_name"]: int(row["count"])
                for row in conn.execute(
                    "SELECT group_name, COUNT(*) AS count FROM participants "
                    "WHERE study_id = ? AND group_name IN ('experiment','control') "
                    "GROUP BY group_name",
                    (participant["study_id"],),
                ).fetchall()
            }
            experiment = counts.get("experiment", 0)
            control = counts.get("control", 0)
            if not (participant["group_name"] in {"experiment", "control"}):
                target = "experiment" if experiment <= control else "control"
                conn.execute(
                    "UPDATE participants SET group_name = ? WHERE id = ?",
                    (target, participant_id),
                )
            else:
                target = participant["group_name"]
            self._audit(
                conn,
                actor,
                "participant.assign_group",
                target_type="participant",
                target_id=str(participant_id),
                detail={"group": target},
            )
            row = self._participant_or_raise(conn, participant_id)
        return _row_to_participant(row)

    def set_participant_group(
        self,
        participant_id: int,
        group_name: str,
        *,
        actor: str = "researcher",
    ) -> Participant:
        if group_name not in GROUPS:
            raise ResearchValidationError("分组只能是 experiment/control/unassigned。")
        with self._connect() as conn:
            self._participant_or_raise(conn, participant_id)
            conn.execute(
                "UPDATE participants SET group_name = ? WHERE id = ?",
                (group_name, participant_id),
            )
            self._audit(
                conn,
                actor,
                "participant.set_group",
                target_type="participant",
                target_id=str(participant_id),
                detail={"group": group_name},
            )
            row = self._participant_or_raise(conn, participant_id)
        return _row_to_participant(row)

    # ------------------------------------------------------------------ #
    # 研究运行
    # ------------------------------------------------------------------ #
    def start_run(
        self,
        study_id: str,
        participant_id: int,
        phase: str,
        task_id: str,
        *,
        scenario_title: str = "",
        config: Mapping[str, Any] | None = None,
        actor: str = "system",
    ) -> ResearchRun:
        if phase not in PHASES:
            raise ResearchValidationError("阶段只能是 pretest/training/posttest。")
        task_id = (task_id or "").strip()
        if not task_id:
            raise ResearchValidationError("任务标识不能为空。")
        run_id = uuid.uuid4().hex
        now = _utc_now()
        with self._connect() as conn:
            self._study_or_raise(conn, study_id)
            participant = self._participant_or_raise(conn, participant_id)
            if participant["study_id"] != study_id:
                raise ResearchValidationError("参与者不属于该研究。")
            conn.execute(
                "INSERT INTO research_runs (id, study_id, participant_id, phase, "
                "task_id, group_name, status, scenario_title, started_at, config_json) "
                "VALUES (?, ?, ?, ?, ?, ?, 'in_progress', ?, ?, ?)",
                (
                    run_id,
                    study_id,
                    participant_id,
                    phase,
                    task_id[:80],
                    participant["group_name"],
                    scenario_title[:120],
                    now,
                    _json(dict(config or {})),
                ),
            )
            self._audit(
                conn,
                actor,
                "run.start",
                target_type="run",
                target_id=run_id,
                detail={
                    "phase": phase,
                    "task": task_id,
                    "participant": participant["participant_code"],
                },
            )
            row = self._run_or_raise(conn, run_id)
        return _row_to_run(row)

    def start_or_resume_run(
        self,
        study_id: str,
        participant_id: int,
        phase: str,
        task_id: str,
        *,
        scenario_title: str = "",
        config: Mapping[str, Any] | None = None,
        actor: str = "system",
    ) -> ResearchRun:
        """同一参与者同一阶段同一任务刷新页面时不重复建运行。"""

        existing = self.find_run(participant_id, phase, task_id)
        if existing is not None:
            return existing
        return self.start_run(
            study_id,
            participant_id,
            phase,
            task_id,
            scenario_title=scenario_title,
            config=config,
            actor=actor,
        )

    def find_run(
        self, participant_id: int, phase: str, task_id: str
    ) -> ResearchRun | None:
        key = (task_id or "").strip()[:80]
        if not key:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM research_runs WHERE participant_id = ? AND phase = ? "
                "AND task_id = ? AND status != 'abandoned' "
                "ORDER BY started_at DESC LIMIT 1",
                (participant_id, phase, key),
            ).fetchone()
        return _row_to_run(row) if row is not None else None

    def get_run(self, run_id: str) -> ResearchRun:
        with self._connect() as conn:
            return _row_to_run(self._run_or_raise(conn, run_id))

    def complete_run(
        self,
        run_id: str,
        *,
        status: str = "completed",
        actor: str = "system",
    ) -> ResearchRun:
        if status not in {"completed", "abandoned"}:
            raise ResearchValidationError("只能标记为 completed 或 abandoned。")
        with self._connect() as conn:
            self._run_or_raise(conn, run_id)
            conn.execute(
                "UPDATE research_runs SET status = ?, completed_at = ? WHERE id = ?",
                (status, _utc_now(), run_id),
            )
            self._audit(
                conn,
                actor,
                "run.complete",
                target_type="run",
                target_id=run_id,
                detail={"status": status},
            )
            row = self._run_or_raise(conn, run_id)
        return _row_to_run(row)

    def list_runs(
        self,
        study_id: str,
        *,
        phase: str | None = None,
        status: str | None = None,
        group_name: str | None = None,
        participant_code: str | None = None,
        limit: int | None = 500,
    ) -> list[RunSummary]:
        query = (
            "SELECT rr.*, p.participant_code, COALESCE(b.label, '') AS batch_label, "
            "(SELECT COUNT(*) FROM research_responses x WHERE x.run_id = rr.id) "
            "AS response_count, "
            "(SELECT COUNT(*) FROM research_hints h WHERE h.run_id = rr.id) "
            "AS hint_count, "
            "(SELECT COALESCE(MAX(h.level), 0) FROM research_hints h "
            " WHERE h.run_id = rr.id) AS highest_hint_level "
            "FROM research_runs rr "
            "JOIN participants p ON p.id = rr.participant_id "
            "LEFT JOIN batches b ON b.id = p.batch_id "
            "WHERE rr.study_id = ?"
        )
        params: list[Any] = [study_id]
        if phase:
            query += " AND rr.phase = ?"
            params.append(phase)
        if status:
            query += " AND rr.status = ?"
            params.append(status)
        if group_name:
            query += " AND rr.group_name = ?"
            params.append(group_name)
        if participant_code:
            query += " AND p.participant_code = ?"
            params.append(validate_participant_code(participant_code))
        query += " ORDER BY rr.started_at DESC"
        if limit is not None:
            query += " LIMIT ?"
            params.append(max(1, min(limit, 2000)))
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [
            RunSummary(
                run=_row_to_run(row),
                participant_code=row["participant_code"],
                batch_label=row["batch_label"],
                response_count=int(row["response_count"]),
                hint_count=int(row["hint_count"]),
                highest_hint_level=int(row["highest_hint_level"]),
            )
            for row in rows
        ]

    # ------------------------------------------------------------------ #
    # 回答 / 事件 / 提示
    # ------------------------------------------------------------------ #
    def save_response(
        self,
        run_id: str,
        step_key: str,
        answer_text: str,
        *,
        duration_seconds: float | None = None,
    ) -> ResponseRecord:
        key = _validate_step_key(step_key)
        stored = (answer_text or "")[:50000]
        now = _utc_now()
        with self._connect() as conn:
            self._run_or_raise(conn, run_id)
            conn.execute("BEGIN IMMEDIATE")
            latest = conn.execute(
                "SELECT * FROM research_responses WHERE run_id = ? AND step_key = ? "
                "ORDER BY id DESC LIMIT 1",
                (run_id, key),
            ).fetchone()
            if latest is not None and latest["answer_text"] == stored:
                return _row_to_response(latest)
            attempt = int(
                conn.execute(
                    "SELECT COALESCE(MAX(attempt_number), 0) AS m "
                    "FROM research_responses WHERE run_id = ? AND step_key = ?",
                    (run_id, key),
                ).fetchone()["m"]
            ) + 1
            cursor = conn.execute(
                "INSERT INTO research_responses (run_id, step_key, attempt_number, "
                "answer_text, duration_seconds, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (run_id, key, attempt, stored, duration_seconds, now),
            )
            row = conn.execute(
                "SELECT * FROM research_responses WHERE id = ?",
                (int(cursor.lastrowid),),
            ).fetchone()
        return _row_to_response(row)

    def responses_for(
        self, run_id: str, step_key: str | None = None
    ) -> list[ResponseRecord]:
        query = "SELECT * FROM research_responses WHERE run_id = ?"
        params: list[Any] = [run_id]
        if step_key:
            query += " AND step_key = ?"
            params.append(_validate_step_key(step_key))
        query += " ORDER BY id"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [_row_to_response(row) for row in rows]

    def latest_response(
        self, run_id: str, step_key: str
    ) -> ResponseRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM research_responses WHERE run_id = ? AND step_key = ? "
                "ORDER BY id DESC LIMIT 1",
                (run_id, _validate_step_key(step_key)),
            ).fetchone()
        return _row_to_response(row) if row else None

    def log_event(
        self,
        run_id: str,
        event_key: str,
        event_type: str,
        *,
        step_key: str = "",
        metadata: Mapping[str, Any] | None = None,
    ) -> int:
        event_key = (event_key or "").strip()
        event_type = (event_type or "").strip()
        if not event_key or not event_type:
            raise ResearchValidationError("事件标识和类型不能为空。")
        key = _validate_step_key(step_key) if step_key else ""
        now = _utc_now()
        with self._connect() as conn:
            self._run_or_raise(conn, run_id)
            cursor = conn.execute(
                "INSERT OR IGNORE INTO research_events (run_id, event_key, event_type, "
                "step_key, metadata_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    run_id,
                    event_key[:120],
                    event_type[:60],
                    key,
                    _json(_clean_detail(metadata or {})),
                    now,
                ),
            )
            if cursor.rowcount:
                return int(cursor.lastrowid)
            row = conn.execute(
                "SELECT id FROM research_events WHERE run_id = ? AND event_key = ?",
                (run_id, event_key[:120]),
            ).fetchone()
        return int(row["id"]) if row else 0

    def events_for(self, run_id: str) -> list[sqlite3.Row]:
        with self._connect() as conn:
            return list(
                conn.execute(
                    "SELECT * FROM research_events WHERE run_id = ? ORDER BY id",
                    (run_id,),
                ).fetchall()
            )

    def save_hint(
        self,
        run_id: str,
        step_key: str,
        result: ScaffoldResult,
        *,
        answer_text: str = "",
        requested_more: bool = False,
    ) -> HintRecord:
        key = _validate_step_key(step_key)
        now = _utc_now()
        with self._connect() as conn:
            self._run_or_raise(conn, run_id)
            cursor = conn.execute(
                "INSERT INTO research_hints (run_id, step_key, difficulty_code, level, "
                "message, focus, answer_fingerprint, evidence_json, source, reason, "
                "fallback_reason, model_name, prompt_version, policy_version, latency_ms, "
                "detector_json, requested_more, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    run_id,
                    key,
                    result.code,
                    int(result.level),
                    result.message[:2000],
                    result.focus[:300],
                    answer_fingerprint(answer_text) if answer_text.strip() else "",
                    _json(list(result.evidence)),
                    result.source[:20],
                    result.reason[:60],
                    result.fallback_reason[:300],
                    result.model_name[:80],
                    result.prompt_version[:40],
                    result.policy_version[:40],
                    float(result.latency_ms),
                    _json(result.detector),
                    1 if requested_more else 0,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM research_hints WHERE id = ?",
                (int(cursor.lastrowid),),
            ).fetchone()
        return _row_to_hint(row)

    def hints_for(
        self, run_id: str, step_key: str | None = None
    ) -> list[HintRecord]:
        query = "SELECT * FROM research_hints WHERE run_id = ?"
        params: list[Any] = [run_id]
        if step_key:
            query += " AND step_key = ?"
            params.append(_validate_step_key(step_key))
        query += " ORDER BY id"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [_row_to_hint(row) for row in rows]

    def prior_hints(self, run_id: str, step_key: str) -> tuple[PriorHint, ...]:
        return tuple(
            PriorHint(
                code=hint.difficulty_code,
                level=hint.level,
                answer_fingerprint=hint.answer_fingerprint,
                created_at=hint.created_at,
            )
            for hint in self.hints_for(run_id, step_key)
            if hint.difficulty_code and hint.difficulty_code != "NONE"
        )

    def build_policy_state(
        self,
        run_id: str,
        step_key: str,
        module: str,
        answer_text: str,
        *,
        allowed: bool = True,
        request_more: bool = False,
    ) -> PolicyState:
        return PolicyState(
            module=module,
            prior_hints=self.prior_hints(run_id, step_key),
            request_kind="request_more" if request_more else "auto",
            current_fingerprint=(
                answer_fingerprint(answer_text) if answer_text.strip() else ""
            ),
            allowed=allowed,
        )

    # ------------------------------------------------------------------ #
    # 量规与评分
    # ------------------------------------------------------------------ #
    def install_rubric(self, rubric: Rubric) -> None:
        self.ensure_rubric(rubric)

    def ensure_rubric(self, rubric: Rubric) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO rubric_versions (id, name, version, "
                "dimensions_json, active, created_at) VALUES (?, ?, ?, ?, 1, ?)",
                (
                    rubric.id,
                    rubric.name,
                    rubric.version,
                    _json(rubric.to_dict()),
                    _utc_now(),
                ),
            )

    def ensure_default_rubrics(self) -> None:
        for rubric in DEFAULT_RUBRICS:
            self.ensure_rubric(rubric)

    def get_rubric(self, rubric_id: str) -> Rubric:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM rubric_versions WHERE id = ?", (rubric_id,)
            ).fetchone()
        if row is None:
            raise ResearchValidationError(f"量规 {rubric_id} 不存在。")
        return rubric_from_row(row)

    def list_rubrics(self, *, scope: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM rubric_versions ORDER BY name, created_at"
            ).fetchall()
        items = [
            {
                "id": row["id"],
                "name": row["name"],
                "version": row["version"],
                "scope": _loads(row["dimensions_json"], {}).get("scope", ""),
                "dimensions": rubric_from_row(row).dimensions,
            }
            for row in rows
        ]
        if scope:
            items = [item for item in items if item["scope"] == scope]
        return items

    def save_scores(
        self,
        run_id: str,
        rubric: Rubric | str,
        scores: Mapping[str, float],
        *,
        rater_type: str,
        rater_id: str,
        blind_group: str = "",
        notes: str = "",
        detail: Mapping[str, Any] | None = None,
    ) -> list[ScoreItem]:
        rubric_obj = rubric if isinstance(rubric, Rubric) else self.get_rubric(rubric)
        rubric_id = rubric_obj.id
        if rater_type not in RATER_TYPES:
            raise ScoreValidationError("评分者类型只能是 human 或 ai。")
        if rater_type == "human" and not _HUMAN_RATER_RE.match((rater_id or "").strip()):
            raise ScoreValidationError("人工评分者编号不合法。")
        rater_id = (rater_id or "").strip()[:60]
        if not rater_id:
            raise ScoreValidationError("评分者编号不能为空。")
        try:
            rubric_obj.validate_scores(scores)
        except ValueError as error:
            raise ScoreValidationError(str(error)) from error
        stored_detail = _json(dict(detail or {}))
        now = _utc_now()
        saved: list[ScoreItem] = []
        with self._connect() as conn:
            run = self._run_or_raise(conn, run_id)
            if run["status"] != "completed":
                raise ScoreValidationError("运行尚未完成，不能评分；请先提交该参与者的作答。")
            for dimension, value in scores.items():
                conn.execute(
                    "INSERT INTO score_items (run_id, participant_id, rubric_id, phase, "
                    "dimension, score, rater_type, rater_id, blind_group, notes, "
                    "detail_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(run_id, rubric_id, dimension, rater_type, rater_id) "
                    "DO UPDATE SET score = excluded.score, notes = excluded.notes, "
                    "detail_json = excluded.detail_json, created_at = excluded.created_at",
                    (
                        run_id,
                        int(run["participant_id"]),
                        rubric_id,
                        run["phase"],
                        dimension,
                        float(value),
                        rater_type,
                        rater_id,
                        blind_group[:20],
                        notes[:500],
                        stored_detail,
                        now,
                    ),
                )
            self._audit(
                conn,
                rater_type + ":" + rater_id,
                "score.save",
                target_type="run",
                target_id=run_id,
                detail={"rubric": rubric_id, "dimensions": sorted(scores)},
            )
            rows = conn.execute(
                "SELECT * FROM score_items WHERE run_id = ? AND rubric_id = ? "
                "AND rater_type = ? AND rater_id = ? ORDER BY dimension",
                (run_id, rubric_id, rater_type, rater_id),
            ).fetchall()
        saved = [_row_to_score(row) for row in rows]
        return saved

    def scores_for_run(self, run_id: str) -> list[ScoreItem]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM score_items WHERE run_id = ? "
                "ORDER BY rubric_id, dimension, rater_type, rater_id",
                (run_id,),
            ).fetchall()
        return [_row_to_score(row) for row in rows]

    def human_scores_for_run(self, run_id: str) -> list[ScoreItem]:
        return [item for item in self.scores_for_run(run_id) if item.rater_type == "human"]

    def ai_scores_for_run(self, run_id: str) -> list[ScoreItem]:
        return [item for item in self.scores_for_run(run_id) if item.rater_type == "ai"]

    def raters(self, rubric_id: str = "", *, rater_type: str = "human") -> list[str]:
        query = (
            "SELECT DISTINCT rater_id FROM score_items WHERE rater_type = ?"
        )
        params: list[Any] = [rater_type]
        if rubric_id:
            query += " AND rubric_id = ?"
            params.append(rubric_id)
        query += " ORDER BY rater_id"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [row["rater_id"] for row in rows]

    def blind_queue(
        self,
        rubric_id: str,
        rater_id: str,
        *,
        study_id: str = "",
        phase: str = "posttest",
        limit: int = 100,
    ) -> list[RunSummary]:
        """返回该评分者尚未评过的、已完成运行（盲评队列）。

        不返回任何组别之外的参与者信息；组别仍保留给研究者，评分界面应隐藏。
        """

        query = (
            "SELECT rr.*, p.participant_code, COALESCE(b.label, '') AS batch_label, "
            "(SELECT COUNT(*) FROM research_responses x WHERE x.run_id = rr.id) "
            "AS response_count, "
            "(SELECT COUNT(*) FROM research_hints h WHERE h.run_id = rr.id) "
            "AS hint_count, "
            "(SELECT COALESCE(MAX(h.level), 0) FROM research_hints h "
            " WHERE h.run_id = rr.id) AS highest_hint_level "
            "FROM research_runs rr "
            "JOIN participants p ON p.id = rr.participant_id "
            "LEFT JOIN batches b ON b.id = p.batch_id "
            "WHERE rr.phase = ? AND rr.status = 'completed'"
        )
        params: list[Any] = [phase]
        if study_id:
            query += " AND rr.study_id = ?"
            params.append(study_id)
        query += (
            " AND NOT EXISTS (SELECT 1 FROM score_items s WHERE s.run_id = rr.id "
            " AND s.rubric_id = ? AND s.rater_type = 'human' AND s.rater_id = ?) "
            "ORDER BY rr.started_at LIMIT ?"
        )
        params.extend([rubric_id, rater_id, max(1, min(limit, 500))])
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [
            RunSummary(
                run=_row_to_run(row),
                participant_code=row["participant_code"],
                batch_label=row["batch_label"],
                response_count=int(row["response_count"]),
                hint_count=int(row["hint_count"]),
                highest_hint_level=int(row["highest_hint_level"]),
            )
            for row in rows
        ]

    def paired_scores(
        self,
        rubric_id: str,
        dimension: str,
        *,
        phase: str = "posttest",
    ) -> list[tuple[str, dict[str, float]]]:
        """返回 [(run_id, {rater_id: score})]，供一致性分析使用。"""

        with self._connect() as conn:
            rows = conn.execute(
                "SELECT run_id, rater_id, score FROM score_items "
                "WHERE rubric_id = ? AND dimension = ? AND phase = ? "
                "AND rater_type = 'human' ORDER BY run_id",
                (rubric_id, dimension, phase),
            ).fetchall()
        grouped: dict[str, dict[str, float]] = {}
        for row in rows:
            grouped.setdefault(row["run_id"], {})[row["rater_id"]] = float(row["score"])
        return sorted(grouped.items())

    def arbitration_candidates(
        self,
        rubric_id: str,
        *,
        phase: str = "posttest",
        min_diff: float = 2.0,
    ) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT a.run_id, rr.participant_id, p.participant_code, a.dimension, "
                "a.rater_id AS rater_a, a.score AS score_a, "
                "b.rater_id AS rater_b, b.score AS score_b "
                "FROM score_items a "
                "JOIN score_items b ON a.run_id = b.run_id "
                " AND a.rubric_id = b.rubric_id AND a.dimension = b.dimension "
                " AND a.phase = b.phase AND a.rater_type = 'human' "
                " AND b.rater_type = 'human' AND a.rater_id < b.rater_id "
                "JOIN research_runs rr ON rr.id = a.run_id "
                "JOIN participants p ON p.id = rr.participant_id "
                "LEFT JOIN score_arbitrations s ON s.run_id = a.run_id "
                " AND s.dimension = a.dimension "
                "WHERE a.rubric_id = ? AND a.phase = ? "
                "AND ABS(a.score - b.score) >= ? AND s.id IS NULL "
                "ORDER BY a.run_id, a.dimension",
                (rubric_id, phase, float(min_diff)),
            ).fetchall()
        return [
            {
                "run_id": row["run_id"],
                "participant_code": row["participant_code"],
                "dimension": row["dimension"],
                "rater_a": row["rater_a"],
                "score_a": float(row["score_a"]),
                "rater_b": row["rater_b"],
                "score_b": float(row["score_b"]),
                "diff": abs(float(row["score_a"]) - float(row["score_b"])),
            }
            for row in rows
        ]

    def save_arbitration(
        self,
        run_id: str,
        dimension: str,
        *,
        rater_a: str,
        rater_b: str,
        final_score: float,
        reason: str = "",
        arbiter: str = "",
        actor: str = "researcher",
    ) -> Arbitration:
        with self._connect() as conn:
            run = self._run_or_raise(conn, run_id)
            if run["status"] != "completed":
                raise ScoreValidationError("运行尚未完成，不能仲裁评分。")
            rubric_rows = conn.execute(
                "SELECT rubric_id FROM score_items WHERE run_id = ? AND dimension = ? "
                "AND rater_type = 'human'",
                (run_id, dimension),
            ).fetchall()
            if not rubric_rows:
                raise ResearchValidationError("该运行没有该维度的人工评分。")
            rubric_id = rubric_rows[0]["rubric_id"]
            rubric = self.get_rubric(rubric_id)
            dim = rubric.dimension(dimension)
            if rater_a == rater_b:
                raise ScoreValidationError("仲裁的两名评分者不能相同。")
            if dim.integer_only and float(final_score) != int(final_score):
                raise ScoreValidationError("该维度只接受整数分数。")
            if final_score < dim.min_score or final_score > dim.max_score:
                raise ScoreValidationError(
                    f"仲裁分数应在 {dim.min_score:g}-{dim.max_score:g} 之间。"
                )
            score_a_row = conn.execute(
                "SELECT score FROM score_items WHERE run_id = ? AND dimension = ? "
                "AND rater_type = 'human' AND rater_id = ?",
                (run_id, dimension, rater_a),
            ).fetchone()
            score_b_row = conn.execute(
                "SELECT score FROM score_items WHERE run_id = ? AND dimension = ? "
                "AND rater_type = 'human' AND rater_id = ?",
                (run_id, dimension, rater_b),
            ).fetchone()
            if score_a_row is None or score_b_row is None:
                raise ScoreValidationError("两名评分者都需要先给出该维度的分数，才能仲裁。")
            conn.execute(
                "INSERT INTO score_arbitrations (run_id, dimension, rater_a, score_a, "
                "rater_b, score_b, final_score, reason, arbiter, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(run_id, dimension) DO UPDATE SET final_score = excluded.final_score, "
                "reason = excluded.reason, arbiter = excluded.arbiter, "
                "created_at = excluded.created_at",
                (
                    run_id,
                    dimension,
                    rater_a,
                    float(score_a_row["score"]) if score_a_row else None,
                    rater_b,
                    float(score_b_row["score"]) if score_b_row else None,
                    float(final_score),
                    reason[:500],
                    arbiter[:60],
                    _utc_now(),
                ),
            )
            self._audit(
                conn,
                actor,
                "score.arbitrate",
                target_type="run",
                target_id=run_id,
                detail={"dimension": dimension, "final": final_score},
            )
            row = conn.execute(
                "SELECT * FROM score_arbitrations WHERE run_id = ? AND dimension = ?",
                (run_id, dimension),
            ).fetchone()
        return Arbitration(
            id=int(row["id"]),
            run_id=row["run_id"],
            dimension=row["dimension"],
            rater_a=row["rater_a"],
            score_a=row["score_a"],
            rater_b=row["rater_b"],
            score_b=row["score_b"],
            final_score=float(row["final_score"]),
            reason=row["reason"],
            arbiter=row["arbiter"],
            created_at=row["created_at"],
        )

    def arbitrations_for(self, run_id: str) -> list[Arbitration]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM score_arbitrations WHERE run_id = ? ORDER BY dimension",
                (run_id,),
            ).fetchall()
        return [
            Arbitration(
                id=int(row["id"]),
                run_id=row["run_id"],
                dimension=row["dimension"],
                rater_a=row["rater_a"],
                score_a=row["score_a"],
                rater_b=row["rater_b"],
                score_b=row["score_b"],
                final_score=float(row["final_score"]),
                reason=row["reason"],
                arbiter=row["arbiter"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    # ------------------------------------------------------------------ #
    # 审计 / 统计 / 导出
    # ------------------------------------------------------------------ #
    def audit(
        self,
        actor: str,
        action: str,
        *,
        target_type: str = "",
        target_id: str = "",
        detail: Mapping[str, Any] | None = None,
    ) -> None:
        with self._connect() as conn:
            self._audit(
                conn,
                actor,
                action,
                target_type=target_type,
                target_id=target_id,
                detail=detail,
            )

    def audit_entries(
        self, *, limit: int = 200, target_type: str | None = None
    ) -> list[AuditEntry]:
        query = "SELECT * FROM audit_log"
        params: list[Any] = []
        if target_type:
            query += " WHERE target_type = ?"
            params.append(target_type)
        query += " ORDER BY id DESC LIMIT ?"
        params.append(max(1, min(limit, 2000)))
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [
            AuditEntry(
                id=int(row["id"]),
                actor=row["actor"],
                action=row["action"],
                target_type=row["target_type"],
                target_id=row["target_id"],
                detail=_loads(row["detail_json"], {}),
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def stats(self, study_id: str) -> StudyStats:
        with self._connect() as conn:
            self._study_or_raise(conn, study_id)
            group_rows = conn.execute(
                "SELECT group_name, COUNT(*) AS count FROM participants "
                "WHERE study_id = ? GROUP BY group_name",
                (study_id,),
            ).fetchall()
            groups = {row["group_name"]: int(row["count"]) for row in group_rows}
            totals = conn.execute(
                "SELECT COUNT(*) AS total, "
                "SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed "
                "FROM research_runs WHERE study_id = ?",
                (study_id,),
            ).fetchone()
            phase_rows = conn.execute(
                "SELECT phase, group_name, COUNT(*) AS count FROM research_runs "
                "WHERE study_id = ? AND status = 'completed' "
                "GROUP BY phase, group_name",
                (study_id,),
            ).fetchall()
            hint_rows = conn.execute(
                "SELECT h.level, COUNT(*) AS count FROM research_hints h "
                "JOIN research_runs rr ON rr.id = h.run_id "
                "WHERE rr.study_id = ? GROUP BY h.level",
                (study_id,),
            ).fetchall()
        by_phase: dict[str, dict[str, int]] = {}
        for row in phase_rows:
            by_phase.setdefault(row["phase"], {})[row["group_name"]] = int(row["count"])
        total = int(totals["total"] or 0) if totals else 0
        completed = int(totals["completed"] or 0) if totals else 0
        return StudyStats(
            participants=sum(groups.values()),
            experiment=groups.get("experiment", 0),
            control=groups.get("control", 0),
            unassigned=groups.get("unassigned", 0),
            runs_by_phase=by_phase,
            hint_levels={int(row["level"]): int(row["count"]) for row in hint_rows},
            completed_runs=completed,
            total_runs=total,
        )

    # ------------------------------------------------------------------ #
    # 学生会话（并发锁）与参与码登录保护
    # ------------------------------------------------------------------ #
    def active_session_count(
        self, participant_id: int, *, stale_seconds: int = 1200
    ) -> int:
        cutoff = (
            datetime.now(timezone.utc) - timedelta(seconds=max(60, stale_seconds))
        ).isoformat(timespec="seconds")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM participant_sessions "
                "WHERE participant_id = ? AND revoked_at IS NULL "
                "AND last_seen_at >= ?",
                (participant_id, cutoff),
            ).fetchone()
        return int(row["n"])

    def create_participant_session(
        self, participant_id: int, token_hash: str
    ) -> None:
        now = _utc_now()
        with self._connect() as conn:
            self._participant_or_raise(conn, participant_id)
            conn.execute(
                "INSERT INTO participant_sessions (participant_id, token_hash, "
                "created_at, last_seen_at) VALUES (?, ?, ?, ?)",
                (participant_id, token_hash, now, now),
            )

    def touch_participant_session(self, token_hash: str) -> int | None:
        """刷新会话；返回 participant_id，令牌无效则返回 None。"""

        now = _utc_now()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT participant_id FROM participant_sessions "
                "WHERE token_hash = ? AND revoked_at IS NULL",
                (token_hash,),
            ).fetchone()
            if row is None:
                return None
            conn.execute(
                "UPDATE participant_sessions SET last_seen_at = ? "
                "WHERE token_hash = ? AND revoked_at IS NULL",
                (now, token_hash),
            )
        return int(row["participant_id"])

    def revoke_session(self, token_hash: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE participant_sessions SET revoked_at = ? "
                "WHERE token_hash = ? AND revoked_at IS NULL",
                (_utc_now(), token_hash),
            )

    def revoke_other_sessions(self, participant_id: int, keep_token_hash: str) -> int:
        now = _utc_now()
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE participant_sessions SET revoked_at = ? "
                "WHERE participant_id = ? AND token_hash != ? AND revoked_at IS NULL",
                (now, participant_id, keep_token_hash),
            )
        return int(cursor.rowcount)

    def entry_lock_state(self, code_hash: str) -> tuple[int, str | None]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT failures, locked_until FROM entry_attempts WHERE code_hash = ?",
                (code_hash,),
            ).fetchone()
        if row is None:
            return 0, None
        return int(row["failures"]), row["locked_until"]

    def is_entry_locked(self, code_hash: str) -> bool:
        _, locked_until = self.entry_lock_state(code_hash)
        if not locked_until:
            return False
        try:
            return datetime.fromisoformat(locked_until) > datetime.now(timezone.utc)
        except ValueError:
            return False

    def register_entry_failure(
        self,
        code_hash: str,
        *,
        max_failures: int = 5,
        lock_seconds: int = 60,
    ) -> tuple[int, str | None]:
        """记录一次错误尝试；达到阈值后锁定一段时间。"""

        now = datetime.now(timezone.utc)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT failures FROM entry_attempts WHERE code_hash = ?",
                (code_hash,),
            ).fetchone()
            failures = int(row["failures"]) + 1 if row else 1
            locked_until = (
                (now + timedelta(seconds=lock_seconds)).isoformat(timespec="seconds")
                if failures >= max_failures
                else None
            )
            conn.execute(
                "INSERT INTO entry_attempts (code_hash, failures, locked_until, "
                "updated_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(code_hash) DO UPDATE SET failures = excluded.failures, "
                "locked_until = excluded.locked_until, updated_at = excluded.updated_at",
                (code_hash, failures, locked_until, now.isoformat(timespec="seconds")),
            )
        return failures, locked_until

    def clear_entry_failures(self, code_hash: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM entry_attempts WHERE code_hash = ?", (code_hash,))

    # ------------------------------------------------------------------ #
    # 交卷快照与上传记录
    # ------------------------------------------------------------------ #
    def save_submission(
        self,
        *,
        submission_id: str,
        study_id: str,
        participant_id: int,
        batch_id: str | None,
        group_name: str,
        mode: str,
        schema_version: str,
        app_version: str,
        completed_at: str,
        status: str,
        payload_sha256: str,
        payload_json: str,
    ) -> Submission:
        now = _utc_now()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM submissions WHERE participant_id = ?",
                (participant_id,),
            ).fetchone()
            if existing is not None:
                if existing["payload_sha256"] == payload_sha256:
                    return _row_to_submission(existing)
                raise SubmissionConflictError(
                    "该参与者已有交卷快照，且内容不同；不会覆盖原始记录。"
                )
            conn.execute(
                "INSERT INTO submissions (id, study_id, participant_id, batch_id, "
                "group_name, mode, schema_version, app_version, created_at, "
                "completed_at, status, payload_sha256, payload_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    submission_id,
                    study_id,
                    participant_id,
                    batch_id,
                    group_name,
                    mode,
                    schema_version,
                    app_version,
                    now,
                    completed_at,
                    status,
                    payload_sha256,
                    payload_json,
                ),
            )
            row = conn.execute(
                "SELECT * FROM submissions WHERE id = ?", (submission_id,)
            ).fetchone()
        return _row_to_submission(row)

    def get_submission(self, submission_id: str) -> Submission | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM submissions WHERE id = ?", (submission_id,)
            ).fetchone()
        return _row_to_submission(row) if row else None

    def submission_for_participant(self, participant_id: int) -> Submission | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM submissions WHERE participant_id = ?",
                (participant_id,),
            ).fetchone()
        return _row_to_submission(row) if row else None

    def record_download(self, submission_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE submissions SET download_count = download_count + 1, "
                "last_downloaded_at = ? WHERE id = ?",
                (_utc_now(), submission_id),
            )

    def record_upload_attempt(
        self,
        submission_id: str,
        *,
        ok: bool,
        http_status: int | None = None,
        receipt: Mapping[str, Any] | None = None,
        error: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO submission_uploads (submission_id, attempted_at, ok, "
                "http_status, receipt_json, error) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    submission_id,
                    _utc_now(),
                    1 if ok else 0,
                    http_status,
                    _json(dict(receipt or {})),
                    (error or "")[:500],
                ),
            )

    def upload_attempts(self, submission_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM submission_uploads WHERE submission_id = ? ORDER BY id",
                (submission_id,),
            ).fetchall()
        return [
            {
                "attempted_at": row["attempted_at"],
                "ok": bool(row["ok"]),
                "http_status": row["http_status"],
                "receipt": _loads(row["receipt_json"], {}),
                "error": row["error"],
            }
            for row in rows
        ]

    # ------------------------------------------------------------------ #
    # 导出（研究者/离线分析）
    # ------------------------------------------------------------------ #
    def export_rows(self, study_id: str) -> list[dict[str, Any]]:
        """导出为扁平行；每行一个运行，文本回答与评分以 JSON 聚合。"""

        summaries = self.list_runs(study_id, limit=None)
        rows: list[dict[str, Any]] = []
        for summary in summaries:
            run = summary.run
            responses = self.responses_for(run.id)
            hints = self.hints_for(run.id)
            scores = self.scores_for_run(run.id)
            arbitrations = self.arbitrations_for(run.id)
            finals: dict[tuple[str, str], dict[str, Any]] = {}
            for score in scores:
                key = (score.rubric_id, score.dimension)
                entry = finals.setdefault(
                    key,
                    {"human": [], "ai": []},
                )
                entry["human" if score.rater_type == "human" else "ai"].append(score.score)
            final_rows: list[dict[str, Any]] = []
            arbitrated = {(a.dimension): a for a in arbitrations}
            for (rubric_id, dimension), entry in finals.items():
                if dimension in arbitrated:
                    value = arbitrated[dimension].final_score
                    source = "arbitration"
                elif entry["human"]:
                    value = sum(entry["human"]) / len(entry["human"])
                    source = "human_mean"
                elif entry["ai"]:
                    value = sum(entry["ai"]) / len(entry["ai"])
                    source = "ai_only"
                else:
                    continue
                final_rows.append(
                    {
                        "rubric": rubric_id,
                        "dimension": dimension,
                        "score": round(float(value), 4),
                        "source": source,
                    }
                )
            rows.append(
                {
                    "study_id": study_id,
                    "participant_code": summary.participant_code,
                    "group": run.group_name,
                    "phase": run.phase,
                    "task_id": run.task_id,
                    "status": run.status,
                    "started_at": run.started_at,
                    "completed_at": run.completed_at or "",
                    "batch": summary.batch_label,
                    "response_count": len(responses),
                    "hint_count": len(hints),
                    "highest_hint_level": max((h.level for h in hints), default=0),
                    "responses_json": _json(
                        [
                            {
                                "step": r.step_key,
                                "attempt": r.attempt_number,
                                "text": r.answer_text,
                                "created_at": r.created_at,
                            }
                            for r in responses
                        ]
                    ),
                    "hints_json": _json(
                        [
                            {
                                "step": h.step_key,
                                "code": h.difficulty_code,
                                "level": h.level,
                                "source": h.source,
                                "message": h.message,
                                "created_at": h.created_at,
                            }
                            for h in hints
                        ]
                    ),
                    "human_scores_json": _json(
                        [
                            {
                                "rubric": s.rubric_id,
                                "dimension": s.dimension,
                                "score": s.score,
                                "rater": s.rater_id,
                            }
                            for s in scores
                            if s.rater_type == "human"
                        ]
                    ),
                    "ai_scores_json": _json(
                        [
                            {
                                "rubric": s.rubric_id,
                                "dimension": s.dimension,
                                "score": s.score,
                                "rater": s.rater_id,
                            }
                            for s in scores
                            if s.rater_type == "ai"
                        ]
                    ),
                    "final_scores_json": _json(final_rows),
                    "arbitrations_json": _json(
                        [
                            {
                                "dimension": a.dimension,
                                "rater_a": a.rater_a,
                                "score_a": a.score_a,
                                "rater_b": a.rater_b,
                                "score_b": a.score_b,
                                "final": a.final_score,
                            }
                            for a in arbitrations
                        ]
                    ),
                }
            )
        return rows

    @staticmethod
    def rows_to_csv(rows: Sequence[Mapping[str, Any]]) -> str:
        output = io.StringIO()
        fieldnames = [
            "study_id",
            "participant_code",
            "group",
            "phase",
            "task_id",
            "status",
            "started_at",
            "completed_at",
            "batch",
            "response_count",
            "hint_count",
            "highest_hint_level",
            "responses_json",
            "hints_json",
            "human_scores_json",
            "ai_scores_json",
            "final_scores_json",
            "arbitrations_json",
        ]
        writer = csv.DictWriter(output, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in fieldnames})
        return output.getvalue()


def _clean_detail(detail: Mapping[str, Any]) -> dict[str, Any]:
    """审计/事件明细只保留可序列化的一层值，避免把大对象写进数据库。"""

    cleaned: dict[str, Any] = {}
    for key, value in detail.items():
        if isinstance(value, (str, int, float, bool)) or value is None:
            cleaned[str(key)] = value
        elif isinstance(value, (list, tuple)):
            cleaned[str(key)] = [str(item)[:200] for item in value[:20]]
        elif isinstance(value, Mapping):
            cleaned[str(key)] = {
                str(k): str(v)[:200] for k, v in list(value.items())[:20]
            }
        else:
            cleaned[str(key)] = str(value)[:200]
    return cleaned


__all__ = [
    "ResearchError",
    "StudyNotFoundError",
    "ParticipantNotFoundError",
    "RunNotFoundError",
    "DuplicateParticipantError",
    "ResearchValidationError",
    "ScoreValidationError",
    "SubmissionConflictError",
    "EntryCodeLockedError",
    "ResearchStore",
    "validate_participant_code",
    "PHASE_LABELS",
]