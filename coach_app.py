"""学生端：科学问题创造性思维训练。

运行：streamlit run coach_app.py
- 演示模式：无需编号，三个训练阶段 + 模拟 AI 支架；
- 研究模式：用研究者发放的参与者编号进入，按“前测 → 训练 → 迁移后测”推进，
  所有作答、提示与事件写入研究数据库。
"""

from __future__ import annotations

import html
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import get_settings  # noqa: E402
from src.research.models import GROUP_LABELS  # noqa: E402
from src.research.store import ResearchStore  # noqa: E402
from src.research.textstats import analyze_concepts  # noqa: E402
from src.scaffold.difficulties import code_label, level_label  # noqa: E402
from src.scaffold.policy import PolicyState, PriorHint, answer_fingerprint  # noqa: E402
from src.scaffold.service import ScaffoldService, build_scaffold_service  # noqa: E402
from src.ui import theme as T  # noqa: E402
from src.ui.content import (  # noqa: E402
    APP_NAME,
    APP_SUBTITLE,
    POSTTEST_PROMPT,
    POSTTEST_SCENARIO,
    POSTTEST_TASK,
    PRETEST_PROMPT,
    PRETEST_SCENARIO,
    PRETEST_TASK,
    STAGES,
)

st.set_page_config(
    page_title=f"{APP_NAME} · {APP_SUBTITLE}",
    page_icon="🌱",
    layout="centered",
    initial_sidebar_state="expanded",
)
T.inject_theme()
SETTINGS = get_settings()

STAGE_LABELS = [stage["label"] for stage in STAGES]

MAX_CHAIN_NODES = 8
MAX_CHAIN_NODE_CHARS = 200
MAX_CHAIN_TOTAL_CHARS = 2000


def _research_db_path() -> str:
    """研究库路径：与研究者工作台一致，避免两端读写不同文件。"""
    raw = os.getenv("CREATIVE_THINKING_DB", "").strip()
    if raw:
        return raw
    return str(PROJECT_ROOT / "data" / "research.db")


# --------------------------------------------------------------------------- #
# 基础设施
# --------------------------------------------------------------------------- #
@st.cache_resource(show_spinner=False)
def _store() -> ResearchStore:
    return ResearchStore(db_path=_research_db_path())


def _service(source: str) -> ScaffoldService:
    key = f"scaffold_{source}"
    if key not in st.session_state:
        st.session_state[key] = build_scaffold_service(source, config=SETTINGS)
    return st.session_state[key]


def _init_state() -> None:
    defaults = {
        "mode": None,
        "stage": "welcome",
        "session": None,          # dict: study_id / participant_id / code / group
        "training_run": None,
        "pretest_run": None,
        "posttest_run": None,
        "hint": {},               # module -> result dict
        "attempts": {},           # module -> int
        "demo_stage": 0,
        "demo_prior": {},         # module -> list[(code, level, fingerprint)]
        "stage_index": None,
        "control_notice": None,
        "demo_done": False,
    }
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)


def _reset(keep: str | None = None) -> None:
    for key in list(st.session_state.keys()):
        if key.startswith("scaffold_") and keep != "scaffold":
            st.session_state.pop(key, None)
    for key in (
        "mode", "stage", "session", "training_run", "pretest_run", "posttest_run",
        "hint", "attempts", "demo_stage", "demo_prior", "stage_index",
        "control_notice", "demo_done",
    ):
        st.session_state.pop(key, None)
    # 文本输入框的 key 也一并清掉，避免下一轮看到上一轮内容
    for key in [item for item in st.session_state if item.startswith("answer_")]:
        st.session_state.pop(key, None)
    _init_state()


def _char_count(text: str) -> int:
    return len("".join((text or "").split()))


def _participant_runs(store: ResearchStore, session: dict) -> list:
    return [
        item.run
        for item in store.list_runs(
            session["study_id"], participant_code=session["code"], limit=200
        )
    ]


