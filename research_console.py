"""研究者工作台：研究设置、参与者、记录、双评、AI 评分、统计与导出。

启动：streamlit run research_console.py
"""

from __future__ import annotations

import json
import os
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import streamlit as st

from src.research import analysis
from src.research.ai_scoring import AI_RATER_ID, AIScoringError, score_run_with_ai
from src.research.rubrics import DEFAULT_RUBRICS, TRANSFER_RUBRIC_ID
from src.research.store import (
    DuplicateParticipantError,
    ResearchStore,
    ResearchValidationError,
    ScoreValidationError,
    validate_participant_code,
)
from src.ui import theme as T

RUBRICS = {rubric.id: rubric for rubric in DEFAULT_RUBRICS}

PAGE_TITLE = "思维实验室 · 研究者工作台"
PROJECT_DIR = Path(__file__).resolve().parent


# --------------------------------------------------------------------------- #
# 基础设施
# --------------------------------------------------------------------------- #
@st.cache_resource(show_spinner=False)
def _store(db_path: str) -> ResearchStore:
    return ResearchStore(db_path=db_path)


def _db_file() -> Path:
    raw = os.getenv("CREATIVE_THINKING_DB", "").strip()
    return Path(raw) if raw else PROJECT_DIR / "data" / "research.db"


def get_store() -> ResearchStore:
    return _store(str(_db_file()))


DEFAULT_PASSCODE = "866530"


def _passcode_required() -> str:
    """研究者口令：默认 866530，可用 RESEARCH_CONSOLE_PASSCODE 覆盖；显式设为空串可关闭。"""

    for name in ("RESEARCH_CONSOLE_PASSCODE", "RESEARCH_CONSOLE_ACCESS_CODE"):
        raw = os.getenv(name)
        if raw is not None:
            return raw.strip()
    return DEFAULT_PASSCODE


def _gate() -> bool:
    """设置了口令时必须先通过口令；本机未设置口令时显示提醒。"""

    required = _passcode_required()
    if not required:
        return True
    if st.session_state.get("rc_unlocked"):
        return True
    _, center, _ = st.columns([1, 0.96, 1])
    with center:
        st.markdown("<div style='height:8vh'></div>", unsafe_allow_html=True)
        with st.container(border=True):
            st.markdown(
                f'<div style="display:flex;justify-content:center;padding:10px 0 2px">'
                f"{T.brand_block('研究者工作台', '研究管理与评分', 24)}</div>", unsafe_allow_html=True
            )
            st.markdown(
                '<div class="login-kicker">RESEARCH CONSOLE</div>'
                '<div class="login-title">研究者登录</div>'
                '<div class="login-sub">本工作台包含参与者编码、作答与评分数据，仅限研究团队使用。</div>',
                unsafe_allow_html=True,
            )
            with st.form("rc_login", border=False):
                code = st.text_input(
                    "访问口令", type="password", placeholder="请输入访问口令",
                    label_visibility="collapsed", key="rc_pass",
                )
                if st.form_submit_button("进入工作台", type="primary", use_container_width=True):
                    if code == required:
                        st.session_state.rc_unlocked = True
                        st.rerun()
                    else:
                        st.error("口令不正确。")
        st.markdown(
            '<div class="login-foot" style="text-align:center">口令由研究负责人设定；'
            "演示环境默认口令见项目说明，正式研究请先修改。</div>",
            unsafe_allow_html=True,
        )
    return False


def _study_options() -> dict[str, str]:
    studies = get_store().list_studies()
    return {f"{s.title}（{s.id[:6]}，{s.status}）": s.id for s in studies}


def _selected_study_id() -> str | None:
    options = _study_options()
    if not options:
        return None
    current = st.session_state.get("rc_study")
    if current not in options.values():
        current = next(iter(options.values()))
        st.session_state.rc_study = current
    labels = {v: k for k, v in options.items()}
    chosen = st.sidebar.selectbox(
        "当前研究", options=list(labels.values()), index=list(labels).index(current),
        label_visibility="collapsed",
    )
    st.session_state.rc_study = options[chosen]
    return options[chosen]


def _study():
    sid = st.session_state.get("rc_study")
    return get_store().get_study(sid) if sid else None


def _write_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _download(name: str, text: str, mime: str) -> None:
    st.download_button(
        "下载 " + name,
        data=text.encode("utf-8-sig") if name.endswith(".csv") else text.encode("utf-8"),
        file_name=name,
        mime=mime,
        width="content",
    )


def _group_badge(group: str) -> str:
    return {"experiment": "实验组", "control": "对照组"}.get(group, "未分组")


def _fmt_time(raw: str | None) -> str:
    if not raw:
        return "—"
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt.astimezone().strftime("%m-%d %H:%M")
    except ValueError:
        return raw


def _page_header(title: str, subtitle: str, kicker: str = "研究者工作台") -> None:
    meta = []
    study = _study()
    if study is not None:
        status = {"active": "进行中", "recruiting": "招募中", "archived": "已归档"}.get(study.status, study.status)
        meta.append(f'<span class="status-pill ok">{T.esc(status)} · {T.esc(study.title)}</span>')
    if _passcode_required():
        meta.append('<span class="status-pill">口令保护中</span>')
    T.page_header(title, subtitle, eyebrow=kicker, meta_html="".join(meta))


