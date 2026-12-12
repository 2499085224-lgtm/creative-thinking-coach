"""研究数据层的数据模型（不含任何真实身份信息）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

PHASES = ("pretest", "training", "posttest")

PHASE_LABELS = {
    "pretest": "前测",
    "training": "训练",
    "posttest": "迁移后测",
    "demo": "演示",
}

GROUPS = ("experiment", "control", "unassigned")

GROUP_LABELS = {
    "experiment": "实验组",
    "control": "对照组",
    "unassigned": "未分组",
}

RUN_STATUSES = ("in_progress", "completed", "abandoned")
RATER_TYPES = ("human", "ai")


@dataclass(frozen=True)
class Study:
    id: str
    title: str
    description: str
    status: str
    config: Mapping[str, Any]
    created_at: str
    updated_at: str
    external_id: str = ""


@dataclass(frozen=True)
class ParticipantSession:
    id: int
    participant_id: int
    created_at: str
    last_seen_at: str
    revoked_at: str | None = None


@dataclass(frozen=True)
class Batch:
    id: str
    study_id: str
    label: str
    note: str
    created_at: str


@dataclass(frozen=True)
class Participant:
    id: int
    study_id: str
    participant_code: str
    batch_id: str | None
    group_name: str
    student_id: int | None
    note: str
    created_at: str
    mode: str = "demo"
    task_version: str = ""
    has_entry_code: bool = False


@dataclass(frozen=True)
class Submission:
    id: str
    study_id: str
    participant_id: int
    batch_id: str | None
    group_name: str
    mode: str
    schema_version: str
    app_version: str
    created_at: str
    completed_at: str
    status: str
    payload_sha256: str
    payload_json: str
    download_count: int = 0
    last_downloaded_at: str | None = None


@dataclass(frozen=True)
class ResearchRun:
    id: str
    study_id: str
    participant_id: int
    phase: str
    task_id: str
    group_name: str
    status: str
    scenario_title: str
    started_at: str
    completed_at: str | None
    config: Mapping[str, Any]


@dataclass(frozen=True)
class ResponseRecord:
    id: int
    run_id: str
    step_key: str
    attempt_number: int
    answer_text: str
    duration_seconds: float | None
    created_at: str


@dataclass(frozen=True)
class HintRecord:
    id: int
    run_id: str
    step_key: str
    difficulty_code: str
    level: int
    message: str
    focus: str
    answer_fingerprint: str
    evidence: tuple[str, ...]
    source: str
    reason: str
    fallback_reason: str
    model_name: str
    prompt_version: str
    policy_version: str
    latency_ms: float | None
    detector: Mapping[str, Any]
    requested_more: bool
    created_at: str


@dataclass(frozen=True)
class ScoreItem:
    id: int
    run_id: str
    participant_id: int
    rubric_id: str
    phase: str
    dimension: str
    score: float
    rater_type: str
    rater_id: str
    blind_group: str
    notes: str
    detail: Mapping[str, Any]
    created_at: str


@dataclass(frozen=True)
class Arbitration:
    id: int
    run_id: str
    dimension: str
    rater_a: str
    score_a: float | None
    rater_b: str
    score_b: float | None
    final_score: float
    reason: str
    arbiter: str
    created_at: str


@dataclass(frozen=True)
class AuditEntry:
    id: int
    actor: str
    action: str
    target_type: str
    target_id: str
    detail: Mapping[str, Any]
    created_at: str


@dataclass(frozen=True)
class RunSummary:
    """研究者列表用的一行：学生匿名编号 + 运行信息 + 完成度。"""

    run: ResearchRun
    participant_code: str
    batch_label: str = ""
    response_count: int = 0
    hint_count: int = 0
    highest_hint_level: int = 0


@dataclass(frozen=True)
class StudyStats:
    participants: int
    experiment: int
    control: int
    unassigned: int
    runs_by_phase: Mapping[str, Mapping[str, int]] = field(default_factory=dict)
    hint_levels: Mapping[int, int] = field(default_factory=dict)
    completed_runs: int = 0
    total_runs: int = 0


__all__ = [
    "PHASES",
    "PHASE_LABELS",
    "GROUPS",
    "GROUP_LABELS",
    "RUN_STATUSES",
    "RATER_TYPES",
    "Study",
    "Batch",
    "Participant",
    "ResearchRun",
    "ResponseRecord",
    "HintRecord",
    "ScoreItem",
    "Arbitration",
    "AuditEntry",
    "RunSummary",
    "StudyStats",
]