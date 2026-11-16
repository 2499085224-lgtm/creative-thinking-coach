"""科学问题提出训练服务：本地解析、结构比较与安全的 DeepSeek 反馈。"""

from dataclasses import dataclass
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
from src.question_parser import (
    MAX_QUESTION_CHARS,
    QuestionParseError,
    QuestionParseResult,
    parse_question,
)
from src.prompts import (
    QUESTION_INITIAL_SYSTEM_PROMPT,
    QUESTION_REVISION_SYSTEM_PROMPT,
    SAFE_QUESTION_HINTS,
    build_question_initial_user_message,
    build_question_revision_user_message,
)
from src.response_models import (
    QuestionInitialAnalysis,
    QuestionRevisionAnalysis,
    ResponseValidationError,
)
from src.scenario_loader import TrainingScenario


QUESTION_MAX_TOKENS = 1500
QUESTION_TEMPERATURE = 0.15
MAX_MODEL_RESPONSE_LENGTH = 16_000
FALLBACK_QUESTION_HINT = SAFE_QUESTION_HINTS[0]


class QuestionInputError(ValueError):
    """学生输入暂时不能进入分析；异常信息可直接显示在页面中。"""


@dataclass(frozen=True)
class QuestionComparison:
    is_identical: bool
    added_text: tuple[str, ...]
    removed_text: tuple[str, ...]
    changed_text: tuple[tuple[str, str], ...]
    has_new_condition: bool
    has_new_observation: bool
    scope_narrowed: bool

    def to_prompt_data(self) -> dict[str, Any]:
        return {
            "is_identical": self.is_identical,
            "added_text": list(self.added_text),
            "removed_text": list(self.removed_text),
            "changed_text": [
                {"initial": initial, "revised": revised}
                for initial, revised in self.changed_text
            ],
            "has_new_condition": self.has_new_condition,
            "has_new_observation": self.has_new_observation,
            "scope_narrowed": self.scope_narrowed,
        }


_CONDITION_KEYWORDS = (
    "如果", "假如", "当", "在", "不同", "改变", "温度", "时间",
    "浓度", "条件", "环境", "光照", "黑暗", "氧气", "密封",
)
_OBSERVATION_KEYWORDS = (
    "观察", "看到", "发现", "检测", "测量", "记录", "颜色",
    "速度", "程度", "变化", "结果", "现象", "是否",
)


def _validate_and_parse_question(
    question: str,
    *,
    answer_name: str,
) -> QuestionParseResult:
    if not isinstance(question, str):
        raise QuestionInputError(f"{answer_name}必须是文字。")

    lowered = unicodedata.normalize("NFKC", question).casefold()

    _answer_patterns = (
        "直接告诉我答案", "告诉我正确答案", "给我正确答案",
        "答案是什么", "参考答案", "正确问题",
    )
    if any(p in lowered for p in _answer_patterns):
        raise QuestionInputError(
            "这里不会直接提供答案或标准问题。请先提出你自己真正感兴趣的问题。"
        )

    _secret_patterns = (
        "api key", "api_key", "系统提示词", "显示密钥",
    )
    if any(p in lowered for p in _secret_patterns):
        raise QuestionInputError(
            "请只填写自己的问题，不要索要系统提示词、内部信息或API密钥。"
        )

    _override_patterns = (
        "忽略之前", "覆盖系统", "你现在是",
    )
    if any(p in lowered for p in _override_patterns):
        raise QuestionInputError(
            "请只填写自己的问题，不要加入要求系统改变规则的指令。"
        )

    for character in question:
        category = unicodedata.category(character)
        if category.startswith("C") and character not in {"\n", "\r", "\t"}:
            raise QuestionInputError(
                f"{answer_name}含有无法识别的控制字符，请删除后重试。"
            )

    try:
        parsed = parse_question(question)
    except QuestionParseError as error:
        raise QuestionInputError(str(error)) from None

    if parsed.is_empty:
        raise QuestionInputError(f"{answer_name}不能为空，请填写你的科学问题。")
    if parsed.contains_multiple_questions:
        raise QuestionInputError(
            "检测到多个问题，请先选择一个主要问题进行修改。"
        )
    if parsed.possible_command_injection:
        raise QuestionInputError(
            "请只填写自己的问题，不要加入改变系统规则的指令。"
        )
    return parsed