# --------------------------------------------------------------------------- #
# 概览
# --------------------------------------------------------------------------- #
def page_overview() -> None:
    study = _study()
    if study is None:
        _page_header("还没有研究", "先在「研究设置」里新建一个研究，再开始收集数据。")
        return
    _page_header(study.title, study.description or "研究概览与进度。", "概览")
    store = get_store()
    stats = store.stats(study.id)
    T.stats(
        [
            ("参与者", stats.participants, "已登记编码"),
            ("实验组", stats.experiment, "有 AI 支架"),
            ("对照组", stats.control, "无 AI 支架"),
            ("已完成运行", stats.completed_runs, "至少有 1 个阶段完成"),
            ("总运行", stats.total_runs, "含未完成"),
        ]
    )
    st.write("")
    left, right = st.columns([1.22, 1], gap="large")
    with left:
        T.section_title("各阶段完成情况", "按研究阶段与分组统计")
        rows = []
        phase_order = {"pretest": 0, "training": 1, "posttest": 2}
        for phase, groups in sorted(
            stats.runs_by_phase.items(), key=lambda item: phase_order.get(item[0], 9)
        ):
            rows.append(
                {
                    "阶段": {"pretest": "前测", "training": "训练", "posttest": "后测"}.get(phase, phase),
                    "实验组": groups.get("experiment", 0),
                    "对照组": groups.get("control", 0),
                    "未分组": groups.get("unassigned", 0),
                }
            )
        if rows:
            st.dataframe(rows, hide_index=True, width="stretch")
        else:
            T.empty_state("还没有运行记录", "参与者第一次进入任务后，这里会出现完成情况。")
    with right:
        T.section_title("提示使用", "训练阶段请求的提示条数")
        levels = {
            str(k): v for k, v in (stats.hint_levels or {}).items() if int(k) >= 1
        }
        if levels:
            chart_rows = [{"提示级别": f"{k} 级", "条数": v} for k, v in sorted(levels.items())]
            st.vega_lite_chart(
                chart_rows,
                {
                    "mark": {"type": "bar", "cornerRadiusEnd": 4, "color": T.PALETTE["brand"]},
                    "encoding": {
                        "x": {"field": "提示级别", "type": "ordinal", "axis": {"labelAngle": 0, "title": None}},
                        "y": {"field": "条数", "type": "quantitative", "axis": {"title": None, "grid": True}},
                        "tooltip": ["提示级别", "条数"],
                    },
                    "height": 190,
                },
                use_container_width=True,
            )
        else:
            T.empty_state("暂无提示记录", "学生请求提示后，这里会显示各层级的使用量。")
    st.write("")
    T.section_title("最近操作", "研究者工作台的审计日志")
    entries = store.audit_entries(limit=12)
    if entries:
        st.dataframe(
            [
                {
                    "时间": _fmt_time(e.created_at),
                    "操作": e.action,
                    "对象": e.target_type,
                    "详情": json.dumps(e.detail, ensure_ascii=False)[:80],
                }
                for e in entries
            ],
            hide_index=True,
            width="stretch",
        )
    else:
        st.caption("暂无操作记录。")


# --------------------------------------------------------------------------- #
# 研究设置
# --------------------------------------------------------------------------- #
def page_setup() -> None:
    _page_header("研究设置", "创建研究、分配批次、配置支架来源与分组规则。", "设置")
    store = get_store()
    with st.expander("新建研究", expanded=not bool(store.list_studies())):
        with st.form("create_study"):
            title = st.text_input("研究名称", value="科学问题创造性思维训练 · 2026 秋季")
            desc = st.text_area("研究说明", value="前测 → 训练（实验组 AI 支架 / 对照组无 AI）→ 迁移后测。", height=70)
            c1, c2 = st.columns(2)
            with c1:
                source = st.selectbox(
                    "训练支架来源", ["mock", "real"], index=0,
                    format_func=lambda v: {"mock": "模拟 AI（演示/联调）", "real": "真实模型（研究使用）"}[v],
                    help="mock 用于课堂演示与联调；real 调用真实模型并遵守分层策略。",
                )
            with c2:
                mode = st.selectbox(
                    "分组规则",
                    ["by_group", "ai", "no_ai"],
                    format_func=lambda v: {"by_group": "按参与者分组（推荐）", "ai": "全部使用 AI", "no_ai": "全部不使用 AI"}[v],
                )
            submitted = st.form_submit_button("创建研究", type="primary")
        if submitted:
            study = store.create_study(
                title.strip(),
                description=desc.strip(),
                config={"scaffold_source": source, "support_condition": mode},
            )
            st.session_state.rc_study = study.id
            st.success(f"研究已创建：{study.title}")
            st.rerun()

    study = _study()
    if study is None:
        return
    st.divider()
    left, right = st.columns([1.1, 1])
    with left:
        T.section_title("研究信息")
        with st.form("study_info"):
            title = st.text_input("名称", value=study.title)
            desc = st.text_area("说明", value=study.description, height=80)
            status = st.selectbox(
                "状态",
                ["draft", "active", "closed"],
                index=["draft", "active", "closed"].index(study.status)
                if study.status in {"draft", "active", "closed"}
                else 0,
                format_func=lambda v: {"draft": "筹备中", "active": "进行中", "closed": "已结束"}[v],
            )
            saved = st.form_submit_button("保存", type="secondary")
        if saved:
            store.update_study(study.id, title=title.strip(), description=desc.strip(), status=status)
            st.success("已保存。")
            st.rerun()

    with right:
        T.section_title("支架与分组配置")
        config = dict(study.config)
        source = st.selectbox(
            "训练支架来源",
            ["mock", "real"],
            index=0 if config.get("scaffold_source", "mock") == "mock" else 1,
            key="cfg_source",
            help="修改后仅影响之后开始的训练阶段。",
        )
        mode = st.selectbox(
            "分组规则",
            ["by_group", "ai", "no_ai"],
            index=["by_group", "ai", "no_ai"].index(str(config.get("support_condition", "by_group")))
            if str(config.get("support_condition", "by_group")) in {"by_group", "ai", "no_ai"}
            else 0,
            key="cfg_mode",
            format_func=lambda v: {"by_group": "按参与者分组", "ai": "全部 AI", "no_ai": "全部无 AI"}[v],
        )
        if st.button("保存配置"):
            config["scaffold_source"] = source
            config["support_condition"] = mode
            store.update_study(study.id, config=config)
            st.success("配置已保存。")
            st.rerun()

    st.divider()
    T.section_title("批次")
    batches = store.list_batches(study.id)
    if batches:
        st.dataframe(
            [
                {"批次": b.label, "备注": b.note, "创建时间": _fmt_time(b.created_at), "ID": b.id}
                for b in batches
            ],
            hide_index=True,
            width="stretch",
        )
    else:
        st.caption("还没有批次。可以按班级或时间段建立批次，便于分发不同编号段。")
    with st.form("create_batch"):
        b1, b2 = st.columns([1, 2])
        with b1:
            label = st.text_input("批次名称", placeholder="如：初二 3 班")
        with b2:
            note = st.text_input("备注", placeholder="可选")
        if st.form_submit_button("新增批次"):
            if not label.strip():
                st.warning("请填写批次名称。")
            else:
                store.create_batch(study.id, label.strip(), note=note.strip())
                st.success("批次已创建。")
                st.rerun()


