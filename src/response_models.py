"""DeepSeek 结构化训练反馈的轻量数据模型与白名单校验。"""

from dataclasses import dataclass, field
from typing import Any, Mapping


class ResponseValidationError(Exception):
    """模型响应不是本项目允许的结构。"""


MAX_LIST_ITEMS = 8
MAX_LIST_ITEM_CHARS = 50
MAX_FEEDBACK_CHARS = 200
MAX_HINT_CHARS = 120


def _required_bool(data: Mapping[str, Any], field_name: str) -> bool:
    value = data.get(field_name)
    if type(value) is not bool:
        raise ResponseValidationError(f"{field_name} 必须是布尔值。")
    return value


def _required_text(
    data: Mapping[str, Any],
    field_name: str,
    *,
    max_chars: int = MAX_FEEDBACK_CHARS,
) -> str:
    value = data.get(field_name)
    if not isinstance(value, str) or not value.strip():
        raise ResponseValidationError(f"{field_name} 必须是非空文本。")
    cleaned = value.strip()
    if len(cleaned) > max_chars:
        raise ResponseValidationError(f"{field_name} 内容过长。")
    return cleaned


def _required_text_list(
    data: Mapping[str, Any],
    field_name: str,
    *,
    max_items: int = MAX_LIST_ITEMS,
    max_item_chars: int = MAX_LIST_ITEM_CHARS,
) -> tuple[str, ...]:
    value = data.get(field_name)
    if not isinstance(value, list):
        raise ResponseValidationError(f"{field_name} 必须是文本列表。")
    if len(value) > max_items:
        raise ResponseValidationError(f"{field_name} 项目过多。")

    cleaned: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ResponseValidationError(f"{field_name} 只能包含文本。")
        text = item.strip()
        if len(text) > max_item_chars:
            raise ResponseValidationError(f"{field_name} 中的文本过长。")
        if text and text not in cleaned:
            cleaned.append(text)
    return tuple(cleaned)


def _validate_mapping(data: Any) -> Mapping[str, Any]:
    if not isinstance(data, Mapping):
        raise ResponseValidationError("模型响应必须是 JSON 对象。")
    return data


@dataclass(frozen=True)
class InitialAnalysis:
    """学生首次作答后的、可安全展示的一级反馈。"""

    analysis_type: str
    is_answer_valid: bool
    mentioned_concepts: tuple[str, ...]
    identified_perspectives: tuple[str, ...]
    strength: str
    growth_point: str
    hint_level: int
    hint: str
    encouragement: str
    needs_revision: bool
    used_fallback: bool = field(default=False, repr=False, compare=False)

    @classmethod
    def from_mapping(cls, raw_data: Any) -> "InitialAnalysis":
        """只读取允许字段；模型额外返回的字段会被忽略。"""

        data = _validate_mapping(raw_data)
        if data.get("analysis_type") != "initial":
            raise ResponseValidationError("analysis_type 必须是 initial。")
        if data.get("hint_level") != 1 or isinstance(
            data.get("hint_level"), bool
        ):
            raise ResponseValidationError("hint_level 必须是数字 1。")

        return cls(
            analysis_type="initial",
            is_answer_valid=_required_bool(data, "is_answer_valid"),
            mentioned_concepts=_required_text_list(
                data, "mentioned_concepts"
            ),
            identified_perspectives=_required_text_list(
                data, "identified_perspectives"
            ),
            strength=_required_text(data, "strength"),
            growth_point=_required_text(data, "growth_point"),
            hint_level=1,
            hint=_required_text(
                data,
                "hint",
                max_chars=MAX_HINT_CHARS,
            ),
            encouragement=_required_text(data, "encouragement"),
            needs_revision=_required_bool(data, "needs_revision"),
        )


