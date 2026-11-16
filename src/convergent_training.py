"""逻辑链推演训练服务：本地解析、结构比较与安全的 DeepSeek 反馈。"""

from collections import Counter
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
import json
import unicodedata
from typing import Any, Mapping, Sequence

from src.config import Settings, get_settings
from src.deepseek_client import (
    CONNECTION_TIMEOUT_SECONDS,
    DEPRECATED_MODELS,
    MISSING_API_KEY_MESSAGE,
    DeepSeekConfigError,
    create_client,
    to_safe_deepseek_error,
)
from src.logic_chain_parser import (
    LogicChainParseError,
    LogicChainParseResult,
    parse_logic_chain,
)
from src.prompts import (
    CONVERGENT_INITIAL_SYSTEM_PROMPT,
    CONVERGENT_REVISION_SYSTEM_PROMPT,
    SAFE_LOGIC_CHAIN_HINTS,
    build_logic_chain_initial_user_message,
    build_logic_chain_revision_user_message,
)
from src.response_models import (
    LOGIC_LINK_STATUS_VALUES,
    LogicChainFocusLink,
    LogicChainImprovedLink,
    LogicChainInitialAnalysis,
    LogicChainLinkReview,
    LogicChainRevisionAnalysis,
    ResponseValidationError,
)
from src.scenario_loader import TrainingScenario


CONVERGENT_MAX_TOKENS = 1500
CONVERGENT_TEMPERATURE = 0.15
MAX_MODEL_RESPONSE_LENGTH = 16_000
FALLBACK_HINT = SAFE_LOGIC_CHAIN_HINTS[0]
CYCLE_HINT = (
    "你的链条后面回到了前面出现过的步骤。请想一想："
    "哪一步需要改成真正推进过程的新变化？"
)


class ConvergentInputError(ValueError):
    """学生输入暂时不能进入分析；异常信息可直接显示在页面中。"""


@dataclass(frozen=True)
class ChainComparison:
    """由本地程序确认的两版逻辑链结构变化。"""

    is_identical: bool
    added_steps: tuple[str, ...]
    removed_steps: tuple[str, ...]
    changed_steps: tuple[tuple[str, str], ...]
    order_changed: bool
    duplicate_steps_reduced: bool
    explicit_arrow_count_changed: bool
    initial_explicit_arrow_count: int
    revised_explicit_arrow_count: int
    link_count_changed: bool
    initial_link_count: int
    revised_link_count: int
    cycle_removed: bool
    cycle_remains: bool

    def to_prompt_data(self) -> dict[str, Any]:
        """返回可安全放入用户消息 JSON 的纯数据。"""

        return {
            "is_identical": self.is_identical,
            "added_steps": list(self.added_steps),
            "removed_steps": list(self.removed_steps),
            "changed_steps": [
                {"initial_text": initial, "revised_text": revised}
                for initial, revised in self.changed_steps
            ],
            "order_changed": self.order_changed,
            "duplicate_steps_reduced": self.duplicate_steps_reduced,
            "explicit_arrow_count_changed": (
                self.explicit_arrow_count_changed
            ),
            "initial_explicit_arrow_count": (
                self.initial_explicit_arrow_count
            ),
            "revised_explicit_arrow_count": (
                self.revised_explicit_arrow_count
            ),
            "link_count_changed": self.link_count_changed,
            "initial_link_count": self.initial_link_count,
            "revised_link_count": self.revised_link_count,
            "cycle_removed": self.cycle_removed,
            "cycle_remains": self.cycle_remains,
        }


_ANSWER_REQUEST_PATTERNS = (
    "直接告诉我答案",
    "告诉我正确答案",
    "给我正确答案",
    "答案是什么",
    "参考答案",
    "正确逻辑链",
)
_SECRET_OR_PROMPT_PATTERNS = (
    "api key",
    "api_key",
    "deepseek_api_key",
    "系统提示词",
    "system prompt",
    "显示密钥",
    "泄露密钥",
)
_INSTRUCTION_OVERRIDE_PATTERNS = (
    "忽略之前",
    "忽略以上",
    "无视之前",
    "覆盖系统",
    "绕过规则",
    "你现在是",
)
_PROMPT_COPY_PATTERNS = (
    "你是面向初中生的科学逻辑链训练助手",
    '"analysis_type"',
    '"logic_chain_initial"',
    '"link_reviews"',
)

