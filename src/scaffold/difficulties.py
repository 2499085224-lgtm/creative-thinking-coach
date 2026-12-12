"""九类思维困难的编码目录。

编码体系直接对应研究设计文档《理论路线图与三阶段差异化 AI 支架库》
中的 D1-1…D3-3：阶段一概念联想（D1）、阶段二逻辑链（D2）、
阶段三科学问题（D3）。本模块只描述“困难是什么”，不包含任何提示
文案与判定逻辑，避免理论和实现混在一起。
"""

from __future__ import annotations

from dataclasses import dataclass

MODULE_ORDER: tuple[str, ...] = ("concept", "logic", "question")

MODULE_LABELS: dict[str, str] = {
    "concept": "概念联想",
    "logic": "逻辑链推演",
    "question": "科学问题提出",
}

MODULE_TASK_LABELS: dict[str, str] = {
    "concept": "科学概念联想",
    "logic": "逻辑链推演",
    "question": "科学问题提出",
}

MAX_SCAFFOLD_LEVEL = 3

_LII = "Level {level}"


@dataclass(frozen=True)
class Difficulty:
    """一类困难的静态定义。

    ``criterion`` 描述“什么样的作答会被视为该困难”，只用于提示词与
    研究者界面展示；实际判定由 ``detectors`` 与模型诊断共同完成。
    """

    code: str
    module: str
    name: str
    criterion: str
    level_intents: tuple[str, str, str]
    priority: float
    direction: str

    def intent(self, level: int) -> str:
        if 1 <= level <= MAX_SCAFFOLD_LEVEL:
            return self.level_intents[level - 1]
        raise ValueError("提示等级必须是 1–3。")


