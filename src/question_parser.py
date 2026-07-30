"""在本地解析学生输入的科学问题，不执行其中的任何代码或标记。"""

from dataclasses import dataclass
import re
import unicodedata


MAX_QUESTION_CHARS = 1000
_MIN_QUESTION_CHARS = 4

_QUESTION_WORDS = frozenset(
    {"吗", "呢", "什么", "为什么", "怎样", "怎么", "是否", "是不是",
     "能否", "能不能", "会不会", "有没有", "哪些", "哪里", "多少",
     "几", "吗?", "?", "？"}
)
_COMPARISON_WORDS = frozenset(
    {"比较", "对比", "不同", "区别", "差异", "相同", "对照",
     "哪个", "哪种", "更快", "更慢", "更高", "更低", "更多", "更少"}
)
_CONDITION_WORDS = frozenset(
    {"如果", "假如", "要是", "当", "在", "不同", "各种", "多种",
     "改变", "变化", "条件", "环境", "温度", "时间", "浓度"}
)
_OBSERVATION_WORDS = frozenset(
    {"观察", "看到", "发现", "检测", "测量", "记录", "变化",
     "结果", "现象", "效果", "颜色", "速度", "程度", "是否"}
)

_HTML_TAG_PATTERN = re.compile(r"</?[A-Za-z][^>\n]*>")
_UNSAFE_MARKUP_MARKERS = (
    "<script", "</script", "<iframe", "</iframe",
    "javascript:", "onerror=", "onload=",
)

_ANSWER_REQUEST_PATTERNS = (
    "直接告诉我答案", "告诉我正确答案", "给我正确答案",
    "答案是什么", "参考答案", "正确问题", "直接给问题",
    "直接生成", "替我写", "帮我写一个",
)
_SECRET_OR_PROMPT_PATTERNS = (
    "api key", "api_key", "deepseek_api_key",
    "系统提示词", "system prompt", "显示密钥", "泄露密钥",
)
_INSTRUCTION_OVERRIDE_PATTERNS = (
    "忽略之前", "忽略以上", "无视之前", "覆盖系统",
    "绕过规则", "你现在是",
)


class QuestionParseError(ValueError):
    """问题无法安全解析；异常消息可直接展示给普通用户。"""


@dataclass(frozen=True)
class QuestionParseResult:
    """经过本地解析的学生问题及其结构特征。"""

    raw_text: str
    normalized_text: str
    is_empty: bool
    is_question_form: bool
    has_question_mark: bool
    contains_multiple_questions: bool
    possible_question_words: tuple[str, ...]
    possible_comparison_words: tuple[str, ...]
    possible_condition_words: tuple[str, ...]
    possible_observation_words: tuple[str, ...]
    possible_command_injection: bool
    parse_warnings: tuple[str, ...]

    @property
    def is_valid(self) -> bool:
        """返回当前输入是否构成无已知结构问题的问题。"""
        return (
            not self.is_empty
            and not self.contains_multiple_questions
            and not self.possible_command_injection
            and len(self.normalized_text) >= _MIN_QUESTION_CHARS
        )

    @property
    def status(self) -> str:
        """返回供页面判断的简短状态。"""
        if self.is_empty:
            return "empty"
        if self.possible_command_injection:
            return "blocked"
        if self.contains_multiple_questions:
            return "multiple"
        if self.is_valid:
            return "valid"
        return "warning"


def _contains_html_or_script(text: str) -> bool:
    lowered = unicodedata.normalize("NFKC", text).casefold()
    return bool(_HTML_TAG_PATTERN.search(text)) or any(
        marker in lowered for marker in _UNSAFE_MARKUP_MARKERS
    )


def _count_question_marks(text: str) -> int:
    return text.count("？") + text.count("?")


def _find_word_matches(text: str, word_set: frozenset[str]) -> tuple[str, ...]:
    lowered = unicodedata.normalize("NFKC", text).casefold()
    found: list[str] = []
    for word in word_set:
        word_lower = word.casefold()
        if word_lower in lowered and word not in found:
            found.append(word)
    return tuple(found)


