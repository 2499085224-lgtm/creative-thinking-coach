"""学生端：科学问题创造性思维训练。

运行：streamlit run coach_app.py / start_student.bat
- 演示模式：无需编号，三个训练阶段 + 模拟 AI 支架；
- 研究模式：用研究者发放的参与者编号进入，按“前测 → 训练 → 迁移后测”推进，
  所有作答、提示与事件写入研究数据库。

界面：顶部任务导航 + 左右双栏工作区（情境 / 作答），无固定侧栏。
"""

from __future__ import annotations

import html
import os
import sys
import time
from pathlib import Path

import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import get_settings  # noqa: E402
from src.research.store import ResearchStore  # noqa: E402
from src.research.textstats import analyze_concepts  # noqa: E402
from src.scaffold.difficulties import code_label, level_label  # noqa: E402
from src.scaffold.policy import PolicyState, PriorHint, answer_fingerprint  # noqa: E402
from src.scaffold.service import ScaffoldService, build_scaffold_service  # noqa: E402
from src.ui import illustrations as art  # noqa: E402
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
    page_icon="🔬",
    layout="wide",
    initial_sidebar_state="collapsed",
)
T.inject_theme("student")
SETTINGS = get_settings()

STAGE_LABELS = [stage["label"] for stage in STAGES]
PHASES = ["前测", "训练", "迁移后测"]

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
        "demo_stage": 0,
        "demo_prior": {},         # module -> list[(code, level, fingerprint)]
        "demo_answers": {},       # module -> 已提交答案（跨阶段保留，便于回看）
        "stage_index": None,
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
        "hint", "demo_stage", "demo_prior", "demo_answers", "stage_index", "demo_done",
    ):
        st.session_state.pop(key, None)
    # 文本输入框的 key 也一并清掉，避免下一轮看到上一轮内容
    for key in [item for item in st.session_state if item.startswith(("answer_", "ln_", "lt_"))]:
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


def _has_completed(store: ResearchStore, session: dict, phase: str) -> bool:
    if not session:
        return False
    for run in _participant_runs(store, session):
        if run.phase == phase and run.status == "completed":
            return True
    return False


# --------------------------------------------------------------------------- #
# 顶部导航
# --------------------------------------------------------------------------- #
def _topbar(active_phase: int | None, *, show_phases: bool = True) -> None:
    session = st.session_state.get("session") or {}
    phase_html = T.phase_stepper(PHASES, active_phase) if show_phases and active_phase is not None else ""
    left, middle, right, exit_col = st.columns([1.05, 1.55, 0.95, 0.45], vertical_alignment="center")
    with left:
        st.markdown(T.brand_block(size=26), unsafe_allow_html=True)
    with middle:
        st.markdown(phase_html or "", unsafe_allow_html=True)
    with right:
        if session.get("code"):
            st.markdown(
                f'<div style="text-align:right">{T.code_chip(session["code"])}</div>',
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                '<div style="text-align:right" class="sl-muted">演示体验 · 不记录研究数据</div>',
                unsafe_allow_html=True,
            )
    with exit_col:
        if st.button("退出", key="topbar_exit", type="tertiary", use_container_width=True):
            _reset()
            st.rerun()
    st.markdown(
        '<div style="border-bottom:1px solid #E5E7EB;margin:-2px 0 16px"></div>',
        unsafe_allow_html=True,
    )