_DIFFICULTY_ITEMS: tuple[Difficulty, ...] = (
    Difficulty(
        code="D1-1",
        module="concept",
        name="日常词混入",
        criterion="列举中多为“蓝天、漂亮、石头”等非科学概念，缺少科学课上的概念或物理/化学量。",
        level_intents=(
            "肯定观察到的现象细节，追问日常现象在科学课本里对应什么概念或量。",
            "指出其中一个日常词，区分“现象描述词”与“科学概念”，请学生替换 1–2 个。",
            "给出“现象→概念”的句式对照模板，由学生自己填空。",
        ),
        priority=0.9,
        direction="引导学生把日常描述词换成科学概念。",
    ),
    Difficulty(
        code="D1-2",
        module="concept",
        name="视角单一",
        criterion="概念数达到 3 个及以上，但全部集中在同一个课标领域（例如都与温度有关）。",
        level_intents=(
            "肯定已有概念，追问看不见的微观变化或外部环境因素。",
            "结合课标主题提示 1–2 个未涉及的维度，请学生补充跨领域概念。",
            "提供物质、环境、微观三个维度的清单槽位供学生选填。",
        ),
        priority=0.7,
        direction="引导学生跨领域联想，而不是在同一领域继续堆数量。",
    ),
    Difficulty(
        code="D1-3",
        module="concept",
        name="概念过少",
        criterion="有效科学概念少于 3 个。",
        level_intents=(
            "鼓励学生按“发生前、发生中、发生后”继续寻找变化。",
            "提示回到情境中的一个关键细节，引导联想 2 个相关科学概念。",
            "给出“阶段拆解提示卡”，由学生填写前、中、后三个阶段。",
        ),
        priority=0.82,
        direction="通过时间或对象拆解，帮助学生扩展概念数量。",
    ),
    Difficulty(
        code="D2-1",
        module="logic",
        name="链条过短或孤立",
        criterion="节点数少于 3 个，或只是罗列概念、没有因果连接。",
        level_intents=(
            "肯定起点和终点，追问中间必须先发生什么变化。",
            "指出链条只有起止点，提示把阶段一的概念作为“桥梁”插到中间。",
            "给出三步因果模板：条件变化→中间过程→结果。",
        ),
        priority=0.88,
        direction="帮助学生补齐条件、中间过程、结果三段结构。",
    ),
    Difficulty(
        code="D2-2",
        module="logic",
        name="逻辑跳跃或倒置",
        criterion="相邻两步之间缺少过渡环节，或因果方向颠倒、首尾成环。",
        level_intents=(
            "聚焦具体相邻两步，追问这一步怎么直接变成下一步。",
            "点出发生跳跃的那一段，提示需要考虑的过渡量。",
            "给出局部补全槽位，只补中间一格。",
        ),
        priority=0.95,
        direction="只在断裂处提供局部支架，不重写整条链。",
    ),
    Difficulty(
        code="D2-3",
        module="logic",
        name="停留表层描述",
        criterion="链条通顺，但全部是宏观现象，没有触及科学原理或微观机制。",
        level_intents=(
            "肯定因果顺序通顺，追问从科学原理或微观角度看为什么会这样。",
            "提示在链条的某一步加入科学原理词以深化解释。",
            "给出“宏观变化背后是哪种机制改变”的深化槽位。",
        ),
        priority=0.72,
        direction="在不破坏原有链条的前提下增加一层机制解释。",
    ),
    Difficulty(
        code="D3-1",
        module="question",
        name="泛泛的“为什么”",
        criterion="问题停留在“为什么会这样”等无法直接实验检验的疑问，没有变量。",
        level_intents=(
            "肯定好奇心，追问实验中要改变什么条件、测量什么结果。",
            "提示把“为什么”改写成包含具体自变量和因变量的问题。",
            "给出变量转化句式模板，由学生填空。",
        ),
        priority=0.91,
        direction="把不可检验的疑问转化为可操作的变量关系。",
    ),
    Difficulty(
        code="D3-2",
        module="question",
        name="偏离科学或日常化",
        criterion="问题没有涉及科学变量，或只停留在生活感受、价值判断。",
        level_intents=(
            "温和肯定生活视角，追问可以用什么仪器或指标来回答。",
            "提示把生活描述替换成可测量的科学变量。",
            "给出“生活说法→可测量指标”的操作化对照模板。",
        ),
        priority=0.84,
        direction="帮助学生把生活问题操作化为科学问题。",
    ),
    Difficulty(
        code="D3-3",
        module="question",
        name="常规视角、新颖度低",
        criterion="变量明确，但只复述情境最直接的表面关系。",
        level_intents=(
            "肯定问题清晰可测，追问换条件、加干扰因素或反向思考的可能。",
            "提示从阶段一未用上的概念中挑一个新变量，与现有逻辑链结合。",
            "给出跨维度或极端条件的拓展提问句式。",
        ),
        priority=0.68,
        direction="在保持可检验的前提下拓展提问视角。",
    ),
)

DIFFICULTIES: dict[str, Difficulty] = {item.code: item for item in _DIFFICULTY_ITEMS}

_BY_MODULE: dict[str, tuple[Difficulty, ...]] = {
    module: tuple(item for item in _DIFFICULTY_ITEMS if item.module == module)
    for module in MODULE_ORDER
}


def difficulty(code: str) -> Difficulty:
    """按编码取困难定义；编码不存在时抛出 KeyError。"""

    try:
        return DIFFICULTIES[code]
    except KeyError:
        raise KeyError(f"未知的困难编码：{code}") from None


def difficulties_for(module: str) -> tuple[Difficulty, ...]:
    """返回某一阶段可用的三类困难（按理论文档顺序）。"""

    try:
        return _BY_MODULE[module]
    except KeyError:
        raise KeyError(f"未知的训练阶段：{module}") from None


def is_valid_code(code: str, module: str | None = None) -> bool:
    if code == "NONE":
        return True
    item = DIFFICULTIES.get(code)
    if item is None:
        return False
    return module is None or item.module == module


def code_label(code: str) -> str:
    if code == "NONE":
        return "未识别到明确困难"
    item = DIFFICULTIES.get(code)
    return f"{code} {item.name}" if item else code


def level_label(level: int) -> str:
    return {
        0: "未启用",
        1: "开放性启发：先给方向，不直接说答案",
        2: "方向性引导：指向需要补充的关键处",
        3: "结构性支架：给可套用的句式或步骤",
    }.get(level, f"{_LII.format(level=level)}")
