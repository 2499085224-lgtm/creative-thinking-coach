"""三级最低必要帮助文案库。

文案严格按研究设计文档《理论路线图与三阶段差异化 AI 支架库》第二部分的
三级支架表改写为学生口吻：保留原文中的追问与模板，加入可替换的学生
原文证据占位符。这里不含任何完整答案、完整逻辑链或可直接抄写的科学
问题，Level 3 也只提供留空的句式结构。

占位符约定：
- ``{evidence}``：学生原文中的证据短语（由检测器或模型引用提供）。
- ``{evidence_a}`` / ``{evidence_b}``：相邻两步或起止两端的证据。
- ``{count}``：已识别的有效概念数量。
"""

from __future__ import annotations

from dataclasses import dataclass

from src.scaffold.difficulties import MAX_SCAFFOLD_LEVEL, MODULE_LABELS


@dataclass(frozen=True)
class FeedbackFrame:
    """某一困难在某一等级下的反馈骨架。

    ``lead`` 先肯定学生已经做出的努力并引用原文；``focus`` 是方向性说明；
    ``probe`` 是保留自理论文档的追问；``frame`` 是 Level 3 的结构槽位；
    ``closing`` 是收束语，提醒学生自己完成修改。
    """

    code: str
    level: int
    lead: str
    probe: str = ""
    frame: str = ""
    closing: str = ""
    direction: str = ""