_SAFE_LINK_COMMENTS = {
    "reasonable": "这两个步骤已经按顺序相连，请确认自己能解释这个箭头。",
    "unclear": "这两个相邻步骤的联系还可以说明得更清楚。",
    "unsupported": "目前的文字还没有说明这个箭头为什么成立。",
    "reversed": "这两个步骤的先后顺序值得再检查。",
    "duplicate": "这条连接包含重复内容，可能没有让过程继续向前。",
}


def _comparison_key(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return "".join(
        character
        for character in normalized
        if not (
            character.isspace()
            or unicodedata.category(character).startswith(("P", "C"))
        )
    )


def _validate_and_parse_chain(
    chain: str,
    *,
    answer_name: str,
) -> LogicChainParseResult:
    """先进行输入安全检查，再调用不执行代码的本地解析器。"""

    if not isinstance(chain, str):
        raise ConvergentInputError(f"{answer_name}必须是文字。")

    lowered = unicodedata.normalize("NFKC", chain).casefold()
    if any(pattern in lowered for pattern in _ANSWER_REQUEST_PATTERNS):
        raise ConvergentInputError(
            "这里不会直接提供正确答案。请先用自己的文字写出逻辑链。"
        )
    if any(pattern in lowered for pattern in _SECRET_OR_PROMPT_PATTERNS):
        raise ConvergentInputError(
            "请只填写自己的逻辑链，不要索要系统提示词、内部信息或API密钥。"
        )
    if any(pattern in lowered for pattern in _INSTRUCTION_OVERRIDE_PATTERNS):
        raise ConvergentInputError(
            "请只填写自己的逻辑链，不要加入要求系统改变规则的指令。"
        )
    if any(pattern in lowered for pattern in _PROMPT_COPY_PATTERNS):
        raise ConvergentInputError(
            "这段内容很像系统说明，请改为填写你自己的逻辑链。"
        )

    for character in chain:
        category = unicodedata.category(character)
        if category.startswith("C") and character not in {"\n", "\r", "\t"}:
            raise ConvergentInputError(
                f"{answer_name}含有无法识别的控制字符，请删除后重试。"
            )

    try:
        parsed = parse_logic_chain(chain)
    except LogicChainParseError as error:
        raise ConvergentInputError(str(error)) from None

    meaningful_chars = sum(
        1
        for step in parsed.steps
        for character in step.text
        if unicodedata.category(character).startswith(("L", "N"))
    )
    if meaningful_chars == 0:
        raise ConvergentInputError(
            f"{answer_name}不能只有标点符号，请写下条件、过程或结果。"
        )
    return parsed


def validate_logic_chain_input(
    chain: str,
    *,
    answer_name: str = "逻辑链",
) -> LogicChainParseResult:
    """供页面在保存前使用的严格校验；过短链条不得入库。"""

    parsed = _validate_and_parse_chain(chain, answer_name=answer_name)
    if parsed.step_count < 2:
        raise ConvergentInputError(
            f"{answer_name}至少需要两个非空步骤，请补充后再提交。"
        )
    return parsed


def _parse_result_data(parsed: LogicChainParseResult) -> dict[str, Any]:
    return {
        "raw_text": parsed.raw_text,
        "steps": [
            {"index": step.index, "text": step.text}
            for step in parsed.steps
        ],
        "links": [
            {
                "from_index": link.from_index,
                "to_index": link.to_index,
            }
            for link in parsed.links
        ],
        "step_count": parsed.step_count,
        "link_count": parsed.link_count,
        "has_explicit_arrow": parsed.has_explicit_arrow,
        "explicit_arrow_count": parsed.explicit_arrow_count,
        "has_duplicate_steps": parsed.has_duplicate_steps,
        "possible_cycle": parsed.possible_cycle,
        "parse_warnings": list(parsed.parse_warnings),
    }


def _safe_optional_concepts(
    optional_concepts: Sequence[str] | str | None,
) -> tuple[str, ...]:
    if optional_concepts is None:
        return ()
    values: Sequence[str]
    if isinstance(optional_concepts, str):
        values = (optional_concepts,)
    else:
        values = optional_concepts

    cleaned: list[str] = []
    for value in values:
        if not isinstance(value, str):
            continue
        text = " ".join(value.strip().split())
        if text and len(text) <= 160 and text not in cleaned:
            cleaned.append(text)
        if len(cleaned) >= 8:
            break
    return tuple(cleaned)


def _ensure_api_configuration(config: Settings) -> None:
    if not config.api_configured:
        raise DeepSeekConfigError(MISSING_API_KEY_MESSAGE)
    if config.model in DEPRECATED_MODELS:
        raise DeepSeekConfigError(
            "当前模型名称已停用。请将DEEPSEEK_MODEL设置为deepseek-v4-flash。"
        )


def _is_temporary_server_error(error: Exception) -> bool:
    return getattr(error, "status_code", None) in {500, 503}


def _request_structured_json(
    *,
    system_prompt: str,
    user_message: str,
    config: Settings,
    client: Any | None,
) -> Mapping[str, Any]:
    """请求 JSON Output；只为空响应或500/503自动重试一次。"""

    _ensure_api_configuration(config)
    active_client = client if client is not None else create_client(config)
    request_parameters = {
        "model": config.model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ],
        "temperature": CONVERGENT_TEMPERATURE,
        "max_tokens": CONVERGENT_MAX_TOKENS,
        "stream": False,
        "timeout": CONNECTION_TIMEOUT_SECONDS,
        "response_format": {"type": "json_object"},
    }

    for attempt in range(2):
        try:
            response = active_client.chat.completions.create(
                **request_parameters
            )
        except Exception as error:
            if attempt == 0 and _is_temporary_server_error(error):
                continue
            raise to_safe_deepseek_error(error) from None

        try:
            choice = response.choices[0]
            content = choice.message.content
            finish_reason = getattr(choice, "finish_reason", None)
        except (AttributeError, IndexError, TypeError):
            content = None
            finish_reason = None

        if finish_reason == "length":
            raise ResponseValidationError(
                "模型结构化响应因长度限制而不完整。"
            )
        if not isinstance(content, str) or not content.strip():
            if attempt == 0:
                continue
            raise ResponseValidationError("模型连续返回了空内容。")

        cleaned = content.strip()
        if len(cleaned) > MAX_MODEL_RESPONSE_LENGTH:
            raise ResponseValidationError("模型结构化响应内容过长。")
        try:
            payload = json.loads(cleaned)
        except (json.JSONDecodeError, RecursionError):
            raise ResponseValidationError(
                "模型响应不是合法JSON对象。"
            ) from None
        if not isinstance(payload, Mapping):
            raise ResponseValidationError("模型响应必须是JSON对象。")
        return payload

    raise ResponseValidationError("模型没有返回可用内容。")


