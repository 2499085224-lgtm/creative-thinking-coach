"""智能支架引擎：困难编码、规则检测、提示层级、模型诊断与安全守卫。"""

from src.scaffold.difficulties import (
    DIFFICULTIES,
    MAX_SCAFFOLD_LEVEL,
    MODULE_LABELS,
    MODULE_ORDER,
    Difficulty,
    difficulty,
    difficulties_for,
    is_valid_code,
    level_label,
)
from src.scaffold.policy import (
    POLICY_VERSION,
    Decision,
    PolicyState,
    PriorHint,
    ScaffoldPolicy,
    answer_fingerprint,
)
from src.scaffold.service import ScaffoldResult, ScaffoldService, build_scaffold_service

__all__ = [
    "DIFFICULTIES",
    "MAX_SCAFFOLD_LEVEL",
    "MODULE_LABELS",
    "MODULE_ORDER",
    "Difficulty",
    "difficulty",
    "difficulties_for",
    "is_valid_code",
    "level_label",
    "POLICY_VERSION",
    "Decision",
    "PolicyState",
    "PriorHint",
    "ScaffoldPolicy",
    "answer_fingerprint",
    "ScaffoldResult",
    "ScaffoldService",
    "build_scaffold_service",
]