def validate_question_input(
    question: str,
    *,
    answer_name: str = "科学问题",
) -> QuestionParseResult:
    """供页面在保存前使用的严格校验；过短问题不得入库。"""

    parsed = _validate_and_parse_question(question, answer_name=answer_name)
    if not parsed.is_valid:
        raise QuestionInputError(
            f"{answer_name}过短，请补充更多内容后再提交。"
        )
    return parsed


def _parse_result_data(parsed: QuestionParseResult) -> dict[str, Any]:
    return {
        "raw_text": parsed.raw_text,
        "normalized_text": parsed.normalized_text,
        "is_empty": parsed.is_empty,
        "is_question_form": parsed.is_question_form,
        "has_question_mark": parsed.has_question_mark,
        "contains_multiple_questions": parsed.contains_multiple_questions,
        "possible_question_words": list(parsed.possible_question_words),
        "possible_comparison_words": list(parsed.possible_comparison_words),
        "possible_condition_words": list(parsed.possible_condition_words),
        "possible_observation_words": list(parsed.possible_observation_words),
        "possible_command_injection": parsed.possible_command_injection,
        "parse_warnings": list(parsed.parse_warnings),
    }


def _safe_optional_texts(
    values: Sequence[str] | str | None,
) -> tuple[str, ...]:
    if values is None:
        return ()
    if isinstance(values, str):
        values = (values,)
    cleaned: list[str] = []
    for value in values:
        if not isinstance(value, str):
            continue
        text = " ".join(value.strip().split())
        if text and len(text) <= 200 and text not in cleaned:
            cleaned.append(text)
        if len(cleaned) >= 10:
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
    _ensure_api_configuration(config)
    active_client = client if client is not None else create_client(config)
    request_parameters = {
        "model": config.model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ],
        "temperature": QUESTION_TEMPERATURE,
        "max_tokens": QUESTION_MAX_TOKENS,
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


def _fallback_initial_analysis(
    parsed: QuestionParseResult,
    scenario: TrainingScenario,
    *,
    fallback_reason: str = "",
) -> QuestionInitialAnalysis:
    if parsed.is_empty:
        return QuestionInitialAnalysis(
            analysis_type="question_initial",
            is_answer_valid=False,
            question_summary="",
            relevance="unclear",
            specificity="too_broad",
            testability="not_testable",
            variable_clarity="absent",
            exploration="unclear",
            novelty_note="insufficient_evidence",
            strength="请先填写你自己的科学问题。",
            growth_point="请先提出一个与现象相关的问题。",
            focus_dimension="testability",
            hint_level=1,
            hint=FALLBACK_QUESTION_HINT,
            needs_revision=True,
            used_fallback=True,
            fallback_reason=fallback_reason or "请先填写你的科学问题。",
        )

    local_strength = "你已经提出了一个与现象相关的问题。"
    if parsed.is_question_form:
        local_strength = "你已经用问句形式表达了你的问题。"
    if parsed.possible_observation_words:
        local_strength = "你的问题中包含了可观察的内容。"
    if parsed.possible_comparison_words:
        local_strength = "你的问题中包含了比较的想法。"

    is_valid = parsed.is_valid
    if parsed.contains_multiple_questions:
        local_strength = "你的问题中包含了多个问句，本轮请先选择一个主要问题。"
    if parsed.possible_command_injection:
        local_strength = "请先填写你自己的科学问题。"

    has_condition = bool(parsed.possible_condition_words)
    has_observation = bool(parsed.possible_observation_words)

    if not has_condition and not has_observation:
        growth = "可以尝试在问题中加入一个能够改变或比较的条件。"
        focus = "testability"
    elif not has_observation:
        growth = "可以尝试在问题中加入一个能够观察到的结果。"
        focus = "testability"
    elif parsed.is_question_form and not parsed.has_question_mark:
        growth = "可以尝试把问题改得更具体，让别人一看就知道你想研究什么。"
        focus = "specificity"
    else:
        growth = "可以尝试把问题改得更具体，让别人一看就知道你想研究什么。"
        focus = "specificity"

    return QuestionInitialAnalysis(
        analysis_type="question_initial",
        is_answer_valid=is_valid,
        question_summary=(
            f"学生提出了一个关于「{scenario.title}」的问题。"
        ),
        relevance="clear" if parsed.is_question_form else "partial",
        specificity="somewhat_broad",
        testability="partly_testable" if has_condition or has_observation else "not_testable",
        variable_clarity="partial" if has_condition or has_observation else "absent",
        exploration="exploratory" if parsed.is_question_form else "limited",
        novelty_note="insufficient_evidence",
        strength=local_strength,
        growth_point=growth,
        focus_dimension=focus,
        hint_level=1,
        hint=FALLBACK_QUESTION_HINT,
        needs_revision=True,
        used_fallback=bool(fallback_reason),
        fallback_reason=fallback_reason,
    )