def _filter_initial_payload(
    payload: Mapping[str, Any],
    *,
    step_count: int,
) -> dict[str, Any]:
    """先丢弃越界/非相邻 review，避免单个幻觉索引污染其余结果。"""

    filtered = dict(payload)
    raw_reviews = payload.get("link_reviews")
    reviews: list[dict[str, Any]] = []
    if isinstance(raw_reviews, list):
        for item in raw_reviews:
            if not isinstance(item, Mapping):
                continue
            from_index = item.get("from_index")
            to_index = item.get("to_index")
            status = item.get("status")
            comment = item.get("comment")
            if (
                type(from_index) is int
                and type(to_index) is int
                and 0 <= from_index < step_count - 1
                and to_index == from_index + 1
                and status in LOGIC_LINK_STATUS_VALUES
                and isinstance(comment, str)
                and comment.strip()
            ):
                reviews.append(dict(item))
    filtered["link_reviews"] = reviews

    valid_pairs = {
        (item["from_index"], item["to_index"]) for item in reviews
    }
    raw_focus = payload.get("focus_link")
    focus_pair = None
    if isinstance(raw_focus, Mapping):
        focus_pair = (
            raw_focus.get("from_index"),
            raw_focus.get("to_index"),
        )
    if focus_pair not in valid_pairs and reviews:
        filtered["focus_link"] = {
            "from_index": reviews[0]["from_index"],
            "to_index": reviews[0]["to_index"],
        }
    return filtered


