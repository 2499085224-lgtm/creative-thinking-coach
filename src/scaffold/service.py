"""智能支架服务：合并规则引擎与模型诊断，决定提示层级并用守卫校验文案。"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field, replace
from typing import Sequence

from src.scaffold.client import DiagnosisClient, ScaffoldClientError, build_diagnosis_client
from src.scaffold.detectors import LocalFinding, detect
from src.scaffold.difficulties import MAX_SCAFFOLD_LEVEL, difficulty, is_valid_code
from src.scaffold.guards import squash, validate_feedback_text, validate_focus, validate_question
from src.scaffold.library import (
    NOT_PERMITTED_NOTICE,
    NO_DIFFICULTY_NOTICE,
    TOO_SHORT_NOTICE,
    frame_for,
)
from src.scaffold.models import DiagnosisParseError, parse_model_diagnosis
from src.scaffold.policy import PolicyState, ScaffoldPolicy, answer_fingerprint
from src.scaffold.prompt import PROMPT_VERSION, DiagnosisContext, build_diagnosis_messages

SAFE_FALLBACK_NOTICE = (
    "你的想法已经记录下来了。可以先补充一个具体的细节，再检查一次表达是否更清楚。"
)


@dataclass(frozen=True)
class ScaffoldResult:
    code: str
    level: int
    message: str
    focus: str = ""
    evidence: tuple[str, ...] = ()
    source: str = "template"
    reason: str = ""
    fallback_reason: str = ""
    model_name: str = ""
    prompt_version: str = PROMPT_VERSION
    policy_version: str = "v1"
    latency_ms: int = 0
    detector: dict[str, object] = field(default_factory=dict)
    raw_model: str = field(default="", repr=False)
    duplicate: bool = False

    @property
    def allowed(self) -> bool:
        return self.level > 0 or self.reason not in {"not_permitted", "answer_too_short"}

    def for_log(self) -> dict[str, object]:
        return {
            "code": self.code,
            "level": self.level,
            "focus": self.focus,
            "evidence": list(self.evidence),
            "source": self.source,
            "reason": self.reason,
            "fallback_reason": self.fallback_reason,
            "model_name": self.model_name,
            "prompt_version": self.prompt_version,
            "policy_version": self.policy_version,
            "latency_ms": self.latency_ms,
            "detector": self.detector,
            "duplicate": self.duplicate,
        }


def _values(
    finding: LocalFinding | None,
    *,
    module: str,
    detector: dict[str, object],
    model_evidence: Sequence[str] = (),
) -> dict[str, str]:
    evidence = tuple(model_evidence) or (finding.evidence if finding else ())
    first = evidence[0] if evidence else "你前面写的内容"
    second = evidence[1] if len(evidence) > 1 else "后面的想法"
    count = ""
    if module == "concept":
        count = str(detector.get("concept_count", ""))
    elif module == "logic":
        count = str(detector.get("step_count", ""))
    return {
        "evidence": "」「".join(evidence[:2]) if evidence else "你前面写的内容",
        "evidence_a": first,
        "evidence_b": second,
        "count": count,
    }


def _safe_format(template: str, values: dict[str, str]) -> str:
    if not template:
        return ""
    try:
        return template.format(**values)
    except (KeyError, IndexError, ValueError):
        return template


def _build_message(
    *,
    code: str,
    level: int,
    finding: LocalFinding | None,
    module: str,
    detector: dict[str, object],
    model_evidence: Sequence[str] = (),
    model_focus: str = "",
    model_question: str = "",
) -> tuple[str, tuple[str, ...]]:
    frame = frame_for(code, level)
    evidence = tuple(model_evidence) or (finding.evidence if finding else ())
    values = _values(finding, module=module, detector=detector, model_evidence=evidence)
    # 模型诊断合格时，用模型写的“聚焦句 + 追问”替换模板的同名部件；
    # 开场白（引用学生原话）与结构化提示框架仍保留模板，确保可追溯、不泄露答案。
    lead = _safe_format(frame.lead, values)
    if model_question.strip():
        probe = model_question.strip()
    else:
        probe = _safe_format(frame.probe, values) if frame.probe else ""
    parts = [
        lead,
        model_focus.strip(),
        probe,
        _safe_format(frame.frame, values),
        _safe_format(frame.closing, values),
    ]
    message = " ".join(part.strip() for part in parts if part and part.strip())
    return message, evidence


class ScaffoldService:
    """一次 assess = 本地检测 + 可选模型诊断 + 策略判定 + 文案守卫。"""

    def __init__(
        self,
        *,
        client: DiagnosisClient | None = None,
        source: str = "template",
        policy: ScaffoldPolicy | None = None,
        build_error: str = "",
    ) -> None:
        self.client = client
        self.source = source
        self.policy = policy or ScaffoldPolicy()
        self.model_name = str(getattr(client, "model_name", "") or "")
        # 真实模型配置失败时的原因（只用于研究者界面提示，不展示给学生）。
        self.build_error = build_error

    # -- 对外入口 ---------------------------------------------------------
    def assess(
        self,
        *,
        module: str,
        answer_text: str,
        state: PolicyState,
        task_prompt: str = "",
        scenario_title: str = "",
    ) -> ScaffoldResult:
        started = time.perf_counter()
        text = (answer_text or "").strip()
        if text and not state.current_fingerprint:
            state = replace(state, current_fingerprint=answer_fingerprint(text))
        local = detect(module, text)
        detector = dict(local.extracted)
        detector["findings"] = [finding.code for finding in local.findings]
        detector["module"] = module

        if not text:
            return self._finalize(
                ScaffoldResult(
                    code="NONE",
                    level=0,
                    message=TOO_SHORT_NOTICE,
                    source=self.source,
                    reason="answer_too_short",
                    detector=detector,
                    latency_ms=_elapsed(started),
                )
            )

        if not state.allowed or self.source == "off":
            return self._finalize(
                ScaffoldResult(
                    code="NONE",
                    level=0,
                    message=NOT_PERMITTED_NOTICE,
                    source=self.source,
                    reason="not_permitted",
                    detector=detector,
                    latency_ms=_elapsed(started),
                )
            )

        preferred_code = ""
        model_evidence: tuple[str, ...] = ()
        model_focus = ""
        model_question = ""
        raw_model = ""
        fallback_reason = ""

        if self.source == "real" and self.client is not None:
            try:
                messages = build_diagnosis_messages(
                    module=module,
                    answer_text=text,
                    context=DiagnosisContext(
                        module=module,
                        module_label={"concept": "概念联想", "logic": "逻辑链", "question": "提问"}.get(
                            module, module
                        ),
                        task_prompt=task_prompt,
                        scenario_title=scenario_title,
                        prior_codes=tuple(hint.code for hint in state.prior_hints),
                    ),
                )
                raw_model = self.client.complete(messages)
                diagnosis = parse_model_diagnosis(raw_model, module=module, answer_text=text)
            except ScaffoldClientError as error:
                fallback_reason = f"model_unavailable:{error}"
            except DiagnosisParseError as error:
                fallback_reason = f"parse:{error.reason}"
            except Exception as error:  # noqa: BLE001 - 任何客户端异常都必须退化，不能中断学生作答
                fallback_reason = f"model_error:{type(error).__name__}"
            else:
                if diagnosis.primary_code:
                    preferred_code = diagnosis.primary_code
                    model_evidence = diagnosis.quotes()
                    focus_result = validate_focus(diagnosis.focus)
                    if focus_result.ok:
                        model_focus = focus_result.cleaned
                    elif diagnosis.focus:
                        fallback_reason = f"focus:{focus_result.reason}"
                    question_result = validate_question(diagnosis.question)
                    if question_result.ok:
                        model_question = question_result.cleaned
                    elif diagnosis.question:
                        fallback_reason = (
                            f"{fallback_reason}|question:{question_result.reason}"
                            if fallback_reason
                            else f"question:{question_result.reason}"
                        )
                elif local.findings:
                    fallback_reason = "model_none_local_override"

        # 模型明确判定“没有困难”时，客观规则（概念不足3个、链条不足3步）仍可兜底，
        # 避免模型漏诊；模型正常给出编码时不覆盖它的语义判断。
        if not preferred_code and fallback_reason == "model_none_local_override":
            objective = tuple(finding for finding in local.findings if finding.objective)
            if objective:
                preferred_code = objective[0].code
                fallback_reason = f"{fallback_reason}|objective_override"

        decision = self.policy.decide(local.findings, state, preferred_code=preferred_code or None)

        if decision.code == "NONE":
            return self._finalize(
                ScaffoldResult(
                    code="NONE",
                    level=0,
                    message=NO_DIFFICULTY_NOTICE,
                    source=self.source,
                    reason=decision.reason,
                    fallback_reason=fallback_reason,
                    model_name=self.model_name,
                    detector=detector,
                    raw_model=raw_model,
                    latency_ms=_elapsed(started),
                )
            )

        finding = next((item for item in local.findings if item.code == decision.code), None)
        message, evidence = _build_message(
            code=decision.code,
            level=decision.level,
            finding=finding,
            module=module,
            detector=detector,
            model_evidence=model_evidence,
            model_focus=model_focus,
            model_question=model_question,
        )

        # 只有本地同时命中该编码时，模板开场白才会引用学生原文；
        # 模型单独判定的编码没有可靠引用点，不做强制引用，避免误伤合格反馈。
        require_evidence = self.source == "real" and bool(model_evidence) and finding is not None
        guard = validate_feedback_text(
            message,
            evidence=evidence,
            require_evidence=require_evidence,
        )
        if not guard.ok:
            fallback_reason = f"{fallback_reason}|guard:{guard.reason}" if fallback_reason else f"guard:{guard.reason}"
            # 先去掉模型补充内容，只用模板重试一次。
            message, evidence = _build_message(
                code=decision.code,
                level=decision.level,
                finding=finding,
                module=module,
                detector=detector,
            )
            guard = validate_feedback_text(message)
            if not guard.ok:
                message = SAFE_FALLBACK_NOTICE
                evidence = ()
                fallback_reason = f"{fallback_reason}|guard_final"

        result = ScaffoldResult(
            code=decision.code,
            level=decision.level,
            message=message,
            focus=model_focus if model_focus and model_focus in message else "",
            evidence=tuple(evidence),
            source=self.source,
            reason=decision.reason,
            fallback_reason=fallback_reason,
            model_name=self.model_name,
            policy_version=self.policy.version,
            detector=detector,
            raw_model=raw_model,
            duplicate=decision.duplicate,
            latency_ms=_elapsed(started),
        )
        return self._finalize(result)

    # -- 内部工具 ---------------------------------------------------------
    def _finalize(self, result: ScaffoldResult) -> ScaffoldResult:
        if result.code and result.code != "NONE" and not is_valid_code(result.code):
            return replace(result, code="NONE", level=0, message=NO_DIFFICULTY_NOTICE, reason="unknown_code")
        if result.level < 0 or result.level > MAX_SCAFFOLD_LEVEL:
            return replace(result, level=0, message=NO_DIFFICULTY_NOTICE, reason="invalid_level")
        return result


def _elapsed(started: float) -> int:
    return int(round((time.perf_counter() - started) * 1000))


def build_scaffold_service(
    feedback_source: str | None = None,
    *,
    config=None,
) -> ScaffoldService:
    """feedback_source: mock（默认，模板模拟）/ real（真实模型）/ template / off。"""

    raw = (feedback_source or os.environ.get("SCAFFOLD_FEEDBACK_SOURCE") or "mock").strip().lower()
    if raw not in {"mock", "real", "template", "off"}:
        raw = "mock"
    if raw != "real":
        return ScaffoldService(client=None, source=raw)
    try:
        client = build_diagnosis_client("real", config=config)
    except Exception as error:  # noqa: BLE001 - 未配置密钥时自动退化为模拟反馈
        return ScaffoldService(
            client=None,
            source="mock",
            build_error=f"{type(error).__name__}: {error}",
        )
    if client is None:
        return ScaffoldService(client=None, source="mock", build_error="client_not_configured")
    return ScaffoldService(client=client, source="real")


__all__ = [
    "SAFE_FALLBACK_NOTICE",
    "ScaffoldResult",
    "ScaffoldService",
    "build_scaffold_service",
]