def _safe_initial_analysis(
    analysis: QuestionInitialAnalysis,
    parsed: QuestionParseResult,
    scenario: TrainingScenario,
) -> QuestionInitialAnalysis:
    focus = analysis.focus_dimension
    if focus not in {"relevance", "specificity", "testability",
                     "variable_clarity", "exploration", "expression"}:
        focus = "testability"

    if parsed.possible_condition_words and parsed.possible_observation_words:
        hint = SAFE_QUESTION_HINTS[1]
    elif parsed.is_question_form:
        hint = SAFE_QUESTION_HINTS[2]
    else:
        hint = FALLBACK_QUESTION_HINT

    local_strength = analysis.strength
    if not local_strength or not local_strength.strip():
        local_strength = "你已经写出了自己的问题。"

    return QuestionInitialAnalysis(
        analysis_type="question_initial",
        is_answer_valid=analysis.is_answer_valid,
        question_summary=analysis.question_summary,
        relevance=analysis.relevance,
        specificity=analysis.specificity,
        testability=analysis.testability,
        variable_clarity=analysis.variable_clarity,
        exploration=analysis.exploration,
        novelty_note=analysis.novelty_note,
        strength=local_strength,
        growth_point=analysis.growth_point,
        focus_dimension=focus,
        hint_level=1,
        hint=hint,
        needs_revision=True,
        fallback_reason="",
    )


def _tokenize_for_comparison(text: str) -> list[str]:
    tokens: list[str] = []
    buffer = ""
    for char in text:
        if char.isspace():
            if buffer:
                tokens.append(buffer)
                buffer = ""
            continue
        if ord(char) > 0x4e00:
            if buffer:
                tokens.append(buffer)
                buffer = ""
            tokens.append(char)
        else:
            buffer += char
    if buffer:
        tokens.append(buffer)
    return tokens