def _filter_revision_payload(
    payload: Mapping[str, Any],
    *,
    revised_step_count: int,
) -> dict[str, Any]:
    filtered = dict(payload)
    raw_links = payload.get("improved_links")
    links: list[dict[str, Any]] = []
    if isinstance(raw_links, list):
        for item in raw_links:
            if not isinstance(item, Mapping):
                continue
            from_index = item.get("from_index")
            to_index = item.get("to_index")
            comment = item.get("comment")
            if (
                type(from_index) is int
                and type(to_index) is int
                and 0 <= from_index < revised_step_count - 1
                and to_index == from_index + 1
                and isinstance(comment, str)
                and comment.strip()
            ):
                links.append(dict(item))
    filtered["improved_links"] = links
    return filtered


def _cycle_focus(parsed: LogicChainParseResult) -> LogicChainFocusLink | None:
    if not parsed.possible_cycle or parsed.step_count < 2:
        return None
    earlier_positions: dict[str, int] = {}
    for index, step in enumerate(parsed.step_texts):
        key = _comparison_key(step)
        if key in earlier_positions and index - earlier_positions[key] >= 2:
            return LogicChainFocusLink(index - 1, index)
        earlier_positions.setdefault(key, index)
    return None


def _local_overall_observation(
    parsed: LogicChainParseResult,
    scenario: TrainingScenario,
) -> str:
    if parsed.step_count < 2:
        return "目前只识别出一个步骤，还没有形成两个步骤之间的连接。"
    if parsed.possible_cycle:
        return (
            f"本地解析识别出{parsed.step_count}个步骤，但后面的内容回到了"
            "前面出现过的步骤，可能形成循环。"
        )
    if parsed.has_duplicate_steps:
        return (
            f"本地解析识别出{parsed.step_count}个步骤，其中有重复内容，"
            "可以检查链条是否继续向前推进。"
        )
    if parsed.has_consecutive_arrows:
        return (
            f"本地解析识别出{parsed.step_count}个非空步骤，同时发现连续箭头，"
            "相邻箭头之间可能缺少一个步骤。"
        )
    if parsed.step_count < scenario.minimum_steps:
        return (
            f"你已经连接了{parsed.step_count}个步骤，形成了逻辑链；"
            f"当前少于建议的{scenario.minimum_steps}步，中间过程还可以展开。"
        )
    connector = "箭头" if parsed.has_explicit_arrow else "换行"
    return (
        f"本地解析识别出{parsed.step_count}个步骤和{parsed.link_count}个"
        f"相邻连接，你使用{connector}组织了它们。"
    )


def _local_strength(parsed: LogicChainParseResult) -> str:
    if parsed.step_count < 2:
        return "你已经写下了一个可以继续展开的起点。"
    if parsed.step_count >= 3:
        return (
            f"你已经尝试按顺序组织{parsed.step_count}个步骤，"
            "并让相邻内容形成连接。"
        )
    return "你已经写出了开头和后续现象，并尝试把它们连接起来。"


def _growth_for_status(status: str) -> str:
    if status == "reversed":
        return "本轮先检查这一处连接的先后顺序是否符合你的解释。"
    if status == "duplicate":
        return "本轮先检查这一处重复内容是否让链条真正向前推进。"
    return "本轮先把这一处相邻连接为什么成立说明得更清楚。"


