"""AI 辅助量化评分：独立于人工双评，结果写入 ai_scores。

设计约束（对应开发文档「AI 辅助评分」）：
- 只读取学生最终答案文本，不读取人工分，避免锚定；
- 输出必须逐维度可用 JSON 解析，越界结果拒绝；
- 每次调用记录模型名、提示版本、延迟和原始理由，供复核；
- 未配置 API 密钥时拒绝真实评分；演示评分必须显式开启且标注 mock。
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Any

from .rubrics import Rubric
from .store import ResearchStore
from .textstats import analyze_concepts

AI_SCORING_PROMPT_VERSION = "ai-score-v1"
AI_RATER_ID = "ai-scorer-1"


class AIScoringError(RuntimeError):
    """AI 评分不可用或输出不合法。"""


@dataclass(frozen=True)
class ParsedScore:
    dimension: str
    score: float
    reason: str


# --------------------------------------------------------------------------- #
# 提示
# --------------------------------------------------------------------------- #
def build_scoring_messages(
    rubric: Rubric,
    answer_text: str,
    *,
    scenario: str = "",
) -> list[dict[str, str]]:
    """构造评分提示。

    评分者必须看不到组别、姓名与历史分数；这里只放入任务情境和答案。
    """

    dimension_lines = []
    for dimension in rubric.dimensions:
        anchors = "；".join(
            f"{anchor.score:g}={anchor.label}"
            for anchor in dimension.anchors
        )
        scale = f"{dimension.min_score:g}–{dimension.max_score:g}"
        dimension_lines.append(
            f"- {dimension.key}（{dimension.name}，{scale} 分）：{dimension.description}"
            + (f"。锚点：{anchors}" if anchors else "")
        )
    system = (
        "你是一名独立的教育研究评分员。请严格依据量规给学生的回答打分，"
        "不要猜测学生属于哪一组，不要因为文采或长度给同情分。"
        "只输出一个 JSON 对象，不要输出其他文字。"
        "JSON 形如 {\"scores\": [{\"dimension\": \"概念流畅性\", \"score\": 3, \"reason\": \"...\"}]}，"
        "reason 不超过 60 字，必须引用答案中的具体内容。"
    )
    user = (
        (f"任务情境：{scenario}\n\n" if scenario else "")
        + "评分量规：\n"
        + "\n".join(dimension_lines)
        + "\n\n学生回答：\n"
        + answer_text.strip()
        + "\n\n请给出每个维度的整数分和简短理由。"
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


# --------------------------------------------------------------------------- #
# 解析
# --------------------------------------------------------------------------- #
def parse_scores(payload: str, rubric: Rubric) -> list[ParsedScore]:
    """解析模型输出并校验范围；任何不合法结果整体拒绝。"""

    text = (payload or "").strip()
    if not text:
        raise AIScoringError("评分结果为空。")
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise AIScoringError("评分结果不是合法 JSON。") from exc

    items = data.get("scores") if isinstance(data, dict) else None
    if not isinstance(items, list) or not items:
        raise AIScoringError("评分结果缺少 scores 列表。")

    by_key = {dimension.key: dimension for dimension in rubric.dimensions}
    parsed: dict[str, ParsedScore] = {}
    for item in items:
        if not isinstance(item, dict):
            raise AIScoringError("scores 中存在非对象条目。")
        key = str(item.get("dimension", "")).strip()
        dimension = by_key.get(key)
        if dimension is None:
            # 允许模型用维度名称而不是 key
            dimension = next(
                (d for d in rubric.dimensions if d.name == key), None
            )
        if dimension is None:
            raise AIScoringError(f"未知评分维度：{key}")
        raw = item.get("score")
        try:
            value = float(raw)
        except (TypeError, ValueError) as exc:
            raise AIScoringError(f"维度 {key} 的分数不是数字。") from exc
        if not (dimension.min_score <= value <= dimension.max_score):
            raise AIScoringError(f"维度 {key} 的分数 {value} 超出范围。")
        if dimension.integer_only and value != int(value):
            raise AIScoringError(f"维度 {key} 只接受整数分。")
        reason = str(item.get("reason", "")).strip()
        if not reason:
            raise AIScoringError(f"维度 {key} 缺少理由。")
        parsed[dimension.key] = ParsedScore(
            dimension=dimension.key,
            score=value,
            reason=reason[:200],
        )

    missing = [key for key in by_key if key not in parsed]
    if missing:
        raise AIScoringError(f"缺少维度评分：{', '.join(missing)}")
    return [parsed[key] for key in by_key]


# --------------------------------------------------------------------------- #
# 评分
# --------------------------------------------------------------------------- #
def heuristic_scores(answer_text: str, rubric: Rubric) -> list[ParsedScore]:
    """无模型时的确定性规则评分，只用于课堂演示，不能进入正式研究数据。"""

    text = (answer_text or "").strip()
    concept_analysis = analyze_concepts(text)
    sentences = [s for s in re.split(r"[。！？!?；;\n]+", text) if s.strip()]
    question_count = len(re.findall(r"[？?]", text))
    chain_terms = ("因为", "所以", "导致", "使得", "然后", "如果", "首先", "其次", "从而")
    chain_count = sum(1 for term in chain_terms if term in text)
    mechanism_terms = ("酶", "氧化", "反应", "铁", "氧气", "水分", "温度", "电子", "离子")

    def _logic() -> int:
        steps = len(sentences) + chain_count
        if steps < 3:
            return 0
        if any(term in text for term in mechanism_terms) and chain_count >= 1:
            return 2
        return 1

    def _question() -> int:
        if question_count == 0:
            return 0
        if any(term in text for term in ("比较", "不同", "变量", "条件下", "影响", "关系")):
            return 2
        return 1

    rules = {
        "concept_fluency": lambda: concept_analysis.fluency_score,
        "concept_flexibility": lambda: concept_analysis.flexibility_score,
        "logic_chain": _logic,
        "question_quality": _question,
    }
    results: list[ParsedScore] = []
    for dimension in rubric.dimensions:
        value = rules.get(dimension.key, lambda: int(dimension.min_score))()
        value = max(dimension.min_score, min(dimension.max_score, float(value)))
        results.append(
            ParsedScore(
                dimension=dimension.key,
                score=value,
                reason="规则评分（演示用），不进入正式数据。",
            )
        )
    return results


def _extract_json(content: str) -> str:
    text = content.strip()
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return text
    return text[start : end + 1]


def score_run_with_ai(
    store: ResearchStore,
    run_id: str,
    *,
    rubric_id: str = "transfer_v1",
    client: Any | None = None,
    allow_mock: bool = False,
    rater_id: str = AI_RATER_ID,
) -> list:
    """对单次运行做 AI 评分并落库；返回 ScoreItem 列表。"""

    run = store.get_run(run_id)
    if run.status != "completed":
        raise AIScoringError("只能给已完成的运行评分。")
    response = store.latest_response(run_id, "final_answer")
    answer = response.answer_text if response else ""
    if len(answer.strip()) < 5:
        raise AIScoringError("答案过短，无法评分。")
    rubric = store.get_rubric(rubric_id)

    if allow_mock:
        scores = heuristic_scores(answer, rubric)
        started = time.perf_counter()
        items = store.save_scores(
            run_id,
            rubric,
            {item.dimension: item.score for item in scores},
            rater_type="ai",
            rater_id=rater_id,
            blind_group="mock",
            detail={
                "model": "rule-based-mock",
                "prompt_version": AI_SCORING_PROMPT_VERSION,
                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                "reasons": {item.dimension: item.reason for item in scores},
            },
        )
        return items

    if client is None:
        from ..config import get_settings
        from ..deepseek_client import create_client

        settings = get_settings()
        if not settings.api_key:
            raise AIScoringError("未配置 API 密钥，无法进行 AI 评分。")
        client = create_client(settings)

    messages = build_scoring_messages(rubric, answer, scenario=run.scenario_title)
    started = time.perf_counter()
    response = client.chat.completions.create(
        model=getattr(client, "model", None) or "deepseek-chat",
        messages=messages,
        temperature=0.0,
        max_tokens=800,
        response_format={"type": "json_object"},
    )
    latency = round((time.perf_counter() - started) * 1000, 2)
    content = response.choices[0].message.content or ""
    scores = parse_scores(_extract_json(content), rubric)
    items = store.save_scores(
        run_id,
        rubric,
        {item.dimension: item.score for item in scores},
        rater_type="ai",
        rater_id=rater_id,
        blind_group="ai",
        detail={
            "model": getattr(client, "model", "deepseek-chat"),
            "prompt_version": AI_SCORING_PROMPT_VERSION,
            "latency_ms": latency,
            "reasons": {item.dimension: item.reason for item in scores},
            "raw": content[:4000],
        },
    )
    return items


__all__ = [
    "AI_RATER_ID",
    "AI_SCORING_PROMPT_VERSION",
    "AIScoringError",
    "ParsedScore",
    "build_scoring_messages",
    "heuristic_scores",
    "parse_scores",
    "score_run_with_ai",
]