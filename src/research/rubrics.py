"""评分量规定义。

两个量规对应研究文档：
- 迁移后测：概念流畅性 / 概念灵活性 / 逻辑链结构 / 问题质量；
- 过程评分：困难识别与回应 / 修改质量 / 支架独立性。
量规版本化保存，评分时按 version 追溯，不随后续修改而变化。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

TRANSFER_RUBRIC_ID = "transfer_v1"
PROCESS_RUBRIC_ID = "process_v1"


@dataclass(frozen=True)
class Anchor:
    score: float
    label: str
    description: str


@dataclass(frozen=True)
class Dimension:
    key: str
    name: str
    min_score: float
    max_score: float
    description: str
    anchors: tuple[Anchor, ...] = ()
    integer_only: bool = True


@dataclass(frozen=True)
class Rubric:
    id: str
    name: str
    version: str
    scope: str
    dimensions: tuple[Dimension, ...]

    def dimension(self, key: str) -> Dimension:
        for item in self.dimensions:
            if item.key == key:
                return item
        raise KeyError(f"未知评分维度：{key}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "version": self.version,
            "scope": self.scope,
            "dimensions": [
                {
                    "key": d.key,
                    "name": d.name,
                    "min": d.min_score,
                    "max": d.max_score,
                    "integer_only": d.integer_only,
                    "description": d.description,
                    "anchors": [
                        {"score": a.score, "label": a.label, "description": a.description}
                        for a in d.anchors
                    ],
                }
                for d in self.dimensions
            ],
        }

    def validate_scores(self, scores: Mapping[str, float]) -> None:
        allowed = {d.key for d in self.dimensions}
        unknown = set(scores) - allowed
        if unknown:
            raise ValueError(f"量规未定义这些维度：{', '.join(sorted(unknown))}")
        if not scores:
            raise ValueError("至少需要一个维度的分数。")
        for key, value in scores.items():
            dim = self.dimension(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"维度 {key} 的分数必须是数字。")
            if dim.integer_only and float(value) != int(value):
                raise ValueError(f"维度 {key} 只允许整数分。")
            if value < dim.min_score or value > dim.max_score:
                raise ValueError(
                    f"维度 {key} 的分数应在 {dim.min_score:g}-{dim.max_score:g} 之间。"
                )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Rubric":
        dims = []
        for item in data.get("dimensions", []):
            anchors = tuple(
                Anchor(
                    score=float(a.get("score", 0)),
                    label=str(a.get("label", "")),
                    description=str(a.get("description", "")),
                )
                for a in item.get("anchors", [])
            )
            dims.append(
                Dimension(
                    key=str(item["key"]),
                    name=str(item.get("name", item["key"])),
                    min_score=float(item.get("min", 0)),
                    max_score=float(item.get("max", 2)),
                    description=str(item.get("description", "")),
                    anchors=anchors,
                    integer_only=bool(item.get("integer_only", True)),
                )
            )
        return cls(
            id=str(data["id"]),
            name=str(data.get("name", data["id"])),
            version=str(data.get("version", "1.0")),
            scope=str(data.get("scope", "transfer")),
            dimensions=tuple(dims),
        )


TRANSFER_RUBRIC = Rubric(
    id=TRANSFER_RUBRIC_ID,
    name="迁移后测评分量规",
    version="1.0",
    scope="transfer",
    dimensions=(
        Dimension(
            key="concept_fluency",
            name="概念流畅性",
            min_score=0,
            max_score=4,
            description=(
                "围绕新情境写出多少个科学相关概念（去重，同一概念的近义说法只算一个；"
                "日常感受词不计）。0=没有，1=1个，2=2个，3=3-4个，4=5个及以上。"
            ),
            anchors=(
                Anchor(0, "无", "没有可识别的科学概念。"),
                Anchor(1, "极少", "只有 1 个可识别的科学概念。"),
                Anchor(2, "偏少", "有 2 个可识别的科学概念。"),
                Anchor(3, "达标", "有 3-4 个可识别的科学概念。"),
                Anchor(4, "丰富", "有 5 个及以上可识别的科学概念。"),
            ),
        ),
        Dimension(
            key="concept_flexibility",
            name="概念灵活性",
            min_score=0,
            max_score=4,
            description=(
                "概念覆盖的类别数（性质、过程、条件、原因、用途/应用等不同角度）。"
                "0=没有，1=1类，2=2类，3=3类，4=4类及以上。"
            ),
            anchors=(
                Anchor(0, "无", "没有可归类的概念。"),
                Anchor(1, "单一", "所有概念只落在 1 个类别。"),
                Anchor(2, "有限", "概念落在 2 个类别。"),
                Anchor(3, "较多", "概念落在 3 个类别。"),
                Anchor(4, "多角度", "概念落在 4 个及以上类别。"),
            ),
        ),
        Dimension(
            key="logic_chain",
            name="逻辑链结构",
            min_score=0,
            max_score=2,
            description=(
                "因果链是否完整、机制是否说清。0=只有现象或少于 3 步；"
                "1=有 3 步及以上但缺少关键机制或存在跳跃；2=链条完整且中间机制清楚。"
            ),
            anchors=(
                Anchor(0, "不完整", "只描述现象，或链条少于 3 步。"),
                Anchor(1, "部分完整", "有 3 步及以上，但缺少中间机制或存在跳跃。"),
                Anchor(2, "完整", "链条完整，关键中间机制说明清楚。"),
            ),
        ),
        Dimension(
            key="question_quality",
            name="问题质量",
            min_score=0,
            max_score=2,
            description=(
                "问题是否明确、可探究、与机制相关。0=不是问题或只是复述；"
                "1=能提出与情境相关的问题但较笼统；2=问题具体、可探究，指向变量或机制。"
            ),
            anchors=(
                Anchor(0, "无", "没有提出问题，或只是复述原文。"),
                Anchor(1, "一般", "提出了相关问题，但较笼统、难以直接探究。"),
                Anchor(2, "优质", "问题具体、可探究，指向关键变量或机制。"),
            ),
        ),
    ),
)

PROCESS_RUBRIC = Rubric(
    id=PROCESS_RUBRIC_ID,
    name="过程评分量规",
    version="1.0",
    scope="training",
    dimensions=(
        Dimension(
            key="difficulty_engagement",
            name="困难回应",
            min_score=0,
            max_score=2,
            description=(
                "面对支架提示后的回应质量。0=没有实质回应；1=有回应但仍停留在原处；"
                "2=针对被指出的困难做出了有效推进。"
            ),
            anchors=(
                Anchor(0, "未回应", "没有实质回应，或直接放弃。"),
                Anchor(1, "部分回应", "有回应，但仍停留在原来的表达。"),
                Anchor(2, "有效推进", "针对被指出的困难做出了有效推进。"),
            ),
        ),
        Dimension(
            key="revision_quality",
            name="修改质量",
            min_score=0,
            max_score=2,
            description=(
                "修改是否真正解决困难。0=没有修改；1=只做表面补充；"
                "2=修改后困难消失或明显减轻。"
            ),
            anchors=(
                Anchor(0, "未修改", "没有修改，或修改与困难无关。"),
                Anchor(1, "表面修改", "只补充了个别词句，困难仍在。"),
                Anchor(2, "实质修改", "困难消失或明显减轻。"),
            ),
        ),
        Dimension(
            key="hint_independence",
            name="支架独立性",
            min_score=0,
            max_score=2,
            description=(
                "是否需要更高层级支架。0=需要第 3 级仍未解决；1=用第 2 级后解决；"
                "2=第 1 级或独立解决。"
            ),
            anchors=(
                Anchor(0, "高依赖", "需要第 3 级支架仍未解决。"),
                Anchor(1, "中等依赖", "使用第 2 级支架后解决。"),
                Anchor(2, "低依赖", "第 1 级支架或独立解决。"),
            ),
        ),
    ),
)

DEFAULT_RUBRICS: tuple[Rubric, ...] = (TRANSFER_RUBRIC, PROCESS_RUBRIC)


def parse_dimensions_json(raw: str) -> dict[str, Any]:
    """把 rubric_versions.dimensions_json 还原成 Rubric。"""

    data = json.loads(raw or "{}")
    return data


def rubric_from_row(row: Any) -> Rubric:
    return Rubric.from_dict(parse_dimensions_json(row["dimensions_json"]))


def rubrics_for_scope(scope: str) -> Sequence[Rubric]:
    return tuple(r for r in DEFAULT_RUBRICS if r.scope == scope)


__all__ = [
    "TRANSFER_RUBRIC_ID",
    "PROCESS_RUBRIC_ID",
    "Anchor",
    "Dimension",
    "Rubric",
    "TRANSFER_RUBRIC",
    "PROCESS_RUBRIC",
    "DEFAULT_RUBRICS",
    "rubric_from_row",
    "rubrics_for_scope",
]