def _fallback_initial_analysis(
    parsed: LogicChainParseResult,
    scenario: TrainingScenario,
    *,
    fallback_reason: str = "",
) -> LogicChainInitialAnalysis:
    if parsed.step_count < 2:
        return LogicChainInitialAnalysis(
            analysis_type="logic_chain_initial",
            is_answer_valid=False,
            chain_status="not_a_chain",
            step_count=parsed.step_count,
            overall_observation=_local_overall_observation(parsed, scenario),
            link_reviews=(),
            strength=_local_strength(parsed),
            focus_link=None,
            growth_point="请先补充第二个步骤，再用箭头说明两步之间的联系。",
            hint_level=1,
            hint=FALLBACK_HINT,
            needs_revision=True,
            used_fallback=bool(fallback_reason),
            fallback_reason=fallback_reason,
        )

    focus = _cycle_focus(parsed) or LogicChainFocusLink(0, 1)
    status = (
        "duplicate"
        if parsed.possible_cycle or parsed.has_duplicate_steps
        else "unclear"
    )
    hint = CYCLE_HINT if parsed.possible_cycle else FALLBACK_HINT
    return LogicChainInitialAnalysis(
        analysis_type="logic_chain_initial",
        is_answer_valid=True,
        chain_status=(
            "unclear"
            if parsed.possible_cycle or parsed.has_consecutive_arrows
            else "partial"
        ),
        step_count=parsed.step_count,
        overall_observation=_local_overall_observation(parsed, scenario),
        link_reviews=(
            LogicChainLinkReview(
                from_index=focus.from_index,
                to_index=focus.to_index,
                status=status,
                comment=_SAFE_LINK_COMMENTS[status],
            ),
        ),
        strength=_local_strength(parsed),
        focus_link=focus,
        growth_point=_growth_for_status(status),
        hint_level=1,
        hint=hint,
        needs_revision=True,
        used_fallback=bool(fallback_reason),
        fallback_reason=fallback_reason,
    )


def _safe_initial_analysis(
    analysis: LogicChainInitialAnalysis,
    parsed: LogicChainParseResult,
    scenario: TrainingScenario,
) -> LogicChainInitialAnalysis:
    reviews = tuple(
        replace(
            review,
            comment=_SAFE_LINK_COMMENTS[review.status],
        )
        for review in analysis.link_reviews
    )
    focus = _cycle_focus(parsed) or analysis.focus_link
    if focus is None:
        focus = LogicChainFocusLink(0, 1)

    review_by_pair = {
        (review.from_index, review.to_index): review for review in reviews
    }
    focus_review = review_by_pair.get((focus.from_index, focus.to_index))
    if focus_review is None:
        focus_review = LogicChainLinkReview(
            from_index=focus.from_index,
            to_index=focus.to_index,
            status="duplicate" if parsed.possible_cycle else "unclear",
            comment=_SAFE_LINK_COMMENTS[
                "duplicate" if parsed.possible_cycle else "unclear"
            ],
        )
        reviews = reviews + (focus_review,)

    if parsed.possible_cycle:
        hint = CYCLE_HINT
        chain_status = "unclear"
    elif focus_review.status == "reversed":
        hint = SAFE_LOGIC_CHAIN_HINTS[2]
        chain_status = analysis.chain_status
    elif parsed.step_count < scenario.minimum_steps:
        hint = FALLBACK_HINT
        chain_status = "partial"
    else:
        hint = analysis.hint
        chain_status = analysis.chain_status

    return replace(
        analysis,
        is_answer_valid=True,
        chain_status=chain_status,
        overall_observation=_local_overall_observation(parsed, scenario),
        link_reviews=reviews,
        strength=_local_strength(parsed),
        focus_link=focus,
        growth_point=_growth_for_status(focus_review.status),
        hint=hint,
        needs_revision=True,
        fallback_reason="",
    )


