"""生成一份演示用的研究数据（明确标注示例，不进入论文分析）。

用法：
    python scripts/seed_demo_study.py [--db data/research.db] [--reset]

- 创建 1 个研究、1 个批次、8 名参与者（实验组/对照组各 4）；
- 为每人生成前测、训练、迁移后测三个已完成运行，含作答与提示；
- 给 6 名参与者的后测生成两名评分者的人工分，并留一处 ≥2 分差异用于演示仲裁；
- 用规则评分给所有后测生成 AI 辅助分（mock，不计入正式结论）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.research.ai_scoring import score_run_with_ai  # noqa: E402
from src.research.rubrics import TRANSFER_RUBRIC_ID  # noqa: E402
from src.research.store import ResearchStore  # noqa: E402
from src.scaffold.service import ScaffoldResult  # noqa: E402

DEMO_TITLE = "演示研究（示例数据）"

PRETEST = "苹果切开以后会变色，看起来不新鲜了。为什么苹果会变色？"
POST_TEST = {
    "rich": (
        "铁钉生锈是铁与空气中的氧气和水分发生氧化反应，生成红褐色的铁锈。"
        "这个过程需要氧气和水同时存在，盐分会加快反应，温度升高也会让反应更快。"
        "如果比较干燥和潮湿两种条件，应该能看出生锈速度的差别。"
        "我想知道：盐水的浓度越高，铁钉生锈得越快吗？"
    ),
    "mid": (
        "铁钉生锈是因为铁碰到水和氧气，慢慢变成锈。"
        "放在潮湿地方会更快，放在干燥地方会慢一些。"
        "我想问：温度会不会影响生锈？"
    ),
    "low": (
        "铁钉生锈就是变红了，看起来旧旧的，不好看。"
        "为什么会这样呢？"
    ),
}

TRAINING = {
    "concept": "氧气 水分 氧化 铁锈 变色",
    "logic_chain": "铁钉接触到水和氧气以后，铁被氧化，表面生成铁锈，颜色变成红褐色。",
    "question": "盐水浓度越高，铁钉生锈越快吗？",
}

HINT_MESSAGES = (
    "你写的第一步是「铁钉接触到水和氧气」，最后落到「颜色变成红褐色」。"
    "从你写的第一个概念到最后的现象，中间必须先发生什么变化才能推动下一步？"
)


def _seed(store: ResearchStore, db_path: str) -> None:
    study = store.create_study(
        DEMO_TITLE,
        description="用于演示研究者工作台与课堂体验，不代表真实研究结果。",
        config={"scaffold_source": "mock", "support_condition": "by_group"},
    )
    store.update_study(study.id, status="active")
    batch = store.create_batch(study.id, "演示批次", note="示例数据")
    groups = ["experiment"] * 4 + ["control"] * 4
    participants = []
    for index, group in enumerate(groups, start=1):
        person = store.add_participant(
            study.id, f"D{index:02d}", batch_id=batch.id, note="示例参与者"
        )
        store.set_participant_group(person.id, group)
        participants.append(person)

    for index, person in enumerate(participants):
        # 前测
        pre = store.start_run(
            study.id, person.id, "pretest", "apple_browning", scenario_title="苹果变色"
        )
        store.save_response(pre.id, "final_answer", "苹果切开后会变色，因为接触空气。为什么会这样？")
        store.complete_run(pre.id)

        # 训练
        run = store.start_run(
            study.id, person.id, "training", "apple_browning", scenario_title="苹果变色"
        )
        for step, text in TRAINING.items():
            store.save_response(run.id, f"{step}_answer", text)
            store.log_event(run.id, f"{step}.submit", "phase_submit", step_key=step)
        store.save_hint(
            run.id,
            "logic_chain",
            ScaffoldResult(
                code="D2-1",
                level=1,
                message=HINT_MESSAGES,
                focus="补上氧化这一步",
                evidence=("铁钉接触到水和氧气", "颜色变成红褐色"),
                source="mock",
                reason="chain_too_short",
                prompt_version="mock-v1",
                policy_version="policy-v1",
                detector={"chain_steps": 2},
            ),
            answer_text=TRAINING["logic_chain"],
        )
        store.complete_run(run.id)

        # 后测
        post = store.start_run(
            study.id, person.id, "posttest", "iron_rusting", scenario_title="铁钉生锈"
        )
        level = "rich" if person.group_name == "experiment" else ("mid" if index % 2 else "low")
        answer = POST_TEST[level]
        store.save_response(post.id, "final_answer", answer)
        store.log_event(post.id, "posttest.submit", "phase_submit", metadata={"chars": len(answer)})
        store.complete_run(post.id)

    # 人工双评（只评后测，保留一处差异用于仲裁）
    runs = [
        summary
        for summary in store.list_runs(study.id, phase="posttest", status="completed", limit=None)
    ]
    rubric = store.get_rubric(TRANSFER_RUBRIC_ID)
    for index, summary in enumerate(runs[:6]):
        base = {"concept_fluency": 3, "concept_flexibility": 3, "logic_chain": 1, "question_quality": 1}
        if index == 0:
            base = {"concept_fluency": 4, "concept_flexibility": 4, "logic_chain": 2, "question_quality": 2}
        if index == 1:
            base = {"concept_fluency": 3, "concept_flexibility": 3, "logic_chain": 2, "question_quality": 2}
        if index == 2:
            base = {"concept_fluency": 2, "concept_flexibility": 2, "logic_chain": 1, "question_quality": 1}
        if index == 3:
            base = {"concept_fluency": 2, "concept_flexibility": 2, "logic_chain": 0, "question_quality": 1}
        r2 = dict(base)
        if index == 1:
            r2["logic_chain"] = 0  # 留一处 2 分差演示仲裁
        store.save_scores(summary.run.id, rubric, base, rater_type="human", rater_id="R1", blind_group="A")
        store.save_scores(summary.run.id, rubric, r2, rater_type="human", rater_id="R2", blind_group="B")

    for summary in runs:
        score_run_with_ai(store, summary.run.id, rubric_id=TRANSFER_RUBRIC_ID, allow_mock=True)

    print(f"演示研究已写入：{study.id}")
    print(f"数据库：{db_path}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=str(ROOT / "data" / "research.db"))
    parser.add_argument("--reset", action="store_true", help="删除已有演示研究后重建")
    args = parser.parse_args()

    store = ResearchStore(db_path=args.db)
    existing = [s for s in store.list_studies() if s.title == DEMO_TITLE]
    if existing and not args.reset:
        print("演示研究已存在，未重复写入。加 --reset 重建。")
        return
    if existing and args.reset:
        print("警告：--reset 暂不删除旧研究，请在研究设置中关闭旧研究或换库。")

    _seed(store, args.db)


if __name__ == "__main__":
    main()