def _resolve_stage(store: ResearchStore, session: dict) -> tuple[str, object | None]:
    runs = _participant_runs(store, session)
    by_phase: dict[str, object] = {}
    for run in runs:
        if run.status == "abandoned":
            continue
        current = by_phase.get(run.phase)
        if current is None or (run.completed_at or "") >= (current.completed_at or ""):
            by_phase[run.phase] = run
    if "posttest" in by_phase and by_phase["posttest"].status == "completed":
        return "done", by_phase["posttest"]
    if "training" in by_phase and by_phase["training"].status == "completed":
        return "posttest", by_phase["training"]
    if "pretest" in by_phase and by_phase["pretest"].status == "completed":
        return "training", by_phase["pretest"]
    if "pretest" in by_phase:
        return "pretest", by_phase["pretest"]
    return "pretest", None


def _training_index(store: ResearchStore, run_id: str) -> int:
    for index, stage in enumerate(STAGES):
        if store.latest_response(run_id, f"{stage['module']}_final") is None:
            return index
    return len(STAGES)


# --------------------------------------------------------------------------- #
# 侧栏
# --------------------------------------------------------------------------- #
def render_sidebar() -> None:
    with st.sidebar:
        st.markdown(f"### 🌱 {APP_NAME}")
        st.caption(APP_SUBTITLE)
        st.divider()
        if st.session_state.mode == "demo":
            st.markdown("**演示体验**")
            st.caption("不会写入研究数据；AI 支架使用离线模拟，可完整体验流程。")
        elif st.session_state.mode == "research":
            session = st.session_state.session or {}
            st.markdown(f"**参与者编号**：`{session.get('code', '-')}`")
            st.caption("你的作答会以编号形式记录，用于研究分析，不含姓名。")
            st.markdown("**已完成**")
            store = _store()
            done = [
                label
                for label, phase in (("前测", "pretest"), ("训练", "training"), ("迁移后测", "posttest"))
                if _has_completed(store, session, phase)
            ]
            st.caption(" · ".join(done) if done else "尚未完成任何阶段")
        st.divider()
        st.caption("做题时可以先写关键词，再改成一两句完整的话。没有标准答案。")
        if st.button("重新开始", use_container_width=True):
            _reset()
            st.rerun()


def _has_completed(store: ResearchStore, session: dict, phase: str) -> bool:
    if not session:
        return False
    for run in _participant_runs(store, session):
        if run.phase == phase and run.status == "completed":
            return True
    return False


# --------------------------------------------------------------------------- #
# 欢迎页
# --------------------------------------------------------------------------- #
def render_welcome() -> None:
    T.hero(APP_NAME, "把“看到现象”变成“说清道理、提出好问题”的一次练习。", "科学问题创造性思维训练")
    T.card(
        "<div class='scene-title'>这里会发生什么？</div>"
        "<div class='scene-text'>你会围绕一个生活现象，分三步练习：先把想法铺开，"
        "再把想法连成因果链，最后提出一个可以探究的问题。"
        "遇到卡住时，系统会先给一点提示，尽量让你自己想出来。</div>",
        soft=True,
    )

    col1, col2 = st.columns(2)
    with col1:
        if st.button("直接体验（约 8 分钟）", type="primary", use_container_width=True):
            _reset()
            st.session_state.mode = "demo"
            st.session_state.stage = "training"
            st.session_state.training_run = "demo"
            st.rerun()
    with col2:
        st.caption("研究参与者请使用研究者发放的编号进入。")

    with st.expander("我是研究参与者"):
        store = _store()
        studies = [study for study in store.list_studies() if study.status != "archived"]
        if not studies:
            T.notice("还没有已建立的研究。请研究者先在研究端创建研究并录入参与者编号。")
            return
        options = {f"{study.title}（{study.id[:6]}）": study for study in studies}
        chosen = st.selectbox("选择研究", list(options))
        code = st.text_input("参与者编号", placeholder="例如 P001", max_chars=30)
        if st.button("进入研究", use_container_width=True):
            study = options[chosen]
            participant = store.find_participant(study.id, code)
            if participant is None:
                st.error("没有找到这个编号。请确认编号是否正确，或联系研究者。")
                return
            session = {
                "study_id": study.id,
                "participant_id": participant.id,
                "code": participant.participant_code,
                "group": participant.group_name,
            }
            st.session_state.mode = "research"
            st.session_state.session = session
            stage, _ = _resolve_stage(store, session)
            st.session_state.stage = stage
            st.rerun()