# --------------------------------------------------------------------------- #
# 参与者
# --------------------------------------------------------------------------- #
def page_participants() -> None:
    study = _study()
    if study is None:
        _page_header("还没有研究", "请先在研究设置中创建研究。")
        return
    _page_header("参与者与分组", "参与者编号由研究者发放；学生端只输入编号，不收集姓名。", "参与者")
    store = get_store()
    stats = store.stats(study.id)
    T.stats([("总数", stats.participants), ("实验组", stats.experiment), ("对照组", stats.control), ("未分组", stats.unassigned)])
    st.write("")

    batches = store.list_batches(study.id)
    batch_labels = {"": "（不指定批次）"} | {b.id: b.label for b in batches}

    left, right = st.columns([1, 1.15])
    with left:
        T.section_title("新增参与者")
        with st.form("add_participant"):
            code = st.text_input("参与者编号", placeholder="如 S001", help="3–30 位字母、数字、下划线或连字符；建议统一编号规则。")
            group = st.selectbox(
                "分组",
                ["auto", "experiment", "control"],
                format_func=lambda v: {"auto": "自动平衡随机", "experiment": "实验组", "control": "对照组"}[v],
            )
            batch_id = st.selectbox("批次", list(batch_labels), format_func=lambda k: batch_labels[k])
            student_id = st.number_input("学生数据库 ID（可选）", min_value=0, step=1, value=0)
            if st.form_submit_button("添加", type="primary"):
                try:
                    normalized = validate_participant_code(code)
                    participant = store.add_participant(
                        study.id,
                        normalized,
                        batch_id=batch_id or None,
                        group_name="unassigned",
                        student_id=int(student_id) or None,
                    )
                    if group == "auto":
                        store.assign_group(participant.id)
                    else:
                        store.set_participant_group(participant.id, group)
                    st.success(f"已添加 {normalized}。")
                    st.rerun()
                except DuplicateParticipantError:
                    st.error("这个编号已经存在。")
                except (ResearchValidationError, ValueError) as exc:
                    st.error(str(exc))

        T.section_title("批量导入")
        st.caption("每行一个编号，可带分组后缀：S001,experiment / S002,control。")
        with st.form("bulk_participants"):
            raw = st.text_area("编号列表", height=140, placeholder="S001\nS002,control\nS003,experiment")
            batch_id2 = st.selectbox("批次", list(batch_labels), format_func=lambda k: batch_labels[k], key="bulk_batch")
            if st.form_submit_button("导入"):
                added, errors = _bulk_add(store, study.id, raw, batch_id2 or None)
                st.success(f"成功导入 {added} 个。")
                if errors:
                    st.warning("未导入：" + "；".join(errors[:8]) + ("…" if len(errors) > 8 else ""))

    with right:
        T.section_title("参与者列表")
        filter_group = st.selectbox("筛选", ["全部", "experiment", "control", "unassigned"], format_func=lambda v: {"全部": "全部", "experiment": "实验组", "control": "对照组", "unassigned": "未分组"}[v])
        participants = store.list_participants(
            study.id, group_name=None if filter_group == "全部" else filter_group
        )
        if participants:
            st.dataframe(
                [
                    {
                        "编号": p.participant_code,
                        "分组": _group_badge(p.group_name),
                        "批次": next((b.label for b in batches if b.id == p.batch_id), "—"),
                        "备注": p.note,
                    }
                    for p in participants
                ],
                hide_index=True,
                width="stretch",
            )
            with st.expander("调整分组", expanded=False):
                target = st.selectbox(
                    "参与者",
                    [p.participant_code for p in participants],
                    key="reassign_code",
                )
                new_group = st.selectbox(
                    "新分组",
                    ["experiment", "control", "unassigned"],
                    format_func=_group_badge,
                    key="reassign_group",
                )
                if st.button("更新分组"):
                    person = store.find_participant(study.id, target)
                    if person:
                        store.set_participant_group(person.id, new_group)
                        st.success("已更新。")
                        st.rerun()
        else:
            st.caption("还没有参与者。")


def _bulk_add(store: ResearchStore, study_id: str, raw: str, batch_id: str | None) -> tuple[int, list[str]]:
    added = 0
    errors: list[str] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = [part.strip() for part in line.replace("，", ",").split(",")]
        code = parts[0]
        group = parts[1] if len(parts) > 1 and parts[1] in {"experiment", "control"} else ""
        try:
            participant = store.add_participant(
                study_id, validate_participant_code(code), batch_id=batch_id
            )
            if group:
                store.set_participant_group(participant.id, group)
            else:
                store.assign_group(participant.id)
            added += 1
        except DuplicateParticipantError:
            errors.append(f"{code}（重复）")
        except (ResearchValidationError, ValueError) as exc:
            errors.append(f"{code}（{exc}）")
    return added, errors