@dataclass(frozen=True)
class RevisionAnalysis:
    """学生修改答案后的过程比较反馈。"""

    analysis_type: str
    is_answer_valid: bool
    newly_added_content: tuple[str, ...]
    newly_added_perspectives: tuple[str, ...]
    change_summary: str
    remaining_growth_point: str
    encouragement: str
    training_completed: bool
    used_fallback: bool = field(default=False, repr=False, compare=False)

    @classmethod
    def from_mapping(cls, raw_data: Any) -> "RevisionAnalysis":
        """只读取允许字段；模型额外返回的字段会被忽略。"""

        data = _validate_mapping(raw_data)
        if data.get("analysis_type") != "revision":
            raise ResponseValidationError("analysis_type 必须是 revision。")

        return cls(
            analysis_type="revision",
            is_answer_valid=_required_bool(data, "is_answer_valid"),
            newly_added_content=_required_text_list(
                data, "newly_added_content"
            ),
            newly_added_perspectives=_required_text_list(
                data, "newly_added_perspectives"
            ),
            change_summary=_required_text(data, "change_summary"),
            remaining_growth_point=_required_text(
                data, "remaining_growth_point"
            ),
            encouragement=_required_text(data, "encouragement"),
            training_completed=_required_bool(data, "training_completed"),
        )


LOGIC_CHAIN_STATUS_VALUES = frozenset(
    {"complete", "partial", "not_a_chain", "unclear"}
)
LOGIC_LINK_STATUS_VALUES = frozenset(
    {"reasonable", "unclear", "unsupported", "reversed", "duplicate"}
)
MAX_LOGIC_CHAIN_STEPS = 10
MAX_LOGIC_STEP_CHARS = 300
MAX_LOGIC_LINK_COMMENT_CHARS = 160
MAX_LOGIC_FEEDBACK_CHARS = 240
MAX_LOGIC_HINT_CHARS = 180


def _required_int(
    data: Mapping[str, Any],
    field_name: str,
    *,
    minimum: int,
    maximum: int,
) -> int:
    value = data.get(field_name)
    if type(value) is not int:
        raise ResponseValidationError(f"{field_name} 必须是整数。")
    if value < minimum or value > maximum:
        raise ResponseValidationError(
            f"{field_name} 必须在 {minimum} 到 {maximum} 之间。"
        )
    return value


def _required_enum_text(
    data: Mapping[str, Any],
    field_name: str,
    *,
    allowed_values: frozenset[str],
) -> str:
    value = _required_text(data, field_name, max_chars=40)
    if value not in allowed_values:
        allowed = "、".join(sorted(allowed_values))
        raise ResponseValidationError(
            f"{field_name} 必须是以下值之一：{allowed}。"
        )
    return value


def _required_object_list(
    data: Mapping[str, Any],
    field_name: str,
    *,
    minimum_items: int,
    maximum_items: int,
) -> tuple[Mapping[str, Any], ...]:
    value = data.get(field_name)
    if not isinstance(value, list):
        raise ResponseValidationError(f"{field_name} 必须是对象列表。")
    if len(value) < minimum_items or len(value) > maximum_items:
        raise ResponseValidationError(
            f"{field_name} 项目数量必须在 "
            f"{minimum_items} 到 {maximum_items} 之间。"
        )
    objects: list[Mapping[str, Any]] = []
    for item in value:
        objects.append(_validate_mapping(item))
    return tuple(objects)


def _validated_step_count(
    value: int,
    *,
    field_name: str,
    minimum: int,
) -> int:
    if type(value) is not int:
        raise ResponseValidationError(f"{field_name} 必须是整数。")
    if value < minimum or value > MAX_LOGIC_CHAIN_STEPS:
        raise ResponseValidationError(
            f"{field_name} 必须在 {minimum} 到 "
            f"{MAX_LOGIC_CHAIN_STEPS} 之间。"
        )
    return value


def _validated_adjacent_indices(
    data: Mapping[str, Any],
    *,
    step_count: int,
) -> tuple[int, int]:
    from_index = _required_int(
        data,
        "from_index",
        minimum=0,
        maximum=step_count - 1,
    )
    to_index = _required_int(
        data,
        "to_index",
        minimum=0,
        maximum=step_count - 1,
    )
    if to_index != from_index + 1:
        raise ResponseValidationError(
            "from_index 和 to_index 必须指向相邻且顺序正确的步骤。"
        )
    return from_index, to_index


@dataclass(frozen=True)
class LogicChainLinkReview:
    """模型对学生逻辑链中一条既有相邻连接的观察。"""

    from_index: int
    to_index: int
    status: str
    comment: str

    @classmethod
    def from_mapping(
        cls,
        raw_data: Any,
        *,
        step_count: int,
    ) -> "LogicChainLinkReview":
        data = _validate_mapping(raw_data)
        from_index, to_index = _validated_adjacent_indices(
            data,
            step_count=step_count,
        )
        return cls(
            from_index=from_index,
            to_index=to_index,
            status=_required_enum_text(
                data,
                "status",
                allowed_values=LOGIC_LINK_STATUS_VALUES,
            ),
            comment=_required_text(
                data,
                "comment",
                max_chars=MAX_LOGIC_LINK_COMMENT_CHARS,
            ),
        )