# --------------------------------------------------------------------------- #
# 前测 / 后测
# --------------------------------------------------------------------------- #
def _single_shot(
    *,
    phase: str,
    title: str,
    scenario_text: str,
    prompt: str,
    task_id: str,
    next_stage: str,
) -> None:
    session = st.session_state.session
    store = _store()
    if session is None:
        st.error("会话已失效，请返回首页重新进入。")
        return

    st.caption("这一步没有 AI 提示，请独立完成。")
    T.scenario(title, scenario_text, tag="请先读一遍情境，再开始作答。")
    answer = st.text_area(
        "你的回答",
        key=f"answer_{phase}",
        height=260,
        placeholder="可以分三小段写：概念、因果链、问题。",
    )
    count = _char_count(answer)
    st.caption(f"已写 {count} 字。建议至少写 40 字，把三个部分都覆盖到。")

    if st.button("提交并继续", type="primary", use_container_width=True):
        if count < 10:
            st.warning("内容还太少，再补充一些再提交。")
            return
        run = store.start_or_resume_run(
            session["study_id"],
            session["participant_id"],
            phase,
            task_id,
            scenario_title=title,
        )
        store.save_response(run.id, "final_answer", answer, duration_seconds=None)
        store.log_event(
            run.id,
            f"{phase}.submit",
            "phase_submit",
            metadata={"chars": count},
        )
        store.complete_run(run.id)
        st.session_state.stage = next_stage
        st.rerun()


def render_pretest() -> None:
    T.steps(["前测", "训练", "迁移后测"], 0)
    T.hero("前测：先看看你现在的想法", "独立完成，不需要 AI 帮忙。这一步帮助研究者了解起点。", "前测")
    _single_shot(
        phase="pretest",
        title="苹果切开后为什么会变色？",
        scenario_text=PRETEST_SCENARIO,
        prompt=PRETEST_PROMPT,
        task_id=PRETEST_TASK,
        next_stage="training",
    )


def render_posttest() -> None:
    T.steps(["前测", "训练", "迁移后测"], 2)
    T.hero("迁移后测：换一个情境试试", "这次没有 AI 提示。看看你能不能把方法用到新问题上。", "迁移后测")
    _single_shot(
        phase="posttest",
        title="铁钉为什么会生锈？",
        scenario_text=POSTTEST_SCENARIO,
        prompt=POSTTEST_PROMPT,
        task_id=POSTTEST_TASK,
        next_stage="done",
    )


# --------------------------------------------------------------------------- #
# 训练
# --------------------------------------------------------------------------- #
def _scaffold_source() -> str:
    if st.session_state.mode == "research":
        session = st.session_state.session
        study = _store().get_study(session["study_id"])
        source = str(study.config.get("scaffold_source", "mock"))
        return source if source in {"real", "mock"} else "mock"
    return "mock"


def _is_ai_group() -> bool:
    if st.session_state.mode != "research":
        return True
    session = st.session_state.session
    store = _store()
    study = store.get_study(session["study_id"])
    mode = str(study.config.get("support_condition", "by_group"))
    participant = store.get_participant(session["participant_id"])
    group = participant.group_name
    if mode == "ai":
        return True
    if mode == "no_ai":
        return False
    if group == "experiment":
        return True
    if group == "control":
        return False
    return str(study.config.get("unassigned_condition", "no_ai")) != "no_ai"


