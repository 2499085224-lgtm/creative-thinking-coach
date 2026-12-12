"""开发期探针：打印检测结果与模板反馈，便于人工核对文案。"""

from __future__ import annotations

from src.scaffold.detectors import detect
from src.scaffold.policy import PolicyState, PriorHint, ScaffoldPolicy
from src.scaffold.service import ScaffoldService

SAMPLES = {
    "concept": [
        "苹果切开后变黄了，看起来很漂亮，味道也怪怪的",
        "变黄",
        "氧化反应，酶，颜色变化",
        "酶，氧气，温度，水分",
    ],
    "logic": [
        "苹果切开 → 变黄",
        "苹果切开 → 变黄 → 不好吃",
        "苹果切开 → 果肉接触空气 → 氧化 → 变黄 → 氧化",
        "刀切开了果肉，空气进去了，颜色就变了",
    ],
    "question": [
        "为什么苹果会变色？",
        "苹果变色好不好吃？",
        "温度越高，苹果变黄越快吗？",
        "苹果变黄和温度有关系吗？",
    ],
}

policy = ScaffoldPolicy()
service = ScaffoldService(source="mock")

for module, answers in SAMPLES.items():
    print(f"\n===== {module} =====")
    for text in answers:
        local = detect(module, text)
        print(f"\n-- {text}")
        print("   findings:", [(f.code, f.evidence) for f in local.findings])
        print("   extracted:", local.extracted)
        state = PolicyState(module=module, allowed=True)
        result = service.assess(module=module, answer_text=text, state=state)
        print(f"   -> {result.code} L{result.level} [{result.reason}] {result.message}")
        if result.code != "NONE":
            prior = PriorHint(code=result.code, level=result.level, answer_fingerprint="fp1")
            state2 = PolicyState(module=module, prior_hints=(prior,), current_fingerprint="fp2")
            result2 = service.assess(module=module, answer_text=text + "，想补充一点", state=state2)
            print(f"   -> 二次 {result2.code} L{result2.level} [{result2.reason}] {result2.message}")