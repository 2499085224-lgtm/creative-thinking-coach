"""学生端共享的界面常量与训练流程数据。"""

from __future__ import annotations

from dataclasses import dataclass

APP_NAME = "思维实验室"
APP_SUBTITLE = "科学问题创造性思维训练"

PRETEST_TASK = "apple_browning"
POSTTEST_TASK = "iron_rusting"

STAGES = (
    {
        "module": "concept",
        "label": "概念发散",
        "title": "先尽量多地写下你想到的科学概念",
        "prompt": (
            "围绕这个现象，把你能想到的科学概念、物质、条件、变化都写下来。"
            "不要求句子通顺，想到几个写几个，尽量从不同角度想。"
        ),
        "placeholder": "例如：氧气、水分、温度、氧化、颜色变化……",
        "min_chars": 8,
    },
    {
        "module": "logic",
        "label": "逻辑链",
        "title": "把这些想法连成一条因果链",
        "prompt": (
            "用“因为……所以……”“先……再……最后……”这样的方式，"
            "说清楚这个现象是怎样一步步发生的。"
        ),
        "placeholder": "例如：因为苹果被切开，细胞里的酶接触到空气中的氧气，所以……",
        "min_chars": 15,
    },
    {
        "module": "question",
        "label": "提出问题",
        "title": "提出一个可以继续探究的问题",
        "prompt": (
            "根据前面的思考，提出一个你真正想知道、并且可以用实验去研究的问题。"
            "问题里最好包含你要改变或测量的因素。"
        ),
        "placeholder": "例如：温度越高，苹果切开后变色会越快吗？",
        "min_chars": 8,
    },
)

PRETEST_PROMPT = (
    "请围绕这个现象，尽量完整地回答三个部分：\n"
    "① 写出你想到的科学概念（越多越好，尽量从不同角度）；\n"
    "② 用因果链解释这个现象是怎样发生的；\n"
    "③ 提出一个可以用实验探究的问题。"
)

POSTTEST_PROMPT = (
    "这是一个新的情境。请用你学到的方法独立回答：\n"
    "① 写出你想到的科学概念；\n"
    "② 用因果链解释现象；\n"
    "③ 提出一个可以探究的问题。"
)

PRETEST_SCENARIO = (
    "苹果被切开后，果肉一开始是浅黄色的，放一段时间会慢慢变成褐色。"
    "把切开的苹果放进冰箱，变色会慢一些；泡过淡盐水，也会慢一些。"
)

POSTTEST_SCENARIO = (
    "铁钉放在潮湿的空气中，表面会慢慢出现红褐色的锈。"
    "如果铁钉一直泡在干燥的油里，或者表面涂了油漆，就不容易生锈。"
    "海边的铁栏杆比内陆的更容易生锈。"
)


@dataclass(frozen=True)
class StudentSession:
    study_id: str
    participant_id: int
    code: str
    group: str


__all__ = [
    "APP_NAME",
    "APP_SUBTITLE",
    "PRETEST_TASK",
    "POSTTEST_TASK",
    "STAGES",
    "PRETEST_PROMPT",
    "POSTTEST_PROMPT",
    "PRETEST_SCENARIO",
    "POSTTEST_SCENARIO",
    "StudentSession",
]