def _training_run_id() -> str:
    session = st.session_state.session
    store = _store()
    run = store.start_or_resume_run(
        session["study_id"],
        session["participant_id"],
        "training",
        PRETEST_TASK,
        scenario_title="苹果切开后为什么会变色？",
    )
    return run.id


def _show_hint(module: str) -> None:
    payload = st.session_state.hint.get(module)
    if not payload:
        return
    code = payload.get("code", "NONE")
    level = int(payload.get("level", 0) or 0)
    meta = "如果已有思路，可以先按自己的方式继续写" if level <= 0 else level_label(level)
    if payload.get("duplicate"):
        meta += "（同一回答重复求助，保持原层级）"
    T.hint_card(
        payload.get("message", ""),
        level=level,
        code_label=code_label(code) if code and code != "NONE" else "",
        meta=meta,
    )


def _split_chain_text(text):
    """按行拆分粘贴的逻辑链，去掉空行和行首尾空白；不补写任何内容。"""
    return [line.strip() for line in str(text).splitlines() if line.strip()]


def _normalize_chain(nodes):
    return "\n".join(node.strip() for node in nodes if node and node.strip())


def _chain_state(key, initial_text=""):
    state_key = f"chain_{key}"
    if state_key not in st.session_state:
        nodes = _split_chain_text(initial_text)
        st.session_state[state_key] = {
            "nodes": (nodes or [""])[:MAX_CHAIN_NODES], "mode": "nodes", "gen": 0,
        }
    return st.session_state[state_key]


def _chain_errors(nodes):
    cleaned = [node.strip() for node in nodes if node and node.strip()]
    errors = []
    if len(cleaned) < 2:
        errors.append("至少需要 2 个节点。")
    if len(cleaned) > MAX_CHAIN_NODES:
        errors.append(f"最多 {MAX_CHAIN_NODES} 个节点。")
    if any(len(node) > MAX_CHAIN_NODE_CHARS for node in cleaned):
        errors.append(f"单个节点不要超过 {MAX_CHAIN_NODE_CHARS} 字。")
    if len(_normalize_chain(cleaned)) > MAX_CHAIN_TOTAL_CHARS:
        errors.append(f"整条逻辑链不要超过 {MAX_CHAIN_TOTAL_CHARS} 字。")
    return errors