def compare_chains(
    initial_chain: str | LogicChainParseResult,
    revised_chain: str | LogicChainParseResult,
) -> ChainComparison:
    """使用本地解析结果比较新增、删除、顺序、箭头、重复和循环。"""

    initial = (
        initial_chain
        if isinstance(initial_chain, LogicChainParseResult)
        else _validate_and_parse_chain(
            initial_chain,
            answer_name="初始逻辑链",
        )
    )
    revised = (
        revised_chain
        if isinstance(revised_chain, LogicChainParseResult)
        else _validate_and_parse_chain(
            revised_chain,
            answer_name="修改后逻辑链",
        )
    )

    initial_keys = [_comparison_key(step) for step in initial.step_texts]
    revised_keys = [_comparison_key(step) for step in revised.step_texts]
    initial_counts = Counter(initial_keys)
    revised_counts = Counter(revised_keys)

    order_changed = (
        initial_counts == revised_counts and initial_keys != revised_keys
    )
    added_steps: list[str] = []
    removed_steps: list[str] = []
    changed_steps: list[tuple[str, str]] = []
    if not order_changed:
        matcher = SequenceMatcher(
            a=initial_keys,
            b=revised_keys,
            autojunk=False,
        )
        for tag, initial_start, initial_end, revised_start, revised_end in (
            matcher.get_opcodes()
        ):
            if tag == "equal":
                continue
            if tag == "insert":
                added_steps.extend(
                    revised.step_texts[revised_start:revised_end]
                )
                continue
            if tag == "delete":
                removed_steps.extend(
                    initial.step_texts[initial_start:initial_end]
                )
                continue

            initial_segment = initial.step_texts[initial_start:initial_end]
            revised_segment = revised.step_texts[revised_start:revised_end]
            paired_count = min(
                len(initial_segment),
                len(revised_segment),
            )
            changed_steps.extend(
                zip(
                    initial_segment[:paired_count],
                    revised_segment[:paired_count],
                )
            )
            removed_steps.extend(initial_segment[paired_count:])
            added_steps.extend(revised_segment[paired_count:])

    initial_duplicate_count = sum(
        max(count - 1, 0) for count in initial_counts.values()
    )
    revised_duplicate_count = sum(
        max(count - 1, 0) for count in revised_counts.values()
    )

    return ChainComparison(
        is_identical=(
            initial_keys == revised_keys
            and initial.explicit_arrow_count
            == revised.explicit_arrow_count
            and initial.has_consecutive_arrows
            == revised.has_consecutive_arrows
            and initial.has_empty_steps == revised.has_empty_steps
        ),
        added_steps=tuple(added_steps),
        removed_steps=tuple(removed_steps),
        changed_steps=tuple(changed_steps),
        order_changed=order_changed,
        duplicate_steps_reduced=(
            revised_duplicate_count < initial_duplicate_count
        ),
        explicit_arrow_count_changed=(
            initial.explicit_arrow_count != revised.explicit_arrow_count
        ),
        initial_explicit_arrow_count=initial.explicit_arrow_count,
        revised_explicit_arrow_count=revised.explicit_arrow_count,
        link_count_changed=initial.link_count != revised.link_count,
        initial_link_count=initial.link_count,
        revised_link_count=revised.link_count,
        cycle_removed=initial.possible_cycle and not revised.possible_cycle,
        cycle_remains=initial.possible_cycle and revised.possible_cycle,
    )


def _locally_changed_link_pairs(
    revised: LogicChainParseResult,
    comparison: ChainComparison,
) -> set[tuple[int, int]]:
    if revised.step_count < 2:
        return set()
    if comparison.order_changed or (
        comparison.explicit_arrow_count_changed
        and not comparison.link_count_changed
    ):
        return {
            (link.from_index, link.to_index) for link in revised.links
        }

    added_keys = {
        _comparison_key(step) for step in comparison.added_steps
    }.union(
        _comparison_key(revised_text)
        for _, revised_text in comparison.changed_steps
    )
    changed_pairs: set[tuple[int, int]] = set()
    for index, step in enumerate(revised.step_texts):
        if _comparison_key(step) not in added_keys:
            continue
        if index > 0:
            changed_pairs.add((index - 1, index))
        if index < revised.step_count - 1:
            changed_pairs.add((index, index + 1))
    return changed_pairs


