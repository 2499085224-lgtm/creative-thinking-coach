"""研究分析：描述统计、前后测增益、组间比较与 AI-人工一致性。

刻意不引入 scipy：样本量小、指标固定，用闭式公式即可；
t 检验使用正则化不完全 Beta 函数计算双侧 p 值，逻辑可审查、无隐藏依赖。
所有函数只读数据库，不修改研究数据。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Iterable, Mapping, Sequence

from src.research.rubrics import TRANSFER_RUBRIC_ID
from src.research.store import ResearchStore

GROUPS = ("experiment", "control")


# --------------------------------------------------------------------------- #
# 基础统计
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Descriptives:
    n: int
    mean: float
    sd: float
    minimum: float
    maximum: float

    def to_dict(self) -> dict[str, float | int]:
        return {
            "n": self.n,
            "mean": round(self.mean, 4),
            "sd": round(self.sd, 4),
            "min": round(self.minimum, 4),
            "max": round(self.maximum, 4),
        }


def describe(values: Iterable[float]) -> Descriptives:
    data = [float(v) for v in values]
    n = len(data)
    if n == 0:
        return Descriptives(0, 0.0, 0.0, 0.0, 0.0)
    mean = sum(data) / n
    variance = sum((v - mean) ** 2 for v in data) / (n - 1) if n > 1 else 0.0
    return Descriptives(n, mean, math.sqrt(variance), min(data), max(data))


def _ln_beta(a: float, b: float) -> float:
    return math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b)


def _betacf(a: float, b: float, x: float) -> float:
    """不完全 Beta 函数的连分式（Numerical Recipes 6.4）。"""

    tiny = 1e-30
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < tiny:
        d = tiny
    d = 1.0 / d
    h = d
    for m in range(1, 200):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-12:
            break
    return h


def _betainc(a: float, b: float, x: float) -> float:
    """正则化不完全 Beta I_x(a,b)。"""

    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    front = math.exp(a * math.log(x) + b * math.log(1.0 - x) - _ln_beta(a, b))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def t_two_sided_p(t: float, df: float) -> float:
    """双侧 t 检验 p 值；df 必须为正。"""

    if df <= 0:
        return 1.0
    return _betainc(df / 2.0, 0.5, df / (df + t * t))


# --------------------------------------------------------------------------- #
# 分数收集
# --------------------------------------------------------------------------- #
def _human_final(scores: Sequence, arbitrations: Sequence, dimension: str) -> float | None:
    """人工最终分：仲裁分优先，其次两名评分者均分；没有人工分返回 None。"""

    for item in arbitrations:
        if item.dimension == dimension:
            return float(item.final_score)
    values = [
        float(score.score)
        for score in scores
        if score.dimension == dimension and score.rater_type == "human"
    ]
    return sum(values) / len(values) if values else None


def run_final_scores(store: ResearchStore, run_id: str) -> dict[str, float]:
    scores = store.scores_for_run(run_id)
    arbitrations = store.arbitrations_for(run_id)
    dimensions = {score.dimension for score in scores}
    result: dict[str, float] = {}
    for dimension in sorted(dimensions):
        value = _human_final(scores, arbitrations, dimension)
        if value is not None:
            result[dimension] = value
    return result


def collect_phase_scores(
    store: ResearchStore,
    study_id: str,
    phase: str,
    *,
    rubric_id: str = TRANSFER_RUBRIC_ID,
) -> dict[str, dict[str, object]]:
    """返回 {participant_code: {"group": ..., "run_id": ..., "scores": {...}}}。"""

    collected: dict[str, dict[str, object]] = {}
    for summary in store.list_runs(study_id, phase=phase, limit=None):
        if summary.run.status != "completed":
            continue
        scores = store.scores_for_run(summary.run.id)
        if not any(score.rubric_id == rubric_id for score in scores):
            continue
        dimensions = {
            score.dimension
            for score in scores
            if score.rubric_id == rubric_id
        }
        final = run_final_scores(store, summary.run.id)
        collected[summary.participant_code] = {
            "group": summary.run.group_name,
            "run_id": summary.run.id,
            "scores": {key: final[key] for key in dimensions if key in final},
        }
    return collected


# --------------------------------------------------------------------------- #
# 报告
# --------------------------------------------------------------------------- #
def group_descriptives(
    store: ResearchStore,
    study_id: str,
    phase: str,
    *,
    dimensions: Sequence[str],
    rubric_id: str = TRANSFER_RUBRIC_ID,
) -> dict[str, dict[str, dict[str, float | int]]]:
    data = collect_phase_scores(store, study_id, phase, rubric_id=rubric_id)
    report: dict[str, dict[str, dict[str, float | int]]] = {group: {} for group in GROUPS}
    for group in GROUPS:
        rows = [item for item in data.values() if item["group"] == group]
        for dimension in dimensions:
            values = [
                float(item["scores"][dimension])
                for item in rows
                if dimension in item["scores"]  # type: ignore[operator]
            ]
            report[group][dimension] = describe(values).to_dict()
    return report


def paired_gains(
    store: ResearchStore,
    study_id: str,
    *,
    rubric_id: str = TRANSFER_RUBRIC_ID,
) -> dict[str, dict[str, float]]:
    """同一参与者的后测 − 前测增益；只有两阶段都有分的维度才计入。"""

    pre = collect_phase_scores(store, study_id, "pretest", rubric_id=rubric_id)
    post = collect_phase_scores(store, study_id, "posttest", rubric_id=rubric_id)
    gains: dict[str, dict[str, float]] = {}
    for code, post_item in post.items():
        pre_item = pre.get(code)
        if pre_item is None:
            continue
        row: dict[str, float] = {}
        for dimension, value in post_item["scores"].items():  # type: ignore[union-attr]
            if dimension in pre_item["scores"]:  # type: ignore[operator]
                row[dimension] = float(value) - float(pre_item["scores"][dimension])  # type: ignore[index]
        if row:
            row["group"] = pre_item["group"]  # type: ignore[assignment]
            gains[code] = row
    return gains


def paired_test(values: Sequence[float]) -> dict[str, float | int | None]:
    diffs = [float(v) for v in values]
    n = len(diffs)
    if n < 2:
        return {"n": n, "mean_diff": None, "sd_diff": None, "t": None, "df": n - 1, "p": None}
    mean = sum(diffs) / n
    sd = math.sqrt(sum((v - mean) ** 2 for v in diffs) / (n - 1))
    if sd == 0:
        return {"n": n, "mean_diff": mean, "sd_diff": 0.0, "t": None, "df": n - 1, "p": None}
    t = mean / (sd / math.sqrt(n))
    return {
        "n": n,
        "mean_diff": round(mean, 4),
        "sd_diff": round(sd, 4),
        "t": round(t, 4),
        "df": n - 1,
        "p": round(t_two_sided_p(t, n - 1), 4),
    }


def group_gain_tests(
    store: ResearchStore,
    study_id: str,
    *,
    dimensions: Sequence[str],
    rubric_id: str = TRANSFER_RUBRIC_ID,
) -> dict[str, dict[str, dict[str, float | int | None]]]:
    gains = paired_gains(store, study_id, rubric_id=rubric_id)
    report: dict[str, dict[str, dict[str, float | int | None]]] = {group: {} for group in GROUPS}
    for group in GROUPS:
        for dimension in dimensions:
            values = [
                row[dimension]
                for row in gains.values()
                if row.get("group") == group and dimension in row
            ]
            report[group][dimension] = paired_test(values)
    return report


def _hedges_g(a: Sequence[float], b: Sequence[float]) -> float | None:
    if len(a) < 2 or len(b) < 2:
        return None
    mean_a, mean_b = sum(a) / len(a), sum(b) / len(b)
    var_a = sum((v - mean_a) ** 2 for v in a) / (len(a) - 1)
    var_b = sum((v - mean_b) ** 2 for v in b) / (len(b) - 1)
    pooled = ((len(a) - 1) * var_a + (len(b) - 1) * var_b) / (len(a) + len(b) - 2)
    if pooled <= 0:
        return None
    d = (mean_a - mean_b) / math.sqrt(pooled)
    correction = 1 - 3 / (4 * (len(a) + len(b)) - 9)
    return d * correction


def independent_test(a: Sequence[float], b: Sequence[float]) -> dict[str, float | int | None]:
    """Welch t 检验 + Hedges' g（实验组 a vs 对照组 b）。"""

    n_a, n_b = len(a), len(b)
    if n_a < 2 or n_b < 2:
        return {"n_a": n_a, "n_b": n_b, "t": None, "df": None, "p": None, "hedges_g": None}
    mean_a, mean_b = sum(a) / n_a, sum(b) / n_b
    var_a = sum((v - mean_a) ** 2 for v in a) / (n_a - 1)
    var_b = sum((v - mean_b) ** 2 for v in b) / (n_b - 1)
    se = math.sqrt(var_a / n_a + var_b / n_b)
    if se == 0:
        return {
            "n_a": n_a,
            "n_b": n_b,
            "mean_diff": round(mean_a - mean_b, 4),
            "t": None,
            "df": None,
            "p": None,
            "hedges_g": _hedges_g(a, b),
        }
    t = (mean_a - mean_b) / se
    df = (var_a / n_a + var_b / n_b) ** 2 / (
        (var_a / n_a) ** 2 / (n_a - 1) + (var_b / n_b) ** 2 / (n_b - 1)
    )
    return {
        "n_a": n_a,
        "n_b": n_b,
        "mean_a": round(mean_a, 4),
        "mean_b": round(mean_b, 4),
        "mean_diff": round(mean_a - mean_b, 4),
        "t": round(t, 4),
        "df": round(df, 4),
        "p": round(t_two_sided_p(t, df), 4),
        "hedges_g": round(_hedges_g(a, b), 4) if _hedges_g(a, b) is not None else None,
    }


