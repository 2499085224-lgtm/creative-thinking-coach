"""在本地解析学生输入的逻辑链，不执行其中的任何代码或标记。"""

from dataclasses import dataclass
import re
import unicodedata


MAX_LOGIC_CHAIN_CHARS = 2000
MAX_LOGIC_CHAIN_STEPS = 10
SUPPORTED_ARROWS = ("—>", "->", "=>", "→", "＞", ">", "⟶")

_SEPARATOR_PATTERN = re.compile(
    "("
    + "|".join(re.escape(arrow) for arrow in SUPPORTED_ARROWS)
    + r"|\n)"
)
_ARROW_PATTERN = re.compile(
    "|".join(re.escape(arrow) for arrow in SUPPORTED_ARROWS)
)
_NUMBERED_LINE_PATTERN = re.compile(
    r"^\s*(?:"
    r"(?P<plain>\d{1,2})(?:[.．](?!\d)|[、)])\s*"
    r"|[\(（](?P<parenthesized>\d{1,2})[\)）]\s*"
    r")"
)
_HTML_TAG_PATTERN = re.compile(r"</?[A-Za-z][^>\n]*>")
_UNSAFE_MARKUP_MARKERS = (
    "<script",
    "</script",
    "<iframe",
    "</iframe",
    "javascript:",
    "onerror=",
    "onload=",
)


class LogicChainParseError(ValueError):
    """逻辑链无法安全解析；异常消息可直接展示给普通用户。"""


@dataclass(frozen=True)
class LogicChainStep:
    """一个经过清理的逻辑链步骤，索引从 0 开始。"""

    index: int
    text: str


@dataclass(frozen=True)
class LogicChainLink:
    """两个相邻步骤之间的有向连接，索引从 0 开始。"""

    from_index: int
    to_index: int


@dataclass(frozen=True)
class LogicChainParseResult:
    """经过本地解析的步骤、相邻连接和需要学生检查的问题。"""

    raw: str
    steps: tuple[LogicChainStep, ...]
    links: tuple[LogicChainLink, ...]
    uses_explicit_arrows: bool
    warnings: tuple[str, ...]
    has_empty_steps: bool
    has_consecutive_arrows: bool
    duplicate_steps: tuple[str, ...]
    has_cycle: bool

    @property
    def step_count(self) -> int:
        """返回忽略空步骤后的实际步骤数。"""

        return len(self.steps)

    @property
    def link_count(self) -> int:
        """返回相邻步骤之间的连接数。"""

        return len(self.links)

    @property
    def step_texts(self) -> tuple[str, ...]:
        """返回纯文字步骤，供已有页面代码便捷使用。"""

        return tuple(step.text for step in self.steps)

    @property
    def raw_text(self) -> str:
        """兼容需要使用 ``raw_text`` 名称的调用方。"""

        return self.raw

    @property
    def has_explicit_arrows(self) -> bool:
        """返回原文是否使用了任一受支持的显式箭头。"""

        return self.uses_explicit_arrows

    @property
    def has_explicit_arrow(self) -> bool:
        """兼容使用单数属性名判断原文中是否存在显式箭头。"""

        return self.uses_explicit_arrows

    @property
    def explicit_arrow_count(self) -> int:
        """统计原文中的显式箭头分隔符数量，不把换行计入。"""

        return len(_ARROW_PATTERN.findall(self.raw))

    @property
    def has_duplicate_steps(self) -> bool:
        """返回是否检测到至少一个重复步骤。"""

        return bool(self.duplicate_steps)

    @property
    def possible_cycle(self) -> bool:
        """兼容页面使用的循环风险属性名。"""

        return self.has_cycle

    @property
    def parse_warnings(self) -> tuple[str, ...]:
        """兼容页面使用的解析警告属性名。"""

        return self.warnings

    @property
    def normalized_chain(self) -> str:
        """使用统一箭头生成便于页面展示的逻辑链。"""

        return " → ".join(self.step_texts)

    @property
    def is_valid(self) -> bool:
        """返回当前输入是否构成无已知结构问题的逻辑链。"""

        return (
            self.step_count >= 2
            and not self.has_empty_steps
            and not self.has_consecutive_arrows
            and not self.duplicate_steps
            and not self.has_cycle
        )

    @property
    def status(self) -> str:
        """返回供页面判断的简短状态。"""

        if not self.steps:
            return "empty"
        if self.is_valid:
            return "valid"
        return "warning"


def _comparison_key(step: str) -> str:
    """生成只用于重复判断的规范化文本，不改变页面展示内容。"""

    normalized = unicodedata.normalize("NFKC", step).casefold()
    return "".join(character for character in normalized if not character.isspace())


def _clean_step(raw_step: str) -> str:
    """去掉步骤两侧空白，并把内部连续空白压缩为一个空格。"""

    return " ".join(raw_step.strip().split())


