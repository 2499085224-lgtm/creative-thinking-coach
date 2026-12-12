"""模型诊断结果的解析与校验。

模型只被允许输出“困难编码 + 原文证据 + 一句聚焦说明 + 可选追问”，
不允许输出提示等级、完整答案或结构模板；等级与最终文案由服务端决定。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from src.scaffold.difficulties import difficulties_for, is_valid_code
from src.scaffold.guards import quote_in_text, squash, truncate

MAX_EVIDENCE_ITEMS = 3
MIN_QUOTE_CHARS = 2


class DiagnosisParseError(Exception):
    """模型输出不符合约定；消息可安全写入日志。"""

    def __init__(self, reason: str, raw: str = "") -> None:
        super().__init__(reason)
        self.reason = reason
        self.raw = raw


@dataclass(frozen=True)
class DiagnosisEvidence:
    quote: str
    why: str = ""


@dataclass(frozen=True)
class ModelDiagnosis:
    module: str
    primary_code: str
    secondary_code: str
    evidence: tuple[DiagnosisEvidence, ...]
    focus: str = ""
    question: str = ""
    confidence: float = 0.6
    raw: str = field(default="", repr=False)

    @property
    def codes(self) -> tuple[str, ...]:
        values = [self.primary_code]
        if self.secondary_code:
            values.append(self.secondary_code)
        return tuple(values)

    def quotes(self) -> tuple[str, ...]:
        return tuple(item.quote for item in self.evidence)


def _strip_fences(raw: str) -> str:
    text = (raw or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 2:
            lines = lines[1:]
            if lines and lines[-1].strip().startswith("```"):
                lines = lines[:-1]
            text = "\n".join(lines).strip()
    return text


def _extract_json_object(raw: str) -> dict[str, object]:
    text = _strip_fences(raw)
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise DiagnosisParseError("no_json_object", truncate(raw, 160))
    candidate = text[start : end + 1]
    try:
        payload = json.loads(candidate)
    except (json.JSONDecodeError, ValueError):
        raise DiagnosisParseError("invalid_json", truncate(raw, 160)) from None
    if not isinstance(payload, dict):
        raise DiagnosisParseError("json_not_object", truncate(raw, 160))
    return payload


def _normalize_code(value: object, module: str) -> str:
    if value is None:
        return ""
    code = str(value).strip().upper().replace("－", "-").replace("—", "-")
    if not code or code == "NONE":
        return ""
    if not is_valid_code(code):
        raise DiagnosisParseError(f"invalid_code:{code}", "")
    if module and not is_valid_code(code, module):
        raise DiagnosisParseError(f"code_not_allowed_for_module:{code}", "")
    return code


def _parse_evidence(payload: object, answer_text: str, module: str) -> tuple[DiagnosisEvidence, ...]:
    if payload is None:
        return ()
    if not isinstance(payload, list):
        raise DiagnosisParseError("evidence_not_list", "")
    items: list[DiagnosisEvidence] = []
    seen: set[str] = set()
    for raw_item in payload[:MAX_EVIDENCE_ITEMS]:
        if isinstance(raw_item, str):
            quote, why = raw_item, ""
        elif isinstance(raw_item, dict):
            quote = str(raw_item.get("quote", "")).strip()
            why = str(raw_item.get("why", "")).strip()
        else:
            continue
        quote = quote.strip(" \t\n\"'“”『』")
        if len(squash(quote)) < MIN_QUOTE_CHARS:
            continue
        if len(quote) > 120:
            quote = truncate(quote, 60)
        if not quote_in_text(quote, answer_text):
            # 编造引用比漏掉证据更危险：直接丢弃该条并记录原因。
            continue
        key = squash(quote)
        if key in seen:
            continue
        seen.add(key)
        items.append(DiagnosisEvidence(quote=quote, why=truncate(why, 80)))
    return tuple(items)


def _clamp_confidence(value: object) -> float:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.6
    if number != number:  # NaN
        return 0.6
    return max(0.0, min(1.0, number))


def parse_model_diagnosis(raw: str, *, module: str, answer_text: str) -> ModelDiagnosis:
    """解析模型 JSON；任何不合约定的输出都抛出 DiagnosisParseError。"""

    payload = _extract_json_object(raw)
    primary = _normalize_code(payload.get("primary_code"), module)
    secondary = _normalize_code(payload.get("secondary_code"), module)
    if secondary == primary:
        secondary = ""
    if not primary and secondary:
        primary, secondary = secondary, ""

    allowed = {item.code for item in difficulties_for(module)}
    if primary and primary not in allowed:
        raise DiagnosisParseError(f"code_not_allowed_for_module:{primary}", "")

    evidence = _parse_evidence(payload.get("evidence"), answer_text, module)
    if primary and not evidence:
        raise DiagnosisParseError("missing_valid_evidence", truncate(raw, 160))

    focus_raw = payload.get("focus", "")
    question_raw = payload.get("question", "")
    focus = truncate(str(focus_raw).strip(), 120) if isinstance(focus_raw, (str, int, float)) else ""
    question = truncate(str(question_raw).strip(), 160) if isinstance(question_raw, (str, int, float)) else ""

    return ModelDiagnosis(
        module=module,
        primary_code=primary,
        secondary_code=secondary,
        evidence=evidence,
        focus=focus,
        question=question,
        confidence=_clamp_confidence(payload.get("confidence")),
        raw=truncate(raw, 400),
    )


__all__ = [
    "DiagnosisParseError",
    "DiagnosisEvidence",
    "ModelDiagnosis",
    "parse_model_diagnosis",
]