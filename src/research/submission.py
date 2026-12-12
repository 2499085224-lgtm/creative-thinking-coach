"""学生实验数据契约：九项快照、校验、哈希与文件命名。

学生端完成实验后，把研究库中的数据整理成一份可独立分析的 JSON。这个模块只
负责"契约"本身，不依赖 Streamlit，便于研究者脚本、测试和未来导出复用。
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping

from src.research.models import Participant, ResearchRun, Study
from src.research.store import ResearchStore

SCHEMA_VERSION = "1.0"
APP_VERSION = "student-1.0"
SNAPSHOT_KEYS = (
    "meta",
    "pretest",
    "training",
    "posttest",
    "ai_interactions",
    "difficulty_history",
    "revision_history",
    "timing",
    "transfer",
)

STAGE_STEP_KEYS = {
    "pretest": {
        "concept": "pretest_concept_final",
        "chain": "pretest_chain_final",
        "question": "pretest_question_final",
    },
    "training": {
        "concept": "concept_final",
        "chain": "logic_final",
        "question": "question_final",
    },
    "posttest": {
        "concept": "posttest_concept_final",
        "chain": "posttest_chain_final",
        "question": "posttest_question_final",
    },
}

#: 契约说明（文档、研究者脚本和学生端帮助共用一份）。
SNAPSHOT_CONTRACT: dict[str, dict[str, str]] = {
    "meta": {"source": "页面/会话", "rows": "1 行", "note": "编号、组别、模式、开始与完成时间、提交序号"},
    "pretest": {"source": "前测页三个独立输入项", "rows": "3 项", "note": "概念解释、因果链、提问；题目顺序记录"},
    "training": {"source": "训练三阶段输入与提交", "rows": "3 模块", "note": "每阶段最终答案、逻辑链节点、提示后修改"},
    "posttest": {"source": "迁移后测三个独立输入项", "rows": "3 项", "note": "新情境、无提示；独立完成标记"},
    "ai_interactions": {"source": "提示记录/点击请求", "rows": "每次提示一行", "note": "困难类型、层级、提示文本、耗时、模型与理由"},
    "difficulty_history": {"source": "每次提示检测", "rows": "每次检测一行", "note": "九类困难、层级、证据、触发时间"},
    "revision_history": {"source": "每次保存的作答版本", "rows": "每次修改一行", "note": "学生每次修改的原文、时间与顺序"},
    "timing": {"source": "页面进入/提交事件", "rows": "前测/训练/后测/总时长", "note": "阶段开始、结束、用时（秒）"},
    "transfer": {"source": "后测页", "rows": "1 份", "note": "独立迁移标记、新情境答案、出现过的知识锚点"},
}


def canonical_json(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def payload_sha256(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _split_chain(text: str) -> list[str]:
    return [line.strip() for line in str(text or "").splitlines() if line.strip()]


def package_filename(
    study: Study | None,
    participant: Participant,
    completed_at: str,
    submission_id: str = "",
) -> str:
    study_part = (study.external_id if study and study.external_id else participant.study_id)[:40]
    stamp = re.sub(r"[^0-9T]", "", str(completed_at or ""))[:15]  # 20261212T153000
    batch = re.sub(r"[^A-Za-z0-9_-]", "", str(participant.batch_id or ""))[:24]
    short = re.sub(r"[^A-Za-z0-9]", "", str(submission_id or ""))[:8]
    parts = [study_part, batch, participant.participant_code, stamp or "unknown"]
    if short:
        parts.append(short)
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", "_".join(part for part in parts if part))
    return f"{safe or 'experiment'}.json"


def _run_for(runs: Iterable[ResearchRun], phase: str) -> ResearchRun | None:
    for run in runs:
        if run.phase == phase:
            return run
    return None


def _answer(store: ResearchStore, run: ResearchRun | None, key: str) -> str:
    if run is None:
        return ""
    record = store.latest_response(run.id, key)
    return record.answer_text if record is not None else ""


def _duration(store: ResearchStore, run: ResearchRun | None, key: str) -> float | None:
    if run is None:
        return None
    record = store.latest_response(run.id, key)
    if record is None or record.duration_seconds is None:
        return None
    return round(float(record.duration_seconds), 2)


def _timeline(store: ResearchStore, runs: Iterable[ResearchRun]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for run in runs:
        for event in store.events_for(run.id):
            try:
                metadata = json.loads(event["metadata_json"] or "{}")
            except (TypeError, ValueError):
                metadata = {}
            rows.append(
                {
                    "at": event["created_at"],
                    "phase": run.phase,
                    "type": event["event_type"],
                    "step": event["step_key"],
                    "metadata": metadata,
                }
            )
    rows.sort(key=lambda item: item["at"])
    return rows


def _revisions(store: ResearchStore, runs: Iterable[ResearchRun]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    previous: dict[tuple[str, str], int] = {}
    for run in runs:
        for record in store.responses_for(run.id):
            if not record.answer_text.strip():
                continue
            key = (run.phase, record.step_key)
            rows.append(
                {
                    "answer_id": record.id,
                    "previous_answer_id": previous.get(key),
                    "phase": run.phase,
                    "step_key": record.step_key,
                    "attempt": record.attempt_number,
                    "text": record.answer_text,
                    "chars": len(record.answer_text),
                    "saved_at": record.created_at,
                    "duration_seconds": record.duration_seconds,
                }
            )
            previous[key] = record.id
    rows.sort(key=lambda item: (item["saved_at"], item["phase"], item["step_key"]))
    return rows


def _answer_id(store: ResearchStore, run: ResearchRun | None, key: str) -> int | None:
    if run is None:
        return None
    record = store.latest_response(run.id, key)
    return record.id if record is not None else None


def _timing(store: ResearchStore, runs: Iterable[ResearchRun]) -> dict[str, Any]:
    by_phase: dict[str, Any] = {}
    for run in runs:
        seconds = None
        if run.started_at and run.completed_at:
            try:
                start = datetime.fromisoformat(run.started_at)
                end = datetime.fromisoformat(run.completed_at)
                seconds = max(0, int((end - start).total_seconds()))
            except ValueError:
                seconds = None
        stage_events = []
        for row in store.events_for(run.id):
            if row["event_type"] not in {"stage_enter", "stage_submit"}:
                continue
            detail = json.loads(row["metadata_json"] or "{}")
            entry = {"event": row["event_type"], "at": row["created_at"]}
            if row["step_key"]:
                entry["step_key"] = row["step_key"]
            for key in ("index", "module", "phase", "stages"):
                if key in detail:
                    entry[key] = detail[key]
            stage_events.append(entry)
        by_phase[run.phase] = {
            "started_at": run.started_at,
            "completed_at": run.completed_at,
            "duration_seconds": seconds,
            "stages": stage_events,
        }
    total = sum(
        int(item["duration_seconds"] or 0) for item in by_phase.values()
    )
    return {"by_phase": by_phase, "total_seconds": total}


def _stage_meta(
    run: ResearchRun | None, scenario_id: str, scenario_version: str = "1.0"
) -> dict[str, Any]:
    complete = bool(run is not None and run.completed_at)
    return {
        "run_id": run.id if run else "",
        "scenario_id": scenario_id,
        "scenario_version": scenario_version,
        "status": "complete" if complete else "incomplete",
        "missing_reason": "" if complete else ("stage_missing" if run is None else "stage_not_submitted"),
        "started_at": run.started_at if run else "",
    }


def collect(
    store: ResearchStore,
    study: Study,
    participant: Participant,
    *,
    session_id: str = "",
    pretest_order: list[str] | None = None,
    started_at: str = "",
    completed_at: str = "",
) -> dict[str, Any]:
    """从研究库整理出学生完成实验时的完整快照（不写库）。"""

    runs = [
        summary.run
        for summary in store.list_runs(
            study.id, participant_code=participant.participant_code, limit=2000
        )
    ]
    runs.sort(key=lambda run: run.started_at)
    pretest = _run_for(runs, "pretest")
    training = _run_for(runs, "training")
    posttest = _run_for(runs, "posttest")

    pretest_answers = {
        module: _answer(store, pretest, key)
        for module, key in STAGE_STEP_KEYS["pretest"].items()
    }
    training_answers = {
        module: _answer(store, training, key)
        for module, key in STAGE_STEP_KEYS["training"].items()
    }
    posttest_answers = {
        module: _answer(store, posttest, key)
        for module, key in STAGE_STEP_KEYS["posttest"].items()
    }
    pretest_durations = {
        module: _duration(store, pretest, key)
        for module, key in STAGE_STEP_KEYS["pretest"].items()
    }
    training_durations = {
        module: _duration(store, training, key)
        for module, key in STAGE_STEP_KEYS["training"].items()
    }
    posttest_durations = {
        module: _duration(store, posttest, key)
        for module, key in STAGE_STEP_KEYS["posttest"].items()
    }

    hints: list[dict[str, Any]] = []
    for run in runs:
        for hint in store.hints_for(run.id):
            hints.append(
                {
                    "at": hint.created_at,
                    "phase": run.phase,
                    "step_key": hint.step_key,
                    "code": hint.difficulty_code,
                    "level": int(hint.level),
                    "message": hint.message,
                    "focus": hint.focus,
                    "evidence": hint.evidence,
                    "source": hint.source,
                    "reason": hint.reason,
                    "fallback_reason": hint.fallback_reason,
                    "model": hint.model_name,
                    "latency_ms": hint.latency_ms,
                    "detector": hint.detector,
                    "requested_more": bool(hint.requested_more),
                }
            )
    hints.sort(key=lambda item: item["at"])

    completed = completed_at or (posttest.completed_at if posttest else "") or _now()
    timeline = _timeline(store, runs)
    return {
        "meta": {
            "schema_version": SCHEMA_VERSION,
            "app_version": APP_VERSION,
            "run_id": (posttest or training or pretest).id if runs else "",
            "study_id": study.external_id or study.id,
            "study_internal_id": study.id,
            "participant_id": participant.participant_code,
            "participant_internal_id": participant.id,
            "batch_id": participant.batch_id or "",
            "group": participant.group_name,
            "mode": participant.mode,
            "session_id": session_id,
            "task_version": participant.task_version or "v1",
            "started_at": started_at or (pretest.started_at if pretest else ""),
            "completed_at": completed,
            "timezone": "Asia/Shanghai",
            "submission_id": "",
        },
        "pretest": {
            **_stage_meta(pretest, "apple_browning"),
            "scenario": "苹果切开后为什么会变色？",
            "items": [
                {"id": "concept", "prompt": "苹果切开后为什么会变色？先写下你能想到的概念。"},
                {"id": "chain", "prompt": "用因果链把“苹果变色”解释清楚，一步一行。"},
                {"id": "question", "prompt": "围绕这个现象，提出一个可以探究的问题。"},
            ],
            "order": pretest_order or ["concept", "chain", "question"],
            "answers": pretest_answers,
            "final_answer_ids": {
                module: _answer_id(store, pretest, key)
                for module, key in STAGE_STEP_KEYS["pretest"].items()
            },
            "chain_nodes": _split_chain(pretest_answers.get("chain", "")),
            "durations_seconds": pretest_durations,
            "completed_at": pretest.completed_at if pretest else "",
        },
        "training": {
            **_stage_meta(training, "apple_browning"),
            "scenario": "苹果切开后为什么会变色？",
            "tasks": [
                {"id": "concept", "label": "概念发散"},
                {"id": "chain", "label": "逻辑链建构"},
                {"id": "question", "label": "科学提问"},
            ],
            "answers": training_answers,
            "final_answer_ids": {
                module: _answer_id(store, training, key)
                for module, key in STAGE_STEP_KEYS["training"].items()
            },
            "chain_nodes": _split_chain(training_answers.get("chain", "")),
            "durations_seconds": training_durations,
            "completed_at": training.completed_at if training else "",
            "hint_count": len([hint for hint in hints if hint["phase"] == "training"]),
        },
        "posttest": {
            **_stage_meta(posttest, "iron_rust"),
            "scenario": "铁钉为什么会生锈？",
            "items": [
                {"id": "concept", "prompt": "先写下与铁钉生锈有关的概念。"},
                {"id": "chain", "prompt": "用因果链解释铁钉生锈，一步一行。"},
                {"id": "question", "prompt": "提出一个可以继续探究的问题。"},
            ],
            "answers": posttest_answers,
            "final_answer_ids": {
                module: _answer_id(store, posttest, key)
                for module, key in STAGE_STEP_KEYS["posttest"].items()
            },
            "chain_nodes": _split_chain(posttest_answers.get("chain", "")),
            "durations_seconds": posttest_durations,
            "completed_at": posttest.completed_at if posttest else "",
        },
        "ai_interactions": hints,
        "difficulty_history": [
            {
                "at": hint["at"],
                "phase": hint["phase"],
                "step_key": hint["step_key"],
                "code": hint["code"],
                "level": hint["level"],
                "source": hint["source"],
                "evidence": hint["evidence"],
            }
            for hint in hints
        ],
        "revision_history": _revisions(store, runs),
        "timing": _timing(store, runs),
        "transfer": {
            "independent": True,
            "scenario": "铁钉为什么会生锈？",
            "answers": posttest_answers,
            "knowledge_anchors": [
                {"id": "oxidation", "label": "氧化", "present": "氧化" in posttest_answers.get("concept", "")},
                {"id": "water", "label": "水", "present": "水" in posttest_answers.get("concept", "")},
                {"id": "oxygen", "label": "氧气", "present": "氧" in posttest_answers.get("concept", "")},
            ],
            "timeline": [
                item for item in timeline if item["phase"] == "posttest"
            ],
        },
    }


def finalize(
    payload: Mapping[str, Any], *, submission_id: str | None = None
) -> dict[str, Any]:
    """补齐哈希、提交序号与自检结果，返回可直接写入下载文件的字典。

    submission_id 由调用方生成（一次交卷固定一个）；不传时退回内容摘要前 16 位，
    便于脚本和测试复现。内容摘要覆盖除 integrity / validation 之外的完整快照
    （包括 meta.submission_id，便于研究者直接复算校验），重复下载不会改变它。
    """

    data = json.loads(canonical_json(payload))
    meta = data.setdefault("meta", {})
    if submission_id is None:
        submission_id = payload_sha256(data)[:16]
    meta["submission_id"] = submission_id
    if not str(meta.get("submitted_at") or "").strip():
        meta["submitted_at"] = _now()
    digest = content_hash(data)
    data["integrity"] = {"sha256": digest, "canonical": "json-sort-keys-utf8"}
    errors = validate(data)
    data["validation"] = {"ok": not errors, "errors": errors}
    return data


def content_hash(payload: Mapping[str, Any]) -> str:
    """下载文件的正文摘要：覆盖除 integrity / validation 之外的全部字段。"""

    body = {
        key: value
        for key, value in payload.items()
        if key not in {"integrity", "validation"}
    }
    return payload_sha256(body)


def integrity_ok(payload: Mapping[str, Any]) -> bool:
    """研究者侧复核：文件声明的 sha256 是否与正文一致。"""

    integrity = payload.get("integrity")
    if not isinstance(integrity, Mapping):
        return False
    declared = str(integrity.get("sha256") or "")
    return bool(declared) and declared == content_hash(payload)


def package_text(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _answer_text(value: Any) -> str:
    if isinstance(value, Mapping):
        return str(value.get("answer_text") or "")
    return str(value or "")


def validate(payload: Mapping[str, Any]) -> list[str]:
    errors: list[str] = []
    if not isinstance(payload, Mapping):
        return ["顶层不是对象。"]
    for key in SNAPSHOT_KEYS:
        if key not in payload:
            errors.append(f"缺少快照：{key}")
    meta = payload.get("meta")
    if not isinstance(meta, Mapping):
        errors.append("meta 不是对象。")
    else:
        for field in ("schema_version", "study_id", "participant_id", "group", "mode", "completed_at"):
            if not str(meta.get(field) or "").strip():
                errors.append(f"meta 缺少 {field}。")
        if str(meta.get("group")) not in {"experiment", "control"}:
            errors.append("meta.group 必须是 experiment/control。")
        if str(meta.get("mode")) not in {"formal", "rehearsal", "demo"}:
            errors.append("meta.mode 必须是 formal/rehearsal/demo。")
    pretest = payload.get("pretest")
    if isinstance(pretest, Mapping):
        order = pretest.get("order")
        if not isinstance(order, list) or sorted(order) != ["chain", "concept", "question"]:
            errors.append("前测顺序必须包含三个项目且不重复。")
        for module in ("concept", "chain", "question"):
            if not _answer_text((pretest.get("answers") or {}).get(module)).strip():
                errors.append(f"前测缺少 {module} 作答。")
    else:
        errors.append("pretest 不是对象。")
    training = payload.get("training")
    if isinstance(training, Mapping):
        for module in ("concept", "chain", "question"):
            if not _answer_text((training.get("answers") or {}).get(module)).strip():
                errors.append(f"训练缺少 {module} 作答。")
    else:
        errors.append("training 不是对象。")
    posttest = payload.get("posttest")
    if isinstance(posttest, Mapping):
        for module in ("concept", "chain", "question"):
            if not _answer_text((posttest.get("answers") or {}).get(module)).strip():
                errors.append(f"后测缺少 {module} 作答。")
    else:
        errors.append("posttest 不是对象。")
    for key in ("ai_interactions", "difficulty_history", "revision_history"):
        if not isinstance(payload.get(key), list):
            errors.append(f"{key} 不是数组。")
    for hint in payload.get("ai_interactions") or []:
        level = hint.get("level") if isinstance(hint, Mapping) else None
        if not isinstance(level, int) or not 0 <= level <= 3:
            errors.append(f"提示层级越界：{level!r}")
    timing = payload.get("timing")
    if isinstance(timing, Mapping):
        if not isinstance(timing.get("by_phase"), Mapping):
            errors.append("timing.by_phase 不是对象。")
        if not isinstance(timing.get("total_seconds"), int):
            errors.append("timing.total_seconds 不是整数。")
    else:
        errors.append("timing 不是对象。")
    transfer = payload.get("transfer")
    if isinstance(transfer, Mapping):
        if transfer.get("independent") is not True:
            errors.append("transfer.independent 必须为 true。")
        if not isinstance(transfer.get("answers"), Mapping):
            errors.append("transfer.answers 不是对象。")
    else:
        errors.append("transfer 不是对象。")
    return errors