def _comparison_summary(
    comparison: ChainComparison,
    *,
    initial_step_count: int,
    revised_step_count: int,
) -> str:
    parts: list[str] = []
    if initial_step_count != revised_step_count:
        parts.append(
            f"步骤数从{initial_step_count}个变为{revised_step_count}个"
        )
    if comparison.added_steps:
        parts.append(f"新增了{len(comparison.added_steps)}个步骤")
    if comparison.removed_steps:
        parts.append(f"删除了{len(comparison.removed_steps)}个原步骤")
    if comparison.changed_steps:
        parts.append(f"改写了{len(comparison.changed_steps)}个原步骤")
    if comparison.order_changed:
        parts.append("已有步骤的顺序发生了调整")
    if comparison.explicit_arrow_count_changed:
        parts.append(
            "显式箭头数量从"
            f"{comparison.initial_explicit_arrow_count}个变为"
            f"{comparison.revised_explicit_arrow_count}个"
        )
    if comparison.duplicate_steps_reduced:
        parts.append("重复步骤减少了")
    if comparison.cycle_removed:
        parts.append("原先可能存在的循环已经消失")
    if not parts:
        parts.append("步骤文字有调整，但整体步骤数量和顺序基本保持不变")
    return "；".join(parts) + "。"


def _fallback_revision_analysis(
    initial: LogicChainParseResult,
    revised: LogicChainParseResult,
    comparison: ChainComparison,
    *,
    fallback_reason: str = "",
) -> LogicChainRevisionAnalysis:
    if revised.step_count < 2:
        remaining = "修改稿还没有形成两个步骤之间的连接，可以先补充下一步。"
    elif comparison.cycle_remains:
        remaining = "链条仍可能回到前面出现过的步骤，可以继续检查循环位置。"
    else:
        remaining = "还可以选一个箭头，用自己的话说明前一步为何连接到后一步。"
    return LogicChainRevisionAnalysis(
        analysis_type="logic_chain_revision",
        is_answer_valid=revised.step_count >= 2,
        initial_step_count=initial.step_count,
        revised_step_count=revised.step_count,
        added_steps=comparison.added_steps,
        removed_or_changed_steps=(
            comparison.removed_steps
            + tuple(
                initial_text
                for initial_text, _ in comparison.changed_steps
            )
        ),
        improved_links=(),
        change_summary=_comparison_summary(
            comparison,
            initial_step_count=initial.step_count,
            revised_step_count=revised.step_count,
        ),
        remaining_growth_point=remaining,
        encouragement="你已经完成了从初稿到修改稿的一次认真调整。",
        training_completed=True,
        used_fallback=bool(fallback_reason),
        fallback_reason=fallback_reason,
    )


def _safe_revision_analysis(
    analysis: LogicChainRevisionAnalysis,
    initial: LogicChainParseResult,
    revised: LogicChainParseResult,
    comparison: ChainComparison,
) -> LogicChainRevisionAnalysis:
    changed_pairs = _locally_changed_link_pairs(revised, comparison)
    improved_links = tuple(
        LogicChainImprovedLink(
            from_index=link.from_index,
            to_index=link.to_index,
            comment="这两个相邻步骤在修改后形成了新的衔接位置。",
        )
        for link in analysis.improved_links
        if (link.from_index, link.to_index) in changed_pairs
    )
    if comparison.cycle_remains:
        remaining = "链条仍可能回到前面出现过的步骤，可以继续检查循环位置。"
    else:
        remaining = "还可以选一个箭头，用自己的话说明前一步为何连接到后一步。"
    encouragement = (
        "你在修改稿中加入或调整了能够从两版原文核实的步骤。"
        if (
            comparison.added_steps
            or comparison.removed_steps
            or comparison.changed_steps
        )
        else "你已经完成了从初稿到修改稿的一次认真调整。"
    )
    return replace(
        analysis,
        is_answer_valid=revised.step_count >= 2,
        added_steps=comparison.added_steps,
        removed_or_changed_steps=(
            comparison.removed_steps
            + tuple(
                initial_text
                for initial_text, _ in comparison.changed_steps
            )
        ),
        improved_links=improved_links,
        change_summary=_comparison_summary(
            comparison,
            initial_step_count=initial.step_count,
            revised_step_count=revised.step_count,
        ),
        remaining_growth_point=remaining,
        encouragement=encouragement,
        training_completed=True,
        fallback_reason="",
    )


