"""研究日志使用的固定分类，避免让模型自由生成过程标签。"""

from typing import Any


HINT_TYPE_UNKNOWN = "unknown"
_HINT_TYPE_BY_MODULE = {
    "divergent": "concept_expansion",
    "logic": "link_check",
    "question": "question_refinement",
}
HINT_TYPES = frozenset(
    {HINT_TYPE_UNKNOWN, *_HINT_TYPE_BY_MODULE.values()}
)

DIFFICULTY_TYPE_UNKNOWN = "unknown"
_QUESTION_DIFFICULTY_TYPES = frozenset(
    {
        "relevance",
        "specificity",
        "testability",
        "variable_clarity",
        "exploration",
        "expression",
    }
)
_LOGIC_DIFFICULTY_TYPES = frozenset(
    {
        "link_reasonable",
        "link_unclear",
        "link_unsupported",
        "link_reversed",
        "link_duplicate",
    }
)
DIFFICULTY_TYPES = frozenset(
    {
        DIFFICULTY_TYPE_UNKNOWN,
        "concept_extension",
        *_QUESTION_DIFFICULTY_TYPES,
        *_LOGIC_DIFFICULTY_TYPES,
    }
)


def hint_type_for_module(module: str) -> str:
    """返回模块固定的提示类型。"""

    return _HINT_TYPE_BY_MODULE.get(module, HINT_TYPE_UNKNOWN)


def difficulty_type_for_analysis(
    module: str,
    analysis: Any,
) -> str:
    """根据结构化分析生成有限困难类型；无法判断时返回 unknown。"""

    if module == "divergent":
        if getattr(analysis, "used_fallback", False):
            return DIFFICULTY_TYPE_UNKNOWN
        return "concept_extension"

    if module == "logic":
        focus = getattr(analysis, "focus_link", None)
        reviews = getattr(analysis, "link_reviews", ()) or ()
        if focus is None:
            return DIFFICULTY_TYPE_UNKNOWN
        for review in reviews:
            if (
                getattr(review, "from_index", None) == focus.from_index
                and getattr(review, "to_index", None) == focus.to_index
            ):
                value = f"link_{getattr(review, 'status', '')}"
                if value in _LOGIC_DIFFICULTY_TYPES:
                    return value
        return DIFFICULTY_TYPE_UNKNOWN

    if module == "question":
        focus = getattr(analysis, "focus_dimension", "")
        if focus in _QUESTION_DIFFICULTY_TYPES:
            return focus
        return DIFFICULTY_TYPE_UNKNOWN

    return DIFFICULTY_TYPE_UNKNOWN