# --------------------------------------------------------------------------- #
# 训练记录
# --------------------------------------------------------------------------- #
def page_runs() -> None:
    study = _study()
    if study is None:
        _page_header("还没有研究", "请先创建研究。")
        return
    _page_header("训练记录", "逐条查看作答、提示请求和阶段事件；导出前请确认无真实姓名。", "记录")
    store = get_store()
    c1, c2, c3 = st.columns(3)
    with c1:
        phase = st.selectbox("阶段", ["全部", "pretest", "training", "posttest"], format_func=lambda v: {"全部": "全部", "pretest": "前测", "training": "训练", "posttest": "迁移后测"}[v])
    with c2:
        group = st.selectbox("分组", ["全部", "experiment", "control", "unassigned"], format_func=lambda v: {"全部": "全部", "experiment": "实验组", "control": "对照组", "unassigned": "未分组"}[v])
    with c3:
        status = st.selectbox("状态", ["全部", "completed", "active", "abandoned"], format_func=lambda v: {"全部": "全部", "completed": "已完成", "active": "进行中", "abandoned": "已放弃"}[v])

    runs = store.list_runs(
        study.id,
        phase=None if phase == "全部" else phase,
        group_name=None if group == "全部" else group,
        status=None if status == "全部" else status,
        limit=500,
    )
    if not runs:
        st.info("没有符合条件的记录。")
        return
    table = []
    for summary in runs:
        run = summary.run
        table.append(
            {
                "参与者": summary.participant_code,
                "分组": _group_badge(run.group_name),
                "阶段": {"pretest": "前测", "training": "训练", "posttest": "后测"}.get(run.phase, run.phase),
                "状态": {"completed": "已完成", "in_progress": "进行中", "active": "进行中", "abandoned": "已放弃"}.get(run.status, run.status),
                "作答": summary.response_count,
                "提示": summary.hint_count,
                "最高提示级": int(summary.highest_hint_level),
                "开始": _fmt_time(run.started_at),
                "完成": _fmt_time(run.completed_at),
            }
        )
    st.dataframe(table, hide_index=True, width="stretch")
    st.caption(f"共 {len(runs)} 条。逐条详情见下方。")

    labels = {
        f"{s.participant_code} · {s.run.phase} · {s.run.id[:8]}": s for s in runs
    }
    chosen = st.selectbox("查看详情", list(labels), key="run_detail")
    summary = labels[chosen]
    run = summary.run
    T.section_title(f"{summary.participant_code} · {run.phase}")
    group_label = {"experiment": "实验组", "control": "对照组", "unassigned": "未分组"}.get(run.group_name, run.group_name)
    status_label = {"completed": "已完成", "in_progress": "进行中", "active": "进行中", "abandoned": "已放弃"}.get(run.status, run.status)
    st.markdown(
        f'<div class="run-meta">{_group_badge(run.group_name)}'
        f'<span>状态 <b>{T.esc(status_label)}</b></span>'
        f'<span>作答 <b>{summary.response_count}</b> 条</span>'
        f'<span>提示 <b>{summary.hint_count}</b> 条</span>'
        f'<span>开始 <b>{_fmt_time(run.started_at)}</b></span>'
        f'<span>完成 <b>{_fmt_time(run.completed_at)}</b></span></div>',
        unsafe_allow_html=True,
    )
    responses = store.responses_for(run.id)
    if responses:
        for item in responses:
            body = T.esc(item.answer_text or "（空）").replace("\n", "<br>")
            st.markdown(
                f'<div class="resp"><div class="meta">'
                f'<span class="mono">{T.esc(item.step_key)}</span>'
                f"<span>第 {item.attempt_number} 次</span>"
                f"<span>{T.esc(_fmt_time(item.created_at))}</span>"
                + (f"<span>用时 {item.duration_seconds:.1f} 秒</span>" if item.duration_seconds else "")
                + f'</div><div class="body">{body}</div></div>',
                unsafe_allow_html=True,
            )
    else:
        st.caption("这次运行还没有作答记录。")
    hints = store.hints_for(run.id)
    if hints:
        st.markdown("**提示记录**")
        st.dataframe(
            [
                {
                    "步骤": h.step_key,
                    "困难": h.difficulty_code,
                    "级别": h.level,
                    "来源": h.source,
                    "消息": h.message[:120],
                }
                for h in hints
            ],
            hide_index=True,
            width="stretch",
        )
    events = store.events_for(run.id)
    if events:
        with st.expander(f"事件日志（{len(events)}）"):
            st.dataframe(
                [
                    {
                        "时间": _fmt_time(e["created_at"]),
                        "事件": e["event_key"],
                        "类型": e["event_type"],
                        "步骤": e["step_key"],
                        "元数据": str(e["metadata_json"])[:120],
                    }
                    for e in events
                ],
                hide_index=True,
                width="stretch",
            )
    payload = {
        "run": {
            "id": run.id,
            "participant": summary.participant_code,
            "group": run.group_name,
            "phase": run.phase,
            "status": run.status,
            "started_at": run.started_at,
            "completed_at": run.completed_at,
            "config": run.config,
        },
        "responses": [r.__dict__ for r in responses],
        "hints": [h.__dict__ for h in hints],
        "events": [
            {
                "event_key": e["event_key"],
                "event_type": e["event_type"],
                "step_key": e["step_key"],
                "metadata": e["metadata_json"],
                "created_at": e["created_at"],
            }
            for e in events
        ],
    }
    _download(f"run_{run.id[:8]}.json", _write_json(payload), "application/json")