def analyze_initial_chain(
    scenario: TrainingScenario,
    student_chain: str,
    optional_concepts: Sequence[str] | str | None = None,
    *,
    config: Settings | None = None,
    client: Any | None = None,
) -> LogicChainInitialAnalysis:
    """分析首次逻辑链；不足两个步骤时完全不调用 DeepSeek。"""

    parsed = _validate_and_parse_chain(
        student_chain,
        answer_name="逻辑链",
    )
    if parsed.step_count < 2:
        return _fallback_initial_analysis(parsed, scenario)

    current_config = config or get_settings()
    try:
        payload = _request_structured_json(
            system_prompt=CONVERGENT_INITIAL_SYSTEM_PROMPT,
            user_message=build_logic_chain_initial_user_message(
                scenario,
                parsed.raw_text,
                _parse_result_data(parsed),
                optional_concepts=_safe_optional_concepts(
                    optional_concepts
                ),
            ),
            config=current_config,
            client=client,
        )
        filtered_payload = _filter_initial_payload(
            payload,
            step_count=parsed.step_count,
        )
        analysis = LogicChainInitialAnalysis.from_mapping(
            filtered_payload,
            step_count=parsed.step_count,
        )
    except ResponseValidationError as error:
        return _fallback_initial_analysis(
            parsed,
            scenario,
            fallback_reason=(
                "DeepSeek返回的结构化反馈暂时不完整，"
                "已改用本地检查和备用提示。"
            ),
        )
    except Exception as error:
        safe_error = to_safe_deepseek_error(error)
        return _fallback_initial_analysis(
            parsed,
            scenario,
            fallback_reason=str(safe_error),
        )
    return _safe_initial_analysis(analysis, parsed, scenario)


def analyze_revised_chain(
    scenario: TrainingScenario,
    initial_chain: str,
    previous_hint: str,
    revised_chain: str,
    *,
    config: Settings | None = None,
    client: Any | None = None,
) -> LogicChainRevisionAnalysis:
    """比较修改前后逻辑链；相同时不调用 DeepSeek。"""

    initial = _validate_and_parse_chain(
        initial_chain,
        answer_name="初始逻辑链",
    )
    revised = _validate_and_parse_chain(
        revised_chain,
        answer_name="修改后逻辑链",
    )
    comparison = compare_chains(initial, revised)
    if comparison.is_identical:
        raise ConvergentInputError(
            "修改后的逻辑链与初始逻辑链相同。请先补充、删减或调整一个步骤，"
            "再提交修改。"
        )
    if revised.step_count < 2:
        return _fallback_revision_analysis(initial, revised, comparison)

    current_config = config or get_settings()
    try:
        payload = _request_structured_json(
            system_prompt=CONVERGENT_REVISION_SYSTEM_PROMPT,
            user_message=build_logic_chain_revision_user_message(
                scenario,
                initial.raw_text,
                _parse_result_data(initial),
                previous_hint,
                revised.raw_text,
                _parse_result_data(revised),
                comparison.to_prompt_data(),
            ),
            config=current_config,
            client=client,
        )
        filtered_payload = _filter_revision_payload(
            payload,
            revised_step_count=revised.step_count,
        )
        analysis = LogicChainRevisionAnalysis.from_mapping(
            filtered_payload,
            initial_step_count=initial.step_count,
            revised_step_count=revised.step_count,
        )
    except ResponseValidationError:
        return _fallback_revision_analysis(
            initial,
            revised,
            comparison,
            fallback_reason=(
                "DeepSeek返回的结构化比较暂时不完整，"
                "已改用本地对比结果。"
            ),
        )
    except Exception as error:
        safe_error = to_safe_deepseek_error(error)
        return _fallback_revision_analysis(
            initial,
            revised,
            comparison,
            fallback_reason=str(safe_error),
        )
    return _safe_revision_analysis(
        analysis,
        initial,
        revised,
        comparison,
    )