_FRAMES: tuple[FeedbackFrame, ...] = (
    FeedbackFrame(
        code="D1-1",
        level=1,
        lead="我注意到你写下了「{evidence}」，观察得很细。",
        probe="如果把这些日常看到的现象放进科学课本里，它们分别对应什么科学概念或物理/化学量？",
    ),
    FeedbackFrame(
        code="D1-1",
        level=2,
        lead="「{evidence}」更像是日常描述。科学课上，我们会用能表示物质性质或变化的词来写概念，比如温度、密度、溶解度这一类词。",
        probe="先挑 1–2 个日常说法，逐个换成你在科学课上学过的概念。你想到的第一个替换词是什么？",
        direction="区分现象描述词与科学概念，并做局部替换。",
    ),
    FeedbackFrame(
        code="D1-1",
        level=3,
        lead="可以借一个句式来换词，不用一次改完。",
        frame="我观察到的现象是【___】→ 科学课上用来描述它的概念/性质是【___】",
        closing="照着这两格，把原来的日常词换掉，再写一版。",
        direction="提供“现象→概念”的对照句式。",
    ),
    FeedbackFrame(
        code="D1-2",
        level=1,
        lead="你已经写下了 {count} 个概念，比如「{evidence}」，说明你抓住了这个现象的一些线索。",
        probe="除了你已经提到的这方面，这个现象还会涉及哪些看不见的微观变化或外部环境因素？",
    ),
    FeedbackFrame(
        code="D1-2",
        level=2,
        lead="这些概念大多集中在同一类里。可以从几个不同方向再想想：物质本身的特性或状态变化、外部环境条件（温度、湿度、光照）、微观粒子或能量变化。",
        probe="这几个方向里，哪一个你还没有写到？",
        direction="提示课标主题中的其他维度，请学生跨领域补充。",
    ),
    FeedbackFrame(
        code="D1-2",
        level=3,
        lead="下面三行分别对应三个方向，每行填一个你还没提过的概念就够了。",
        frame="① 物质本身的特性/状态变化：___；② 外部环境条件：___；③ 微观粒子或能量变化：___",
        closing="填完后再看看，哪些概念之间其实有联系。",
        direction="提供三个维度的清单槽位。",
    ),
    FeedbackFrame(
        code="D1-3",
        level=1,
        lead="你写下了「{evidence}」，这已经是一个起点。",
        probe="在这个现象发生前、发生中和发生后，分别有什么变化？",
    ),
    FeedbackFrame(
        code="D1-3",
        level=2,
        lead="可以回到情境里的一个细节：颜色、状态、温度或者位置，哪一处最先发生变化？",
        probe="从这处变化出发，你能想到哪两个相关的科学概念？",
        direction="用情境细节作为联想的锚点。",
    ),
    FeedbackFrame(
        code="D1-3",
        level=3,
        lead="把事情按时间拆成三段，每段填一个概念，数量就自然够了。",
        frame="发生前涉及【___】→ 变化过程中涉及【___】→ 结果涉及【___】",
        closing="三格都填上你自己的想法，再写一版。",
        direction="提供阶段拆解提示卡。",
    ),
    FeedbackFrame(
        code="D2-1",
        level=1,
        lead="你写的第一步是「{evidence_a}」，最后落到「{evidence_b}」，起点和终点都有了。",
        probe="从你写的第一个概念到最后的现象，中间必须先发生什么变化才能推动下一步？",
    ),
    FeedbackFrame(
        code="D2-1",
        level=2,
        lead="一条能说明问题的链，至少要有三段：条件、中间过程、结果。你可以把阶段一里的 1–2 个概念当作“桥梁”插到中间。",
        probe="哪一步最适合放在中间？",
        direction="提示用已有概念补足中间环节。",
    ),
    FeedbackFrame(
        code="D2-1",
        level=3,
        lead="先按三格搭一个骨架，再往里面填你自己的内容。",
        frame="【条件变化】→ 引起【中间过程/状态改变】→ 最终导致【观察到的现象】",
        closing="按这三格重新连一条链，再提交。",
        direction="提供三步因果模板。",
    ),
    FeedbackFrame(
        code="D2-2",
        level=1,
        lead="你在「{evidence}」这里，前后的连接值得再看一眼。",
        probe="从这一步是怎么直接变成下一步的？如果别人没学过这节课，他会觉得中间少了哪一步？",
    ),
    FeedbackFrame(
        code="D2-2",
        level=2,
        lead="这两步之间缺的往往是一个“过渡量”，比如浓度、温度、氧气量，或者某种中间产物的变化。",
        probe="如果补上一个过渡变化，它会是什么？",
        direction="点明跳跃处，提示过渡量的类型。",
    ),
    FeedbackFrame(
        code="D2-2",
        level=3,
        lead="只补中间一格，不用重写整条链。",
        frame="「{evidence_a}」→（这里缺少什么中间变化？提示：考虑___变化）→「{evidence_b}」",
        closing="把中间那一格补上，再看看前后两步是否顺了。",
        direction="提供局部补全槽位。",
    ),
    FeedbackFrame(
        code="D2-3",
        level=1,
        lead="你的链条已经能按顺序说明“发生了什么”，比如「{evidence}」。",
        probe="你已经说清了“发生了什么”，能不能再往深一层想：从科学原理或微观粒子角度看，“为什么会这样”？",
    ),
    FeedbackFrame(
        code="D2-3",
        level=2,
        lead="可以试着在链条的某一步加入一个科学原理词，比如分子运动、溶解度变化、热传递、能量转化、氧化反应。",
        probe="你想把哪个原理词放进哪一步？",
        direction="提示可用的原理词类别，但不指定具体答案。",
    ),
    FeedbackFrame(
        code="D2-3",
        level=3,
        lead="补充机制时，可以把“宏观变化”和“背后的原因”分开写。",
        frame="宏观变化【___】的背后，是因为【科学原理/微观机制：___】发生了改变",
        closing="把这句话补完整，再把它接到你的链上。",
        direction="提供深化解释的槽位。",
    ),
    FeedbackFrame(
        code="D3-1",
        level=1,
        lead="你的问题「{evidence}」读起来是一个很自然的“为什么”。",
        probe="如果你想在实验室里用实验验证这个问题，你需要改变什么条件、又去测量什么结果？",
    ),
    FeedbackFrame(
        code="D3-1",
        level=2,
        lead="能直接检验的问题，通常要说清“改变什么”和“测量什么”。可以从你的逻辑链里挑一个原因和一个结果。",
        probe="你打算改变的条件和打算测量的结果分别是什么？",
        direction="提示把疑问改写为自变量与因变量的关系。",
    ),
    FeedbackFrame(
        code="D3-1",
        level=3,
        lead="可以借这个句式把“为什么”改写成可检验的问题。",
        frame="当改变【自变量：___】时，【因变量：___】会如何变化？",
        closing="照着句式改写你的问题，再提交。",
        direction="提供变量转化模板。",
    ),
    FeedbackFrame(
        code="D3-2",
        level=1,
        lead="你从生活感受出发提了问「{evidence}」，这很真实。",
        probe="如果要用科学仪器或可测量的指标来回答这个问题，你会测哪一个科学量？",
    ),
    FeedbackFrame(
        code="D3-2",
        level=2,
        lead="把生活里的说法换成能测量的科学量，比如“变快”换成“反应速率”，“变咸”换成“溶液浓度”。",
        probe="你的问题里，哪个词可以换成可测量的指标？",
        direction="提示生活说法与科学指标的对应关系。",
    ),
    FeedbackFrame(
        code="D3-2",
        level=3,
        lead="先把生活说法和科学指标做一个对照，再用后者重写问题。",
        frame="生活说法【___】→ 可测量的科学指标【___（单位/观测方法）】",
        closing="对照表填好后，用科学指标重写你的问题。",
        direction="提供操作化对照模板。",
    ),
    FeedbackFrame(
        code="D3-3",
        level=1,
        lead="你的问题「{evidence}」已经比较清楚了。",
        probe="这个问题很扎实！如果换一个角度——比如改变常见条件、引入第二个干扰因素，或反过来想“什么时候不会发生”——还能提出什么少见的问题？",
    ),
    FeedbackFrame(
        code="D3-3",
        level=2,
        lead="从阶段一里还没用上的概念维度挑一个新变量，和你现在的逻辑链结合起来，试试跨维度或极端条件。",
        probe="哪个新变量可以和现在的条件组合？",
        direction="提示跨维度组合，而不是否定原有问题。",
    ),
    FeedbackFrame(
        code="D3-3",
        level=3,
        lead="可以用一个“交互影响”的句式来拓展，仍然要能通过实验检验。",
        frame="在【常规条件】之外，如果同时改变/控制【新变量：___】，对【核心结果】会产生怎样的交互影响？",
        closing="用这个句式写一个新版本，再对照要求检查一遍。",
        direction="提供拓展提问句式。",
    ),
)

