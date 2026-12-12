"""概念层面的文本统计：供 AI 辅助量化评分与研究者校对使用。

刻意保持简单、可解释、可测试：只做词表匹配与去重计数，不做语义猜测。
研究者可以在评分界面看到它抽取了哪些概念、归到了哪一类，再决定是否采纳。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from src.scaffold.detectors import extract_concepts

CATEGORY_LABELS = {
    "property": "性质/变化",
    "process": "过程",
    "condition": "条件",
    "cause": "原因/机制",
    "use": "用途/应用",
}

# 词表按“情境通用”设计：苹果褐变与铁生锈两个情境都能覆盖。
_LEXICON: dict[str, tuple[str, ...]] = {
    "property": (
        "颜色",
        "变色",
        "变黄",
        "变褐",
        "变黑",
        "变红",
        "生锈",
        "锈",
        "褐变",
        "表面",
        "粗糙",
        "掉色",
        "褪色",
        "气味",
        "口感",
        "腐烂",
        "变软",
    ),
    "process": (
        "切开",
        "接触空气",
        "氧化",
        "反应",
        "腐蚀",
        "蒸发",
        "凝固",
        "融化",
        "燃烧",
        "分解",
        "合成",
        "渗透",
        "扩散",
        "溶解",
        "吸水",
        "失水",
    ),
    "condition": (
        "空气",
        "氧气",
        "水分",
        "水",
        "温度",
        "湿度",
        "光照",
        "阳光",
        "盐",
        "酸",
        "碱",
        "金属",
        "离子",
        "时间",
        "压力",
        "催化剂",
    ),
    "cause": (
        "酶",
        "酶促",
        "多酚",
        "酚类",
        "氧化反应",
        "化学反应",
        "铁",
        "氧",
        "水合物",
        "腐蚀",
        "维生素",
        "细菌",
        "微生物",
    ),
    "use": (
        "保存",
        "保鲜",
        "食品",
        "加工",
        "防锈",
        "涂层",
        "油漆",
        "合金",
        "不锈钢",
        "抗氧化",
        "营养",
        "电池",
        "材料",
    ),
}


@dataclass(frozen=True)
class ConceptAnalysis:
    concepts: tuple[str, ...]
    categories: Mapping[str, tuple[str, ...]]
    category_count: int
    fluency_score: int
    flexibility_score: int

    def to_dict(self) -> dict[str, object]:
        return {
            "concepts": list(self.concepts),
            "categories": {k: list(v) for k, v in self.categories.items()},
            "category_count": self.category_count,
            "fluency_score": self.fluency_score,
            "flexibility_score": self.flexibility_score,
        }


def fluency_to_score(count: int) -> int:
    if count <= 0:
        return 0
    if count == 1:
        return 1
    if count == 2:
        return 2
    if count <= 4:
        return 3
    return 4


def flexibility_to_score(category_count: int) -> int:
    if category_count <= 0:
        return 0
    if category_count >= 4:
        return 4
    return category_count


def analyze_concepts(text: str) -> ConceptAnalysis:
    """抽取概念并按词表归类；同一概念最多归入一个主类别。"""

    extraction = extract_concepts(text)
    concepts = extraction.concepts
    categories: dict[str, list[str]] = {}
    unclassified: list[str] = []
    for concept in concepts:
        matched: list[str] = []
        for category, terms in _LEXICON.items():
            if any(term in concept or concept in term for term in terms):
                matched.append(category)
        if not matched:
            unclassified.append(concept)
            continue
        primary = matched[0]
        categories.setdefault(primary, []).append(concept)
    if unclassified:
        categories.setdefault("other", unclassified)

    # “其他”不计入灵活性类别，避免把无法归类的词当成多角度。
    counted = {k: v for k, v in categories.items() if k != "other"}
    category_count = len(counted)
    if not counted and unclassified:
        category_count = 1
    return ConceptAnalysis(
        concepts=concepts,
        categories={k: tuple(v) for k, v in categories.items()},
        category_count=category_count,
        fluency_score=fluency_to_score(len(concepts)),
        flexibility_score=flexibility_to_score(category_count),
    )


__all__ = [
    "CATEGORY_LABELS",
    "ConceptAnalysis",
    "analyze_concepts",
    "fluency_to_score",
    "flexibility_to_score",
]