def _strip_structural_line_numbers(text: str) -> str:
    """只移除连续编号行的结构编号，保留小数和普通正文数字。"""

    lines = text.split("\n")
    numbered_lines: list[tuple[int, re.Match[str]]] = []
    for index, line in enumerate(lines):
        if not line.strip():
            continue
        match = _NUMBERED_LINE_PATTERN.match(line)
        if match is None:
            return text
        numbered_lines.append((index, match))

    if len(numbered_lines) < 2:
        return text
    numbers = [
        int(match.group("plain") or match.group("parenthesized"))
        for _, match in numbered_lines
    ]
    expected_from_one = list(range(1, len(numbers) + 1))
    expected_from_zero = list(range(0, len(numbers)))
    if numbers not in (expected_from_one, expected_from_zero):
        return text

    cleaned_lines = list(lines)
    for index, match in numbered_lines:
        cleaned_lines[index] = cleaned_lines[index][match.end() :]
    return "\n".join(cleaned_lines)


def _contains_html_or_script(text: str) -> bool:
    """识别 HTML 或脚本样式输入；这里只检查文本，绝不执行。"""

    lowered = unicodedata.normalize("NFKC", text).casefold()
    return bool(_HTML_TAG_PATTERN.search(text)) or any(
        marker in lowered for marker in _UNSAFE_MARKUP_MARKERS
    )


def _find_duplicate_steps(
    steps: tuple[str, ...],
) -> tuple[tuple[str, ...], bool]:
    """返回重复步骤，并识别回到更早步骤形成的循环。"""

    first_positions: dict[str, int] = {}
    duplicates: list[str] = []
    duplicate_keys: set[str] = set()
    has_cycle = False

    for index, step in enumerate(steps):
        key = _comparison_key(step)
        first_position = first_positions.get(key)
        if first_position is None:
            first_positions[key] = index
            continue

        if key not in duplicate_keys:
            duplicates.append(steps[first_position])
            duplicate_keys.add(key)
        if index - first_position >= 2:
            has_cycle = True

    return tuple(duplicates), has_cycle


def parse_logic_chain(text: str) -> LogicChainParseResult:
    """解析箭头或换行分隔的逻辑链。

    空步骤、连续箭头、重复步骤和循环以警告状态返回；空输入、超长输入、
    步骤过多以及 HTML/脚本标记使用清晰异常阻止。输入始终只作为普通
    文本处理，本函数不会调用 ``eval``、``exec`` 或任何外部服务。
    """

    if not isinstance(text, str):
        raise LogicChainParseError("逻辑链必须是文本。")
    if len(text) > MAX_LOGIC_CHAIN_CHARS:
        raise LogicChainParseError(
            f"逻辑链最多可以输入{MAX_LOGIC_CHAIN_CHARS}个字符，请适当精简。"
        )

    cleaned_input = text.strip()
    if not cleaned_input:
        raise LogicChainParseError("请先输入逻辑链内容。")
    if _contains_html_or_script(cleaned_input):
        raise LogicChainParseError(
            "请使用普通文字输入逻辑链，不要包含HTML或脚本标签。"
        )

    normalized_newlines = cleaned_input.replace("\r\n", "\n").replace(
        "\r", "\n"
    )
    uses_explicit_arrows = bool(_ARROW_PATTERN.search(normalized_newlines))
    text_without_line_numbers = _strip_structural_line_numbers(
        normalized_newlines
    )
    split_parts = _SEPARATOR_PATTERN.split(text_without_line_numbers)
    raw_steps = split_parts[0::2]
    separators = split_parts[1::2]

    has_empty_steps = any(not raw_step.strip() for raw_step in raw_steps)
    has_consecutive_arrows = any(
        not raw_steps[index].strip()
        and separators[index - 1] != "\n"
        and separators[index] != "\n"
        for index in range(1, len(raw_steps) - 1)
    )

    step_texts = tuple(
        cleaned_step
        for raw_step in raw_steps
        if (cleaned_step := _clean_step(raw_step))
    )
    if len(step_texts) > MAX_LOGIC_CHAIN_STEPS:
        raise LogicChainParseError(
            f"逻辑链最多包含{MAX_LOGIC_CHAIN_STEPS}个步骤，请适当精简。"
        )

    duplicate_steps, has_cycle = _find_duplicate_steps(step_texts)
    warnings: list[str] = []
    if has_empty_steps:
        warnings.append("检测到空步骤，已自动忽略；请补充缺失的步骤内容。")
    if has_consecutive_arrows:
        warnings.append("检测到连续箭头，请在相邻箭头之间补充一个步骤。")
    if duplicate_steps:
        warnings.append(
            "检测到重复步骤："
            + "、".join(duplicate_steps)
            + "。请检查是否需要合并或调整。"
        )
    if has_cycle:
        warnings.append(
            "检测到可能的循环（例如 A→B→A），请检查前后关系是否合理。"
        )
    if len(step_texts) < 2:
        warnings.append("逻辑链至少需要两个非空步骤。")

    steps = tuple(
        LogicChainStep(index=index, text=step_text)
        for index, step_text in enumerate(step_texts)
    )
    links = tuple(
        LogicChainLink(from_index=index, to_index=index + 1)
        for index in range(max(0, len(steps) - 1))
    )
    return LogicChainParseResult(
        raw=text,
        steps=steps,
        links=links,
        uses_explicit_arrows=uses_explicit_arrows,
        warnings=tuple(warnings),
        has_empty_steps=has_empty_steps,
        has_consecutive_arrows=has_consecutive_arrows,
        duplicate_steps=duplicate_steps,
        has_cycle=has_cycle,
    )