FRAMES: dict[tuple[str, int], FeedbackFrame] = {
    (frame.code, frame.level): frame for frame in _FRAMES
}


def frame_for(code: str, level: int) -> FeedbackFrame:
    """取某一困难在某一等级的反馈骨架。"""

    if not 1 <= level <= MAX_SCAFFOLD_LEVEL:
        raise ValueError("提示等级必须是 1–3。")
    try:
        return FRAMES[(code, level)]
    except KeyError:
        raise KeyError(f"没有为 {code} 的 Level {level} 准备反馈文案。") from None


NO_DIFFICULTY_NOTICE = (
    "你的想法里已经有可以继续推进的线索。如果愿意，可以再补一处细节："
    "它和这个现象之间的哪一步联系，是你最想弄清楚的？"
)

NOT_PERMITTED_NOTICE = (
    "这一部分需要你独立完成，系统不会提供提示。"
    "写完后可以用自查清单检查一遍，再决定要不要修改。"
)

TOO_SHORT_NOTICE = (
    "先把自己的想法写下来，哪怕只有几个词也可以。"
    "写下之后，我们再一起看看可以从哪里往下想。"
)

ARROW = " → "


SELF_CHECK_ITEMS: dict[str, tuple[str, ...]] = {
    "concept": (
        "我写下了至少 3 个科学概念",
        "我用的是科学课上的词，不是日常说法",
        "这些概念来自不同的角度",
        "每个概念都能和这个现象联系起来",
    ),
    "logic": (
        "链条至少有 3 步",
        "相邻两步之间说得通，没有跳步",
        "链条里包含条件、过程、结果",
        "链条不只描述现象，还说明了一点原因",
    ),
    "question": (
        "问题与这个现象直接相关",
        "问题里有可以改变的条件",
        "问题里有可以测量的结果",
        "这个问题可以用观察、实验或比较来回答",
        "这个问题不是一句话就能查到答案的",
    ),
}


def module_label(module: str) -> str:
    return MODULE_LABELS.get(module, module)