def _render_logic_chain_editor(module, key, initial_text=""):
    state = _chain_state(key, initial_text)
    gen = state["gen"]
    for i in range(len(state["nodes"])):
        widget_key = f"ln_{key}_{gen}_{i}"
        if widget_key in st.session_state:
            state["nodes"][i] = st.session_state[widget_key]
    st.markdown(
        "<div class='lab-tip'>每个节点写一步，节点之间会自动用“↓”连接。"
        "只写你自己的推理，系统不会补写内容。</div>",
        unsafe_allow_html=True,
    )

    if state["mode"] == "nodes":
        for i, node in enumerate(state["nodes"]):
            st.markdown(f"<div class='lab-chain-step'>节点 {i + 1}</div>", unsafe_allow_html=True)
            cols = st.columns([0.72, 0.09, 0.09, 0.10])
            state["nodes"][i] = cols[0].text_area(
                f"节点 {i + 1}", value=node, key=f"ln_{key}_{gen}_{i}",
                height=74, label_visibility="collapsed", placeholder="写一步…",
            )
            if cols[1].button("↑", key=f"up_{key}_{gen}_{i}", disabled=(i == 0), help="上移"):
                state["nodes"][i - 1], state["nodes"][i] = state["nodes"][i], state["nodes"][i - 1]
                state["gen"] += 1
                st.rerun()
            if cols[2].button("↓", key=f"down_{key}_{gen}_{i}",
                              disabled=(i == len(state["nodes"]) - 1), help="下移"):
                state["nodes"][i + 1], state["nodes"][i] = state["nodes"][i], state["nodes"][i + 1]
                state["gen"] += 1
                st.rerun()
            if cols[3].button("删除", key=f"del_{key}_{gen}_{i}"):
                state["nodes"].pop(i)
                if not state["nodes"]:
                    state["nodes"] = [""]
                state["gen"] += 1
                st.rerun()
            if i < len(state["nodes"]) - 1:
                st.markdown("<div class='lab-chain-arrow'>↓</div>", unsafe_allow_html=True)

        add_col, text_col = st.columns(2)
        if add_col.button("＋ 添加节点", key=f"add_{key}_{gen}",
                          disabled=len(state["nodes"]) >= MAX_CHAIN_NODES):
            state["nodes"].append("")
            state["gen"] += 1
            st.rerun()
        if text_col.button("粘贴整链 / 文本模式", key=f"text_{key}_{gen}"):
            state["mode"] = "text"
            state["gen"] += 1
            st.rerun()
    else:
        edited = st.text_area(
            "整条逻辑链（每行一个节点）", value="\n".join(state["nodes"]), key=f"lt_{key}_{gen}",
            height=180, help="每行写一步，保存时会按行拆成节点。",
        )
        st.caption(f"当前 {len(_split_chain_text(edited))} 个节点，整链 {len(edited)} 字。")
        cols = st.columns(2)
        if cols[0].button("按行拆分为节点", key=f"parse_{key}_{gen}"):
            parsed = _split_chain_text(edited)
            if len(parsed) > MAX_CHAIN_NODES:
                st.warning(f"最多 {MAX_CHAIN_NODES} 个节点。")
            else:
                state["nodes"] = parsed or [""]
                state["mode"] = "nodes"
                state["gen"] += 1
                st.rerun()
        if cols[1].button("返回节点编辑", key=f"back_{key}_{gen}"):
            state["nodes"] = _split_chain_text(edited) or [""]
            state["mode"] = "nodes"
            state["gen"] += 1
            st.rerun()

    nodes = [node.strip() for node in state["nodes"] if node and node.strip()]
    if nodes:
        preview = "\n".join(("" if i == 0 else "↓\n") + node for i, node in enumerate(nodes))
        st.markdown("<div class='lab-label'>规范化预览（提交时按这个顺序保存）</div>", unsafe_allow_html=True)
        st.markdown(
            f"<div class='lab-chain-preview'>{html.escape(preview).replace(chr(10), '<br>')}</div>",
            unsafe_allow_html=True,
        )
    errors = _chain_errors(state["nodes"])
    if errors:
        st.caption("提交前还差一点：" + " ".join(errors))
    else:
        st.caption(f"共 {len(nodes)} 个节点，整链 {len(_normalize_chain(nodes))} 字。")
    return _normalize_chain(state["nodes"])


