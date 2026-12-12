"""AI 辅助量化评分：对迁移后测的最终答案做独立的四维评分。

定位：研究者双评分之外的“第二双眼睛”。它不盲评，也不掩盖人工判断：
- 有 DeepSeek 密钥时调用模型，按量规逐维打分并给出理由（temperature=0，可追溯）；
- 没有密钥时退化为可解释的启发式评分，并在结果里明确标注 source="heuristic"，
  绝不让演示把启发式结果伪装成模型结果。

评分结果不直接落库：调用方拿到 `AiScoreResult` 后，由研究者确认再保存，
保证“AI 建议”与“人工最终分”在数据层始终是两条可区分的记录。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Mapping

from src.deepseek_client import create_client
from src.research.rubrics import TRANSFER_RUBRIC, TRANSFER_RUBRIC_ID, Rubric
from src.research.textstats import analyze_concepts

PROMPT_VERSION = "transfer-score-v1"
DIMENSIONS = ("concept_fluency", "concept_flexibility", "logic_chain", "question_quality")

_CONNECTORS = (
    "因为", "所以", "由于", "导致", "使得", "让", "如果", "先", "再", "然后",
    "最后", "于是", "从而", "最终", "首先", "接着", "之后",
)
_MECHANISM = ("氧化", "反应", "生成", "形成", "产生", "变成", "转化为", "结合", "分解")
_QUESTION_WORDS = ("为什么", "如何", "怎样", "哪些", "是否", "什么", "多少", "会不会", "怎样", "哪一")


class AiRubricError(ValueError):
    """AI 评分不可用或返回格式不合法。"""


@dataclass(frozen=True)
class AiScoreResult:
    rubric_id: str
    scores: dict[str, float]
    notes: dict[str, str] = field(default_factory=dict)
    confidence: float = 0.0
    source: str = "real"
    raw: str = ""
    error: str = ""

    def to_detail(self) -> dict[str, Any]:
        return {
            "prompt_version": PROMPT_VERSION,
            "source": self.source,
            "confidence": self.confidence,
            "notes": self.notes,
            "raw": self.raw[:8000],
        }


def _rubric_text(rubric: Rubric) -> str:
    lines = [f"量规：{rubric.name}（v{rubric.version}）"]
    for dim in rubric.dimensions:
        lines.append(f"- {dim.key}（{dim.name}，{dim.min_score:g}-{dim.max_score:g} 分）：{dim.description}")
        for anchor in dim.anchors:
            lines.append(f"  · {anchor.score:g} 分：{anchor.description}")
    return "\n".join(lines)


def build_messages(answer_text: str, rubric: Rubric = TRANSFER_RUBRIC) -> list[dict[str, str]]:
    system = (
        "你是中学科学探究任务的独立评分员。请严格按给定量规评分，不要迎合、不要补充学生没写的内容。"
        "只输出一个 JSON 对象，不要输出解释性文字或 Markdown 代码块。"
        'JSON 结构：{"dimension_scores": {"维度键": 整数分}, '
        '"dimension_reasons": {"维度键": "不超过 40 字的评分依据，引用学生原文关键词"}, '
        '"confidence": 0 到 1 的小数}。'
        "必须包含量规中的全部维度。分数必须是量规范围内可取的整数。"
    )
    user = (
        f"{_rubric_text(rubric)}\n\n"
        f"学生对新情境的最终作答：\n{answer_text.strip()[:4000]}\n\n"
        "请逐维评分并给出依据。"
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = re.sub(r"```(?:json)?", "", text or "").strip().strip("`").strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end <= start:
        raise AiRubricError("模型没有返回 JSON 评分结果。")
    try:
        data = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as error:
        raise AiRubricError(f"模型返回的评分 JSON 无法解析：{error}") from error
    if not isinstance(data, dict):
        raise AiRubricError("模型返回的评分结构不是对象。")
    return data


def parse_response(text: str, rubric: Rubric = TRANSFER_RUBRIC) -> AiScoreResult:
    data = _extract_json(text)
    raw_scores = data.get("dimension_scores")
    if not isinstance(raw_scores, Mapping):
        raise AiRubricError("评分 JSON 缺少 dimension_scores。")
    scores: dict[str, float] = {}
    for dim in rubric.dimensions:
        if dim.key not in raw_scores:
            raise AiRubricError(f"评分 JSON 缺少维度：{dim.key}。")
        value = raw_scores[dim.key]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise AiRubricError(f"维度 {dim.key} 的分数不是数字。")
        scores[dim.key] = float(value)
    try:
        rubric.validate_scores(scores)
    except ValueError as error:
        raise AiRubricError(str(error)) from error

    reasons = data.get("dimension_reasons")
    notes: dict[str, str] = {}
    if isinstance(reasons, Mapping):
        notes = {str(k): str(v)[:300] for k, v in reasons.items() if k in scores}
    confidence = data.get("confidence", 0.0)
    try:
        confidence = max(0.0, min(1.0, float(confidence)))
    except (TypeError, ValueError):
        confidence = 0.0
    return AiScoreResult(
        rubric_id=rubric.id,
        scores=scores,
        notes=notes,
        confidence=confidence,
        source="real",
        raw=text,
    )


def heuristic_scores(answer_text: str) -> AiScoreResult:
    """无模型时的透明启发式：只看概念覆盖、因果连接词与问句特征。"""

    text = (answer_text or "").strip()
    analysis = analyze_concepts(text)
    sentences = [s for s in re.split(r"[。！？!?；;\n]+", text) if s.strip()]
    connectors = sum(1 for word in _CONNECTORS if word in text)
    mechanism = any(word in text for word in _MECHANISM)
    has_question = "？" in text or "?" in text
    question_like = has_question or any(word in text for word in _QUESTION_WORDS)
    long_question = question_like and len(text) >= 12 and any(
        word in text for word in ("为什么", "如何", "怎样", "哪些", "是否", "会不会", "什么")
    )

    if mechanism and (connectors >= 2 or (connectors >= 1 and len(sentences) >= 3)):
        logic = 2.0
        logic_note = f"检测到 {connectors} 类因果连接词和机制词，按完整链处理。"
    elif len(sentences) >= 2 or connectors >= 1:
        logic = 1.0
        logic_note = "有因果推进，但机制说明或链条完整性不足。"
    else:
        logic = 0.0
        logic_note = "未识别到可读的因果链。"

    if has_question and long_question:
        question = 2.0
        question_note = "提出了明确问句，且包含可探究的追问词。"
    elif question_like:
        question = 1.0
        question_note = "有提问意图，但问题较笼统。"
    else:
        question = 0.0
        question_note = "没有提出问题。"

    scores = {
        "concept_fluency": float(analysis.fluency_score),
        "concept_flexibility": float(analysis.flexibility_score),
        "logic_chain": logic,
        "question_quality": question,
    }
    notes = {
        "concept_fluency": f"抽取到 {len(analysis.concepts)} 个概念：{'、'.join(analysis.concepts[:8])}",
        "concept_flexibility": f"覆盖 {analysis.category_count} 个类别。",
        "logic_chain": logic_note,
        "question_quality": question_note,
    }
    return AiScoreResult(
        rubric_id=TRANSFER_RUBRIC_ID,
        scores=scores,
        notes=notes,
        confidence=0.35,
        source="heuristic",
        raw="",
    )


class AiScorer:
    """真实模型或启发式评分器；构造失败时保留原因，调用时再报错。"""

    def __init__(
        self,
        client: Any | None = None,
        *,
        model: str = "deepseek-chat",
        source: str = "real",
        build_error: str = "",
    ) -> None:
        self.client = client
        self.model = model
        self.source = source if client is not None else "heuristic"
        self.build_error = build_error

    @classmethod
    def from_settings(cls, settings: Any) -> "AiScorer":
        api_key = getattr(settings, "api_key", "") or ""
        model = getattr(settings, "model", "") or "deepseek-chat"
        if not api_key:
            return cls(None, model=model, source="heuristic", build_error="未配置 DEEPSEEK_API_KEY，已使用启发式评分。")
        try:
            client = create_client(settings)
        except Exception as error:  # noqa: BLE001 - 评分器必须可构造
            return cls(None, model=model, source="heuristic", build_error=f"评分客户端初始化失败：{type(error).__name__}")
        return cls(client, model=model, source="real")

    def score(self, answer_text: str, rubric: Rubric = TRANSFER_RUBRIC) -> AiScoreResult:
        if self.source != "real" or self.client is None:
            return heuristic_scores(answer_text)
        messages = build_messages(answer_text, rubric)
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=0.0,
                max_tokens=900,
            )
            content = (response.choices[0].message.content or "").strip()
        except Exception as error:  # noqa: BLE001 - 统一转成可展示错误
            raise AiRubricError(f"AI 评分调用失败：{type(error).__name__}") from error
        return parse_response(content, rubric)


__all__ = [
    "PROMPT_VERSION",
    "DIMENSIONS",
    "AiRubricError",
    "AiScoreResult",
    "AiScorer",
    "build_messages",
    "parse_response",
    "heuristic_scores",
]