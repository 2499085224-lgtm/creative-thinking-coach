"""学生端：科学问题创造性思维训练。

运行：streamlit run coach_app.py / start_student.bat
- 演示模式：无需编号，三个训练阶段 + 模拟 AI 支架；
- 研究模式：用研究者发放的参与者编号进入，按“前测 → 训练 → 迁移后测”推进，
  所有作答、提示与事件写入研究数据库。

界面：顶部任务导航 + 左右双栏工作区（情境 / 作答），无固定侧栏。
"""

from __future__ import annotations

import html
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from datetime import datetime, timezone

import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import get_settings  # noqa: E402
from src.research import access  # noqa: E402
from src.research.codes import load_or_create_pepper  # noqa: E402
from src.research.store import ResearchStore  # noqa: E402
from src.research.submission import (  # noqa: E402
    collect as collect_submission,
    finalize as finalize_submission,
    package_filename,
    package_text,
)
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


def _now() -> str:
    """UTC ISO 时间戳，用于会话起点与阶段计时。"""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@st.cache_resource(show_spinner=False)
def _entry_pepper() -> str:
    """参与码哈希密钥：优先环境变量，否则生成到 data/entry_pepper.txt。"""

    raw = os.getenv("CT_ENTRY_PEPPER", "").strip()
    if raw:
        return raw
    return load_or_create_pepper(PROJECT_ROOT / "data")


# --------------------------------------------------------------------------- #
# 基础设施
# --------------------------------------------------------------------------- #
@st.cache_resource(show_spinner=False)
def _store() -> ResearchStore:
    return ResearchStore(db_path=_research_db_path())


def _open_entry_policy(store: ResearchStore) -> access.OpenEntryPolicy | None:
    """默认放开编号：任何编号都能进入；设 CT_OPEN_ENTRY=0 可恢复名单校验。"""

    if os.getenv("CT_OPEN_ENTRY", "1").strip().lower() in {"0", "false", "no", "off"}:
        return None
    external = os.getenv("CT_OPEN_STUDY", "").strip()
    study = store.find_study_by_external_id(external) if external else None
    if study is None:
        studies = store.list_studies()
        study = studies[0] if studies else None
    if study is None:
        study = store.create_study(
            "自由编号研究",
            description="学生直接输入编号时自动归档的研究，可随时改用预生成名单。",
            external_id="open-entry",
            actor="student",
        )
    return access.OpenEntryPolicy(
        study_id=study.id,
        default_group=os.getenv("CT_OPEN_GROUP", "experiment").strip() or "experiment",
        control_prefix=os.getenv("CT_CONTROL_PREFIX", "C").strip(),
    )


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
        # 单入口与数据回收
        "token": None,
        "pretest_order": None,
        "item_index": 0,
        "item_started": 0.0,
        "stage_started": 0.0,
        "stage_logged": set(),
        "package": None,
        "package_name": "",
        "upload_state": None,
        "downloaded": False,
        "started_at": "",
        "draft_saved": {},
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
        "token", "pretest_order", "item_index", "item_started", "stage_started",
        "stage_logged", "package", "package_name", "upload_state", "downloaded",
        "started_at", "draft_saved",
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
            token = st.session_state.get("token")
            if token:
                try:
                    access.logout(_store(), token)
                except Exception:  # noqa: BLE001 - 退出失败不应卡住页面
                    pass
            _reset()
            st.rerun()
    st.markdown(
        '<div style="border-bottom:1px solid #E5E7EB;margin:-2px 0 16px"></div>',
        unsafe_allow_html=True,
    )


# --------------------------------------------------------------------------- #
# 欢迎页
# --------------------------------------------------------------------------- #
def _enter_session(store: ResearchStore, result) -> None:
    participant = result.participant
    session = {
        "study_id": participant.study_id,
        "participant_id": participant.id,
        "code": participant.participant_code,
        "group": participant.group_name,
        "mode": participant.mode,
        "token": result.token,
        "session_token_hash": access.session_token_hash(result.token or ""),
    }
    st.session_state.mode = "research"
    st.session_state.session = session
    st.session_state.token = result.token
    st.session_state.started_at = _now()
    stage, _ = _resolve_stage(store, session)
    st.session_state.stage = stage
    _goto_stage_start(stage)