def render_training() -> None:
    if st.session_state.mode == "research" and st.session_state.session is None:
        _reset()
        st.rerun()

    if st.session_state.mode == "demo":
        T.steps(STAGE_LABELS, st.session_state.get("demo_stage", 0))
    else:
        T.steps(["前测", "训练", "迁移后测"], 1)

    store = _store() if st.session_state.mode == "research" else None
    run_id = "demo"
    if store is not None:
        run_id = st.session_state.training_run or _training_run_id()
        st.session_state.training_run = run_id

    if st.session_state.mode == "demo":
        index = int(st.session_state.get("demo_stage", 0))
    else:
        if st.session_state.get("stage_index") is None:
            st.session_state.stage_index = _training_index(store, run_id)
        index = int(st.session_state.stage_index)

    if index >= len(STAGES):
        if store is not None:
            run = store.get_run(run_id)
            if run.status != "completed":
                store.complete_run(run_id)
            st.session_state.stage = "posttest"
            st.rerun()
        _render_demo_summary()
        return

    stage = STAGES[index]
    module = stage["module"]
    notice = st.session_state.get("control_notice")
    if notice:
        T.notice("已记录。对照一下：你的表达里，有没有一个具体的条件或原因还没有说清楚？")
        st.session_state.control_notice = None
    T.hero(stage["title"], "先自己写，卡住了再求助；提示会尽量只给一点点。", stage["label"])
    T.scenario("情境：苹果切开后为什么会变色？", PRETEST_SCENARIO)

    ai = _is_ai_group()
    widget_key = f"answer_{module}_{run_id}"
    is_chain = module == "logic" and ai

    st.markdown(f"**{stage['prompt']}**")
    if is_chain:
        answer = _render_logic_chain_editor(module, widget_key)
    else:
        answer = st.text_area(
            "写下你的想法",
            key=widget_key,
            height=170,
            placeholder=stage["placeholder"],
        )
    count = _char_count(answer)
    st.caption(f"已写 {count} 字（建议至少 {stage['min_chars']} 字）。")
    if st.session_state.hint.get(module):
        _show_hint(module)

    chain_problem = is_chain and bool(_chain_errors(_split_chain_text(answer)))
    if ai:
        col_a, col_b, col_c = st.columns([1.25, 1.15, 1])
        with col_a:
            ask = st.button("看看我卡在哪里", type="primary", use_container_width=True, key=f"ask_{module}")
        with col_b:
            more = st.button("再给一点提示", use_container_width=True, key=f"more_{module}")
        with col_c:
            submit = st.button("提交这一阶段", use_container_width=True, key=f"done_{module}")
        if ask or more:
            if chain_problem:
                T.notice("先把逻辑链整理成至少 2 个非空节点，提示才看得准。")
                return
            if count < stage["min_chars"]:
                T.notice(f"再多写一点（至少 {stage['min_chars']} 字），提示才看得准。")
                return
            _assess_stage(
                module=module, answer=answer, run_id=run_id, stage=stage,
                request_more=more, store=store,
            )
    else:
        submit = st.button("提交这一阶段", type="primary", use_container_width=True, key=f"done_{module}")

    if submit:
        if chain_problem:
            T.notice("逻辑链至少需要 2 个非空节点，或检查是否超过节点数 / 字数上限。")
            return
        if count < stage["min_chars"]:
            T.notice(f"再多写一点（至少 {stage['min_chars']} 字）再提交。")
            return
        _next_stage(answer=answer, module=module, run_id=run_id, store=store, index=index, control=not ai)


def _assess_stage(
    *,
    module: str,
    answer: str,
    run_id: str,
    stage: dict,
    request_more: bool,
    store: ResearchStore | None,
) -> None:
    service = _service(_scaffold_source())
    step_key = module
    if store is not None:
        store.save_response(run_id, step_key, answer)
        store.log_event(
            run_id,
            f"{module}.attempt.{int(time.time() * 1000)}",
            "answer_attempt",
            step_key=step_key,
            metadata={"module": module, "request_more": request_more, "chars": _char_count(answer)},
        )
        state = store.build_policy_state(
            run_id, step_key, module, answer, allowed=True, request_more=request_more
        )
    else:
        prior = tuple(
            PriorHint(code=code, level=level, answer_fingerprint=fingerprint)
            for code, level, fingerprint in st.session_state.demo_prior.get(module, [])
        )
        state = PolicyState(
            module=module,
            prior_hints=prior,
            request_kind="request_more" if request_more else "auto",
            current_fingerprint=answer_fingerprint(answer),
            allowed=True,
        )
    try:
        result = service.assess(
            module=module,
            answer_text=answer,
            state=state,
            task_prompt=stage["prompt"],
            scenario_title="苹果切开后为什么会变色？",
        )
    except Exception:  # noqa: BLE001 - 学生端永不因提示失败中断
        T.notice("提示暂时没有生成成功，请先把想法写下来，稍后再试。")
        return
    st.session_state.hint[module] = {
        "code": result.code,
        "level": result.level,
        "message": result.message,
        "duplicate": result.duplicate,
        "source": result.source,
    }
    if store is not None:
        store.save_hint(run_id, step_key, result, answer_text=answer, requested_more=request_more)
    else:
        history = st.session_state.demo_prior.setdefault(module, [])
        if result.code != "NONE":
            history.append((result.code, result.level, answer_fingerprint(answer)))
    st.rerun()