# --------------------------------------------------------------------------- #
# 双评
# --------------------------------------------------------------------------- #
def page_scoring() -> None:
    study = _study()
    if study is None:
        _page_header("还没有研究", "请先创建研究。")
        return
    _page_header("双评工作台", "两名评分者在不知道组别的情况下独立评分；差异 ≥2 分进入仲裁。", "评分")
    store = get_store()
    tab_grade, tab_arbitrate, tab_progress = st.tabs(["评分者", "仲裁", "双评进度"])

    with tab_grade:
        c1, c2, c3 = st.columns([1.1, 1, 1], gap="medium")
        with c1:
            rubric_options = {rubric.name: rid for rid, rubric in RUBRICS.items()}
            rubric_name = st.selectbox("量规", list(rubric_options), key="grade_rubric")
            rubric_id = rubric_options[rubric_name]
        with c2:
            phase = st.selectbox("评分阶段", ["posttest", "pretest", "training"], format_func=lambda v: {"posttest": "迁移后测", "pretest": "前测", "training": "训练"}[v], key="grade_phase")
        with c3:
            existing = store.raters(rubric_id)
            rater_id = st.text_input("评分者编号", value=existing[0] if existing else "R1", help="如 R1、R2，或研究助手的匿名编号。")

        queue = store.blind_queue(rubric_id, rater_id.strip(), phase=phase, limit=50)
        st.caption(f"待评 {len(queue)} 份 · 只显示尚未评过的已完成样本，界面不显示组别。")
        if not queue:
            st.success("这个量规暂时没有待评样本。")
        else:
            labels = {
                f"样本 {s.run.id[:8]} · {_fmt_time(s.run.completed_at)}": s for s in queue
            }
            chosen = st.selectbox("选择样本", list(labels), key="grade_sample")
            summary = labels[chosen]
            run = summary.run
            final = store.latest_response(run.id, "final_answer")
            rubric = store.get_rubric(rubric_id)
            left, right = st.columns([1.12, 1], gap="large")
            with left:
                st.markdown(
                    f'<div class="answer-pane"><div class="meta">'
                    f'<span class="code-chip">样本 <b>{T.esc(run.id[:8])}</b></span>'
                    f"<span>{T.esc(_fmt_time(run.completed_at))}</span></div>"
                    f'<div class="q">任务情境 · {T.esc(run.scenario_title)}</div>'
                    f'<div class="body">{T.esc(final.answer_text if final else "（没有找到最终答案）")}</div>'
                    "</div>",
                    unsafe_allow_html=True,
                )
                with st.expander("过程数据（评分参考，不含组别）", expanded=False):
                    st.write(
                        {
                            "作答条数": summary.response_count,
                            "提示条数": summary.hint_count,
                            "最高提示级": int(summary.highest_hint_level),
                        }
                    )
                with st.expander("量规锚点", expanded=False):
                    for dimension in rubric.dimensions:
                        st.markdown(f"**{dimension.name}**")
                        for anchor in dimension.anchors:
                            st.caption(f"{anchor.score:g} 分 · {anchor.label}")
            with right:
                with st.container(border=True):
                    st.markdown('<div class="score-head">评分量表</div>', unsafe_allow_html=True)
                    with st.form("grade_form"):
                        values: dict[str, float] = {}
                        for dimension in rubric.dimensions:
                            help_text = " ".join(f"{a.score:g}·{a.label}" for a in dimension.anchors)
                            default: float | int = (
                                int(dimension.min_score)
                                if dimension.integer_only
                                else float(dimension.min_score)
                            )
                            values[dimension.key] = st.number_input(
                                f"{dimension.name}（{dimension.min_score:g}–{dimension.max_score:g}）",
                                min_value=int(dimension.min_score) if dimension.integer_only else float(dimension.min_score),
                                max_value=int(dimension.max_score) if dimension.integer_only else float(dimension.max_score),
                                value=default,
                                step=1 if dimension.integer_only else 0.5,
                                format="%d" if dimension.integer_only else "%.1f",
                                help=(dimension.description + ("　锚点：" + help_text if help_text else "")),
                                key=f"score_{run.id}_{dimension.key}",
                            )
                        note = st.text_area("评分备注（可选）", height=60, key=f"note_{run.id}")
                        submitted = st.form_submit_button(
                            "保存评分", type="primary", use_container_width=True
                        )
                if submitted:
                    try:
                        store.save_scores(
                            run.id,
                            rubric,
                            values,
                            rater_type="human",
                            rater_id=rater_id.strip(),
                            blind_group="human",
                            notes=note.strip(),
                        )
                        st.success("评分已保存。感谢独立判断。")
                        st.rerun()
                    except (ScoreValidationError, ResearchValidationError, ValueError) as exc:
                        st.error(str(exc))

    with tab_arbitrate:
        rubric_id_arb = st.selectbox(
            "量规",
            list({v: k for k, v in {rubric.name: rid for rid, rubric in RUBRICS.items()}.items()}),
            format_func=lambda rid: next(r.name for r in RUBRICS.values() if r.id == rid),
            key="arb_rubric",
        )
        phase_arb = st.selectbox("阶段", ["posttest", "pretest", "training"], format_func=lambda v: {"posttest": "迁移后测", "pretest": "前测", "training": "训练"}[v], key="arb_phase")
        min_diff = st.slider("分差阈值", 1.0, 4.0, 2.0, 0.5)
        candidates = store.arbitration_candidates(rubric_id_arb, phase=phase_arb, min_diff=min_diff)
        if not candidates:
            st.info("当前没有需要仲裁的评分（或两人分差都小于阈值）。")
        else:
            st.dataframe(
                [
                    {
                        "样本": f"{c['participant_code']} / {c['run_id'][:8]}",
                        "维度": c["dimension"],
                        f"{c['rater_a']}": c["score_a"],
                        f"{c['rater_b']}": c["score_b"],
                        "分差": c["diff"],
                    }
                    for c in candidates
                ],
                hide_index=True,
                width="stretch",
            )
            options = {
                f"{c['participant_code']} · {c['dimension']} · {c['rater_a']}{c['score_a']:g}/{c['rater_b']}{c['score_b']:g}": c
                for c in candidates
            }
            pick = st.selectbox("选择仲裁项", list(options), key="arb_pick")
            item = options[pick]
            rubric = store.get_rubric(rubric_id_arb)
            dim = rubric.dimension(item["dimension"])
            final = store.latest_response(item["run_id"], "final_answer")
            st.markdown(
                f'<div class="answer-pane"><div class="meta">'
                f'<span class="code-chip">样本 <b>{T.esc(item["participant_code"] or item["run_id"][:8])}</b></span>'
                f'<span>维度 · {T.esc(dim.name)}</span>'
                f'<span>{T.esc(item["rater_a"])} {T.esc(item["score_a"])} / {T.esc(item["rater_b"])} {T.esc(item["score_b"])}</span></div>'
                f'<div class="body">{T.esc(final.answer_text if final else "（缺失）")}</div></div>',
                unsafe_allow_html=True,
            )
            with st.form("arbitrate_form"):
                final_score = st.number_input(
                    "最终分",
                    min_value=float(dim.min_score),
                    max_value=float(dim.max_score),
                    value=float(round((item["score_a"] + item["score_b"]) / 2)),
                    step=1.0 if dim.integer_only else 0.5,
                )
                reason = st.text_area("仲裁理由", height=70, placeholder="写明以哪份评分依据为准，或为什么取这个分。")
                arbiter = st.text_input("仲裁人", value="researcher")
                ok = st.form_submit_button("提交仲裁", type="primary")
            if ok:
                try:
                    store.save_arbitration(
                        item["run_id"],
                        item["dimension"],
                        rater_a=item["rater_a"],
                        rater_b=item["rater_b"],
                        final_score=final_score,
                        reason=reason.strip(),
                        arbiter=arbiter.strip(),
                    )
                    st.success("仲裁已保存，最终分会优先用于统计。")
                    st.rerun()
                except ScoreValidationError as exc:
                    st.error(str(exc))

    with tab_progress:
        _scoring_progress(store, study.id)