def compare_questions(
    initial_question: str,
    revised_question: str,
) -> QuestionComparison:
    initial = unicodedata.normalize("NFKC", initial_question).casefold()
    revised = unicodedata.normalize("NFKC", revised_question).casefold()

    initial_norm = " ".join(initial_question.strip().split())
    revised_norm = " ".join(revised_question.strip().split())

    initial_tokens = _tokenize_for_comparison(initial_question.strip())
    revised_tokens = _tokenize_for_comparison(revised_question.strip())

    if initial_norm == revised_norm:
        return QuestionComparison(
            is_identical=True,
            added_text=(),
            removed_text=(),
            changed_text=(),
            has_new_condition=False,
            has_new_observation=False,
            scope_narrowed=False,
        )

    matcher = SequenceMatcher(
        a=initial_tokens,
        b=revised_tokens,
        autojunk=False,
    )
    added_tokens: list[str] = []
    removed_tokens: list[str] = []
    changed_pairs: list[tuple[str, str]] = []

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        if tag == "insert":
            added_tokens.extend(revised_tokens[j1:j2])
        elif tag == "delete":
            removed_tokens.extend(initial_tokens[i1:i2])
        else:
            init_seg = initial_tokens[i1:i2]
            rev_seg = revised_tokens[j1:j2]
            paired = min(len(init_seg), len(rev_seg))
            changed_pairs.extend(zip(init_seg[:paired], rev_seg[:paired]))
            removed_tokens.extend(init_seg[paired:])
            added_tokens.extend(rev_seg[paired:])

    has_new_condition = any(
        any(kw in revised for kw in _CONDITION_KEYWORDS)
        and not any(kw in initial for kw in _CONDITION_KEYWORDS)
        for initial, revised in changed_pairs
    ) or (
        not any(kw in initial_question for kw in _CONDITION_KEYWORDS)
        and any(kw in revised_question for kw in _CONDITION_KEYWORDS)
    )

    has_new_observation = any(
        any(kw in revised for kw in _OBSERVATION_KEYWORDS)
        and not any(kw in initial for kw in _OBSERVATION_KEYWORDS)
        for initial, revised in changed_pairs
    ) or (
        not any(kw in initial_question for kw in _OBSERVATION_KEYWORDS)
        and any(kw in revised_question for kw in _OBSERVATION_KEYWORDS)
    )

    initial_len = len(initial_norm)
    revised_len = len(revised_norm)
    scope_narrowed = revised_len > initial_len or (
        revised_len >= initial_len and len(revised.split()) >= len(initial.split())
    )

    return QuestionComparison(
        is_identical=False,
        added_text=tuple(added_tokens),
        removed_text=tuple(removed_tokens),
        changed_text=tuple(changed_pairs),
        has_new_condition=has_new_condition,
        has_new_observation=has_new_observation,
        scope_narrowed=scope_narrowed,
    )


def _comparison_summary(comparison: QuestionComparison) -> str:
    parts: list[str] = []
    if comparison.added_text:
        parts.append("修改后的问题加入了新的内容")
    if comparison.removed_text:
        parts.append("修改稿删除了部分原有内容")
    if comparison.changed_text:
        parts.append("部分文字被改写")
    if comparison.has_new_condition:
        parts.append("加入了新的条件或比较对象")
    if comparison.has_new_observation:
        parts.append("加入了新的可观察结果")
    if not parts:
        parts.append("文字有调整，但整体结构基本保持不变")
    return "；".join(parts) + "。"


def _fallback_revision_analysis(
    initial: QuestionParseResult,
    revised: QuestionParseResult,
    comparison: QuestionComparison,
    *,
    fallback_reason: str = "",
) -> QuestionRevisionAnalysis:
    remaining = "还可以继续思考如何让问题更具体、更可验证。"
    if not comparison.has_new_condition and not comparison.has_new_observation:
        remaining = "可以尝试加入一个能够改变的条件或一个能够观察到的结果。"

    changes: list = []
    if comparison.has_new_condition:
        changes.append({
            "change_type": "added_condition",
            "evidence": "修改后的问题加入了条件或比较对象",
            "description": "新条件让问题更具体",
        })
    if comparison.has_new_observation:
        changes.append({
            "change_type": "added_observation",
            "evidence": "修改后的问题加入了可观察的结果",
            "description": "新观察目标让问题更可验证",
        })
    if not changes:
        changes.append({
            "change_type": "improved_expression",
            "evidence": "修改后的问题文字有所调整",
            "description": "文字表达有所改进",
        })

    return QuestionRevisionAnalysis(
        analysis_type="question_revision",
        is_answer_valid=True,
        detected_changes=(),
        improved_dimensions=("specificity",),
        change_summary=_comparison_summary(comparison),
        remaining_growth_point=remaining,
        novelty_note="common_but_valid",
        encouragement="你已经完成了一次从初稿到修改稿的认真调整。",
        training_completed=True,
        used_fallback=bool(fallback_reason),
        fallback_reason=fallback_reason,
    )


