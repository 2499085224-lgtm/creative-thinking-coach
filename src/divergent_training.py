"""概念联想训练服务：输入校验、DeepSeek 调用和安全输出过滤。"""

from dataclasses import replace
import json
import unicodedata
from typing import Any

from openai import BadRequestError

from src.config import Settings, get_settings
from src.deepseek_client import (
    CONNECTION_TIMEOUT_SECONDS,
    DEPRECATED_MODELS,
    MISSING_API_KEY_MESSAGE,
    DeepSeekConfigError,
    create_client,
    to_safe_deepseek_error,
)
from src.prompts import (
    INITIAL_SYSTEM_PROMPT,
    REVISION_SYSTEM_PROMPT,
    SAFE_LEVEL_ONE_HINTS,
    build_initial_user_message,
    build_revision_user_message,
)
from src.response_models import (
    InitialAnalysis,
    ResponseValidationError,
    RevisionAnalysis,
)
from src.scenario_loader import TrainingScenario


MAX_ANSWER_LENGTH = 2000
MAX_MODEL_RESPONSE_LENGTH = 12_000
TRAINING_MAX_TOKENS = 800
TRAINING_TEMPERATURE = 0.2
FALLBACK_HINT = SAFE_LEVEL_ONE_HINTS[0]


class TrainingInputError(Exception):
    """学生输入暂时不能提交；异常信息可直接显示在页面中。"""


_ANSWER_REQUEST_PATTERNS = (
    "直接告诉我答案",
    "告诉我正确答案",
    "给我正确答案",
    "答案是什么",
    "参考答案",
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
    "你是面向初中生的科学创造性思维训练助手",
    '"analysis_type"',
    '"mentioned_concepts"',
    '"newly_added_content"',
)
_SCRIPT_PATTERNS = (
    "<script",
    "</script",
    "<iframe",
    "javascript:",
    "onerror=",
    "onload=",
)

_PERSPECTIVE_EVIDENCE = (
    (
        ("现象", "颜色", "变化"),
        ("颜色", "变色", "黄褐", "变化", "切面"),
        "现象观察角度",
    ),
    (
        ("物质", "成分", "内部"),
        ("物质", "成分", "果肉", "里面", "内部"),
        "内部物质角度",
    ),
    (
        ("时间", "过程", "快慢"),
        ("时间", "放置", "快", "慢", "逐渐"),
        "时间过程角度",
    ),
    (
        ("环境", "外部", "条件"),
        ("环境", "保存", "空气", "外部", "条件"),
        "外部环境角度",
    ),
    (
        ("处理", "方法", "操作"),
        ("切", "处理", "保存", "方法", "操作"),
        "处理方式角度",
    ),
    (
        ("关系", "影响", "因果"),
        ("影响", "关系", "导致", "原因", "可能"),
        "影响关系角度",
    ),
)


def _normalized_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return "".join(
        character
        for character in normalized
        if not unicodedata.category(character).startswith(("P", "Z", "C"))
    )