@dataclass(frozen=True)
class LogicChainFocusLink:
    """初始反馈本轮唯一重点检查的相邻连接。"""

    from_index: int
    to_index: int

    @classmethod
    def from_mapping(
        cls,
        raw_data: Any,
        *,
        step_count: int,
    ) -> "LogicChainFocusLink":
        data = _validate_mapping(raw_data)
        from_index, to_index = _validated_adjacent_indices(
            data,
            step_count=step_count,
        )
        return cls(from_index=from_index, to_index=to_index)


@dataclass(frozen=True)
class LogicChainImprovedLink:
    """修改反馈中一条经过模型比较的既有相邻连接。"""

    from_index: int
    to_index: int
    comment: str

    @classmethod
    def from_mapping(
        cls,
        raw_data: Any,
        *,
        step_count: int,
    ) -> "LogicChainImprovedLink":
        data = _validate_mapping(raw_data)
        from_index, to_index = _validated_adjacent_indices(
            data,
            step_count=step_count,
        )
        return cls(
            from_index=from_index,
            to_index=to_index,
            comment=_required_text(
                data,
                "comment",
                max_chars=MAX_LOGIC_LINK_COMMENT_CHARS,
            ),
        )


@dataclass(frozen=True)
class LogicChainInitialAnalysis:
    """经过类型、枚举和本地步骤索引校验的初始逻辑链分析。"""

    analysis_type: str
    is_answer_valid: bool
    chain_status: str
    step_count: int
    overall_observation: str
    link_reviews: tuple[LogicChainLinkReview, ...]
    strength: str
    focus_link: LogicChainFocusLink | None
    growth_point: str
    hint_level: int
    hint: str
    needs_revision: bool
    used_fallback: bool = field(default=False, repr=False, compare=False)
    fallback_reason: str = field(default="", repr=False, compare=False)

    @classmethod
    def from_mapping(
        cls,
        raw_data: Any,
        *,
        step_count: int,
    ) -> "LogicChainInitialAnalysis":
        """忽略未知字段，并核对模型步数与本地解析结果完全一致。"""

        local_step_count = _validated_step_count(
            step_count,
            field_name="本地 step_count",
            minimum=2,
        )
        data = _validate_mapping(raw_data)
        if data.get("analysis_type") != "logic_chain_initial":
            raise ResponseValidationError(
                "analysis_type 必须是 logic_chain_initial。"
            )

        reported_step_count = _required_int(
            data,
            "step_count",
            minimum=2,
            maximum=MAX_LOGIC_CHAIN_STEPS,
        )
        if reported_step_count != local_step_count:
            raise ResponseValidationError(
                "模型返回的 step_count 与本地解析结果不一致。"
            )
        if data.get("hint_level") != 1 or isinstance(
            data.get("hint_level"), bool
        ):
            raise ResponseValidationError("hint_level 必须是数字 1。")

        review_objects = _required_object_list(
            data,
            "link_reviews",
            minimum_items=1,
            maximum_items=local_step_count - 1,
        )
        link_reviews = tuple(
            LogicChainLinkReview.from_mapping(
                item,
                step_count=local_step_count,
            )
            for item in review_objects
        )
        reviewed_pairs = {
            (review.from_index, review.to_index)
            for review in link_reviews
        }
        if len(reviewed_pairs) != len(link_reviews):
            raise ResponseValidationError("link_reviews 不能重复检查同一连接。")

        focus_link = LogicChainFocusLink.from_mapping(
            data.get("focus_link"),
            step_count=local_step_count,
        )
        if (
            focus_link.from_index,
            focus_link.to_index,
        ) not in reviewed_pairs:
            raise ResponseValidationError(
                "focus_link 必须对应 link_reviews 中已经检查的连接。"
            )

        hint = _required_text(
            data,
            "hint",
            max_chars=MAX_LOGIC_HINT_CHARS,
        )
        # 局部导入避免让第一关数据模型依赖提示词模块的初始化过程。
        from src.prompts import SAFE_LOGIC_CHAIN_HINTS

        if hint not in SAFE_LOGIC_CHAIN_HINTS:
            raise ResponseValidationError(
                "hint 必须原样使用项目允许的一条一级安全提示。"
            )

        return cls(
            analysis_type="logic_chain_initial",
            is_answer_valid=_required_bool(data, "is_answer_valid"),
            chain_status=_required_enum_text(
                data,
                "chain_status",
                allowed_values=LOGIC_CHAIN_STATUS_VALUES,
            ),
            step_count=local_step_count,
            overall_observation=_required_text(
                data,
                "overall_observation",
                max_chars=MAX_LOGIC_FEEDBACK_CHARS,
            ),
            link_reviews=link_reviews,
            strength=_required_text(
                data,
                "strength",
                max_chars=MAX_LOGIC_FEEDBACK_CHARS,
            ),
            focus_link=focus_link,
            growth_point=_required_text(
                data,
                "growth_point",
                max_chars=MAX_LOGIC_FEEDBACK_CHARS,
            ),
            hint_level=1,
            hint=hint,
            needs_revision=_required_bool(data, "needs_revision"),
        )