def _scoring_progress(store: ResearchStore, study_id: str) -> None:
    T.section_title("双评完成度")
    rows = []
    for phase in ("pretest", "posttest"):
        for rubric_id, rubric in RUBRICS.items():
            for rater in store.raters(rubric_id):
                done = len(
                    [
                        s
                        for s in store.list_runs(study_id, phase=phase, limit=None)
                        if s.run.status == "completed"
                        and any(
                            score.rubric_id == rubric_id
                            and score.rater_type == "human"
                            and score.rater_id == rater
                            for score in store.scores_for_run(s.run.id)
                        )
                    ]
                )
                rows.append(
                    {
                        "阶段": {"pretest": "前测", "posttest": "后测"}.get(phase, phase),
                        "量规": rubric.name,
                        "评分者": rater,
                        "已评样本": done,
                    }
                )
    if rows:
        st.dataframe(rows, hide_index=True, width="stretch")
    else:
        st.caption("还没有人工评分记录。")
    T.section_title("AI 与人工一致性")
    rubric_id = st.selectbox("量规", list(RUBRICS), format_func=lambda rid: RUBRICS[rid].name, key="agree_rubric")
    phase = st.selectbox("阶段", ["posttest", "pretest"], format_func=lambda v: {"posttest": "后测", "pretest": "前测"}[v], key="agree_phase")
    dims = [d.key for d in RUBRICS[rubric_id].dimensions]
    report = analysis.ai_human_agreement(store, study_id, phase=phase, rubric_id=rubric_id, dimensions=dims)
    st.dataframe(
        [
            {
                "维度": next(d.name for d in RUBRICS[rubric_id].dimensions if d.key == key),
                "样本": val["n"],
                "平均差": val["mean_diff"],
                "平均绝对差": val["mean_abs_diff"],
                "Pearson r": val["pearson_r"],
                "±1 内比例": val["within_one"],
            }
            for key, val in report.items()
        ],
        hide_index=True,
        width="stretch",
    )
    st.caption("AI 评分是辅助参考，论文统计以人工双评与仲裁后的最终分为主。")


# --------------------------------------------------------------------------- #
# AI 辅助评分
# --------------------------------------------------------------------------- #
def page_ai_scoring() -> None:
    study = _study()
    if study is None:
        _page_header("还没有研究", "请先创建研究。")
        return
    _page_header("AI 辅助评分", "对迁移后测做独立的量化评分，供人工双评对照，不替代人工判断。", "AI 评分")
    store = get_store()
    runs = [
        s
        for s in store.list_runs(study.id, phase="posttest", status="completed", limit=200)
    ]
    has_key = bool(os.getenv("DEEPSEEK_API_KEY", "").strip() or os.getenv("OPENAI_API_KEY", "").strip())
    st.caption(f"已完成后测：{len(runs)} 份。API 密钥：{'已检测到' if has_key else '未检测到'}。")
    allow_mock = st.toggle("使用规则评分演示（不写入正式研究结论）", value=not has_key)
    if not runs:
        st.info("还没有已完成的迁移后测。")
        return
    rubric_id = st.selectbox("量规", list(RUBRICS), format_func=lambda rid: RUBRICS[rid].name)
    labels = {
        f"{s.participant_code} · {s.run.id[:8]} · {_fmt_time(s.run.completed_at)}": s
        for s in runs
    }
    picks = st.multiselect("选择样本（可多选）", list(labels), default=list(labels)[: min(3, len(labels))])
    if st.button("开始评分", type="primary", disabled=not picks):
        progress = st.progress(0.0, text="准备评分…")
        done, failed = 0, []
        for index, label in enumerate(picks):
            summary = labels[label]
            try:
                score_run_with_ai(
                    store,
                    summary.run.id,
                    rubric_id=rubric_id,
                    allow_mock=allow_mock,
                    rater_id=AI_RATER_ID,
                )
                done += 1
            except AIScoringError as exc:
                failed.append(f"{summary.participant_code}: {exc}")
            progress.progress((index + 1) / len(picks), text=f"{index + 1}/{len(picks)}")
        progress.empty()
        st.success(f"完成 {done} 份。")
        if failed:
            st.warning("未完成：" + "；".join(failed))

    st.divider()
    T.section_title("最近 AI 评分")
    rows = []
    for summary in runs[:50]:
        scores = [
            s for s in store.ai_scores_for_run(summary.run.id)
            if s.rubric_id == rubric_id
        ]
        if not scores:
            continue
        rows.append(
            {
                "参与者": summary.participant_code,
                "概念流畅": next((s.score for s in scores if s.dimension == "concept_fluency"), None),
                "概念灵活": next((s.score for s in scores if s.dimension == "concept_flexibility"), None),
                "逻辑链": next((s.score for s in scores if s.dimension == "logic_chain"), None),
                "问题质量": next((s.score for s in scores if s.dimension == "question_quality"), None),
                "评分者": scores[0].rater_id,
            }
        )
    if rows:
        st.dataframe(rows, hide_index=True, width="stretch")
    else:
        st.caption("还没有 AI 评分。")


