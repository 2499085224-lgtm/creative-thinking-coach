"""提示层级判定策略：最低必要帮助、逐级升级、同状态不重复升级。"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Iterable, Sequence

from src.scaffold.difficulties import MAX_SCAFFOLD_LEVEL
from src.scaffold.guards import squash

POLICY_VERSION = "v1"


def answer_fingerprint(text: str) -> str:
    """回答指纹：用于判断“同一回答重复求助”，不改变原文。"""

    return hashlib.sha256(squash(text or "").encode("utf-8")).hexdigest()[:24]

REASON_LABELS = {
    "first_difficulty": "首次发现困难",
    "persisted": "修改后困难仍在",
    "requested_more": "学生主动请求更多帮助",
    "reused": "同一回答重复求助，保持原层级",
    "no_difficulty_detected": "未发现明确困难",
    "resolved": "之前记录的困难已不明显",
    "max_level": "已达最高层级",
    "not_permitted": "当前阶段不提供AI提示",
    "answer_too_short": "内容过短，无法判断",
}


@dataclass(frozen=True)
class PriorHint:
    code: str
    level: int
    answer_fingerprint: str = ""
    created_at: str = ""


@dataclass(frozen=True)
class PolicyState:
    module: str
    prior_hints: tuple[PriorHint, ...] = ()
    request_kind: str = "auto"  # auto | request_more
    current_fingerprint: str = ""
    allowed: bool = True

    def level_for(self, code: str) -> int:
        return max((hint.level for hint in self.prior_hints if hint.code == code), default=0)


@dataclass(frozen=True)
class Decision:
    allowed: bool
    code: str
    level: int
    reason: str
    prior_level: int = 0
    duplicate: bool = False
    max_level: bool = False
    is_new: bool = False

    @property
    def reason_label(self) -> str:
        return REASON_LABELS.get(self.reason, self.reason)


def _finding_code(finding: object) -> str:
    code = getattr(finding, "code", "")
    return str(code) if code else ""


def _pick_primary(findings: Sequence[object]) -> str:
    best = None
    best_priority = -1.0
    for finding in findings:
        code = _finding_code(finding)
        if not code or code == "NONE":
            continue
        priority = float(getattr(finding, "priority", 0.0) or 0.0)
        if priority > best_priority:
            best = code
            best_priority = priority
    return best or "NONE"


class ScaffoldPolicy:
    """根据困难编码与历史提示记录决定是否给提示、给第几级提示。"""

    version = POLICY_VERSION

    def decide(
        self,
        findings: Sequence[object] | Iterable[object],
        state: PolicyState,
        *,
        preferred_code: str | None = None,
    ) -> Decision:
        items = tuple(findings)
        if not state.allowed:
            return Decision(False, preferred_code or _pick_primary(items), 0, "not_permitted")

        code = preferred_code or _pick_primary(items)
        if not code or code == "NONE":
            has_history = bool(state.prior_hints)
            return Decision(
                True,
                "NONE",
                0,
                "resolved" if has_history else "no_difficulty_detected",
            )

        prior_level = state.level_for(code)
        if prior_level >= MAX_SCAFFOLD_LEVEL:
            return Decision(True, code, MAX_SCAFFOLD_LEVEL, "max_level", prior_level=prior_level, max_level=True)

        if state.request_kind != "request_more" and state.current_fingerprint:
            same = any(
                hint.code == code and hint.answer_fingerprint == state.current_fingerprint
                for hint in state.prior_hints
            )
            if same:
                level = max(1, prior_level)
                return Decision(True, code, level, "reused", prior_level=prior_level, duplicate=True)

        if prior_level <= 0:
            return Decision(True, code, 1, "first_difficulty", prior_level=0, is_new=True)

        level = min(MAX_SCAFFOLD_LEVEL, prior_level + 1)
        reason = "requested_more" if state.request_kind == "request_more" else "persisted"
        return Decision(
            True,
            code,
            level,
            reason,
            prior_level=prior_level,
            max_level=level >= MAX_SCAFFOLD_LEVEL,
        )


default_policy = ScaffoldPolicy()


__all__ = [
    "POLICY_VERSION",
    "REASON_LABELS",
    "PriorHint",
    "PolicyState",
    "Decision",
    "ScaffoldPolicy",
    "default_policy",
]