@dataclass(frozen=True)
class LogicChainRevisionAnalysis:
    """经过类型、计数和修改后步骤索引校验的逻辑链比较结果。"""

    analysis_type: str
    is_answer_valid: bool
    initial_step_count: int
    revised_step_count: int
    added_steps: tuple[str, ...]
    removed_or_changed_steps: tuple[str, ...]
    improved_links: tuple[LogicChainImprovedLink, ...]
    change_summary: str
    remaining_growth_point: str
    encouragement: str
    training_completed: bool
    used_fallback: bool = field(default=False, repr=False, compare=False)
    fallback_reason: str = field(default="", repr=False, compare=False)

    @classmethod
    def from_mapping(
        cls,
        raw_data: Any,
        *,
        initial_step_count: int,
        revised_step_count: int,
    ) -> "LogicChainRevisionAnalysis":
        """忽略未知字段，并以两次本地解析步数约束模型结果。"""

        local_initial_count = _validated_step_count(
            initial_step_count,
            field_name="本地 initial_step_count",
            minimum=1,
        )
        local_revised_count = _validated_step_count(
            revised_step_count,
            field_name="本地 revised_step_count",
            minimum=1,
        )
        data = _validate_mapping(raw_data)
        if data.get("analysis_type") != "logic_chain_revision":
            raise ResponseValidationError(
                "analysis_type 必须是 logic_chain_revision。"
            )

        reported_initial_count = _required_int(
            data,
            "initial_step_count",
            minimum=1,
            maximum=MAX_LOGIC_CHAIN_STEPS,
        )
        reported_revised_count = _required_int(
            data,
            "revised_step_count",
            minimum=1,
            maximum=MAX_LOGIC_CHAIN_STEPS,
        )
        if reported_initial_count != local_initial_count:
            raise ResponseValidationError(
                "模型返回的 initial_step_count 与本地解析结果不一致。"
            )
        if reported_revised_count != local_revised_count:
            raise ResponseValidationError(
                "模型返回的 revised_step_count 与本地解析结果不一致。"
            )

        link_objects = _required_object_list(
            data,
            "improved_links",
            minimum_items=0,
            maximum_items=max(local_revised_count - 1, 0),
        )
        improved_links = tuple(
            LogicChainImprovedLink.from_mapping(
                item,
                step_count=local_revised_count,
            )
            for item in link_objects
        )
        improved_pairs = {
            (link.from_index, link.to_index)
            for link in improved_links
        }
        if len(improved_pairs) != len(improved_links):
            raise ResponseValidationError(
                "improved_links 不能重复说明同一连接。"
            )

        return cls(
            analysis_type="logic_chain_revision",
            is_answer_valid=_required_bool(data, "is_answer_valid"),
            initial_step_count=local_initial_count,
            revised_step_count=local_revised_count,
            added_steps=_required_text_list(
                data,
                "added_steps",
                max_items=MAX_LOGIC_CHAIN_STEPS,
                max_item_chars=MAX_LOGIC_STEP_CHARS,
            ),
            removed_or_changed_steps=_required_text_list(
                data,
                "removed_or_changed_steps",
                max_items=MAX_LOGIC_CHAIN_STEPS,
                max_item_chars=MAX_LOGIC_STEP_CHARS,
            ),
            improved_links=improved_links,
            change_summary=_required_text(
                data,
                "change_summary",
                max_chars=MAX_LOGIC_FEEDBACK_CHARS,
            ),
            remaining_growth_point=_required_text(
                data,
                "remaining_growth_point",
                max_chars=MAX_LOGIC_FEEDBACK_CHARS,
            ),
            encouragement=_required_text(
                data,
                "encouragement",
                max_chars=MAX_LOGIC_FEEDBACK_CHARS,
            ),
            training_completed=_required_bool(data, "training_completed"),
        )