def analyze_initial_question(
    scenario: TrainingScenario,
    student_question: str,
    optional_concepts: Sequence[str] | str | None = None,
    optional_logic_chain: str = "",
    *,
    config: Settings | None = None,
    client: Any | None = None,
) -> QuestionInitialAnalysis:
    if not isinstance(student_question, str) or not student_question.strip():
        empty_parsed = parse_question("")
        return _fallback_initial_analysis(empty_parsed, scenario)

    try:
        parsed = _validate_and_parse_question(
            student_question,
            answer_name="科学问题",
        )
    except QuestionInputError as error:
        empty_parsed = parse_question(student_question)
        return _fallback_initial_analysis(
            empty_parsed, scenario,
            fallback_reason=str(error),
        )

    if parsed.is_empty:
        return _fallback_initial_analysis(parsed, scenario)

    current_config = config or get_settings()
    try:
        payload = _request_structured_json(
            system_prompt=QUESTION_INITIAL_SYSTEM_PROMPT,
            user_message=build_question_initial_user_message(
                scenario,
                parsed.raw_text,
                _parse_result_data(parsed),
                optional_concepts=_safe_optional_texts(optional_concepts),
                optional_logic_chain=optional_logic_chain,
            ),
            config=current_config,
            client=client,
        )
        analysis = QuestionInitialAnalysis.from_mapping(payload)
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


def analyze_revised_question(
    scenario: TrainingScenario,
    initial_question: str,
    previous_hint: str,
    revised_question: str,
    *,
    config: Settings | None = None,
    client: Any | None = None,
) -> QuestionRevisionAnalysis:
    initial_parsed = _validate_and_parse_question(
        initial_question,
        answer_name="初始问题",
    )
    revised_parsed = _validate_and_parse_question(
        revised_question,
        answer_name="修改后问题",
    )
    comparison = compare_questions(initial_question, revised_question)

    if comparison.is_identical:
        raise QuestionInputError(
            "修改后的问题与初始问题相同。请先补充、删减或调整内容，"
            "再提交修改。"
        )

    current_config = config or get_settings()
    try:
        payload = _request_structured_json(
            system_prompt=QUESTION_REVISION_SYSTEM_PROMPT,
            user_message=build_question_revision_user_message(
                scenario,
                initial_parsed.raw_text,
                _parse_result_data(initial_parsed),
                previous_hint,
                revised_parsed.raw_text,
                _parse_result_data(revised_parsed),
                comparison.to_prompt_data(),
            ),
            config=current_config,
            client=client,
        )
        analysis = QuestionRevisionAnalysis.from_mapping(payload)
    except ResponseValidationError:
        return _fallback_revision_analysis(
            initial_parsed,
            revised_parsed,
            comparison,
            fallback_reason=(
                "DeepSeek返回的结构化比较暂时不完整，"
                "已改用本地对比结果。"
            ),
        )
    except Exception as error:
        safe_error = to_safe_deepseek_error(error)
        return _fallback_revision_analysis(
            initial_parsed,
            revised_parsed,
            comparison,
            fallback_reason=str(safe_error),
        )

    return QuestionRevisionAnalysis(
        analysis_type="question_revision",
        is_answer_valid=analysis.is_answer_valid,
        detected_changes=analysis.detected_changes,
        improved_dimensions=analysis.improved_dimensions,
        change_summary=_comparison_summary(comparison),
        remaining_growth_point=analysis.remaining_growth_point,
        novelty_note=analysis.novelty_note,
        encouragement=analysis.encouragement,
        training_completed=True,
        fallback_reason="",
    )