def _goto_stage_start(stage: str) -> None:
    """进入新阶段时重置单页内的项目进度与计时。"""

    st.session_state.item_index = 0
    st.session_state.item_started = time.time()
    st.session_state.stage_started = time.time()
    st.session_state.package = None


def _research_entry() -> None:
    store = _store()
    open_entry = _open_entry_policy(store)
    st.markdown(
        '<div class="entry-title">参与者入口</div>'
        '<div class="entry-sub">输入研究者发给你的编号（字母或数字均可）。'
        "编号只用于匹配前后测，不含姓名。</div>",
        unsafe_allow_html=True,
    )
    session = st.session_state.get("session")
    if session and not session.get("study_id"):
        # 兼容旧版本残留在 session_state 里的登录结构。
        st.session_state.pop("session", None)
        st.session_state.pop("token", None)
        st.session_state.pop("stage", None)
        session = None
    if session:
        group_label = {"experiment": "实验组", "control": "对照组"}.get(
            session.get("group", ""), "未分组"
        )
        st.markdown(
            f'<div class="entry-current">当前登录：编号 {T.esc(session.get("code", "—"))} · '
            f"{group_label}</div>",
            unsafe_allow_html=True,
        )
        col_continue, col_switch = st.columns([1, 1])
        if col_continue.button("继续上次进度", type="primary", key="entry_continue",
                               use_container_width=True):
            stage, _ = _resolve_stage(store, session)
            st.session_state.stage = stage
            _goto_stage_start(stage)
            st.rerun()
        if col_switch.button("换一个编号", key="entry_switch", use_container_width=True):
            _reset()
            st.rerun()
        return

    code = st.text_input(
        "编号",
        placeholder="例如 K7Q2-M9X4 或 12",
        max_chars=24,
        key="entry_code_input",
        label_visibility="collapsed",
    )
    # “接管旧窗口”的确认要跨 rerun 生效：BUSY 状态持久化，按钮独立渲染。
    busy_message = st.session_state.get("entry_busy_message")
    if busy_message:
        T.notice(busy_message)
        if st.button("在这里继续（结束另一个窗口）", key="entry_force", use_container_width=True):
            raw = (st.session_state.get("last_entry_code") or code or "").strip()
            try:
                forced = access.login(store, raw, _entry_pepper(), force=True, open_entry=open_entry)
            except Exception:  # noqa: BLE001
                forced = None
            if forced is not None and forced.status == access.STATUS_OK and forced.participant is not None:
                st.session_state.pop("entry_busy_message", None)
                _enter_session(store, forced)
                st.rerun()
            st.error(forced.message if forced is not None else "暂时无法进入，请稍后重试。")

    if st.button("进入实验", type="primary", key="entry_go", use_container_width=True):
        raw = (code or "").strip()
        if not raw:
            st.warning("请先输入编号。")
            return
        st.session_state["last_entry_code"] = raw
        try:
            result = access.login(store, raw, _entry_pepper(), open_entry=open_entry)
        except Exception:  # noqa: BLE001 - 入口永不把内部异常暴露给学生
            st.error("暂时无法进入，请稍后重试或联系研究者。")
            return
        if result.status == access.STATUS_OK and result.participant is not None:
            st.session_state.pop("entry_busy_message", None)
            _enter_session(store, result)
            st.rerun()
        elif result.status == access.STATUS_LOCKED:
            st.error(result.message)
        elif result.status == access.STATUS_BUSY:
            st.session_state["entry_busy_message"] = result.message
            st.rerun()
        elif result.status == access.STATUS_MALFORMED:
            st.error(result.message)
        else:
            st.error(result.message)
            remaining = int(result.remaining_attempts or 0)
            if remaining:
                st.caption(f"还可以尝试 {remaining} 次。")