# --------------------------------------------------------------------------- #
# 统计
# --------------------------------------------------------------------------- #
def page_stats() -> None:
    study = _study()
    if study is None:
        _page_header("还没有研究", "请先创建研究。")
        return
    _page_header("统计分析", "描述统计、组间比较、前后测增益与效应量。小样本结果仅作形成性参考。", "统计")
    store = get_store()
    rubric_id = st.selectbox("量规", list(RUBRICS), format_func=lambda rid: RUBRICS[rid].name)
    rubric = RUBRICS[rubric_id]
    dimensions = [d.key for d in rubric.dimensions]
    phase = st.selectbox("比较阶段", ["posttest", "pretest"], format_func=lambda v: {"posttest": "迁移后测", "pretest": "前测"}[v])

    desc = analysis.group_descriptives(store, study.id, phase, dimensions=dimensions, rubric_id=rubric_id)
    names = {d.key: d.name for d in rubric.dimensions}
    rows = []
    for dim in dimensions:
        exp = desc["experiment"].get(dim, {})
        ctrl = desc["control"].get(dim, {})
        rows.append(
            {
                "维度": names[dim],
                "实验组 n": exp.get("n", 0),
                "实验组 M(SD)": f"{exp.get('mean', 0):.2f} ({exp.get('sd', 0):.2f})" if exp.get("n") else "—",
                "对照组 n": ctrl.get("n", 0),
                "对照组 M(SD)": f"{ctrl.get('mean', 0):.2f} ({ctrl.get('sd', 0):.2f})" if ctrl.get("n") else "—",
            }
        )
    T.section_title("描述统计")
    st.dataframe(rows, hide_index=True, width="stretch")

    if phase == "posttest":
        tests = analysis.between_group_tests(store, study.id, phase, dimensions=dimensions, rubric_id=rubric_id)

        def _f(value, digits=3):
            if value is None:
                return "—"
            return f"{value:.{digits}f}"

        T.section_title("组间比较（实验组 vs 对照组）")
        st.dataframe(
            [
                {
                    "维度": names[dim],
                    "t": _f(tests[dim].get("t")),
                    "df": _f(tests[dim].get("df"), 2),
                    "p": _f(tests[dim].get("p"), 4),
                    "Hedges' g": _f(tests[dim].get("hedges_g")),
                    "实验组 n": tests[dim].get("n_a"),
                    "对照组 n": tests[dim].get("n_b"),
                }
                for dim in dimensions
            ],
            hide_index=True,
            width="stretch",
        )

    gains = analysis.paired_gains(store, study.id, rubric_id=rubric_id)
    T.section_title("前后测增益")
    if gains:
        for group in ("experiment", "control"):
            values = [row for code, row in gains.items() if _group_of(store, study.id, code) == group]
            if not values:
                continue
            st.markdown(f"**{_group_badge(group)}**（{len(values)} 人）")
            per_dim = []
            for dim in dimensions:
                nums = [row[dim] for row in values if dim in row]
                if nums:
                    per_dim.append({"维度": names[dim], "平均增益": round(sum(nums) / len(nums), 3), "n": len(nums)})
            st.dataframe(per_dim, hide_index=True, width="stretch")
    else:
        st.caption("需要同一参与者的前测与后测都有评分。")

    T.section_title("图形", "按维度比较两组平均分")
    chart_rows = []
    for dim in dimensions:
        exp = desc["experiment"].get(dim, {})
        ctrl = desc["control"].get(dim, {})
        if exp.get("mean") is not None:
            chart_rows.append({"维度": names[dim], "分组": "实验组", "分值": exp.get("mean")})
        if ctrl.get("mean") is not None:
            chart_rows.append({"维度": names[dim], "分组": "对照组", "分值": ctrl.get("mean")})
    if chart_rows:
        st.vega_lite_chart(
            chart_rows,
            {
                "mark": {"type": "bar", "cornerRadiusEnd": 3},
                "encoding": {
                    "x": {"field": "维度", "type": "nominal", "axis": {"labelAngle": 0, "title": None}},
                    "y": {"field": "分值", "type": "quantitative", "axis": {"title": None}},
                    "xOffset": {"field": "分组", "type": "nominal"},
                    "color": {
                        "field": "分组", "type": "nominal",
                        "scale": {
                            "domain": ["实验组", "对照组"],
                            "range": [T.PALETTE["brand"], T.PALETTE["teal"]],
                        },
                        "legend": {"title": None, "orient": "top"},
                    },
                },
                "height": 300,
            },
            use_container_width=True,
        )
    else:
        st.caption("还没有可绘制的评分。")


def _group_of(store: ResearchStore, study_id: str, code: str) -> str:
    participant = store.find_participant(study_id, code)
    return participant.group_name if participant else ""


# --------------------------------------------------------------------------- #
# 导出与数据管理
# --------------------------------------------------------------------------- #
def page_export() -> None:
    study = _study()
    if study is None:
        _page_header("还没有研究", "请先创建研究。")
        return
    _page_header("导出与数据管理", "导出评分表、审计日志；备份原始数据库。", "数据")
    store = get_store()
    T.section_title("长表导出（每行一次运行）")
    rows = store.export_rows(study.id)
    st.caption(
        f"共 {len(rows)} 行（参与者 × 阶段）。包含参与编号、分组、阶段完成情况、"
        "提示使用、双评分数与仲裁分、行为日志。"
    )
    if rows:
        preview = [
            {
                "编号": r.get("participant_code"),
                "分组": _group_badge(str(r.get("group") or "")),
                "阶段": {"pretest": "前测", "training": "训练", "posttest": "迁移后测"}.get(str(r.get("phase")), r.get("phase")),
                "任务": {"apple_browning": "苹果变褐", "iron_rusting": "铁钉生锈"}.get(str(r.get("task_id")), r.get("task_id")),
                "状态": {"completed": "已完成", "in_progress": "进行中", "active": "进行中", "abandoned": "已放弃"}.get(str(r.get("status")), r.get("status")),
                "开始": _fmt_time(r.get("started_at")),
                "完成": _fmt_time(r.get("completed_at")),
            }
            for r in rows[: min(10, len(rows))]
        ]
        st.dataframe(preview, hide_index=True, width="stretch")
        st.caption("预览只展示常用字段；下载文件包含全部原始字段（含提示级、双评分、仲裁与日志）。")
        _download("scores_export.csv", store.rows_to_csv(rows), "text/csv")
        _download("scores_export.json", _write_json(rows), "application/json")
    else:
        st.info("还没有可导出的记录。")

    st.divider()
    T.section_title("数据备份")
    db_path = _db_file()
    st.code(str(db_path), language=None)
    backup_dir = db_path.parent / "backups"
    if st.button("立即备份数据库"):
        backup_dir.mkdir(parents=True, exist_ok=True)
        target = backup_dir / f"research_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
        shutil.copy2(db_path, target)
        st.success(f"已备份到 {target}")
    backups = sorted(backup_dir.glob("research_*.db")) if backup_dir.exists() else []
    if backups:
        st.dataframe(
            [{"文件": b.name, "大小 KB": round(b.stat().st_size / 1024, 1)} for b in backups[::-1]],
            hide_index=True,
            width="stretch",
        )
    else:
        st.caption("还没有备份。")

    st.divider()
    T.section_title("审计日志")
    entries = store.audit_entries(limit=300)
    if entries:
        st.dataframe(
            [
                {"时间": _fmt_time(e.created_at), "操作者": e.actor, "动作": e.action, "对象": f"{e.target_type}:{e.target_id}", "详情": json.dumps(e.detail, ensure_ascii=False)}
                for e in entries
            ],
            hide_index=True,
            width="stretch",
        )
        _download(
            "audit_log.csv",
            "\ufeff时间,操作者,动作,对象类型,对象ID,详情\n"
            + "\n".join(
                f"{e.created_at},{e.actor},{e.action},{e.target_type},{e.target_id},"
                f"\"{json.dumps(e.detail, ensure_ascii=False).replace('\"', '\"\"')}\""
                for e in entries
            ),
            "text/csv",
        )
    else:
        st.caption("暂无审计记录。")