def validate_logic_chain_initial_response(
    raw_data: Any,
    *,
    step_count: int,
) -> LogicChainInitialAnalysis:
    """公开的初始逻辑链响应验证接口。"""

    return LogicChainInitialAnalysis.from_mapping(
        raw_data,
        step_count=step_count,
    )


def validate_logic_chain_revision_response(
    raw_data: Any,
    *,
    initial_step_count: int,
    revised_step_count: int,
) -> LogicChainRevisionAnalysis:
    """公开的修改逻辑链响应验证接口。"""

    return LogicChainRevisionAnalysis.from_mapping(
        raw_data,
        initial_step_count=initial_step_count,
        revised_step_count=revised_step_count,
    )


# ── 第三关：科学问题提出 ────────────────────────────────────────────

QUESTION_FOCUS_DIMENSIONS = frozenset(
    {"relevance", "specificity", "testability", "variable_clarity",
     "exploration", "expression"}
)
QUESTION_RELEVANCE_VALUES = frozenset({"clear", "partial", "unclear"})
QUESTION_SPECIFICITY_VALUES = frozenset(
    {"specific", "somewhat_broad", "too_broad"}
)
QUESTION_TESTABILITY_VALUES = frozenset(
    {"testable", "partly_testable", "not_testable", "unclear"}
)
QUESTION_VARIABLE_CLARITY_VALUES = frozenset(
    {"clear", "partial", "absent", "not_applicable"}
)
QUESTION_EXPLORATION_VALUES = frozenset(
    {"exploratory", "limited", "factual_recall", "unclear"}
)
QUESTION_NOVELTY_VALUES = frozenset(
    {"potentially_distinctive", "common_but_valid", "insufficient_evidence"}
)
QUESTION_CHANGE_TYPES = frozenset(
    {"added_condition", "added_observation", "narrowed_scope",
     "clarified_object", "changed_relationship", "improved_expression",
     "removed_irrelevant_content", "no_substantive_change"}
)
MAX_QUESTION_FEEDBACK_CHARS = 200
MAX_QUESTION_HINT_CHARS = 150


@dataclass(frozen=True)
class QuestionInitialAnalysis:
    analysis_type: str
    is_answer_valid: bool
    question_summary: str
    relevance: str
    specificity: str
    testability: str
    variable_clarity: str
    exploration: str
    novelty_note: str
    strength: str
    growth_point: str
    focus_dimension: str
    hint_level: int
    hint: str
    needs_revision: bool
    used_fallback: bool = field(default=False, repr=False, compare=False)
    fallback_reason: str = field(default="", repr=False, compare=False)

    @classmethod
    def from_mapping(cls, raw_data: Any) -> "QuestionInitialAnalysis":
        data = _validate_mapping(raw_data)
        if data.get("analysis_type") != "question_initial":
            raise ResponseValidationError(
                "analysis_type 必须是 question_initial。"
            )
        if data.get("hint_level") != 1 or isinstance(
            data.get("hint_level"), bool
        ):
            raise ResponseValidationError("hint_level 必须是数字 1。")

        hint = _required_text(
            data, "hint", max_chars=MAX_QUESTION_HINT_CHARS
        )
        from src.prompts import SAFE_QUESTION_HINTS
        if hint not in SAFE_QUESTION_HINTS:
            raise ResponseValidationError(
                "hint 必须原样使用项目允许的一条一级安全提示。"
            )

        focus_dim = _required_enum_text(
            data, "focus_dimension", allowed_values=QUESTION_FOCUS_DIMENSIONS
        )

        return cls(
            analysis_type="question_initial",
            is_answer_valid=_required_bool(data, "is_answer_valid"),
            question_summary=_required_text(
                data, "question_summary",
                max_chars=MAX_QUESTION_FEEDBACK_CHARS,
            ),
            relevance=_required_enum_text(
                data, "relevance", allowed_values=QUESTION_RELEVANCE_VALUES
            ),
            specificity=_required_enum_text(
                data, "specificity", allowed_values=QUESTION_SPECIFICITY_VALUES
            ),
            testability=_required_enum_text(
                data, "testability", allowed_values=QUESTION_TESTABILITY_VALUES
            ),
            variable_clarity=_required_enum_text(
                data, "variable_clarity",
                allowed_values=QUESTION_VARIABLE_CLARITY_VALUES
            ),
            exploration=_required_enum_text(
                data, "exploration", allowed_values=QUESTION_EXPLORATION_VALUES
            ),
            novelty_note=_required_enum_text(
                data, "novelty_note", allowed_values=QUESTION_NOVELTY_VALUES
            ),
            strength=_required_text(
                data, "strength", max_chars=MAX_QUESTION_FEEDBACK_CHARS
            ),
            growth_point=_required_text(
                data, "growth_point", max_chars=MAX_QUESTION_FEEDBACK_CHARS
            ),
            focus_dimension=focus_dim,
            hint_level=1,
            hint=hint,
            needs_revision=_required_bool(data, "needs_revision"),
        )