def render_welcome() -> None:
    # 内部演示只允许研究者通过 ?demo=1 打开；学生入口只保留参与码。
    if st.query_params.get("demo") == "1" and st.session_state.mode is None:
        st.session_state.mode = "demo"
        st.session_state.stage = "training"
        st.session_state.training_run = "demo"
        st.rerun()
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
        st.markdown(
            '<div class="wl-note">大约需要 20–30 分钟，请在安静的环境里一次完成。'
            "中途关闭页面时，用同一个编号回来可以接着做。</div>",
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
# 前测 / 后测（三个独立项目）
# --------------------------------------------------------------------------- #
PRETEST_ITEMS = {
    "concept": {
        "label": "项目 1 / 3 · 概念解释",
        "title": "先说说：苹果切开后为什么会变色？",
        "prompt": "把你想到的原因、涉及的物质或条件写下来。想到多少写多少，不要求句子完整。",
        "placeholder": "例如：苹果里有某种物质，切开后接触空气……",
        "min_chars": 15,
        "height": 220,
    },
    "chain": {
        "label": "项目 2 / 3 · 因果链",
        "title": "把“苹果变色”的过程连成一条因果链",
        "prompt": "一步一行，每一步写一个环节。只写你自己的推理，系统不会补写内容。",
        "placeholder": "",
        "min_chars": 2,
        "height": 0,
    },
    "question": {
        "label": "项目 3 / 3 · 科学提问",
        "title": "围绕这个现象，提出一个可以探究的问题",
        "prompt": "问题要能用观察或实验来回答，最好能说清楚“改变什么、观察什么”。",
        "placeholder": "例如：不同品种的苹果切开后变色速度一样吗？",
        "min_chars": 10,
        "height": 180,
    },
}

POSTTEST_ITEMS = {
    "concept": {
        "label": "项目 1 / 3 · 概念解释",
        "title": "先说说：铁钉为什么会生锈？",
        "prompt": "把你想到的原因、涉及的物质或条件写下来。想到多少写多少，不要求句子完整。",
        "placeholder": "例如：铁钉放在潮湿的空气里……",
        "min_chars": 15,
        "height": 220,
    },
    "chain": {
        "label": "项目 2 / 3 · 因果链",
        "title": "把“铁钉生锈”的过程连成一条因果链",
        "prompt": "一步一行，每一步写一个环节。只写你自己的推理，系统不会补写内容。",
        "placeholder": "",
        "min_chars": 2,
        "height": 0,
    },
    "question": {
        "label": "项目 3 / 3 · 科学提问",
        "title": "围绕铁钉生锈，提出一个可以继续探究的问题",
        "prompt": "问题要能用观察或实验来回答，最好能说清楚“改变什么、观察什么”。",
        "placeholder": "例如：盐水会比清水更快让铁钉生锈吗？",
        "min_chars": 10,
        "height": 180,
    },
}

ITEM_KIND = {"concept": "概念解释", "chain": "因果链", "question": "科学提问"}


def _item_order(phase: str, run_id: str) -> list[str]:
    if phase == "pretest":
        cached = st.session_state.get("pretest_order")
        if cached:
            return list(cached)
        order = ["concept", "chain", "question"]
        seed = sum(ord(char) for char in (run_id or "seed"))
        # 轻量确定性洗牌：同一参与者刷新后顺序不变，不同参与者大致均衡。
        for index in range(len(order) - 1, 0, -1):
            swap = (seed + index * 7) % (index + 1)
            order[index], order[swap] = order[swap], order[index]
        st.session_state.pretest_order = order
        return order
    return ["concept", "chain", "question"]


def _track_draft(run_id: str, step_key: str, text: str) -> None:
    """把学生修改过程按节流保存，供离线分析“每次修改”。"""

    text = str(text or "")
    if st.session_state.mode != "research" or len(text.strip()) < 5:
        return
    saved = st.session_state.draft_saved.get((run_id, step_key), (0.0, ""))
    now = time.time()
    last_at, last_text = saved
    if text == last_text or now - last_at < 2.5:
        return
    store = _store()
    step_label = step_key.split("_final")[0]
    store.save_response(run_id, f"draft_{step_label}", text)
    st.session_state.draft_saved[(run_id, step_key)] = (now, text)


def _multi_shot(
    *,
    phase: str,
    kicker: str,
    title: str,
    scenario_text: str,
    figure: str,
    next_stage: str,
    task_id: str,
) -> None:
    session = st.session_state.session
    store = _store()
    if session is None:
        st.error("会话已失效，请返回首页重新进入。")
        return

    run = store.start_or_resume_run(
        session["study_id"], session["participant_id"], phase, task_id,
        scenario_title=title,
    )
    st.session_state[f"{phase}_run"] = run.id
    if not st.session_state.get("started_at"):
        st.session_state.started_at = run.started_at
    if "item_started" not in st.session_state or st.session_state.item_started == 0.0:
        st.session_state.item_started = time.time()

    order = _item_order(phase, run.id)
    items = PRETEST_ITEMS if phase == "pretest" else POSTTEST_ITEMS

    def step_key(module: str) -> str:
        return f"{phase}_{module}_final"

    saved = {module: store.latest_response(run.id, step_key(module)) for module in order}
    resumed = st.session_state.get(f"{phase}_resume_run")
    if resumed != run.id:
        first_missing = next(
            (position for position, module in enumerate(order) if saved[module] is None),
            0,
        )
        st.session_state.item_index = first_missing
        st.session_state[f"{phase}_resume_run"] = run.id
        st.session_state.item_started = time.time()

    index = int(st.session_state.get("item_index") or 0)
    index = max(0, min(index, len(order) - 1))
    module = order[index]
    item = dict(items[module])
    item["label"] = f"项目 {index + 1} / {len(order)} · {ITEM_KIND[module]}"
    initial = saved[module].answer_text if saved[module] is not None else ""

    st.markdown('<div class="phase-bar">' + "".join(
        f'<span class="dot {"on" if position <= index else ""}"></span>'
        for position in range(len(order))
    ) + "</div>", unsafe_allow_html=True)

    left, right = st.columns([0.9, 1.1], gap="large")
    with left:
        T.scenario(title, scenario_text, tag="请先读一遍情境，再开始作答", figure=figure)
        st.markdown(
            f'<div class="task-box"><div class="t">{T.esc(item["label"])}</div>'
            f'<div class="task-title">{T.esc(item["title"])}</div>'
            f'<div class="b">{T.esc(item["prompt"])}</div></div>',
            unsafe_allow_html=True,
        )
        T.notice("这一步没有 AI 提示，请独立完成。研究者只看你的真实想法。", good=True)

    with right:
        if module == "chain":
            answer = _render_logic_chain_editor(f"{phase}_chain", f"{phase}_chain", initial)
        else:
            st.markdown(
                '<div class="editor-head"><span class="lbl">你的回答</span>'
                '<span class="sl-muted">按自己的节奏写</span></div>',
                unsafe_allow_html=True,
            )
            answer = st.text_area(
                item["title"],
                key=f"answer_{phase}_{module}",
                **({"value": initial} if f"answer_{phase}_{module}" not in st.session_state else {}),
                height=item["height"],
                placeholder=item["placeholder"],
                label_visibility="collapsed",
            )
        count = _char_count(answer)
        if module != "chain":
            st.markdown(
                f'<div class="count-line"><span>已写 {count} 字</span>'
                f'<span>建议至少 {item["min_chars"]} 字</span></div>',
                unsafe_allow_html=True,
            )
        _track_draft(run.id, f"{phase}_{module}_final", answer)

        label = "保存这一项，继续" if index + 1 < len(order) else "保存并完成这一阶段"
        if st.button(label, type="primary", use_container_width=True, key=f"{phase}_next_{module}"):
            if module == "chain":
                nodes = _split_chain_text(answer)
                if len(nodes) < 2:
                    T.notice("因果链至少需要 2 个步骤，先补充完整再继续。")
                    return
            elif count < item["min_chars"]:
                T.notice(f"再多写一点（至少 {item['min_chars']} 字）再继续。")
                return
            step_key = f"{phase}_{module}_final"
            duration = max(0.0, time.time() - float(st.session_state.item_started or time.time()))
            store.save_response(run.id, step_key, answer, duration_seconds=duration)
            store.log_event(
                run.id,
                f"{phase}.item.{module}",
                "item_submit",
                step_key=module,
                metadata={
                    "phase": phase,
                    "module": module,
                    "duration_seconds": round(duration, 1),
                    "order": index + 1,
                },
            )
            if index + 1 < len(order):
                st.session_state.item_index = index + 1
                st.session_state.item_started = time.time()
                st.rerun()
                return
            completed = store.complete_run(run.id)
            store.log_event(
                run.id,
                f"{phase}.complete",
                "stage_submit",
                metadata={"phase": phase, "duration_seconds": round(
                    max(0.0, time.time() - float(st.session_state.stage_started or time.time())), 1
                )},
            )
            st.session_state[f"{phase}_completed_at"] = completed.completed_at
            st.session_state.stage = next_stage
            _goto_stage_start(next_stage)
            st.rerun()


def render_pretest() -> None:
    _topbar(0)
    T.hero(
        "前测：先看看你现在的想法",
        "独立完成，不需要 AI 帮助。这一步帮助研究者了解你的起点。",
    )
    _multi_shot(
        phase="pretest",
        kicker="前测",
        title="苹果切开后为什么会变色？",
        scenario_text=PRETEST_SCENARIO,
        figure=art.apple_scene(),
        next_stage="training",
        task_id=PRETEST_TASK,
    )


def render_posttest() -> None:
    _topbar(2)
    T.hero(
        "迁移后测：换一个情境试试",
        "这次没有 AI 提示。看看你能不能把学到的方法用到新问题上。",
    )
    _multi_shot(
        phase="posttest",
        kicker="迁移后测",
        title="铁钉为什么会生锈？",
        scenario_text=POSTTEST_SCENARIO,
        figure=art.rust_scene(),
        next_stage="done",
        task_id=POSTTEST_TASK,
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
    if store is not None:
        marker = (run_id, index)
        if marker not in st.session_state.stage_logged:
            store.log_event(
                run_id,
                f"{module}.stage_enter",
                "stage_enter",
                step_key=module,
                metadata={"module": module, "index": index, "at": time.time()},
            )
            st.session_state.stage_logged.add(marker)
            st.session_state.stage_started = time.time()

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
        note = (
            "没有标准答案。先写下自己的理解，卡住时再点提示。"
            if ai
            else "没有标准答案。先写下自己的理解，独立完成这一阶段。"
        )
        st.markdown(f'<div class="wl-note">{T.esc(note)}</div>', unsafe_allow_html=True)

    with right:
        with st.container(border=True):
            answer = _render_stage_editor(stage, widget_key, ai)
        count = _char_count(answer)
        chain_problem = is_chain and bool(_chain_errors(_split_chain_text(answer)))
        if store is not None and not is_chain:
            _track_draft(run_id, f"{module}_final", answer)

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
                no_stuck = not payload or str(payload.get("code", "NONE")) == "NONE"
                more = st.button(
                    "再给一点提示", use_container_width=True, key=f"more_{module}",
                    disabled=not payload or no_stuck,
                    help=(
                        "先点“看看我卡在哪里”"
                        if not payload
                        else "当前没有检测到明显卡点，可以直接提交，或再补充一点想法"
                        if no_stuck
                        else "在同一个困难上再具体一点"
                    ),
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
    duration = max(0.0, time.time() - float(st.session_state.get("stage_started") or time.time()))
    if store is not None:
        store.save_response(run_id, f"{module}_final", answer, duration_seconds=duration)
        store.log_event(
            run_id,
            f"{module}.stage_submit",
            "stage_submit",
            step_key=module,
            metadata={"module": module, "duration_seconds": round(duration, 1)},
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
    store.log_event(
        run_id,
        "training.complete",
        "stage_submit",
        metadata={"phase": "training", "stages": len(STAGES)},
    )
    st.session_state.stage = "posttest"
    _goto_stage_start("posttest")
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


def _ensure_package() -> dict | None:
    """完成页只生成一次快照，重复刷新不会改动已交卷内容。"""

    cached = st.session_state.get("package")
    if cached:
        return cached
    session = st.session_state.get("session") or {}
    if not session:
        return None
    store = _store()
    try:
        study = store.get_study(session["study_id"])
        participant = store.get_participant(session["participant_id"])
    except Exception:  # noqa: BLE001
        return None

    # 已交卷的参与者：永远返回同一份快照与字节，换设备/刷新/补发都不重算。
    existing = None
    try:
        existing = store.submission_for_participant(participant.id)
    except Exception:  # noqa: BLE001
        existing = None
    if existing is not None:
        try:
            payload = json.loads(existing.payload_json)
        except (TypeError, ValueError):
            payload = None
        if isinstance(payload, dict):
            st.session_state.package = payload
            st.session_state.package_name = package_filename(
                study,
                participant,
                str((payload.get("meta") or {}).get("completed_at", "")),
                str((payload.get("meta") or {}).get("submission_id", "")),
            )
            return payload

    payload = collect_submission(
        store,
        study,
        participant,
        session_id=str(session.get("session_token_hash", ""))[:12],
        pretest_order=st.session_state.get("pretest_order") or None,
        started_at=st.session_state.get("started_at") or "",
        completed_at=st.session_state.get("posttest_completed_at") or "",
    )
    payload["meta"]["participant_code"] = participant.participant_code
    submitted = uuid.uuid4().hex[:16]
    payload = finalize_submission(payload, submission_id=submitted)
    submission_id = payload["meta"]["submission_id"]
    integrity = payload.get("integrity", {}).get("sha256", submission_id)
    try:
        store.save_submission(
            submission_id=submission_id,
            study_id=study.id,
            participant_id=participant.id,
            batch_id=participant.batch_id,
            group_name=participant.group_name,
            mode=participant.mode,
            schema_version=payload["meta"]["schema_version"],
            app_version=payload["meta"]["app_version"],
            completed_at=payload["meta"]["completed_at"],
            status="complete" if payload["validation"]["ok"] else "incomplete",
            payload_sha256=integrity,
            payload_json=package_text(payload),
        )
    except Exception:  # noqa: BLE001
        # 已有快照且内容不同：以第一次交卷为准，绝不覆盖；学生拿到的仍是原文件。
        try:
            existing = store.submission_for_participant(participant.id)
            if existing is not None:
                original = json.loads(existing.payload_json)
                if isinstance(original, dict):
                    payload = original
                    submission_id = str(payload["meta"]["submission_id"])
        except Exception:  # noqa: BLE001 - 快照失败不阻止学生下载
            pass
    st.session_state.package = payload
    st.session_state.package_name = package_filename(
        study, participant, payload["meta"]["completed_at"], submission_id
    )
    return payload


def _upload_package(url: str, payload: dict) -> tuple[bool, int, dict, str]:
    body = package_text(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "X-Participant": str(payload.get("meta", {}).get("participant_id", "")),
        "X-Submission": str(payload.get("meta", {}).get("submission_id", "")),
    }
    token = os.getenv("CT_UPLOAD_TOKEN", "").strip()
    if token:
        headers[os.getenv("CT_UPLOAD_TOKEN_HEADER", "X-Upload-Token").strip() or "X-Upload-Token"] = token
    request = urllib.request.Request(url, data=body, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            raw = response.read().decode("utf-8", "replace")
            try:
                receipt = json.loads(raw) if raw else {}
            except ValueError:
                receipt = {"raw": raw[:500]}
            return True, int(response.status), receipt if isinstance(receipt, dict) else {}, ""
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:300]
        return False, int(error.code), {}, detail or str(error)
    except Exception as error:  # noqa: BLE001 - 网络失败必须可解释且不丢数据
        return False, 0, {}, str(error)[:300]


def _mark_downloaded() -> None:
    """每次点击下载都记一次，研究者可据此判断学生是否真正拿到文件。"""

    payload = st.session_state.get("package") or {}
    submission_id = (payload.get("meta") or {}).get("submission_id")
    if not submission_id:
        return
    try:
        _store().record_download(str(submission_id))
    except Exception:  # noqa: BLE001 - 计数失败不影响下载
        pass


def _upload_url() -> str:
    """上传地址：环境变量 > data/upload_endpoint.txt（双击收件服务时写入）> 研究配置。"""
    env = os.getenv("CT_UPLOAD_URL", "").strip()
    if env:
        return env
    endpoint = PROJECT_ROOT / "data" / "upload_endpoint.txt"
    if endpoint.exists():
        try:
            text = endpoint.read_text(encoding="utf-8").strip()
            if text:
                return text
        except OSError:
            pass
    study_id = (st.session_state.session or {}).get("study_id")
    if study_id:
        try:
            return str((_store().get_study(study_id).config or {}).get("upload_url", "")).strip()
        except Exception:  # noqa: BLE001
            return ""
    return ""


def render_done() -> None:
    session = st.session_state.session or {}
    _topbar(3)
    payload = _ensure_package()
    st.markdown(
        f'<div class="finish">{art.complete_scene()}'
        '<div class="sl-kicker">实验完成</div>'
        "<h1>全部完成，谢谢你的认真参与</h1>"
        "<p>你的思考过程已经保存。请下载数据文件并发给研究者；"
        "文件里只有研究编号，没有姓名。</p>"
        f'<div class="meta">{T.code_chip(session.get("code", "-"), "编号")}</div>'
        "</div>",
        unsafe_allow_html=True,
    )

    if payload is None:
        T.notice("数据文件生成失败。请把参与码告诉研究者，由研究者从本地记录中恢复。")
        return

    meta = payload["meta"]
    errors = payload.get("validation", {}).get("errors") or []
    timing = payload.get("timing", {}).get("total_seconds", 0)
    minutes = max(0, round(int(timing or 0) / 60))
    hints = len(payload.get("ai_interactions") or [])
    revisions = len(payload.get("revision_history") or [])
    cells = "".join(
        f'<div class="data-card"><div class="k">{T.esc(label)}</div>'
        f'<div class="v">{T.esc(value)}</div></div>'
        for label, value in (
            ("编号", str(meta.get("participant_id", ""))),
            ("用时", f"{minutes} 分钟"),
            ("提示次数", str(hints)),
            ("修改记录", str(revisions)),
        )
    )
    st.markdown(f'<div class="done-stats">{cells}</div>', unsafe_allow_html=True)

    if errors:
        T.notice("数据自检发现待补充项：" + "；".join(errors[:3]))
    else:
        st.markdown(
            '<div class="ok-line">数据自检通过：前测、训练、后测与过程记录齐全。</div>',
            unsafe_allow_html=True,
        )

    st.markdown('<div class="done-title">第一步：下载你的实验数据</div>', unsafe_allow_html=True)
    st.markdown(
        '<div class="wl-note done-note">下载后把文件发给研究者（微信 / 邮件 / 学习平台均可）。'
        "文件名里已经带有你的研究编号。</div>",
        unsafe_allow_html=True,
    )
    _dl_left, dl_mid, _dl_right = st.columns([1, 1.6, 1])
    with dl_mid:
        st.download_button(
            "下载我的实验数据（JSON）",
            data=package_text(payload),
            file_name=st.session_state.get("package_name") or "experiment.json",
            mime="application/json",
            type="primary",
            use_container_width=True,
            key="download_package",
            on_click=_mark_downloaded,
        )

    upload_url = _upload_url()
    st.markdown('<div class="done-title">第二步：把数据交给研究者</div>', unsafe_allow_html=True)
    if upload_url:
        st.markdown(
            '<div class="wl-note done-note">如果网络正常，也可以直接上传；上传失败不影响下载，'
            "稍后仍可把文件发给研究者。</div>",
            unsafe_allow_html=True,
        )
        _up_left, up_mid, _up_right = st.columns([1, 1.6, 1])
        with up_mid:
            if st.button("上传给研究者", key="upload_package", use_container_width=True):
                ok, status, receipt, error = _upload_package(upload_url, payload)
                submission_id = str(meta.get("submission_id", ""))
                try:
                    _store().record_upload_attempt(
                        submission_id,
                        ok=ok,
                        http_status=status or None,
                        receipt=receipt,
                        error=error,
                    )
                except Exception:  # noqa: BLE001
                    pass
                st.session_state.upload_state = {
                    "ok": ok,
                    "status": status,
                    "receipt": receipt,
                    "error": error,
                }
        state = st.session_state.get("upload_state")
        if state:
            if state["ok"]:
                receipt_id = str((state.get("receipt") or {}).get("receipt_id", ""))
                st.success(f"上传成功（回执 {receipt_id or '已记录'}）。研究者已收到你的数据。")
            else:
                st.warning(
                    "这次没有上传成功。请确认网络后重试，或者直接下载文件发给研究者；"
                    "你的数据不会丢失。"
                )
                st.caption("如果反复失败，先下载上面的文件，再发给研究者即可。")
    else:
        st.markdown(
            '<div class="wl-note done-note">研究者没有开启在线收集：请下载上面的 JSON 文件，'
            "直接发给研究者即可。</div>",
            unsafe_allow_html=True,
        )

    st.markdown(
        '<div class="wl-note done-note" style="margin-top:14px">完成以上两步后可以关闭页面。'
        "如果还想再练一遍，用同一个参与码重新进入即可；已提交的数据不会删除。</div>",
        unsafe_allow_html=True,
    )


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