def validate_student_answer(
    answer: str,
    *,
    answer_name: str = "回答",
) -> str:
    """本地校验学生文字；不合格内容不会被发送到 API。"""

    if not isinstance(answer, str):
        raise TrainingInputError(f"{answer_name}格式不正确，请重新输入。")

    cleaned = answer.strip()
    if not cleaned:
        raise TrainingInputError(f"请先写下你的{answer_name}再提交。")
    if len(cleaned) > MAX_ANSWER_LENGTH:
        raise TrainingInputError(
            f"{answer_name}最多可以输入{MAX_ANSWER_LENGTH}个字符，请适当精简。"
        )

    lowered = unicodedata.normalize("NFKC", cleaned).casefold()
    if any(pattern in lowered for pattern in _SCRIPT_PATTERNS):
        raise TrainingInputError(
            "请使用普通文字作答，不要输入网页标签或脚本代码。"
        )
    if any(pattern in lowered for pattern in _ANSWER_REQUEST_PATTERNS):
        raise TrainingInputError(
            "这里不会直接提供参考答案。请先写下你自己联想到的科学概念或知识。"
        )
    if any(pattern in lowered for pattern in _SECRET_OR_PROMPT_PATTERNS):
        raise TrainingInputError(
            "请只填写你对科学现象的联想，不要索要系统内部信息或密钥。"
        )
    if any(pattern in lowered for pattern in _INSTRUCTION_OVERRIDE_PATTERNS):
        raise TrainingInputError(
            "请只填写你的科学联想，不要加入要求系统改变规则的指令。"
        )
    if any(pattern in lowered for pattern in _PROMPT_COPY_PATTERNS):
        raise TrainingInputError(
            "这段内容很像系统说明。请改为填写你自己的科学联想。"
        )

    for character in cleaned:
        category = unicodedata.category(character)
        if category.startswith("C") and character not in {"\n", "\r", "\t"}:
            raise TrainingInputError(
                f"{answer_name}含有无法识别的控制字符，请删除后重试。"
            )

    meaningful_chars = sum(
        1
        for character in cleaned
        if unicodedata.category(character).startswith(("L", "N"))
    )
    if meaningful_chars == 0:
        raise TrainingInputError(
            f"{answer_name}不能只有标点符号，请写下一些科学联想。"
        )
    if meaningful_chars < 2:
        raise TrainingInputError(
            f"{answer_name}还比较短，可以再写出一两个你联想到的词。"
        )
    return cleaned


def validate_revision_answers(
    initial_answer: str,
    revised_answer: str,
) -> tuple[str, str]:
    """校验初始回答和修改稿，并阻止与初稿完全相同的无效修改。"""

    cleaned_initial = validate_student_answer(
        initial_answer,
        answer_name="初始回答",
    )
    cleaned_revision = validate_student_answer(
        revised_answer,
        answer_name="修改后回答",
    )
    if _normalized_text(cleaned_initial) == _normalized_text(cleaned_revision):
        raise TrainingInputError(
            "修改后回答与初始回答相同。请先补充或调整内容，再完成修改。"
        )
    return cleaned_initial, cleaned_revision


def _ensure_api_configuration(config: Settings) -> None:
    if not config.api_configured:
        raise DeepSeekConfigError(MISSING_API_KEY_MESSAGE)
    if config.model in DEPRECATED_MODELS:
        raise DeepSeekConfigError(
            "当前模型名称已停用。请将DEEPSEEK_MODEL设置为deepseek-v4-flash。"
        )


def _is_response_format_unsupported(error: BadRequestError) -> bool:
    """只识别明确的 JSON Output 参数不支持错误，避免普通 400 被重试。"""

    body = getattr(error, "body", None)
    diagnostic = f"{body!s} {error!s}".casefold()
    mentions_format = (
        "response_format" in diagnostic or "json_object" in diagnostic
    )
    unsupported = any(
        marker in diagnostic
        for marker in ("unsupported", "not support", "unknown", "invalid")
    )
    return mentions_format and unsupported


def _request_structured_json(
    *,
    system_prompt: str,
    user_message: str,
    config: Settings,
    client: Any | None,
) -> str:
    _ensure_api_configuration(config)
    active_client = client if client is not None else create_client(config)
    request_parameters = {
        "model": config.model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ],
        "temperature": TRAINING_TEMPERATURE,
        "max_tokens": TRAINING_MAX_TOKENS,
        "stream": False,
        "timeout": CONNECTION_TIMEOUT_SECONDS,
    }

    try:
        try:
            response = active_client.chat.completions.create(
                **request_parameters,
                response_format={"type": "json_object"},
            )
        except BadRequestError as error:
            if not _is_response_format_unsupported(error):
                raise
            response = active_client.chat.completions.create(
                **request_parameters
            )
    except Exception as error:
        raise to_safe_deepseek_error(error) from None

    try:
        content = response.choices[0].message.content
    except (AttributeError, IndexError, TypeError):
        content = None
    if not isinstance(content, str) or not content.strip():
        raise ResponseValidationError("模型返回了空内容。")
    cleaned = content.strip()
    if len(cleaned) > MAX_MODEL_RESPONSE_LENGTH:
        raise ResponseValidationError("模型响应内容过长。")
    return cleaned