# --------------------------------------------------------------------------- #
# 欢迎页
# --------------------------------------------------------------------------- #
def _research_entry() -> None:
    store = _store()
    studies = [study for study in store.list_studies() if study.status != "archived"]
    st.markdown(
        '<div class="entry-title">参与者入口</div>'
        '<div class="entry-sub">使用研究者发放的编号进入。编号只用于匹配前测与后测。</div>',
        unsafe_allow_html=True,
    )
    if not studies:
        T.notice("还没有已建立的研究。请研究者先在工作台创建研究并录入参与者编号。")
        return
    study = studies[0]
    if len(studies) > 1:
        options = {f"{item.title}（{item.id[:6]}）": item for item in studies}
        study = options[st.selectbox("选择研究", list(options), key="welcome_study")]
    code = st.text_input(
        "参与者编号", placeholder="例如 P001", max_chars=30, key="welcome_code"
    )
    if st.button("进入研究", key="welcome_enter", use_container_width=True):
        participant = store.find_participant(study.id, code.strip().upper())
        if participant is None:
            st.error("没有找到这个编号。请确认编号是否正确，或联系研究者。")
            return
        st.session_state.mode = "research"
        st.session_state.session = {
            "study_id": study.id,
            "participant_id": participant.id,
            "code": participant.participant_code,
            "group": participant.group_name,
        }
        stage, _ = _resolve_stage(store, st.session_state.session)
        st.session_state.stage = stage
        st.rerun()


def render_welcome() -> None:
    left, right = st.columns([1.08, 0.92], gap="large", vertical_alignment="center")
    with left:
        st.markdown(f'<div style="margin-bottom:26px">{T.brand_block(size=30)}</div>', unsafe_allow_html=True)
        st.markdown('<div class="wl-kicker">初中科学 · 探究思维训练</div>', unsafe_allow_html=True)
        st.markdown(
            '<div class="wl-title">把好奇心，<br>练成<em>科学思维</em></div>',
            unsafe_allow_html=True,
        )
        st.markdown(
            '<div class="wl-desc">围绕一个生活现象，先把想法铺开，再连成因果链，'
            "最后提出一个可以探究的问题。卡住时，思维助手只给一点点方向，"
            "尽量让你自己想出来。</div>",
            unsafe_allow_html=True,
        )
        st.markdown(
            '<div class="wl-points">'
            f'<span class="wl-point">{art.icon("nodes", 16)}先铺开想法</span>'
            f'<span class="wl-point">{art.icon("list", 16)}再连成因果链</span>'
            f'<span class="wl-point">{art.icon("search", 16)}最后提出好问题</span>'
            "</div>",
            unsafe_allow_html=True,
        )
        if st.button("直接体验（约 8 分钟）", type="primary", key="demo_start"):
            _reset()
            st.session_state.mode = "demo"
            st.session_state.stage = "training"
            st.session_state.training_run = "demo"
            st.rerun()
        st.markdown(
            '<div class="wl-note">演示体验使用模拟 AI 回复，不会写入研究数据库。</div>',
            unsafe_allow_html=True,
        )
        with st.container(border=True):
            _research_entry()
    with right:
        st.markdown(f'<div class="wl-scene">{art.welcome_scene()}</div>', unsafe_allow_html=True)
        st.markdown(
            '<div class="wl-note" style="text-align:center">你的作答只以编号形式保存，不含姓名。</div>',
            unsafe_allow_html=True,
        )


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
    figure: str,
) -> None:
    session = st.session_state.session
    store = _store()
    if session is None:
        st.error("会话已失效，请返回首页重新进入。")
        return

    left, right = st.columns([0.9, 1.1], gap="large")
    with left:
        T.scenario(
            title,
            scenario_text,
            tag="请先读一遍情境，再开始作答",
            figure=figure,
        )
        T.task_box(prompt, title="这一次要完成")
        T.notice("这一步没有 AI 提示，请独立完成。研究者只看你的真实想法。", good=True)
    with right:
        st.markdown('<div class="editor-head"><span class="lbl">你的回答</span>'
                    '<span class="sl-muted">大概 10 分钟</span></div>', unsafe_allow_html=True)
        answer = st.text_area(
            "你的回答",
            key=f"answer_{phase}",
            height=330,
            placeholder="可以分三小段写：先写概念，再写因果链，最后写问题。",
            label_visibility="collapsed",
        )
        count = _char_count(answer)
        st.markdown(
            f'<div class="count-line"><span>已写 {count} 字</span>'
            "<span>建议至少 40 字，把三部分都写到</span></div>",
            unsafe_allow_html=True,
        )
        if st.button("提交并继续", type="primary", use_container_width=True, key=f"submit_{phase}"):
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
            store.log_event(run.id, f"{phase}.submit", "phase_submit", metadata={"chars": count})
            store.complete_run(run.id)
            st.session_state.stage = next_stage
            st.rerun()