# --------------------------------------------------------------------------- #
def page_roster() -> None:
    """批量生成/导入参与编号：学生只凭参与码进入，组别在服务端判定。"""

    from src.research import roster as roster_mod
    from src.research.codes import load_or_create_pepper

    _page_header(
        "编号表",
        "批量生成实验组与对照组的参与码，导出后逐个发给学生；学生输入参与码即自动归组。",
    )
    store = get_store()
    study = _study()
    if study is None:
        st.info("先在「研究设置」里新建研究。")
        return
    try:
        batches = store.list_batches(study.id)
    except Exception:  # noqa: BLE001
        batches = []
    names = {b.label: b.id for b in batches}
    if "roster_rows" not in st.session_state:
        st.session_state.roster_rows = []

    tab_generate, tab_import, tab_list = st.tabs(["批量生成", "导入名单", "参与者与导出"])
    with tab_generate:
        st.caption("建议先用小样本试运行；编号前缀相同、序号自动递增。参与码随机生成，不包含姓名。")
        col1, col2, col3 = st.columns([2, 1, 1])
        with col1:
            batch_label = st.text_input("批次名称", value="第一轮", key="roster_batch_label")
        with col2:
            n_exp = st.number_input("实验组人数", min_value=0, max_value=500, value=10, step=1)
        with col3:
            n_ctrl = st.number_input("对照组人数", min_value=0, max_value=500, value=10, step=1)
        col4, col5, col6 = st.columns(3)
        with col4:
            prefix = st.text_input("编号前缀", value="P", key="roster_prefix")
        with col5:
            start = st.number_input("起始序号", min_value=1, max_value=9999, value=1, step=1)
        with col6:
            mode = st.selectbox(
                "数据模式", ["formal", "rehearsal"], format_func=lambda m: {"formal": "正式", "rehearsal": "演练"}.get(m, m)
            )
        if st.button("生成编号表", type="primary", key="roster_generate"):
            try:
                batch = names.get(batch_label) or store.create_batch(study.id, batch_label).id
                rows = roster_mod.generate_rows(
                    study_id=study.id,
                    batch_id=batch,
                    n_experiment=int(n_exp),
                    n_control=int(n_ctrl),
                    mode=mode,
                    code_prefix=prefix.strip() or "P",
                    start_index=int(start),
                )
                report = roster_mod.import_roster(
                    store, rows, load_or_create_pepper(Path("data"))
                )
                st.session_state.roster_rows = [r.__dict__ for r in rows if r.entry_code]
                st.success(f"已生成并登记 {len(report.created)} 个参与编号。")
            except (roster_mod.RosterError, ResearchValidationError, Exception) as error:  # noqa: BLE001
                st.error(f"生成失败：{error}")
        rows_state = st.session_state.get("roster_rows") or []
        if rows_state:
            st.dataframe(
                [
                    {
                        "参与码（发给学生）": r.get("entry_code", ""),
                        "分析编号": r.get("participant_id", ""),
                        "组别": _group_badge(r.get("group", "")),
                        "批次": next((b.label for b in batches if b.id == r.get("batch_id")), batch_label),
                    }
                    for r in rows_state
                ],
                width="stretch",
                height=300,
            )
            csv_text = "study_id,batch_id,participant_id,entry_code,group,mode,task_version\n" + "".join(
                f"{r['study_id']},{r['batch_id']},{r['participant_id']},{r['entry_code']},"
                f"{r['group']},{r['mode']},{r.get('task_version', 'v1')}\n"
                for r in rows_state
            )
            _download("编号表.csv", csv_text, "text/csv")
            st.warning("参与码等同登录凭证：只发给对应学生，不要公开张贴。")

    with tab_import:
        st.caption("已有编号（含参与码）的 CSV 可直接导入；重复编号会被逐行拒绝，不会覆盖原记录。")
        uploaded = st.file_uploader("选择 CSV", type=["csv"], key="roster_upload")
        if uploaded is not None and st.button("导入这份名单", key="roster_import"):
            try:
                rows = roster_mod.rows_from_dicts(roster_mod.read_roster_csv(uploaded))
                report = roster_mod.import_roster(
                    store, rows, load_or_create_pepper(Path("data"))
                )
                st.success(f"导入完成：新增 {len(report.created)}，跳过 {len(report.skipped)}。")
                if report.skipped:
                    st.dataframe(report.skipped, width="stretch", height=200)
            except Exception as error:  # noqa: BLE001
                st.error(f"导入失败：{error}")

    with tab_list:
        participants = store.list_participants(study.id)
        st.caption(f"共 {len(participants)} 名参与者；参与码只以哈希保存，忘记后请重新生成。")
        st.dataframe(
            [
                {
                    "分析编号": p.participant_code,
                    "组别": _group_badge(p.group_name),
                    "模式": {"formal": "正式", "rehearsal": "演练", "demo": "演示"}.get(p.mode, p.mode),
                    "参与码": "已生成" if p.entry_hash else "未生成",
                    "创建时间": _fmt_time(p.created_at),
                }
                for p in participants
            ],
            width="stretch",
            height=420,
        )
        st.caption("忘记参与码时，请重新生成一条新编号；不要修改已生成记录，避免破坏收件校验。")


# --------------------------------------------------------------------------- #
# 入口
# --------------------------------------------------------------------------- #
PAGES = {
    "概览": page_overview,
    "研究设置": page_setup,
    "参与者": page_participants,
    "编号表": page_roster,
    "训练记录": page_runs,
    "双评工作台": page_scoring,
    "AI 辅助评分": page_ai_scoring,
    "统计分析": page_stats,
    "导出与备份": page_export,
}


def main() -> None:
    st.set_page_config(page_title=PAGE_TITLE, page_icon="🧠", layout="wide")
    T.inject_theme("console")
    if not _gate():
        return
    passcode = _passcode_required()
    with st.sidebar:
        st.markdown(T.brand_block("研究者工作台", "研究管理与评分", 24), unsafe_allow_html=True)
        st.markdown('<div class="rc-sec">工作台</div>', unsafe_allow_html=True)
        page = st.radio("功能", list(PAGES), key="rc_page", label_visibility="collapsed")
        st.markdown('<div class="rc-sec">当前研究</div>', unsafe_allow_html=True)
        if _study_options():
            _selected_study_id()
        else:
            st.caption("尚无研究，请先创建。")
        st.markdown(
            '<div class="rc-foot">'
            f"数据库 · {T.esc(_db_file().name)}<br>"
            + (
                "默认口令保护（正式研究请修改）"
                if passcode == DEFAULT_PASSCODE
                else ("已启用自定义口令" if passcode else "口令已关闭（仅限本机）")
            )
            + "</div>",
            unsafe_allow_html=True,
        )
    PAGES[page]()


if __name__ == "__main__":
    main()