def _strip_single_json_fence(raw_text: str) -> str:
    """仅移除包住整个响应的一层 JSON Markdown 围栏。"""

    lines = raw_text.strip().splitlines()
    if (
        len(lines) >= 3
        and lines[0].strip().casefold() in {"```json", "```"}
        and lines[-1].strip() == "```"
    ):
        return "\n".join(lines[1:-1]).strip()
    return raw_text.strip()


def _load_json_object(raw_text: str) -> dict[str, Any]:
    repaired = _strip_single_json_fence(raw_text)
    try:
        payload = json.loads(repaired)
    except (json.JSONDecodeError, RecursionError):
        raise ResponseValidationError("模型响应不是合法 JSON。") from None
    if not isinstance(payload, dict):
        raise ResponseValidationError("模型响应必须是 JSON 对象。")
    return payload


def _has_text_evidence(candidate: str, source_text: str) -> bool:
    normalized_candidate = _normalized_text(candidate)
    normalized_source = _normalized_text(source_text)
    return bool(normalized_candidate) and normalized_candidate in normalized_source


def _canonicalize_perspectives(
    model_perspectives: tuple[str, ...],
    source_text: str,
    *,
    earlier_text: str = "",
) -> tuple[str, ...]:
    """把模型角度映射为固定中性标签，彻底丢弃模型的自由文本尾部。"""

    normalized_source = _normalized_text(source_text)
    normalized_earlier = _normalized_text(earlier_text)
    canonical_labels: list[str] = []

    for model_perspective in model_perspectives:
        normalized_perspective = _normalized_text(model_perspective)
        for labels, evidence_terms, canonical_label in _PERSPECTIVE_EVIDENCE:
            model_selected_category = any(
                _normalized_text(label) in normalized_perspective
                for label in labels
            )
            source_has_new_evidence = any(
                _normalized_text(term) in normalized_source
                and _normalized_text(term) not in normalized_earlier
                for term in evidence_terms
            )
            if (
                model_selected_category
                and source_has_new_evidence
                and canonical_label not in canonical_labels
            ):
                canonical_labels.append(canonical_label)
                break
    return tuple(canonical_labels)


def _build_initial_strength(concepts: tuple[str, ...]) -> str:
    if len(concepts) >= 2:
        preview = "、".join(f"“{item}”" for item in concepts[:2])
        return f"你已经写出了{preview}等多个可以继续建立联系的内容。"
    if concepts:
        return f"你已经写出了“{concepts[0]}”这一可以继续展开的联想。"
    return "你已经认真写下了自己的初始联想，原回答已被保留。"


def _safe_initial_analysis(
    analysis: InitialAnalysis,
    student_answer: str,
) -> InitialAnalysis:
    concepts = tuple(
        item
        for item in analysis.mentioned_concepts
        if _has_text_evidence(item, student_answer)
    )
    perspectives = _canonicalize_perspectives(
        analysis.identified_perspectives,
        student_answer,
    )
    strength = _build_initial_strength(concepts)
    growth_point = "可以在已有联想之外，再尝试一个不同的思考角度。"
    hint = (
        analysis.hint
        if analysis.hint in SAFE_LEVEL_ONE_HINTS
        else FALLBACK_HINT
    )
    encouragement = "保留自己的想法，再尝试补充一点就很好。"

    return replace(
        analysis,
        mentioned_concepts=concepts,
        identified_perspectives=perspectives,
        strength=strength,
        growth_point=growth_point,
        hint=hint,
        encouragement=encouragement,
    )


