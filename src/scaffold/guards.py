"""反馈文案与模型输出的安全守卫。

守卫负责三件事：
1. 引用必须来自学生原文（防止模型编造学生没写过的内容）；
2. 不泄露完整逻辑链、最终问题、可抄写答案或提示等级编码；
3. 长度、问句数量、箭头数量符合“最低必要帮助”的形式约束。

守卫失败时由服务层回退到模板文案，并把失败原因写入过程日志。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MAX_FEEDBACK_CHARS = 320
MIN_FEEDBACK_CHARS = 16
MAX_FOCUS_CHARS = 60
MIN_FOCUS_CHARS = 4
MAX_QUESTION_CHARS = 80
MIN_QUESTION_CHARS = 8
MAX_ARROWS = 2
MAX_QUOTE_CHARS = 120

_WHITESPACE_RE = re.compile(r"\s+")
_CODE_LEAK_RE = re.compile(r"D[123]\s*[-—－]\s*[123]")

_BANNED_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"正确答案|标准答案|参考答案|唯一答案|正确答案是"), "contains_reference_answer"),
    (re.compile(r"答案(如下|是)"), "answer_disclosure"),
    (re.compile(r"你应该写|你应该说|建议你写|可以直接写|照抄|抄下来|把答案"), "direct_answer_instruction"),
    (re.compile(r"至少\s*\d+\s*个|要写\s*\d+\s*个|写出\s*\d+\s*个"), "quantity_hint"),
    (re.compile(r"(完整|整条|全部)(的)?(逻辑链|因果链|链条)"), "full_chain_claim"),
    (re.compile(r"这就是你(要|应该)的答案"), "answer_claim"),
    (re.compile(r"你的答案(是|应该)"), "answer_claim"),
)


@dataclass(frozen=True)
class GuardResult:
    ok: bool
    reason: str = ""
    cleaned: str = ""


def squash(text: str) -> str:
    """去掉所有空白，用于引用比对（不改变字符本身）。"""

    return _WHITESPACE_RE.sub("", text or "")


def quote_in_text(quote: str, source_text: str) -> bool:
    """判断引用是否真实出现在学生原文中。"""

    cleaned_quote = squash(quote)
    if len(cleaned_quote) < 2:
        return False
    return cleaned_quote in squash(source_text)


def contains_banned(text: str) -> str:
    for pattern, reason in _BANNED_PATTERNS:
        if pattern.search(text):
            return reason
    if _CODE_LEAK_RE.search(text):
        return "code_leak"
    return ""


def count_arrows(text: str) -> int:
    return text.count("→") + text.count("->") + text.count("⇒")


def _length(text: str) -> int:
    return len(squash(text))


def validate_focus(text: str) -> GuardResult:
    cleaned = (text or "").strip()
    length = _length(cleaned)
    if not cleaned:
        return GuardResult(False, "empty")
    if length < MIN_FOCUS_CHARS:
        return GuardResult(False, "too_short")
    if length > MAX_FOCUS_CHARS:
        return GuardResult(False, "too_long")
    if "？" in cleaned or "?" in cleaned:
        return GuardResult(False, "focus_must_not_ask_question")
    if count_arrows(cleaned) > 0:
        return GuardResult(False, "focus_contains_chain")
    banned = contains_banned(cleaned)
    if banned:
        return GuardResult(False, banned)
    return GuardResult(True, cleaned=cleaned)


def validate_question(text: str) -> GuardResult:
    cleaned = (text or "").strip()
    length = _length(cleaned)
    if not cleaned:
        return GuardResult(False, "empty")
    if length < MIN_QUESTION_CHARS:
        return GuardResult(False, "too_short")
    if length > MAX_QUESTION_CHARS:
        return GuardResult(False, "too_long")
    if cleaned.count("？") + cleaned.count("?") != 1:
        return GuardResult(False, "question_mark_count")
    if not cleaned.endswith(("？", "?")):
        return GuardResult(False, "question_must_end_with_mark")
    if count_arrows(cleaned) > 0:
        return GuardResult(False, "question_contains_chain")
    banned = contains_banned(cleaned)
    if banned:
        return GuardResult(False, banned)
    return GuardResult(True, cleaned=cleaned)


def validate_feedback_text(
    text: str,
    *,
    evidence: tuple[str, ...] = (),
    require_evidence: bool = False,
) -> GuardResult:
    """校验最终展示给学生的完整反馈文案。"""

    cleaned = (text or "").strip()
    length = _length(cleaned)
    if not cleaned:
        return GuardResult(False, "empty")
    if length < MIN_FEEDBACK_CHARS:
        return GuardResult(False, "too_short")
    if length > MAX_FEEDBACK_CHARS:
        return GuardResult(False, "too_long")
    question_marks = cleaned.count("？") + cleaned.count("?")
    if question_marks > 2:
        return GuardResult(False, "too_many_questions")
    if count_arrows(cleaned) > MAX_ARROWS:
        return GuardResult(False, "too_many_arrows")
    banned = contains_banned(cleaned)
    if banned:
        return GuardResult(False, banned)
    if require_evidence and evidence:
        if not any(quote_in_text(item, cleaned) or quote_in_text(item, text) for item in evidence):
            return GuardResult(False, "missing_student_evidence")
    return GuardResult(True, cleaned=cleaned)


def truncate(text: str, limit: int = 120) -> str:
    value = (text or "").strip()
    if len(value) <= limit:
        return value
    return value[: limit - 1] + "…"


__all__ = [
    "GuardResult",
    "squash",
    "quote_in_text",
    "contains_banned",
    "count_arrows",
    "validate_focus",
    "validate_question",
    "validate_feedback_text",
    "truncate",
]