def _next_stage(
    *,
    answer: str,
    module: str,
    run_id: str,
    store: ResearchStore | None,
    index: int,
    control: bool,
) -> None:
    if store is not None:
        store.save_response(run_id, f"{module}_final", answer)
        store.log_event(
            run_id,
            f"{module}.stage_submit",
            "stage_submit",
            step_key=module,
            metadata={"module": module},
        )
    st.session_state.hint.pop(module, None)
    if control:
        st.session_state.control_notice = "pending"
    if st.session_state.mode == "demo":
        st.session_state["demo_stage"] = index + 1
        st.rerun()
        return
    st.session_state.stage_index = index + 1
    if index + 1 < len(STAGES):
        st.rerun()
        return
    store.complete_run(run_id)
    st.session_state.stage = "posttest"
    st.rerun()


def _render_demo_summary() -> None:
    st.balloons()
    T.hero("完成啦，你已经走完一轮思维训练", "从发散想法，到连成因果链，再到提出可探究的问题。", "训练完成")
    concept_answer = st.session_state.get("answer_concept", "")
    analysis = analyze_concepts(concept_answer)
    T.stats(
        [
            ("写下的概念", len(analysis.concepts)),
            ("覆盖角度", analysis.category_count),
            ("完成的阶段", "3 / 3"),
        ]
    )
    if analysis.concepts:
        T.chips([f"{c}" for c in analysis.concepts[:10]])
    T.card(
        "<div class='scene-title'>接下来可以怎么练？</div>"
        "<div class='scene-text'>换一个生活现象，再走一遍三步：先铺开概念，再连因果链，"
        "最后提出一个能测量、能比较的问题。真正有用的不是记住答案，而是这套想问题的顺序。</div>",
        soft=True,
    )
    if st.button("再体验一次", type="primary", use_container_width=True):
        for key in [k for k in st.session_state if k.startswith("answer_")]:
            st.session_state.pop(key, None)
        st.session_state["demo_stage"] = 0
        st.session_state.hint = {}
        st.rerun()
    st.caption("想以研究参与者身份体验？请返回首页，用研究者发放的编号进入。")


# --------------------------------------------------------------------------- #
# 结束页
# --------------------------------------------------------------------------- #
def render_done() -> None:
    session = st.session_state.session or {}
    st.balloons()
    T.hero("全部完成，谢谢你的认真参与", "你的每次修改和提问都已记录。研究者会根据编号分析数据。", "研究完成")
    T.card(
        f"<div class='scene-title'>参与者编号：{session.get('code', '-')}</div>"
        "<div class='scene-text'>请把这个页面给研究者确认，或直接关闭浏览器。"
        "如果你还想再练一遍，可以点击侧栏的“重新开始”（不会删除已提交的数据）。</div>",
        soft=True,
    )


# --------------------------------------------------------------------------- #
# 入口
# --------------------------------------------------------------------------- #
def main() -> None:
    _init_state()
    render_sidebar()
    stage = st.session_state.stage

    if stage == "welcome":
        render_welcome()
    elif stage == "pretest":
        if st.session_state.session is None:
            _reset()
            st.rerun()
        render_pretest()
    elif stage == "training":
        render_training()
    elif stage == "posttest":
        render_posttest()
    elif stage == "done":
        render_done()
    else:
        _reset()
        st.rerun()


main()