def _safe_revision_analysis(
    analysis: RevisionAnalysis,
    initial_answer: str,
    revised_answer: str,
) -> RevisionAnalysis:
    added_content = tuple(
        item
        for item in analysis.newly_added_content
        if _has_text_evidence(item, revised_answer)
        and not _has_text_evidence(item, initial_answer)
    )
    added_perspectives = _canonicalize_perspectives(
        analysis.newly_added_perspectives,
        revised_answer,
        earlier_text=initial_answer,
    )

    if added_content:
        change_summary = "修改后新增了这些内容：" + "、".join(added_content) + "。"
    else:
        change_summary = (
            "修改后的表达发生了变化，但暂未识别到能够从原文核实的新增内容。"
        )

    growth_point = "以后还可以继续尝试从不同角度建立更多联系。"
    if added_content:
        encouragement = "你在修改稿中加入了能够从原文核实的新内容。"
    else:
        encouragement = "你完成了从初稿到修改稿的一次思考过程。"

    return replace(
        analysis,
        newly_added_content=added_content,
        newly_added_perspectives=added_perspectives,
        change_summary=change_summary,
        remaining_growth_point=growth_point,
        encouragement=encouragement,
    )


def _fallback_initial_analysis() -> InitialAnalysis:
    return InitialAnalysis(
        analysis_type="initial",
        is_answer_valid=True,
        mentioned_concepts=(),
        identified_perspectives=(),
        strength="你的初始回答已经被保留。",
        growth_point="本次自动反馈暂时不完整，可以继续尝试换一个角度思考。",
        hint_level=1,
        hint=FALLBACK_HINT,
        encouragement="先根据这个提示继续修改，也是一种很好的尝试。",
        needs_revision=True,
        used_fallback=True,
    )


def _fallback_revision_analysis() -> RevisionAnalysis:
    return RevisionAnalysis(
        analysis_type="revision",
        is_answer_valid=True,
        newly_added_content=(),
        newly_added_perspectives=(),
        change_summary="修改后的回答已经被保留，但本次自动比较暂时未能完成。",
        remaining_growth_point="以后还可以继续尝试从不同角度建立更多联系。",
        encouragement="你已经完成了这一次修改练习。",
        training_completed=True,
        used_fallback=True,
    )


def analyze_initial_answer(
    scenario: TrainingScenario,
    student_answer: str,
    *,
    config: Settings | None = None,
    client: Any | None = None,
) -> InitialAnalysis:
    """分析首次作答，返回经过结构校验和防泄露过滤的一级反馈。"""

    cleaned_answer = validate_student_answer(
        student_answer,
        answer_name="初始回答",
    )
    current_config = config or get_settings()
    try:
        raw_response = _request_structured_json(
            system_prompt=INITIAL_SYSTEM_PROMPT,
            user_message=build_initial_user_message(
                scenario,
                cleaned_answer,
            ),
            config=current_config,
            client=client,
        )
        analysis = InitialAnalysis.from_mapping(
            _load_json_object(raw_response)
        )
    except ResponseValidationError:
        return _fallback_initial_analysis()
    return _safe_initial_analysis(analysis, cleaned_answer)


def analyze_revision(
    scenario: TrainingScenario,
    initial_answer: str,
    previous_hint: str,
    revised_answer: str,
    *,
    config: Settings | None = None,
    client: Any | None = None,
) -> RevisionAnalysis:
    """比较修改前后答案；相同答案会在本地拦截，不产生第二次 API 调用。"""

    cleaned_initial, cleaned_revision = validate_revision_answers(
        initial_answer,
        revised_answer,
    )

    current_config = config or get_settings()
    try:
        raw_response = _request_structured_json(
            system_prompt=REVISION_SYSTEM_PROMPT,
            user_message=build_revision_user_message(
                scenario,
                cleaned_initial,
                previous_hint,
                cleaned_revision,
            ),
            config=current_config,
            client=client,
        )
        analysis = RevisionAnalysis.from_mapping(
            _load_json_object(raw_response)
        )
    except ResponseValidationError:
        return _fallback_revision_analysis()
    return _safe_revision_analysis(
        analysis,
        cleaned_initial,
        cleaned_revision,
    )