@dataclass(frozen=True)
class QuestionChange:
    change_type: str
    evidence: str
    description: str

    @classmethod
    def from_mapping(cls, raw_data: Any) -> "QuestionChange":
        data = _validate_mapping(raw_data)
        return cls(
            change_type=_required_enum_text(
                data, "change_type", allowed_values=QUESTION_CHANGE_TYPES
            ),
            evidence=_required_text(
                data, "evidence", max_chars=MAX_QUESTION_FEEDBACK_CHARS
            ),
            description=_required_text(
                data, "description", max_chars=MAX_QUESTION_FEEDBACK_CHARS
            ),
        )


@dataclass(frozen=True)
class QuestionRevisionAnalysis:
    analysis_type: str
    is_answer_valid: bool
    detected_changes: tuple[QuestionChange, ...]
    improved_dimensions: tuple[str, ...]
    change_summary: str
    remaining_growth_point: str
    novelty_note: str
    encouragement: str
    training_completed: bool
    used_fallback: bool = field(default=False, repr=False, compare=False)
    fallback_reason: str = field(default="", repr=False, compare=False)

    @classmethod
    def from_mapping(cls, raw_data: Any) -> "QuestionRevisionAnalysis":
        data = _validate_mapping(raw_data)
        if data.get("analysis_type") != "question_revision":
            raise ResponseValidationError(
                "analysis_type 必须是 question_revision。"
            )

        raw_changes = data.get("detected_changes")
        changes: list[QuestionChange] = []
        if isinstance(raw_changes, list):
            for item in raw_changes:
                if isinstance(item, Mapping):
                    try:
                        changes.append(QuestionChange.from_mapping(item))
                    except ResponseValidationError:
                        pass

        raw_dims = data.get("improved_dimensions")
        dims: list[str] = []
        if isinstance(raw_dims, list):
            for item in raw_dims:
                if isinstance(item, str):
                    dim = item.strip()
                    if dim in QUESTION_FOCUS_DIMENSIONS and dim not in dims:
                        dims.append(dim)

        return cls(
            analysis_type="question_revision",
            is_answer_valid=_required_bool(data, "is_answer_valid"),
            detected_changes=tuple(changes),
            improved_dimensions=tuple(dims),
            change_summary=_required_text(
                data, "change_summary", max_chars=MAX_QUESTION_FEEDBACK_CHARS
            ),
            remaining_growth_point=_required_text(
                data, "remaining_growth_point",
                max_chars=MAX_QUESTION_FEEDBACK_CHARS,
            ),
            novelty_note=_required_enum_text(
                data, "novelty_note", allowed_values=QUESTION_NOVELTY_VALUES
            ),
            encouragement=_required_text(
                data, "encouragement", max_chars=MAX_QUESTION_FEEDBACK_CHARS
            ),
            training_completed=_required_bool(data, "training_completed"),
        )