def between_group_tests(
    store: ResearchStore,
    study_id: str,
    phase: str,
    *,
    dimensions: Sequence[str],
    rubric_id: str = TRANSFER_RUBRIC_ID,
) -> dict[str, dict[str, float | int | None]]:
    data = collect_phase_scores(store, study_id, phase, rubric_id=rubric_id)
    report: dict[str, dict[str, float | int | None]] = {}
    for dimension in dimensions:
        a = [
            float(item["scores"][dimension])
            for item in data.values()
            if item["group"] == "experiment" and dimension in item["scores"]  # type: ignore[operator]
        ]
        b = [
            float(item["scores"][dimension])
            for item in data.values()
            if item["group"] == "control" and dimension in item["scores"]  # type: ignore[operator]
        ]
        report[dimension] = independent_test(a, b)
    return report


def _pearson(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    n = len(xs)
    if n < 2:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx == 0 or syy == 0:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return sxy / math.sqrt(sxx * syy)


def ai_human_agreement(
    store: ResearchStore,
    study_id: str,
    *,
    phase: str = "posttest",
    rubric_id: str = TRANSFER_RUBRIC_ID,
    dimensions: Sequence[str],
) -> dict[str, dict[str, float | int | None]]:
    """每个维度：人类最终分 vs AI 独立分的平均差、平均绝对差、Pearson r、±1 内比例。"""

    report: dict[str, dict[str, float | int | None]] = {}
    for dimension in dimensions:
        human: list[float] = []
        ai: list[float] = []
        diffs: list[float] = []
        for summary in store.list_runs(study_id, phase=phase, limit=None):
            if summary.run.status != "completed":
                continue
            scores = [s for s in store.scores_for_run(summary.run.id) if s.rubric_id == rubric_id]
            h = _human_final(scores, store.arbitrations_for(summary.run.id), dimension)
            a_values = [
                float(s.score)
                for s in scores
                if s.dimension == dimension and s.rater_type == "ai"
            ]
            if h is None or not a_values:
                continue
            a_mean = sum(a_values) / len(a_values)
            human.append(h)
            ai.append(a_mean)
            diffs.append(a_mean - h)
        n = len(diffs)
        if n == 0:
            report[dimension] = {"n": 0, "mean_diff": None, "mean_abs_diff": None, "pearson_r": None, "within_one": None}
            continue
        report[dimension] = {
            "n": n,
            "mean_diff": round(sum(diffs) / n, 4),
            "mean_abs_diff": round(sum(abs(d) for d in diffs) / n, 4),
            "pearson_r": round(_pearson(human, ai), 4) if _pearson(human, ai) is not None else None,
            "within_one": round(sum(1 for d in diffs if abs(d) <= 1.0) / n, 4),
        }
    return report


def score_matrix(
    store: ResearchStore,
    study_id: str,
    phase: str,
    *,
    dimensions: Sequence[str],
    rubric_id: str = TRANSFER_RUBRIC_ID,
) -> list[dict[str, object]]:
    """研究展示用的逐人分数表（组别 + 各维度最终分）。"""

    data = collect_phase_scores(store, study_id, phase, rubric_id=rubric_id)
    rows: list[dict[str, object]] = []
    for code in sorted(data):
        item = data[code]
        row: dict[str, object] = {"participant_code": code, "group": item["group"]}
        for dimension in dimensions:
            row[dimension] = item["scores"].get(dimension)  # type: ignore[union-attr]
        rows.append(row)
    return rows


__all__ = [
    "Descriptives",
    "describe",
    "t_two_sided_p",
    "run_final_scores",
    "collect_phase_scores",
    "group_descriptives",
    "paired_gains",
    "paired_test",
    "group_gain_tests",
    "independent_test",
    "between_group_tests",
    "ai_human_agreement",
    "score_matrix",
]