def render_pretest() -> None:
    _topbar(0)
    T.hero(
        "前测：先看看你现在的想法",
        "独立完成，不需要 AI 帮助。这一步帮助研究者了解你的起点。",
    )
    _single_shot(
        phase="pretest",
        title="苹果切开后为什么会变色？",
        scenario_text=PRETEST_SCENARIO,
        prompt=PRETEST_PROMPT,
        task_id=PRETEST_TASK,
        next_stage="training",
        figure=art.apple_scene(),
    )


def render_posttest() -> None:
    _topbar(2)
    T.hero(
        "迁移后测：换一个情境试试",
        "这次没有 AI 提示。看看你能不能把学到的方法用到新问题上。",
    )
    _single_shot(
        phase="posttest",
        title="铁钉为什么会生锈？",
        scenario_text=POSTTEST_SCENARIO,
        prompt=POSTTEST_PROMPT,
        task_id=POSTTEST_TASK,
        next_stage="done",
        figure=art.rust_scene(),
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


def _hint_payload(module: str) -> dict:
    return st.session_state.hint.get(module) or {}


def _prior_text(module: str, run_id: str) -> str:
    """读取已提交的上一阶段内容，只用于学生回看，不参与提示生成。"""

    store = _store() if st.session_state.mode == "research" else None
    if store is not None:
        record = store.latest_response(run_id, f"{module}_final")
        if record is not None:
            return record.answer_text
    demo_answers = st.session_state.get("demo_answers") or {}
    if module in demo_answers:
        return str(demo_answers[module])
    return str(st.session_state.get(f"answer_{module}_{run_id}", ""))


def _split_chain_text(text: str) -> list[str]:
    """按行拆分粘贴的逻辑链，去掉空行和行首尾空白；不补写任何内容。"""
    return [line.strip() for line in str(text).splitlines() if line.strip()]


def _normalize_chain(nodes) -> str:
    return "\n".join(node.strip() for node in nodes if node and node.strip())


def _chain_state(key: str, initial_text: str = "") -> dict:
    state_key = f"chain_{key}"
    if state_key not in st.session_state:
        nodes = _split_chain_text(initial_text)
        st.session_state[state_key] = {
            "nodes": (nodes or [""])[:MAX_CHAIN_NODES], "mode": "nodes", "gen": 0,
        }
    return st.session_state[state_key]


def _chain_errors(nodes) -> list[str]:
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


def _render_logic_chain_editor(module: str, key: str, initial_text: str = "") -> str:
    state = _chain_state(key, initial_text)
    gen = state["gen"]
    for i in range(len(state["nodes"])):
        widget_key = f"ln_{key}_{gen}_{i}"
        if widget_key in st.session_state:
            state["nodes"][i] = st.session_state[widget_key]

    st.markdown(
        '<div class="chain-hint">每个节点写一步，节点之间会自动用“↓”连接。'
        "只写你自己的推理，系统不会补写内容。</div>",
        unsafe_allow_html=True,
    )

    if state["mode"] == "nodes":
        for i, node in enumerate(state["nodes"]):
            head = st.columns([1, 0.16, 0.16, 0.30], vertical_alignment="center")
            head[0].markdown(
                f'<div class="chain-badge">{art.icon("nodes", 13)} 节点 {i + 1}</div>',
                unsafe_allow_html=True,
            )
            if head[1].button("↑", key=f"up_{key}_{gen}_{i}", disabled=(i == 0),
                              help="上移", use_container_width=True):
                state["nodes"][i - 1], state["nodes"][i] = state["nodes"][i], state["nodes"][i - 1]
                state["gen"] += 1
                st.rerun()
            if head[2].button("↓", key=f"down_{key}_{gen}_{i}",
                              disabled=(i == len(state["nodes"]) - 1), help="下移",
                              use_container_width=True):
                state["nodes"][i + 1], state["nodes"][i] = state["nodes"][i], state["nodes"][i + 1]
                state["gen"] += 1
                st.rerun()
            if head[3].button("删除这一步", key=f"del_{key}_{gen}_{i}", use_container_width=True):
                state["nodes"].pop(i)
                if not state["nodes"]:
                    state["nodes"] = [""]
                state["gen"] += 1
                st.rerun()
            state["nodes"][i] = st.text_area(
                f"节点 {i + 1}", value=node, key=f"ln_{key}_{gen}_{i}",
                height=76, label_visibility="collapsed", placeholder="写一步…",
            )
            if i < len(state["nodes"]) - 1:
                st.markdown(
                    '<div class="chain-arrow"><span class="line"></span>↓<span class="line"></span></div>',
                    unsafe_allow_html=True,
                )

        add_col, text_col = st.columns(2)
        if add_col.button("＋ 添加节点", key=f"add_{key}_{gen}",
                          disabled=len(state["nodes"]) >= MAX_CHAIN_NODES,
                          use_container_width=True):
            state["nodes"].append("")
            state["gen"] += 1
            st.rerun()
        if text_col.button("粘贴整链 / 文本模式", key=f"text_{key}_{gen}",
                           use_container_width=True):
            state["mode"] = "text"
            state["gen"] += 1
            st.rerun()
    else:
        edited = st.text_area(
            "整条逻辑链（每行一个节点）", value="\n".join(state["nodes"]),
            key=f"lt_{key}_{gen}", height=190,
            help="每行写一步，保存时会按行拆成节点。",
        )
        st.markdown(
            f'<div class="count-line"><span>当前 {len(_split_chain_text(edited))} 个节点</span>'
            f"<span>整链 {len(edited)} 字</span></div>",
            unsafe_allow_html=True,
        )
        cols = st.columns(2)
        if cols[0].button("按行拆分为节点", key=f"parse_{key}_{gen}", use_container_width=True):
            parsed = _split_chain_text(edited)
            if len(parsed) > MAX_CHAIN_NODES:
                st.warning(f"最多 {MAX_CHAIN_NODES} 个节点。")
            else:
                state["nodes"] = parsed or [""]
                state["mode"] = "nodes"
                state["gen"] += 1
                st.rerun()
        if cols[1].button("返回节点编辑", key=f"back_{key}_{gen}", use_container_width=True):
            state["nodes"] = _split_chain_text(edited) or [""]
            state["mode"] = "nodes"
            state["gen"] += 1
            st.rerun()

    nodes = [node.strip() for node in state["nodes"] if node and node.strip()]
    if nodes:
        preview = "\n".join(("" if i == 0 else "↓\n") + node for i, node in enumerate(nodes))
        st.markdown('<div class="chain-hint" style="margin-top:4px">规范化预览（提交时按这个顺序保存）</div>',
                    unsafe_allow_html=True)
        st.markdown(
            f'<div class="chain-preview">{html.escape(preview).replace(chr(10), "<br>")}</div>',
            unsafe_allow_html=True,
        )
    errors = _chain_errors(state["nodes"])
    if errors:
        st.markdown(f'<div class="count-line"><span>提交前还差一点：{" ".join(errors)}</span></div>',
                    unsafe_allow_html=True)
    else:
        st.markdown(
            f'<div class="count-line"><span>共 {len(nodes)} 个节点</span>'
            f"<span>整链 {len(_normalize_chain(nodes))} 字</span></div>",
            unsafe_allow_html=True,
        )
    return _normalize_chain(state["nodes"])


def _show_hint(module: str) -> None:
    payload = _hint_payload(module)
    if not payload:
        return
    code = str(payload.get("code", "NONE"))
    level = int(payload.get("level", 0) or 0)
    observed, direction, next_step = T.split_feedback(str(payload.get("message", "")))
    meta_parts = []
    if code and code != "NONE":
        meta_parts.append(code_label(code))
    if level > 0:
        meta_parts.append(level_label(level))
    if payload.get("duplicate"):
        meta_parts.append("与上次回答相同，保持原层级")
    if payload.get("source"):
        meta_parts.append("离线模拟" if payload.get("source") == "mock" else "AI 生成")
    T.assistant_panel(
        level=level,
        observed=observed,
        direction=direction,
        next_step=next_step,
        meta=" · ".join(meta_parts),
    )


def _render_stage_editor(stage: dict, widget_key: str, ai: bool) -> str:
    module = stage["module"]
    if module == "logic":
        return _render_logic_chain_editor(module, widget_key)

    st.markdown(
        f'<div class="editor-head"><span class="lbl">写下你的想法</span>'
        f'<span class="sl-muted">{stage["label"]}</span></div>',
        unsafe_allow_html=True,
    )
    answer = st.text_area(
        "写下你的想法",
        key=widget_key,
        height=250 if module == "concept" else 210,
        placeholder=stage["placeholder"],
        label_visibility="collapsed",
    )
    count = _char_count(answer)
    st.markdown(
        f'<div class="count-line"><span>已写 {count} 字</span>'
        f'<span>建议至少 {stage["min_chars"]} 字</span></div>',
        unsafe_allow_html=True,
    )
    if module == "concept" and count:
        analysis = analyze_concepts(answer)
        if analysis.concepts:
            chips = "".join(
                f'<span class="concept-chip">{T.esc(item)}</span>'
                for item in analysis.concepts[:8]
            )
            more = len(analysis.concepts) - min(8, len(analysis.concepts))
            if more > 0:
                chips += f'<span class="concept-chip more">+{more}</span>'
            st.markdown(f'<div class="concept-chips">{chips}</div>', unsafe_allow_html=True)
    return answer


def render_training() -> None:
    if st.session_state.mode == "research" and st.session_state.session is None:
        _reset()
        st.rerun()

    if st.session_state.mode == "demo":
        _topbar(None, show_phases=False)
        index = int(st.session_state.get("demo_stage", 0))
        store = None
        run_id = "demo"
    else:
        _topbar(1)
        store = _store()
        run_id = st.session_state.training_run or _training_run_id()
        st.session_state.training_run = run_id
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

    T.steps(STAGE_LABELS, index)
    stage = STAGES[index]
    module = stage["module"]
    ai = _is_ai_group()
    widget_key = f"answer_{module}_{run_id}"
    # 公平性：逻辑链编辑器是基础作答方式，两组都开放；只有“提示”是实验操纵。
    is_chain = module == "logic"

    left, right = st.columns([0.86, 1.14], gap="large")
    with left:
        if module == "concept":
            T.scenario(
                "苹果切开后为什么会变色？",
                PRETEST_SCENARIO,
                tag="先把能想到的都写下来，不急着组织句子",
                figure=art.apple_scene(),
            )
        else:
            T.scenario(
                "苹果切开后为什么会变色？",
                PRETEST_SCENARIO,
                tag="回到情境，检查你的推理有没有漏掉条件",
            )
        task_html = (
            f'<div class="task-box"><div class="t">{T.esc(stage["label"])}</div>'
            f'<div class="task-title">{T.esc(stage["title"])}</div>'
            f'<div class="b">{T.esc(stage["prompt"])}</div></div>'
        )
        st.markdown(task_html, unsafe_allow_html=True)

        if module == "logic":
            concepts = _prior_text("concept", run_id)
            if concepts:
                T.prior_box("你上一阶段写下的概念", concepts)
        elif module == "question":
            concepts = _prior_text("concept", run_id)
            chain = _prior_text("logic", run_id)
            if concepts or chain:
                combined = []
                if concepts:
                    combined.append("概念：" + concepts)
                if chain:
                    combined.append("因果链：" + chain)
                T.prior_box("你前面的思考（可回看）", "\n".join(combined))
        st.markdown(
            '<div class="wl-note">没有标准答案。先写下自己的理解，再考虑是否求助。</div>',
            unsafe_allow_html=True,
        )

    with right:
        with st.container(border=True):
            answer = _render_stage_editor(stage, widget_key, ai)
        count = _char_count(answer)
        chain_problem = is_chain and bool(_chain_errors(_split_chain_text(answer)))

        payload = _hint_payload(module)
        if ai and payload:
            _show_hint(module)

        if ai:
            st.markdown('<div style="height:2px"></div>', unsafe_allow_html=True)
            col_a, col_b, col_c = st.columns([0.9, 0.95, 1.15])
            with col_a:
                ask = st.button(
                    "看看我卡在哪里", use_container_width=True, key=f"ask_{module}",
                    help="根据你现在的作答，找出一处最值得先动的困难",
                )
            with col_b:
                more = st.button(
                    "再给一点提示", use_container_width=True, key=f"more_{module}",
                    disabled=not payload,
                    help="在同一个困难上再具体一点" if payload else "先点“看看我卡在哪里”",
                )
            with col_c:
                submit = st.button(
                    "提交这一阶段", type="primary", use_container_width=True, key=f"done_{module}"
                )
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
            submit = st.button(
                "提交这一阶段", type="primary", use_container_width=True, key=f"done_{module}"
            )
            st.markdown(
                '<div class="wl-note" style="margin-top:6px">独立完成，提交后进入下一步。'
                "先把想法写清楚，比写得漂亮更重要。</div>",
                unsafe_allow_html=True,
            )

        if submit:
            if chain_problem:
                T.notice("逻辑链至少需要 2 个非空节点，或检查是否超过节点数 / 字数上限。")
                return
            if count < stage["min_chars"]:
                T.notice(f"再多写一点（至少 {stage['min_chars']} 字）再提交。")
                return
            _next_stage(answer=answer, module=module, run_id=run_id, store=store, index=index)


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
    if st.session_state.mode == "demo":
        st.session_state.setdefault("demo_answers", {})[module] = answer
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


# --------------------------------------------------------------------------- #
# 结束页
# --------------------------------------------------------------------------- #
def _render_demo_summary() -> None:
    concept_answer = st.session_state.get("demo_answers", {}).get("concept", "")
    analysis = analyze_concepts(concept_answer)
    st.markdown(
        f'<div class="finish">{art.complete_scene()}'
        '<div class="sl-kicker">训练完成</div>'
        "<h1>你已经走完一轮思维训练</h1>"
        "<p>从发散想法，到连成因果链，再到提出可探究的问题。"
        "真正有用的不是记住答案，而是这套想问题的顺序。</p>"
        "</div>",
        unsafe_allow_html=True,
    )
    if analysis.concepts:
        pills = "".join(
            f'<span class="chip">{T.esc(str(item))}</span>' for item in analysis.concepts[:10]
        )
        st.markdown(
            f'<div class="recap"><div class="recap-t">这一轮你写下的概念</div>'
            f'<div class="chips">{pills}</div></div>',
            unsafe_allow_html=True,
        )
    col1, col2, col3 = st.columns([0.4, 0.6, 0.4])
    with col2:
        if st.button("再体验一次", type="primary", use_container_width=True, key="demo_again"):
            for key in [k for k in st.session_state if k.startswith(("answer_", "ln_", "lt_"))]:
                st.session_state.pop(key, None)
            st.session_state["demo_stage"] = 0
            st.session_state["demo_answers"] = {}
            st.session_state.hint = {}
            st.rerun()
    st.caption("想以研究参与者身份体验？请返回首页，用研究者发放的编号进入。")


def render_done() -> None:
    session = st.session_state.session or {}
    _topbar(3)
    st.markdown(
        f'<div class="finish">{art.complete_scene()}'
        '<div class="sl-kicker">研究完成</div>'
        "<h1>全部完成，谢谢你的认真参与</h1>"
        "<p>你的每次修改和提问都已记录。研究者会根据编号分析数据，"
        "不会使用你的姓名。请把这个页面给研究者确认，或直接关闭浏览器。</p>"
        f'<div class="meta">{T.code_chip(session.get("code", "-"), "参与者编号")}</div>'
        "</div>",
        unsafe_allow_html=True,
    )
    st.caption("如果还想再练一遍，可以退出后重新进入；已经提交的数据不会被删除。")


# --------------------------------------------------------------------------- #
# 入口
# --------------------------------------------------------------------------- #
def main() -> None:
    _init_state()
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