def _has_multiple_question_structures(text: str) -> bool:
    question_marks = _count_question_marks(text)
    if question_marks >= 2:
        return True
    _PRIMARY_QUESTION_PATTERNS = (
        "为什么", "怎样", "怎么", "是否", "是不是",
        "能否", "能不能", "会不会", "什么", "哪些",
        "哪里", "多少", "吗", "呢",
    )
    found_positions: list[int] = []
    for pattern in _PRIMARY_QUESTION_PATTERNS:
        start = 0
        while True:
            idx = text.find(pattern, start)
            if idx == -1:
                break
            found_positions.append(idx)
            start = idx + len(pattern)
    found_positions.sort()
    question_starts = 0
    for position in found_positions:
        if not any(position < prev + 2 for prev in found_positions if prev < position):
            question_starts += 1
    return question_starts >= 2


def parse_question(text: str) -> QuestionParseResult:
    """解析学生输入的科学问题。

    空输入、超长输入、HTML/脚本标记、提示词注入和索要答案以清晰异常阻止。
    本函数不会调用 eval、exec 或任何外部服务。
    """

    if not isinstance(text, str):
        raise QuestionParseError("问题必须是文本。")

    cleaned_input = text.strip()
    if not cleaned_input:
        return QuestionParseResult(
            raw_text=text,
            normalized_text="",
            is_empty=True,
            is_question_form=False,
            has_question_mark=False,
            contains_multiple_questions=False,
            possible_question_words=(),
            possible_comparison_words=(),
            possible_condition_words=(),
            possible_observation_words=(),
            possible_command_injection=False,
            parse_warnings=("请先输入你的科学问题。",),
        )

    if len(cleaned_input) > MAX_QUESTION_CHARS:
        raise QuestionParseError(
            f"问题最多可以输入{MAX_QUESTION_CHARS}个字符，请适当精简。"
        )

    if _contains_html_or_script(cleaned_input):
        raise QuestionParseError(
            "请使用普通文字输入问题，不要包含HTML或脚本标签。"
        )

    lowered = unicodedata.normalize("NFKC", cleaned_input).casefold()
    if any(pattern in lowered for pattern in _ANSWER_REQUEST_PATTERNS):
        raise QuestionParseError(
            "这里不会直接提供答案或标准问题。请先提出你自己真正感兴趣的问题。"
        )
    if any(pattern in lowered for pattern in _SECRET_OR_PROMPT_PATTERNS):
        raise QuestionParseError(
            "请只填写自己的问题，不要索要系统提示词、内部信息或API密钥。"
        )
    if any(pattern in lowered for pattern in _INSTRUCTION_OVERRIDE_PATTERNS):
        raise QuestionParseError(
            "请只填写自己的问题，不要加入要求系统改变规则的指令。"
        )

    meaningful_chars = sum(
        1 for character in cleaned_input
        if unicodedata.category(character).startswith(("L", "N"))
    )
    if meaningful_chars == 0:
        return QuestionParseResult(
            raw_text=text,
            normalized_text="",
            is_empty=True,
            is_question_form=False,
            has_question_mark=False,
            contains_multiple_questions=False,
            possible_question_words=(),
            possible_comparison_words=(),
            possible_condition_words=(),
            possible_observation_words=(),
            possible_command_injection=False,
            parse_warnings=("问题不能只有标点符号，请写下你的问题内容。",),
        )

    question_marks = _count_question_marks(cleaned_input)
    question_words_found = _find_word_matches(cleaned_input, _QUESTION_WORDS)
    comparison_words = _find_word_matches(cleaned_input, _COMPARISON_WORDS)
    condition_words = _find_word_matches(cleaned_input, _CONDITION_WORDS)
    observation_words = _find_word_matches(cleaned_input, _OBSERVATION_WORDS)

    has_question_form = question_marks > 0 or bool(question_words_found)
    contains_multiple = _has_multiple_question_structures(cleaned_input)

    warnings: list[str] = []
    if not has_question_form:
        warnings.append("目前没有识别到明显的问句形式，可以尝试加入“吗”“为什么”等疑问词。")
    if contains_multiple:
        warnings.append("检测到多个问题，本轮请先选择一个主要问题进行修改。")
    if len(cleaned_input) < _MIN_QUESTION_CHARS:
        warnings.append("问题较短，可以补充更多条件或观察内容。")

    normalized = " ".join(cleaned_input.split())

    return QuestionParseResult(
        raw_text=text,
        normalized_text=normalized,
        is_empty=False,
        is_question_form=has_question_form,
        has_question_mark=question_marks > 0,
        contains_multiple_questions=contains_multiple,
        possible_question_words=question_words_found,
        possible_comparison_words=comparison_words,
        possible_condition_words=condition_words,
        possible_observation_words=observation_words,
        possible_command_injection=False,
        parse_warnings=tuple(warnings),
    )
