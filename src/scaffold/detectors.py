"""本地可解释的思维困难检测器。

检测器只做“结构性、可复现”的判断，用于三类目的：
1. 在无网络、演示或离线研究中提供确定性反馈（模板兜底）；
2. 为模型诊断提供交叉校验与证据补充；
3. 把“检测依据”写入过程日志，方便研究者复核。

检测器的结论不是评分，也不会直接展示给研究者作为能力判断。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from src.scaffold.difficulties import difficulty
from src.scaffold.guards import truncate

# ---------------------------------------------------------------------------
# 概念联想
# ---------------------------------------------------------------------------

_ITEM_SPLIT_RE = re.compile(r"[，,、；;。\n\r\s]+")
_LEADING_MARK_RE = re.compile(
    r"^\s*(?:[（(]?\d{1,2}[)）.、]\s*|[①-⑳]\s*|[-*•·]\s*|第[一二三四五六七八九十]+[、.]?\s*)"
)
_TRIM_CHARS = " \t　\"'“”‘’《》<>：:！!？?…—-"
_SINGLE_CHAR_SCIENCE_TERMS = frozenset({"酶", "酸", "碱", "盐", "力", "电", "光", "热", "气", "水"})

# 日常描述词：只表示生活感受、外观或价值判断，不构成科学概念。
EVERYDAY_TERMS: tuple[str, ...] = (
    "漂亮",
    "好看",
    "美丽",
    "可爱",
    "好吃",
    "难吃",
    "好闻",
    "难闻",
    "奇怪",
    "有趣",
    "好玩",
    "可怕",
    "干净",
    "脏",
    "新鲜",
    "旧",
    "蓝天",
    "白云",
    "风景",
    "石头",
    "太阳",
    "月亮",
    "妈妈",
    "老师",
    "同学",
    "家里",
    "冰箱",
    "菜刀",
    "刀子",
    "盘子",
    "桌子",
    "苹果",
    "果肉",
    "果皮",
    "颜色",
    "变色",
    "变黑",
    "变黄",
    "变干",
    "变软",
    "变硬",
    "放久了",
    "过一会儿",
    "很好吃",
    "很重要",
    "应该",
    "有用",
)

# 课标学习内容类别（用于灵活性与视角单一的启发式判断）。
THEME_KEYWORDS: dict[str, tuple[str, ...]] = {
    "物质特性与功能": (
        "氧化",
        "还原",
        "化学变化",
        "化学反应",
        "物质",
        "性质",
        "成分",
        "酚",
        "多酚",
        "酶促",
        "褐变",
        "腐蚀",
        "锈",
        "铁锈",
        "酸碱",
        "ph",
        "酸",
        "碱",
        "盐",
    ),
    "微观粒子": ("分子", "原子", "离子", "粒子", "微观", "电子", "结构", "微粒"),
    "溶解与析出": ("溶解", "溶解度", "溶液", "溶剂", "溶质", "析出", "结晶", "饱和", "浓度"),
    "力与运动": ("力", "运动", "速度", "加速度", "摩擦", "重力", "压强", "压力", "质量"),
    "光与声": ("光", "光照", "反射", "折射", "声音", "声波", "紫外线", "红外线", "颜色变化"),
    "生命系统": ("细胞", "酶", "蛋白质", "呼吸", "光合", "植物", "动物", "微生物", "细菌", "霉菌", "真菌", "生命"),
    "生物与环境": ("环境", "生态", "湿度", "水分", "空气", "氧气", "二氧化碳", "温度", "气候", "季节"),
    "天气气候": ("天气", "气温", "降雨", "风", "云", "气候", "季节"),
    "地球圈层": ("地球", "岩石", "土壤", "大气", "地壳", "矿物"),
    "水循环": ("蒸发", "凝结", "水循环", "降水", "水蒸气", "液化"),
    "能源": ("能量", "能源", "热量", "吸热", "放热", "燃烧", "电能"),
    "物态变化": ("熔化", "凝固", "汽化", "液化", "升华", "凝华", "状态变化", "物态"),
}

_SCIENCE_TERMS: tuple[str, ...] = tuple(
    sorted({term for terms in THEME_KEYWORDS.values() for term in terms}, key=len, reverse=True)
)

_PROSE_MARKERS = ("因为", "所以", "但是", "如果", "然后", "而且", "虽然", "因此")
_SYNONYM_GROUPS: tuple[tuple[str, ...], ...] = (
    ("氧化", "氧化反应", "被氧化"),
    ("氧气", "氧", "o2"),
    ("酶", "酶促反应", "酶促褐变"),
    ("温度", "气温"),
    ("水分", "湿度", "水汽"),
    ("二氧化碳", "co2"),
    ("微生物", "细菌", "霉菌", "真菌"),
)


@dataclass(frozen=True)
class ConceptExtraction:
    """概念联想的可解释抽取结果。"""

    concepts: tuple[str, ...]
    everyday: tuple[str, ...]
    themes: tuple[str, ...]
    prose: tuple[str, ...] = ()
    raw_items: tuple[str, ...] = ()

    @property
    def concept_count(self) -> int:
        return len(self.concepts)

    @property
    def theme_count(self) -> int:
        return len(self.themes)

    def to_log(self) -> dict[str, object]:
        return {
            "concept_count": self.concept_count,
            "concepts": list(self.concepts),
            "everyday": list(self.everyday),
            "themes": list(self.themes),
        }


def _clean_item(item: str) -> str:
    value = _LEADING_MARK_RE.sub("", item).strip()
    return value.strip(_TRIM_CHARS)


def _is_everyday(item: str) -> bool:
    lowered = item.lower()
    if any(term in lowered for term in EVERYDAY_TERMS):
        return True
    # 纯现象动词或感受词，例如“变颜色”“看起来很好”。
    if lowered.endswith("了") or lowered.endswith("的"):
        return True
    return False


def _theme_of(item: str) -> str | None:
    lowered = item.lower()
    best: tuple[int, str] | None = None
    for theme, keywords in THEME_KEYWORDS.items():
        for keyword in keywords:
            if keyword in lowered and (best is None or len(keyword) > best[0]):
                best = (len(keyword), theme)
    return best[1] if best else None


def _synonym_key(item: str) -> str:
    lowered = item.lower()
    for group in _SYNONYM_GROUPS:
        if any(word in lowered for word in group):
            return group[0]
    return lowered


def extract_concepts(answer_text: str) -> ConceptExtraction:
    """把一段自由作答拆成概念、日常词、课标主题与说明性文字。"""

    raw_items = [
        _clean_item(part)
        for part in _ITEM_SPLIT_RE.split(answer_text or "")
    ]
    raw_items = [item for item in raw_items if item]
    concepts: list[str] = []
    everyday: list[str] = []
    prose: list[str] = []
    themes: list[str] = []
    seen: set[str] = set()

    for item in raw_items:
        if len(item) < 2 and item not in _SINGLE_CHAR_SCIENCE_TERMS:
            continue
        if len(item) > 30 or (
            len(item) > 12 and any(marker in item for marker in _PROSE_MARKERS)
        ):
            prose.append(item)
            continue
        if _is_everyday(item) and _theme_of(item) is None:
            if item not in everyday:
                everyday.append(item)
            continue
        if len(item) > 22 and _theme_of(item) is None:
            prose.append(item)
            continue
        key = _synonym_key(item)
        if key in seen:
            continue
        seen.add(key)
        concepts.append(item)
        theme = _theme_of(item)
        if theme and theme not in themes:
            themes.append(theme)

    return ConceptExtraction(
        concepts=tuple(concepts),
        everyday=tuple(everyday),
        themes=tuple(themes),
        prose=tuple(prose),
        raw_items=tuple(raw_items),
    )


# ---------------------------------------------------------------------------
# 逻辑链
# ---------------------------------------------------------------------------

_ARROW_RE = re.compile(r"\s*(?:→|->|—>|=>|⇒|-->|＞|>)\s*")
_CAUSAL_SPLIT_RE = re.compile(r"\s*(?:然后|接着|之后|随后|最后|最终|因此|所以|导致|使得)\s*")
_STEP_TRIM_RE = re.compile(
    r"^\s*(?:第[一二三四五六七八九十\d]+步|步骤\s*\d+|\d{1,2}[.、)）])\s*[:：]?\s*"
)
_STOP_CHARS = set(
    "的了和与及在是有会就都也还很更把被从到为对以这那个些它他她我你其之外中里上下"
    "将能可时要会让使给并且但而或如所由"
)
_PUNCT_RE = re.compile(r"[\s，,。；;：:！!？?“”\"'（）()【】\[\]…—\-]+")
_MECHANISM_TERMS: tuple[str, ...] = (
    "分子",
    "原子",
    "粒子",
    "微观",
    "酶",
    "蛋白质",
    "氧化",
    "还原",
    "化学反应",
    "反应",
    "能量",
    "热量",
    "热传递",
    "扩散",
    "渗透",
    "浓度",
    "溶解度",
    "饱和",
    "微生物",
    "细菌",
    "霉菌",
    "细胞",
    "催化",
    "酸碱",
    "电离",
    "光合",
    "呼吸",
    "蒸发",
    "凝结",
    "吸附",
    "结构",
    "原理",
    "机制",
)


@dataclass(frozen=True)
class ChainExtraction:
    steps: tuple[str, ...]
    jumps: tuple[tuple[str, str], ...] = ()
    cycle: str = ""
    has_mechanism: bool = False
    explicit_links: bool = False

    @property
    def step_count(self) -> int:
        return len(self.steps)

    def to_log(self) -> dict[str, object]:
        return {
            "step_count": self.step_count,
            "steps": list(self.steps),
            "jumps": [list(pair) for pair in self.jumps],
            "cycle": self.cycle,
            "has_mechanism": self.has_mechanism,
            "explicit_links": self.explicit_links,
        }


def _clean_step(step: str) -> str:
    value = _STEP_TRIM_RE.sub("", step or "").strip()
    return value.strip(_TRIM_CHARS)


def parse_chain(answer_text: str, *, steps: list[str] | None = None) -> ChainExtraction:
    """解析逻辑链文本（或节点列表），并识别跳跃、成环与机制词。"""

    if steps is None:
        text = (answer_text or "").strip()
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if len(lines) >= 2:
            # 节点式 / 分行的逻辑链：每一行就是一个节点，保留学生自己排的顺序。
            raw_steps = lines
            explicit_links = True
        else:
            explicit_links = bool(_ARROW_RE.search(text) or _CAUSAL_SPLIT_RE.search(text))
            if _ARROW_RE.search(text):
                parts = _ARROW_RE.split(text)
            elif _CAUSAL_SPLIT_RE.search(text):
                parts = _CAUSAL_SPLIT_RE.split(text)
            elif "，" in text or "," in text:
                parts = re.split(r"[，,]", text)
            else:
                parts = [text]
            raw_steps = parts
    else:
        raw_steps = list(steps)
        explicit_links = True

    cleaned = [_clean_step(part) for part in raw_steps]
    cleaned = [part for part in cleaned if part]

    jumps: list[tuple[str, str]] = []
    cycle = ""
    seen: dict[str, int] = {}
    for index, step in enumerate(cleaned):
        key = _PUNCT_RE.sub("", step).lower()
        if key in seen and not cycle:
            cycle = step
        seen.setdefault(key, index)

    if explicit_links and len(cleaned) >= 3:
        for left, right in zip(cleaned, cleaned[1:]):
            if _looks_connected(left, right):
                continue
            jumps.append((left, right))

    has_mechanism = any(term in (answer_text or "") for term in _MECHANISM_TERMS) or any(
        term in step for step in cleaned for term in _MECHANISM_TERMS
    )
    return ChainExtraction(
        steps=tuple(cleaned),
        jumps=tuple(jumps),
        cycle=cycle,
        has_mechanism=has_mechanism,
        explicit_links=explicit_links,
    )


def _significant_chars(text: str) -> set[str]:
    return {
        char
        for char in text
        if char not in _STOP_CHARS
        and not char.isspace()
        and not _PUNCT_RE.fullmatch(char)
        and not char.isdigit()
    }


def _looks_connected(left: str, right: str) -> bool:
    """两个相邻节点是否存在可解释的连接点。

    这是保守的启发式：只要共享一个实义词，或其中任一步出现机制词，
    就认为连接存在。只有完全无共享信息时才提示“跳跃”，避免误报。
    """

    if any(term in left for term in _MECHANISM_TERMS):
        return True
    if any(term in right for term in _MECHANISM_TERMS):
        return True
    shared = _significant_chars(left) & _significant_chars(right)
    if shared:
        return True
    # 允许“氧气→氧化”“温度→变热”这类概念与结果之间的语义承接。
    for term in _SCIENCE_TERMS:
        if term in left and term in right:
            return True
    return False


# ---------------------------------------------------------------------------
# 科学问题
# ---------------------------------------------------------------------------

_WHY_START_RE = re.compile(r"(为什么|为何|怎么会|凭什么)")
_VALUE_JUDGMENT_TERMS = ("有用", "重要", "好不好", "好吃", "应不应该", "值得", "有意思", "厉害")
_QUESTION_HINTS = ("？", "?", "吗", "呢", "是否", "能否", "会不会", "是不是", "多少", "哪些", "如何", "怎样", "为什么")

VARIABLE_TERMS: tuple[str, ...] = (
    "温度",
    "浓度",
    "时间",
    "光照",
    "光",
    "湿度",
    "水分",
    "氧气",
    "空气",
    "二氧化碳",
    "ph",
    "酸碱",
    "面积",
    "大小",
    "质量",
    "剂量",
    "种类",
    "品种",
    "速度",
    "压力",
    "位置",
    "材料",
    "颜色",
    "糖",
    "盐",
    "酶",
    "数量",
    "比例",
    "厚度",
    "部位",
)

_RELATION_TERMS = (
    "影响",
    "关系",
    "相关",
    "变化",
    "比较",
    "相比",
    "不同",
    "差异",
    "越大",
    "越快",
    "越慢",
    "越高",
    "越低",
    "会不会",
    "是否",
    "哪个",
    "如何",
    "怎样",
    "多少",
    "程度",
)

_NOVELTY_TERMS = (
    "除了",
    "反过来",
    "同时",
    "极端",
    "如果没有",
    "相互作用",
    "交互",
    "两个因素",
    "第二个",
    "不同条件",
    "差异",
    "比较",
    "相比",
    "控制变量",
)


@dataclass(frozen=True)
class QuestionExtraction:
    is_question: bool
    variables: tuple[str, ...]
    relation_count: int
    novelty_count: int
    has_science_term: bool
    why_style: bool
    value_judgment: bool

    def to_log(self) -> dict[str, object]:
        return {
            "is_question": self.is_question,
            "variables": list(self.variables),
            "relation_count": self.relation_count,
            "novelty_count": self.novelty_count,
            "has_science_term": self.has_science_term,
            "why_style": self.why_style,
            "value_judgment": self.value_judgment,
        }


def analyze_question(answer_text: str) -> QuestionExtraction:
    text = (answer_text or "").strip()
    lowered = text.lower()
    variables = tuple(term for term in VARIABLE_TERMS if term in lowered)
    relation_count = sum(1 for term in _RELATION_TERMS if term in lowered)
    novelty_count = sum(1 for term in _NOVELTY_TERMS if term in lowered)
    has_science = any(term in lowered for term in _SCIENCE_TERMS) or bool(variables)
    why_style = bool(_WHY_START_RE.search(text))
    value_judgment = any(term in text for term in _VALUE_JUDGMENT_TERMS)
    is_question = any(hint in text for hint in _QUESTION_HINTS)
    return QuestionExtraction(
        is_question=is_question,
        variables=variables,
        relation_count=relation_count,
        novelty_count=novelty_count,
        has_science_term=has_science,
        why_style=why_style,
        value_judgment=value_judgment,
    )


# ---------------------------------------------------------------------------
# 汇总
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LocalFinding:
    code: str
    module: str
    evidence: tuple[str, ...]
    detail: str = ""
    confidence: float = 0.6
    objective: bool = False

    @property
    def priority(self) -> float:
        return difficulty(self.code).priority


@dataclass(frozen=True)
class LocalDiagnosis:
    module: str
    findings: tuple[LocalFinding, ...] = ()
    extracted: dict[str, object] = field(default_factory=dict)

    @property
    def primary(self) -> LocalFinding | None:
        if not self.findings:
            return None
        return sorted(
            self.findings,
            key=lambda item: (item.priority, item.confidence),
            reverse=True,
        )[0]

    def code_is_present(self, code: str) -> bool:
        return any(finding.code == code for finding in self.findings)


def _concept_findings(extraction: ConceptExtraction) -> tuple[LocalFinding, ...]:
    findings: list[LocalFinding] = []
    concept_count = extraction.concept_count
    everyday_count = len(extraction.everyday)

    if everyday_count >= 2 and everyday_count >= concept_count:
        evidence = tuple(extraction.everyday[:2])
        findings.append(
            LocalFinding(
                code="D1-1",
                module="concept",
                evidence=evidence,
                detail=f"日常词 {everyday_count} 个，科学概念 {concept_count} 个",
                confidence=0.85,
            )
        )

    if concept_count < 3:
        evidence = tuple(extraction.concepts[:2]) or tuple(extraction.everyday[:2])
        findings.append(
            LocalFinding(
                code="D1-3",
                module="concept",
                evidence=evidence,
                detail=f"有效科学概念 {concept_count} 个",
                confidence=0.95 if concept_count <= 1 else 0.8,
                objective=True,
            )
        )
    elif extraction.theme_count <= 1:
        findings.append(
            LocalFinding(
                code="D1-2",
                module="concept",
                evidence=tuple(extraction.concepts[:3]),
                detail=f"概念 {concept_count} 个，仅覆盖 {extraction.theme_count} 个课标主题",
                confidence=0.7,
            )
        )
    return tuple(findings)


def _logic_findings(extraction: ChainExtraction) -> tuple[LocalFinding, ...]:
    findings: list[LocalFinding] = []
    if extraction.cycle:
        steps = extraction.steps
        evidence = tuple(steps[-2:]) if len(steps) >= 2 else (extraction.cycle,)
        findings.append(
            LocalFinding(
                code="D2-2",
                module="logic",
                evidence=evidence,
                detail=f"链条中出现重复环节「{extraction.cycle}」，可能首尾成环",
                confidence=0.9,
            )
        )
    if extraction.step_count < 3:
        evidence = tuple(extraction.steps[:2])
        findings.append(
            LocalFinding(
                code="D2-1",
                module="logic",
                evidence=evidence,
                detail=f"链条只有 {extraction.step_count} 个节点",
                confidence=0.95,
                objective=True,
            )
        )
    elif extraction.jumps:
        findings.append(
            LocalFinding(
                code="D2-2",
                module="logic",
                evidence=extraction.jumps[0],
                detail=f"相邻步骤缺少可解释连接：{extraction.jumps[0][0]} → {extraction.jumps[0][1]}",
                confidence=0.7,
            )
        )
    elif extraction.step_count >= 3 and not extraction.has_mechanism:
        findings.append(
            LocalFinding(
                code="D2-3",
                module="logic",
                evidence=tuple(extraction.steps[:1]),
                detail="链条通顺，但未出现科学原理或微观机制词",
                confidence=0.65,
            )
        )
    return tuple(findings)


def _question_findings(extraction: QuestionExtraction, answer_text: str = "") -> tuple[LocalFinding, ...]:
    findings: list[LocalFinding] = []
    if not extraction.is_question:
        return ()
    quote = (truncate(answer_text, 36),) if answer_text.strip() else ()
    if extraction.why_style and extraction.relation_count == 0 and extraction.novelty_count == 0:
        findings.append(
            LocalFinding(
                code="D3-1",
                module="question",
                evidence=quote,
                detail="停留在“为什么”式的追问，没有引入可比较或可操作的条件",
                confidence=0.85,
            )
        )
    if not extraction.has_science_term or extraction.value_judgment:
        findings.append(
            LocalFinding(
                code="D3-2",
                module="question",
                evidence=quote,
                detail="缺少科学变量，或停留在生活感受与价值判断",
                confidence=0.85,
            )
        )
    if (
        extraction.has_science_term
        and len(extraction.variables) == 1
        and extraction.relation_count >= 1
        and extraction.novelty_count == 0
        and not extraction.value_judgment
    ):
        findings.append(
            LocalFinding(
                code="D3-3",
                module="question",
                evidence=quote,
                detail="单一变量、直接关系的常规提问",
                confidence=0.55,
            )
        )
    return tuple(findings)


def detect(module: str, answer_text: str, *, steps: list[str] | None = None) -> LocalDiagnosis:
    """按阶段运行本地检测，返回按优先级排序的候选困难。"""

    text = (answer_text or "").strip()
    if not text and not steps:
        return LocalDiagnosis(module=module)

    if module == "concept":
        extraction = extract_concepts(text)
        findings = _concept_findings(extraction)
        return LocalDiagnosis(module=module, findings=findings, extracted=extraction.to_log())

    if module == "logic":
        extraction = parse_chain(text, steps=steps)
        findings = _logic_findings(extraction)
        return LocalDiagnosis(module=module, findings=findings, extracted=extraction.to_log())

    if module == "question":
        extraction = analyze_question(text)
        findings = _question_findings(extraction, text)
        return LocalDiagnosis(module=module, findings=findings, extracted=extraction.to_log())

    raise ValueError(f"未知的训练阶段：{module}")


__all__ = [
    "ConceptExtraction",
    "ChainExtraction",
    "QuestionExtraction",
    "LocalFinding",
    "LocalDiagnosis",
    "extract_concepts",
    "parse_chain",
    "analyze_question",
    "detect",
]